"""اختبار طباعة الإقرار ببيانات مرحّلة في قاعدة مؤقتة."""
import re
from threading import get_ident

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.printing import vat_return
from app.printing.header import CompanyLogo
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import PermissionDenied
from app.services.vat_return_service import VatReturnService
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens.vat_return_screen import VatReturnScreen
from tests.helpers import intercept_statement_preview
from tests.test_cost_differences import D0, env, qapp
from tests.test_statement_preview import wait_for
from tests.test_vat_return import entry, invoice, line, sample


@pytest.fixture
def screen(env, qapp):
    CompanyService(env["db"]).seed_logo()
    s = VatReturnScreen(VatReturnService(env["db"]), today=D0)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def pages(dlg):
    # قارئ Qt قد يعيد بادئة المرجع بعد رقمه داخل السطر العربي.
    return [re.sub(r"(-2026-\d{4,5})([A-Z]+)", r"\2\1", dlg.document.getAllText(i).text())
            for i in range(dlg.document.pageCount())]


def read(dlg, env):
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert dlg.output_allowed(), env["shown"]
        return pages(dlg)
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_button_refreshes_and_prints_both_sides_with_review(screen, env, monkeypatch):
    assert screen.print_button.isEnabled() and not screen.result["count"]
    sample(env)
    result = screen.service.report(D0)
    checked = []

    def inspect(dlg):
        summary, docs, ledger = pages(dlg)
        for i, page in enumerate((summary, docs, ledger)):
            size = dlg.document.pagePointSize(i)
            assert 841 < size.width() < 843 and 594 < size.height() < 596
            assert screen.TITLE in page and "03/2026" in page and "كل المستندات" in page
        for key in ("output", "input", "net", "gap", "ledger"):
            assert f"{result[key]:,.2f}" in summary
        assert "فائض مدخلات" in summary and "14%" in summary
        for x in ("VAT0", "EXEMPT", "1,650.00", "2,020.00", "-28.00", "-14.00"):
            assert x in docs, (x, docs)
        assert all(x in ledger for x in ("أسباب المراجعة", "قيد يدوي", "-102.00", "-25.00"))
        for d in result["docs"]:
            assert docs.count(d["ref"]) == ledger.count(d["ref"]) == 1
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, env["shown"]


def test_month_scope_and_summary_columns_are_frozen_at_click(screen, env):
    sample(env)
    screen.scope_combo.setCurrentIndex(1)
    screen.set_column_visible("exempt", False)
    dlg = screen._make_preview()
    screen.reset()
    screen.set_column_visible("exempt", True)
    summary, docs, ledger = read(dlg, env)
    assert "جزئي" in summary and "-70.00" in summary and "-32.00" in summary
    assert "معفى" not in summary and "معفى" in docs
    assert "مصروفات" not in docs and "خارج نطاق" in ledger
    assert "معفى" in read(screen._make_preview(), env)[0]
    screen.next_button.click()
    empty, = read(screen._make_preview(), env)
    assert "04/2026" in empty and "لا توجد" in empty


def test_only_review_and_mixed_document_not_double_counted(screen, env):
    entry(env["db"], D0, "حركة يدوية", [("110601", 25, 0), ("110101", 0, 25)])
    summary, ledger = read(screen._make_preview(), env)
    assert "لا توجد" in summary and "-25.00" in summary and "حركة يدوية" in ledger
    invoice(env, "purchase", [line(env, 100), line(env, 70, code=None)])
    summary, docs, ledger = read(screen._make_preview(), env)
    assert "-14.00" in summary and "-39.00" in summary and "-25.00" in summary
    assert "70.00" not in docs and "70.00" in ledger and "بدون كود" in ledger
    assert ledger.count("-39.00") == 2  # بطاقة الدفتر وإجمالي الأثر
    assert "100.00" in docs


def test_mismatched_posted_tax_uses_ledger_and_warns(screen, env):
    db = env["db"]
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, "
               "classification, cash_flow) VALUES ('110609', 'ضريبة خاصة', "
               "(SELECT id FROM acc.accounts WHERE code='1106'),true,'asset','dr','current','op')")
    db.execute("UPDATE acc.tax_codes SET purchase_account_id=(SELECT id FROM acc.accounts WHERE code='110609') "
               "WHERE code='VAT14'")
    invoice(env, "purchase", [line(env, 100)])
    db.execute("UPDATE acc.tax_codes SET purchase_account_id=NULL WHERE code='VAT14'")
    summary, docs, review = read(screen._make_preview(), env)
    assert "راجع ربط الضريبة" in summary and "14.00" not in docs
    assert "14.00" in review and "مختلفة عن المستند" in review


def test_permissions_and_failed_screen_query_block_print(screen, env, tmp_path, monkeypatch, request):
    view, export = "rep.vat_return.view", "rep.vat_return.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    screen = VatReturnScreen(screen.service, today=D0)
    request.addfinalizer(screen.deleteLater)
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building)
        assert dlg.output_allowed()
        path = tmp_path / "blocked.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
        SESSION.reload_permissions({view})
        dlg.save_pdf()
        assert dlg.cancelled.is_set() and not path.exists()
    finally:
        dlg.reject()
        dlg.deleteLater()
    for allowed in ({view}, {export}):
        SESSION.reload_permissions(allowed)
        screen.refresh_list()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            screen._make_print_request().build(None, lambda: False)
    SESSION.reload_permissions({view, export})
    screen.run()
    assert screen.print_button.isEnabled()
    monkeypatch.setattr(screen, "filters", lambda: {"month": None})
    screen.run()
    assert screen.result is None and not screen.print_button.isEnabled()


def test_close_logo_failure_and_retry(screen, env, monkeypatch):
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
    assert "لا توجد" in read(screen._make_preview(), env)[0]


def test_long_description_keeps_reference_and_amount_once(screen, env, monkeypatch):
    invoice(env, "purchase", [line(env, "123.45")])
    result = screen.service.report(D0)
    row, = result["docs"]
    row["description"] = "بيان حركة تجريبية " * 400 + " END"
    labels, logos = [], []
    draw, stamp = vat_return.text, CompanyLogo.draw

    def capture(pdf, x, y, value, *args, **kw):
        assert 10 < y < vat_return.H - 9
        labels.append(value)
        draw(pdf, x, y, value, *args, **kw)

    def logo(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        stamp(self, pdf, *args)

    monkeypatch.setattr(vat_return, "text", capture)
    monkeypatch.setattr(CompanyLogo, "draw", logo)
    screen._make_print_request().render(result, CompanyService(env["db"]), screen.shown_columns())
    assert len(logos) > 3 and logos == list(range(1, len(logos) + 1))
    assert sum("تابع" in x and row["ref"] in x for x in labels) == len(logos)-3
    assert sum("END" in x for x in labels) == 2
    assert labels[labels.index("تفاصيل المستندات"):].count("123.45") == 4


def test_progressive_single_snapshot_carry_save_and_print(screen, env, monkeypatch, tmp_path):
    for i in range(35):
        invoice(env, "purchase", [line(env, 100)])
    result = screen.service.report(D0)
    calls, early = [], []
    repo = type(screen.service.repository)
    month, receive = repo.month, StatementPreview.set_pdf

    def fetch(self, *args):
        calls.append((get_ident(), self.db))
        return month(self, *args)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    monkeypatch.setattr(repo, "month", fetch)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and len(calls) == 1
        thread, worker = calls[0]
        assert thread != get_ident() and worker is not env["db"] and worker._conn is None
        doc = dlg.document
        assert doc.pageCount() >= 5 and early == [doc.render(0, QSize(1060, 750))]
        refs = [d["ref"] for d in result["docs"]]
        for heading in ("تفاصيل المستندات", "حركة حسابات الضريبة"):
            count = 0
            for page in pages(dlg):
                if heading not in page:
                    continue
                if count:
                    assert "منقول" in page and f"{14*count:,.2f}" in page
                for ref in refs:
                    if ref in page:
                        assert ref == refs[count] and page.count(ref) == 1
                        count += 1
            assert count == len(refs)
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
        assert output.pageCount() == doc.pageCount(), env["shown"]
        output.close()
    finally:
        dlg.reject()
        dlg.deleteLater()
