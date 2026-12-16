"""معاينة أعمار الديون من نفس طلب الطباعة، بما فيه النتائج خارج صفحة الشاشة."""
from concurrent.futures import CancelledError
from datetime import timedelta
from threading import get_ident

import pytest

from tests.test_customer_receipt_allocations import D1, env, qapp, sell
from tests.test_statement_preview import wait_for
from app.printing import debt_aging as printing
from app.printing.header import CompanyLogo
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.debt_aging_service import DebtAgingService
from app.ui.screens import debt_aging_screen as screen


def test_aging_button_snapshot_save_and_permissions(env, qapp, monkeypatch, tmp_path):
    db = env["db"]
    CompanyService(db).seed_logo()
    end = D1 + timedelta(days=92)
    for age, key in [(91, "cust"), (-1, "cust2")]:
        sell(env, [(env["item"], "1", "100")], cust=env[key], due=end-timedelta(days=age))
    SESSION.start({"id": SESSION.user_id}, {"rep.debt_aging.view", "rep.debt_aging.export"})
    monkeypatch.setattr(screen, "PAGE_SIZE", 1)
    s = screen.DebtAgingScreen(DebtAgingService(db), today=end)
    try:
        assert s.print_button.isEnabled() and len(s.table.rows) == 2
        s.set_column_visible("code", True)
        s.set_column_visible("count", False)
        s.basis_combo.setCurrentIndex(1)
        results = []
        original = DebtAgingService.report

        def report(self, **kw):
            r = original(self, **kw)
            results.append((self.db, get_ident(), r))
            return r

        monkeypatch.setattr(DebtAgingService, "report", report)
        dlg = s._make_preview()
        try:
            wait_for(lambda: not dlg.is_building or env["shown"])
            assert not env["shown"] and dlg.output_allowed()
            assert len(results) == 1
            worker_db, thread, r = results[0]
            assert worker_db is not db and worker_db._conn is None and thread != get_ident()
            assert r["value"] == r["older"] == 228 and r["not_due"] == 114 and len(r["rows"]) == 2
            cols = dict(dlg.request.columns)
            assert "code" in cols and "future" not in cols and "count" not in cols
            size = dlg.document.pagePointSize(0)
            assert dlg.document.pageCount() == 1 and 841 < size.width() < 843 and 594 < size.height() < 596
            target = tmp_path / "aging.pdf"
            monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))
            dlg.save_pdf()
            assert target.read_bytes() == dlg.data
            SESSION.reload_permissions({s.service.PERM + ".view"})
            assert not dlg.output_allowed()
            s.refresh_list()
            assert not s.print_button.isEnabled()
        finally:
            dlg.reject()
            dlg.deleteLater()
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_aging_supplier_and_empty(env, qapp, monkeypatch):
    db = env["db"]
    company = CompanyService(db)
    company.seed_logo()
    s = screen.DebtAgingScreen(DebtAgingService(db), today=D1)
    try:
        assert not s.print_button.isEnabled()
        assert printing.debt_aging_pdf(s.result, company, s.shown_columns()).startswith(b"%PDF")
        s.party_combo.setCurrentIndex(1)
        assert s.print_button.isEnabled()
        s.buttons["d30"].click()
        cells = []
        draw = printing.text

        def record(pdf, x, y, value, *args, **kw):
            cells.append(value)
            draw(pdf, x, y, value, *args, **kw)

        monkeypatch.setattr(printing, "text", record)
        printing.debt_aging_pdf(s.result, company, s.shown_columns())
        assert "100.0%" in cells and cells.count("0.0%") == 4
        assert "المورد" in cells and any("المسدّد" in c for c in cells)
        s.query.setText("غير موجود")
        assert not s.print_button.isEnabled()
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_aging_pages_long_name_totals_cancellation(env, monkeypatch):
    company = CompanyService(env["db"])
    company.seed_logo()
    result = DebtAgingService(env["db"]).report(D1, "EGP", party="supplier")
    original = result["rows"][0]
    rows = [dict(original, item=f"طرف {i}", code=f"CODE-{i:03d}") for i in range(39)]
    rows[2]["item"] = "اسم طويل للاختبار " * 130
    result["rows"] = rows
    for key in ("value", "count", "gross", "due", "d30"):
        result[key] *= len(rows)
    cells, pages, early = [], [], []
    draw, logo = printing.text, CompanyLogo.draw

    def record(pdf, x, y, value, *args, **kw):
        assert 10 < y < printing.H - 10
        cells.append(value)
        draw(pdf, x, y, value, *args, **kw)

    def mark(self, pdf, *args):
        pages.append(pdf.getPageNumber())
        logo(self, pdf, *args)

    monkeypatch.setattr(printing, "text", record)
    monkeypatch.setattr(CompanyLogo, "draw", mark)
    cols = screen.DebtAgingScreen.COLUMNS
    data = printing.debt_aging_pdf(result, company, cols, first_page=early.append)
    assert len(early) == 1 and len(early[0]) < len(data)
    assert pages[0] == 1 and pages[1:] == list(range(1, len(pages))) and len(pages) > 4
    assert cells.count("المورد") == len(pages)
    complete = cells[[i for i, c in enumerate(cells) if c == "أعمار الديون"][1]:]
    assert any(c.startswith("تابع المورد") for c in complete)
    assert complete.count("50,000.00") == 2 * len(rows)
    assert complete.count("CODE-002") == 1
    assert complete.count("1,950,000.00") == 3
    with pytest.raises(CancelledError):
        printing.debt_aging_pdf(result, company, cols, cancelled=lambda: True)


def test_large_snapshot_and_pdf_output(env, qapp, monkeypatch, tmp_path):
    from time import perf_counter
    from decimal import Decimal

    from PySide6.QtCore import QSize, QTimer
    from PySide6.QtGui import QPdfWriter
    from PySide6.QtPdf import QPdfDocument
    from app.repositories.debt_aging_repository import DebtAgingRepository
    from app.ui.common.report_preview import print_document
    from app.ui.common.statement_preview import StatementPreview

    CompanyService(env["db"]).seed_logo()
    end = D1 + timedelta(days=115)
    times = {}
    renders = []
    calls = []

    def sample(self, party, as_of, currency):
        calls.append(self.db)
        times["fetch"] = perf_counter()
        records = [dict(id=i, invoice_no=str(i), party_id=i % 300, name=f"شركة التوريدات {i % 300:04d}",
                        code=f"P{i % 300:04d}", movements=[], invoice_date=D1,
                        due_date=end - timedelta(days=i % 133 - 20),
                        gross=Decimal("105"), returned=Decimal("2"), paid=Decimal("3"))
                   for i in range(6000)]
        times["rows"] = perf_counter()
        return records

    monkeypatch.setattr(DebtAgingRepository, "open_invoices", sample)
    s = screen.DebtAgingScreen(DebtAgingService(env["db"]), today=end)
    original_set = StatementPreview.set_pdf
    original_draw = printing._Aging.draw

    def draw(self):
        times.setdefault("draw", perf_counter())
        original_draw(self)

    def load(self, data, *, complete=True):
        before = perf_counter()
        original_set(self, data, complete=complete)
        times["loaded" if complete else "preview"] = perf_counter()
        times["load_ms" if complete else "preview_ms"] = round((perf_counter()-before)*1000, 1)
        renders.append(self.document.render(0, QSize(1060, 750)))

    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    monkeypatch.setattr(printing._Aging, "draw", draw)
    try:
        for i in range(2):
            renders.clear()
            times.clear()
            calls.clear()
            ticks = []
            timer = QTimer()
            timer.timeout.connect(lambda: ticks.append(perf_counter()))
            timer.start(10)
            times["start"] = perf_counter()
            dlg = s._make_preview()
            try:
                wait_for(lambda: not dlg.is_building or env["shown"])
                timer.stop()
                assert not env["shown"] and len(calls) == 1
                assert len(renders) == 2 and not renders[0].isNull() and renders[0] == renders[1]
                doc = dlg.document
                assert doc.pageCount() > 10 and ticks
                full = " ".join(doc.getAllText(j).text() for j in range(doc.pageCount()))
                assert full.split().count("2,000.00") == 300 and "600,000.00" in full
                print("pages", doc.pageCount(), "ticks",len(ticks),
                      {k:round((v-times["start"])*1000,1) if not k.endswith("_ms") else v for k,v in times.items()})
                if not i:
                    writer = QPdfWriter(str(tmp_path / "output.pdf"))
                    writer.setResolution(96)
                    print_document(doc, writer)
                    del writer
                    printed = QPdfDocument(dlg)
                    printed.load(str(tmp_path / "output.pdf"))
                    assert printed.pageCount() == doc.pageCount()
                    printed.close()
            finally:
                timer.stop()
                dlg.reject()
                dlg.deleteLater()
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()
