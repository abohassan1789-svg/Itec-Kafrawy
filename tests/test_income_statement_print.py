"""قائمة الدخل من زر الطباعة إلى PDF باستخدام قاعدة الاختبار."""
from datetime import date
from threading import get_ident

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.printing.header import CompanyLogo
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from tests.helpers import intercept_statement_preview
from tests.test_income_statement import Y0, Y1, entry, env, make_screen, one, qapp, tb_profit
from tests.test_statement_preview import wait_for


@pytest.fixture
def screen(env, qapp):
    CompanyService(env["db"]).seed_logo()
    s = make_screen(env)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def post_tax(db):
    parent = one(db, "SELECT id FROM acc.accounts WHERE code = '54'")
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, classification, "
               "role_code) VALUES ('5409', 'ضريبة الدخل', %s, true, 'expense', 'dr', 'finance_exp', 'income_tax')",
               [parent])
    entry(db, "2026-12-31", "ضريبة الدخل", [("5409", 500, 0), ("110201", 0, 500)])


def pages(dlg, env):
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and dlg.output_allowed()
        return [dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount())]
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_button_refreshes_tax_and_matches_trial_balance(screen, env, monkeypatch):
    assert hasattr(screen, "print_button") and screen.print_button.isEnabled()
    assert not screen.result["has_tax"]
    post_tax(env["db"])
    assert tb_profit(env["db"], Y0, Y1) == 3355
    seen = []

    def inspect(dlg):
        doc = dlg.document
        assert doc.pageCount() == 1
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        content = doc.getAllText(0).text()
        assert all(label in content for label in ("قائمة الدخل", "الحسابات الرئيسية", "11,500.00", "5,500.00",
                                                  "1,750.00", "3,750.00", "3,855.00", "5409", "29.2%",
                                                  "فروق العملة", "50.00", "30.00", "80.00"))
        assert content.count("3,355.00") == 2 and "4101" not in content
        seen.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert seen, env["shown"]


def test_tax_and_final_net_stay_together_at_page_break(screen, env):
    post_tax(env["db"])
    screen.run()
    screen.toggle_group(next(row["group"] for row in screen.table.rows if row["code"] == "53"))
    output = pages(screen._make_preview(), env)
    assert len(output) == 2
    assert "5409" in output[-1] and "ضريبة الدخل" in output[-1]
    assert "3,355.00" in output[-1] and "فروق العملة" in output[-1]
    assert "منقول" in output[-1] and "3,855.00" in output[-1]


def test_freezes_expanded_groups_and_hidden_columns(screen, env):
    group = next(row["group"] for row in screen.table.rows if row["code"] == "41")
    screen.toggle_group(group)
    screen.set_column_visible("pct", False)
    dlg = screen._make_preview()
    screen.set_level(1)
    screen.set_column_visible("code", False)
    screen.set_column_visible("pct", True)
    content = "".join(pages(dlg, env))
    assert "4101" in content and "4102" in content and "5201" not in content
    assert "%" not in content and "3,855.00" in content and "ضريبة الدخل" not in content
    summary = "".join(pages(screen._make_preview(), env))
    assert "الأقسام" in summary and "الكود" not in summary and "12,000.00" not in summary
    assert "33.5%" in summary and "105.00" in summary


def test_filters_empty_loss_no_sales_and_invalid_lookups(screen, env):
    screen.show_period(Y0, Y1, env["cc_b"], env["prj"])
    dlg = screen._make_preview()
    screen.show_period(Y0, Y1, env["cc_a"])
    content = "".join(pages(dlg, env))
    assert "توريد المصنع" in content and "مركز ب" in content and "3,250.00" in content
    assert "فروق العملة" not in content
    loss = "".join(pages(screen._make_preview(), env))
    assert "صافي الخسارة" in loss and "(1,500.00)" in loss and "0.0%" not in loss
    screen.show_period(Y0, Y1, env["cc_a"], env["prj"])
    assert "لا توجد" in pages(screen._make_preview(), env)[0]
    for edit in (screen.cc_edit, screen.project_edit):
        edit.setText("UNKNOWN")
        edit.editingFinished.emit()
        with pytest.raises(BusinessError):
            screen._make_print_request()
        edit.set_value(0)


def test_permission_recheck_before_preview_and_save(screen, env, tmp_path, monkeypatch):
    view, export = "rep.income_statement.view", "rep.income_statement.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert dlg.output_allowed()
        target = tmp_path / "denied.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(target), ""))
        SESSION.reload_permissions({view})
        dlg.save_pdf()
        assert not target.exists() and dlg.cancelled.is_set()
    finally:
        dlg.reject()
        dlg.deleteLater()
    for granted in ({view}, {export}):
        SESSION.reload_permissions(granted)
        screen.update_extra_buttons()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            screen._make_print_request().build(None, lambda: False)


def test_cancellation_missing_logo_and_reopen(screen, env, monkeypatch):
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
    screen.show_period(date(2025, 1, 1), date(2025, 12, 31))
    assert "1,000.00" in pages(screen._make_preview(), env)[0]


def test_all_accounts_early_page_single_read_save_and_print(screen, env, monkeypatch, tmp_path):
    screen.set_level(3)
    calls, early, logos = [], [], []
    svc = type(screen.service)
    statement, receive, stamp = svc.statement, StatementPreview.set_pdf, CompanyLogo.draw

    def read(self, **kwargs):
        calls.append((get_ident(), self.db))
        return statement(self, **kwargs)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    def logo(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        stamp(self, pdf, *args)

    monkeypatch.setattr(svc, "statement", read)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    monkeypatch.setattr(CompanyLogo, "draw", logo)
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and len(calls) == 1
        thread, db = calls[0]
        assert thread != get_ident() and db is not env["db"] and db._conn is None
        doc = dlg.document
        assert doc.pageCount() > 1 and early == [doc.render(0, QSize(1060, 750))]
        assert logos == list(range(1, doc.pageCount() + 1))
        texts = [doc.getAllText(i).text() for i in range(doc.pageCount())]
        assert all("كل الحسابات" in text and "البند" in text for text in texts)
        for code in ("4101", "4102", "5201", "5202", "5301", "4301", "4304", "4302", "5401", "5404", "5402"):
            assert "".join(texts).count(code) == 1
        assert "فروق العملة" in texts[-1] and "3,855.00" in texts[-1]
        saved, printed = tmp_path / "saved.pdf", tmp_path / "printed.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        dlg.save_pdf()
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


def test_split_long_account_no_duplicate_amount_or_hidden_code(screen, env, tmp_path):
    screen.set_level(3)
    screen.set_column_visible("code", False)
    req = screen._make_print_request()
    result = screen.service.statement(**req.filters)
    account = next(row for row in result["rows"] if row["code"] == "5201")
    account["name"] = "رواتب العاملين " * 600 + " END"
    path = tmp_path / "wrapped.pdf"
    path.write_bytes(req.render(result, CompanyService(env["db"]), req.columns, **req.options))
    doc = QPdfDocument(screen)
    doc.load(str(path))
    try:
        content = "".join(doc.getAllText(i).text() for i in range(doc.pageCount()))
        assert doc.pageCount() >= 3 and "تابع" in content and "END" in content
        assert content.count("1,200.00") == 1 and "5201" not in content
    finally:
        doc.close()
