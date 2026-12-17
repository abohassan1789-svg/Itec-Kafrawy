"""كارت حركة الأصناف من نفس حركات ونطاق تقرير المخزن."""
from app.repositories.warehouse_report_repository import _PRIOR, _SCOPE, WarehouseReportRepository


class ItemMovementRepository(WarehouseReportRepository):
    def card(self, scope, page, page_size):
        # نفس اللقطة للأرصدة وتفاصيل الصفحة حتى لو اتغيّر المخزون من جهاز تاني.
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            items = tx.fetch_all(f"""
                WITH moves AS (
                    SELECT m.item_id, m.qty, {_PRIOR} AS prior {_SCOPE}
                )
                SELECT i.id AS item_id, i.code, i.name, i.unit_id, u.name_ar AS unit,
                       coalesce(sum(qty) FILTER (WHERE prior),0) AS opening,
                       coalesce(sum(qty) FILTER (WHERE NOT prior AND qty>0),0) AS received,
                       coalesce(sum(-qty) FILTER (WHERE NOT prior AND qty<0),0) AS issued,
                       coalesce(sum(qty),0) AS ending, count(*) FILTER (WHERE NOT prior) AS count
                FROM inv.items i JOIN inv.units u ON u.id=i.unit_id
                LEFT JOIN moves ON moves.item_id=i.id
                WHERE NOT i.is_service AND (%(item)s::int IS NULL OR i.id=%(item)s)
                GROUP BY i.id, u.name_ar ORDER BY i.code, i.id
            """, scope)
            if not items and scope["item"] is not None:
                return None
            # في عرض الكل، الصنف الساكن له سطر واحد بالرصيد بدون مستند.
            count = sum(i["count"] for i in items)
            line_count = sum(max(1, i["count"]) for i in items) if scope["item"] is None else count
            pages = max(1, (line_count + page_size - 1) // page_size) if page_size else 1
            page = min(max(1, page), pages)
            params = dict(scope, limit=page_size, offset=(page - 1) * (page_size or 0))
            # صافي الحركة يبدأ من الصفر لكل صنف قبل تقسيم الصفحات. الخدمة بتضيف افتتاحي الصنف.
            rows = tx.fetch_all(f"""
                WITH period AS (
                    SELECT m.id, m.item_id, m.pair_id, m.warehouse_id, m.movement_date, m.day_seq,
                           m.source_type, m.source_no, m.stock_kind, m.qty
                    {_SCOPE} AND NOT {_PRIOR}
                ), items AS (
                    -- ترتيب الأصناف بالكود مرة واحدة، والحركات بعدين بأرقام بدل مقارنة النص في كل حركة.
                    SELECT i.id, i.code, row_number() OVER (ORDER BY i.code, i.id) AS pos
                    FROM inv.items i
                    WHERE NOT i.is_service AND (%(item)s::int IS NULL OR i.id=%(item)s)
                ), lines AS (
                    SELECT i.id AS item_id, i.code, m.id, m.pair_id, m.warehouse_id, m.movement_date,
                           m.day_seq, m.source_type, m.source_no, m.stock_kind, m.qty,
                           sum(m.qty) OVER ordered AS net, row_number() OVER ordered AS seq,
                           row_number() OVER (ORDER BY i.pos, m.movement_date, m.day_seq, m.id) AS ord
                    FROM items i LEFT JOIN period m ON i.id=m.item_id
                    WHERE %(item)s::int IS NULL OR m.id IS NOT NULL
                    WINDOW ordered AS (PARTITION BY i.pos ORDER BY m.movement_date,m.day_seq,m.id
                                       ROWS UNBOUNDED PRECEDING)
                    ORDER BY ord
                    LIMIT %(limit)s OFFSET %(offset)s
                )
                SELECT l.item_id, l.code, l.id, l.pair_id, l.warehouse_id, l.movement_date, l.day_seq, l.source_type,
                       l.source_no, l.stock_kind, l.qty, l.net, l.seq, w.name_ar AS warehouse,
                       coalesce(fwd.warehouse_id, back.warehouse_id) AS other_id,
                       other.name_ar AS other_warehouse, coalesce(fwd.stock_kind, back.stock_kind) AS other_kind
                FROM lines l LEFT JOIN inv.warehouses w ON w.id=l.warehouse_id
                -- الطرف التاني للتحويل بربطين بيساوي بدل OR: الـ OR كان بيدوّر بفهرسين لكل سطر حتى لو مش تحويل.
                LEFT JOIN inv.stock_movements fwd ON l.source_type='transfer' AND fwd.id=l.pair_id
                LEFT JOIN inv.stock_movements back ON l.source_type='transfer' AND back.pair_id=l.id
                LEFT JOIN inv.warehouses other ON other.id=coalesce(fwd.warehouse_id, back.warehouse_id)
                ORDER BY l.ord
            """, params)
        return dict(items=items, item_count=len(items), count=count, line_count=line_count,
                    page=page, pages=pages, rows=rows, scope=scope)
