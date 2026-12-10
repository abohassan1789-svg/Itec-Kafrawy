"""SQL تقرير «💵 كشف حساب خزينة» (المرحلة 12 — النموذج 2، اختيار المستخدم 2026-12-10) — قراية بس.

* مفيش جداول للتقرير: كله من ``acc.journal_lines`` + ``acc.journal_entries`` على **حسابات الخزائن**
  (``cash.treasuries.account_id``) — فأي مستند بيلمس الخزنة بيظهر لوحده (مطابق لدفتر الأستاذ بالقرش).
* ``statuses`` = ``['posted']`` (الافتراضي) أو ``['posted', 'draft']`` لما «إظهار المسودات» يتعلّم.
* ``net_transfers`` (أكتر من خزنة في الكشف): القيد اللي سطوره على الخزائن اللي في الكشف **صافيها صفر**
  (تحويل من خزنة لخزنة) مابيظهرش — بيلغي بعضه.
* الرصيد الجاري بيتحسب على **كل** حركات الفترة (window في القاعدة) وبعدين فلتر «نوع المستند» و«البحث»
  بيتطبّق على العرض بس — فالرصيد اللي جنب كل سطر يفضل صح.
* ``lines`` بصفحات (``LIMIT/OFFSET``) ومعاها ``total_rows`` = عدد السطور بعد الفلتر (عشان عدد الصفحات).
* الطرف = أول طرف (عميل / مورد / موظف / شريك) في سطور نفس القيد (السطر بتاع الخزنة نفسه مالوش طرف).
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db

PARTY_KINDS = ("customer", "supplier", "employee", "partner")


def _moves(net_transfers: bool) -> str:
    """CTE ``mv``: سطور الخزائن في الفترة (+ الرصيد الجاري ورقم السطر) — من غير فلاتر العرض."""
    net = ("WHERE NOT (b.entry_cnt > 1 AND b.entry_net = 0)" if net_transfers else "")
    return (
        "WITH b AS ("
        "  SELECT l.id AS line_id, l.entry_id, l.account_id, l.debit, l.credit, "
        "         coalesce(nullif(btrim(l.description), ''), e.description) AS description, "
        "         l.currency_code, l.fx_rate, l.amount_fc, e.entry_date, e.entry_no, e.draft_no, e.source_type, "
        "         e.source_no, e.status, "
        "         sum(l.debit - l.credit) OVER (PARTITION BY l.entry_id) AS entry_net, "
        "         count(*) OVER (PARTITION BY l.entry_id) AS entry_cnt "
        "  FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
        "  WHERE l.account_id = ANY(%(acc)s) AND e.status = ANY(%(st)s) "
        "    AND e.entry_date BETWEEN %(f)s AND %(t)s"
        "), mv AS ("
        f"  SELECT b.*, sum(b.debit - b.credit) OVER w AS run, row_number() OVER w AS rn FROM b {net} "
        "  WINDOW w AS (ORDER BY b.entry_date, b.entry_id, b.line_id ROWS UNBOUNDED PRECEDING)"
        ") ")


class TreasuryStatementRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات ------------------------------------------------------------------
    def treasuries(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT t.id, t.code, t.name_ar AS name, t.currency_code, t.account_id, t.is_active, "
            "       a.code AS account_code "
            "FROM cash.treasuries t JOIN acc.accounts a ON a.id = t.account_id ORDER BY t.seq")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- الكشف -----------------------------------------------------------------------
    def previous_balance(self, accounts: list[int], date_from: date, statuses: list[str],
                         ex: Executor | None = None) -> Any:
        """رصيد الخزائن قبل «من» — SUM واحد (التحويل بين خزنتين صافيه صفر لوحده)."""
        return self._x(ex).fetch_value(
            "SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id "
            "WHERE l.account_id = ANY(%s) AND e.status = ANY(%s) AND e.entry_date < %s",
            [list(accounts), list(statuses), date_from])

    def by_type(self, accounts: list[int], date_from: date, date_to: date, statuses: list[str],
                net_transfers: bool, ex: Executor | None = None) -> list[dict]:
        """«ملخص بنوع الحركة»: لكل نوع مستند ← عدد السطور · مقبوضات · مدفوعات (كل حركة الفترة)."""
        return self._x(ex).fetch_all(
            _moves(net_transfers)
            + "SELECT mv.source_type, coalesce(t.name_ar, mv.source_type) AS type_name, count(*) AS lines, "
              "       sum(mv.debit) AS debit, sum(mv.credit) AS credit, "
              "       count(*) FILTER (WHERE mv.debit > 0) AS in_count, "
              "       count(*) FILTER (WHERE mv.credit > 0) AS out_count "
              "FROM mv LEFT JOIN acc.posting_doc_types t ON t.code = mv.source_type "
              "GROUP BY mv.source_type, t.name_ar ORDER BY sum(mv.debit) + sum(mv.credit) DESC, 2",
            {"acc": list(accounts), "st": list(statuses), "f": date_from, "t": date_to})

    def lines(self, accounts: list[int], date_from: date, date_to: date, statuses: list[str], net_transfers: bool,
              source_type: str | None = None, search: str = "", limit: int | None = None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """حركات الفترة بالترتيب (التاريخ ← القيد ← السطر) والرصيد الجاري (من غير الرصيد السابق)."""
        pattern = f"%{search.strip()}%" if search and search.strip() else None
        return self._x(ex).fetch_all(
            _moves(net_transfers)
            + "SELECT q.* FROM ("
              "  SELECT mv.*, dt.name_ar AS doc_type_name, tr.code AS treasury_code, tr.name_ar AS treasury_name, "
              "         CASE WHEN p.customer_id IS NOT NULL THEN 'customer' WHEN p.supplier_id IS NOT NULL "
              "              THEN 'supplier' WHEN p.employee_id IS NOT NULL THEN 'employee' "
              "              WHEN p.partner_id IS NOT NULL THEN 'partner' END AS party_kind, "
              "         coalesce(c.name_ar, s.name_ar, em.name_ar, pa.name_ar) AS party_name, "
              "         count(*) OVER () AS total_rows "
              "  FROM mv "
              "  LEFT JOIN acc.posting_doc_types dt ON dt.code = mv.source_type "
              "  LEFT JOIN cash.treasuries tr ON tr.account_id = mv.account_id "
              "  LEFT JOIN LATERAL (SELECT x.customer_id, x.supplier_id, x.employee_id, x.partner_id "
              "                     FROM acc.journal_lines x WHERE x.entry_id = mv.entry_id "
              "                       AND num_nonnulls(x.customer_id, x.supplier_id, x.employee_id, "
              "                                        x.partner_id) > 0 "
              "                     ORDER BY x.line_no LIMIT 1) p ON true "
              "  LEFT JOIN party.customers c ON c.id = p.customer_id "
              "  LEFT JOIN party.suppliers s ON s.id = p.supplier_id "
              "  LEFT JOIN party.employees em ON em.id = p.employee_id "
              "  LEFT JOIN party.partners pa ON pa.id = p.partner_id "
              "  WHERE (%(type)s::text IS NULL OR mv.source_type = %(type)s) "
              "    AND (%(q)s::text IS NULL OR mv.description ILIKE %(q)s OR mv.entry_no ILIKE %(q)s "
              "         OR mv.source_no ILIKE %(q)s OR coalesce(c.name_ar, s.name_ar, em.name_ar, pa.name_ar) "
              "            ILIKE %(q)s)"
              ") q ORDER BY q.rn LIMIT %(lim)s OFFSET %(off)s",
            {"acc": list(accounts), "st": list(statuses), "f": date_from, "t": date_to, "type": source_type,
             "q": pattern, "lim": limit, "off": max(0, int(offset))})
