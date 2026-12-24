"""اختبارات طباعة المبيعات من شاشة Qt وبيانات تجريبية على PostgreSQL."""
from datetime import date
from threading import get_ident

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.security.session import SESSION
from app.printing import trade_report
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.fake_dispatch_service import FakeDispatchService
from app.services.sales_invoice_service import SalesInvoiceService
from app.services.sales_report_service import SalesReportService
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens import sales_report_screen as ui
from tests.helpers import intercept_statement_preview
from tests.test_sales_report import env, make_screen, qapp, set_year
from tests.test_statement_preview import wait_for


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


def preview_text(screen, env):
    dialog = screen._make_preview()
    try:
        wait_for(lambda: not dialog.is_building or env["shown"])
        assert not env["shown"] and dialog.output_allowed()
        return "\n".join(dialog.document.getAllText(i).text() for i in range(dialog.document.pageCount()))
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_button_from_page_two_saves_all_sales_and_rechecks_permission(opened, env, tmp_path, monkeypatch, request):
    s = opened
    view, export = "rep.sales_report.view", "rep.sales_report.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    s = make_screen(env)
    request.addfinalizer(s.deleteLater)
    set_year(s)
    assert hasattr(s, "print_button") and s.print_button.isEnabled()
    s._go_page(2)
    assert s.result["pages"] == 4
    saved = tmp_path / "sales.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
    checked = []

    def inspect(dialog):
        doc = dialog.document
        assert doc.pageCount() == 1
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        text = doc.getAllText(0).text()
        assert "تقرير المبيعات والمرتجعات" in text and "العميل" in text and "المورد" not in text
        assert all(v in text for v in ("1,026.00", "171.00", "-205.20", "570.00", "359.80", "3,570.00"))
        assert text.count("3,929.80") == 2 and "410.40" not in text
        assert "التكلفة" not in text and "الربح" not in text and "2,320.00" not in text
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


def test_unaccounted_dispatch_separate_from_net_cost_and_profit(opened, env):
    s = opened
    s.fake_check.setChecked(True)
    for key in ("cost", "profit", "discount"):
        s.set_column_visible(key, True)
    text = preview_text(s, env)
    assert "مؤثر على الحسابات" in text and "كمية فقط" in text
    assert text.count("410.40") == 2 and text.count("3,929.80") == 2
    assert text.rfind("410.40") > text.rfind("3,929.80")
    assert all(v in text for v in ("1,100.00", "2,320.00", "-120.00", "-60.00"))
    s.drafts_check.setChecked(True)
    text = preview_text(s, env)
    assert "مسودة" in text and "1,138.86" in text
    assert text.count("5,068.66") == 2 and "2,320.00" in text
    s.noe_check.setChecked(True)
    text = preview_text(s, env)
    assert "410.40" not in text and "171.00" not in text and "2,848.86" in text


def test_converted_dispatch_shows_reference_without_counting_twice(opened, env):
    s = opened
    converted = FakeDispatchService(env["db"]).convert_to_invoice(env["fd"]["OUT"])
    draft = env["db"].fetch_value("SELECT draft_no FROM sales.sales_invoices WHERE id=%s", [converted["invoice_id"]])
    s.kind_combo.setCurrentIndex(s.kind_combo.findData("fake"))
    s.customer_edit.set_value(env["cust"])
    text = preview_text(s, env)
    assert f"مسودة {draft}" in text and "كمية فقط" in text and "خارج الصافي" in text
    assert text.count("410.40") == 2 and "171.00" not in text
    assert "العميل" not in dict(s.shown_columns()).values()
    s.customer_edit.set_value(0)
    text = preview_text(s, env)
    assert "171.00" in text and "581.40" not in text and "410.40" in text


def test_wide_sales_keep_short_electronic_number_and_summary_together(opened, env, monkeypatch):
    s = opened
    for key, _ in s.COLUMNS:
        s.set_column_visible(key, True)
    s.fake_check.setChecked(True)
    labels = []
    draw = trade_report.text

    def record(pdf, x, y, value, *args, **kwargs):
        labels.append(value)
        draw(pdf, x, y, value, *args, **kwargs)

    monkeypatch.setattr(trade_report, "text", record)
    text = preview_text(s, env)
    assert "EG-26020101" in labels
    assert text.count("3,929.80") == 2  # بطاقة واحدة وإجمالي واحد في نفس الصفحة
    s.noe_check.setChecked(True)
    assert "شامل الصرف الوهمي" not in preview_text(s, env)


def test_cancel_missing_logo_reopen_and_return_only(opened, env, monkeypatch):
    dlg = opened._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = opened._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert "شعار" in env["shown"].pop() and not failed.output_allowed()
        failed.deleteLater()
    opened.kind_combo.setCurrentIndex(opened.kind_combo.findData("return"))
    text = preview_text(opened, env)
    assert text.count("-205.20") == 3 and "تالف" in text and "171.00" not in text


def test_columns_filters_empty_and_unresolved_lookup(opened, env):
    s = opened
    for edit in (s.customer_edit, s.item_edit, s.category_edit, s.project_edit):
        edit.setText("NO-SUCH-KEY")
        edit.editingFinished.emit()
        assert edit.currentData() is None
        with pytest.raises(BusinessError):
            s._make_print_request()
        edit.set_value(0)
    for key, _ in ui.COLUMNS_ALL:
        s.set_column_visible(key, True)
    req = s._make_print_request()
    assert req.columns == tuple(ui.COLUMNS_ALL)
    text = preview_text(s, env)
    assert "USD" in text and "2,320.00" in text and "التكلفة" in text
    s.customer_edit.set_value(env["cust"])
    s.project_edit.set_value(env["prj"])
    s.item_edit.set_value(env["cable"])
    s.category_edit.set_value(env["panel"])
    for combo, value in ((s.warehouse_combo, env["main"]), (s.kind_combo, "sale"),
                         (s.stock_combo, "invoice"), (s.pay_combo, "credit")):
        combo.setCurrentIndex(combo.findData(value))
    s.find_edit.setText("PO-1")
    req = s._make_print_request()
    assert req.filters == dict(s.filters(), page=1, page_size=None) and "customer" not in dict(req.columns)
    text = preview_text(s, env)
    assert "1,026.00" in text and "228.00" not in text and "300.00" in text
    for key, _ in ui.COLUMNS_ALL:
        if key != "item":
            s.set_column_visible(key, False)
    assert list(dict(s._make_print_request().columns)) == ["item"]
    assert "كابل" in preview_text(s, env)
    s.find_edit.setText("NO-RESULT")
    s.run()
    assert s.print_button.isEnabled() and "لا توجد" in preview_text(s, env)


def test_progressive_sale_carry_ignores_quantity_only_dispatch(opened, env, monkeypatch, tmp_path):
    s = opened
    day = date(2026, 11, 3)
    prices = range(7000, 7058)
    SalesInvoiceService(env["db"]).save_draft(None, {
        "invoice_date": day, "customer_id": env["cust"], "currency_code": "EGP", "due_date": day,
        "warehouse_id": env["main"],
        "lines": [{"item_id": env["service_item"], "qty": 2, "unit_price": p} for p in prices]}, post=True)
    calls, early = [], []
    report, receive = SalesReportService.report, StatementPreview.set_pdf

    def fetch(self, *args, **kwargs):
        if kwargs.get("page_size", 1) is None:
            calls.append((get_ident(), self.db))
        return report(self, *args, **kwargs)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    monkeypatch.setattr(SalesReportService, "report", fetch)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    s.fake_check.setChecked(True)
    s.set_column_visible("profit", True)
    s.run()
    assert not calls and s.result["lines"] == 66
    dlg = s._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and len(calls) == 1
        assert calls[0][0] != get_ident() and calls[0][1] is not env["db"] and calls[0][1]._conn is None
        doc = dlg.document
        assert len(early) == 1 and doc.pageCount() > 2
        assert not early[0].isNull() and early[0] == doc.render(0, QSize(1060, 750))
        seen = []
        for i in range(doc.pageCount()):
            page = doc.getAllText(i).text()
            if i:
                assert f"{3929.80 + sum(seen) * 2:,.2f}" in page
                assert f"{2320 + sum(seen) * 2:,.2f}" in page
            for p in prices:
                seen.extend([p] * page.count(f"{p:,.2f}"))
        assert seen == list(prices)
        assert "410.40" in page and f"{s.result['total']:,.2f}" in page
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
