"""أرصدة أسعار التكلفة (0080): رصيد كل (صنف + مخزن + فاتورة/بيان + سعر تكلفة) والمتاح منه بتاريخ معيّن."""

from __future__ import annotations

from decimal import Decimal

import psycopg
import pytest

from app.repositories.stock_layer_repository import StockLayerRepository
from app.services.stock_ledger_service import StockLine as S
from tests.test_stock_ledger import D1, D2, D3, D4, D5, buy, env, post, remove  # noqa: F401 - env = fixture


def issue(env, doc_id, qty, cost, d=D1, wh=None, kind="invoice", allow=False):
    """خارج بتكلفة مختارة."""
    return post(env, doc_id, [S(env["item"], wh or env["main"], -Decimal(str(qty)), kind, unit_cost=cost)], d,
                doc="sales_invoice", allow=allow)


def layers(env, wh=None, kind="invoice", on_date=None, it=None):
    rows = StockLayerRepository(env["db"]).layers(it or env["item"], wh or env["main"], kind, on_date)
    return [(r["cost"], r["qty"]) for r in rows]


def test_layers_hide_zero_balance(env):
    buy(env, 1, 12, 200)
    buy(env, 2, 5, 100)
    buy(env, 3, 4, 105)
    issue(env, 1, 4, 105)
    assert layers(env) == [(100, 5), (200, 12)]                     # من الأرخص للأغلى، و105 خلص


def test_same_cost_from_two_purchases_is_one_layer(env):
    buy(env, 1, 5, "100")
    buy(env, 2, 7, "100.000000", D2)
    buy(env, 3, 1, "100.000001", D2)
    assert layers(env) == [(100, 12), (Decimal("100.000001"), 1)]


def test_layers_split_by_warehouse_and_kind(env):
    buy(env, 1, 5, 100)
    buy(env, 2, 6, 100, wh=env["branch"])
    buy(env, 3, 7, 100, kind="statement")
    buy(env, 4, 8, 100, it=env["item2"])
    assert layers(env) == [(100, 5)]
    assert layers(env, wh=env["branch"]) == [(100, 6)]
    assert layers(env, kind="statement") == [(100, 7)]
    assert layers(env, it=env["item2"]) == [(100, 8)]


def test_layers_on_old_date_use_lowest_later_balance(env):
    buy(env, 1, 10, 100, D1)
    issue(env, 1, 7, 100, D4)
    buy(env, 2, 20, 100, D5)
    assert layers(env, on_date=D1) == [(100, 3)]                     # 7 اتباعت بعدها
    assert layers(env, on_date=D3) == [(100, 3)]
    assert layers(env, on_date=D5) == [(100, 23)] == layers(env)


def test_layers_on_date_hide_cost_bought_later_or_sold_later(env):
    buy(env, 1, 10, 100, D1)
    buy(env, 2, 10, 115, D3)
    issue(env, 1, 10, 100, D4)
    assert layers(env, on_date=D2) == []                             # 115 لسه مادخلتش، و100 كلها اتباعت بعدها
    assert layers(env, on_date=D3) == [(115, 10)]


def test_negative_layer_is_stored_but_not_offered(env):
    buy(env, 1, 5, 100)
    issue(env, 1, 8, 100, allow=True)
    assert layers(env) == [] == layers(env, on_date=D1)
    assert env["db"].fetch_value("SELECT qty FROM inv.stock_layers WHERE item_id = %s", [env["item"]]) == -3
    buy(env, 2, 10, 100, D2)
    assert layers(env) == [(100, 7)]


def test_layers_of_many_places_equal_each_place_alone(env):
    """شاشة البيع بتجيب أسعار كل السطور باستعلام واحد — بنفس نتيجة كل سطر لوحده، ومنها اللي عليه حركة بعد التاريخ."""
    from app.services.stock_ledger_service import StockLedgerService

    buy(env, 1, 10, 100, D1)
    buy(env, 2, 4, 115, D1)
    issue(env, 1, 7, 100, D4)                                        # المكان ده ليه حركة بعد D2
    buy(env, 3, 6, 90, kind="statement")
    buy(env, 4, 8, 70, it=env["item2"])
    places = [(env["item"], env["main"], "invoice"), (env["item"], env["main"], "statement"),
              (env["item2"], env["main"], "invoice"), (env["item2"], env["branch"], "invoice")]
    ledger = StockLedgerService(env["db"])
    for day in (D2, D5):
        many = ledger.layers_many([*places, places[0]], day)
        assert many == {place: ledger.layers(*place, on_date=day) for place in places}
        assert len(many[places[0]]) == 2 and many[places[3]] == []
    assert ledger.layers_many([], D2) == {}


def test_virtual_warehouse_has_no_layers(env):
    post(env, 1, [S(env["item"], env["virtual"], 5)])
    assert layers(env, wh=env["virtual"]) == []
    assert env["db"].fetch_value("SELECT count(*) FROM inv.stock_layers") == 0


def test_removing_a_document_updates_its_layer(env):
    buy(env, 1, 5, 100)
    issue(env, 1, 5, 100)
    assert layers(env) == []
    remove(env, 1, doc="sales_invoice")
    assert layers(env) == [(100, 5)]
    remove(env, 1)
    assert layers(env) == []


def test_layers_read_inside_the_document_transaction(env):
    db = env["db"]
    with db.transaction() as cur:
        from app.database.db import Tx

        tx = Tx(cur)
        env["ledger"].post(tx, doc_type="purchase_invoice", source_id=1, source_no="P-1", movement_date=D1,
                           lines=[S(env["item"], env["main"], 5, unit_cost=100)])
        rows = StockLayerRepository(db).layers(env["item"], env["main"], "invoice", ex=tx)
        assert [(r["cost"], r["qty"]) for r in rows] == [(100, 5)]
        raise psycopg.Rollback
    assert layers(env) == []


def test_layer_of_a_movement_comes_from_its_cost_and_never_changes(env):
    buy(env, 1, 5, 100)
    db = env["db"]
    assert db.fetch_value("SELECT layer_cost FROM inv.stock_movements") == 100
    with pytest.raises(psycopg.errors.RaiseException, match="سعر التكلفة"):
        db.execute("UPDATE inv.stock_movements SET layer_cost = 90")
