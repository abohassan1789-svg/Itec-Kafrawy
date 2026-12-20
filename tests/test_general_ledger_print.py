"""طباعة دفتر الأستاذ، النموذج الأول، من شاشة Qt وقاعدة الاختبار."""
from concurrent.futures import CancelledError
from threading import get_ident

import pytest

from tests.test_general_ledger import F, T, entry, env, make_screen, qapp, set_period
from tests.test_statement_preview import wait_for
from tests.helpers import intercept_statement_preview
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError
from app.services.general_ledger_service import GeneralLedgerService
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens import general_ledger_screen as ui


@pytest.fixture
def opened(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    SESSION.start({"id": SESSION.user_id}, {"rep.general_ledger.view", "rep.general_ledger.export"})
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    screen = make_screen(env)
    try:
        set_period(screen)
        yield screen
    finally:
        screen.close()
        screen.deleteLater()
        qapp.processEvents()


def test_button_prints_every_group_and_rechecks_rights(opened, env, tmp_path, monkeypatch):
    s = opened
    assert s.print_button.isEnabled() and s.result["pages"] > 1
    s._go_page(2)
    saved = tmp_path / "ledger.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(saved), ""))
    checked = []

    def inspect(dialog):
        doc = dialog.document
        pages = [doc.getAllText(i).text() for i in range(doc.pageCount())]
        text = " ".join(pages)
        assert "110101" in text and "5202" in text and "4101" in text
        assert "700.00" in text and "800.00" in text and text.count("2,240.00") == 2
        assert all(841 < doc.pagePointSize(i).width() < 843 and 594 < doc.pagePointSize(i).height() < 596
                   for i in range(doc.pageCount()))
        dialog.save_pdf()
        assert saved.read_bytes() == dialog.data
        SESSION.reload_permissions({"rep.general_ledger.view"})
        assert not dialog.output_allowed()
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    s.print_button.click()
    assert checked, env["shown"]
    s.refresh_list()
    assert not s.print_button.isEnabled()


def test_progressive_ledger_single_read_carry_and_pdf_print(opened, env, monkeypatch, tmp_path):
    for i in range(55):
        entry(env["db"], "2026-11-16", f"GLX{i:04d}", [("110101", 5, 0), ("4101", 0, 5)])
    s = opened
    s.choose_accounts([env["acc"]["110101"]])
    calls, early = [], []
    original = GeneralLedgerService.statement
    receive = StatementPreview.set_pdf

    def fetch(self, *args, **kw):
        if kw.get("page_size", 1) is None:
            calls.append((get_ident(), self.db))
        return original(self, *args, **kw)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    monkeypatch.setattr(GeneralLedgerService, "statement", fetch)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    s.run()
    assert not calls
    dlg = s._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and len(calls) == 1
        assert calls[0][0] != get_ident() and calls[0][1] is not env["db"] and calls[0][1]._conn is None
        doc = dlg.document
        assert doc.pageCount() > 2 and len(early) == 1
        assert not early[0].isNull() and early[0] == doc.render(0, QSize(1060, 750))
        pages = [doc.getAllText(i).text() for i in range(doc.pageCount())]
        full = " ".join(pages)
        assert all(full.count(f"GLX{i:04d}") == 1 for i in range(55))
        assert "1,075.00" in pages[-1] and "775.00" in pages[-1]
        count = 0
        for i, page in enumerate(pages):
            assert "110101" in page
            if i:
                assert f"{1200 + 5 * count:,.2f}" in page
            count += page.count("GLX")
        path = tmp_path / "printed.pdf"
        writer = QPdfWriter(str(path))
        writer.setResolution(96)
        print_document(doc, writer)
        del writer
        output = QPdfDocument(dlg)
        output.load(str(path))
        assert output.pageCount() == doc.pageCount()
        output.close()
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_filters_month_draft_long_line_and_hidden_fields(opened, env, monkeypatch):
    from app.printing import general_ledger as ledger
    from app.printing.header import CompanyLogo

    labels, logos = [], []
    draw, logo = ledger.text, CompanyLogo.draw

    def capture(pdf, x, y, value, *args, **kwargs):
        assert 10 < y < ledger.H - 9
        labels.append(value)
        draw(pdf, x, y, value, *args, **kwargs)

    def stamp(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        logo(self, pdf, *args)

    monkeypatch.setattr(ledger, "text", capture)
    monkeypatch.setattr(CompanyLogo, "draw", stamp)
    s = opened
    s.drafts_check.setChecked(True)
    s.monthly_check.setChecked(True)
    s.choose_accounts([env["acc"]["110102"]])
    s.set_column_visible("doc_no", False)
    s.set_column_visible("entry_date", False)
    req = s._make_print_request()
    assert req.filters["include_drafts"] and req.filters["monthly"]
    result = env["service"].statement(page_size=None, **req.filters)
    row = next(r for r in result["rows"] if r.get("is_draft"))
    row.update(description="BEGIN " + "حركة طويلة " * 1200 + " FINISH", doc_no="HIDDENREF")
    company = CompanyService(env["db"])
    req.render(result, company, req.columns, **req.options)
    assert len(logos) > 1 and logos == list(range(1, len(logos)+1))
    assert labels.count("70.00") == 2  # سطر الحركة وإجمالي شهر ديسمبر
    assert any("BEGIN" in v for v in labels) and any("FINISH" in v for v in labels)
    assert not any("HIDDENREF" in v for v in labels)
    assert any("تابع" in v for v in labels)
    assert any("مسودة" in v for v in labels)
    with pytest.raises(CancelledError):
        req.build(None, lambda: True)


def test_search_and_minimum_columns(opened, env):
    s = opened
    s.choose_accounts([env["acc"]["110101"]])
    s.find_edit.setText("تحويل")
    s.run()
    dlg = s._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"]
        text = dlg.document.getAllText(0).text()
        assert all(v in text for v in ("700.00", "500.00", "800.00"))
        assert "1,200.00" not in text
    finally:
        dlg.reject()
        dlg.deleteLater()
    for key, _ in s.shown_columns():
        if key != "description":
            s.set_column_visible(key, False)
    req = s._make_print_request()
    assert list(dict(req.columns)) == ["description"]
    assert req.build(None, lambda: False).startswith(b"%PDF")
    s.find_edit.setText("ZZZ_NOT_FOUND")
    s.run()
    assert s._make_print_request().build(None, lambda: False).startswith(b"%PDF")


def test_all_columns_dates_references_and_single_account_signatures(opened, env, monkeypatch):
    from app.printing import general_ledger as ledger

    s = opened
    s.choose_accounts([env["acc"]["110101"]])
    req = s._make_print_request()
    r = env["service"].statement(page_size=None, **req.filters)
    first = next(row for row in r["rows"] if row["kind"] == "line")
    first["doc_no"] = "PUR-2026-00055"
    labels = []
    draw = ledger.text

    def record(pdf, x, y, value, *args, **kwargs):
        labels.append(value)
        draw(pdf, x, y, value, *args, **kwargs)

    monkeypatch.setattr(ledger, "text", record)
    req.render(r, CompanyService(env["db"]), ui.COLUMNS_ALL, **req.options)
    assert "06/11/2026" in labels and "PUR-2026-00055" in labels
    assert any("رصيد سابق" in s and "01/11/2026" in s for s in labels)
    assert any("آخر المدة" in s and "31/12/2026" in s for s in labels)
    assert labels[-3:] == ["إعداد", "مراجعة", "اعتماد"]


def test_invalid_lookup_cannot_broaden_print_scope(opened, env):
    s = opened
    s.choose_accounts([env["acc"]["110101"]])
    s.party_kind_combo.setCurrentIndex(s.party_kind_combo.findData("customer"))
    for edit in (s.account_edit, s.cc_edit, s.project_edit, s.party_edit):
        previous = edit.currentData()
        edit.setText("UNKNOWN-CODE")
        edit.editingFinished.emit()
        assert edit.currentData() is None
        with pytest.raises(BusinessError):
            s._make_print_request()
        edit.set_value(previous)


def test_empty_search_keeps_grand_totals_and_inactive_account_keeps_opening(opened, env, monkeypatch):
    from app.printing import general_ledger as ledger

    s = opened
    draw = ledger.text
    labels = []

    def record(pdf, x, y, value, *args, **kwargs):
        labels.append(value)
        draw(pdf, x, y, value, *args, **kwargs)

    monkeypatch.setattr(ledger, "text", record)
    s.find_edit.setText("ZZZ_NOT_FOUND")
    s.run()
    s._make_print_request().build(None, lambda: False)
    assert any("لا توجد" in label for label in labels)
    assert labels.count("2,240.00") == 2
    labels.clear()
    s.find_edit.clear()
    s.choose_accounts([env["acc"]["110101"]])
    set_period(s, F, F)
    s._make_print_request().build(None, lambda: False)
    assert any("لا توجد حركة خلال الفترة" in label for label in labels)
    assert labels.count("700.00 مدين") == 2

def test_print_stream_matches_full_rows(env, monkeypatch):
    from tests.test_general_ledger import many_entries
    many_entries(env, 45)
    svc = GeneralLedgerService(env["db"])
    monkeypatch.setattr(svc, "PRINT_FETCH", 7)
    for search in ("", "قيد"):
        params = dict(date_from=F, date_to=T, monthly=True, level=2, show_empty=True,
                      include_drafts=True, page_size=None, search=search)
        expected = svc.statement(**params)
        with svc.print_snapshot():
            result = svc.statement(**params)
            assert not isinstance(result["rows"], list)
            assert list(result["rows"]) == expected["rows"]


def test_early_delivery_navigation_and_save(opened, env, monkeypatch, tmp_path):
    from threading import Event
    from app.printing.batches import BatchStore
    from tests.test_general_ledger import many_entries
    from app.ui.common.statement_preview import _pool

    many_entries(env, 80)
    opened.run()
    monkeypatch.setattr(BatchStore, "size", 2)
    monkeypatch.setattr(BatchStore, "combine_limit", 1)
    release = Event()
    publish = BatchStore.publish

    def gate(store, *args):
        publish(store, *args)
        if store.pages == 1:
            assert release.wait(8)

    monkeypatch.setattr(BatchStore, "publish", gate)
    dlg = opened._make_preview()
    dlg.show()
    outputs = []

    def device(n):
        assert n == len(outputs)
        outputs.append(tmp_path / f"batch{n}.pdf")
        writer = QPdfWriter(str(outputs[-1]))
        writer.setResolution(72)
        return writer

    try:
        dlg.start_print(device)
        wait_for(lambda: dlg.sent == 1 or env["shown"])
        assert not env["shown"] and dlg.is_building and dlg.sent == 1
        assert 0 < dlg.done_rows < dlg.total_rows and dlg.progress.value() < 100
        assert not dlg.output_buttons[1].isEnabled()
        release.set()
        wait_for(lambda: not dlg.factory and not dlg.is_building)
        assert dlg.progress.value() == 100 and dlg.sent == dlg.pages > 3
        assert len(outputs) == len(dlg.parts)
        for path, (_, count, _) in zip(outputs, dlg.parts):
            doc = QPdfDocument(None)
            doc.load(str(path))
            assert doc.pageCount() == count
            del doc
        dlg.forward.click()
        assert dlg.current == 1 and dlg.document.pageCount() == 2
        dlg.back.click()
        assert dlg.current == 0
        combined = tmp_path / "full.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(combined), ""))
        dlg.save_pdf()
        wait_for(lambda: not dlg.saving)
        doc = QPdfDocument(None)
        doc.load(str(combined))
        assert doc.pageCount() == dlg.pages
        assert all(f"صفحة {n+1}" in doc.getAllText(n).text() for n in range(dlg.pages))
    finally:
        release.set()
        dlg.reject()
        dlg.deleteLater()
        assert _pool().waitForDone(10000)
