"""طباعة أرصدة مخزن (بتصميم «جدول المخازن»: فاتورة وبيان ثم الرصيد) على قاعدة مؤقتة."""
import pytest
from PySide6.QtPdf import QPdfDocument

from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.warehouse_balances_service import WarehouseBalancesService
from app.ui.common import messages
from app.ui.screens import warehouse_balances_screen as ui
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
    populate(env)
    s = ui.WarehouseBalancesScreen(WarehouseBalancesService(env["db"]), today=D5)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def name_of(env, wh):
    return env["db"].fetch_value("SELECT name_ar FROM inv.warehouses WHERE id=%s", [wh])


def test_button_prints_screen_state(screen, env, shown, monkeypatch):
    checked = []
    main = name_of(env, env["main"])

    def inspect(dlg):
        size = dlg.document.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        txt = dlg.document.getAllText(0).text()
        for value in ("أرصدة مخزن", "05/03/2026", main, "فاتورة وبيان", "كل الأصناف", "كل الوحدات", "التكلفة",
                      "كابل نحاس", "96", "18", "114", "1,140.00", "1,171.88", "إجمالي القيمة بالجنيه", "رصيد بيان",
                      "الأرصدة مطابقة", "أمين المخزن", "صفحة 1", "2 صنف", "القيمة = الكمية"):
            assert value in txt, value
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, shown
    # الفلاتر والأعمدة بتتثبت وقت الضغط حتى لو الشاشة اتغيّرت والملف لسه بيتجهز.
    screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["branch"]))
    screen.set_column_visible("invoice_cost", False)
    screen.set_column_visible("statement_cost", False)
    dlg = screen._make_preview()
    screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["main"]))
    screen.set_column_visible("invoice_cost", True)
    screen.set_column_visible("statement_cost", True)
    txt = "\n".join(preview_pages(dlg))
    assert "مخزن الفرع" in txt and "التكلفة" not in txt and "9" in txt and "القيمة" in txt
    screen.stock_combo.setCurrentIndex(screen.stock_combo.findData("statement"))
    screen.item_edit.set_value(env["item"])
    txt = "\n".join(preview_pages(screen._make_preview()))
    assert "بيان" in txt and "كابل نحاس" in txt and "1 صنف" in txt and "18" in txt
    assert "الوارد من أول السنة" in txt and "رصيد فاتورة" not in txt


def test_cost_only_with_permission_and_real_warehouse(screen, env, tmp_path):
    full = list(ui.WarehouseBalancesScreen.COLUMNS)
    real = "\n".join(render_pages(screen, env["db"], tmp_path / "real.pdf"))
    assert "التكلفة" in real and "1,171.88" in real
    # الصلاحية اتشالت: الخدمة مابترجعش تكلفة، والطباعة ماتطبعش أعمدتها حتى لو اتطلبت.
    svc = screen.service
    SESSION.start({"id": SESSION.user_id}, {svc.PERM + ".view", svc.PERM + ".export"})
    screen.run()
    req = screen._make_print_request()
    path = tmp_path / "hidden.pdf"
    path.write_bytes(req.render(svc.report(**req.filters), CompanyService(env["db"]), full, **req.options))
    hidden = "\n".join(render_pages(screen, env["db"], tmp_path / "hidden2.pdf"))
    doc = QPdfDocument(screen)
    doc.load(str(path))
    forced = "\n".join(doc.getAllText(i).text() for i in range(doc.pageCount()))
    for txt in (hidden, forced):
        assert "التكلفة" not in txt and "1,171.88" not in txt and "القيمة" not in txt and "114" in txt
    screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["virtual"]))
    virtual = "\n".join(render_pages(screen, env["db"], tmp_path / "virtual.pdf"))
    assert "مخزن وهمي" in virtual and "التكلفة" not in virtual


def test_units_mismatch_many_pages_and_empty(screen, env, tmp_path):
    other = other_unit_item(env["db"])
    buy(env, 20, 7, 20, D3, it=other)
    screen.refresh_screen()
    txt = "\n".join(render_pages(screen, env["db"], tmp_path / "units.pdf"))
    assert "صنف بوحدة مختلفة" in txt and txt.count("الإجمالي •") == 2 and "2 وحدات" in txt
    screen.item_edit.set_value(env["item"])
    unit = env["db"].fetch_value("SELECT unit_id FROM inv.items WHERE id=%s", [other])
    screen.unit_combo.setCurrentIndex(screen.unit_combo.findData(unit))
    mismatch = render_pages(screen, env["db"], tmp_path / "mismatch.pdf")
    assert len(mismatch) == 1 and "وحدة الصنف مختلفة" in mismatch[0]
    screen.reset()
    req = screen._make_print_request()
    res = screen.service.report(**req.filters)
    row = res["rows"][0]
    res["rows"] = [dict(row, code=f"ITM{n:04d}", name=("BEGIN " if n == 7 else "") + "كابل ألومنيوم مسلح " * (
        10 if n == 7 else 1) + ("END" if n == 7 else "")) for n in range(90)]
    out = render_pages(screen, env["db"], tmp_path / "many.pdf", res)
    assert len(out) >= 3 and all(f"صفحة {n}" in p for n, p in enumerate(out, 1))
    assert "الأرصدة مطابقة" in out[-1] and not any("أمين المخزن" in p for p in out[:-1])
    assert "عدد الأصناف" in out[0] and "عدد الأصناف" not in out[1]
    joined = "\n".join(out)
    assert "BEGIN" in joined and "END" in joined and "0089ITM" in joined
    empty = render_pages(screen, env["db"], tmp_path / "empty.pdf", dict(res, rows=[], totals=[]))
    assert len(empty) == 1 and "مفيش أصناف مطابقة" in empty[0]


def test_permissions_logo_cancel_and_failure(screen, shown, monkeypatch, tmp_path):
    check_print_guards(screen, shown, monkeypatch, tmp_path)
