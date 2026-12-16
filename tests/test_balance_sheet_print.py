"""الميزانية العمومية من زر الطباعة إلى PDF باستخدام قاعدة الاختبار."""
import re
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
from tests.test_balance_sheet import Y1, account, entry, env, leaf_amounts, make_screen, one, qapp, tb_amounts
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


def pages(dlg, env):
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and dlg.output_allowed()
        return [dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount())]
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_button_matches_trial_balance_ratios_and_profit(screen, env, monkeypatch):
    assert leaf_amounts(screen.result) == tb_amounts(env["db"], Y1)[0]
    checked = []

    def inspect(dlg):
        doc = dlg.document
        assert doc.pageCount() == 1
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        text = doc.getAllText(0).text()
        assert "الكود الأصول الرصيد" in text and "الكود الخصوم وحقوق الملكية الرصيد" in text
        for value in ("الميزانية العمومية", "31/12/2026", "قبل قيد الإقفال", "الحسابات الرئيسية",
                      "إجمالي الأصول", "إجمالي الخصوم وحقوق الملكية", "متوازنة", "صافي ربح سنة 2026",
                      "122,500.00", "68,000.00", "54,500.00", "66,000.00", "6,500.00", "(1,500.00)",
                      "(3,000.00)", "3.36", "3.25", "2.71", "55.5%", "44.5%", "1101", "سنوات سابقة"):
            assert value in text, value
        assert "110101" not in text and "40.8%" not in text
        checked.append(True)

    assert hasattr(screen, "print_button") and screen.print_button.isEnabled()
    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, env["shown"]


def test_freezes_date_columns_level_and_expanded_groups(screen, env):
    screen.pct_check.click()
    screen.toggle_group(next(r["group"] for r in screen.table.rows if r["code"] == "1101"))
    dlg = screen._make_preview()
    screen.set_column_visible("code", False)
    screen.set_level(1)
    screen.set_date(date(2025, 12, 31))
    txt = "".join(pages(dlg, env))
    assert "110101" in txt and "110201" not in txt and "40.8%" in txt and "31/12/2026" in txt
    sections, = pages(screen._make_preview(), env)
    assert "الأقسام" in sections and "31/12/2025" in sections and "51,000.00" in sections
    assert "الكود" not in sections and "1101" not in sections and "البنوك" not in sections


def test_closing_moves_profit_to_retained(screen, env):
    from app.services.year_closing_service import YearClosingService

    db = env["db"]
    YearClosingService(db).close_year(one(db, "SELECT id FROM core.fiscal_years WHERE year_code='2025'"))
    screen.set_date(date(2025, 12, 31))
    before, = pages(screen._make_preview(), env)
    screen.closing_check.click()
    after, = pages(screen._make_preview(), env)
    assert "صافي ربح سنة 2025" in before and "صافي ربح" not in after
    assert "بعد قيد الإقفال" in after and "الأرباح المحتجزة" in after and "1,000.00" in after
    assert "51,000.00" in before and "51,000.00" in after


def test_new_loss_empty_and_failed_query(screen, env, monkeypatch):
    entry(env["db"], Y1, "مصروف", [("5202", 10000, 0), ("110201", 0, 10000)])
    text, = pages(screen._make_preview(), env)
    assert "صافي خسارة" in text and "(3,500.00)" in text and "112,500.00" in text
    screen.set_date(date(2024, 1, 1))
    empty, = pages(screen._make_preview(), env)
    assert "لا توجد" in empty and "122,500.00" not in empty

    def fail(**kwargs):
        raise BusinessError("فشل جلب الأرصدة")

    monkeypatch.setattr(screen.service, "statement", fail)
    screen.run()
    assert screen.result is None and not screen.print_button.isEnabled()


def test_permission_recheck_before_preview_and_save(screen, env, tmp_path, monkeypatch):
    view, export = "rep.balance_sheet.view", "rep.balance_sheet.export"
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
    screen.set_date(date(2025, 12, 31))
    assert "1,000.00" in pages(screen._make_preview(), env)[0]


def test_all_accounts_early_page_single_read_save_and_print(screen, env, monkeypatch, tmp_path):
    db = env["db"]
    codes = [f"11018{i:02}" for i in range(42)]
    for code in codes:
        account(db, code, "نقدية فرع", "1101", "asset", "dr", "current")
    entry(db, Y1, "تمويل", [(code, 100, 0) for code in codes] + [("34", 0, 4200)])
    screen.run()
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
        assert logos == [1, *range(1, doc.pageCount() + 1)]
        texts = [doc.getAllText(i).text() for i in range(doc.pageCount())]
        seen = []
        leaves = leaf_amounts(screen.result)
        carried = 0
        for i, page in enumerate(texts):
            assert "كل الحسابات" in page and "الخصوم وحقوق الملكية" in page
            if i:
                assert any("منقول" in line and f"{carried:,.2f}" in line for line in page.splitlines())
            carried += sum(leaves[k] for k in re.findall(r"(?m)^(1\d{3,}) ", page) if k in leaves)
            seen.extend(re.findall(r"11018\d\d", page))
        assert seen == codes
        assert carried == screen.result["totals"]["assets"]
        assert all("126,700.00" in page for page in texts)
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
    account = next(row for row in result["rows"] if row["code"] == "110101")
    account["amount"] = 1739
    account["name"] = "نقدية فرع " * 600 + " END"
    path = tmp_path / "wrapped.pdf"
    path.write_bytes(req.render(result, CompanyService(env["db"]), req.columns, **req.options))
    doc = QPdfDocument(screen)
    doc.load(str(path))
    try:
        content = "\n".join(doc.getAllText(i).text() for i in range(doc.pageCount()))
        assert doc.pageCount() >= 3 and "تابع" in content and "END" in content
        assert "110101" not in content
        assert sum("1,739.00" in line for line in content.splitlines() if "منقول" not in line) == 1
    finally:
        doc.close()


def test_multiline_reference_does_not_overflow_or_stall(screen):
    from app.printing.arial import register
    from app.printing.balance_sheet import BODY, _Side, _height

    register()
    row = next(r for r in screen.result["rows"] if r["code"] == "110101")
    row = dict(row, name="ح" + "\n"*30 + "آخر البيان")
    side = _Side("assets", [row], {"name", "amount"}, 3, lambda: None)
    for index, page in enumerate(side.pages()):
        assert index < 4
        assert sum(_height(r, lines) for r, lines, _, _ in page) <= BODY


def test_long_code_wraps_without_shrinking_or_losing_digits(screen, env, monkeypatch):
    from app.printing import balance_sheet

    row = next(r for r in screen.result["rows"] if r["code"] == "1101")
    row["code"] = "12345678901234567890"
    original, lines = balance_sheet.text, []

    def capture(pdf, x, y, value, *args, **kwargs):
        if value.isdigit() and len(value) >= 8:
            lines.append(value)
        original(pdf, x, y, value, *args, **kwargs)

    monkeypatch.setattr(balance_sheet, "text", capture)
    req = screen._make_print_request()
    req.render(screen.result, CompanyService(env["db"]), req.columns, **req.options)
    assert len(lines) == 2 and "".join(lines) == row["code"]


def test_grand_totals_align_even_with_fewer_sections(screen, env, monkeypatch):
    from app.printing import balance_sheet

    bottoms = []
    original = balance_sheet._Report.cell

    def capture(report, right, y, w, h, bg, fg, lines, *args, **kwargs):
        if bg == balance_sheet.NAVY and lines == ["122,500.00"]:
            bottoms.append(y+h)
        original(report, right, y, w, h, bg, fg, lines, *args, **kwargs)

    monkeypatch.setattr(balance_sheet._Report, "cell", capture)
    screen.set_level(1)
    req = screen._make_print_request()
    req.render(screen.result, CompanyService(env["db"]), req.columns, **req.options)
    assert len(bottoms) == 2 and bottoms[0] == pytest.approx(bottoms[1])
