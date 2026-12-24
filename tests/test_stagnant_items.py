"""الأصناف الراكدة · الأرصدة التاريخية، إعادة التوريد، والصلاحيات."""
import datetime as dt
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import Qt

from app.database.db import Tx
from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.stock_valuation_service import StockValuationService
from tests.test_fake_dispatches import D0, D1, D2, D3, data, env, item, line, qapp, to_virtual
from tests.helpers import render_pages
from tests.test_stock_ledger import S, buy, post, sell


def service(e):
    from app.services.stagnant_items_service import StagnantItemsService
    return StagnantItemsService(e["db"])


def later(day, n):
    return day + dt.timedelta(days=n)


def sample(e):
    buy(e, 1, 70, 15, D0)
    sell(e, 1, 10, D1, cost=15)
    buy(e, 2, 10, 50, D1, kind="statement")
    buy(e, 3, 15, 10, D2, it=e["item2"])


def add_branch(db):
    return db.fetch_value("INSERT INTO inv.warehouses(seq,name_ar) VALUES "
                          "((SELECT max(seq)+1 FROM inv.warehouses),'مخزن الفرع') RETURNING id")


def layered(e):
    """كابل في الرئيسي 10@100 و5@160 ناقص 7 من الـ 160، وفي الفرع 4@100 · المفتاح 3@20 و−3@30 (الرصيد صفر)."""
    e["branch"] = add_branch(e["db"])
    buy(e, 1, 10, 100, D0)
    buy(e, 2, 5, 160, D0)
    buy(e, 3, 4, 100, D0, wh=e["branch"])
    buy(e, 4, 3, 20, D0, it=e["item2"])
    sell(e, 5, 7, D1, cost=160, allow=True)
    sell(e, 6, 3, D1, cost=30, it=e["item2"], allow=True)


def test_historical_cutoff_and_no_issue(env):
    svc = service(env)
    sample(env)
    day = later(D1, 90)
    sell(env, 2, 2, later(day, 1), cost=15)
    before = svc.report(later(day, -1))
    assert before["count"] == 0
    row, = svc.report(day)["rows"]
    assert (row["quantity"], row["days"], row["last_issue"], row["value"]) == (70, 90, D1, 1400)
    assert not svc.report(later(day, 1), state="issued")["rows"]
    idle = svc.report(later(day, 1), state="never")
    assert idle["never"] == idle["count"] == 1 and idle["rows"][0]["item_id"] == env["item2"]
    assert idle["rows"][0]["since"] == D2
    both = svc.report(day, days=60)
    assert both["value"] == StockValuationService(env["db"]).report(day)["value"] == 1550
    assert [r["days"] for r in both["rows"]] == [90, 89]
    statement = svc.report(day, stock_kind="statement")
    assert statement["count"] == statement["never"] == 1 and statement["value"] == 500
    lines = svc.details(both, env["item"], page_size=2)
    assert lines["pages"] == 2 and lines["balance"] == 70
    assert all(r["movement_date"] <= day for r in lines["rows"])
    assert svc.details(both, env["item"], page=2, page_size=2)["rows"][0]["movement_date"] == D0


def test_depletion_restock_and_negative(env):
    svc = service(env)
    buy(env, 1, 10, 20, D0)
    sell(env, 1, 10, D1, cost=20)
    buy(env, 2, 5, 35, D3)
    buy(env, 3, 2, 12, D0, it=env["item2"])
    sell(env, 3, 4, D1, it=env["item2"], allow=True, cost=12)
    assert svc.report(D2, days=1)["rows"] == []
    assert not svc.report(later(D3, 89))["rows"]
    row, = svc.report(later(D3, 90))["rows"]
    assert (row["quantity"], row["since"], row["last_issue"], row["days"]) == (5, D3, D1, 90)


def test_internal_transfer_stock_count_and_virtual(env):
    svc = service(env)
    db = env["db"]
    branch = db.fetch_value("INSERT INTO inv.warehouses(seq,name_ar) VALUES "
                            "((SELECT max(seq)+1 FROM inv.warehouses),'مخزن الفرع') RETURNING id")
    it = env["item"]
    buy(env, 101, 30, 5, D0)
    post(env, 101, [S(it, env["main"], -30, unit_cost=5), S(it, branch, 30, transfer_of=0)], D2, "transfer")
    post(env, 2, [S(it, branch, -2, unit_cost=5)], D3, "stock_adjustment")
    day = later(D0, 90)
    r, = svc.report(day)["rows"]
    assert r["quantity"] == 28 and r["days"] == 90 and r["last_issue"] is None
    assert svc.report(day, warehouse_id=branch)["count"] == 0
    assert svc.report(later(D2, 90), warehouse_id=branch)["count"] == 1
    to_virtual(env, it=env["item2"])
    env["service"].save_draft(None, data(env, [line(env, it=env["item2"], qty=3)]), post=True)
    assert not svc.report(day, warehouse_id=env["virtual"])["rows"]
    virtual = svc.report(later(D1, 90), warehouse_id=env["virtual"])
    row, = virtual["rows"]
    assert (row["quantity"], row["last_issue"]) == (7, D1)
    assert not virtual["show_cost"] and "value" not in row


def test_rank_units_denominators_and_ties(env):
    svc = service(env)
    db = env["db"]
    uid = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    for n in range(17):
        it = item(db, f"منتج {n}")
        if n >= 11:
            db.execute("UPDATE inv.items SET unit_id=%s WHERE id=%s", [uid, it])
        buy(env, n+1, "2.125", 15, D0, it=it)
    day = later(D1, 100)
    assert len(svc.report(day)["rows"]) == 16
    result = svc.report(day, limit=5)
    assert result["count"] == 17 and len(result["rows"]) == 10
    assert result["value"] == Decimal("31.88") * 17
    for g in result["groups"]:
        assert g["count"] == (6 if g["unit_id"] == uid else 11)
        assert g["shown"]["share"] == Decimal(5)/g["count"]
        assert g["rows"][0]["share"] == Decimal(1)/g["count"]
        assert [r["rank"] for r in g["rows"]] == [1, 2, 3, 4, 5]
        codes = [r["code"] for r in g["rows"]]
        assert codes == sorted(codes)
    assert len(svc.report(day, unit_id=uid, limit=None)["rows"]) == 6


def test_value_is_each_cost_price_and_equals_stock_valuation(env):
    """قيمة الصنف الراكد = مجموع (كمية كل سعر × السعر) في كل مخزن = تقييم المخزون لنفس الصنف واليوم والفلاتر."""
    svc, valuation = service(env), StockValuationService(env["db"])
    layered(env)
    for doc, wh in ((20, "main"), (21, "branch")):
        buy(env, doc, 3, "0.335", D1, wh=env[wh], kind="statement")      # التقريب لكل مخزن: 1.01 + 1.01 مش 2.01
    buy(env, 22, 5, 90, D2, it=env["item2"])
    day = later(D2, 90)
    cable, switch = sorted(svc.report(day)["rows"], key=lambda r: r["item_id"] != env["item"])
    assert (cable["quantity"], cable["value"]) == (18, Decimal("1082.02"))
    assert [tuple(p[k] for k in ("kind", "cost", "qty", "value")) for p in cable["prices"]] == [
        ("فاتورة", 100, 14, 1400), ("فاتورة", 160, -2, -320), ("بيان", Decimal("0.335"), 6, Decimal("2.02"))]
    assert [(p["cost"], p["qty"], p["value"]) for p in switch["prices"]] == [(20, 3, 60), (30, -3, -90), (90, 5, 450)]
    for wh in (None, env["main"], env["branch"]):
        for kind in (None, "invoice", "statement"):
            filters = dict(warehouse_id=wh, stock_kind=kind)
            r = svc.report(day, days=1, **filters)
            assert r["rows"] and r["value"] == sum(x["value"] for x in r["rows"])
            for row in r["rows"]:
                assert row["value"] == sum(p["value"] for p in row["prices"])
                assert row["quantity"] == sum(p["qty"] for p in row["prices"])
                assert row["value"] == valuation.report(day, item_id=row["item_id"], **filters)["value"]
    virtual = svc.report(day, days=1, warehouse_id=env["virtual"])
    assert not virtual["show_cost"]


def test_price_that_nets_to_zero_across_warehouses_is_not_listed(env):
    layered(env)
    sell(env, 30, 4, D1, wh=env["main"], cost="100")
    buy(env, 31, 2, 160, D1, wh=env["branch"])                            # الـ 160: −2 في الرئيسي و+2 في الفرع
    row, = service(env).report(later(D1, 90))["rows"]
    assert [(p["cost"], p["qty"]) for p in row["prices"]] == [(100, 10)] and row["value"] == 1000


def test_old_movements_without_a_price_have_a_clear_message(env):
    svc, db = service(env), env["db"]
    sample(env)
    db.execute("ALTER TABLE inv.stock_movements DISABLE TRIGGER USER")
    db.execute("ALTER TABLE inv.stock_movements DROP CONSTRAINT stock_movements_layer_chk")
    db.execute("UPDATE inv.stock_movements SET layer_cost = NULL")
    day = later(D3, 120)
    with pytest.raises(BusinessError, match="بلا سعر تكلفة"):
        svc.report(day)
    SESSION.start({"id": 1}, {svc.PERM + ".view"})
    assert svc.report(day)["count"] == 2                                  # الكميات من غير قيمة شغالة عادي


def test_item_dialog_lists_prices_until_the_permission_is_gone(remote_reader, env, qapp, monkeypatch, tmp_path):
    from app.services.company_service import CompanyService
    from app.ui.screens import stagnant_items_screen as ui

    CompanyService(env["db"]).seed_logo()
    layered(env)
    sell(env, 30, 8, D1, wh=env["branch"], cost="160", allow=True)        # 4 قطع وقيمتها بالسالب
    buy(env, 31, 1, 100, D0, it=item(env["db"], "صنف أقدم"))             # صفحة أولى، والكابل في التانية
    svc = service(env)
    revoke = remote_reader(svc.PERM + ".view", svc.PERM + ".export", svc.SHOW_COST)
    path = tmp_path / "prices.xlsx"
    monkeypatch.setattr(ui.messages, "show_error", lambda _p, _t, e: pytest.fail(str(e)))
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    dialogs = []

    def look(dlg):
        tables = dlg.findChildren(ui.DataTable)
        shown = [t for t in tables if not t.isHidden()]
        texts = [[t.item(i, j).text() for j in range(t.columnCount())] for t in shown for i in range(t.rowCount())]
        dialogs.append((len(shown), texts, dlg.windowTitle()))
        if len(dialogs) == 1:                                             # اتسحبت من جهاز تاني والنافذة مفتوحة
            revoke(svc.SHOW_COST)
            next(b for b in dlg.findChildren(ui.QPushButton) if b.text() == "التالي").click()
            look(dlg)

    monkeypatch.setattr(ui.QDialog, "exec", look)
    s = ui.StagnantItemsScreen(svc, today=later(D1, 90))
    try:
        negative = ui.ltr("-200.00")
        assert s.cards["value"].text() == ui.ltr("-100.00")
        s.next_button.click()
        assert s.table.item(1, s.column_keys().index("value")).text() == negative
        assert "الأسعار" in s.count_label.text() and "الكمية × سعر التكلفة" in s.note.text()
        s.export_excel()
        sheet = list(load_workbook(path).active.values)
        assert sheet[2][sheet[0].index("القيمة بالجنيه")] == -200
        text = "\n".join(render_pages(s, env["db"], tmp_path / "prices.pdf"))
        assert "-200.00" in text and "160" not in text                    # الورقة زي ما هي، والأسعار في النافذة بس
        s.table.cellClicked.emit(1, 1)
        count, texts, title = dialogs[0]
        assert count == 2 and texts[:3] == [
            ["فاتورة", "100.00", ui.ltr("14"), ui.ltr("1,400.00")], ["فاتورة", "160.00", ui.ltr("-10"), ui.ltr("-1,600.00")],
            ["الإجمالي", "", ui.ltr("4"), negative]]
        assert dialogs[1][0] == 1 and "1,400.00" not in str(dialogs[1][1])
        s.table.cellClicked.emit(1, 1)                                    # والشاشة نفسها مفتوحة من قبل السحب
        assert dialogs[2][0] == 1 and dialogs[2][2] == title and s.cards["value"].parentWidget().isHidden()
        assert "سعر" not in s.note.text() + s.count_label.text()
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_permissions_and_validation(env, monkeypatch):
    svc = service(env)
    sample(env)
    day = later(D3, 120)
    for options in (dict(warehouse_id=-1), dict(days=0), dict(days=-1), dict(limit=2),
                    dict(days=1.5), dict(stock_kind="none"), dict(state="bad")):
        with pytest.raises(BusinessError):
            svc.report(day, **options)
    SESSION.start({"id": 1}, {svc.PERM + ".view", svc.PERM + ".export"})
    seen, fetch = [], Tx.fetch_all
    monkeypatch.setattr(Tx, "fetch_all", lambda self, q, p=None: seen.append(str(q)) or fetch(self, q, p))
    result = svc.report(day)
    assert len(seen) == 2 and not any("layer_cost" in q for q in seen)      # من غير الصلاحية التكلفة مابتتقراش أصلًا
    assert result["count"] == 2 and "value" not in result
    assert all("value" not in r and "prices" not in r for r in result["rows"] + result["groups"])
    SESSION.reload_permissions({svc.PERM + ".export"})
    for fn in (svc.choices, lambda: svc.report(day), lambda: svc.details(result, env["item"])):
        with pytest.raises(PermissionDenied):
            fn()


def test_screen_paging_details_and_export(remote_reader, env, qapp, monkeypatch, tmp_path):
    from app.ui.screens import stagnant_items_screen as ui
    from app.ui.screen_registry import SCREEN_FACTORIES
    from app.ui.dialogs.lookup_dialog import LookupDialog

    assert "stagnant_items" in SCREEN_FACTORIES
    sample(env)
    svc = service(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    revoke = remote_reader(svc.PERM + ".view", svc.PERM + ".export", svc.SHOW_COST)
    s = ui.StagnantItemsScreen(svc, today=later(D3, 100))
    s.setAttribute(Qt.WA_DontShowOnScreen)
    s.resize(1280, 740)
    s.show()
    qapp.processEvents()
    try:
        assert s.days_edit.value() == 90 and s.cards["count"].text() == "2"
        assert s.limit_combo.currentData() == 10 and s.item_edit.currentData() == 0
        s.next_button.click()
        assert s.page == 2 and s.result["value"] == 1550
        seen = []
        monkeypatch.setattr(LookupDialog, "exec", lambda d: seen.append(d.table.rowCount()))
        s.lookup_shortcut.activated.emit()
        s.item_find.click()
        assert seen == [3, 3]
        monkeypatch.setattr(ui.QDialog, "exec", lambda d: seen.append(d.findChildren(ui.DataTable)[-1].rows))
        s.table.cellClicked.emit(1, 1)
        assert seen[-1][0]["movement_date"] == D2
        s.set_column_visible("last_issue", False)
        path = tmp_path / "stagnant.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_excel()
        wb = load_workbook(path)
        records = list(wb.active.values)
        assert len(records) == 4 and "آخر صرف" not in records[0] and "الوحدة" in records[0]
        assert records[-1][records[0].index("القيمة بالجنيه")] == 1550
        assert len(wb.sheetnames) == 2
        s.shortcuts[180].click()
        assert not s.table.rows and not s.export_button.isEnabled()
        s.reset()
        assert s.result["count"] == 2 and s.days_edit.value() == 90
        s.source_combo.setCurrentIndex(s.source_combo.findData("never"))
        assert s.result["count"] == 1
        revoke(svc.SHOW_COST)
        s.export_excel()
        assert "value" not in s.shown_keys() and s.cards["value"].parentWidget().isHidden()
        wb = load_workbook(path)
        for sheet in wb:
            assert "القيمة" not in str(list(sheet.values))
        revoke(svc.PERM + ".export")
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("export"))
        s.export_excel()
        revoke(svc.PERM + ".view")
        s.run()
        assert s.result is None and not s.table.rows
    finally:
        s.close()
        s.deleteLater()


def test_details_reject_new_issue_even_when_final_balance_is_unchanged(env):
    svc = service(env)
    buy(env, 12, 25, 10, D0)
    report = svc.report(later(D0, 100))
    assert report["rows"][0]["last_issue"] is None
    sell(env, 15, 3, D2, cost=10)
    buy(env, 16, 3, 10, D3)
    with pytest.raises(BusinessError, match="حدّث التقرير"):
        svc.details(report, env["item"])
    assert not svc.report(later(D0, 100))["rows"]


def random_stock(e, seed=7, docs=90):
    """حركات وهمية: شراء وبيع (وبالسالب) وتحويل وتسوية · مخزنين ونوعين · أصناف بوحدة تانية وصنف من غير صرف."""
    import random

    rng = random.Random(seed)
    db = e["db"]
    branch = add_branch(db)
    items = [e["item"], e["item2"]] + [item(db, f"صنف عشوائي {n}") for n in range(6)]
    unit = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    db.execute("UPDATE inv.items SET unit_id = %s WHERE id = ANY(%s)", [unit, items[5:]])
    for n in range(1, docs + 1):
        it, wh, kind = rng.choice(items), rng.choice([e["main"], branch]), rng.choice(["invoice", "invoice", "statement"])
        day = later(D0, rng.randrange(0, 60))
        shape = rng.choice(["buy", "buy", "sell", "sell", "transfer", "adjust"]) if it != items[-1] else "buy"
        if shape == "buy":
            buy(e, 1000 + n, rng.randrange(1, 40), rng.randrange(5, 90), day, wh=wh, kind=kind, it=it)
        elif shape == "sell":
            sell(e, 1000 + n, rng.randrange(1, 40), day, wh=wh, kind=kind, it=it, allow=True, cost=40)
        elif shape == "transfer":
            qty, other = rng.randrange(1, 15), e["main"] if wh == branch else branch
            post(e, 1000 + n, [S(it, wh, -qty, kind, unit_cost=40), S(it, other, qty, kind, transfer_of=0)], day, "transfer", allow=True)
        else:
            post(e, 1000 + n, [S(it, wh, -rng.randrange(1, 9), kind, unit_cost=40)], day, "stock_adjustment", allow=True)
    return items, branch, unit


def test_candidates_first_gives_the_full_history_result(env):
    """الأصناف المرشّحة الأول ثم تاريخها = حساب تاريخ كل الأصناف (الاستعلام القديم) في كل الفلاتر."""
    from app.repositories import stagnant_items_repository as repo

    items, branch, unit = random_stock(env)
    db = env["db"]
    old = f"""
        {repo._HISTORY}, parts AS (
            SELECT m.item_id, m.warehouse_id, m.stock_kind, sum(m.qty) AS qty
            FROM movements m GROUP BY m.item_id, m.warehouse_id, m.stock_kind HAVING sum(m.qty)<>0
        )
        SELECT h.*, greatest(h.last_issue,h.started) AS since, i.code, i.name, i.unit_id, u.name_ar AS unit,
               p.stock_kind, p.qty
        FROM history h JOIN parts p ON p.item_id=h.item_id
        JOIN inv.items i ON i.id=h.item_id JOIN inv.units u ON u.id=i.unit_id
        WHERE %(date_to)s::date - greatest(h.last_issue,h.started) >= %(days)s
          AND (%(state)s::text IS NULL OR (h.last_issue IS NULL)=(%(state)s='never'))
        ORDER BY u.is_default DESC, u.name_ar, u.id, since, i.code, i.id
    """
    key = lambda r: (r["item_id"], r["stock_kind"])                  # ترتيب أجزاء الصنف الواحد مش محدد
    seen = set()
    for date_to in (later(D0, -1), later(D0, 20), later(D0, 45), later(D0, 59), later(D0, 150)):
        for days in (1, 7, 30, 95):
            for warehouse_id in (None, env["main"], branch, env["virtual"]):
                for item_id, stock_kind, state, unit_id in (
                        (None, None, None, None), (items[0], None, None, None), (None, "invoice", "issued", None),
                        (None, "statement", "never", None), (None, None, "never", unit), (items[-1], None, "never", unit),
                        (None, None, "issued", unit)):
                    scope = dict(date_to=date_to, days=days, warehouse_id=warehouse_id, item_id=item_id,
                                 stock_kind=stock_kind, state=state, unit_id=unit_id)
                    expected = db.fetch_all(old, scope)
                    rows, show_cost = repo.StagnantItemsRepository(db).balances(scope, False)
                    assert not show_cost and [r["item_id"] for r in rows] == [r["item_id"] for r in expected], scope
                    assert sorted(map(repr, sorted(rows, key=key))) == sorted(map(repr, sorted(expected, key=key))), scope
                    seen.update((r["last_issue"] is None, r["started"] is None or r["last_issue"] is None
                                 or r["started"] > r["last_issue"]) for r in rows)
    assert len(seen) >= 3                                            # من غير صرف · بداية الرصيد بعد آخر صرف · وقبله


def test_repeating_keeps_custom_plans(env):
    from tests.helpers import check_custom_plans

    random_stock(env, docs=25)
    svc = service(env)
    check_custom_plans(env["db"], lambda: svc.report(later(D0, 150), days=30))
