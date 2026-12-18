"""طباعة حركة التحويلات بين المخازن (النموذج ١ «تفاصيل الحركة») على قاعدة مؤقتة."""
import pytest
from PySide6.QtCore import Qt

from app.printing.arial import WIDTH
from app.printing.stock_transfer_report import _StockTransfers
from app.services.company_service import CompanyService
from app.ui.screens import stock_transfer_report_screen as ui
from tests.helpers import check_print_guards, intercept_statement_preview, preview_pages, render_pages
from tests.test_stock_transfer_report import sample
from tests.test_stock_transfers import D3, env, qapp  # noqa: F401


@pytest.fixture
def screen(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    svc = sample(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)   # الشاشة صفحة بسطر واحد والطباعة بكل السطور
    s = ui.StockTransferReportScreen(svc, today=D3)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_layout_widths_and_shade_per_transfer():
    table = _StockTransfers.__new__(_StockTransfers)
    table.rows = [dict(id=9), dict(id=9), dict(id=7), dict(id=5), dict(id=5)]
    table.layout([(k, "") for k, _ in ui.StockTransferReportScreen.COLUMNS])
    assert abs(sum(table.widths) - WIDTH) < .01 and table.widths[6] == max(table.widths)
    assert table.alt == [False, False, True, False, False] and table._label_span() == 7
    table.layout([(k, "") for k in ("transfer_no", "item", "unit", "base_qty")])
    assert abs(sum(table.widths) - WIDTH) < .01 and table._label_span() == 2


def test_button_prints_screen_state(screen, env, monkeypatch):
    checked = []
    assert len(screen.result["rows"]) == 1 and screen.print_button.isEnabled()

    def inspect(dlg):
        size = dlg.document.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        txt = dlg.document.getAllText(0).text()
        for value in ("حركة التحويلات بين المخازن", "01/03/2026", "03/03/2026", "من: كل المخازن",
                      "إلى: كل المخازن", "كل التحويلات", "كل الأصناف", "كابل نحاس", "مفتاح", "مخزن الفرع",
                      "بيان", "3.125", "24", "36", "عدد التحويلات", "سطور التحويل", "3 تحويل", "4 سطر",
                      "المرسل", "المستلم", "الإجمالي", "بين مخزنين حقيقيين", "أمين المخزن", "صفحة 1",
                      "كل كمية محسوبة مرة واحدة"):
            assert value in txt, value
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, env["shown"]
    # الفلاتر والأعمدة بتتثبت وقت الضغط حتى لو الشاشة اتغيّرت والملف لسه بيتجهز.
    screen.target_combo.setCurrentIndex(screen.target_combo.findData(env["branch"]))
    screen.set_column_visible("to_kind", False)
    dlg = screen._make_preview()
    screen.target_combo.setCurrentIndex(0)
    screen.set_column_visible("to_kind", True)
    txt = "\n".join(preview_pages(dlg))
    assert "إلى: مخزن الفرع" in txt and "1 تحويل" in txt and "2 سطر" in txt
    assert "المستلم" not in txt and "المرسل" in txt and "مفتاح" in txt and "بيان" not in txt
    screen.item_edit.set_value(env["item2"])
    screen.stock_combo.setCurrentIndex(screen.stock_combo.findData("wh"))
    txt = "\n".join(preview_pages(screen._make_preview()))
    assert "مفتاح" in txt and "كابل نحاس" not in txt and "بين مخزنين حقيقيين" in txt and "1 سطر" in txt


def test_many_pages_and_empty(screen, env, tmp_path):
    req = screen._make_print_request()
    res = screen.service.report(**req.filters)
    assert req.filters["page_size"] is None and len(res["rows"]) == 4
    rows = []
    for n in range(120):
        for line in range(3):
            row = dict(res["rows"][line % 2 + 2], id=n, code=f"ITM{n:04d}")
            if n == 7 and line == 1:
                row["name"] = "BEGIN " + "كابل ألومنيوم مسلح " * 10 + "END"
            rows.append(row)
    out = render_pages(screen, env["db"], tmp_path / "many.pdf", dict(res, rows=rows))
    assert len(out) >= 3 and all(f"صفحة {n}" in p for n, p in enumerate(out, 1))
    assert "أمين المخزن" in out[-1] and not any("أمين المخزن" in p for p in out[:-1])
    assert "عدد التحويلات" in out[0] and "عدد التحويلات" not in out[1]
    assert all("كود الصنف / الاسم" in p for p in out)
    joined = "\n".join(out)
    assert "BEGIN" in joined and "END" in joined and "0119ITM" in joined
    empty = render_pages(screen, env["db"], tmp_path / "empty.pdf",
                         dict(res, rows=[], totals=[], documents=0, items=0, count=0,
                              routes=dict.fromkeys(res["routes"], 0)))
    assert len(empty) == 1 and "مفيش تحويلات مطابقة" in empty[0] and "0 تحويل" in empty[0]


def test_permissions_logo_cancel_and_failure(screen, env, monkeypatch, tmp_path):
    check_print_guards(screen, env["shown"], monkeypatch, tmp_path)
