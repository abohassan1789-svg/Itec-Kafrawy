"""قراءة كميات دفتر المخزون بالوحدات الأساسية."""
from app.database.db import Database, get_db

_WAREHOUSES = "SELECT id,name_ar AS name,is_virtual FROM inv.warehouses ORDER BY seq,id"
_SCOPE = """
    FROM inv.stock_movements m
    WHERE m.movement_date <= %(end)s
      AND (%(wh)s::int IS NULL OR m.warehouse_id = %(wh)s)
      AND (NOT %(real)s OR NOT m.is_virtual)
      AND (%(kind)s::text IS NULL OR m.stock_kind = %(kind)s)
      AND (%(item)s::int IS NULL OR m.item_id = %(item)s)
"""
_PRIOR = """(m.movement_date < %(start)s OR
             (m.movement_date = %(start)s AND m.source_type = 'opening_stock'))"""


class WarehouseReportRepository:
    def __init__(self, db: Database | None = None):
        self.db = db or get_db()

    def items(self):
        return self.db.fetch_all(
            "SELECT i.id, i.code, i.name, i.unit_id, u.name_ar AS unit FROM inv.items i "
            "JOIN inv.units u ON u.id=i.unit_id WHERE NOT i.is_service ORDER BY i.code")

    def warehouses(self):
        return self.db.fetch_all(_WAREHOUSES)

    def totals(self, scope):
        return self.db.fetch_all(f"""
            WITH amounts AS (
                SELECT m.item_id, {_PRIOR} AS prior, m.source_type, m.qty > 0 AS incoming, sum(m.qty) AS qty
                {_SCOPE}
                GROUP BY 1,2,3,4
            )
            SELECT i.id, i.code, i.name, i.unit_id, u.name_ar AS unit,
                   a.prior, a.source_type, a.incoming, a.qty
            FROM amounts a JOIN inv.items i ON i.id=a.item_id
            JOIN inv.units u ON u.id=i.unit_id
            ORDER BY i.code, i.id
        """, scope)

    def lines(self, scope, limit, offset):
        return self.db.fetch_all(f"""
            SELECT s.movement_date, s.source_no, s.source_type, s.stock_kind, s.qty,
                   w.name_ar AS warehouse
            FROM (
                SELECT m.* {_SCOPE} AND NOT {_PRIOR}
                ORDER BY m.movement_date, m.day_seq, m.id LIMIT %(limit)s OFFSET %(offset)s
            ) s JOIN inv.warehouses w ON w.id=s.warehouse_id
            ORDER BY s.movement_date, s.day_seq, s.id
        """, dict(scope, limit=limit, offset=offset))
