"""SQL أرصدة أسعار التكلفة (``inv.stock_layers`` — سكريبت 0080) — قراية بس.

الكتابة في ``StockLedgerRepository.refresh_balances`` مع باقي الأرصدة (جوه قفل الصنف).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db


class StockLayerRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def layers(self, item_id: int, warehouse_id: int, stock_kind: str, on_date: date | None = None,
               ex: Executor | None = None) -> list[dict[str, Any]]:
        """الأسعار اللي عليها رصيد ``[{"cost", "qty"}]`` من الأرخص للأغلى.

        بتاريخ: ``qty`` = أقل رصيد للسعر من اليوم ده لقدّام (اللي ينفع يخرج من غير ما يوم بعده يبقى بالسالب).
        """
        x = ex if ex is not None else self.db
        if on_date is None or not x.fetch_value(          # مفيش حركة بعد اليوم ده ← الرصيد الحالي هو نفسه (الشائع)
                "SELECT EXISTS (SELECT 1 FROM inv.stock_movements WHERE item_id = %s AND warehouse_id = %s "
                "AND stock_kind = %s AND movement_date > %s)", [item_id, warehouse_id, stock_kind, on_date]):
            return x.fetch_all(
                "SELECT cost, qty FROM inv.stock_layers "
                "WHERE item_id = %s AND warehouse_id = %s AND stock_kind = %s AND qty > 0 ORDER BY cost",
                [item_id, warehouse_id, stock_kind])
        return x.fetch_all(
            "WITH days AS (SELECT layer_cost, movement_date, sum(qty) AS q FROM inv.stock_movements "
            "  WHERE item_id = %s AND warehouse_id = %s AND stock_kind = %s AND layer_cost IS NOT NULL "
            "  GROUP BY layer_cost, movement_date), "
            "run AS (SELECT layer_cost, movement_date, q, "
            "  sum(q) OVER (PARTITION BY layer_cost ORDER BY movement_date) AS bal FROM days), "
            "free AS (SELECT layer_cost AS cost, least(coalesce(sum(q) FILTER (WHERE movement_date <= %s), 0), "
            "  min(bal) FILTER (WHERE movement_date >= %s)) AS qty FROM run GROUP BY layer_cost) "
            "SELECT cost, qty FROM free WHERE qty > 0 ORDER BY cost",
            [item_id, warehouse_id, stock_kind, on_date, on_date])

    def layers_many(self, places: list[tuple[int, int, str]], on_date: date) -> dict[tuple, list[dict[str, Any]]]:
        """``layers`` بتاريخ لكل (صنف، مخزن، نوع) في ``places`` — استعلام واحد، واللي عليه حركة بعد التاريخ (النادر)
        بيتحسب لوحده."""
        out: dict[tuple, list[dict[str, Any]]] = {place: [] for place in places}
        later = set()
        for r in self.db.fetch_all(
                "WITH p AS MATERIALIZED (SELECT p.*, EXISTS (SELECT 1 FROM inv.stock_movements m "
                "    WHERE m.item_id = p.item_id AND m.warehouse_id = p.warehouse_id AND m.stock_kind = p.stock_kind "
                "      AND m.movement_date > %s) AS later "
                "  FROM unnest(%s::bigint[], %s::bigint[], %s::text[]) AS p(item_id, warehouse_id, stock_kind)) "
                "SELECT p.item_id, p.warehouse_id, p.stock_kind, p.later, l.cost, l.qty FROM p "
                "LEFT JOIN inv.stock_layers l ON l.item_id = p.item_id AND l.warehouse_id = p.warehouse_id "
                "  AND l.stock_kind = p.stock_kind AND l.qty > 0 AND NOT p.later ORDER BY l.cost",
                [on_date, *(list(column) for column in zip(*places))]):
            place = (int(r["item_id"]), int(r["warehouse_id"]), r["stock_kind"])
            if r["later"]:
                later.add(place)
            elif r["cost"] is not None:
                out[place].append({"cost": r["cost"], "qty": r["qty"]})
        for place in later:
            out[place] = self.layers(*place, on_date)
        return out

    def all_costs(self, item_id: int, warehouse_id: int, stock_kind: str,
                  ex: Executor | None = None) -> list[dict[str, Any]]:
        """كل أسعار التكلفة اللي الصنف اتحرّك بيها في الشركة ``[{"cost", "qty"}]`` من الأرخص للأغلى، و``qty`` = رصيد السعر
        دلوقتي في المخزن والنوع دول (ممكن صفر أو بالسالب) — للبضاعة اللي راجعة."""
        return (ex if ex is not None else self.db).fetch_all(
            "SELECT c.cost, coalesce(l.qty, 0) AS qty FROM (SELECT DISTINCT layer_cost AS cost FROM inv.stock_movements "
            "  WHERE item_id = %s AND layer_cost IS NOT NULL) c "
            "LEFT JOIN inv.stock_layers l ON l.item_id = %s AND l.warehouse_id = %s AND l.stock_kind = %s "
            "  AND l.cost = c.cost ORDER BY c.cost", [item_id, item_id, warehouse_id, stock_kind])

    def known_costs(self, item_ids: list[int], ex: Executor | None = None) -> dict[int, list[Decimal]]:
        """كل أسعار التكلفة اللي كل صنف اتحرّك بيها في الشركة — من الأرخص للأغلى."""
        out: dict[int, list[Decimal]] = {}
        if item_ids:
            for r in (ex if ex is not None else self.db).fetch_all(
                    "SELECT DISTINCT item_id, layer_cost FROM inv.stock_movements WHERE item_id = ANY(%s) "
                    "AND layer_cost IS NOT NULL ORDER BY item_id, layer_cost", [sorted({int(i) for i in item_ids})]):
                out.setdefault(int(r["item_id"]), []).append(r["layer_cost"])
        return out

    def balances_many(self, places: list[tuple[int, int, str]],
                      ex: Executor | None = None) -> dict[tuple, dict[Decimal, Decimal]]:
        """رصيد كل سعر دلوقتي لكل (صنف، مخزن، نوع) — ومنه السالب، باستعلام واحد."""
        out: dict[tuple, dict[Decimal, Decimal]] = {place: {} for place in places}
        if places:
            for r in (ex if ex is not None else self.db).fetch_all(
                    "SELECT l.item_id, l.warehouse_id, l.stock_kind, l.cost, l.qty FROM inv.stock_layers l "
                    "JOIN unnest(%s::bigint[], %s::bigint[], %s::text[]) AS p(item_id, warehouse_id, stock_kind) "
                    "  ON l.item_id = p.item_id AND l.warehouse_id = p.warehouse_id AND l.stock_kind = p.stock_kind",
                    [list(column) for column in zip(*out)]):
                out[int(r["item_id"]), int(r["warehouse_id"]), r["stock_kind"]][r["cost"]] = r["qty"]
        return out

    def company_layers(self, item_ids: list[int], stock_kind: str, on_date: date,
                       ex: Executor | None = None) -> dict[tuple[int, Decimal], Decimal]:
        """رصيد كل (صنف، سعر) في كل المخازن الحقيقية آخر يوم ``on_date`` = الرصيد دلوقتي − اللي اتحرّك بعده."""
        return {(int(r["item_id"]), r["cost"]): r["qty"] for r in (ex if ex is not None else self.db).fetch_all(
            "SELECT item_id, cost, sum(qty) AS qty FROM ("
            "  SELECT item_id, cost, qty FROM inv.stock_layers WHERE item_id = ANY(%s) AND stock_kind = %s "
            "  UNION ALL SELECT item_id, layer_cost, -qty FROM inv.stock_movements WHERE item_id = ANY(%s) "
            "    AND stock_kind = %s AND movement_date > %s AND layer_cost IS NOT NULL) q GROUP BY item_id, cost",
            [item_ids, stock_kind, item_ids, stock_kind, on_date])}

    def crossing_limits(self, item_ids: list[int], stock_kind: str, on_date: date,
                        ex: Executor | None = None) -> dict[tuple[int, Decimal], Decimal]:
        """أقل رصيد لكل (صنف، سعر) في الشركة بعد كل تحويل خارج من النوع ده للنوع التاني **بعد** ``on_date``."""
        return {(int(r["item_id"]), r["cost"]): r["qty"] for r in (ex if ex is not None else self.db).fetch_all(
            "SELECT o.item_id, o.layer_cost AS cost, min("
            "  (SELECT coalesce(sum(l.qty), 0) FROM inv.stock_layers l WHERE l.item_id = o.item_id "
            "     AND l.stock_kind = o.stock_kind AND l.cost = o.layer_cost) "
            "  - (SELECT coalesce(sum(m.qty), 0) FROM inv.stock_movements m WHERE m.item_id = o.item_id "
            "       AND m.stock_kind = o.stock_kind AND m.layer_cost = o.layer_cost AND m.movement_date >= o.movement_date "
            "       AND (m.movement_date, m.day_seq, m.id) > (o.movement_date, o.day_seq, o.id))) AS qty "
            "FROM inv.stock_movements o JOIN inv.stock_movements i ON i.pair_id = o.id AND i.stock_kind <> o.stock_kind "
            "  AND NOT i.is_virtual "
            "WHERE o.item_id = ANY(%s) AND o.stock_kind = %s AND o.movement_date > %s AND o.layer_cost IS NOT NULL "
            "GROUP BY o.item_id, o.layer_cost", [item_ids, stock_kind, on_date])}

    def last_purchase_costs(self, item_ids: list[int], ex: Executor | None = None) -> dict[int, Decimal]:
        """تكلفة آخر شراء لكل صنف في الشركة كلها (بعد الخصم) — ولو مااتشراش: بضاعة أول المدة."""
        return {int(r["item_id"]): r["layer_cost"] for r in (ex if ex is not None else self.db).fetch_all(
            "SELECT DISTINCT ON (item_id) item_id, layer_cost FROM inv.stock_movements WHERE item_id = ANY(%s) "
            "AND layer_cost IS NOT NULL AND source_type IN ('purchase_invoice', 'opening_stock') "
            "ORDER BY item_id, source_type = 'purchase_invoice' DESC, movement_date DESC, id DESC", [item_ids])}
