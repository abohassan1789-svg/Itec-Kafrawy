"""SQL مشترك لتقارير «💵 كشف حساب خزينة» و«🏦 كشف حساب بنك» (المرحلة 12) — قراية بس.

* مفيش جداول للتقرير: كله من ``acc.journal_lines`` + ``acc.journal_entries`` على **حسابات الدليل** بتاعة
  الخزائن (``cash.treasuries.account_id``) أو الحسابات البنكية (``cash.bank_accounts.account_id``) — فأي مستند
  بيلمسها بيظهر لوحده (مطابق لدفتر الأستاذ بالقرش).
* ``kind`` = ``"treasury"`` أو ``"bank"`` (أو ``"customer"`` / ``"supplier"`` في كشف العميل والمورد) — منين بتيجي
  القايمة (``HOLDERS``)، و``SCOPE`` = شرط السطور (كشف الطرف بيغيّره: الطرف + العملة + أمر التوريد).
* ``statuses`` = ``['posted']`` (الافتراضي) أو ``['posted', 'draft']`` لما «إظهار المسودات» يتعلّم.
* ``net_transfers`` (أكتر من خزنة / حساب في الكشف): القيد اللي سطوره على الحسابات اللي في الكشف **صافيها صفر**
  (تحويل من خزنة لخزنة أو من حساب بنكي لحساب بنكي) مابيظهرش — بيلغي بعضه.
* الرصيد الجاري بيتحسب على **كل** حركات الفترة (window في القاعدة) وبعدين فلتر «نوع المستند» و«البحث»
  بيتطبّق على العرض بس — فالرصيد اللي جنب كل سطر يفضل صح.
* ``lines`` بصفحات (``LIMIT/OFFSET``) ومعاها ``total_rows`` = عدد السطور بعد الفلتر (عشان عدد الصفحات).
* الطرف = أول طرف (عميل / مورد / موظف / شريك / مهندس مبيعات) في سطور نفس القيد (سطر الخزنة / البنك نفسه مالوش طرف).
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db

PARTY_KINDS = ("customer", "supplier", "employee", "partner", "engineer")
_PARTY_NAME = "coalesce(c.name_ar, s.name_ar, em.name_ar, pa.name_ar, en.name_ar)"

# القايمة لكل نوع: id · code · name · currency_code · account_id · is_active · account_code (+ البنك للبنوك)
HOLDERS = {
    "treasury": (
        "SELECT t.id, t.code, t.name_ar AS name, t.currency_code, t.account_id, t.is_active, "
        "       a.code AS account_code, t.seq AS sort1, 0 AS sort2 "
        "FROM cash.treasuries t JOIN acc.accounts a ON a.id = t.account_id"),
    "bank": (
        "SELECT b.id, b.code, a.name_ar AS name, b.currency_code, b.account_id, b.is_active, "
        "       a.code AS account_code, b.bank_id, bk.code AS bank_code, bk.name_ar AS bank_name, "
        "       bk.seq AS sort1, b.seq AS sort2 "
        "FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id "
        "JOIN cash.banks bk ON bk.id = b.bank_id"),
    # كشف العميل: العميل واحد (مفيش «الكل») — بياناته في سطر فوق الكشف.
    "customer": (
        "SELECT c.id, c.code, c.name_ar AS name, c.currency_code, NULL::integer AS account_id, c.is_active, "
        "       c.group_id, g.name_ar AS group_name, c.payment_terms_days, c.credit_limit, c.mobile, "
        "       c.code::bigint AS sort1, 0 AS sort2 "
        "FROM party.customers c JOIN party.customer_groups g ON g.id = c.group_id"),
    # كشف المورد: زي العميل (مفيش حد ائتمان للموردين) — الترتيب بالمسلسل (الكود SUB-001).
    "supplier": (
        "SELECT s.id, s.code, s.name_ar AS name, s.currency_code, NULL::integer AS account_id, s.is_active, "
        "       s.group_id, g.name_ar AS group_name, s.payment_terms_days, NULL::numeric AS credit_limit, s.mobile, "
        "       s.seq AS sort1, 0 AS sort2 "
        "FROM party.suppliers s JOIN party.supplier_groups g ON g.id = s.group_id"),
}


def _moves(net_transfers: bool, scope: str = "l.account_id = ANY(%(acc)s)") -> str:
    """CTE ``mv``: سطور النطاق في الفترة (+ الرصيد الجاري ورقم السطر) — من غير فلاتر العرض.

    ``scope`` = شرط السطور (حسابات الخزائن / البنوك — أو الطرف وفلاتره في كشف العميل / المورد)."""
    net = ("WHERE NOT (b.entry_cnt > 1 AND b.entry_net = 0)" if net_transfers else "")
    return (
        "WITH b AS ("
        "  SELECT l.id AS line_id, l.entry_id, l.account_id, l.project_id, l.customer_id, l.supplier_id, l.debit, "
        "         l.credit, "
        "         coalesce(nullif(btrim(l.description), ''), e.description) AS description, "
        "         l.currency_code, l.fx_rate, l.amount_fc, e.entry_date, e.entry_no, e.draft_no, e.source_type, "
        "         e.source_id, e.source_no, e.status, "
        "         sum(l.debit - l.credit) OVER (PARTITION BY l.entry_id) AS entry_net, "
        "         count(*) OVER (PARTITION BY l.entry_id) AS entry_cnt "
        "  FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
        f"  WHERE {scope} AND e.status = ANY(%(st)s) "
        "    AND e.entry_date BETWEEN %(f)s AND %(t)s"
        "), mv AS ("
        f"  SELECT b.*, sum(b.debit - b.credit) OVER w AS run, row_number() OVER w AS rn FROM b {net} "
        "  WINDOW w AS (ORDER BY b.entry_date, b.entry_id, b.line_id ROWS UNBOUNDED PRECEDING)"
        ") ")


class CashStatementRepository:
    # شرط سطور الكشف (``%(acc)s`` = حسابات الدليل) — كشف العميل بيغيّره (العميل + العملة + أمر التوريد).
    SCOPE = "l.account_id = ANY(%(acc)s)"

    def __init__(self, kind: str, db: Database | None = None) -> None:
        if kind not in HOLDERS:
            raise ValueError(f"نوع كشف مش معروف: {kind}")
        self.kind = kind
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    def _params(self, accounts: Any) -> dict[str, Any]:
        """باراميترات ``SCOPE`` — هنا قايمة حسابات الدليل (كشف العميل: العميل وفلاتره)."""
        return {"acc": list(accounts)}

    # ---- الاختيارات ------------------------------------------------------------------
    def holders(self, ex: Executor | None = None) -> list[dict]:
        """الخزائن أو الحسابات البنكية (بالترتيب) — كل واحد بحساب الدليل بتاعه."""
        return self._x(ex).fetch_all(f"SELECT h.* FROM ({HOLDERS[self.kind]}) h ORDER BY h.sort1, h.sort2")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- الكشف -----------------------------------------------------------------------
    def previous_balance(self, accounts: list[int], date_from: date, statuses: list[str],
                         ex: Executor | None = None) -> Any:
        """الرصيد قبل «من» — SUM واحد (التحويل بين حسابين في الكشف صافيه صفر لوحده)."""
        return self._x(ex).fetch_value(
            "SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id "
            f"WHERE {self.SCOPE} AND e.status = ANY(%(st)s) AND e.entry_date < %(f)s",
            self._params(accounts) | {"st": list(statuses), "f": date_from})

    def by_type(self, accounts: list[int], date_from: date, date_to: date, statuses: list[str],
                net_transfers: bool, ex: Executor | None = None) -> list[dict]:
        """«ملخص بنوع الحركة»: لكل نوع مستند ← عدد السطور · داخل · خارج (كل حركة الفترة)."""
        return self._x(ex).fetch_all(
            _moves(net_transfers, self.SCOPE)
            + "SELECT mv.source_type, coalesce(t.name_ar, mv.source_type) AS type_name, count(*) AS lines, "
              "       sum(mv.debit) AS debit, sum(mv.credit) AS credit, "
              "       count(*) FILTER (WHERE mv.debit > 0) AS in_count, "
              "       count(*) FILTER (WHERE mv.credit > 0) AS out_count "
              "FROM mv LEFT JOIN acc.posting_doc_types t ON t.code = mv.source_type "
              "GROUP BY mv.source_type, t.name_ar ORDER BY sum(mv.debit) + sum(mv.credit) DESC, 2",
            self._params(accounts) | {"st": list(statuses), "f": date_from, "t": date_to})

    def lines(self, accounts: list[int], date_from: date, date_to: date, statuses: list[str], net_transfers: bool,
              source_type: str | None = None, search: str = "", limit: int | None = None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """حركات الفترة بالترتيب (التاريخ ← القيد ← السطر) والرصيد الجاري (من غير الرصيد السابق).

        كل سطر معاه ``holder_code`` / ``holder_name`` = الخزنة أو الحساب البنكي بتاعه.
        """
        pattern = f"%{search.strip()}%" if search and search.strip() else None
        return self._x(ex).fetch_all(
            _moves(net_transfers, self.SCOPE)
            + "SELECT q.* FROM ("
              "  SELECT mv.*, dt.name_ar AS doc_type_name, h.code AS holder_code, h.name AS holder_name, "
              "         CASE WHEN p.customer_id IS NOT NULL THEN 'customer' WHEN p.supplier_id IS NOT NULL "
              "              THEN 'supplier' WHEN p.employee_id IS NOT NULL THEN 'employee' "
              "              WHEN p.partner_id IS NOT NULL THEN 'partner' "
              "              WHEN p.engineer_id IS NOT NULL THEN 'engineer' END AS party_kind, "
              f"        {_PARTY_NAME} AS party_name, "
              "         count(*) OVER () AS total_rows "
              "  FROM mv "
              "  LEFT JOIN acc.posting_doc_types dt ON dt.code = mv.source_type "
              f" LEFT JOIN ({HOLDERS[self.kind]}) h ON h.account_id = mv.account_id "
              "  LEFT JOIN LATERAL (SELECT x.customer_id, x.supplier_id, x.employee_id, x.partner_id, x.engineer_id "
              "                     FROM acc.journal_lines x WHERE x.entry_id = mv.entry_id "
              "                       AND num_nonnulls(x.customer_id, x.supplier_id, x.employee_id, "
              "                                        x.partner_id, x.engineer_id) > 0 "
              "                     ORDER BY x.line_no LIMIT 1) p ON true "
              "  LEFT JOIN party.customers c ON c.id = p.customer_id "
              "  LEFT JOIN party.suppliers s ON s.id = p.supplier_id "
              "  LEFT JOIN party.employees em ON em.id = p.employee_id "
              "  LEFT JOIN party.partners pa ON pa.id = p.partner_id "
              "  LEFT JOIN party.sales_engineers en ON en.id = p.engineer_id "
              "  WHERE (%(type)s::text IS NULL OR mv.source_type = %(type)s) "
              "    AND (%(q)s::text IS NULL OR mv.description ILIKE %(q)s OR mv.entry_no ILIKE %(q)s "
              "         OR mv.source_no ILIKE %(q)s "
              f"        OR {_PARTY_NAME} ILIKE %(q)s)"
              ") q ORDER BY q.rn LIMIT %(lim)s OFFSET %(off)s",
            self._params(accounts) | {"st": list(statuses), "f": date_from, "t": date_to, "type": source_type,
                                      "q": pattern, "lim": limit, "off": max(0, int(offset))})
