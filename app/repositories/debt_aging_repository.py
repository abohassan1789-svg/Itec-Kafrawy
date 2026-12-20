"""مستحقات 0050 و0054 في تاريخ محدد، بعملة الفاتورة ومن لقطة SQL واحدة."""
from app.repositories.voucher_repository import ALLOC, PARTIES, TABLES

_SOURCES = {"customer": ("receipt", "sales.sales"), "supplier": ("payment", "purch.purchase")}


def _open_bills(party, movements, base):
    """الفواتير الآجلة اللي لسه عليها متبقي: ``b`` الفاتورة و``a`` اللي اتخصم منها.

    فاتورة بالعملة الأساسية وعملة واحدة: إجماليها من رأسها، لأن القاعدة نفسها بتضمن إنه مجموع سطورها
    (سعر الأساسية 1 ← مبلغ السطر = قيمته بالجنيه، وترحيل الفاتورة بيرفض لو مجموع السطور غير ``total_base``).
    غير كده (متعددة العملات أو عملة أجنبية) بنجمع سطور العملة المطلوبة زي الأول.
    ``base`` = التقرير بالعملة الأساسية.
    """
    kind, prefix = _SOURCES[party]
    spec = ALLOC[kind]
    bill = f"i.id, i.invoice_no, i.invoice_date, i.due_date, i.{spec.party_col} AS party_id"
    scope = "i.pay_kind = 'credit' AND i.status = 'posted' AND i.invoice_date <= %(day)s"
    details = ("""SELECT invoice_id, sum(amount) AS amount,
                       sum(amount) FILTER (WHERE kind = 'returned') AS returned,
                       sum(amount) FILTER (WHERE kind = 'paid') AS paid,
                       json_agg(json_build_object('day', day, 'kind', kind, 'doc_no', doc_no,
                                                  'amount', amount::text) ORDER BY day, doc_no) AS movements"""
               if movements else "SELECT invoice_id, sum(amount) AS amount")
    # نجمع كل مصدر منفصل عشان تعدد السطور والمرتجعات والسندات مايضاعفش القيم.
    from_header = f"""
                SELECT {bill}, i.total_base AS gross
                  FROM {spec.invoices} i
                 WHERE {scope} AND i.currency_mode = 'single' AND i.currency_code = %(currency)s
                UNION ALL""" if base else ""
    summed = "i.currency_mode = 'multi'" if base else "(i.currency_mode = 'multi' OR i.currency_code = %(currency)s)"
    return f"""
            WITH bills AS ({from_header}
                SELECT {bill}, sum(l.total_amount) AS gross
                  FROM {spec.invoices} i
                  JOIN {prefix}_invoice_lines l ON l.invoice_id = i.id
                 WHERE {scope} AND l.currency_code = %(currency)s AND {summed}
                 GROUP BY i.id
            ), moves AS (
                SELECT l.invoice_id, 'returned' AS kind, r.return_date AS day,
                       r.return_no AS doc_no, sum(rl.total_amount) AS amount
                  FROM {prefix}_returns r
                  JOIN {prefix}_return_lines rl ON rl.return_id = r.id
                  JOIN {prefix}_invoice_lines l ON l.id = rl.source_line_id
                 WHERE r.pay_kind = 'credit' AND r.status = 'posted'
                   AND r.return_date <= %(day)s AND rl.currency_code = %(currency)s
                 GROUP BY l.invoice_id, r.id
                UNION ALL
                SELECT a.{spec.invoice_col}, 'paid', v.voucher_date, v.voucher_no, a.amount
                  FROM {spec.table} a JOIN {TABLES[kind]} v ON v.id = a.{spec.voucher_col}
                 WHERE v.status = 'posted' AND v.voucher_date <= %(day)s
                   AND a.currency_code = %(currency)s
            ), applied AS (
                {details}
                  FROM moves GROUP BY invoice_id
            )"""


class DebtAgingRepository:
    def __init__(self, db):
        self.db = db

    def currencies(self):
        # العملة المتوقفة ممكن يكون عليها فواتير قديمة.
        return [r["code"] for r in self.db.fetch_all(
            "SELECT code FROM core.currencies ORDER BY is_base DESC, is_active DESC, code")]

    def open_invoices(self, party, as_of, currency):
        with self.db.atomic() as tx:
            return self.open_invoices_in(tx, party, as_of, currency)

    @staticmethod
    def _sql(tx, party, currency, movements):
        # التكرار في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة أبطأ.
        tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
        base = tx.fetch_value("SELECT code FROM core.currencies WHERE is_base")
        return _open_bills(party, movements, currency == base)

    @classmethod
    def open_invoices_in(cls, tx, party, as_of, currency):
        rows = tx.fetch_all(f"""{cls._sql(tx, party, currency, True)}
            SELECT b.*, p.name_ar AS name, p.code AS code,
                   coalesce(a.returned, 0) AS returned, coalesce(a.paid, 0) AS paid, a.movements
              FROM bills b JOIN {PARTIES[_SOURCES[party][0]][1]} p ON p.id = b.party_id
              LEFT JOIN applied a ON a.invoice_id = b.id
             WHERE b.gross > coalesce(a.amount, 0)
            """, {"day": as_of, "currency": currency})
        for row in rows:                       # معظم الفواتير من غير حركات: مانحوّلش JSON فاضي لكل واحدة
            if row["movements"] is None:
                row["movements"] = []
        return rows

    @classmethod
    def stream_due_in(cls, tx, party, as_of):
        """Only fields needed on paper. Keep the server cursor in the summary snapshot."""
        query = f"""{cls._sql(tx, party, "EGP", True)}
            SELECT b.invoice_no, b.due_date, p.name_ar AS holder, b.gross,
                   coalesce(a.returned, 0) AS returned, coalesce(a.paid, 0) AS paid
              FROM bills b JOIN {PARTIES[_SOURCES[party][0]][1]} p ON p.id = b.party_id
              LEFT JOIN applied a ON a.invoice_id = b.id
             WHERE b.gross > coalesce(a.amount, 0) AND b.due_date <= %(day)s
             ORDER BY b.due_date, b.id"""
        with tx.cursor.connection.cursor(name="daily_bills") as cursor:
            cursor.itersize = 1024
            cursor.execute(query, {"day": as_of, "currency": "EGP"})
            yield from cursor

    @classmethod
    def due_totals_in(cls, tx, party, as_of, currency):
        """المستحق فعلاً في التاريخ ده لكل طرف: عدد فواتيره والمتبقي عليها — من غير سطر لكل فاتورة."""
        return tx.fetch_all(f"""{cls._sql(tx, party, currency, False)}
            SELECT b.party_id, count(*) AS bills, sum(b.gross - coalesce(a.amount, 0)) AS balance
              FROM bills b LEFT JOIN applied a ON a.invoice_id = b.id
             WHERE b.gross > coalesce(a.amount, 0) AND b.due_date <= %(day)s
             GROUP BY b.party_id
            """, {"day": as_of, "currency": currency})
