"""سطور الربحية بالجنيه من نفس نطاق قائمة الدخل، وبُعد الأمر على السطر نفسه."""


def engineer_key(value):
    """الاسم بيتكتب بالإيد ← «أحمد» و«احمد» نفس المهندس (زي بحث الشاشة)."""
    return f"lower(translate({value}, 'أإآ', 'ااا'))"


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

    def engineers(self, row_id=None):
        """أسماء «مهندس المبيعات» المكتوبة على الأوامر (بآخر كتابة للاسم) — ``id`` = أول أمر عليه الاسم."""
        return self.db.fetch_all(f"""
            SELECT * FROM (
                SELECT min(p.id) AS id, '' AS code, (array_agg(p.sales_engineer ORDER BY p.id DESC))[1] AS name,
                       count(*) AS orders
                  FROM acc.projects p
                 WHERE p.sales_engineer IS NOT NULL
                 GROUP BY {engineer_key("p.sales_engineer")}) e
             WHERE %(id)s::int IS NULL OR e.id = %(id)s
             ORDER BY e.name
        """, {"id": row_id})

    def lines(self, date_from, date_to, status, customer_id, engineer=None, orders=None):
        """``engineer``: ``None`` = الكل · فاضي = الأوامر اللي من غير مهندس · ``orders`` = أوامر معيّنة (لوحة المؤشرات).

        شرطه بيتضاف لما يتختار بس: لو فضل ``IS NULL OR`` في «الكل» القاعدة بتختار خطة أبطأ مع التكرار."""
        by_engineer = "" if engineer is None else (
            f"""AND {engineer_key("coalesce(p.sales_engineer, '')")} = {engineer_key("%(engineer)s::text")}""")
        only = "" if orders is None else "AND p.id = ANY(%(orders)s::int[])"
        # استعلام واحد للملخص والتفاصيل. الربط برأس المصروف فقط، لأن القيد متوزّع بالفعل.
        return self.db.fetch_all(f"""
            SELECT p.id AS project_id, p.code, p.name, p.status, p.customer_id,
                   coalesce(c.name_ar, 'بدون عميل') AS customer, c.code AS customer_code,
                   e.entry_date, e.entry_no, e.source_type, e.source_no, x.alloc_mode,
                   a.code || ' — ' || a.name_ar AS account, a.account_type, a.classification, a.role_code,
                   coalesce(nullif(btrim(l.description), ''), e.description) AS description,
                   l.id, l.debit, l.credit, l.credit - l.debit AS effect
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
               {by_engineer} {only}
             ORDER BY e.entry_date, e.id, l.line_no
        """, {"start": date_from, "end": date_to, "status": status, "customer": customer_id,
              "engineer": engineer, "orders": orders})
