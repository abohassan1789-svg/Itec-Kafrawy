"""طبقات تكلفة وهمية لأصناف قاعدة الاختبار: بيوزّع البيع الوهمي (اللي متسجّل بالمتوسط) على أسعار الشراء الوهمية.

بيتنادى جوه transaction بترجع بعد القياس (``check_chosen_cost.py`` ومراحل الشاشات والتقارير الجاية) — erp_perf_test بس.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
INDEXES = ("(item_id, stock_kind, movement_date, day_seq)", "(item_id, warehouse_id, stock_kind, movement_date)",
           "(warehouse_id, movement_date)", "(movement_date)")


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


def swap_movements(tx, costs: int) -> None:
    """للتقارير (كل الأصناف): نسخة من جدول الحركات، كل حركة على سعر من ``costs``، وأرصدتها، مكان الأصلي لحد الـ ROLLBACK."""
    names = [r["n"] for r in tx.fetch_all(
        "SELECT attname AS n FROM pg_attribute WHERE attrelid = 'inv.stock_movements'::regclass AND attnum > 0 "
        "AND NOT attisdropped ORDER BY attnum")]
    values = ["CASE WHEN is_virtual THEN NULL ELSE (50 + id %% %s)::numeric(18,6) END AS layer_cost"
              if n == "layer_cost" else n for n in names]
    tx.execute(f"CREATE TABLE inv.priced_movements AS SELECT {', '.join(values)} FROM inv.stock_movements", [costs])
    for columns in INDEXES:
        tx.execute(f"CREATE INDEX ON inv.priced_movements {columns}")
    tx.execute("ALTER TABLE inv.stock_movements RENAME TO plain_movements")
    tx.execute("ALTER TABLE inv.priced_movements RENAME TO stock_movements")
    tx.execute("INSERT INTO inv.stock_layers (item_id, warehouse_id, stock_kind, cost, qty) "
               "SELECT item_id, warehouse_id, stock_kind, layer_cost, sum(qty) FROM inv.stock_movements "
               "WHERE NOT is_virtual GROUP BY 1, 2, 3, 4 HAVING sum(qty) <> 0")
    tx.execute("ANALYZE inv.stock_movements")
    tx.execute("ANALYZE inv.stock_layers")
