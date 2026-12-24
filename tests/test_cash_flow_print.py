"""النموذج ٢ لقائمة التدفقات من زر الشاشة على قاعدة مؤقتة."""
from threading import get_ident

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.printing.header import CompanyLogo
from app.repositories.cash_flow_repository import CashFlowRepository
from app.security.session import SESSION
from app.services.balance_sheet_service import BalanceSheetService
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.ui.common import messages
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens import cash_flow_screen as ui
from tests.helpers import intercept_statement_preview
from tests.test_cash_flow import END, env, post, qapp
from tests.test_statement_preview import wait_for


@pytest.fixture
def screen(env, qapp, monkeypatch):
    CompanyService(env.db).seed_logo()
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    monkeypatch.setattr(messages, "show_error", lambda p, t, exc: env.notes.append(str(exc)))
    s = ui.CashFlowScreen(env.svc, today=END)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def read(dlg, env):
    try:
        wait_for(lambda: not dlg.is_building or env.notes)
        assert not env.notes and dlg.output_allowed(), env.notes
        return "\n".join(dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount()))
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_print_button_from_second_page_groups_and_reconciles(screen, env, monkeypatch):
    assert hasattr(screen, "print_button") and screen.print_button.isEnabled()
    screen.next_button.click()
    assert screen.page == 2
    checked = []

    def inspect(dlg):
        doc = dlg.document
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596 and doc.pageCount() == 1
        txt = doc.getAllText(0).text()
        for value in (screen.TITLE, "01/01/2026", "31/12/2026", "صافي التدفق", "المقبوضات", "المدفوعات",
                      "795.00", "(100.00)", "150.00", "950.00", "105.00", "845.00", "1,845.00", "مطابق"):
            assert value in txt, value
        assert txt.index("أنشطة التشغيل") < txt.index("أنشطة الاستثمار") < txt.index("أنشطة التمويل")
        assert txt.index("صافي تدفقات التشغيل") < txt.index("أنشطة الاستثمار")
        assert "تحويل داخلي" not in txt and "999.00" not in txt
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, env.notes


def test_subset_is_frozen_and_does_not_change_company_totals(screen, env):
    screen.activity_combo.setCurrentIndex(screen.activity_combo.findData("inv"))
    screen.direction_combo.setCurrentIndex(screen.direction_combo.findData("out"))
    screen.account_combo.setCurrentIndex(next(i for i in range(screen.account_combo.count())
                                              if "110201" in screen.account_combo.itemText(i)))
    screen.find_edit.setText("بالتقسيط")
    assert not screen.print_button.isEnabled()
    screen.run()
    assert screen.print_button.isEnabled()
    screen.set_column_visible("description", True)
    screen.set_column_visible("receipt", False)
    screen.set_column_visible("item", False)
    dlg = screen._make_preview()
    screen.find_edit.clear()
    screen.activity_combo.setCurrentIndex(0)
    screen.set_column_visible("receipt", True)
    txt = read(dlg, env)
    for value in ("استثمار", "صرف", "110201", "أصل بالتقسيط", "إجمالي المعروض", "(100.00)",
                  "845.00", "1,845.00", "الشركة"):
        assert value in txt
    assert "المقبوضات" not in txt and "أنشطة التشغيل" not in txt and "البند" not in txt
    screen.find_edit.setText("لا توجد نتيجة")
    screen.run()
    empty = read(screen._make_preview(), env)
    assert "لا توجد حركات" in empty and "1,845.00" in empty and "أنشطة التشغيل" not in empty


def test_fx_and_opening_are_separate_from_cash_flows(screen, env):
    post(env.db, END, "تقييم", [("110201", 42), ("4101", -42)], "fx_revaluation")
    post(env.db, END, "أول المدة", [("110101", -10), ("34", 10)], "opening_balance")
    assert BalanceSheetService(env.db).statement(END)["totals"]["cash"] == 1877
    txt = read(screen._make_preview(), env)
    for value in ("أثر تقييم العملات", "تسوية افتتاحية", "42.00", "(10.00)", "32.00", "950.00",
                  "105.00", "845.00", "1,877.00"):
        assert value in txt
    screen.direction_combo.setCurrentIndex(screen.direction_combo.findData("adjustment"))
    screen.set_column_visible("item", False)
    txt = read(screen._make_preview(), env)
    assert "أنشطة التشغيل" not in txt and "42.00" in txt and "1,877.00" in txt
    assert "تسوية افتتاحية" in txt and "أثر تقييم العملات" in txt


def test_split_unknown_and_mixed_activities_are_not_dropped(screen, env):
    post(env.db, END, "قيد مركب", [("110101", -155), ("1202", 150), ("5202", 5)])
    post(env.db, END, "غير مصنف", [("110101", 20), ("34", -20)])
    post(env.db, END, "تمويل جزئي", [("110101", -90), ("2102", -10), ("1202", 60), ("5202", 40)])
    screen.from_edit.setDate(ui._qdate(END))
    screen.set_column_visible("description", True)
    txt = read(screen._make_preview(), env)
    assert txt.count("قيد مركب") == 2
    assert "مختلط" in txt and "غير مصنف" in txt and "(225.00)" in txt
    assert "1,620.00" in txt and "245.00" in txt


def test_permission_recheck_and_stale_results(screen, env, tmp_path, monkeypatch, request):
    view, export = "rep.cash_flow.view", "rep.cash_flow.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    screen = ui.CashFlowScreen(env.svc, today=END)
    request.addfinalizer(screen.deleteLater)
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env.notes)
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

    def fail(**kwargs):
        raise BusinessError("خطأ في القراءة")

    monkeypatch.setattr(screen.service, "report", fail)
    screen.run()
    assert not screen.print_button.isEnabled() and screen.result is None


def test_close_failure_and_retry(screen, env, monkeypatch):
    dlg = screen._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = screen._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert not failed.output_allowed() and "شعار" in env.notes.pop()
        failed.deleteLater()
    assert "1,845.00" in read(screen._make_preview(), env)


def test_all_columns_and_wrapped_reference(screen, env, tmp_path):
    for key, _ in screen.COLUMNS:
        screen.set_column_visible(key, True)
    req = screen._make_print_request()
    result = env.svc.report(**req.filters)
    line = next(r for r in result["rows"] if r["kind"] == "line")
    line["description"] = "تحصيل دفعة " * 450 + " END"
    path = tmp_path / "wrap.pdf"
    path.write_bytes(req.render(result, CompanyService(env.db), req.columns, **req.options))
    doc = QPdfDocument(screen)
    doc.load(str(path))
    try:
        pages = [doc.getAllText(i).text() for i in range(doc.pageCount())]
        assert len(pages) >= 3 and all("تابع" in t and "01" in t for t in pages[1:-1])
        assert "END" in "".join(pages)
        assert all("الحساب المقابل" in t and "المستند" in t for t in pages)
        amounts = [ln for page in pages for ln in page.splitlines()
                   if "800.00" in ln and "منقول" not in ln and "صافي تدفقات التشغيل" not in ln]
        assert len(amounts) == 1 and amounts[0].count("800.00") == 2  # قبض وصافي نفس الحركة
        assert "01/03/2026" in "".join(pages) or "01/03 " in "".join(pages)
    finally:
        doc.close()


def test_large_activity_single_query_carries_preview_save_and_print(screen, env, monkeypatch, tmp_path):
    for i in range(52):
        post(env.db, END, f"دفعة {i}", [("110101", 7), ("4101", -7)])
    screen.from_edit.setDate(ui._qdate(END))
    assert screen.result["matches"] == 52
    early, calls, logos = [], [], []
    fetch, receive, stamp = CashFlowRepository.movements, StatementPreview.set_pdf, CompanyLogo.draw

    def movements(self, params, days, opening, limit, offset, tx):
        calls.append((get_ident(), tx.cursor.connection, limit, offset))
        return fetch(self, params, days, opening, limit, offset, tx)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    def logo(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        stamp(self, pdf, *args)

    monkeypatch.setattr(CashFlowRepository, "movements", movements)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    monkeypatch.setattr(CompanyLogo, "draw", logo)
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env.notes)
        assert not env.notes and len(calls) == 1
        thread, connection, limit, offset = calls[0]
        assert thread != get_ident() and limit is None and offset == 0
        assert connection is not env.db.connection() and connection.closed
        doc = dlg.document
        assert doc.pageCount() >= 3 and early == [doc.render(0, QSize(1060, 750))]
        assert logos == list(range(1, doc.pageCount() + 1))
        count = 0
        for i in range(doc.pageCount()):
            page = doc.getAllText(i).text()
            assert "التشغيل" in page and "رقم القيد" in page
            if i:
                assert any("منقول" in ln and f"{count*7:,.2f}" in ln for ln in page.splitlines())
            count += page.count("7.00 7.00")
        assert count == 52 and "364.00" in page and "2,209.00" in page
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


def test_many_adjustments_have_their_own_headers_and_carry(screen, env):
    post(env.db, END, "تسوية", [("110101", 11)]*35 + [("34", -385)], "opening_balance")
    screen.direction_combo.setCurrentIndex(screen.direction_combo.findData("adjustment"))
    screen.set_column_visible("balance", False)
    screen.set_column_visible("account", False)
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env.notes)
        doc = dlg.document
        assert doc.pageCount() > 1
        count = 0
        for i in range(doc.pageCount()):
            page = doc.getAllText(i).text()
            assert "رقم القيد" in page and "قيمة التسوية" in page
            assert "الحساب النقدي" not in page and "صافي التدفق " not in page
            if i:
                assert any("منقول" in ln and f"{11*count:,.2f}" in ln for ln in page.splitlines())
            count += page.count("تسوية افتتاحية")
        assert count == 35 and "385.00" in page and "2,230.00" in page
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_single_adjustment_with_extra_columns_has_labels(screen, env):
    post(env.db, END, "تقييم البنك", [("110201", 52), ("4101", -52)], "fx_revaluation")
    for key, _ in screen.COLUMNS:
        screen.set_column_visible(key, True)
    txt = read(screen._make_preview(), env)
    assert "قيمة التسوية" in txt and "نوع التسوية" in txt and "تقييم البنك" in txt


def test_multiline_account_caption_only_changes_display(screen, env):
    i = next(i for i in range(screen.account_combo.count()) if "110201" in screen.account_combo.itemText(i))
    screen.account_combo.setItemText(i, "110201 " + "\n"*15 + "البنك")
    screen.account_combo.setCurrentIndex(i)
    txt = read(screen._make_preview(), env)
    assert "110201" in txt and "البنك" in txt and "1,845.00" in txt
