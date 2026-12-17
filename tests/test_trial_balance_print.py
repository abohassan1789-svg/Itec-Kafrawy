"""طباعة ميزان المراجعة (النموذج ١ مع البطاقات) على قاعدة مؤقتة."""
import pytest
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.printing import trial_balance as tb
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.trial_balance_report_service import add_totals, display
from app.ui.screens import trial_balance_report_screen as ui
from tests.helpers import intercept_statement_preview
from tests.test_statement_preview import wait_for
from tests.test_trial_balance import FEB, Y1, env, qapp  # noqa: F401
from tests.test_trial_balance_report import setup_report


@pytest.fixture
def screen(env, qapp):
    CompanyService(env["db"]).seed_logo()
    s = ui.TrialBalanceReportScreen(setup_report(env), today=Y1)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def pages(dlg):
    try:
        wait_for(lambda: not dlg.is_building or dlg.cancelled.is_set())
        assert dlg.output_allowed()
        return [dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount())]
    finally:
        dlg.reject()
        dlg.deleteLater()


def render(screen, env, tmp_path, result=None, **changes):
    req = screen._make_print_request()
    result = result or screen.service.report(**req.filters)
    path = tmp_path / "tb.pdf"
    path.write_bytes(req.render(result, CompanyService(env["db"]), req.columns, **{**req.options, **changes}))
    doc = QPdfDocument(screen)
    doc.load(str(path))
    return [doc.getAllText(i).text() for i in range(doc.pageCount())]


@pytest.mark.parametrize("heights", [[], [19] * 3, [19] * 60, [19, 80, 19] * 15, [31] * 21, [400], [19] * 19])
def test_pages_fit_carry_and_tail(heights):
    first, later = tb.TABLE_TOP + tb.CARDS_HEIGHT + tb.HEAD, tb.TABLE_TOP + tb.HEAD
    asked = []

    def height(i):
        asked.append(i)
        return heights[i]

    pages = tb.paginate(height, len(heights), first, later)
    if len(heights) > 40:
        next(pages)
        assert max(asked) < 30   # أول صفحة مابتقيسش صفوف التقرير كله
    result = [*tb.paginate(heights.__getitem__, len(heights), first, later)]
    assert [last for *_, last in result] == [False] * (len(result) - 1) + [True]
    assert result[0][0] == 0 and result[-1][1] == len(heights)
    assert all(a[1] == b[0] for a, b in zip(result, result[1:]))
    for n, (start, end, _) in enumerate(result):
        used = (first if not n else later + tb.CARRY) + sum(heights[start:end])
        last = n == len(result) - 1
        if end - start > 1 or (last and start == end):
            assert used + (tb.TAIL if last else tb.CARRY) <= tb.BOTTOM


def test_carry_rows_add_up_to_totals(env):
    res = setup_report(env).report(FEB, Y1)
    for level in range(1, 5):
        for expanded in ((), res["customer_path"], display(res, level)["branches"]):
            for kw in dict(), dict(keyword="إضافي"), dict(account_type="asset"), dict(show_zero=True):
                view = display(res, level, expanded, **kw)
                rows = [r for r in view["rows"] if tb.counted(r)]
                assert add_totals(rows) == view["totals"], (level, kw)


def test_button_prints_screen_state(screen, env, monkeypatch):
    checked = []

    def inspect(dlg):
        doc = dlg.document
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        txt = doc.getAllText(0).text()
        for value in ("ميزان المراجعة", "01/01/2026", "31/12/2026", "المستوى 2 من الدليل", "ميزان الشركة متوازن",
                      "قبل قيد الإقفال", "أول المدة", "آخر المدة", "إعداد", "اعتماد", "صفحة 1",
                      "عميل إضافي", "1103"):
            assert value in txt, value
        assert "المجاميع" not in txt
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, env["shown"]
    # الاختيارات تتثبت وقت الضغط حتى لو الشاشة اتغيّرت والملف لسه بيتجهز.
    screen.set_column_visible("td", True)
    screen.set_level(1)
    dlg = screen._make_preview()
    screen.set_column_visible("td", False)
    screen.set_level(3)
    screen.closed.setChecked(True)
    txt = "\n".join(pages(dlg))
    assert "المجاميع" in txt and "المستوى 1 من الدليل" in txt and "قبل قيد الإقفال" in txt
    assert "عميل إضافي" not in txt
    txt = "\n".join(pages(screen._make_preview()))
    assert "المستوى 3 من الدليل" in txt and "بعد قيد الإقفال" in txt


def test_filters_empty_and_many_pages(screen, env, tmp_path):
    screen.types.setCurrentIndex(screen.types.findData("asset"))
    screen.find_edit.setText("غير موجود")
    txt = "\n".join(render(screen, env, tmp_path))
    assert "مفيش حسابات" in txt and "الأصول" in txt and "بحث «غير موجود»" in txt
    assert "إجمالي الحسابات المعروضة" in txt
    screen.types.setCurrentIndex(0)
    screen.find_edit.clear()
    screen.zero.setChecked(True)
    screen.set_level(1)
    screen.expand_all()
    req = screen._make_print_request()
    res = screen.service.report(**req.filters)
    leaf = next(a for a in res["accounts"].values() if a["is_leaf"] and a["code"] == "110101")
    leaf["name"] = "BEGIN " + "خزينة الفرع الرئيسي " * 12 + "END"
    out = render(screen, env, tmp_path, res)
    assert len(out) >= 3
    assert all("يرحل لصفحة" in p for p in out[:-1]) and all("منقول من صفحة" in p for p in out[1:])
    assert all(f"صفحة {n}" in p for n, p in enumerate(out, 1))
    assert "إجمالي ميزان المراجعة" in out[-1] and "إجمالي ميزان المراجعة" not in "".join(out[:-1])
    joined = "\n".join(out)
    assert "BEGIN" in joined and "END" in joined and "مع الحسابات الصفرية" in joined


def test_permissions_logo_cancel_and_failure(screen, env, monkeypatch, tmp_path):
    view, export = "rep.trial_balance_report.view", "rep.trial_balance_report.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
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
