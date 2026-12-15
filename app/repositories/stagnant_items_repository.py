"""الأرصدة الموجبة في تاريخ، وآخر صرف وبداية الرصيد الحالي في نطاق التقرير."""
from app.repositories.stock_count_repository import StockCountRepository
from app.repositories.warehouse_report_repository import WarehouseReportRepository

_SCOPE = """
    FROM inv.stock_movements m
    JOIN inv.items i ON i.id=m.item_id
    WHERE m.movement_date <= %(date_to)s AND NOT i.is_service
      AND ((%(warehouse_id)s::int IS NULL AND NOT m.is_virtual) OR m.warehouse_id=%(warehouse_id)s)
      AND (%(item_id)s::int IS NULL OR m.item_id=%(item_id)s)
      AND (%(stock_kind)s::text IS NULL OR m.stock_kind=%(stock_kind)s)
      AND (%(unit_id)s::int IS NULL OR i.unit_id=%(unit_id)s)
"""


_HISTORY = f"""
WITH movements AS (
    SELECT m.item_id, m.warehouse_id, m.stock_kind, m.movement_date, m.qty, m.source_type,
           m.id, m.day_seq, m.source_no
    {_SCOPE}
), daily AS (
    SELECT item_id, movement_date, sum(qty) AS change,
           bool_or(qty<0 AND source_type IN ('sales_invoice','fake_dispatch')) AS issued
    FROM movements GROUP BY item_id, movement_date
), running AS (
    SELECT *, sum(change) OVER (PARTITION BY item_id ORDER BY movement_date) AS balance
    FROM daily
), history AS (
    SELECT item_id, sum(change) AS quantity,
           max(movement_date) FILTER (WHERE issued) AS last_issue,
           max(movement_date) FILTER (WHERE balance>0 AND balance-change<=0) AS started
    FROM running GROUP BY item_id HAVING sum(change)>0
)
"""


class StagnantItemsRepository(WarehouseReportRepository):
    def balances(self, scope, allow_cost):
        counts = StockCountRepository(self.db)
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            if scope["warehouse_id"] is not None:
                wh = counts.warehouse(scope["warehouse_id"], ex=tx)
                if not wh:
                    return None
                allow_cost = allow_cost and not wh["is_virtual"]
            # التجميع بنهاية اليوم يمنع طرفي التحويل الداخلي من تصفير عمر الرصيد.
            rows = tx.fetch_all(f"""
                {_HISTORY}, parts AS (
                    SELECT m.item_id, m.warehouse_id, m.stock_kind, sum(m.qty) AS part_qty
                    FROM movements m GROUP BY m.item_id, m.warehouse_id, m.stock_kind HAVING sum(m.qty)<>0
                )
                SELECT h.*, greatest(h.last_issue,h.started) AS since, i.code, i.name, i.unit_id, u.name_ar AS unit,
                       p.stock_kind, p.part_qty
                FROM history h JOIN parts p ON p.item_id=h.item_id
                JOIN inv.items i ON i.id=h.item_id JOIN inv.units u ON u.id=i.unit_id
                WHERE %(date_to)s::date - greatest(h.last_issue,h.started) >= %(days)s
                  AND (%(state)s::text IS NULL OR (h.last_issue IS NULL)=(%(state)s='never'))
                ORDER BY u.is_default DESC, u.name_ar, u.id, since, i.code, i.id
            """, scope)
            costs = None
            if allow_cost:
                costs = counts.average_costs([r["item_id"] for r in rows], scope["date_to"], ex=tx)
            return rows, costs

    def details(self, scope, limit, offset):
        return self.db.fetch_all(f"""
            {_HISTORY}, lines AS (
                SELECT m.movement_date, m.day_seq, m.id, m.warehouse_id, m.stock_kind, m.source_type,
                       m.source_no, m.qty, count(*) OVER () AS line_count,
                       h.quantity AS balance, h.last_issue, h.started,
                       sum(m.qty) OVER (ORDER BY m.movement_date,m.day_seq,m.id) AS after_qty
                FROM movements m JOIN history h ON h.item_id=m.item_id
                ORDER BY m.movement_date DESC,m.day_seq DESC,m.id DESC LIMIT %(limit)s OFFSET %(offset)s
            )
            SELECT l.*, w.name_ar AS warehouse FROM lines l JOIN inv.warehouses w ON w.id=l.warehouse_id
            ORDER BY l.movement_date DESC,l.day_seq DESC,l.id DESC
        """, dict(scope, limit=limit, offset=offset))
