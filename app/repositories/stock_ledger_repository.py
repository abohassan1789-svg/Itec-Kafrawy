"""SQL «دفتر المخزون» (``inv.stock_movements`` + ``inv.stock_balances`` + ``inv.stock_layers`` + ``inv.item_costs`` —
سكريبت 0043 + 0044 + 0080).

* قفل صفوف الأصناف (``FOR NO KEY UPDATE`` بالترتيب — مفيش deadlock) قبل أي كتابة.
* إضافة / مسح حركات مستند · قراية الحالة قبل يوم معيّن · حركات الصنف من يوم معيّن · حفظ اللي اتحسب.
* الأرصدة الحالية بتتحسب تاني من الدفتر بعد كل كتابة (مصدر الحقيقة = الدفتر).
* قراية: المتاح · أسعار التكلفة · ملخص الأصناف والمخازن · فروق التكلفة.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db

_MOVEMENT_COLUMNS = ("source_type", "source_id", "source_no", "line_no", "movement_date", "item_id",
                     "warehouse_id", "stock_kind", "qty", "cost_mode", "given_cost", "pair_id", "is_virtual",
                     "created_by")
# قيمة رصيد سعر تكلفة واحد من ``inv.stock_layers l`` = ``layer_value`` (نفس تقريب تقييم المخزون).
_LAYER_VALUE = "round(l.qty * l.cost, 2)"
_COMPUTED = ("unit_cost", "value", "kind_qty_after", "kind_value_after", "avg_cost_after", "wh_qty_after", "day_seq")


class StockLedgerRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- المراجع -----------------------------------------------------------------
    def doc_type(self, code: str, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one("SELECT code, name_ar FROM inv.stock_doc_types WHERE code = %s", [code])

    def lock_items(self, item_ids: list[int], ex: Executor) -> dict[int, dict]:
        """قفل الأصناف بالترتيب ← بياناتها (الكود · الاسم · خدمي · الوحدة)."""
        rows = ex.fetch_all(
            "SELECT i.id, i.seq, i.name, i.is_service, u.name_ar AS unit_name "
            "FROM inv.items i JOIN inv.units u ON u.id = i.unit_id "
            "WHERE i.id = ANY(%s) ORDER BY i.id FOR NO KEY UPDATE OF i", [sorted(set(item_ids))])
        return {int(r["id"]): r for r in rows}

    def warehouses(self, warehouse_ids: list[int], ex: Executor | None = None) -> dict[int, dict]:
        rows = self._x(ex).fetch_all(
            "SELECT id, seq, name_ar, is_virtual, is_active FROM inv.warehouses WHERE id = ANY(%s)",
            [sorted(set(warehouse_ids))])
        return {int(r["id"]): r for r in rows}

    # ---- حركات المستند --------------------------------------------------------------
    def source_movements(self, source_type: str, source_id: int, ex: Executor) -> list[dict]:
        return ex.fetch_all(
            "SELECT id, item_id, movement_date FROM inv.stock_movements "
            "WHERE source_type = %s AND source_id = %s ORDER BY line_no", [source_type, source_id])

    def delete_source(self, source_type: str, source_id: int, ex: Executor) -> int:
        return ex.execute("DELETE FROM inv.stock_movements WHERE source_type = %s AND source_id = %s",
                          [source_type, source_id])

    def rename_source(self, source_type: str, source_id: int, source_no: str, ex: Executor) -> int:
        return ex.execute("UPDATE inv.stock_movements SET source_no = %s WHERE source_type = %s AND source_id = %s",
                          [source_no, source_type, source_id])

    def insert_movement(self, data: dict[str, Any], ex: Executor) -> int:
        cols = ", ".join(_MOVEMENT_COLUMNS)
        marks = ", ".join(["%s"] * len(_MOVEMENT_COLUMNS))
        return int(ex.fetch_value(f"INSERT INTO inv.stock_movements ({cols}) VALUES ({marks}) RETURNING id",
                                  [data.get(c) for c in _MOVEMENT_COLUMNS]))

    # ---- إعادة الحساب ----------------------------------------------------------------
    def layers_before(self, item_id: int, day: date, ex: Executor) -> list[dict]:
        """كمية وقيمة كل (مخزن + نوع + سعر تكلفة) آخر اليوم اللي قبل ``day`` — من الدفتر نفسه."""
        return ex.fetch_all(
            "SELECT warehouse_id, stock_kind, layer_cost, is_virtual, sum(qty) AS qty, sum(value) AS value "
            "FROM inv.stock_movements WHERE item_id = %s AND movement_date < %s "
            "GROUP BY warehouse_id, stock_kind, layer_cost, is_virtual", [item_id, day])

    def movements_from(self, item_id: int, day: date, ex: Executor) -> list[dict]:
        return ex.fetch_all(
            "SELECT id, source_type, source_id, source_no, line_no, movement_date, warehouse_id, stock_kind, qty, "
            "layer_cost, pair_id, is_virtual, unit_cost, value, kind_qty_after, kind_value_after, avg_cost_after, "
            "wh_qty_after, day_seq FROM inv.stock_movements "
            "WHERE item_id = %s AND movement_date >= %s ORDER BY movement_date, id",
            [item_id, day])

    def daily_qty(self, item_id: int, ex: Executor) -> list[dict]:
        """صافي كل (مخزن + نوع + سعر تكلفة) في كل يوم — مترتب بالتاريخ (للمقارنة بالرصيد قبل التعديل)."""
        return ex.fetch_all(
            "SELECT warehouse_id, stock_kind, layer_cost, movement_date, sum(qty) AS qty FROM inv.stock_movements "
            "WHERE item_id = %s GROUP BY warehouse_id, stock_kind, layer_cost, movement_date ORDER BY movement_date",
            [item_id])

    def save_computed(self, movement_id: int, values: dict[str, Any], ex: Executor) -> None:
        sets = ", ".join(f"{c} = %s" for c in _COMPUTED)
        ex.execute(f"UPDATE inv.stock_movements SET {sets} WHERE id = %s",
                   [values[c] for c in _COMPUTED] + [movement_id])

    def save_all_computed(self, rows: list[tuple[int, dict[str, Any]]], ex: Executor) -> None:
        """نفس ``save_computed`` لكل الحركات اللي اتغيّرت **في أمر واحد** (صنف عليه آلاف الحركات واتسجّله مستند بتاريخ قديم).

        لو القاعدة رفضت (سنة مقفولة / مفيش سنة …) بنرجع لنقطة قبل الأمر ونعدّل حركة حركة بترتيبها، فالرسالة اللي بتطلع
        هي بالظبط بتاعة أول حركة مرفوضة زي الأول.
        """
        if len(rows) < 2:
            for movement_id, values in rows:
                self.save_computed(movement_id, values, ex=ex)
            return
        sets = ", ".join(f"{c} = v.{c}" for c in _COMPUTED)
        arrays = ", ".join("%s::int[]" if c == "day_seq" else "%s::numeric[]" for c in _COMPUTED)
        ex.execute("SAVEPOINT stock_recompute")
        try:
            ex.execute(
                f"UPDATE inv.stock_movements m SET {sets} "
                f"FROM unnest(%s::bigint[], {arrays}) AS v(id, {', '.join(_COMPUTED)}) WHERE m.id = v.id",
                [[r[0] for r in rows]] + [[r[1][c] for r in rows] for c in _COMPUTED])
        except psycopg.Error:
            ex.execute("ROLLBACK TO SAVEPOINT stock_recompute")
            for movement_id, values in rows:
                self.save_computed(movement_id, values, ex=ex)
        ex.execute("RELEASE SAVEPOINT stock_recompute")

    def book(self, movement_ids: list[int], ex: Executor) -> None:
        """القيمة اللي اتحسبت دلوقتي = اللي هتتقيّد (الحركات الجديدة)."""
        if movement_ids:
            ex.execute("UPDATE inv.stock_movements SET booked_value = value WHERE id = ANY(%s)", [movement_ids])

    def refresh_balances(self, item_id: int, ex: Executor) -> None:
        """الأرصدة الحالية من الدفتر نفسه (المخازن · أسعار التكلفة · والمتوسط من آخر حركة اتحسبت)."""
        ex.execute("DELETE FROM inv.stock_balances WHERE item_id = %s", [item_id])
        ex.execute(
            "INSERT INTO inv.stock_balances (item_id, warehouse_id, stock_kind, qty) "
            "SELECT item_id, warehouse_id, stock_kind, sum(qty) FROM inv.stock_movements WHERE item_id = %s "
            "GROUP BY item_id, warehouse_id, stock_kind HAVING sum(qty) <> 0", [item_id])
        ex.execute("DELETE FROM inv.stock_layers WHERE item_id = %s", [item_id])
        ex.execute(
            "INSERT INTO inv.stock_layers (item_id, warehouse_id, stock_kind, cost, qty) "
            "SELECT item_id, warehouse_id, stock_kind, layer_cost, sum(qty) FROM inv.stock_movements "
            "WHERE item_id = %s AND layer_cost IS NOT NULL "
            "GROUP BY item_id, warehouse_id, stock_kind, layer_cost HAVING sum(qty) <> 0", [item_id])
        ex.execute("DELETE FROM inv.item_costs WHERE item_id = %s", [item_id])
        ex.execute(
            "INSERT INTO inv.item_costs (item_id, stock_kind, qty, value, avg_cost, last_date) "
            "SELECT DISTINCT ON (stock_kind) item_id, stock_kind, kind_qty_after, kind_value_after, "
            "coalesce(avg_cost_after, 0), movement_date FROM inv.stock_movements "
            "WHERE item_id = %s AND NOT is_virtual "
            "ORDER BY stock_kind, movement_date DESC, day_seq DESC, id DESC", [item_id])

    # ---- قراية -------------------------------------------------------------------
    def balance_now(self, item_id: int, warehouse_id: int | None, stock_kind: str | None,
                    ex: Executor | None = None) -> Decimal:
        return self._x(ex).fetch_value(
            "SELECT coalesce(sum(b.qty), 0) FROM inv.stock_balances b JOIN inv.warehouses w ON w.id = b.warehouse_id "
            "WHERE b.item_id = %s AND (%s::int IS NULL AND NOT w.is_virtual OR b.warehouse_id = %s) "
            "AND (%s::text IS NULL OR b.stock_kind = %s)",
            [item_id, warehouse_id, warehouse_id, stock_kind, stock_kind])

    def balances_in(self, item_ids: list[int], warehouse_id: int, stock_kind: str, day: date | None,
                    ex: Executor | None = None) -> dict[int, Decimal]:
        """رصيد كل صنف في المخزن والنوع: دلوقتي (``day`` = ``None``)، أو أقل رصيد آخر يوم من ``day`` لقدّام — ده اللي ينفع
        يخرج يوم ``day`` من غير ما يوم بعده يبقى بالسالب."""
        sql = ("SELECT item_id, qty FROM inv.stock_balances WHERE item_id = ANY(%s) AND warehouse_id = %s AND stock_kind = %s"
               if day is None else
               "WITH days AS (SELECT item_id, movement_date, sum(qty) AS q FROM inv.stock_movements "
               "  WHERE item_id = ANY(%s) AND warehouse_id = %s AND stock_kind = %s GROUP BY item_id, movement_date), "
               "run AS (SELECT *, sum(q) OVER (PARTITION BY item_id ORDER BY movement_date) AS bal FROM days) "
               "SELECT item_id, least(coalesce(sum(q) FILTER (WHERE movement_date <= %s), 0), "
               "  min(bal) FILTER (WHERE movement_date >= %s)) AS qty FROM run GROUP BY item_id")
        params = [item_ids, warehouse_id, stock_kind, *([] if day is None else [day, day])]
        return {int(r["item_id"]): r["qty"] for r in self._x(ex).fetch_all(sql, params)}

    def avg_cost(self, item_id: int, stock_kind: str, day: date | None, ex: Executor | None = None) -> Decimal | None:
        if day is None:
            return self._x(ex).fetch_value(
                "SELECT avg_cost FROM inv.item_costs WHERE item_id = %s AND stock_kind = %s", [item_id, stock_kind])
        return self._x(ex).fetch_value(
            "SELECT avg_cost_after FROM inv.stock_movements WHERE item_id = %s AND stock_kind = %s "
            "AND NOT is_virtual AND movement_date <= %s ORDER BY movement_date DESC, day_seq DESC, id DESC LIMIT 1",
            [item_id, stock_kind, day])

    def item_summary(self, item_id: int, ex: Executor | None = None) -> dict:
        x = self._x(ex)
        prices = x.fetch_all(
            f"SELECT l.stock_kind, l.cost, sum(l.qty) AS qty, sum({_LAYER_VALUE}) AS value FROM inv.stock_layers l "
            "JOIN inv.warehouses w ON w.id = l.warehouse_id WHERE l.item_id = %s AND NOT w.is_virtual "
            "GROUP BY l.stock_kind, l.cost HAVING sum(l.qty) <> 0 ORDER BY l.stock_kind, l.cost", [item_id])
        warehouses = x.fetch_all(
            "SELECT b.warehouse_id, w.name_ar, w.is_virtual, b.stock_kind, b.qty FROM inv.stock_balances b "
            "JOIN inv.warehouses w ON w.id = b.warehouse_id WHERE b.item_id = %s ORDER BY w.seq, b.stock_kind",
            [item_id])
        moved = bool(x.fetch_value("SELECT EXISTS (SELECT 1 FROM inv.stock_movements WHERE item_id = %s)", [item_id]))
        return {"prices": prices, "warehouses": warehouses, "has_movements": moved}

    def below_reorder_count(self, ex: Executor | None = None) -> int:
        return int(self._x(ex).fetch_value(
            "SELECT count(*) FROM inv.items i WHERE i.is_active AND NOT i.is_service AND i.reorder_level IS NOT NULL "
            "AND coalesce((SELECT sum(c.qty) FROM inv.item_costs c WHERE c.item_id = i.id), 0) <= i.reorder_level"))

    def total_value(self, ex: Executor | None = None) -> Decimal:
        return self._x(ex).fetch_value(f"SELECT coalesce(sum({_LAYER_VALUE}), 0) FROM inv.stock_layers l "
                                       "JOIN inv.warehouses w ON w.id = l.warehouse_id WHERE NOT w.is_virtual")

    def warehouse_summary(self, ex: Executor | None = None) -> dict[int, dict]:
        """لكل مخزن: عدد الأصناف اللي ليها رصيد + القيمة بأسعار تكلفة المخزن نفسه (الوهمي كميات بس)."""
        rows = self._x(ex).fetch_all(
            "SELECT w.id AS warehouse_id, coalesce(b.items, 0) AS items, "
            "CASE WHEN w.is_virtual THEN 0.00 ELSE coalesce(v.value, 0.00) END AS value FROM inv.warehouses w "
            "LEFT JOIN (SELECT warehouse_id, count(DISTINCT item_id) FILTER (WHERE qty > 0) AS items "
            "           FROM inv.stock_balances GROUP BY warehouse_id) b ON b.warehouse_id = w.id "
            f"LEFT JOIN (SELECT l.warehouse_id, sum({_LAYER_VALUE}) AS value FROM inv.stock_layers l "
            "           GROUP BY l.warehouse_id) v ON v.warehouse_id = w.id "
            "WHERE b.warehouse_id IS NOT NULL OR v.warehouse_id IS NOT NULL")
        return {int(r["warehouse_id"]): {"items": int(r["items"]), "value": r["value"]} for r in rows}

    def cost_differences(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT m.source_type, t.name_ar AS source_name, m.source_id, m.source_no, "
            "sum(m.value - m.booked_value) AS difference FROM inv.stock_movements m "
            "JOIN inv.stock_doc_types t ON t.code = m.source_type WHERE m.value <> m.booked_value "
            "GROUP BY m.source_type, t.name_ar, m.source_id, m.source_no ORDER BY m.source_type, m.source_id")

    # ---- طلبات إعادة الحساب (0052) -----------------------------------------------------
    def pending_recompute(self, ex: Executor) -> list[dict]:
        """الطلبات اللي لسه ماتنفذتش — مقفولة (اللي جهاز تاني ماسكها بتتعدّى)."""
        if not ex.fetch_value("SELECT to_regclass('inv.stock_recompute_requests') IS NOT NULL"):
            return []
        return ex.fetch_all("SELECT id, reason FROM inv.stock_recompute_requests WHERE done_at IS NULL "
                            "ORDER BY id FOR UPDATE SKIP LOCKED")

    def finish_recompute(self, request_ids: list[int], items_done: int, ex: Executor) -> None:
        ex.execute("UPDATE inv.stock_recompute_requests SET done_at = now(), items_done = %s WHERE id = ANY(%s)",
                   [items_done, request_ids])

    def first_movement_dates(self, ex: Executor) -> dict[int, date]:
        """كل صنف ليه حركات ← أول تاريخ."""
        rows = ex.fetch_all("SELECT item_id, min(movement_date) AS first_date FROM inv.stock_movements GROUP BY item_id")
        return {int(r["item_id"]): r["first_date"] for r in rows}

    def source_lines(self, source_type: str, source_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id AS movement_id, line_no, item_id, warehouse_id, stock_kind, qty, unit_cost, value, booked_value "
            "FROM inv.stock_movements WHERE source_type = %s AND source_id = %s ORDER BY line_no",
            [source_type, source_id])
