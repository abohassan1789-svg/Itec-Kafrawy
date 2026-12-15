"""مستحقات 0050 و0054 في تاريخ محدد، بعملة الفاتورة ومن لقطة SQL واحدة."""
from app.repositories.voucher_repository import ALLOC, PARTIES, TABLES

_SOURCES = {"customer": ("receipt", "sales.sales"), "supplier": ("payment", "purch.purchase")}


class DebtAgingRepository:
    def __init__(self, db):
        self.db = db

    def currencies(self):
        # العملة المتوقفة ممكن يكون عليها فواتير قديمة.
        return [r["code"] for r in self.db.fetch_all(
            "SELECT code FROM core.currencies ORDER BY is_base DESC, is_active DESC, code")]

    def open_invoices(self, party, as_of, currency):
        kind, prefix = _SOURCES[party]
        spec = ALLOC[kind]
        # نجمع كل مصدر منفصل عشان تعدد السطور والمرتجعات والسندات مايضاعفش القيم.
        return self.db.fetch_all(f"""
            WITH bills AS (
                SELECT i.id, i.invoice_no, i.invoice_date, i.due_date, i.{spec.party_col} AS party_id,
                       sum(l.total_amount) AS gross
                  FROM {spec.invoices} i
                  JOIN {prefix}_invoice_lines l ON l.invoice_id = i.id
                 WHERE i.pay_kind = 'credit' AND i.status = 'posted'
                   AND i.invoice_date <= %(day)s AND l.currency_code = %(currency)s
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
                SELECT invoice_id, sum(amount) AS amount,
                       sum(amount) FILTER (WHERE kind = 'returned') AS returned,
                       sum(amount) FILTER (WHERE kind = 'paid') AS paid,
                       json_agg(json_build_object('day', day, 'kind', kind, 'doc_no', doc_no,
                                                  'amount', amount::text) ORDER BY day, doc_no) AS movements
                  FROM moves GROUP BY invoice_id
            )
            SELECT b.*, p.name_ar AS name, p.code AS code,
                   coalesce(a.returned, 0) AS returned, coalesce(a.paid, 0) AS paid,
                   coalesce(a.movements, '[]'::json) AS movements
              FROM bills b JOIN {PARTIES[kind][1]} p ON p.id = b.party_id
              LEFT JOIN applied a ON a.invoice_id = b.id
             WHERE b.gross > coalesce(a.amount, 0)
            """, {"day": as_of, "currency": currency})
