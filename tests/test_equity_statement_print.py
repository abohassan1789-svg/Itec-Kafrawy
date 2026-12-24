"""طباعة النموذج الأول من تبويبي حقوق الملكية على قاعدة مؤقتة."""
import datetime as dt
import re
from threading import get_ident

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.printing.header import CompanyLogo
from app.repositories.equity_statement_repository import EquityStatementRepository
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.year_closing_service import YearClosingService
from app.ui.common import messages
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens import equity_statement_screen as ui
from tests.helpers import intercept_statement_preview
from tests.test_account_statement import entry
from tests.test_balance_sheet import env as balance_env
from tests.test_equity_statement import populate, reconcile
from tests.test_partner_transactions import D1, D2, D3, env, qapp
from tests.test_statement_preview import wait_for


@pytest.fixture
def screen(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    s = ui.EquityStatementScreen(populate(env), today=D3)
    monkeypatch.setattr(messages, "show_error", lambda p, t, exc: env["shown"].append(str(exc)))
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def read(dlg):
    try:
        wait_for(lambda: not dlg.is_building or dlg.cancelled.is_set())
        assert dlg.output_allowed()
        return "\n".join(dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount()))
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_button_matrix_and_frozen_summary(screen, env, monkeypatch):
    checked = []

    def inspect(dlg):
        doc = dlg.document
        size = doc.pagePointSize(0)
        assert doc.pageCount() == 1 and 841 < size.width() < 843 and 594 < size.height() < 596
        txt = doc.getAllText(0).text()
        for value in (screen.TITLE, "01/01/2026", "31/03/2026", "زيادة رأس المال", "مسحوبات الشركاء",
                      "1,600.00", "(200.00)", "600.00", "1,000.00", "قائمة الدخل", "الميزانية"):
            assert value in txt, value
        assert "999.00" not in txt and "حقوق ملكية أخرى" not in txt
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, env["shown"]
    screen.summary.setCurrentIndex(1)
    screen.set_column_visible("retained", False)
    dlg = screen._make_preview()
    screen.summary.setCurrentIndex(0)
    screen.set_column_visible("retained", True)
    screen.from_edit.setDate(ui._qdate(D2))
    txt = read(dlg)
    assert "تحويلات داخلية" in txt and "مسحوبات الشركاء" not in txt
    assert "أرباح محتجزة" not in txt and "01/01/2026" in txt


@pytest.mark.parametrize("mode", range(4))
def test_partner_sections_and_columns(screen, mode):
    screen.tabs.setCurrentIndex(1)
    screen.expand.setCurrentIndex(mode)
    dlg = screen._make_preview()
    screen.tabs.setCurrentIndex(0)
    txt = read(dlg)
    assert "تفاصيل الشركاء" in txt and "1,600.00" in txt
    assert ("80.00%" in txt) == bool(mode & 1)
    assert ("عليه" in txt and "(170.00)" in txt) == bool(mode & 2)
    assert txt.count("طارق سليمان") == mode.bit_count()
    screen.tabs.setCurrentIndex(1)
    screen.set_column_visible("side", False)
    screen.set_column_visible("percent", False)
    hidden = read(screen._make_preview())
    assert "حالة الرصيد" not in hidden and "80.00%" not in hidden


def test_income_control_across_closing(balance_env, qapp):
    db = balance_env["db"]
    CompanyService(db).seed_logo()
    YearClosingService(db).close_year(db.fetch_value("SELECT id FROM core.fiscal_years WHERE year_code='2025'"))
    s = ui.EquityStatementScreen(ui.EquityStatementService(db), today=dt.date(2025, 12, 31))
    try:
        for closed in (False, True):
            s.closed.setChecked(closed)
            req = s._make_print_request()
            result = s.service.report(**req.filters)
            reconcile(db, result)
            assert result["income_control"] == result["profit"] == 1000
            assert result["ending"]["profit"] == (0 if closed else 1000)
            txt = read(s._make_preview())
            assert ("إقفال نتيجة السنة" in txt) == closed
            assert ("بعد الإقفال" if closed else "قبل الإقفال") in txt
            assert "51,000.00" in txt and "1,000.00" in txt
        s.to_edit.setDate(ui._qdate(D3))
        assert "ترحيل نتيجة سنوات سابقة" in read(s._make_preview())
    finally:
        s.close()


def test_empty_loss_and_extra_equity(env, qapp):
    db = env["db"]
    CompanyService(db).seed_logo()
    s = ui.EquityStatementScreen(ui.EquityStatementService(db), today=D3)
    try:
        assert "لا توجد حركات" in read(s._make_preview())
        s.tabs.setCurrentIndex(1)
        s.expand.setCurrentIndex(1)
        assert "%" not in read(s._make_preview())
        s.tabs.setCurrentIndex(0)
        db.execute("INSERT INTO acc.accounts (code,name_ar,parent_id,is_leaf,account_type,nature,classification,cash_flow) "
                   "VALUES ('36','احتياطي',(SELECT id FROM acc.accounts WHERE code='3'),true,'equity','cr',"
                   "'equity','fin')")
        entry(db, D1, "احتياطي", [("110101", 30, 0), ("36", 0, 30)])
        entry(db, D2, "مصروف", [("5202", 12, 0), ("110101", 0, 12)])
        txt = read(s._make_preview())
        assert "حقوق ملكية أخرى" in txt and "صافي خسارة الفترة" in txt and "(12.00)" in txt
        assert "18.00" in txt
    finally:
        s.close()


def test_permissions_failure_close_and_retry(screen, env, monkeypatch, tmp_path, request):
    view, export = "rep.equity_statement.view", "rep.equity_statement.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    screen = ui.EquityStatementScreen(screen.service, today=D3)
    request.addfinalizer(screen.deleteLater)
    dlg = screen._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = screen._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert not failed.output_allowed() and "شعار" in env["shown"].pop()
        failed.deleteLater()
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building)
        assert dlg.output_allowed()
        path = tmp_path / "denied.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
        SESSION.reload_permissions({view})
        dlg.save_pdf()
        assert dlg.cancelled.is_set() and not path.exists()
    finally:
        dlg.reject()
        dlg.deleteLater()
    for granted in ({view}, {export}):
        SESSION.reload_permissions(granted)
        screen.update_extra_buttons()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            screen._make_print_request().build(None, lambda: False)
    SESSION.reload_permissions({view, export})

    def fail(*args, **kwargs):
        raise BusinessError("خطأ في القراءة")

    monkeypatch.setattr(screen.service, "report", fail)
    screen.run()
    assert not screen.print_button.isEnabled() and screen.result is None


def test_long_name_and_nonzero_differences(screen, env, tmp_path):
    screen.tabs.setCurrentIndex(1)
    req = screen._make_print_request()
    result = screen.service.report(**req.filters)
    result["details"]["partner"][0]["name"] = "BEGIN " + "شركة التوريدات " * 450 + "END"
    result["control"] += 17
    result["income_control"] -= 29
    path = tmp_path / "wrap.pdf"
    path.write_bytes(req.render(result, CompanyService(env["db"]), req.columns, **req.options))
    doc = QPdfDocument(screen)
    doc.load(str(path))
    try:
        pages = [doc.getAllText(i).text() for i in range(doc.pageCount())]
        assert len(pages) >= 3 and all("تابع" in t and "منقول" in t for t in pages[1:-1])
        txt = "\n".join(pages)
        assert "BEGIN" in txt and "END" in txt and "(17.00)" in txt and "29.00" in txt
        assert sum("350.00" in ln for ln in txt.splitlines() if "منقول" not in ln) == 1
    finally:
        doc.close()


def test_partner_carry_first_page_single_read_save_and_print(screen, env, monkeypatch, tmp_path):
    db = env["db"]
    db.execute("INSERT INTO party.partners (seq,name_ar) SELECT i, 'شريك تجريبي ' || i FROM generate_series(4,64) i")
    screen.run()
    screen.tabs.setCurrentIndex(1)
    early, calls, logos = [], [], []
    fetch, receive, stamp = EquityStatementRepository.movements, StatementPreview.set_pdf, CompanyLogo.draw

    def movements(self, start, end, ys, closing, tx):
        calls.append((get_ident(), tx.cursor.connection, tx.fetch_value("SHOW transaction_isolation")))
        return fetch(self, start, end, ys, closing, tx)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    def logo(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        stamp(self, pdf, *args)

    monkeypatch.setattr(EquityStatementRepository, "movements", movements)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    monkeypatch.setattr(CompanyLogo, "draw", logo)
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or dlg.cancelled.is_set())
        assert dlg.output_allowed() and len(calls) == 1, env["shown"]
        thread, conn, isolation = calls[0]
        assert thread != get_ident() and isolation == "repeatable read"
        assert conn is not db.connection() and conn.closed
        doc = dlg.document
        assert doc.pageCount() >= 4 and early == [doc.render(0, QSize(1060, 750))]
        assert logos == list(range(1, doc.pageCount() + 1))
        people = screen.result["details"]["partner"]
        assert [r["ending"] for r in people[:3]] == [350, -170, 20]
        names = []
        for i in range(doc.pageCount()):
            page = doc.getAllText(i).text()
            assert "حالة الرصيد" in page and "جاري الشركاء" in page
            if i:
                carried = sum(r["ending"] for r in people[:3+len(names)])
                assert any("منقول" in ln and f"{carried:,.2f}" in ln for ln in page.splitlines())
            names.extend(re.findall(r"شريك تجريبي (\d+)", page))
        assert names == [str(i) for i in range(4, 65)]
        assert "الفرق مع الميزانية" in page
        saved, printed = tmp_path / "saved.pdf", tmp_path / "printed.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        dlg.output_buttons[1].click()
        assert saved.read_bytes() == dlg.data
        writer = QPdfWriter(str(printed))
        writer.setResolution(96)
        print_document(doc, writer)
        del writer
        output = QPdfDocument(dlg)
        output.load(str(printed))
        assert output.pageCount() == doc.pageCount()
        output.close()
    finally:
        dlg.reject()
        dlg.deleteLater()
