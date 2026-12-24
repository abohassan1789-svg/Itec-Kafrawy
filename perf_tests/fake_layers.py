"""طبقات تكلفة وهمية لأصناف قاعدة الاختبار: بيوزّع البيع الوهمي (اللي متسجّل بالمتوسط) على أسعار الشراء الوهمية.

بيتنادى جوه transaction بترجع بعد القياس (``check_chosen_cost.py`` ومراحل الشاشات والتقارير الجاية) — erp_perf_test بس.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def apply_scripts(tx, first: int, last: int) -> None:
    """السكريبتات من ``first`` لـ ``last`` اللي لسه مش على قاعدة الاختبار (جوه transaction بترجع)."""
    from app.config.paths import resource_root

    done = tx.fetch_value("SELECT max(version) FROM core.schema_migrations")
    for path in sorted((resource_root() / "app/database/migrations").glob("*.sql")):
        if max(first, done + 1) <= int(path.name[:4]) <= last:
            tx.execute(path.read_text(encoding="utf-8"))


def apply_script(tx) -> bool:
    """سكريبتات التكلفة المختارة (0080 لحد 0085) لو لسه مش على قاعدة الاختبار."""
    if tx.fetch_value("SELECT to_regclass('inv.stock_layers') IS NOT NULL"):
        return False
    apply_scripts(tx, 80, 85)
    return True


def build(tx, items: list[int], costs: int) -> dict[str, int]:
    """كل صنف بعدد ``costs`` سعر: الشراء بيتقرّب لأقرب سعر منهم، والخارج من السعر اللي عليه أكبر رصيد وقتها."""
    rows = tx.fetch_all(
        "SELECT id, item_id, warehouse_id, stock_kind, qty, pair_id FROM inv.stock_movements "
        "WHERE item_id = ANY(%s) AND NOT is_virtual ORDER BY item_id, movement_date, day_seq, id", [items])
    balance: dict[tuple, dict[Decimal, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    chosen: dict[int, Decimal] = {}
    over = 0
    for r in rows:
        here = balance[r["item_id"], r["warehouse_id"], r["stock_kind"]]
        if r["pair_id"] is not None:
            cost = chosen[r["pair_id"]]
        elif r["qty"] > 0 or not here:
            cost = Decimal(50 + r["id"] % costs)
        else:
            cost = max(here, key=lambda c: (here[c], -c))
            over += here[cost] + r["qty"] < 0
        chosen[r["id"]] = cost
        here[cost] += r["qty"]
    tx.execute("ALTER TABLE inv.stock_movements DISABLE TRIGGER USER")
    tx.execute(
        "UPDATE inv.stock_movements m SET layer_cost = v.cost, unit_cost = v.cost, value = v.value, "
        "booked_value = v.value, given_cost = CASE WHEN m.pair_id IS NULL THEN v.cost END, "
        "cost_mode = CASE WHEN m.pair_id IS NOT NULL THEN 'transfer' WHEN m.qty > 0 THEN 'given' ELSE 'given_out' END "
        "FROM unnest(%s::bigint[], %s::numeric[], %s::numeric[]) AS v(id, cost, value) WHERE m.id = v.id",
        [list(chosen), list(chosen.values()),
         [(r["qty"] * chosen[r["id"]]).quantize(CENT, rounding=ROUND_HALF_UP) for r in rows]])
    tx.execute("ALTER TABLE inv.stock_movements ENABLE TRIGGER USER")
    return {"movements": len(rows), "over": over}
