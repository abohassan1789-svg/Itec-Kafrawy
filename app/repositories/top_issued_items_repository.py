"""خروج البيع والصرف الوهمي المرحّل بالوحدة الأساسية، قبل المرتجعات."""
from app.repositories.warehouse_report_repository import WarehouseReportRepository

_SCOPE = """
    FROM inv.stock_movements m
    JOIN inv.items i ON i.id=m.item_id
    WHERE m.movement_date BETWEEN %(date_from)s AND %(date_to)s
      AND m.qty < 0 AND m.source_type IN ('sales_invoice', 'fake_dispatch')
      AND NOT i.is_service
      AND (%(source)s::text IS NULL OR m.source_type=%(source)s)
      AND (%(stock_kind)s::text IS NULL OR m.stock_kind=%(stock_kind)s)
      AND (%(warehouse_id)s::int IS NULL OR m.warehouse_id=%(warehouse_id)s)
      AND (%(unit_id)s::int IS NULL OR i.unit_id=%(unit_id)s)
      AND (%(item_id)s::int IS NULL OR i.id=%(item_id)s)
"""


class TopIssuedItemsRepository(WarehouseReportRepository):
    def ranking(self, scope):
        # النوافذ قبل حد الترتيب عشان المقام والبطاقات يفضلوا لكل الأصناف المطابقة.
        return self.db.fetch_all(f"""
            WITH amounts AS (
                SELECT i.id AS item_id, i.code, i.name, i.unit_id,
                       coalesce(sum(-m.qty) FILTER (WHERE m.source_type='sales_invoice'),0) AS sale,
                       coalesce(sum(-m.qty) FILTER (WHERE m.source_type='fake_dispatch'),0) AS issue,
                       sum(-m.qty) AS quantity
                {_SCOPE}
                GROUP BY i.id
            ), ranked AS (
                SELECT a.*, row_number() OVER (PARTITION BY unit_id ORDER BY quantity DESC, code, item_id) AS rank,
                       count(*) OVER unit AS unit_count, sum(sale) OVER unit AS unit_sale,
                       sum(issue) OVER unit AS unit_issue, sum(quantity) OVER unit AS unit_quantity
                FROM amounts a WINDOW unit AS (PARTITION BY unit_id)
            )
            SELECT r.*, u.name_ar AS unit FROM ranked r JOIN inv.units u ON r.unit_id=u.id
            WHERE %(limit)s::int IS NULL OR r.rank <= %(limit)s
            ORDER BY u.is_default DESC, u.name_ar, u.id, r.rank
        """, scope)

    def details(self, scope, size, offset):
        return self.db.fetch_all(f"""
            WITH lines AS (
                SELECT m.id, m.movement_date, m.day_seq, m.source_no, m.source_type, m.stock_kind,
                       m.warehouse_id, -m.qty AS quantity, count(*) OVER () AS line_count,
                       sum(-m.qty) OVER () AS total
                {_SCOPE}
                ORDER BY m.movement_date DESC, m.day_seq DESC, m.id DESC
                LIMIT %(size)s OFFSET %(offset)s
            )
            SELECT l.*, w.name_ar AS warehouse FROM lines l JOIN inv.warehouses w ON w.id=l.warehouse_id
            ORDER BY l.movement_date DESC, l.day_seq DESC, l.id DESC
        """, dict(scope, size=size, offset=offset))
