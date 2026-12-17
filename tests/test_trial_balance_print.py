"""طباعة ميزان المراجعة (النموذج ١ مع البطاقات) على قاعدة مؤقتة."""
import pytest

from app.printing import trial_balance as tb
from app.services.company_service import CompanyService
from app.services.trial_balance_report_service import add_totals, display
from app.ui.screens import trial_balance_report_screen as ui
from tests.helpers import check_print_guards, intercept_statement_preview, preview_pages, render_pages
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
    txt = "\n".join(preview_pages(dlg))
    assert "المجاميع" in txt and "المستوى 1 من الدليل" in txt and "قبل قيد الإقفال" in txt
    assert "عميل إضافي" not in txt
    txt = "\n".join(preview_pages(screen._make_preview()))
    assert "المستوى 3 من الدليل" in txt and "بعد قيد الإقفال" in txt


def test_filters_empty_and_many_pages(screen, env, tmp_path):
    screen.types.setCurrentIndex(screen.types.findData("asset"))
    screen.find_edit.setText("غير موجود")
    txt = "\n".join(render_pages(screen, env["db"], tmp_path / "tb.pdf"))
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
    out = render_pages(screen, env["db"], tmp_path / "tb.pdf", res)
    assert len(out) >= 3
    assert all("يرحل لصفحة" in p for p in out[:-1]) and all("منقول من صفحة" in p for p in out[1:])
    assert all(f"صفحة {n}" in p for n, p in enumerate(out, 1))
    assert "إجمالي ميزان المراجعة" in out[-1] and "إجمالي ميزان المراجعة" not in "".join(out[:-1])
    joined = "\n".join(out)
    assert "BEGIN" in joined and "END" in joined and "مع الحسابات الصفرية" in joined


def test_permissions_logo_cancel_and_failure(screen, env, monkeypatch, tmp_path):
    check_print_guards(screen, env["shown"], monkeypatch, tmp_path)
