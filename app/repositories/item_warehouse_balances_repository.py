"""أرصدة الأصناف وتوزيعها من نفس لقطة دفتر المخزون."""
from app.repositories.warehouse_report_repository import _SCOPE, _WAREHOUSES, WarehouseReportRepository


class ItemWarehouseBalancesRepository(WarehouseReportRepository):
    def balances(self, scope):
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            warehouses = tx.fetch_all(_WAREHOUSES)
            # إجمالي الصنف مباشرة من الحركات لمراجعة مجموع تفاصيل المخازن والنوع.
            lines = tx.fetch_all(f"""
                WITH amounts AS (
                    SELECT m.item_id, m.warehouse_id, sum(m.qty) AS ending,
                           sum(m.qty) FILTER (WHERE m.stock_kind='invoice') AS invoice,
                           sum(m.qty) FILTER (WHERE m.stock_kind='statement') AS statement
                    {_SCOPE}
                    GROUP BY GROUPING SETS ((m.item_id), (m.item_id, m.warehouse_id))
                )
                SELECT i.id, i.code, i.name, i.unit_id, u.name_ar AS unit,
                       a.warehouse_id, a.invoice, a.statement, a.ending
                FROM inv.items i JOIN inv.units u ON u.id=i.unit_id
                LEFT JOIN amounts a ON a.item_id=i.id
                WHERE NOT i.is_service AND (%(item)s::int IS NULL OR i.id=%(item)s)
                      AND (%(unit)s::int IS NULL OR i.unit_id=%(unit)s)
                ORDER BY i.code, i.id
            """, scope)
        return warehouses, lines
