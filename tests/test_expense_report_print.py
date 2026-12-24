"""طباعة المصروفات من شاشة Qt بقاعدة مؤقتة."""
import re
from datetime import date
from threading import get_ident

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.printing import trade_report
from app.printing.header import CompanyLogo
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.expense_service import ExpenseService
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens import expense_report_screen
from tests.helpers import intercept_statement_preview
from tests.test_expense_report import env, make_screen, qapp, set_year
from tests.test_statement_preview import wait_for


@pytest.fixture
def screen(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    monkeypatch.setattr(expense_report_screen, "PAGE_SIZE", 2)
    s = make_screen(env)
    try:
        assert s.print_button.isEnabled()
        set_year(s)
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def preview_text(screen, env):
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and dlg.output_allowed()
        return dlg.document.getAllText(0).text()
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_button_whole_period_and_permissions(screen, env, monkeypatch, request):
    view, export = "rep.expenses_report.view", "rep.expenses_report.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    screen = make_screen(env)
    request.addfinalizer(screen.deleteLater)
    set_year(screen)
    assert screen.result["pages"] == 2
    screen._go_page(2)
    assert screen.print_button.isEnabled()
    checked = []

    def inspect(dlg):
        doc = dlg.document
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        text = doc.getAllText(0).text()
        assert screen.TITLE in text and "كل الأنواع" in text and "رقم المصروف" in text
        assert all(x in text for x in ("1,140.00", "300.00", "4,900.00", "140.00"))
        assert text.count("6,340.00") == text.count("11,340.00") == 2
        assert text.count("5,000.00") == 3
        assert all(x not in text for x in ("3301", "USD", "2025", "77.00", "دفعات"))
        SESSION.reload_permissions({view})
        assert not dlg.output_allowed()
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, env["shown"]
    for granted in ({view}, {export}):
        SESSION.reload_permissions(granted)
        screen.update_extra_buttons()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            screen._make_print_request().build(None, lambda: False)


def test_type_project_currency_tax_drafts_and_columns(screen, env):
    s = screen
    for key, _ in s.COLUMNS:
        s.set_column_visible(key, True)
    s.drafts_check.setChecked(True)
    assert s._make_print_request().columns == tuple(s.COLUMNS)
    text = preview_text(s, env)
    assert all(x in text for x in ("مسودة", "77.00", "11,417.00", "11,277.00", "3301", "USD", "100.00"))
    s.type_edit.set_value(env["cars"])
    assert "expense_type" in dict(s._make_print_request().columns)
    text = preview_text(s, env)
    assert "الأنواع الفرعية" in text and "5,200.00" in text
    s.type_edit.set_value(env["repair"])
    s.source_combo.setCurrentIndex(s.source_combo.findData(f"treasury:{env['usd_box']}"))
    s.currency_combo.setCurrentIndex(s.currency_combo.findData("USD"))
    s.project_edit.set_value(env["prj2"])
    s.find_edit.setText("MCC")
    req = s._make_print_request()
    assert req.filters == dict(s.filters(), page=1, page_size=None)
    assert "expense_type" not in dict(req.columns)
    dlg = s._make_preview()
    try:
        s.vat_check.setChecked(True)
        s.set_column_visible("amount_fc", False)
        wait_for(lambda: not dlg.is_building or env["shown"])
        text = dlg.document.getAllText(0).text()
        assert all(x in text for x in ("صيانة سيارات فرعي", "USD", "100.00", "49", "4,900.00"))
    finally:
        dlg.reject()
        dlg.deleteLater()
    for key, _ in s.COLUMNS:
        if key != "doc_no":
            s.set_column_visible(key, False)
    assert list(dict(s._make_print_request().columns)) == ["doc_no"]
    assert "لا توجد مصروفات" in preview_text(s, env)
    for edit in (s.type_edit, s.project_edit):
        edit.setText("UNKNOWN-CODE")
        edit.editingFinished.emit()
        with pytest.raises(BusinessError):
            s._make_print_request()
        edit.set_value(0)


def test_split_description_keeps_reference_and_carries_tax_once(screen, env, monkeypatch):
    screen.vat_check.setChecked(True)
    for key in ("net", "vat"):
        screen.set_column_visible(key, True)
    screen.set_column_visible("doc_date", False)
    req = screen._make_print_request()
    result = screen.service.report(**req.filters)
    assert result["docs"] == 1 and result["with_vat"]
    row = result["rows"][0]
    row["description"] = "مصروف كهرباء " * 350 + " END"
    labels, logos = [], []
    draw, stamp = trade_report.text, CompanyLogo.draw

    def capture(pdf, x, y, value, *args, **kw):
        assert 10 < y < trade_report.H - 9
        labels.append(value)
        draw(pdf, x, y, value, *args, **kw)

    def logo(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        stamp(self, pdf, *args)

    monkeypatch.setattr(trade_report, "text", capture)
    monkeypatch.setattr(CompanyLogo, "draw", logo)
    req.render(result, CompanyService(env["db"]), req.columns, **req.options)
    pages = len(logos)
    assert pages > 1 and logos == list(range(1, pages + 1))
    assert sum("تابع" in x and row["doc_no"] in x for x in labels) == pages - 1
    assert "END" in " ".join(labels)
    # مبلغ السطر مرة والمنقول في كل صفحة تالية والإجمالي مرة، بخلاف البطاقات.
    assert labels.count("1,000.00") == pages + 1
    assert labels.count("140.00") == 2 * pages + 1
    assert labels.count("1,140.00") == 3 * pages + 1


def test_cancel_failure_and_retry(screen, env, monkeypatch):
    dlg = screen._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = screen._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert "شعار" in env["shown"].pop() and not failed.output_allowed()
        failed.deleteLater()
    screen.kind_combo.setCurrentIndex(screen.kind_combo.findData("bank"))
    screen.source_combo.setCurrentIndex(screen.source_combo.findData(f"bank:{env['bank']}"))
    text = preview_text(screen, env)
    assert "5,000.00" in text and "6,340.00" not in text


def test_progressive_single_read_save_and_print(screen, env, monkeypatch, tmp_path):
    expenses = ExpenseService(env["db"])
    for i in range(42):
        expenses.save_draft(None, dict(expense_date=date(2026, 11, 3), expense_type_id=env["fuel"],
                            source_kind="treasury", treasury_id=env["box"], amount="13",
                            description=f"TEST{i:04d}", alloc_mode="none"), post=True)
    calls, early = [], []
    service = type(screen.service)
    report, receive = service.report, StatementPreview.set_pdf

    def fetch(self, *args, **kwargs):
        if kwargs.get("page_size", 1) is None:
            calls.append((get_ident(), self.db))
        return report(self, *args, **kwargs)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    saved, printed = tmp_path / "saved.pdf", tmp_path / "printed.pdf"

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
    monkeypatch.setattr(service, "report", fetch)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    screen.find_edit.setText("TEST")
    screen.run()
    assert not calls and screen.result["pages"] == 21
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and len(calls) == 1
        thread, db = calls[0]
        assert thread != get_ident() and db is not env["db"] and db._conn is None
        doc = dlg.document
        assert doc.pageCount() > 2 and early == [doc.render(0, QSize(1060, 750))]
        identifiers = []
        for i in range(doc.pageCount()):
            text = doc.getAllText(i).text()
            if i:
                assert f"{13 * len(identifiers):,.2f}" in text
            normalized = re.sub(r"(\d{4})TEST", r"TEST\1", text)
            ids = re.findall(r"TEST(\d{4})", normalized)
            assert text.count("13.00") == len(ids)
            identifiers.extend(ids)
        assert identifiers == [f"{i:04d}" for i in range(42)]
        assert text.count("546.00") == 3
        dlg.save_pdf()
        assert saved.read_bytes() == dlg.data
        writer = QPdfWriter(str(printed))
        writer.setResolution(96)
        print_document(doc, writer)
        del writer
        assert not env["shown"] and printed.exists()
        output = QPdfDocument(dlg)
        output.load(str(printed))
        assert output.pageCount() == doc.pageCount()
        output.close()
    finally:
        dlg.reject()
        dlg.deleteLater()
