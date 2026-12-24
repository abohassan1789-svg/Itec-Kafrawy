"""SQL أرصدة أسعار التكلفة (``inv.stock_layers`` — سكريبت 0079) — قراية بس.

الكتابة في ``StockLedgerRepository.refresh_balances`` مع باقي الأرصدة (جوه قفل الصنف).
"""

from __future__ import annotations

from datetime import date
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
        if on_date is None:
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
