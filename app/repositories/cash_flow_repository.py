"""تفاصيل النقدية من اليومية. حساب الرصيد قبل الفلاتر والصفحات، وبنفس ترتيب العرض.

* ``days``: إجماليات كل يوم — كل الحركات، والمعروض منها بعد الفلاتر.
* ``movements``: سطور الصفحة. الترتيب بيبدأ بالتاريخ وعدد المعروض كل يوم معروف، فبنقرا **أيام الصفحة بس** والرصيد الجاري
  بيبدأ من مجموع الأيام اللي قبلها.
* الحركات نوعين (``_simple`` و``_general``): القيد اللي من سطرين (سند قبض / صرف / مصروف — أغلب القيود) سطر النقدية فيه
  ومقابله معروفين بربط مباشر، فالقاعدة بتجمّعه على كذا نواة · وأي قيد تاني بياخد القواعد كاملة (تحويل داخلي بعمولة · قيد مركب).
  كان فيه استعلام لوحده لكل سطر نقدية: على 387 ألف سطر 40 ثانية.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.database.db import Database, Executor
from app.repositories.balance_sheet_repository import BalanceSheetRepository
from app.repositories.report_pages import page_days

_SUMS = ("movement", "receipts", "payments", "adjustments", "matches", "shown_in", "shown_out", "shown_adjustment")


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

    def days(self, params: dict, ex: Executor) -> list[dict]:
        """لكل يوم فيه حركة (بالترتيب): ``movement`` والإجماليات على كل الحركات، و``matches`` و``shown_*`` على المعروض."""
        period, texts = "e.entry_date BETWEEN %(f)s AND %(t)s", bool(params["q"])
        days: dict[date, dict] = {}
        for moves in (_simple(period, texts), _general(period, texts)):   # كل نوع لوحده عشان التجميع على كذا نواة
            for row in ex.fetch_all(f"""
                    SELECT entry_date, sum(movement) AS movement, coalesce(sum(receipt),0) AS receipts,
                           coalesce(sum(payment),0) AS payments, coalesce(sum(adjustment),0) AS adjustments,
                           count(*) FILTER (WHERE shown) AS matches,
                           coalesce(sum(receipt) FILTER (WHERE shown),0) AS shown_in,
                           coalesce(sum(payment) FILTER (WHERE shown),0) AS shown_out,
                           coalesce(sum(adjustment) FILTER (WHERE shown),0) AS shown_adjustment
                      FROM ({_with_amounts(moves, params)}) m GROUP BY entry_date""", params):
                day = days.setdefault(row["entry_date"], dict.fromkeys(_SUMS, 0) | {"entry_date": row["entry_date"]})
                for key in _SUMS:
                    day[key] += row[key]
        return [days[day] for day in sorted(days)]

    def movements(self, params: dict, days: list[dict], opening: Decimal, limit: int | None, offset: int,
                  ex: Executor) -> list[dict]:
        """سطور الصفحة (أو كله من غير ``limit``). ``days`` من ``days`` بنفس الفلاتر و``opening`` = رصيد أول المدة."""
        counts = {d["entry_date"]: d["matches"] for d in days if d["matches"]}
        wanted, skip = page_days(counts, limit, offset) if limit else (sorted(counts), 0)
        if not wanted:
            return []
        before, balance = {}, opening                               # رصيد أول كل يوم
        for day in days:
            before[day["entry_date"]] = balance
            balance += day["movement"]
        period = "e.entry_date = ANY(%(days)s::date[])"
        moves = f"{_simple(period, True)} UNION ALL {_general(period, True)}"
        return ex.fetch_all(f"""
            SELECT entry_id, entry_date, entry_no, source_no, source_type, description, line_no, account_id, account,
                   counterpart, role_code, accounts, activity, movement, balance, receipt, payment, adjustment
              FROM (SELECT m.*, d.balance + sum(m.movement) OVER (
                               PARTITION BY m.entry_date ORDER BY m.entry_id, m.line_no, m.activity, m.tie
                               ROWS UNBOUNDED PRECEDING) AS balance
                      FROM ({_with_amounts(moves, params)}) m
                      JOIN unnest(%(days)s::date[], %(before)s::numeric[]) AS d(day, balance) ON d.day = m.entry_date) m
             WHERE shown ORDER BY entry_date, entry_id, line_no, activity, tie LIMIT %(limit)s OFFSET %(offset)s""",
            params | {"days": wanted, "before": [before[d] for d in wanted], "limit": limit, "offset": skip})


def _with_amounts(moves: str, params: dict) -> str:
    """الحركات ومعاها القبض والصرف والتسوية و``shown`` = عدّت من فلاتر العرض (الفلاتر بعد الرصيد التراكمي)."""
    shown = ("(%(account)s::int IS NULL OR account_id=%(account)s) "
             "AND (%(activity)s::text IS NULL OR activity=%(activity)s) "
             "AND (%(direction)s::text IS NULL OR (%(direction)s='in' AND receipt>0) "
             "     OR (%(direction)s='out' AND payment>0) OR (%(direction)s='adjustment' AND adjustment<>0))")
    if params["q"]:
        shown += (" AND strpos(lower(concat_ws(' ',entry_no,source_no,description,account,counterpart)), "
                  "lower(%(q)s))>0")
    return f"""
        SELECT m.*, ({shown}) AS shown
          FROM (SELECT m.*, CASE WHEN activity IN ('fx','opening') THEN 0 ELSE greatest(movement,0) END AS receipt,
                       CASE WHEN activity IN ('fx','opening') THEN 0 ELSE greatest(-movement,0) END AS payment,
                       CASE WHEN activity IN ('fx','opening') THEN movement ELSE 0 END AS adjustment
                  FROM ({moves}) m) m"""


_NO_TEXTS = ("NULL::text AS entry_no, NULL::text AS source_no, NULL::text AS description, NULL::text AS account, "
             "NULL::text AS counterpart, NULL::text AS role_code, NULL::bigint AS accounts")
_ENTRY_TEXTS = ("coalesce(e.entry_no,e.source_no,'#'||e.id) AS entry_no, e.source_no, "
                "coalesce(nullif(l.description,''),e.description) AS description, a.name_ar AS account")
# القيود دي نشاطها من نوعها هي، مش من الحساب المقابل
_ACTIVITY = """CASE WHEN {m}.source_type IN ('fx_revaluation','fx_revaluation_rev') THEN 'fx'
                WHEN {m}.source_type='opening_balance' THEN 'opening'
                WHEN {m}.source_type IN ('fixed_asset','asset_disposal') THEN 'inv'
                {mixed}
                WHEN {flow} IN ('op','inv','fin') THEN {flow} ELSE 'none' END"""


def _simple(period: str, texts: bool) -> str:
    """حركات القيود اللي من سطرين: سطر نقدية (``l``) ومقابله (``o``). لو الاتنين نقدية ده تحويل داخلي ومابيظهرش."""
    names = (f"{_ENTRY_TEXTS}, oa.name_ar AS counterpart, oa.role_code::text AS role_code, 1::bigint AS accounts"
             if texts else _NO_TEXTS)
    return f"""
    SELECT e.id AS entry_id, e.entry_date, e.source_type, l.line_no, l.account_id,
           {_ACTIVITY.format(m="e", mixed="", flow="oa.cash_flow")} AS activity,
           l.debit-l.credit AS movement, ''::text AS tie, {names}
      FROM acc.journal_entries e
      JOIN acc.journal_lines l ON l.entry_id=e.id
      JOIN acc.journal_lines o ON o.entry_id=e.id AND o.line_no<>l.line_no
      JOIN acc.accounts oa ON oa.id=o.account_id
      {"JOIN acc.accounts a ON a.id=l.account_id" if texts else ""}
     WHERE e.status='posted' AND e.lines_count=2 AND {period}
       AND l.account_id=ANY(%(cash)s::int[]) AND NOT (o.account_id=ANY(%(cash)s::int[]))"""


# التحويل الداخلي بيتشال من الجانبين. لو عليه عمولة، المتبقي بس هو اللي بيخرج من حساب المصدر.
# القيد المركب اللي ليه طرف نقدي واحد ومقابل مطابق بيتقسم حسب النشاط، من غير تخمين توزيع
# لو فيه أكتر من طرف نقدي أو تمويل جزئي.
def _general(period: str, texts: bool) -> str:
    """حركات باقي القيود (أكتر من سطرين) بالقواعد كاملة. المقابل متجمّع مرة واحدة لكل قيد واتجاه (``opposite``)."""
    opposite = ("FROM acc.journal_lines o JOIN acc.accounts a ON a.id=o.account_id "
                "WHERE o.entry_id=m.entry_id AND sign(o.credit-o.debit)=sign(m.delta) "
                "AND NOT (o.account_id=ANY(%(cash)s::int[])) AND (m.flow IS NULL OR a.cash_flow=m.flow)")
    names = "string_agg(DISTINCT a.name_ar, '، ' ORDER BY a.name_ar)"
    columns = ("m.entry_id, m.entry_date, m.source_type, m.line_no, m.account_id, m.activity, m.movement, "
               # نشاطين «غير مصنّف» لنفس السطر (cash و none) بيترتبوا باسم المقابل
               f"CASE WHEN m.flow IN ('cash','none') THEN (SELECT {names} {opposite}) ELSE '' END AS tie")
    if texts:
        select = (f"SELECT {columns}, {_ENTRY_TEXTS}, n.* FROM classified m "
                  "JOIN acc.journal_entries e ON e.id=m.entry_id "
                  "JOIN acc.journal_lines l ON l.entry_id=m.entry_id AND l.line_no=m.line_no "
                  "JOIN acc.accounts a ON a.id=m.account_id "
                  f"LEFT JOIN LATERAL (SELECT {names} AS counterpart, min(a.role_code)::text AS role_code, "
                  f"nullif(count(DISTINCT a.id),0) AS accounts {opposite}) n ON true")
    else:
        select = f"SELECT {columns}, {_NO_TEXTS} FROM classified m"
    lines = f"e.status='posted' AND e.lines_count<>2 AND {period} AND l.account_id=ANY(%(cash)s::int[])"
    return f"""
    SELECT * FROM (
    WITH cash AS (
        SELECT e.id AS entry_id, e.entry_date, e.source_type, l.line_no, l.account_id, l.debit-l.credit AS delta,
               sum(l.debit-l.credit) OVER (PARTITION BY e.id) AS net,
               sum(abs(l.debit-l.credit)) OVER (PARTITION BY e.id) AS gross,
               sum(abs(l.debit-l.credit)) OVER (
                   PARTITION BY e.id, sign(l.debit-l.credit) ORDER BY l.line_no
                   ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS preceding_amount
          FROM acc.journal_entries e JOIN acc.journal_lines l ON l.entry_id=e.id
         WHERE {lines}
    ), opposite AS (
        SELECT l.entry_id, sign(l.credit-l.debit) AS side, min(a.cash_flow) AS first_flow, max(a.cash_flow) AS last_flow,
               sum(l.credit-l.debit) AS allocated
          FROM acc.journal_lines l JOIN acc.accounts a ON a.id=l.account_id
         WHERE NOT (l.account_id=ANY(%(cash)s::int[])) AND l.entry_id IN (
                   SELECT l.entry_id FROM acc.journal_entries e JOIN acc.journal_lines l ON l.entry_id=e.id WHERE {lines})
         GROUP BY l.entry_id, sign(l.credit-l.debit)
    ), limits AS (
        -- لو قيد يدوي فيه قبض وصرف مستقلين، ميتشالوش كأنهم تحويل داخلي لمجرد إن صافيهم صفر.
        SELECT c.*, o.first_flow, o.last_flow, o.allocated,
               CASE WHEN gross=abs(net) OR source_type<>'manual' THEN greatest(0,sign(delta)*net)
                    ELSE coalesce(abs(o.allocated),0) END AS available
          FROM cash c LEFT JOIN opposite o ON o.entry_id=c.entry_id AND o.side=sign(c.delta)
    ), external AS (
        SELECT c.*, sign(delta)*least(abs(delta),available-coalesce(preceding_amount,0)) AS amount
          FROM limits c
         WHERE available>coalesce(preceding_amount,0)
    ), classified AS (
        SELECT x.*, s.flow, coalesce(s.value,x.amount) AS movement,
               {_ACTIVITY.format(m="x", mixed="WHEN s.flow IS NULL AND x.first_flow<>x.last_flow THEN 'mixed'",
                                 flow="coalesce(s.flow,x.first_flow)")} AS activity
          FROM external x
          LEFT JOIN LATERAL (                                     -- القيد المركب بس: سطر لكل نشاط
              SELECT a.cash_flow AS flow, sum(l.credit-l.debit) AS value
                FROM acc.journal_lines l JOIN acc.accounts a ON a.id=l.account_id
               WHERE x.first_flow<>x.last_flow AND x.allocated=x.amount AND x.source_type NOT IN
                     ('fixed_asset','asset_disposal','opening_balance','fx_revaluation','fx_revaluation_rev')
                 AND l.entry_id=x.entry_id AND sign(l.credit-l.debit)=sign(x.delta)
                 AND NOT (l.account_id=ANY(%(cash)s::int[]))
               GROUP BY a.cash_flow
          ) s ON true
    )
    {select}) g"""
