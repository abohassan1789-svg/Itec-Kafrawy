"""طباعة تقرير المخزن (النموذج ١ «الجدول الكامل») على قاعدة مؤقتة."""
import pytest

from app.services.company_service import CompanyService
from app.ui.common import messages
from app.ui.screens import warehouse_report_screen as ui
from tests.helpers import check_print_guards, intercept_statement_preview, preview_pages, render_pages
from tests.test_stock_ledger import D3, D5, buy, env  # noqa: F401
from tests.test_warehouse_report import other_unit_item, populate, qapp  # noqa: F401


@pytest.fixture
def shown(monkeypatch):
    errors = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: errors.append(str(exc)))
    return errors


@pytest.fixture
def screen(env, qapp, shown):
    CompanyService(env["db"]).seed_logo()
    s = ui.WarehouseReportScreen(populate(env), today=D5)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_button_prints_screen_state(screen, env, shown, monkeypatch):
    checked = []

    def inspect(dlg):
        size = dlg.document.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        txt = dlg.document.getAllText(0).text()
        for value in ("تقرير المخزن", "01/03/2026", "05/03/2026", "كل المخازن", "الوارد", "المنصرف", "مشتريات",
                      "مرتجع مبيعات", "كابل نحاس", "127.125", "الأرصدة متطابقة", "أمين المخزن", "صفحة 1",
                      "رصيد أول المدة", "إجمالي الوارد", "2 صنف"):
            assert value in txt, value
        assert "افتتاحي" not in txt   # عمود «افتتاحي داخل الفترة» مخفي لما مفيهوش حركة، زي الشاشة
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, shown
    # الفلاتر والأعمدة بتتثبت وقت الضغط حتى لو الشاشة اتغيّرت والملف لسه بيتجهز.
    screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["branch"]))
    screen.set_column_visible("fake_dispatch", False)
    dlg = screen._make_preview()
    screen.warehouse_combo.setCurrentIndex(0)
    screen.set_column_visible("fake_dispatch", True)
    txt = "\n".join(preview_pages(dlg))
    assert "مخزن الفرع" in txt and "وهمي" not in txt and "9" in txt
    screen.stock_combo.setCurrentIndex(screen.stock_combo.findData("statement"))
    screen.item_edit.set_value(env["item"])
    txt = "\n".join(preview_pages(screen._make_preview()))
    assert "بيان" in txt and "كابل نحاس" in txt and "مفتاح" not in txt and "18" in txt


def test_units_opening_many_pages_and_empty(screen, env, tmp_path):
    buy(env, 20, 7, 20, D3, it=other_unit_item(env["db"]))
    screen.run()
    txt = "\n".join(render_pages(screen, env["db"], tmp_path / "units.pdf"))
    assert "صنف بوحدة مختلفة" in txt and txt.count("الإجمالي") == 2 and "2 وحدات" in txt
    req = screen._make_print_request()
    res = screen.service.report(**req.filters)
    row = res["rows"][0]
    res["rows"] = [dict(row, code=f"ITM{n:04d}", name=("BEGIN " if n == 7 else "") + "كابل ألومنيوم مسلح " * (
        10 if n == 7 else 1) + ("END" if n == 7 else "")) for n in range(90)]
    out = render_pages(screen, env["db"], tmp_path / "many.pdf", res)
    assert len(out) >= 3 and all(f"صفحة {n}" in p for n, p in enumerate(out, 1))
    assert "الأرصدة متطابقة" in out[-1] and not any("أمين المخزن" in p for p in out[:-1])
    assert "رصيد أول المدة" in out[0] and "رصيد أول المدة" not in out[1]
    joined = "\n".join(out)
    assert "BEGIN" in joined and "END" in joined and "0089ITM" in joined
    empty = render_pages(screen, env["db"], tmp_path / "empty.pdf", dict(res, rows=[], totals=[]))
    assert len(empty) == 1 and "مفيش أرصدة أو حركات" in empty[0]


def test_permissions_logo_cancel_and_failure(screen, shown, monkeypatch, tmp_path):
    check_print_guards(screen, shown, monkeypatch, tmp_path)
