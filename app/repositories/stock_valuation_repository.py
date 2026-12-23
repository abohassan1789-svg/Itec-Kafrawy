"""قراءة الكميات ومتوسطات التكلفة والقيود في نفس لقطة PostgreSQL."""
from app.repositories.cost_difference_repository import CostDifferenceRepository
from app.repositories.stock_count_repository import StockCountRepository
from app.repositories.warehouse_report_repository import WarehouseReportRepository


# الرصيد آخر يوم ``date_to``: من كل الحركات (للتقارير)، أو الرصيد الحالي ناقص اللي اتحرّك بعد اليوم ده (للكروت:
# على 2 مليون حركة 0.7 ث ← 0.06). دفتر المخزون بيحدّث الأرصدة في نفس الحفظ، فالاتنين نفس الرقم.
_FROM_MOVEMENTS = """
                SELECT m.item_id, m.warehouse_id, m.stock_kind, sum(m.qty) AS qty
                FROM inv.stock_movements m
                WHERE NOT m.is_virtual AND m.movement_date <= %(date_to)s
                  AND (%(warehouse_id)s::int IS NULL OR m.warehouse_id = %(warehouse_id)s)
                  AND (%(item_id)s::int IS NULL OR m.item_id = %(item_id)s)
                  AND (%(stock_kind)s::text IS NULL OR m.stock_kind = %(stock_kind)s)
                GROUP BY m.item_id, m.warehouse_id, m.stock_kind
                HAVING sum(m.qty) <> 0"""
_FROM_CURRENT = """
                SELECT item_id, warehouse_id, stock_kind, sum(qty) AS qty
                FROM (SELECT item_id, warehouse_id, stock_kind, qty FROM inv.stock_balances
                      UNION ALL
                      SELECT item_id, warehouse_id, stock_kind, -sum(qty) FROM inv.stock_movements
                      WHERE movement_date > %(date_to)s
                      GROUP BY item_id, warehouse_id, stock_kind) x
                GROUP BY item_id, warehouse_id, stock_kind
                HAVING sum(qty) <> 0"""


class StockValuationRepository(WarehouseReportRepository):
    def valuation(self, scope, reconcile):
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            # التكرار في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة أبطأ.
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            return self.valuation_in(tx, scope, reconcile)

    def valuation_in(self, tx, scope, reconcile):
        """للتقييم والمطابقة في نفس لقطة القيود."""
        return self._valuation(tx, scope, reconcile, _FROM_MOVEMENTS)

    def current_in(self, tx, day):
        """كل المخازن آخر يوم ``day`` من جدول الأرصدة الحالية (لوحة المؤشرات)."""
        scope = dict(date_to=day, warehouse_id=None, item_id=None, stock_kind=None, unit_id=None)
        return scope, self._valuation(tx, scope, False, _FROM_CURRENT)

    def _valuation(self, tx, scope, reconcile, balances):
        counts = StockCountRepository(self.db)
        if scope["warehouse_id"] is not None:
            warehouse = counts.warehouse(scope["warehouse_id"], ex=tx)
            if not warehouse or warehouse["is_virtual"]:
                return None
        rows = tx.fetch_all(f"""
            WITH balances AS ({balances}
            )
            SELECT b.*, i.code, i.name, i.unit_id, u.name_ar AS unit, w.name_ar AS warehouse
            FROM balances b JOIN inv.items i ON i.id=b.item_id
            JOIN inv.units u ON u.id=i.unit_id
            JOIN inv.warehouses w ON w.id=b.warehouse_id
            WHERE NOT i.is_service AND NOT w.is_virtual
              AND (%(unit_id)s::int IS NULL OR i.unit_id=%(unit_id)s)
            ORDER BY i.code, i.id, w.seq, w.id, b.stock_kind
        """, scope)
        costs = counts.average_costs([r["item_id"] for r in rows], scope["date_to"], ex=tx)
        accounts = None
        if reconcile:
            accounts = CostDifferenceRepository(self.db).inventory_accounts_balance(tx, through=scope["date_to"])
        return rows, costs, accounts
