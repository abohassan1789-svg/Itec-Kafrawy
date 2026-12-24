"""طباعة تقارير السندات من شاشة Qt بقاعدة مؤقتة."""
import re
from datetime import date
from decimal import Decimal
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
from app.services.voucher_service import VoucherService
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens import payment_report_screen, receipt_report_screen
from tests import test_payment_report, test_receipt_report
from tests.helpers import intercept_statement_preview
from tests.test_payment_report import env as payment_env, qapp
from tests.test_receipt_report import env as receipt_env
from tests.test_statement_preview import wait_for


@pytest.fixture(params=["payment", "receipt"])
def opened(request, monkeypatch, qapp):
    kind = request.param
    env = request.getfixturevalue(kind + "_env")
    if kind == "payment":
        ui, fixture, party, key = payment_report_screen, test_payment_report, "supplier", "sup"
    else:
        ui, fixture, party, key = receipt_report_screen, test_receipt_report, "customer", "cust"
    CompanyService(env["db"]).seed_logo()
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    s = fixture.make_screen(env)
    try:
        fixture.set_year(s)
        yield s, env, kind, party, key
    finally:
        s.close()
        s.deleteLater()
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


def test_button_uses_whole_period_and_rechecks_permissions(opened, monkeypatch, tmp_path, request):
    s, env, kind, party, key = opened
    view, export = (f"rep.{kind}_vouchers_report.{action}" for action in ("view", "export"))
    SESSION.start({"id": SESSION.user_id}, {view, export})
    fixture = test_payment_report if kind == "payment" else test_receipt_report
    s = fixture.make_screen(env)
    request.addfinalizer(s.deleteLater)
    fixture.set_year(s)
    assert hasattr(s, "print_button") and s.print_button.isEnabled()
    assert s.result["pages"] == 2
    s._go_page(2)
    path = tmp_path / "vouchers.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
    checked = []

    def inspect(dialog):
        doc = dialog.document
        assert doc.pageCount() == 1
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        text = doc.getAllText(0).text()
        assert s.TITLE in text and ("المورد" if kind == "payment" else "العميل") in text
        assert "خزنة · الخزينة" not in text and "بنك · البنك" not in text
        assert "دفعات مقدمة غير موزعة" in text
        assert all(v in text for v in ("1,140.00", "1,000.00", "300.00", "4,900.00", "730.00"))
        assert text.count("7,340.00") == 2 and text.count("6,340.00") == 2
        assert "3301" not in text and "77.00" not in text and "2025" not in text
        dialog.save_pdf()
        assert path.read_bytes() == dialog.data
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


def test_currency_advance_drafts_and_single_party(opened):
    s, env, kind, party, key = opened
    s.adv_check.setChecked(True)
    s.drafts_check.setChecked(True)
    s.set_column_visible("advance", True)
    text = preview_text(s, env)
    assert text.count("1,377.00") == 2 and "430.00" in text and "807.00" in text and "مسودة" in text
    s.adv_check.setChecked(False)
    s.drafts_check.setChecked(False)
    for k, _ in s.COLUMNS:
        s.set_column_visible(k, True)
    req = s._make_print_request()
    assert req.columns == tuple(s.COLUMNS)
    text = preview_text(s, env)
    assert "3301" in text and "USD" in text and "49" in text and "100.00" in text
    edit = getattr(s, party + "_edit")
    edit.set_value(env[key])
    assert party not in dict(s._make_print_request().columns)
    s.kind_combo.setCurrentIndex(s.kind_combo.findData("bank"))
    s.source_combo.setCurrentIndex(s.source_combo.findData(f"bank:{env['bank']}"))
    assert s.filters()["bank_account_id"] == env["bank"]
    text = preview_text(s, env)
    assert "430.00" in text and "1,140.00" not in text and "4,900.00" not in text
    s.kind_combo.setCurrentIndex(0)
    s.source_combo.setCurrentIndex(0)
    s.currency_combo.setCurrentIndex(s.currency_combo.findData("EGP"))
    s.project_edit.set_value(env["prj"])
    s.find_edit.setText("3301")
    request = s._make_print_request()
    assert request.filters == dict(s.filters(), page=1, page_size=None)
    text = preview_text(s, env)
    assert "1,140.00" in text and "430.00" not in text
    for k, _ in s.COLUMNS:
        if k != "doc_no":
            s.set_column_visible(k, False)
    assert list(dict(s._make_print_request().columns)) == ["doc_no"]
    s.find_edit.setText("NO-MATCH")
    s.run()
    assert s.print_button.isEnabled() and "لا توجد" in preview_text(s, env)
    for field in (edit, s.project_edit):
        field.setText("UNKNOWN-CODE")
        field.editingFinished.emit()
        with pytest.raises(BusinessError):
            s._make_print_request()
        field.set_value(0)


def test_continuation_wraps_invoices_without_duplicating_amount(opened, monkeypatch):
    s, env, *_ = opened
    s.set_column_visible("invoices", True)
    s.set_column_visible("fx_diff", True)
    s.set_column_visible("doc_date", False)
    s.find_edit.setText("3301")
    req = s._make_print_request()
    result = s.service.report(**req.filters)
    line = result["rows"][0]
    line["invoices"] = " · ".join(f"REF-{i:04d}" for i in range(200))
    line["description"] = "سداد عن توريدات " * 400 + " END"
    line["fx_diff"] = Decimal("-43.21")
    line["is_draft"] = True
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
    assert len(logos) > 1 and logos == list(range(1, len(logos) + 1))
    assert sum("تابع" in v and line["doc_no"] in v for v in labels) == len(logos) - 1
    text = " ".join(labels)
    assert all(text.count(f"REF-{i:04d}") == 1 for i in range(200)) and "END" in text
    assert labels.count("1,140.00") == 3 * len(logos) + 1  # بطاقتان والسطر أو المنقول، ثم الإجمالي
    assert "-43.21" in labels


def test_cancel_error_and_reopen(opened, monkeypatch):
    s, env, *_ = opened
    dlg = s._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = s._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert "شعار" in env["shown"].pop() and not failed.output_allowed()
        failed.deleteLater()
    assert "7,340.00" in preview_text(s, env)


def test_progressive_single_read_carry_and_print(opened, monkeypatch, tmp_path):
    s, env, kind, party, key = opened
    vouchers = VoucherService(kind, env["db"])
    for i in range(42):
        vouchers.save_draft(None, dict(voucher_date=date(2026, 11, 3), party_id=env[key],
                            source_kind="treasury", treasury_id=env["box"], amount="13",
                            description=f"TEST{i:04d}", currency_code="EGP", allocations=[]), post=True)
    calls, early = [], []
    service = type(s.service)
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

    monkeypatch.setattr(service, "report", fetch)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    s.find_edit.setText("TEST")
    s.run()
    assert not calls and s.result["docs"] == 42
    dlg = s._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and len(calls) == 1
        assert calls[0][0] != get_ident() and calls[0][1] is not env["db"] and calls[0][1]._conn is None
        doc = dlg.document
        assert len(early) == 1 and doc.pageCount() > 2
        assert not early[0].isNull() and early[0] == doc.render(0, QSize(1060, 750))
        count = 0
        pages = []
        for i in range(doc.pageCount()):
            page = doc.getAllText(i).text()
            if i:
                assert f"{13 * count:,.2f}" in page
            count += page.count("13.00")
            pages.append(page)
        # Qt يرجع أحيانًا أرقام الكود قبل الحروف داخل السطر العربي.
        content = re.sub(r"(\d{4})TEST", r"TEST\1", " ".join(pages))
        assert count == 42 and all(content.count(f"TEST{i:04d}") == 1 for i in range(42))
        assert pages[-1].count("546.00") >= 2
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
