"""ربط طباعة المشتريات من شاشة Qt وقاعدة مؤقتة."""
import re
from concurrent.futures import CancelledError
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
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.purchase_report_service import PurchaseReportService
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens import purchases_report_screen as ui
from tests.helpers import intercept_statement_preview
from tests.test_purchases_report import env, make_screen, qapp, set_year
from tests.test_statement_preview import wait_for


def page_text(document, index):
    # Qt بيرجع البادئة بعد الرقم في السطر العربي حتى لو الرسم بالترتيب الصحيح.
    return re.sub(r"(-\d{4}-\d+)(PUR|PRT)", r"\2\1", document.getAllText(index).text())


@pytest.fixture
def opened(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    screen = make_screen(env)
    try:
        set_year(screen)
        yield screen
    finally:
        screen.close()
        screen.deleteLater()
        qapp.processEvents()


def test_button_full_period_save_and_permission_recheck(opened, env, tmp_path, monkeypatch, request):
    s = opened
    view, export = "rep.purchases_report.view", "rep.purchases_report.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    s = make_screen(env)
    request.addfinalizer(s.deleteLater)
    set_year(s)
    assert s.print_button.isEnabled() and s.result["pages"] == 3
    s._go_page(2)
    saved = tmp_path / "purchases.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
    checked = []

    def inspect(dialog):
        doc = dialog.document
        assert doc.pageCount() == 1
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        text = page_text(doc, 0)
        assert all(env["no"][k] in text for k in ("A", "B", "C", "S", "RET"))
        assert env["no"]["OLD"] not in text and "999.00" not in text
        assert all(value in text for value in ("-205.20", "3,420.00", "338.80", "3,964.00"))
        assert text.count("3,758.80") == 2
        dialog.save_pdf()
        assert saved.read_bytes() == dialog.data
        SESSION.reload_permissions({view})
        assert not dialog.output_allowed()
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    s.print_button.click()
    assert checked, env["shown"]
    for permissions in ({view}, {export}):
        SESSION.reload_permissions(permissions)
        s.update_extra_buttons()
        assert not s.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            s._make_print_request().build(None, lambda: False)


def test_filters_and_columns_captured_before_screen_changes(opened, env, monkeypatch):
    s = opened
    s.supplier_edit.set_value(env["sup"])
    s.item_edit.set_value(env["cable"])
    s.category_edit.set_value(env["panel"])
    s.project_edit.set_value(env["prj"])
    for combo, value in ((s.warehouse_combo, env["main"]), (s.kind_combo, "purchase"),
                         (s.stock_combo, "invoice"), (s.pay_combo, "credit")):
        combo.setCurrentIndex(combo.findData(value))
    s.find_edit.setText("DL-1")
    s.set_column_visible("discount", True)
    s.set_column_visible("e_invoice_no", True)
    req = s._make_print_request()
    assert req.filters == dict(s.filters(), page=1, page_size=None)
    assert "supplier" not in dict(req.columns)
    s.find_edit.clear()
    s.supplier_edit.set_value(0)
    s.reset_columns()
    labels = capture(monkeypatch)
    assert req.build(None, lambda: False).startswith(b"%PDF")
    assert "EG-24020101" in labels and "100.00" in labels
    assert "1,026.00" in labels and "228.00" not in labels and env["no"]["RET"] not in labels
    assert "PRJ-P" in " ".join(labels) and "DL-1" in " ".join(labels)


def capture(monkeypatch):
    labels = []
    original = trade_report.text

    def record(pdf, x, y, value, *args, **kwargs):
        assert 10 < y < trade_report.H - 9
        labels.append(value)
        original(pdf, x, y, value, *args, **kwargs)

    monkeypatch.setattr(trade_report, "text", record)
    return labels


def test_drafts_missing_numbers_long_row_and_hidden_fields(opened, env, monkeypatch):
    s = opened
    s.noe_check.setChecked(True)
    s.drafts_check.setChecked(True)
    s.set_column_visible("fc", True)
    s.set_column_visible("doc_no", False)
    req = s._make_print_request()
    result = s.service.report(**req.filters)
    assert result["lines"] == 3 and result["return"]["docs"] == 0
    row = next(r for r in result["rows"] if r.get("is_draft"))
    row.update(item_name="BEGIN " + "اختبار الالتفاف " * 950 + " END", doc_no="HIDDENREF")
    labels = capture(monkeypatch)
    logos = []
    draw = CompanyLogo.draw

    def stamp(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        draw(self, pdf, *args)

    monkeypatch.setattr(CompanyLogo, "draw", stamp)
    req.render(result, CompanyService(env["db"]), req.columns, **req.options)
    assert len(logos) > 1 and logos == list(range(1, len(logos) + 1))
    assert any("تابع" in line and "20/02/2026" in line for line in labels)
    content = " ".join(labels)
    assert "HIDDENREF" not in content and "BEGIN" in content and "END" in content and "USD" in content
    assert labels.count("1,138.86") == 1
    assert f"{result['total']:,.2f}" in labels


def test_columns_empty_return_only_and_invalid_scope(opened, env, monkeypatch):
    s = opened
    for edit in (s.supplier_edit, s.item_edit, s.category_edit, s.project_edit):
        edit.setText("UNKNOWN-CODE")
        edit.editingFinished.emit()
        with pytest.raises(BusinessError):
            s._make_print_request()
        edit.set_value(0)
    labels = capture(monkeypatch)
    for key, _ in ui.COLUMNS_ALL:
        s.set_column_visible(key, True)
    req = s._make_print_request()
    assert req.columns == tuple(ui.COLUMNS_ALL)
    req.build(None, lambda: False)
    assert "EG-24020101" in labels and "USD" in " ".join(labels) and "PRJ-P" in labels
    s.kind_combo.setCurrentIndex(s.kind_combo.findData("return"))
    labels.clear()
    s._make_print_request().build(None, lambda: False)
    assert labels.count("-205.20") == 3  # بطاقة الصافي، سطر المرتجع، إجمالي الجدول
    assert env["no"]["RET"] in labels and "180.00" in labels
    for key, _ in ui.COLUMNS_ALL:
        if key != "item":
            s.set_column_visible(key, False)
    req = s._make_print_request()
    assert list(dict(req.columns)) == ["item"]
    assert req.build(None, lambda: False).startswith(b"%PDF")
    s.find_edit.setText("NO-MATCH")
    s.run()
    assert s.print_button.isEnabled() and not s.result["lines"]
    s._make_print_request().build(None, lambda: False)
    assert any("لا توجد" in line for line in labels)
    s.find_edit.setText("كلمة " * 1500)
    with pytest.raises(BusinessError):
        s._make_print_request().build(None, lambda: False)


def test_unposted_invoice_keeps_number_and_explicit_draft_label(opened, env, monkeypatch):
    from app.printing.reports import visual

    PurchaseInvoiceService(env["db"]).unpost(env["inv"]["S"])
    opened.drafts_check.setChecked(True)
    opened.find_edit.setText(env["no"]["S"])
    labels = capture(monkeypatch)
    opened._make_print_request().build(None, lambda: False)
    assert env["no"]["S"] in labels and visual("مسودة") in labels


def test_cancel_missing_logo_and_reopen(opened, env, monkeypatch):
    s = opened
    with pytest.raises(CancelledError):
        s._make_print_request().build(None, lambda: True)
    dlg = s._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = s._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert "شعار" in env["shown"][-1] and not failed.output_allowed()
        failed.deleteLater()
    dlg = s._make_preview()
    try:
        wait_for(lambda: not dlg.is_building)
        assert dlg.output_allowed()
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_multiple_pages_one_read_carry_and_print(opened, env, tmp_path, monkeypatch):
    s = opened
    day = date(2026, 11, 4)
    prices = [7000 + i for i in range(58)]
    invoice = PurchaseInvoiceService(env["db"]).save_draft(None, {
        "invoice_date": day, "supplier_id": env["sup"], "currency_code": "EGP", "due_date": day,
        "lines": [{"item_id": env["service_item"], "qty": 2, "unit_price": price} for price in prices]}, post=True)
    number = env["db"].fetch_value("SELECT invoice_no FROM purch.purchase_invoices WHERE id=%s", [invoice])
    calls, early = [], []
    report, receive = PurchaseReportService.report, StatementPreview.set_pdf

    def fetch(self, *args, **kwargs):
        if kwargs.get("page_size", 1) is None:
            calls.append((get_ident(), self.db))
        return report(self, *args, **kwargs)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    monkeypatch.setattr(PurchaseReportService, "report", fetch)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    s.supplier_edit.set_value(env["sup"])
    s.find_edit.setText(number)
    s.run()
    assert not calls and s.result["lines"] == len(prices)
    dlg = s._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and len(calls) == 1
        assert calls[0][0] != get_ident() and calls[0][1] is not env["db"] and calls[0][1]._conn is None
        doc = dlg.document
        assert len(early) == 1 and doc.pageCount() > 2
        assert not early[0].isNull() and early[0] == doc.render(0, QSize(1060, 750))
        pages = [page_text(doc, i) for i in range(doc.pageCount())]
        seen = []
        for i, page in enumerate(pages):
            assert page.count(number) == 2  # البحث ورقم المستند عند بداية الصفحة
            if i:
                assert f"{sum(seen) * 2:,.2f}" in page
            seen.extend(p for p in prices if f"{p:,.2f}" in page)
        assert seen == prices and all(" ".join(pages).count(f"{p:,.2f}") == 1 for p in prices)
        assert f"{s.result['total']:,.2f}" in pages[-1]
        path = tmp_path / "printed.pdf"
        writer = QPdfWriter(str(path))
        writer.setResolution(96)
        print_document(doc, writer)
        del writer
        printed = QPdfDocument(dlg)
        printed.load(str(path))
        assert printed.pageCount() == doc.pageCount()
        printed.close()
    finally:
        dlg.reject()
        dlg.deleteLater()
