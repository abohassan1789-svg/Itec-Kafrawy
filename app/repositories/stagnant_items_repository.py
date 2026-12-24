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


_RUNNING = """running AS (
    SELECT *, sum(change) OVER (PARTITION BY item_id ORDER BY movement_date) AS balance
    FROM daily
), history AS (
    SELECT item_id, sum(change) AS quantity,
           max(movement_date) FILTER (WHERE issued) AS last_issue,
           max(movement_date) FILTER (WHERE balance>0 AND balance-change<=0) AS started
    FROM running GROUP BY item_id HAVING sum(change)>0
)"""
_HISTORY = f"""
WITH movements AS (
    SELECT m.item_id, m.warehouse_id, m.stock_kind, m.movement_date, m.qty, m.source_type,
           m.id, m.day_seq, m.source_no
    {_SCOPE}
), daily AS (
    SELECT item_id, movement_date, sum(qty) AS change,
           bool_or(qty<0 AND source_type IN ('sales_invoice','fake_dispatch')) AS issued
    FROM movements GROUP BY item_id, movement_date
), {_RUNNING}
"""
_CANDIDATES = _SCOPE + "      AND m.item_id = ANY(%(candidates)s::int[])\n"


class StagnantItemsRepository(WarehouseReportRepository):
    def balances(self, scope, allow_cost):
        """(سطر لكل مخزن ونوع، ومع ``allow_cost`` لكل سعر تكلفة زي تقييم المخزون · التكلفة معروضة ولا لأ)."""
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            if scope["warehouse_id"] is not None:
                wh = StockCountRepository(self.db).warehouse(scope["warehouse_id"], ex=tx)
                if not wh:
                    return None
                allow_cost = allow_cost and not wh["is_virtual"]
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            # ١) مجموع كل صنف وآخر صرف (تجميع بسيط بيتوزّع على الأنوية). اللي آخر صرف ليه قريب خارج التقرير
            #    من غير ما نحتاج بداية رصيده.
            totals = tx.fetch_all(f"""
                SELECT m.item_id {_SCOPE}
                GROUP BY m.item_id
                HAVING sum(m.qty) > 0
                   AND coalesce(%(date_to)s::date - max(m.movement_date) FILTER (
                           WHERE m.qty<0 AND m.source_type IN ('sales_invoice','fake_dispatch')) >= %(days)s, true)
                   AND (%(state)s::text IS NULL OR (%(state)s='never') = (count(*) FILTER (
                           WHERE m.qty<0 AND m.source_type IN ('sales_invoice','fake_dispatch')) = 0))
            """, scope)
            # ٢) الرصيد يوم بيوم للأصناف المرشّحة بس. التجميع بنهاية اليوم يمنع طرفي التحويل الداخلي من تصفير عمر الرصيد.
            #    كل جزء بيقرا الجدول مباشرة (من غير CTE مشترك متخزّن) عشان القاعدة توزّعه على الأنوية.
            layer, cost = (", m.layer_cost", ", p.layer_cost AS cost") if allow_cost else ("", "")
            rows = tx.fetch_all(f"""
                WITH daily AS (
                    SELECT m.item_id, m.movement_date, sum(m.qty) AS change,
                           bool_or(m.qty<0 AND m.source_type IN ('sales_invoice','fake_dispatch')) AS issued
                    {_CANDIDATES} GROUP BY m.item_id, m.movement_date
                ), {_RUNNING}, parts AS (
                    SELECT m.item_id, m.warehouse_id, m.stock_kind{layer}, sum(m.qty) AS qty
                    {_CANDIDATES} GROUP BY m.item_id, m.warehouse_id, m.stock_kind{layer} HAVING sum(m.qty)<>0
                )
                SELECT h.*, greatest(h.last_issue,h.started) AS since, i.code, i.name, i.unit_id, u.name_ar AS unit,
                       p.stock_kind, p.qty{cost}
                FROM history h JOIN parts p ON p.item_id=h.item_id
                JOIN inv.items i ON i.id=h.item_id JOIN inv.units u ON u.id=i.unit_id
                WHERE %(date_to)s::date - greatest(h.last_issue,h.started) >= %(days)s
                  AND (%(state)s::text IS NULL OR (h.last_issue IS NULL)=(%(state)s='never'))
                ORDER BY u.is_default DESC, u.name_ar, u.id, since, i.code, i.id, p.stock_kind{", cost" if allow_cost else ""}
            """, dict(scope, candidates=[r["item_id"] for r in totals]))
            return rows, allow_cost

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
