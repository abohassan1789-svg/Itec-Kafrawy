"""سطور التحويلات المرحّلة، من غير تكرار طرفي دفتر المخزون."""
from app.repositories.stock_transfer_repository import StockTransferRepository
from app.repositories.warehouse_report_repository import WarehouseReportRepository

_LINES = """
    WITH lines AS (
        SELECT v.id, v.transfer_date, v.transfer_no, f.name_ar AS from_name, v.from_kind,
               t.name_ar AS to_name, v.to_kind, l.line_no, l.item_id, i.code, i.name,
               i.unit_id, u.name_ar AS unit, l.base_qty,
               CASE WHEN f.is_virtual OR t.is_virtual THEN 'virtual'
                    WHEN f.id=t.id THEN 'kind' ELSE 'wh' END AS route
        FROM inv.stock_transfers v
        JOIN inv.stock_transfer_lines l ON l.transfer_id=v.id
        JOIN inv.warehouses f ON f.id=v.from_warehouse_id
        JOIN inv.warehouses t ON t.id=v.to_warehouse_id
        JOIN inv.items i ON i.id=l.item_id
        JOIN inv.units u ON u.id=i.unit_id
        WHERE v.status='posted' AND v.transfer_date BETWEEN %(date_from)s AND %(date_to)s
          AND (%(source)s::int IS NULL OR f.id=%(source)s)
          AND (%(target)s::int IS NULL OR t.id=%(target)s)
          AND (%(item_id)s::int IS NULL OR i.id=%(item_id)s)
    ), matched AS (
        SELECT * FROM lines WHERE %(route)s::text IS NULL OR route=%(route)s
    )
"""


class StockTransferReportRepository(WarehouseReportRepository):
    def report(self, scope, page, page_size):
        # لقطة واحدة للبطاقات والصفحة حتى لو مستخدم تاني ألغى ترحيل مستند.
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            summary = tx.fetch_all(_LINES + """
                SELECT unit_id, unit, sum(base_qty) AS base_qty, count(*) AS count,
                       count(DISTINCT id) AS documents, count(DISTINCT item_id) AS items,
                       count(DISTINCT id) FILTER (WHERE route='wh') AS wh,
                       count(DISTINCT id) FILTER (WHERE route='kind') AS kind,
                       count(DISTINCT id) FILTER (WHERE route='virtual') AS virtual
                FROM matched GROUP BY GROUPING SETS ((), (unit_id, unit))
                ORDER BY unit_id NULLS FIRST
            """, scope)
            count = summary[0]["count"]
            pages = max(1, (count + page_size - 1) // page_size) if page_size else 1
            page = min(max(1, page), pages)
            rows = tx.fetch_all(_LINES + """
                SELECT * FROM matched ORDER BY transfer_date DESC, id DESC, line_no
                LIMIT %(limit)s OFFSET %(offset)s
            """, dict(scope, limit=page_size, offset=(page-1)*(page_size or 0)))
        return summary, rows, page, pages

    def document(self, transfer_id):
        repo = StockTransferRepository(self.db)
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            doc = repo.get_transfer(transfer_id, tx)
            if not doc or doc["status"] != "posted":
                return None
            doc["lines"] = repo.lines(transfer_id, tx)
            return doc
