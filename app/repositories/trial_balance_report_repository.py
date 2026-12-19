"""تفاصيل تقرير الميزان. أرصدة الدليل نفسها من مستودع الميزان الأصلي."""
from datetime import date

from app.database.db import Executor
from app.repositories.trial_balance_repository import TrialBalanceRepository


class TrialBalanceReportRepository(TrialBalanceRepository):
    def customers(self, start: date, end: date, closing: bool, tx: Executor) -> list[dict]:
        # الربط بحساب القيد نفسه يحافظ على الرصيد التاريخي لو اتغيّرت مجموعة العميل.
        return tx.fetch_all("""
            WITH controls AS (
                SELECT id FROM acc.accounts WHERE is_leaf AND role_code = 'customers'
                UNION SELECT control_account_id FROM party.customer_groups
            ), balances AS (
                SELECT l.account_id, l.customer_id,
                    coalesce(sum(l.debit-l.credit) FILTER (WHERE e.entry_date < %(f)s),0) AS prev,
                    coalesce(sum(l.debit) FILTER (WHERE e.entry_date >= %(f)s),0) AS debit,
                    coalesce(sum(l.credit) FILTER (WHERE e.entry_date >= %(f)s),0) AS credit
                FROM acc.journal_lines l JOIN controls a ON a.id=l.account_id
                JOIN acc.journal_entries e ON e.id=l.entry_id
                WHERE e.status='posted' AND e.entry_date <= %(t)s
                  AND (%(ic)s OR e.source_type <> 'year_closing')
                GROUP BY l.account_id,l.customer_id
            ), scope AS (
                SELECT account_id,customer_id FROM balances
                UNION
                SELECT g.control_account_id,c.id FROM party.customers c
                JOIN party.customer_groups g ON g.id=c.group_id
            )
            SELECT s.account_id,s.customer_id,c.code,c.name_ar AS name,
                   coalesce(b.prev,0) AS prev,coalesce(b.debit,0) AS debit,coalesce(b.credit,0) AS credit
            FROM scope s LEFT JOIN party.customers c ON c.id=s.customer_id
            -- مساواة عادية (-1 = من غير عميل) عشان القاعدة تربط بـ Hash بدل ما تقارن كل عميل بكل عميل.
            LEFT JOIN balances b ON b.account_id=s.account_id AND coalesce(b.customer_id,-1)=coalesce(s.customer_id,-1)
            ORDER BY s.account_id,c.code,c.id
        """, {"f": start, "t": end, "ic": closing})

    def lines(self, account_id: int, customer_id: int | None, customer_only: bool,
              start: date, end: date, closing: bool, offset: int, limit: int) -> list[dict]:
        return self.db.fetch_all("""
            SELECT e.entry_date,e.entry_no,coalesce(nullif(l.description,''),e.description) AS description,
                   l.debit,l.credit,sum(l.debit-l.credit) OVER w AS running
            FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id=l.entry_id
            WHERE l.account_id=%(account)s AND e.status='posted'
              AND e.entry_date BETWEEN %(f)s AND %(t)s
              AND (%(ic)s OR e.source_type <> 'year_closing')
              AND (NOT %(only)s OR l.customer_id IS NOT DISTINCT FROM %(customer)s::int)
            WINDOW w AS (ORDER BY e.entry_date,e.id,l.line_no ROWS UNBOUNDED PRECEDING)
            ORDER BY e.entry_date,e.id,l.line_no LIMIT %(limit)s OFFSET %(offset)s
        """, dict(account=account_id, customer=customer_id, only=customer_only, f=start, t=end,
                  ic=closing, offset=offset, limit=limit))
