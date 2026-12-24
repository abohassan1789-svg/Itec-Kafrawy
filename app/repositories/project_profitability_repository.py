"""سطور الربحية بالجنيه من نفس نطاق قائمة الدخل، وبُعد الأمر على السطر نفسه."""

from psycopg.pq import TransactionStatus

# Keep the candidate list and the ANY parameter bounded even in a huge project catalog.
SEARCH_LIMIT = 10_000

NO_ENGINEER = 0                                # قيمة الفلتر للأوامر اللي من غير مهندس (``None`` = الكل)


COMMISSION_DOC = "engineer_commission"         # مستند «صرف نسبة مهندس مبيعات» (0077)
# سطر نسبة المهندس: مستندها، أو أي قيد على حسابها الافتراضي. التعريف الوحيد: بند التقرير (``is_commission``) واللي بيتشال
# من أساس حساب النسبة (``before_commission``) نفس السطور بالظبط.
COMMISSION_LINE = f"""(e.source_type IS NOT DISTINCT FROM '{COMMISSION_DOC}' OR l.account_id IS NOT DISTINCT FROM
                    (SELECT account_id FROM acc.default_accounts WHERE key = 'eng_commission'))"""


def engineer_condition(engineer):
    """شرط المهندس على الأمر ``p`` (بـ ``%(engineer)s``)، وفاضي = الكل."""
    if engineer is None:
        return ""
    return "p.engineer_id IS NULL" if engineer == NO_ENGINEER else "p.engineer_id = %(engineer)s"


class ProjectProfitabilityRepository:
    def __init__(self, db):
        self.db = db

    def customers(self, customer_id=None):
        return self.db.fetch_all("""
            SELECT c.id, c.code, c.name_ar AS name, c.is_active
              FROM party.customers c
             WHERE EXISTS (SELECT 1 FROM acc.projects p WHERE p.customer_id = c.id)
               AND (%(id)s::int IS NULL OR c.id = %(id)s)
             ORDER BY c.name_ar, c.code
        """, {"id": customer_id})

    def engineers(self, engineer_id=None):
        """المهندسين اللي عليهم أوامر (الموقوف معاهم) بعدد أوامرهم — أو واحد برقمه حتى لو مابقاش عليه أوامر."""
        return self.db.fetch_all("""
            SELECT e.id, e.code, e.name_ar AS name, e.is_active, coalesce(o.orders, 0) AS orders
              FROM party.sales_engineers e
              LEFT JOIN (SELECT p.engineer_id, count(*) AS orders FROM acc.projects p
                          WHERE p.engineer_id IS NOT NULL GROUP BY p.engineer_id) o ON o.engineer_id = e.id
             WHERE CASE WHEN %(id)s::int IS NULL THEN o.orders > 0 ELSE e.id = %(id)s END
             ORDER BY e.name_ar
        """, {"id": engineer_id})

    def searched_lines(self, date_from, date_to, status, customer_id, engineer, matches):
        """Match names once per project, in the same snapshot as the journal details."""
        args = (date_from, date_to, status, customer_id, engineer)
        if self.db.connection().info.transaction_status != TransactionStatus.IDLE:
            # A caller-owned transaction may be READ COMMITTED. Keep the single-statement path.
            return (row for row in self.lines(*args) if matches(row))
        by_engineer = "" if engineer is None else f"AND {engineer_condition(engineer)}"
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            candidates = tx.fetch_all(f"""
                SELECT p.id, p.code, p.name, coalesce(c.name_ar, 'بدون عميل') AS customer,
                       c.code AS customer_code
                  FROM acc.projects p LEFT JOIN party.customers c ON c.id = p.customer_id
                 WHERE (%(status)s::text IS NULL OR p.status = %(status)s)
                   AND (%(customer)s::int IS NULL OR coalesce(p.customer_id, 0) = %(customer)s)
                   {by_engineer}
                 LIMIT %(cap)s
            """, {"status": status, "customer": customer_id, "engineer": engineer, "cap": SEARCH_LIMIT + 1})
            if len(candidates) > SEARCH_LIMIT:
                return (row for row in self.lines(*args, ex=tx) if matches(row))
            ids = [p["id"] for p in candidates if matches(p)]
            if not ids:
                return []
            return self.lines(*args, orders=ids if len(ids) < len(candidates) else None, ex=tx)

    def lines(self, date_from, date_to, status, customer_id, engineer=None, orders=None, before_commission=False, *, ex=None):
        """``engineer``: رقم المهندس · ``None`` = الكل · ``NO_ENGINEER`` = الأوامر اللي من غير مهندس · ``orders`` = أوامر معيّنة (لوحة المؤشرات).
        ``before_commission`` = من غير نسبة المهندس نفسها (``COMMISSION_LINE``) — النسبة بتتحسب على الربح قبلها.

        شرطه بيتضاف لما يتختار بس: لو فضل ``IS NULL OR`` في «الكل» القاعدة بتختار خطة أبطأ مع التكرار."""
        by_engineer = "" if engineer is None else f"AND {engineer_condition(engineer)}"
        only = "" if orders is None else "AND p.id = ANY(%(orders)s::int[])"
        no_commission = "" if not before_commission else f"AND NOT {COMMISSION_LINE}"
        # استعلام واحد للملخص والتفاصيل. الربط برأس المصروف فقط، لأن القيد متوزّع بالفعل.
        return (ex if ex is not None else self.db).fetch_all(f"""
            SELECT p.id AS project_id, p.code, p.name, p.status, p.customer_id,
                   coalesce(c.name_ar, 'بدون عميل') AS customer, c.code AS customer_code,
                   e.entry_date, e.entry_no, e.source_type, e.source_no, x.alloc_mode,
                   a.code || ' — ' || a.name_ar AS account, a.account_type, a.classification, a.role_code,
                   coalesce(nullif(btrim(l.description), ''), e.description) AS description,
                   l.id, l.debit, l.credit, l.credit - l.debit AS effect, {COMMISSION_LINE} AS is_commission
              FROM acc.journal_lines l
              JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted'
              JOIN acc.accounts a ON a.id = l.account_id AND a.statement = 'is'
              JOIN acc.projects p ON p.id = l.project_id
              LEFT JOIN party.customers c ON c.id = p.customer_id
              LEFT JOIN exp.expenses x ON e.source_type = 'expense' AND x.id = e.source_id
             WHERE e.entry_date BETWEEN %(start)s AND %(end)s
               AND e.source_type IS DISTINCT FROM 'year_closing'
               AND (%(status)s::text IS NULL OR p.status = %(status)s)
               AND (%(customer)s::int IS NULL OR coalesce(p.customer_id, 0) = %(customer)s)
               {by_engineer} {only} {no_commission}
             ORDER BY e.entry_date, e.id, l.line_no
        """, {"start": date_from, "end": date_to, "status": status, "customer": customer_id,
              "engineer": engineer, "orders": orders})
