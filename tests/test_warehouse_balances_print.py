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
from tests.test_stock_valuation import layered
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


def test_every_price_under_its_item(screen, env, tmp_path):
    """صف ملوّن لكل صنف بإجمالياته وتحته سطر لكل سعر، والفاتورة والبيان جنب بعض."""
    from app.printing.warehouse_balances import price_lines

    layered(env)
    screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["main"]))
    rows = screen.service.report(D5, warehouse_id=env["main"])["rows"]
    keys = {k + s for k in ("invoice", "statement") for s in ("", "_cost", "_value")}
    for row in rows:
        group, *prices = price_lines([row], keys)
        assert group["group"] and all(group[k] == row[k] for k in ("name", "unit", "ending", "value"))
        assert len(prices) == max(len(row["invoice_costs"]), len(row["statement_costs"]))
        for kind in ("invoice", "statement"):
            assert [(p[kind], p[kind + "_cost"], p[kind + "_value"]) for p in prices if kind in p] == [
                (c["qty"], c["cost"], c["value"]) for c in row[kind + "_costs"]]
        assert not any({"ending", "value", "group"} & p.keys() for p in prices)
    # السعر المستخبي من «⚙ الأعمدة» مابيتفصّلش، وصنف من غير رصيد صف واحد.
    assert all("statement" not in p for p in price_lines(rows, keys - {"statement_cost"}) if not p.get("group"))
    assert len(price_lines([dict(rows[0], invoice_costs=[], statement_costs=[])], keys)) == 1
    txt = "\n".join(render_pages(screen, env["db"], tmp_path / "prices.pdf"))
    assert "سعران" not in txt and "أسعار" not in txt and "2 صنف" in txt
    shown = price_lines(rows, keys)
    assert txt.count("كابل نحاس") == sum(line["name"] == "كابل نحاس" for line in shown)     # الاسم قدام كل سعر


def test_long_names_wrap_and_groups_stay_with_their_prices(screen, env, tmp_path):
    """الاسم الطويل بيتلف في الصف الملوّن وقدام كل سعر، وصف الصنف مابيتسابش لوحده آخر الصفحة."""
    from app.printing import warehouse_balances as printing
    from app.printing.landscape import BOTTOM, H

    layered(env)
    screen.refresh_screen()
    req = screen._make_print_request()
    res = screen.service.report(**req.filters)
    long = "BEGIN " + "كابل ألومنيوم مسلح معزول " * 6 + "END"
    res["rows"] = [dict(res["rows"][0], code=f"ITM{n:04d}", name=long if n % 7 == 3 else f"صنف {n}") for n in range(60)]
    drawn = []
    draw_row, show_page = printing._WarehouseBalances._row, printing._WarehouseBalances._header

    class Spy(printing._WarehouseBalances):
        def _header(self, page):
            drawn.append([])
            show_page(self, page)

        def _row(self, y, index):
            bottom = draw_row(self, y, index)
            drawn[-1].append((bool(self.rows[index].get("group")), self.rows[index]["code"], y - bottom))
            assert bottom >= H - BOTTOM - 1
            return bottom

    printing._WarehouseBalances, original = Spy, printing._WarehouseBalances
    try:
        out = render_pages(screen, env["db"], tmp_path / "long.pdf", res)
    finally:
        printing._WarehouseBalances = original
    assert len(out) > 3 and sum(len(p) for p in drawn) == len(printing.price_lines(res["rows"], {"invoice_cost", "statement_cost"}))
    for page in drawn:
        assert not page or not page[-1][0]                       # صف الصنف ومعاه سعر واحد على الأقل
    heights = {h for page in drawn for group, code, h in page if code == "ITM0003"}
    assert min(heights) > 30 and "\n".join(out).count("BEGIN") == "\n".join(out).count("END") > 9


def test_hidden_prices_keep_one_row_and_progress_counts_the_printed_lines(screen, env, tmp_path):
    from types import SimpleNamespace

    from app.printing import batches
    from app.printing.warehouse_balances import price_lines

    layered(env)
    screen.refresh_screen()

    def progress(name):
        store = SimpleNamespace(done=0, total=0)
        token = batches.active.set(store)
        try:
            return "\n".join(render_pages(screen, env["db"], tmp_path / name)), store
        finally:
            batches.active.reset(token)

    rows = screen.result["rows"]
    _, store = progress("prices.pdf")
    assert store.done == store.total == len(price_lines(rows, {"invoice_cost", "statement_cost"})) > len(rows)
    for key in ("invoice_cost", "statement_cost"):
        screen.set_column_visible(key, False)
    txt, store = progress("flat.pdf")
    # العدد هنا بيتساب للي بدأ الطباعة: «ترتيب الكميات» و«الراكدة» بيرسموا جدول لكل وحدة في نفس الملف.
    assert (store.done, store.total) == (len(rows), 0)
    assert txt.count("كابل نحاس") == 1 and "سعر" not in txt.replace("سعر تكلفتها", "")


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
