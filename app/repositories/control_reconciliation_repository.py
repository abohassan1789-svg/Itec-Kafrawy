"""القيود وتقييم المخزون من نفس اللقطة، من غير أي تعديل في البيانات."""
from app.repositories.cost_difference_repository import INVENTORY_ACCOUNTS
from app.repositories.stock_valuation_repository import StockValuationRepository


class ControlReconciliationRepository:
    def __init__(self, db):
        self.db = db

    def snapshot(self, day, groups):
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            # الربط بحساب السطر الأصلي مش مجموعة الطرف الحالية. UNION يمنع تكرار الحساب.
            controls = tx.fetch_all(f"""
                WITH controls AS (
                    SELECT id, role_code AS kind FROM acc.accounts
                     WHERE is_leaf AND role_code IN ('customers','suppliers','cash')
                    UNION SELECT control_account_id, 'customers' FROM party.customer_groups
                    UNION SELECT control_account_id, 'suppliers' FROM party.supplier_groups
                    UNION SELECT account_id, 'cash' FROM cash.treasuries
                    UNION SELECT account_id, 'inventory' FROM ({INVENTORY_ACCOUNTS}) inv
                )
                SELECT a.id, a.code, a.name_ar AS name, c.kind
                  FROM controls c JOIN acc.accounts a ON a.id = c.id
                 WHERE c.kind = ANY(%s) ORDER BY a.code
            """, [list(groups)])
            lines = tx.fetch_all("""
                SELECT l.account_id, e.entry_date, e.entry_no, e.source_no, l.debit, l.credit,
                       coalesce(nullif(btrim(l.description), ''), e.description) AS description,
                       cu.code || ' — ' || cu.name_ar AS customers,
                       su.code || ' — ' || su.name_ar AS suppliers,
                       t.code || ' — ' || t.name_ar AS cash
                  FROM acc.journal_lines l
                  JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted'
                  LEFT JOIN party.customers cu ON cu.id = l.customer_id
                  LEFT JOIN party.suppliers su ON su.id = l.supplier_id
                  LEFT JOIN cash.treasuries t ON t.account_id = l.account_id
                 WHERE e.entry_date <= %s AND l.account_id = ANY(%s::int[])
                 ORDER BY e.entry_date, e.id, l.line_no
            """, [day, [c["id"] for c in controls]])
            stock = None
            if "inventory" in groups:
                scope = dict(date_to=day, warehouse_id=None, item_id=None, stock_kind=None, unit_id=None)
                valuation = StockValuationRepository(self.db).valuation_in(tx, scope, reconcile=False)
                daily = tx.fetch_all("""
                    SELECT m.movement_date AS entry_date, sum(m.value) AS detail,
                           string_agg(DISTINCT m.source_no, ' · ' ORDER BY m.source_no) AS documents
                      FROM inv.stock_movements m
                      JOIN inv.warehouses w ON w.id = m.warehouse_id
                      JOIN inv.items i ON i.id = m.item_id
                     WHERE NOT m.is_virtual AND NOT w.is_virtual AND NOT i.is_service
                       AND m.movement_date <= %s
                     GROUP BY m.movement_date ORDER BY m.movement_date
                """, [day])
                stock = dict(scope=scope, valuation=valuation, daily=daily)
            return controls, lines, stock
