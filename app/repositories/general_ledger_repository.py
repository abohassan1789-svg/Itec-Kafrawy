"""SQL تقرير «📒 دفتر الأستاذ» (المرحلة 12 — النموذج 1 «حساب ورا حساب») — قراية بس من سطور القيود.

* مفيش جداول للتقرير: كله من ``acc.journal_lines`` + ``acc.journal_entries`` (``status = ANY(st)`` — المرحّل بس
  أو + المسودات).
* **النطاق** = حسابات فرعية (``acc``) وكل واحد معاه **المجموعة** بتاعته (``grp``) — الـ Service بيحسبهم من الدليل:
  المجموعة = الحساب نفسه («كل فرعي لوحده») أو أبوه في **مستوى التجميع** (1–4) ← كشف واحد بكل اللي تحته.
* **فلاتر السطور** (بتدخل في الرصيد السابق كمان): مراكز التكلفة (``cc`` — المركز وكل اللي تحته) · أمر التوريد
  (``prj``) · الطرف (عمود الطرف + الرقم).
* ``summary``: SUM واحد لكل مجموعة ← الرصيد السابق (قبل «من») + مدين ودائن وعدد سطور الفترة.
* ``lines``: حركات الفترة **بصفحات** (``LIMIT/OFFSET``) — الرصيد الجاري جوه كل مجموعة بـ window في القاعدة (على كل
  حركات الفترة) وبعدين «البحث» فلتر عرض بس · ومعاه إجمالي الشهر (``month_debit`` / ``month_credit``) والتاريخ
  اللي بعده في المجموعة (``next_date`` — عشان سطر «إجمالي الشهر» يطلع بعد آخر سطر في الشهر) · ``placeholders`` =
  مجموعات من غير حركة في الفترة (ليها رصيد سابق، أو «الحسابات اللي مالهاش حركة») بتطلع سطر «مكان» من غير مبالغ.
* الطرف في السطر = طرف السطر نفسه، ولو مالوش ← أول طرف في نفس القيد (سطر الخزنة / البنك مالوش طرف).
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db

PARTY_COLUMNS = {"customer": "customer_id", "supplier": "supplier_id", "employee": "employee_id",
                 "partner": "partner_id"}
PARTY_TABLES = {"customer": "party.customers", "supplier": "party.suppliers", "employee": "party.employees",
                "partner": "party.partners"}


def _where(party_kind: str | None) -> str:
    """شرط سطور النطاق والفلاتر (من غير التاريخ)."""
    party_col = PARTY_COLUMNS.get(party_kind or "", "customer_id")
    return ("e.status = ANY(%(st)s) "
            "AND (%(cc)s::int[] IS NULL OR l.cost_center_id = ANY(%(cc)s)) "
            "AND (%(prj)s::int IS NULL OR l.project_id = %(prj)s) "
            f"AND (%(pid)s::int IS NULL OR l.{party_col} = %(pid)s)")


class GeneralLedgerRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات --------------------------------------------------------------
    def accounts(self, ex: Executor | None = None) -> list[dict]:
        """الدليل كله بالترتيب (للشجرة واختيار الحساب ومستوى التجميع)."""
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, parent_id, level, is_leaf, is_active FROM acc.accounts ORDER BY code")

    def cost_centers(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, parent_id, is_leaf, is_active FROM acc.cost_centers ORDER BY code")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def parties(self, kind: str, ex: Executor | None = None) -> list[dict]:
        table = PARTY_TABLES[kind]
        order = "CASE WHEN code ~ '^[0-9]+$' THEN lpad(code, 10, '0') ELSE code END" if kind == "customer" else "seq"
        return self._x(ex).fetch_all(f"SELECT id, code, name_ar AS name, is_active FROM {table} ORDER BY {order}")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- الدفتر ------------------------------------------------------------------
    @staticmethod
    def _params(scope: dict[str, Any], date_from: date, date_to: date) -> dict[str, Any]:
        return {"acc": list(scope["acc"]), "grp": list(scope["grp"]), "st": list(scope["statuses"]),
                "cc": list(scope["cc"]) if scope.get("cc") is not None else None, "prj": scope.get("prj"),
                "pid": scope.get("party_id"), "f": date_from, "t": date_to}

    def summary(self, scope: dict[str, Any], date_from: date, date_to: date, ex: Executor | None = None) -> list[dict]:
        """لكل مجموعة ليها سطور لحد «إلى»: الرصيد السابق + مدين ودائن وعدد سطور الفترة."""
        return self._x(ex).fetch_all(
            "SELECT m.grp, "
            "coalesce(sum(l.debit - l.credit) FILTER (WHERE e.entry_date < %(f)s), 0) AS prev, "
            "coalesce(sum(l.debit) FILTER (WHERE e.entry_date >= %(f)s), 0) AS debit, "
            "coalesce(sum(l.credit) FILTER (WHERE e.entry_date >= %(f)s), 0) AS credit, "
            "count(*) FILTER (WHERE e.entry_date >= %(f)s) AS lines "
            "FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
            "JOIN unnest(%(acc)s::int[], %(grp)s::int[]) AS m(account_id, grp) ON m.account_id = l.account_id "
            f"WHERE {_where(scope.get('party_kind'))} AND e.entry_date <= %(t)s GROUP BY m.grp",
            self._params(scope, date_from, date_to))

    def lines(self, scope: dict[str, Any], date_from: date, date_to: date, search: str = "",
              placeholders: list[int] | None = None, limit: int | None = None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """حركات الفترة (المجموعة بترتيب كودها ← التاريخ ← القيد ← السطر) والرصيد الجاري جوه المجموعة."""
        pattern = f"%{search.strip()}%" if search and search.strip() else None
        return self._x(ex).fetch_all(
            "WITH b AS ("
            "  SELECT m.grp, l.id AS line_id, l.entry_id, l.account_id, l.debit, l.credit, l.cost_center_id, "
            "         l.project_id, coalesce(nullif(btrim(l.description), ''), e.description) AS description, "
            "         l.currency_code, l.fx_rate, l.amount_fc, e.entry_date, e.entry_no, e.draft_no, e.source_type, "
            "         e.source_no, e.status "
            "  FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
            "  JOIN unnest(%(acc)s::int[], %(grp)s::int[]) AS m(account_id, grp) ON m.account_id = l.account_id "
            f" WHERE {_where(scope.get('party_kind'))} AND e.entry_date BETWEEN %(f)s AND %(t)s"
            "), w AS ("
            "  SELECT b.*, sum(b.debit - b.credit) OVER g AS run, row_number() OVER g AS rn, "
            "         sum(b.debit) OVER (PARTITION BY b.grp, date_trunc('month', b.entry_date)) AS month_debit, "
            "         sum(b.credit) OVER (PARTITION BY b.grp, date_trunc('month', b.entry_date)) AS month_credit "
            "  FROM b WINDOW g AS (PARTITION BY b.grp ORDER BY b.entry_date, b.entry_id, b.line_id "
            "                      ROWS UNBOUNDED PRECEDING)"
            "), x AS ("
            "  SELECT w.grp, w.line_id, w.entry_id, w.account_id, w.debit, w.credit, w.description, "
            "         w.currency_code, w.fx_rate, w.amount_fc, w.entry_date, w.entry_no, w.draft_no, w.source_type, "
            "         w.source_no, w.status, w.run, w.rn, w.month_debit, w.month_credit, "
            "         cc.code AS cost_center_code, cc.name_ar AS cost_center_name, "
            "         pj.code AS project_code, pj.name AS project_name, "
            "         CASE WHEN p.customer_id IS NOT NULL THEN 'customer' WHEN p.supplier_id IS NOT NULL "
            "              THEN 'supplier' WHEN p.employee_id IS NOT NULL THEN 'employee' "
            "              WHEN p.partner_id IS NOT NULL THEN 'partner' END AS party_kind, "
            "         coalesce(c.name_ar, s.name_ar, em.name_ar, pa.name_ar) AS party_name, false AS placeholder "
            "  FROM w "
            "  LEFT JOIN acc.cost_centers cc ON cc.id = w.cost_center_id "
            "  LEFT JOIN acc.projects pj ON pj.id = w.project_id "
            "  LEFT JOIN LATERAL (SELECT y.customer_id, y.supplier_id, y.employee_id, y.partner_id "
            "                     FROM acc.journal_lines y WHERE y.entry_id = w.entry_id "
            "                       AND num_nonnulls(y.customer_id, y.supplier_id, y.employee_id, y.partner_id) > 0 "
            "                     ORDER BY (y.id = w.line_id) DESC, y.line_no LIMIT 1) p ON true "
            "  LEFT JOIN party.customers c ON c.id = p.customer_id "
            "  LEFT JOIN party.suppliers s ON s.id = p.supplier_id "
            "  LEFT JOIN party.employees em ON em.id = p.employee_id "
            "  LEFT JOIN party.partners pa ON pa.id = p.partner_id "
            "  WHERE %(q)s::text IS NULL OR w.description ILIKE %(q)s OR w.entry_no ILIKE %(q)s "
            "        OR w.source_no ILIKE %(q)s OR coalesce(c.name_ar, s.name_ar, em.name_ar, pa.name_ar) ILIKE %(q)s "
            "  UNION ALL "
            "  SELECT g.grp, NULL::bigint, NULL::int, NULL::int, 0::numeric, 0::numeric, NULL::text, NULL::char(3), "
            "         NULL::numeric, NULL::numeric, NULL::date, NULL::varchar, NULL::int, NULL::varchar, NULL::varchar, "
            "         NULL::varchar, 0::numeric, NULL::bigint, 0::numeric, 0::numeric, NULL::varchar, NULL::varchar, "
            "         NULL::varchar, NULL::varchar, NULL::text, NULL::varchar, true "
            "  FROM unnest(%(empty)s::int[]) AS g(grp)"
            "), z AS ("
            "  SELECT x.*, lead(x.entry_date) OVER (PARTITION BY x.grp ORDER BY x.rn NULLS FIRST) AS next_date, "
            "         row_number() OVER (PARTITION BY x.grp ORDER BY x.rn NULLS FIRST) AS srn, "
            "         count(*) OVER (PARTITION BY x.grp) AS cnt, count(*) OVER () AS total_rows "
            "  FROM x"
            ") "
            "SELECT z.*, ga.code AS grp_code, ga.name_ar AS grp_name, ga.is_leaf AS grp_is_leaf, "
            "       a.code AS account_code, a.name_ar AS account_name, dt.name_ar AS doc_type_name "
            "FROM z JOIN acc.accounts ga ON ga.id = z.grp "
            "LEFT JOIN acc.accounts a ON a.id = z.account_id "
            "LEFT JOIN acc.posting_doc_types dt ON dt.code = z.source_type "
            "ORDER BY ga.code, z.srn LIMIT %(lim)s OFFSET %(off)s",
            self._params(scope, date_from, date_to) | {
                "q": pattern, "empty": list(placeholders or []), "lim": limit, "off": max(0, int(offset))})
