"""قراءة واحدة متّسقة لأقسام لوحة المؤشرات المسموح بعرضها."""
from contextlib import contextmanager
from decimal import Decimal

from app.repositories.cash_statement_repository import HOLDERS
from app.repositories.cheque_repository import ChequeRepository
from app.repositories.customer_statement_repository import CustomerStatementRepository
from app.repositories.supplier_statement_repository import SupplierStatementRepository

PARTIES = {"customer": CustomerStatementRepository, "supplier": SupplierStatementRepository}


class DailySummaryRepository:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _balances(tx, kinds, today):
        """قيم دفتر اليومية بالجنيه لكل خزنة وحساب بنكي، مع الاحتفاظ بالحسابات ذات الرصيد صفر.

        الحسابات بتتبعت للجمع أرقام صريحة (مش استعلام فرعي) عشان القاعدة تقدّر العدد صح وتجمع بالتوازي،
        وجمع واحد للخزن والبنوك مع بعض.
        """
        holders = {kind: tx.fetch_all(f"SELECT h.* FROM ({HOLDERS[kind]}) h ORDER BY h.sort1, h.sort2, h.id")
                   for kind in kinds}
        accounts = sorted({h["account_id"] for rows in holders.values() for h in rows})
        sums = {m["account_id"]: m for m in tx.fetch_all("""
            SELECT l.account_id,
                   sum(l.debit-l.credit) FILTER (WHERE e.entry_date < %(day)s) AS opening,
                   sum(l.debit) FILTER (WHERE e.entry_date = %(day)s) AS received,
                   sum(l.credit) FILTER (WHERE e.entry_date = %(day)s) AS paid
              FROM acc.journal_lines l
              JOIN acc.journal_entries e ON e.id = l.entry_id
             WHERE e.status = 'posted' AND e.entry_date <= %(day)s
               AND l.account_id = ANY(%(accounts)s::int[])
             GROUP BY l.account_id
        """, {"day": today, "accounts": accounts})} if accounts else {}
        for rows in holders.values():
            for h in rows:
                found = sums.get(h["account_id"], {})
                for key in ("opening", "received", "paid"):
                    value = found.get(key)
                    h[key] = Decimal(0) if value is None else value
        return holders

    @contextmanager
    def read_snapshot(self):
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            # التحديث المتكرر في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة أبطأ.
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            yield tx

    def snapshot(self, today, until, allowed):
        if not allowed:
            return {}
        with self.read_snapshot() as tx:
            return self.snapshot_in(tx, today, until, allowed)

    def snapshot_in(self, tx, today, until, allowed):
        rows = self._balances(tx, [k for k in ("treasury", "bank") if k in allowed], today)
        for party, statement in PARTIES.items():
            if party in allowed:                 # نفس أرصدة كشف الحساب بالجنيه: سطر لكل طرف
                rows[party] = statement(self.db).balances({}, today, today, ["posted"], tx)
        for direction in ("in", "out"):
            if direction in allowed:
                rows[direction] = ChequeRepository(tx).due_cheques(direction, until)
        return rows
