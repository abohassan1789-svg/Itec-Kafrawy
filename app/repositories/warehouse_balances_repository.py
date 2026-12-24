"""أرصدة مخزن واحد ورصيد كل سعر تكلفة فيه في نفس لقطة القراءة."""
from app.repositories.stock_count_repository import StockCountRepository
from app.repositories.warehouse_report_repository import _PRIOR, _SCOPE, WarehouseReportRepository


class WarehouseBalancesRepository(WarehouseReportRepository):
    def warehouses(self):
        return self.db.fetch_all(
            "SELECT id, name_ar AS name, is_virtual, is_default FROM inv.warehouses ORDER BY seq")

    def balances(self, scope, allow_cost):
        counts = StockCountRepository(self.db)
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            # التكرار في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة أبطأ.
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            warehouse = counts.warehouse(scope["wh"], ex=tx)
            if not warehouse:
                return None
            rows = tx.fetch_all(f"""
                WITH moves AS (
                    SELECT m.item_id, m.stock_kind, m.qty, {_PRIOR} AS prior
                    {_SCOPE}
                ), amounts AS (
                    SELECT item_id,
                           sum(qty) FILTER (WHERE stock_kind='invoice') AS invoice,
                           sum(qty) FILTER (WHERE stock_kind='statement') AS statement,
                           sum(qty) FILTER (WHERE prior) AS opening,
                           sum(qty) FILTER (WHERE NOT prior AND qty>0) AS received,
                           sum(-qty) FILTER (WHERE NOT prior AND qty<0) AS issued
                    FROM moves GROUP BY item_id
                )
                SELECT i.id, i.code, i.name, i.unit_id, u.name_ar AS unit,
                       coalesce(a.invoice,0) AS invoice, coalesce(a.statement,0) AS statement,
                       coalesce(a.opening,0) AS opening, coalesce(a.received,0) AS received,
                       coalesce(a.issued,0) AS issued
                FROM inv.items i JOIN inv.units u ON u.id=i.unit_id
                LEFT JOIN amounts a ON a.item_id=i.id
                WHERE NOT i.is_service AND (%(item)s::int IS NULL OR i.id=%(item)s)
                      AND (%(unit)s::int IS NULL OR i.unit_id=%(unit)s)
                ORDER BY i.code,i.id
            """, scope)
            costs = None
            if allow_cost and not warehouse["is_virtual"]:
                costs = counts.book_layers(scope["wh"], scope["end"], [scope["item"]] if scope["item"] else None, ex=tx)
        return warehouse, rows, costs
