"""تفاصيل النقدية من اليومية. حساب الرصيد قبل الفلاتر والصفحات، وبنفس ترتيب العرض."""

from __future__ import annotations

from datetime import date

from app.database.db import Database, Executor
from app.repositories.balance_sheet_repository import BalanceSheetRepository


class CashFlowRepository:
    def __init__(self, db: Database) -> None:
        self.balance_sheet = BalanceSheetRepository(db)

    def year_for(self, day: date) -> dict | None:
        return self.balance_sheet.year_for(day)

    def accounts(self, ex: Executor | None = None) -> list[dict]:
        return self.balance_sheet.accounts(ex)

    def balances(self, params: dict, ex: Executor) -> dict:
        """مطابقة مستقلة على كل سطور النقدية، بما فيها التحويلات الداخلية."""
        return ex.fetch_one("""
            SELECT coalesce(sum(l.debit-l.credit) FILTER (WHERE e.entry_date < %(f)s), 0) AS opening,
                   coalesce(sum(l.debit-l.credit), 0) AS closing
              FROM acc.journal_entries e JOIN acc.journal_lines l ON l.entry_id=e.id
             WHERE e.status='posted' AND e.entry_date <= %(t)s AND l.account_id=ANY(%(cash)s::int[])
        """, params)

    def movements(self, params: dict, ex: Executor) -> list[dict]:
        return ex.fetch_all(_MOVEMENTS, params)


# التحويل الداخلي بيتشال من الجانبين. لو عليه عمولة، المتبقي بس هو اللي بيخرج من حساب المصدر.
# القيد المركب اللي ليه طرف نقدي واحد ومقابل مطابق بيتقسم حسب النشاط، من غير تخمين توزيع
# لو فيه أكتر من طرف نقدي أو تمويل جزئي. فلاتر العرض بتيجي بعد الرصيد التراكمي.
_MOVEMENTS = """
WITH cash AS (
    SELECT e.id AS entry_id, e.entry_date, coalesce(e.entry_no,e.source_no,'#'||e.id) AS entry_no,
           e.source_no, e.source_type,
           coalesce(nullif(l.description,''),e.description) AS description,
           l.line_no, l.account_id, a.name_ar AS account, l.debit-l.credit AS delta,
           sum(l.debit-l.credit) OVER (PARTITION BY e.id) AS net,
           sum(abs(l.debit-l.credit)) OVER (PARTITION BY e.id) AS gross,
           sum(abs(l.debit-l.credit)) OVER (
               PARTITION BY e.id, sign(l.debit-l.credit) ORDER BY l.line_no
               ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS preceding_amount
      FROM acc.journal_entries e
      JOIN acc.journal_lines l ON l.entry_id=e.id
      JOIN acc.accounts a ON a.id=l.account_id
     WHERE e.status='posted' AND e.entry_date BETWEEN %(f)s AND %(t)s
       AND l.account_id=ANY(%(cash)s::int[])
), limits AS MATERIALIZED (
    -- لو قيد يدوي فيه قبض وصرف مستقلين، ميتشالوش كأنهم تحويل داخلي لمجرد إن صافيهم صفر.
    SELECT c.*,
           CASE WHEN gross=abs(net) OR source_type<>'manual' THEN greatest(0,sign(delta)*net)
                ELSE coalesce((
                    SELECT sum(abs(l.credit-l.debit))
                      FROM acc.journal_lines l
                     WHERE l.entry_id=c.entry_id AND sign(l.credit-l.debit)=sign(c.delta)
                       AND NOT (l.account_id=ANY(%(cash)s::int[]))
                ),0) END AS available
      FROM cash c
), external AS (
    SELECT c.*, sign(delta)*least(abs(delta),available-coalesce(preceding_amount,0)) AS amount
      FROM limits c
     WHERE available>coalesce(preceding_amount,0)
), classified AS (
    SELECT x.*, p.names AS counterpart, p.role_code, p.accounts,
           CASE WHEN x.source_type IN ('fx_revaluation','fx_revaluation_rev') THEN 'fx'
                WHEN x.source_type='opening_balance' THEN 'opening'
                WHEN x.source_type IN ('fixed_asset','asset_disposal') THEN 'inv'
                WHEN p.groups_count>1 THEN 'mixed'
                WHEN p.activity IN ('op','inv','fin') THEN p.activity ELSE 'none' END AS activity,
           CASE WHEN p.split IS NOT NULL THEN p.value ELSE x.amount END AS movement
      FROM external x
      LEFT JOIN LATERAL (
          SELECT min(c.cash_flow) AS activity, count(DISTINCT c.cash_flow) AS groups_count,
                 string_agg(DISTINCT c.name_ar, '، ' ORDER BY c.name_ar) AS names,
                 min(c.role_code) AS role_code, count(DISTINCT c.id) AS accounts,
                 sum(c.value) AS value,
                 CASE WHEN c.allocated=x.amount AND x.source_type NOT IN
                       ('fixed_asset','asset_disposal','opening_balance','fx_revaluation','fx_revaluation_rev')
                      THEN c.cash_flow END AS split
            FROM (
                SELECT a.id,a.name_ar,a.cash_flow,a.role_code,l.credit-l.debit AS value,
                       sum(l.credit-l.debit) OVER () AS allocated
                  FROM acc.journal_lines l JOIN acc.accounts a ON a.id=l.account_id
                 WHERE l.entry_id=x.entry_id AND sign(l.credit-l.debit)=sign(x.delta)
                   AND NOT (l.account_id=ANY(%(cash)s::int[]))
            ) c
           GROUP BY split
      ) p ON true
), running AS (
    SELECT c.*, %(opening)s::numeric+sum(movement) OVER (
               ORDER BY entry_date,entry_id,line_no,activity,coalesce(counterpart,'')
               ROWS UNBOUNDED PRECEDING) AS balance,
           CASE WHEN activity IN ('fx','opening') THEN 0 ELSE greatest(movement,0) END AS receipt,
           CASE WHEN activity IN ('fx','opening') THEN 0 ELSE greatest(-movement,0) END AS payment,
           CASE WHEN activity IN ('fx','opening') THEN movement ELSE 0 END AS adjustment
      FROM classified c
), visible AS (
    SELECT * FROM running
     WHERE (%(account)s::int IS NULL OR account_id=%(account)s)
       AND (%(activity)s::text IS NULL OR activity=%(activity)s)
       AND (%(direction)s::text IS NULL OR (%(direction)s='in' AND receipt>0)
            OR (%(direction)s='out' AND payment>0) OR (%(direction)s='adjustment' AND adjustment<>0))
       AND (%(q)s='' OR strpos(lower(concat_ws(' ',entry_no,source_no,description,account,counterpart)),
                              lower(%(q)s))>0)
), totals AS (
    SELECT coalesce(sum(receipt),0) AS receipts, coalesce(sum(payment),0) AS payments,
           coalesce(sum(adjustment),0) AS adjustments FROM running
), subtotal AS (
    SELECT count(*) AS matches, coalesce(sum(receipt),0) AS shown_in,
           coalesce(sum(payment),0) AS shown_out, coalesce(sum(adjustment),0) AS shown_adjustment
      FROM visible
)
SELECT totals.*, subtotal.*, page.*
  FROM totals CROSS JOIN subtotal
  LEFT JOIN (
    SELECT * FROM visible ORDER BY entry_date,entry_id,line_no,activity,coalesce(counterpart,'')
     LIMIT %(limit)s OFFSET %(offset)s
  ) page ON true
 ORDER BY entry_date,entry_id,line_no,activity,coalesce(counterpart,'')
"""
