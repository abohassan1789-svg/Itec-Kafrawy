"""حركة حقوق الملكية من نفس دفتر الميزانية، بالقيم المحلية."""
from datetime import date

from app.database.db import Executor
from app.repositories.balance_sheet_repository import BalanceSheetRepository


class EquityStatementRepository(BalanceSheetRepository):
    def partners(self, ex: Executor) -> list[dict]:
        return ex.fetch_all("SELECT id, name_ar AS name, account_id FROM party.partners ORDER BY code")

    def movements(self, start: date, end: date, year_start: date, closing: bool,
                  ex: Executor, *, detail: bool = False, accounts: list[int] | None = None,
                  partner: int | None = None) -> list[dict]:
        # نفس شروط التصفية للتجميع ولكشف الحركات. حساب رأس المال ممكن يخدم أكتر من شريك.
        fields = ("""e.entry_date, e.entry_no, e.description, a.code, l.debit, l.credit,
                     l.credit-l.debit AS amount""" if detail else
                  """e.entry_date < %(start)s AS prior, e.entry_date < %(ys)s AS carried,
                     sum(l.credit-l.debit) AS amount""")
        tail = ("AND e.entry_date >= %(start)s ORDER BY e.entry_date, e.id, l.line_no" if detail
                else "GROUP BY 1,2,3,4,5,6,7")
        return ex.fetch_all(f"""
            SELECT l.account_id, a.statement, coalesce(l.partner_id,p.id) AS partner_id,
                   e.source_type, t.source_kind, {fields}
            FROM acc.journal_entries e
            JOIN acc.journal_lines l ON e.id=l.entry_id
            JOIN acc.accounts a ON a.id=l.account_id
            LEFT JOIN party.partners p ON p.account_id=l.account_id
            LEFT JOIN cash.partner_transactions t ON e.source_type='partner_cap' AND t.id=e.source_id
            WHERE e.status='posted' AND e.entry_date <= %(end)s
              AND (a.account_type='equity' OR a.statement='is')
              AND (%(closing)s OR e.source_type IS DISTINCT FROM 'year_closing')
              AND (%(accounts)s::int[] IS NULL OR l.account_id=ANY(%(accounts)s))
              AND (%(partner)s::int IS NULL OR coalesce(l.partner_id,p.id)=%(partner)s)
            {tail}""", dict(start=start, end=end, ys=year_start, closing=closing,
                            accounts=accounts, partner=partner))
