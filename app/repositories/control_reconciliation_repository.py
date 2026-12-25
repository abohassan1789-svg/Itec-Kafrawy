"""القيود وتقييم المخزون من نفس اللقطة، من غير أي تعديل في البيانات.

``summary`` للشاشة والطباعة: التجميع في القاعدة (سطر لكل حساب + طرف، وسطر لكل يوم للمخزون).
``snapshot`` لتفاصيل حساب واحد وللإكسل: كل السطور.
"""
from app.repositories.cost_difference_repository import INVENTORY_ACCOUNTS
from app.repositories.stock_valuation_repository import StockValuationRepository, company_scope

# الربط بحساب السطر الأصلي مش مجموعة الطرف الحالية. UNION يمنع تكرار الحساب.
CONTROLS = f"""
    WITH controls AS (
        SELECT id, role_code AS kind FROM acc.accounts
         WHERE is_leaf AND role_code IN ('customers','suppliers','cash')
        UNION SELECT control_account_id, 'customers' FROM party.customer_groups
        UNION SELECT control_account_id, 'suppliers' FROM party.supplier_groups
        UNION SELECT id, 'engineers' FROM acc.accounts WHERE is_leaf AND party_kind = 'engineer'
        UNION SELECT account_id, 'cash' FROM cash.treasuries
        UNION SELECT account_id, 'inventory' FROM ({INVENTORY_ACCOUNTS}) inv
    )
    SELECT a.id, a.code, a.name_ar AS name, c.kind
      FROM controls c JOIN acc.accounts a ON a.id = c.id
     WHERE c.kind = ANY(%s) AND (%s::int IS NULL OR a.id = %s) ORDER BY a.code
"""
POSTED = """
      FROM acc.journal_lines l
      JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted'
     WHERE e.entry_date <= %s AND l.account_id = ANY(%s::int[])
"""
# السطر اللي مالوش طرف (أو حسابه مالوش خزينة) حسب نوع حساب الرقابة.
UNLINKED = {"customers": "l.customer_id IS NULL", "suppliers": "l.supplier_id IS NULL",
            "engineers": "l.engineer_id IS NULL",
            "cash": "NOT EXISTS (SELECT 1 FROM cash.treasuries t WHERE t.account_id = l.account_id)"}
# الطرف (أو الخزينة) اللي بيتجمّع عليه كل قسم، ومنين اسمه.
HOLDERS = {"customers": ("l.customer_id", "party.customers h ON h.id = s.holder_id"),
           "suppliers": ("l.supplier_id", "party.suppliers h ON h.id = s.holder_id"),
           "engineers": ("l.engineer_id", "party.sales_engineers h ON h.id = s.holder_id"),
           "cash": ("NULL::int", "cash.treasuries h ON h.account_id = s.account_id")}
STOCK_DAYS = """
    SELECT m.movement_date AS entry_date, sum(m.value) AS detail{documents}
      FROM inv.stock_movements m
      JOIN inv.warehouses w ON w.id = m.warehouse_id
      JOIN inv.items i ON i.id = m.item_id
     WHERE NOT m.is_virtual AND NOT w.is_virtual AND NOT i.is_service
       AND m.movement_date <= %s
     GROUP BY m.movement_date ORDER BY m.movement_date
"""
DOCUMENTS = ", string_agg(DISTINCT m.source_no, ' · ' ORDER BY m.source_no) AS documents"


class ControlReconciliationRepository:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _begin(tx):
        tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        # التكرار في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة أبطأ.
        tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")

    def _stock(self, tx, day, documents):
        scope = company_scope(day)
        valuation = StockValuationRepository(self.db).valuation_in(tx, scope, reconcile=False)
        daily = tx.fetch_all(STOCK_DAYS.format(documents=DOCUMENTS if documents else ""), [day])
        return dict(scope=scope, valuation=valuation, daily=daily)

    def summary(self, day, groups):
        """الحسابات · مجموع كل (حساب + طرف) بنوع القسم · أول سطرين من غير ربط · المخزون باليوم."""
        with self.db.atomic() as tx:
            self._begin(tx)
            controls = tx.fetch_all(CONTROLS, [list(groups), None, None])
            totals, examples = [], {}
            # استعلام لكل قسم بتجميع على عمود واحد: بيتوزّع على الأنوية فبيفضل سريع مع التكرار.
            for kind, (holder, source) in HOLDERS.items():
                accounts = [c["id"] for c in controls if c["kind"] == kind]
                if not accounts:
                    continue
                found = tx.fetch_all(f"""
                    WITH sums AS (
                        SELECT l.account_id, {holder} AS holder_id, count(*) AS lines,
                               sum(l.debit) AS debit, sum(l.credit) AS credit
                        {POSTED} GROUP BY 1, 2
                    )
                    SELECT s.account_id, %s AS kind, s.lines, s.debit, s.credit, h.code || ' — ' || h.name_ar AS holder
                      FROM sums s LEFT JOIN {source}
                """, [day, accounts, kind])
                totals += found
                for account_id in sorted({t["account_id"] for t in found if not t["holder"]}):
                    examples[account_id, kind] = tx.fetch_all(f"""
                        SELECT e.entry_no, e.source_no, l.debit, l.credit
                        {POSTED} AND {UNLINKED[kind]}
                         ORDER BY e.entry_date, e.id, l.line_no LIMIT 2
                    """, [day, [account_id]])
            stock = None
            if "inventory" in groups:
                stock = self._stock(tx, day, documents=False)
                accounts = [c["id"] for c in controls if c["kind"] == "inventory"]
                stock["ledger"] = tx.fetch_all(f"""
                    SELECT e.entry_date, sum(l.debit) - sum(l.credit) AS amount
                    {POSTED} GROUP BY e.entry_date
                """, [day, accounts]) if accounts else []
            return controls, totals, examples, stock

    def snapshot(self, day, groups, account_id=None):
        with self.db.atomic() as tx:
            self._begin(tx)
            controls = tx.fetch_all(CONTROLS, [list(groups), account_id, account_id])
            lines = tx.fetch_all("""
                SELECT l.account_id, e.entry_date, e.entry_no, e.source_no, l.debit, l.credit,
                       coalesce(nullif(btrim(l.description), ''), e.description) AS description,
                       cu.code || ' — ' || cu.name_ar AS customers,
                       su.code || ' — ' || su.name_ar AS suppliers,
                       en.code || ' — ' || en.name_ar AS engineers,
                       t.code || ' — ' || t.name_ar AS cash
                  FROM acc.journal_lines l
                  JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted'
                  LEFT JOIN party.customers cu ON cu.id = l.customer_id
                  LEFT JOIN party.suppliers su ON su.id = l.supplier_id
                  LEFT JOIN party.sales_engineers en ON en.id = l.engineer_id
                  LEFT JOIN cash.treasuries t ON t.account_id = l.account_id
                 WHERE e.entry_date <= %s AND l.account_id = ANY(%s::int[])
                 ORDER BY e.entry_date, e.id, l.line_no
            """, [day, [c["id"] for c in controls]])
            stock = self._stock(tx, day, documents=True) if "inventory" in groups else None
            return controls, lines, stock
