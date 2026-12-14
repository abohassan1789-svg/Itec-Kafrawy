"""كارت الصنف من نفس حركات ونطاق تقرير المخزن."""
from app.repositories.warehouse_report_repository import _PRIOR, _SCOPE, WarehouseReportRepository


class ItemMovementRepository(WarehouseReportRepository):
    def card(self, scope, page, page_size):
        # نفس اللقطة للأرصدة وتفاصيل الصفحة حتى لو اتغيّر المخزون من جهاز تاني.
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            item = tx.fetch_one("""
                SELECT i.code, i.name, u.name_ar AS unit
                FROM inv.items i JOIN inv.units u ON u.id=i.unit_id
                WHERE i.id=%(item)s AND NOT i.is_service
            """, scope)
            if not item:
                return None
            totals = tx.fetch_one(f"""
                SELECT coalesce(sum(qty) FILTER (WHERE prior),0) AS opening,
                       coalesce(sum(qty) FILTER (WHERE NOT prior AND qty>0),0) AS received,
                       coalesce(sum(-qty) FILTER (WHERE NOT prior AND qty<0),0) AS issued,
                       coalesce(sum(qty),0) AS ending, count(*) FILTER (WHERE NOT prior) AS count
                FROM (SELECT m.qty, {_PRIOR} AS prior {_SCOPE}) movements
            """, scope)
            pages = max(1, (totals["count"] + page_size - 1) // page_size) if page_size else 1
            page = min(max(1, page), pages)
            params = dict(scope, opening=totals["opening"], limit=page_size,
                          offset=(page - 1) * (page_size or 0))
            # الرصيد التراكمي بيتحسب قبل LIMIT، والطرف المقابل بيتجاب بعد فلترة المخزن والنوع.
            rows = tx.fetch_all(f"""
                WITH lines AS (
                    SELECT m.id, m.pair_id, m.warehouse_id, m.movement_date, m.day_seq, m.source_type,
                           m.source_no, m.stock_kind, m.qty,
                           %(opening)s + sum(m.qty) OVER (
                               ORDER BY m.movement_date,m.day_seq,m.id ROWS UNBOUNDED PRECEDING
                           ) AS balance
                    {_SCOPE} AND NOT {_PRIOR}
                    ORDER BY m.movement_date,m.day_seq,m.id
                    LIMIT %(limit)s OFFSET %(offset)s
                )
                SELECT l.*, w.name_ar AS warehouse, p.warehouse_id AS other_id,
                       other.name_ar AS other_warehouse, p.stock_kind AS other_kind
                FROM lines l JOIN inv.warehouses w ON w.id=l.warehouse_id
                LEFT JOIN inv.stock_movements p ON l.source_type='transfer'
                    AND (p.id=l.pair_id OR p.pair_id=l.id)
                LEFT JOIN inv.warehouses other ON other.id=p.warehouse_id
                ORDER BY l.movement_date,l.day_seq,l.id
            """, params)
        return dict(**item, **totals, page=page, pages=pages, rows=rows, scope=scope)
