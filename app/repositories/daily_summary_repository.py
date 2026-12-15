"""قراءة واحدة متّسقة لأقسام لوحة المؤشرات المسموح بعرضها."""
from app.repositories.cash_statement_repository import HOLDERS
from app.repositories.cheque_repository import ChequeRepository
from app.repositories.debt_aging_repository import DebtAgingRepository


class DailySummaryRepository:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _balances(tx, kind, today):
        # قيم دفتر اليومية بالجنيه، مع الاحتفاظ بالحسابات ذات الرصيد صفر.
        return tx.fetch_all(f"""
            WITH holders AS ({HOLDERS[kind]}), movements AS (
                SELECT l.account_id,
                       sum(l.debit-l.credit) FILTER (WHERE e.entry_date < %(day)s) AS opening,
                       sum(l.debit) FILTER (WHERE e.entry_date = %(day)s) AS received,
                       sum(l.credit) FILTER (WHERE e.entry_date = %(day)s) AS paid
                  FROM acc.journal_lines l
                  JOIN acc.journal_entries e ON e.id = l.entry_id
                 WHERE e.status = 'posted' AND e.entry_date <= %(day)s
                   AND l.account_id IN (SELECT account_id FROM holders)
                 GROUP BY l.account_id
            )
            SELECT h.*, coalesce(m.opening,0) AS opening, coalesce(m.received,0) AS received,
                   coalesce(m.paid,0) AS paid
              FROM holders h LEFT JOIN movements m ON m.account_id = h.account_id
             ORDER BY h.sort1, h.sort2, h.id
        """, {"day": today})

    def snapshot(self, today, until, allowed):
        rows = {}
        if not allowed:
            return rows
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            for kind in ("treasury", "bank"):
                if kind in allowed:
                    rows[kind] = self._balances(tx, kind, today)
            for party in ("customer", "supplier"):
                if party in allowed:
                    rows[party] = DebtAgingRepository(tx).open_invoices(party, today, "EGP")
            for direction in ("in", "out"):
                if direction in allowed:
                    rows[direction] = ChequeRepository(tx).due_cheques(direction, until)
        return rows
