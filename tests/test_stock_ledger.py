"""اختبارات «دفتر المخزون» (0043 + 0080 + stock_ledger_service): التكلفة المختارة لكل حركة ورصيد كل سعر تكلفة · ترتيب
نفس اليوم · آخر خروج بياخد الباقي · الرصيد السالب للتكلفة ممنوع في أي يوم · الحركة بتاريخ قديم بتعيد الحساب ·
التحويل (نفس النوع ومن نوع لنوع) · المخزن الوهمي · إعادة الترحيل والمسح · حماية القاعدة · جهازين في نفس اللحظة."""

from __future__ import annotations

import datetime as dt
import threading
from decimal import Decimal

import psycopg
import pytest

from app.database import migrator
from app.database.db import Database
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.stock_ledger_service import NegativeStockError, StockLedgerService
from app.services.stock_ledger_service import StockLine as S
from tests.helpers import raw_close_year

D1, D2, D3, D4, D5 = (dt.date(2026, 3, d) for d in (1, 2, 3, 4, 5))


@pytest.fixture()
def env(temp_db):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2025', '2025-01-01', '2025-12-31'), ('2026', '2026-01-01', '2026-12-31')")
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    db = temp_db
    env = {"db": db, "ledger": StockLedgerService(db),
           "main": db.fetch_value("SELECT id FROM inv.warehouses WHERE NOT is_virtual ORDER BY seq LIMIT 1"),
           "virtual": db.fetch_value("SELECT id FROM inv.warehouses WHERE is_virtual ORDER BY seq LIMIT 1"),
           "item": item(db, "كابل نحاس"), "item2": item(db, "مفتاح")}
    env["branch"] = db.fetch_value("INSERT INTO inv.warehouses (seq, name_ar) VALUES "
                                   "((SELECT max(seq) + 1 FROM inv.warehouses), 'مخزن الفرع') RETURNING id")
    yield env
    SESSION.clear()


def item(db, name, service=False):
    return db.fetch_value(
        "INSERT INTO inv.items (seq, name, unit_id, tax_code_id, is_service) VALUES "
        "((SELECT coalesce(max(seq), 0) + 1 FROM inv.items), %s, "
        "(SELECT id FROM inv.units WHERE is_default LIMIT 1), (SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), %s) "
        "RETURNING id", [name, service])


def post(env, doc_id, lines, d=D1, doc="purchase_invoice", no=None, db=None, allow=False):
    db = db or env["db"]
    ledger = StockLedgerService(db) if db is not env["db"] else env["ledger"]
    with db.atomic() as tx:
        return ledger.post(tx, doc_type=doc, source_id=doc_id, source_no=no or f"{doc}-{doc_id}",
                           movement_date=d, lines=lines, allow_negative=allow)


def remove(env, doc_id, doc="purchase_invoice", allow=False):
    with env["db"].atomic() as tx:
        return env["ledger"].remove(tx, doc_type=doc, source_id=doc_id, allow_negative=allow)


def buy(env, doc_id, qty, cost, d=D1, wh=None, kind="invoice", it=None):
    return post(env, doc_id, [S(it or env["item"], wh or env["main"], qty, kind, unit_cost=cost)], d)


def sell(env, doc_id, qty, d=D1, wh=None, kind="invoice", it=None, allow=False, cost="100"):
    return post(env, doc_id, [S(it or env["item"], wh or env["main"], -Decimal(str(qty)), kind, unit_cost=cost)], d,
                doc="sales_invoice", allow=allow)


def layers(env, wh=None, kind="invoice", on_date=None, it=None):
    rows = env["ledger"].layers(it or env["item"], wh or env["main"], kind, on_date)
    return [(r["cost"], r["qty"]) for r in rows]


def cost_row(env, kind="invoice", it=None):
    return env["db"].fetch_one("SELECT qty, value, avg_cost FROM inv.item_costs WHERE item_id = %s AND stock_kind = %s",
                               [it or env["item"], kind])


def wh_qty(env, wh, kind="invoice", it=None):
    return env["db"].fetch_value("SELECT coalesce(sum(qty), 0) FROM inv.stock_balances WHERE item_id = %s "
                                 "AND warehouse_id = %s AND stock_kind = %s", [it or env["item"], wh, kind])


def check_books(env):
    """الأرصدة = مجموع الدفتر · قيمة كل نوع = مجموع قيم حركاته."""
    db = env["db"]
    bad = db.fetch_all(
        "SELECT b.* FROM inv.stock_balances b FULL JOIN (SELECT item_id, warehouse_id, stock_kind, sum(qty) q "
        "FROM inv.stock_movements GROUP BY 1, 2, 3 HAVING sum(qty) <> 0) m USING (item_id, warehouse_id, stock_kind) "
        "WHERE b.qty IS DISTINCT FROM m.q")
    assert bad == []
    bad = db.fetch_all(
        "SELECT c.* FROM inv.item_costs c JOIN (SELECT item_id, stock_kind, sum(value) v, sum(qty) q "
        "FROM inv.stock_movements WHERE NOT is_virtual GROUP BY 1, 2) m USING (item_id, stock_kind) "
        "WHERE c.value <> m.v OR c.qty <> m.q")
    assert bad == []
    bad = db.fetch_all(
        "SELECT b.* FROM inv.stock_layers b FULL JOIN (SELECT item_id, warehouse_id, stock_kind, layer_cost AS cost, "
        "sum(qty) q FROM inv.stock_movements WHERE NOT is_virtual GROUP BY 1, 2, 3, 4 HAVING sum(qty) <> 0) m "
        "USING (item_id, warehouse_id, stock_kind, cost) WHERE b.qty IS DISTINCT FROM m.q")
    assert bad == []


# ---- التكلفة المختارة ----------------------------------------------------------------
def test_chosen_cost_is_cogs(env):
    buy(env, 1, 10, "100", D1)
    buy(env, 2, 5, "115", D2)
    out = sell(env, 10, 10, D3, cost="100")[0]
    assert (out["unit_cost"], out["value"], out["booked_value"]) == (Decimal("100"), Decimal("-1000.00"),
                                                                     Decimal("-1000.00"))
    c = cost_row(env)
    assert (c["qty"], c["value"], c["avg_cost"]) == (5, Decimal("575.00"), Decimal("115"))
    assert layers(env) == [(115, 5)]
    m = env["db"].fetch_one("SELECT kind_qty_after, kind_value_after, avg_cost_after, wh_qty_after "
                            "FROM inv.stock_movements WHERE source_type = 'sales_invoice' AND source_id = 10")
    assert (m["kind_qty_after"], m["kind_value_after"], m["avg_cost_after"], m["wh_qty_after"]) == \
        (5, Decimal("575.00"), Decimal("115"), 5)
    check_books(env)


def test_average_is_only_value_over_quantity(env):
    """المتوسط بقى للعرض بس: القيمة ÷ الكمية بعد كل حركة، والبيع بيغيّره."""
    buy(env, 1, 10, "100", D1)
    buy(env, 2, 10, "130", D2)
    assert env["ledger"].average_cost(env["item"], "invoice", on_date=D2) == Decimal("115")
    sell(env, 10, 5, D3, cost="130")
    assert env["ledger"].average_cost(env["item"]) == Decimal("110")              # (1000 + 650) ÷ 15
    assert env["ledger"].average_cost(env["item"], "invoice", on_date=D2) == Decimal("115")
    sell(env, 11, 10, D4, cost="100")
    sell(env, 12, 5, D5, cost="130")
    assert env["ledger"].average_cost(env["item"]) == Decimal("130")              # الرصيد صفر ← آخر تكلفة
    check_books(env)


def test_same_price_purchase_joins_layer(env):
    buy(env, 1, 5, "100", D1)
    buy(env, 2, 7, "100.00", D2)
    assert layers(env) == [(100, 12)]
    assert sell(env, 10, 12, D3)[0]["value"] == Decimal("-1200.00")
    assert layers(env) == [] and cost_row(env)["value"] == 0
    check_books(env)


def test_two_lines_of_same_cost_share_its_balance(env):
    buy(env, 1, 5, "100", D1)
    buy(env, 2, 5, "115", D1)
    lines = [S(env["item"], env["main"], -3, unit_cost="100"), S(env["item"], env["main"], -3, unit_cost="100")]
    with pytest.raises(NegativeStockError, match="ناقص 1 "):
        post(env, 10, lines, D2, doc="sales_invoice")
    lines[1] = S(env["item"], env["main"], -3, unit_cost="115")
    assert [r["value"] for r in post(env, 10, lines, D2, doc="sales_invoice")] == [Decimal("-300.00"),
                                                                                   Decimal("-345.00")]
    check_books(env)


def test_issue_without_cost_is_refused(env):
    buy(env, 1, 10, "100")
    main, virtual, branch, it = env["main"], env["virtual"], env["branch"], env["item"]
    cases = [("sales_invoice", [S(it, main, -1)]),
             ("purchase_invoice", [S(it, main, 1)]),
             ("transfer", [S(it, main, -1), S(it, branch, 1, transfer_of=0)]),
             ("transfer", [S(it, main, -1), S(it, virtual, 1, transfer_of=0)]),
             ("transfer", [S(it, virtual, -1), S(it, main, 1, transfer_of=0)])]
    for doc, lines in cases:
        with pytest.raises(BusinessError, match="كابل نحاس.*اختر سعر التكلفة"):
            post(env, 90, lines, D2, doc=doc, allow=True)
    assert wh_qty(env, main) == 10


def test_last_issue_takes_remaining_cents(env):
    buy(env, 1, 3, "33.333333")                      # 100.00
    values = [sell(env, 10 + n, 1, D2, cost="33.333333")[0]["value"] for n in range(3)]
    assert values == [Decimal("-33.33"), Decimal("-33.33"), Decimal("-33.34")]
    row = cost_row(env)
    assert row["qty"] == 0 and row["value"] == 0
    check_books(env)


def test_issue_never_takes_more_than_the_layer_value(env):
    """وحدة بأقل من قرش: التقريب لفوق مايخلّيش قيمة الباقي بالسالب."""
    buy(env, 1, 4, "0.005")                          # 0.02
    values = [sell(env, 10 + n, 1, D2, cost="0.005")[0]["value"] for n in range(4)]
    assert values == [Decimal("-0.01"), Decimal("-0.01"), 0, 0]
    assert cost_row(env)["value"] == 0
    check_books(env)


def test_same_day_follows_posting_order(env):
    # 0052 (رد المستخدم 2026-11-28): جوه نفس اليوم بترتيب الترحيل.
    buy(env, 1, 5, "10", D1)
    with pytest.raises(BusinessError):
        sell(env, 10, 8, D1, cost="10")             # لسه مفيش غير 5
    sell(env, 10, 5, D2, cost="10")
    buy(env, 2, 5, "20", D2)                        # نفس يوم الصرف واتسجل بعده ← مايلمسوش
    assert sale_row(env, 10)["value"] == Decimal("-50.00") and layers(env) == [(20, 5)]
    # صرف أكبر من الرصيد اترحّل قبل شراء نفس اليوم (بصلاحية «من غير رصيد») ← رصيد التكلفة اتغطّى آخر اليوم
    sell(env, 11, 8, D3, allow=True, cost="20")
    assert layers(env) == []
    buy(env, 3, 10, "20", D3)
    s = sale_row(env, 11)
    assert (s["unit_cost"], s["value"], s["booked_value"]) == (Decimal("20"), Decimal("-160.00"), Decimal("-160.00"))
    assert layers(env) == [(20, 7)]
    rows = env["db"].fetch_all("SELECT source_type, day_seq, kind_qty_after FROM inv.stock_movements "
                               "WHERE movement_date = %s ORDER BY day_seq", [D3])
    assert [(r["source_type"], r["day_seq"], r["kind_qty_after"]) for r in rows] == [
        ("sales_invoice", 1, -3), ("purchase_invoice", 2, 7)]
    check_books(env)


# ---- الرصيد السالب ------------------------------------------------------------------
def test_negative_forbidden_any_day(env):
    buy(env, 1, 10, "100", D1)
    sell(env, 10, 8, D4)
    buy(env, 2, 10, "100", D5)
    # النهارده الرصيد 12، بس صرف 5 يوم 3 يخلّي آخر يوم 4 = −3
    with pytest.raises(BusinessError, match="بسعر التكلفة 100 .*بالسالب آخر يوم 04/03/2026.*ناقص 3"):
        sell(env, 11, 5, D3)
    assert env["ledger"].available(env["item"], env["main"], "invoice", on_date=D3) == 2
    assert env["ledger"].available(env["item"], env["main"], "invoice", on_date=D5) == 12
    assert env["ledger"].available(env["item"]) == 12
    assert layers(env, on_date=D3) == [(100, 2)] and layers(env) == [(100, 12)]
    sell(env, 11, 2, D3)
    # مسح الشراء اللي اتصرف منه ممنوع
    with pytest.raises(BusinessError, match="بالسالب"):
        remove(env, 1)
    assert wh_qty(env, env["main"]) == 10
    check_books(env)


def test_cannot_exceed_layer_even_if_other_layers_have_stock(env):
    buy(env, 1, 10, "100", D1)
    buy(env, 2, 50, "115", D1)
    with pytest.raises(NegativeStockError) as err:
        sell(env, 10, 12, D2, cost="100")
    s = err.value.shortages[0]
    assert (s["cost"], s["short"], s["date"], s["warehouse_id"]) == (Decimal("100"), 2, D2, env["main"])
    with pytest.raises(NegativeStockError):
        sell(env, 10, 1, D2, cost="99")             # سعر مالوش رصيد أصلاً
    buy(env, 3, 9, "100", D1, wh=env["branch"])     # رصيد نفس السعر في مخزن تاني مايغطّيش
    with pytest.raises(NegativeStockError):
        sell(env, 10, 12, D2, cost="100")
    sell(env, 10, 12, D2, cost="115")
    assert layers(env) == [(100, 10), (115, 38)]
    check_books(env)


def test_unpost_purchase_already_sold_is_blocked(env):
    buy(env, 1, 10, "100", D1)
    buy(env, 2, 20, "115", D1)
    sell(env, 10, 8, D3, cost="100")
    with pytest.raises(NegativeStockError, match="ITM-0001 «كابل نحاس».*بسعر التكلفة 100 .*ناقص 8 "):
        remove(env, 1)
    with pytest.raises(NegativeStockError, match="بسعر التكلفة 100 .*ناقص 8 "):
        buy(env, 1, 10, "105", D1)                  # تغيير سعر الشراء = نقل رصيده لسعر تاني
    assert layers(env) == [(100, 2), (115, 20)]
    remove(env, 2)                                  # اللي محدش باع منه بيتلغي عادي
    assert layers(env) == [(100, 2)]
    check_books(env)


def test_invoice_and_statement_are_separate(env):
    buy(env, 1, 10, "100", kind="invoice")
    with pytest.raises(BusinessError, match="«بيان»"):
        sell(env, 10, 1, D2, kind="statement", cost="50")
    buy(env, 2, 4, "50", kind="statement")
    sell(env, 10, 2, D2, kind="statement", cost="50")
    assert cost_row(env, "invoice")["avg_cost"] == 100 and cost_row(env, "statement")["avg_cost"] == 50
    assert env["ledger"].available(env["item"]) == 12
    assert env["ledger"].available(env["item"], stock_kind="statement") == 2
    check_books(env)


# ---- الحركة بتاريخ قديم ---------------------------------------------------------------
def test_backdated_purchase_keeps_sold_cost(env):
    buy(env, 1, 10, "100", D1)
    sell(env, 10, 5, D3)
    buy(env, 2, 10, "160", D2)                      # قبل الصرف بسعر تاني ← البيع زي ما هو، والرصيد بعده بيتحدّث
    s = env["db"].fetch_one("SELECT unit_cost, value, booked_value, kind_qty_after, kind_value_after, wh_qty_after "
                            "FROM inv.stock_movements WHERE source_type = 'sales_invoice'")
    assert (s["unit_cost"], s["value"], s["booked_value"]) == (Decimal("100"), Decimal("-500.00"),
                                                               Decimal("-500.00"))
    assert (s["kind_qty_after"], s["kind_value_after"], s["wh_qty_after"]) == (15, Decimal("2100.00"), 15)
    assert env["ledger"].cost_differences() == []
    remove(env, 2)
    assert cost_row(env)["value"] == Decimal("500.00")
    check_books(env)


def test_backdated_movement_moves_last_cents_to_differences(env):
    """اللي صفّر الرصيد خد قرش التقريب، ولما شراء قديم بنفس السعر يخلّيه مش الأخير القرش بيرجع ويبان في الفروق."""
    buy(env, 1, 3, "33.333333", D1)
    for n in range(3):
        sell(env, 10 + n, 1, D3, cost="33.333333")
    assert sale_row(env, 12)["value"] == Decimal("-33.34")
    buy(env, 2, 1, "33.333333", D2)
    s = sale_row(env, 12)
    assert (s["value"], s["booked_value"]) == (Decimal("-33.33"), Decimal("-33.34"))
    diff = env["ledger"].cost_differences()
    assert [(r["source_type"], r["source_id"], r["difference"]) for r in diff] == [
        ("sales_invoice", 12, Decimal("0.01"))]
    assert cost_row(env)["value"] == Decimal("33.34")
    remove(env, 2)                                  # إلغاء الشراء القديم ← التكلفة ترجع زي ما اتقيّدت
    assert env["ledger"].cost_differences() == []
    check_books(env)


def test_repost_replaces_movements(env):
    buy(env, 1, 10, "100", D1)
    post(env, 1, [S(env["item"], env["main"], 4, unit_cost="100"),
                  S(env["item2"], env["main"], 3, unit_cost="7")], D2)
    assert wh_qty(env, env["main"]) == 4 and wh_qty(env, env["main"], it=env["item2"]) == 3
    assert env["db"].fetch_value("SELECT count(*) FROM inv.stock_movements WHERE source_id = 1") == 2
    post(env, 1, [S(env["item2"], env["main"], 5, unit_cost="7")], D2)   # الصنف الأول اتشال من المستند
    assert wh_qty(env, env["main"]) == 0 and wh_qty(env, env["main"], it=env["item2"]) == 5
    assert cost_row(env) is None
    assert remove(env, 1) and not remove(env, 1)
    check_books(env)


# ---- التحويل --------------------------------------------------------------------------
def test_transfer_same_kind_moves_layer(env):
    buy(env, 1, 10, "100")
    buy(env, 2, 5, "115")
    out = post(env, 50, [S(env["item"], env["main"], -4, unit_cost="100"),
                         S(env["item"], env["branch"], 4, transfer_of=0)], D2, doc="transfer")
    assert [(r["unit_cost"], r["value"]) for r in out] == [(100, Decimal("-400.00")), (100, Decimal("400.00"))]
    assert (wh_qty(env, env["main"]), wh_qty(env, env["branch"])) == (11, 4)
    assert layers(env) == [(100, 6), (115, 5)] and layers(env, wh=env["branch"]) == [(100, 4)]
    c = cost_row(env)
    assert (c["qty"], c["value"]) == (15, Decimal("1575.00"))
    # بيع من الفرع في نفس يوم التحويل
    sell(env, 10, 4, D2, wh=env["branch"])
    with pytest.raises(BusinessError, match="مخزن الفرع"):
        sell(env, 11, 1, D2, wh=env["branch"])
    with pytest.raises(NegativeStockError, match="بسعر التكلفة 115"):       # الرصيد 11 بس منه 5 بالسعر ده
        post(env, 51, [S(env["item"], env["main"], -6, unit_cost="115"),
                       S(env["item"], env["branch"], 6, transfer_of=0)], D2, doc="transfer")
    summary = env["ledger"].warehouse_summary()                    # كل مخزن بأسعاره: 6@100 + 5@115
    assert summary == {env["main"]: {"items": 1, "value": Decimal("1175.00")}}
    check_books(env)


def test_unpost_transfer_after_selling_what_arrived_is_blocked(env):
    buy(env, 1, 10, "100")
    post(env, 50, [S(env["item"], env["main"], -4, unit_cost="100"),
                   S(env["item"], env["branch"], 4, transfer_of=0)], D2, doc="transfer")
    sell(env, 10, 3, D3, wh=env["branch"])
    with pytest.raises(NegativeStockError, match="مخزن الفرع.*ناقص 3"):
        remove(env, 50, doc="transfer")
    check_books(env)


def test_transfer_invoice_to_statement(env):
    buy(env, 1, 10, "100", kind="invoice")
    buy(env, 2, 10, "40", kind="statement")
    post(env, 50, [S(env["item"], env["main"], -5, "invoice", unit_cost="100"),
                   S(env["item"], env["main"], 5, "statement", transfer_of=0)], D2, doc="transfer")
    assert layers(env) == [(100, 5)] and layers(env, kind="statement") == [(40, 10), (100, 5)]
    assert cost_row(env, "invoice")["value"] == Decimal("500.00")
    st = cost_row(env, "statement")
    assert (st["qty"], st["value"], st["avg_cost"]) == (15, Decimal("900.00"), Decimal("60"))
    check_books(env)


def test_transfer_validation(env):
    buy(env, 1, 10, "100")
    bad = [
        [S(env["item"], env["main"], -4, unit_cost=100), S(env["item"], env["main"], 4, transfer_of=0)],          # نفس المخزن والنوع
        [S(env["item"], env["main"], -4, unit_cost=100), S(env["item"], env["branch"], 3, transfer_of=0)],        # كمية مختلفة
        [S(env["item"], env["main"], -4, unit_cost=100), S(env["item2"], env["branch"], 4, transfer_of=0)],       # صنف مختلف
        [S(env["item"], env["main"], -4, unit_cost=100), S(env["item"], env["branch"], 4, transfer_of=0, unit_cost=100)],
        [S(env["item"], env["branch"], 4, transfer_of=1), S(env["item"], env["main"], -4, unit_cost=100)],        # الداخل قبل الخارج
    ]
    for lines in bad:
        with pytest.raises(BusinessError):
            post(env, 50, lines, D2, doc="transfer")
    assert env["db"].fetch_value("SELECT count(*) FROM inv.stock_movements WHERE source_type = 'transfer'") == 0


# ---- الوهمي والتحقق -----------------------------------------------------------------------
def test_virtual_warehouse_quantities_only(env):
    out = post(env, 1, [S(env["item"], env["virtual"], 7)], doc="opening_stock")   # من غير تكلفة
    assert out[0]["unit_cost"] is None and out[0]["value"] == 0
    assert cost_row(env) is None and env["ledger"].total_value() == 0
    assert wh_qty(env, env["virtual"]) == 7 and env["ledger"].available(env["item"]) == 0
    with pytest.raises(BusinessError, match="بالسالب"):
        sell(env, 10, 8, D2, wh=env["virtual"], cost=None)
    with pytest.raises(BusinessError, match="كميات بس"):
        sell(env, 10, 7, D2, wh=env["virtual"], cost="100")
    sell(env, 10, 7, D2, wh=env["virtual"], cost=None)
    assert env["ledger"].layers(env["item"], env["virtual"], "invoice") == []
    check_books(env)


def test_line_validation(env):
    service = item(env["db"], "تركيب", service=True)
    cases = [
        ([S(service, env["main"], 1, unit_cost=1)], "خدمي"),
        ([S(env["item"], env["main"], 1)], "اختر سعر التكلفة"),
        ([S(env["item"], env["main"], 1, unit_cost=-1)], "بالسالب"),
        ([S(env["item"], env["main"], -1, unit_cost=-1)], "بالسالب"),
        ([S(env["item"], env["main"], 0, unit_cost=1)], "صفر"),
        ([S(env["item"], env["main"], "1.0000001", unit_cost=1)], "6 أرقام"),
        ([S(env["item"], env["main"], 1, "x", unit_cost=1)], "فاتورة"),
        ([S(env["item"], 999999, 1, unit_cost=1)], "المخزن مش موجود"),
        ([], "مافيهوش"),
    ]
    for lines, msg in cases:
        with pytest.raises(BusinessError, match=msg):
            post(env, 1, lines)
    with pytest.raises(BusinessError, match="مالوش حركة"):
        post(env, 1, [S(env["item"], env["main"], 1, unit_cost=1)], doc="receipt")


# ---- حماية القاعدة -------------------------------------------------------------------------
def test_database_guards(env):
    db = env["db"]
    buy(env, 1, 10, "100")
    mid = db.fetch_value("SELECT id FROM inv.stock_movements LIMIT 1")
    with pytest.raises(psycopg.errors.RaiseException, match="مابتتعدّلش"):
        db.execute("UPDATE inv.stock_movements SET qty = 5 WHERE id = %s", [mid])
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE inv.item_costs SET avg_cost = -1")
    with pytest.raises(psycopg.errors.RaiseException, match="مايتمسحش"):
        db.execute("DELETE FROM inv.items WHERE id = %s", [env["item"]])
    with pytest.raises(psycopg.errors.RaiseException, match="الوحدة الأساسية"):
        db.execute("UPDATE inv.items SET unit_id = (SELECT id FROM inv.units WHERE NOT is_default LIMIT 1) "
                   "WHERE id = %s", [env["item"]])
    with pytest.raises(psycopg.errors.RaiseException, match="خدمي"):
        db.execute("UPDATE inv.items SET is_service = true, default_warehouse_id = NULL, reorder_level = NULL "
                   "WHERE id = %s", [env["item"]])
    db.execute("UPDATE inv.items SET name = 'كابل نحاس 2' WHERE id = %s", [env["item"]])     # الباقي عادي
    db.execute("DELETE FROM inv.items WHERE id = %s", [env["item2"]])                         # من غير حركة ← يتمسح
    buy(env, 2, 1, "5", wh=env["branch"])
    with pytest.raises(psycopg.errors.RaiseException, match="عليه 1 حركة مخزون — مايتمسحش"):
        db.execute("DELETE FROM inv.warehouses WHERE id = %s", [env["branch"]])
    with pytest.raises(psycopg.errors.RaiseException, match="«وهمي» مايتغيّرش"):
        db.execute("UPDATE inv.warehouses SET is_virtual = true WHERE id = %s", [env["branch"]])
    with pytest.raises(psycopg.errors.RaiseException, match="حركة مخزون"):
        db.execute("DELETE FROM core.fiscal_years WHERE year_code = '2026'")
    with pytest.raises(psycopg.errors.RaiseException, match="برّا المدة"):
        db.execute("UPDATE core.fiscal_years SET start_date = '2026-06-01' WHERE year_code = '2026'")


def test_closed_year(env):
    db = env["db"]
    buy(env, 1, 10, "100", dt.date(2025, 12, 20))
    raw_close_year(db, '2025')
    with pytest.raises(BusinessError, match="مقفولة"):
        buy(env, 2, 1, "100", dt.date(2025, 12, 21))
    with pytest.raises(BusinessError, match="مقفولة"):
        remove(env, 1)
    # حركة في السنة المفتوحة عادي — وتكلفته من اللي اتشرى في السنة المقفولة
    assert sell(env, 10, 2, D1)[0]["unit_cost"] == Decimal("100")
    with pytest.raises(BusinessError, match="لسنة|مفيش سنة"):
        buy(env, 3, 1, "1", dt.date(2027, 1, 5))


def test_item_summary_and_reorder(env):
    db = env["db"]
    db.execute("UPDATE inv.items SET reorder_level = 5 WHERE id IN (%s, %s)", [env["item"], env["item2"]])
    assert env["ledger"].below_reorder_count() == 2
    buy(env, 1, 8, "10")
    buy(env, 2, 2, "4", wh=env["branch"], kind="statement")
    assert env["ledger"].below_reorder_count() == 1
    s = env["ledger"].item_summary(env["item"])
    assert s["qty"] == 10 and s["value"] == Decimal("88.00") and s["has_movements"]
    assert {(r["name_ar"], r["stock_kind"], r["qty"]) for r in s["warehouses"]} == \
        {(db.fetch_value("SELECT name_ar FROM inv.warehouses WHERE id = %s", [env["main"]]), "invoice", 8),
         ("مخزن الفرع", "statement", 2)}
    assert env["ledger"].total_value() == Decimal("88.00")


# ---- جهازين في نفس اللحظة ------------------------------------------------------------------
def sell_on_two_devices(env, qty):
    """نفس الكمية من نفس التكلفة على جهازين في نفس اللحظة ← الأخطاء."""
    other = Database(env["db"].settings)
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def run(db, doc_id):
        try:
            barrier.wait()
            post(env, doc_id, [S(env["item"], env["main"], -qty, unit_cost="100")], D2, doc="sales_invoice", db=db)
        except BusinessError as exc:
            errors.append(exc)

    try:
        threads = [threading.Thread(target=run, args=(env["db"], 10)),
                   threading.Thread(target=run, args=(other, 11))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
    finally:
        other.close()
    return errors


def test_two_devices_cannot_oversell(env):
    buy(env, 1, 10, "100")
    errors = sell_on_two_devices(env, 6)
    assert len(errors) == 1 and "بالسالب" in str(errors[0])
    assert wh_qty(env, env["main"]) == 4
    check_books(env)


def test_two_devices_sell_last_unit(env):
    """آخر وحدة من السعر ده، والصنف عليه رصيد كبير بسعر تاني ← واحد بس ينجح."""
    buy(env, 1, 1, "100")
    buy(env, 2, 50, "115")
    errors = sell_on_two_devices(env, 1)
    assert len(errors) == 1 and isinstance(errors[0], NegativeStockError)
    assert errors[0].shortages[0]["cost"] == 100
    assert layers(env) == [(115, 50)]
    check_books(env)


# ---- شاشتي الأصناف والمخازن ------------------------------------------------------------------
def test_item_and_warehouse_screens_data(env):
    from app.services.item_service import ItemService
    from app.services.warehouse_service import WarehouseService

    items, warehouses = ItemService(env["db"]), WarehouseService(env["db"])
    assert items.stock_text(env["item"]) == {"balance": "0 — مفيش حركة لسه", "cost": "—", "prices": []}
    buy(env, 1, 4, "25")
    post(env, 2, [S(env["item"], env["virtual"], 3)], doc="opening_stock")
    card = items.stock_text(env["item"])
    assert card["balance"] == "4 (القيمة 100.00) + 3 في الوهمي" and card["cost"] == "فاتورة: 25.00"
    assert warehouses.stats()["value"] == Decimal("100.00")
    assert warehouses.stock_of(env["main"]) == {"items": 1, "value": Decimal("100.00")}
    assert warehouses.stock_of(env["virtual"]) == {"items": 1, "value": Decimal("0.00")}
    assert warehouses.stock_of(env["branch"]) is None
    version = env["db"].fetch_value("SELECT row_version FROM inv.items WHERE id = %s", [env["item"]])
    with pytest.raises(psycopg.errors.RaiseException, match="وقّفه بدل ما تمسحه"):
        items.delete_item(env["item"], expected_version=version)


# ---- البيع من غير رصيد بالصلاحية (رد المستخدم 2026-11-23) -----------------------------------------
def sale_row(env, doc_id):
    return env["db"].fetch_one("SELECT unit_cost, value, booked_value FROM inv.stock_movements "
                               "WHERE source_type = 'sales_invoice' AND source_id = %s", [doc_id])


def test_permission_allows_negative_layer(env):
    buy(env, 1, 5, "100", D1)
    with pytest.raises(NegativeStockError) as err:
        sell(env, 11, 8, D3)
    assert err.value.shortages[0]["short"] == 3 and "صلاحية" in str(err.value)
    out = sell(env, 11, 8, D3, allow=True)[0]
    assert (out["unit_cost"], out["value"]) == (Decimal("100"), Decimal("-800.00"))
    assert wh_qty(env, env["main"]) == -3 and layers(env) == [] and layers(env, on_date=D3) == []
    c = cost_row(env)
    assert (c["qty"], c["value"], c["avg_cost"]) == (-3, Decimal("-300.00"), Decimal("100"))
    check_books(env)


def test_same_price_purchase_closes_negative_layer(env):
    buy(env, 1, 5, "100", D1)
    sell(env, 11, 8, D3, allow=True)
    buy(env, 2, 10, "100", D4)
    assert layers(env) == [(100, 7)] and cost_row(env)["value"] == Decimal("700.00")
    assert env["ledger"].cost_differences() == []
    check_books(env)


def test_closing_a_negative_layer_may_leave_a_rounding_cent(env):
    """بيع بالسالب اتقفل على كذا فاتورة شراء: قيمة كل شراء = فلوس فاتورته، فقرش التقريب بيفضل على كمية صفر — من غير
    فرق عن الأستاذ (مفيش «فروق تكلفة»)، وبيتصفّر مع أول خروج يصفّر الطبقة."""
    cost = Decimal("33.333333")
    pending = "SELECT count(*) FROM inv.stock_movements WHERE value <> booked_value"
    sell(env, 10, 3, D1, allow=True, cost=cost)
    bought = [buy(env, n, 1, cost, D2)[0]["value"] for n in (1, 2, 3)]
    assert bought == [Decimal("33.33")] * 3                              # زي قيد الفاتورة بالظبط
    c = cost_row(env)
    assert (c["qty"], c["value"]) == (0, Decimal("-0.01"))
    assert env["db"].fetch_value(pending) == 0
    check_books(env)
    buy(env, 4, 3, cost, D3)
    assert sell(env, 11, 3, D3, cost=cost)[0]["value"] == Decimal("-99.99")
    c = cost_row(env)
    assert (c["qty"], c["value"]) == (0, Decimal("0.00")) and env["db"].fetch_value(pending) == 0
    check_books(env)


def test_other_price_purchase_leaves_negative_layer(env):
    buy(env, 1, 5, "100", D1)
    sell(env, 11, 8, D3, allow=True)
    buy(env, 2, 10, "120", D4)
    assert layers(env) == [(120, 10)]
    assert env["db"].fetch_value("SELECT qty FROM inv.stock_layers WHERE cost = 100") == -3
    s = sale_row(env, 11)
    assert (s["unit_cost"], s["value"], s["booked_value"]) == (Decimal("100"), Decimal("-800.00"), Decimal("-800.00"))
    c = cost_row(env)
    assert (c["qty"], c["value"]) == (7, Decimal("900.00"))
    check_books(env)


def test_sale_of_never_bought_item_with_permission(env):
    out = sell(env, 10, 5, D1, allow=True, cost="120")[0]    # صنف عمره مااتشترى ← بالتكلفة اللي اتكتبت
    assert (out["unit_cost"], out["value"]) == (Decimal("120"), Decimal("-600.00"))
    buy(env, 1, 3, "120", D2)                                # غطّى 3 بس
    c = cost_row(env)
    assert (c["qty"], c["value"]) == (-2, Decimal("-240.00"))
    buy(env, 2, 4, "120", D3)
    assert layers(env) == [(120, 2)] and cost_row(env)["value"] == Decimal("240.00")
    check_books(env)


def test_existing_negative_does_not_block_others(env):
    buy(env, 1, 10, "100", D1)
    sell(env, 10, 15, D3, allow=True)                        # يوم 3 = −5 بصلاحية
    buy(env, 2, 2, "100", D2)                                # من غير صلاحية: يوم 3 بقى −3 (أحسن) ← عادي
    with pytest.raises(NegativeStockError):
        sell(env, 11, 1, D2)                                 # يوم 3 هيبقى −4 (أوحش) ← محتاج صلاحية
    buy(env, 3, 3, "100", D5)                                # الرصيد رجع صفر
    with pytest.raises(NegativeStockError):
        remove(env, 3)                                       # مسح الشراء يرجّعه سالب ← محتاج صلاحية
    assert remove(env, 3, allow=True)
    assert wh_qty(env, env["main"]) == -3
    check_books(env)


def test_backdated_purchase_before_negative_sale(env):
    sell(env, 10, 4, D3, allow=True, cost="50")
    buy(env, 1, 10, "50", D2)                                # قبل البيع ← البيع مابقاش ناقص في أي يوم
    s = sale_row(env, 10)
    assert (s["unit_cost"], s["value"], s["booked_value"]) == (Decimal("50"), Decimal("-200.00"), Decimal("-200.00"))
    assert layers(env, on_date=D2) == [(50, 6)] and cost_row(env)["qty"] == 6
    check_books(env)


def test_transfer_between_virtual_and_real(env):
    buy(env, 1, 10, "100")
    out = post(env, 50, [S(env["item"], env["main"], -4, unit_cost="100"), S(env["item"], env["virtual"], 4, transfer_of=0)], D2,
               doc="transfer")
    assert [(r["unit_cost"], r["value"]) for r in out] == [(Decimal("100"), Decimal("-400.00")), (None, 0)]
    assert cost_row(env)["value"] == Decimal("600.00") and wh_qty(env, env["virtual"]) == 4
    back = post(env, 51, [S(env["item"], env["virtual"], -2), S(env["item"], env["main"], 2, transfer_of=0, unit_cost="90")], D3,
                doc="transfer")
    assert [(r["unit_cost"], r["value"]) for r in back] == [(None, 0), (Decimal("90"), Decimal("180.00"))]
    c = cost_row(env)
    assert (c["qty"], c["value"]) == (8, Decimal("780.00"))
    assert (wh_qty(env, env["main"]), wh_qty(env, env["virtual"])) == (8, 2)
    assert layers(env) == [(90, 2), (100, 6)]                # رجعت بالتكلفة اللي المستخدم اختارها
    check_books(env)


def test_cross_kind_transfer_never_goes_negative(env):
    buy(env, 1, 3, "100", kind="invoice")
    buy(env, 2, 20, "115", kind="invoice")
    with pytest.raises(BusinessError, match="سعر التكلفة 100 .*حتى بصلاحية"):
        post(env, 50, [S(env["item"], env["main"], -5, "invoice", unit_cost="100"),
                       S(env["item"], env["main"], 5, "statement", transfer_of=0)], D2, doc="transfer", allow=True)


# ---- الحركة بتاريخ قديم على صنف حركاته كتير (المرحلة 10 من إصلاح الأداء) ---------------------------
def test_backdated_recompute_saves_all_movements_in_one_statement(env, monkeypatch):
    """كل الحركات اللي رصيدها بعدها اتغيّر بتتحفظ في أمر واحد (مش أمر لكل حركة) — والتكلفة زي ما هي."""
    buy(env, 1, 1000, "100", D2)
    for n in range(40):
        sell(env, 100 + n, 2, D3 if n % 2 else D4)
    seen: list[str] = []
    real = psycopg.Cursor.execute

    def spy(self, query, params=None, **kw):
        seen.append(" ".join(str(query).split()))
        return real(self, query, params, **kw)

    monkeypatch.setattr(psycopg.Cursor, "execute", spy)
    buy(env, 2, 1000, "200", D1)                    # قبل الكل ← الرصيد بعد الـ 40 صرف + الشراء اتغيّر
    monkeypatch.undo()
    updates = [q for q in seen if q.startswith("UPDATE inv.stock_movements") and "booked_value" not in q]
    assert len(updates) == 1 and "unnest" in updates[0]
    assert len(seen) < 40
    rows = env["db"].fetch_all("SELECT unit_cost, value, booked_value, day_seq, kind_qty_after, kind_value_after "
                               "FROM inv.stock_movements WHERE source_type = 'sales_invoice' "
                               "ORDER BY movement_date, day_seq")
    assert len(rows) == 40
    assert {(r["unit_cost"], r["value"], r["booked_value"]) for r in rows} == {
        (Decimal("100"), Decimal("-200.00"), Decimal("-200.00"))}
    assert [r["day_seq"] for r in rows] == list(range(1, 21)) * 2
    assert [r["kind_qty_after"] for r in rows] == [Decimal(2000 - 2 * n) for n in range(1, 41)]
    assert [r["kind_value_after"] for r in rows] == [Decimal(300000 - 200 * n) for n in range(1, 41)]
    assert cost_row(env)["value"] == Decimal("292000.00")
    check_books(env)
    # حركة واحدة بس اتغيّرت ← الأمر العادي
    seen.clear()
    monkeypatch.setattr(psycopg.Cursor, "execute", spy)
    sell(env, 999, 1, D5)
    monkeypatch.undo()
    assert not [q for q in seen if "unnest" in q]


def test_recompute_rejected_by_database_reports_first_movement(env):
    """القاعدة رفضت تعديل التكلفة (سنة مقفولة) ← نفس رسالة أول حركة بالترتيب."""
    db = env["db"]
    buy(env, 1, 10, "100", dt.date(2025, 12, 20))
    buy(env, 2, 10, "100", dt.date(2025, 12, 25))
    buy(env, 3, 10, "100", D1)
    raw_close_year(db, "2025")
    rows = db.fetch_all("SELECT id, unit_cost, value, kind_qty_after, kind_value_after, avg_cost_after, wh_qty_after, "
                        "day_seq, movement_date FROM inv.stock_movements ORDER BY movement_date")
    changed = [(int(r["id"]), {**r, "unit_cost": Decimal("90"), "value": Decimal("900.00")}) for r in rows]
    repository = env["ledger"].repository
    for order, day in ((changed, "20/12/2025"), ([changed[2], changed[1], changed[0]], "25/12/2025")):
        with pytest.raises(psycopg.errors.RaiseException, match=f"مقفولة.*{day}"):
            with db.atomic() as tx:
                repository.save_all_computed(order, ex=tx)
    with db.atomic() as tx:                         # ومن غير تغيير في التكلفة (الرصيد بعد الحركة بس) مسموح
        repository.save_all_computed([(i, {**v, "unit_cost": Decimal("100"), "value": Decimal("1000.00"),
                                           "day_seq": 7}) for i, v in changed], ex=tx)
    assert {r["day_seq"] for r in db.fetch_all("SELECT day_seq FROM inv.stock_movements")} == {7}
    assert {r["unit_cost"] for r in db.fetch_all("SELECT unit_cost FROM inv.stock_movements")} == {Decimal("100")}


# ---- القاعدة نفسها بترفض المتوسط (0080) ---------------------------------------------------------
@pytest.mark.parametrize("mode", ["average", "current"])
def test_database_refuses_average_modes(env, mode):
    qty = -1 if mode == "average" else 1
    with pytest.raises(psycopg.errors.CheckViolation, match="stock_movements_mode_chk|stock_movements_layer_chk"):
        env["db"].execute(
            "INSERT INTO inv.stock_movements (source_type, source_id, source_no, line_no, movement_date, item_id, "
            "warehouse_id, stock_kind, qty, cost_mode) VALUES ('sales_invoice', 1, 'X', 1, %s, %s, %s, 'invoice', %s, %s)",
            [D1, env["item"], env["main"], qty, mode])


def test_old_average_movements_are_refused_with_a_clear_message(env):
    """بيانات المتوسط القديمة (قبل النقل الجديد) مالهاش سعر تكلفة ← المحرك مايحسبش عليها غلط، بيقف برسالة."""
    db = env["db"]
    buy(env, 1, 10, "100", D2)
    db.execute("ALTER TABLE inv.stock_movements DISABLE TRIGGER USER")
    db.execute("ALTER TABLE inv.stock_movements DROP CONSTRAINT stock_movements_layer_chk")
    db.execute("UPDATE inv.stock_movements SET layer_cost = NULL")
    db.execute("ALTER TABLE inv.stock_movements ENABLE TRIGGER USER")
    for day in (D1, D3):                            # الحركة القديمة بعد اليوم، وقبله
        with pytest.raises(BusinessError, match="كابل نحاس.*من غير سعر تكلفة"):
            buy(env, 2, 1, "100", day)


def test_step_by_step_equals_full_recompute(env):
    """مستندات عشوائية (تواريخ قديمة · سالب بصلاحية · تحويلات · إلغاء وتعديل): اللي المحرك حدّثه مستند مستند = نفس
    الحركات محسوبة كلها من الأول، والتكلفة اللي طلعت بيها كل حركة مااتغيّرتش."""
    import random

    rng, db = random.Random(24), env["db"]
    costs = ["33.333333", "100", "0.005", "7.77"]
    done: list[tuple[int, str]] = []
    for n in range(1, 81):
        day, cost = dt.date(2026, 3, rng.randrange(1, 20)), rng.choice(costs)
        wh, kind = rng.choice([env["main"], env["branch"]]), rng.choice(["invoice", "statement"])
        shape = rng.choice(["buy", "buy", "sell", "sell", "move", "undo"])
        if shape == "undo" and done:
            doc_id, doc = done.pop(rng.randrange(len(done)))
            remove(env, doc_id, doc=doc, allow=True)
            continue
        qty = rng.randrange(1, 12)
        doc, lines = {
            "sell": ("sales_invoice", [S(env["item"], wh, -qty, kind, unit_cost=cost)]),
            "move": ("transfer", [S(env["item"], env["main"], -qty, kind, unit_cost=cost),
                                  S(env["item"], env["branch"], qty, kind, transfer_of=0)]),
        }.get(shape, ("purchase_invoice", [S(env["item"], wh, qty, kind, unit_cost=cost)]))
        post(env, n, lines, day, doc=doc, allow=True)
        done.append((n, doc))
    check_books(env)
    query = ("SELECT id, unit_cost, value, kind_qty_after, kind_value_after, avg_cost_after, wh_qty_after, day_seq "
             "FROM inv.stock_movements ORDER BY id")
    before = db.fetch_all(query)
    assert len(before) > 40
    db.execute("INSERT INTO inv.stock_recompute_requests (reason) VALUES ('اختبار')")
    assert env["ledger"].run_recompute_requests() == 1
    assert db.fetch_all(query) == before
    assert db.fetch_value("SELECT count(*) FROM inv.stock_movements WHERE unit_cost <> layer_cost "
                          "OR abs(value - round(qty * layer_cost, 2)) > 0.10") == 0
