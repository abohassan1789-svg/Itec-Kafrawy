"""SQL تقريري «👤 كشف حساب عميل إجمالي» و«👤 كشف حساب عميل تفصيلي» (المرحلة 12) — قراية بس.

مبني على الكود المشترك مع الخزينة والبنك (:mod:`app.repositories.cash_statement_repository`) — الفرق في **شرط
السطور** (``SCOPE``): سطور القيود اللي عليها **العميل** (``l.customer_id``) على أي حساب (مطابق لدفتر الأستاذ
بالقرش) + فلتر **العملة** (عملة السطر؛ والفاضي = العملة الأساسية؛ وسطور إعادة التقييم من غير عملة ← عملتها من
``acc.fx_revaluation_lines``) + فلتر **أمر التوريد** (``l.project_id``).

* ``scope`` = ``{"customer_id": None | id, "currency": None | "USD", "project_id": None | id}`` (بدل قايمة
  الحسابات) — ``customer_id=None`` = **كل العملاء** (قرار المستخدم: العميل مش شرط).
* التفصيلي: كل سطر بيتقسم على ``v_value`` (القيمة) · ``v_cash`` (تحصيل نقدي) · ``v_bank`` (تحصيل بشيك / بنك)
  بحيث **القيمة − النقدي − البنك = المدين − الدائن** دايماً (فالرصيد التراكمي = رصيد الإجمالي = دفتر الأستاذ):
    - فاتورة البيع ← القيمة · المرتجع ← تحصيل نقدي · الشيكات ← تحصيل بشيك / بنك (الراجع بالسالب)
    - سند القبض / قبض الفاتورة النقدية / صرف المرتجع / سند صرف العملاء ← بنك لو القيد فيه حساب بنكي، وإلا نقدي
    - القيد اليدوي: المدين ← القيمة · الدائن ← تحصيل نقدي (الخصم المسموح به)
    - الباقي (أرصدة افتتاحية · إعادة تقييم…) ← القيمة بإشارتها.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor
from app.repositories.cash_statement_repository import HOLDERS, CashStatementRepository, _moves

# عملة السطر: عملته · سطر إعادة التقييم (من غير عملة) ← عملة سطره في المستند · والفاضي = العملة الأساسية.
LINE_CURRENCY = (
    "coalesce(nullif(l.currency_code, ''), "
    "  CASE WHEN e.source_type IN ('fx_revaluation', 'fx_revaluation_rev') THEN "
    "    (SELECT r.currency_code FROM acc.fx_revaluation_lines r WHERE r.revaluation_id = e.source_id "
    "       AND r.account_id = l.account_id AND r.customer_id = l.customer_id "
    "     ORDER BY (abs(r.diff) = abs(l.debit - l.credit)) DESC, r.id LIMIT 1) END, "
    "  (SELECT c.code FROM core.currencies c WHERE c.is_base))")

SCOPE = ("l.customer_id IS NOT NULL AND (%(acc)s::int IS NULL OR l.customer_id = %(acc)s) "
         "AND (%(prj)s::int IS NULL OR l.project_id = %(prj)s) "
         f"AND (%(cur)s::text IS NULL OR {LINE_CURRENCY} = %(cur)s)")

CASH_DOCS = ("customer_receipt", "sales_receipt", "sales_refund", "customer_payment")
VALUE_DOCS = ("sales_invoice",)

# أعمدة التفصيلي (بعد mv): القيمة · تحصيل نقدي · تحصيل بشيك / بنك.
DETAIL_COLUMNS = (
    "  CASE WHEN mv.source_type = 'manual' THEN mv.debit "
    "       WHEN mv.source_type IN ('sales_return', 'cheque_in') OR mv.source_type = ANY(%(cash_docs)s) THEN 0 "
    "       ELSE mv.debit - mv.credit END AS v_value, "
    "  CASE WHEN mv.source_type = 'manual' THEN mv.credit "
    "       WHEN mv.source_type = 'sales_return' THEN mv.credit - mv.debit "
    "       WHEN mv.source_type = ANY(%(cash_docs)s) AND NOT bk.is_bank THEN mv.credit - mv.debit "
    "       ELSE 0 END AS v_cash, "
    "  CASE WHEN mv.source_type = 'cheque_in' THEN mv.credit - mv.debit "
    "       WHEN mv.source_type = ANY(%(cash_docs)s) AND bk.is_bank THEN mv.credit - mv.debit "
    "       ELSE 0 END AS v_bank ")
BANK_SIDE = (
    " LEFT JOIN LATERAL (SELECT EXISTS (SELECT 1 FROM acc.journal_lines x "
    "                                   JOIN cash.bank_accounts ba ON ba.account_id = x.account_id "
    "                                   WHERE x.entry_id = mv.entry_id) AS is_bank) bk ON true ")


class CustomerStatementRepository(CashStatementRepository):
    SCOPE = SCOPE

    def __init__(self, db: Database | None = None) -> None:
        super().__init__("customer", db)

    def _params(self, scope: Any) -> dict[str, Any]:
        cid = scope.get("customer_id")
        return {"acc": int(cid) if cid else None, "cur": scope.get("currency") or None,
                "prj": scope.get("project_id"), "cash_docs": list(CASH_DOCS)}

    # ---- الاختيارات ------------------------------------------------------------------
    def customers(self, ex: Executor | None = None) -> list[dict]:
        return self.holders(ex)

    def customer(self, customer_id: int, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(f"SELECT h.* FROM ({HOLDERS['customer']}) h WHERE h.id = %s", [customer_id])

    def currencies(self, customer_id: int | None = None, ex: Executor | None = None) -> list[str]:
        """عملات حركات العميل (أو كل العملاء) في كل الفترات — العملة الأساسية الأول."""
        rows = self._x(ex).fetch_all(
            f"SELECT DISTINCT {LINE_CURRENCY} AS code FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id "
            "WHERE l.customer_id IS NOT NULL AND (%(c)s::int IS NULL OR l.customer_id = %(c)s)", {"c": customer_id})
        base = self._x(ex).fetch_value("SELECT code FROM core.currencies WHERE is_base")
        codes = sorted(r["code"] for r in rows if r["code"])
        return sorted(codes, key=lambda c: c != base)

    def projects(self, customer_id: int | None = None, ex: Executor | None = None) -> list[dict]:
        """أوامر التوريد: بتاعة العميل + أي أمر عليه حركة للعميل (ولكل العملاء: أي أمر ليه عميل أو حركة عميل)."""
        return self._x(ex).fetch_all(
            "SELECT p.id, p.code, p.name FROM acc.projects p "
            "WHERE (%(c)s::int IS NULL AND p.customer_id IS NOT NULL) OR p.customer_id = %(c)s "
            "   OR p.id IN (SELECT l.project_id FROM acc.journal_lines l WHERE l.customer_id IS NOT NULL "
            "               AND (%(c)s::int IS NULL OR l.customer_id = %(c)s) AND l.project_id IS NOT NULL) "
            "ORDER BY p.order_date DESC, p.code DESC", {"c": customer_id})

    def last_move(self, scope: Any, statuses: list[str], ex: Executor | None = None) -> Any:
        """تاريخ آخر حركة للعميل بنفس الفلاتر (كل الفترات) — لما الفترة تطلع فاضية."""
        return self._x(ex).fetch_value(
            "SELECT max(e.entry_date) FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
            f"WHERE {self.SCOPE} AND e.status = ANY(%(st)s)", self._params(scope) | {"st": list(statuses)})

    def open_cheques(self, customer_id: int | None, project_id: int | None = None,
                     ex: Executor | None = None) -> list[dict]:
        """شيكات العميل (أو كل العملاء) اللي لسه ماتحصّلتش (في الحافظة / تحت التحصيل) — للعلم."""
        return self._x(ex).fetch_all(
            "SELECT c.id, c.cheque_ref, c.cheque_no, c.due_date, c.amount, c.status, b.name_ar AS bank_name, "
            "       cu.name_ar AS customer_name "
            "FROM cash.cheques c LEFT JOIN cash.banks b ON b.id = c.drawer_bank_id "
            "JOIN party.customers cu ON cu.id = c.customer_id "
            "WHERE c.direction = 'in' AND c.status IN ('portfolio', 'under_collection') "
            "  AND (%(c)s::int IS NULL OR c.customer_id = %(c)s) "
            "  AND (%(p)s::int IS NULL OR c.project_id = %(p)s) ORDER BY c.due_date, c.id",
            {"c": customer_id, "p": project_id})

    # ---- الإجمالي --------------------------------------------------------------------
    def lines(self, scope: Any, date_from: date, date_to: date, statuses: list[str], net_transfers: bool = False,
              source_type: str | None = None, search: str = "", limit: int | None = None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """حركات العميل (أو كل العملاء) بالترتيب والرصيد الجاري (من غير الرصيد السابق) + العميل + أمر التوريد +
        أعمدة التفصيلي. كل العملاء: القيد اللي سطوره على العملاء صافيه صفر (تحويل من عميل لعميل) مابيظهرش."""
        pattern = f"%{search.strip()}%" if search and search.strip() else None
        return self._x(ex).fetch_all(
            _moves(net_transfers, self.SCOPE)
            + "SELECT q.* FROM ("
              "  SELECT mv.*, dt.name_ar AS doc_type_name, p.code AS project_code, p.name AS project_name, "
              "         cu.code AS customer_code, cu.name_ar AS customer_name, "
              "         bk.is_bank, " + DETAIL_COLUMNS + ", count(*) OVER () AS total_rows "
              "  FROM mv "
              "  LEFT JOIN acc.posting_doc_types dt ON dt.code = mv.source_type "
              "  LEFT JOIN acc.projects p ON p.id = mv.project_id "
              "  LEFT JOIN party.customers cu ON cu.id = mv.customer_id "
              + BANK_SIDE +
              "  WHERE (%(type)s::text IS NULL OR mv.source_type = %(type)s) "
              "    AND (%(q)s::text IS NULL OR mv.description ILIKE %(q)s OR mv.entry_no ILIKE %(q)s "
              "         OR mv.source_no ILIKE %(q)s OR p.code ILIKE %(q)s OR p.name ILIKE %(q)s "
              "         OR cu.name_ar ILIKE %(q)s OR cu.code ILIKE %(q)s)"
              ") q ORDER BY q.rn LIMIT %(lim)s OFFSET %(off)s",
            self._params(scope) | {"st": list(statuses), "f": date_from, "t": date_to, "type": source_type,
                                   "q": pattern, "lim": limit, "off": max(0, int(offset))})

    # ---- التفصيلي --------------------------------------------------------------------
    def detail_totals(self, scope: Any, date_from: date, date_to: date, statuses: list[str],
                      net_transfers: bool = False, ex: Executor | None = None) -> dict:
        """مجموع أعمدة التفصيلي على كل حركة الفترة (القيمة · نقدي · بنك) وعدد كل واحد."""
        return self._x(ex).fetch_one(
            _moves(net_transfers, self.SCOPE)
            + ", d AS (SELECT " + DETAIL_COLUMNS + " FROM mv " + BANK_SIDE + ") "
              "SELECT coalesce(sum(v_value), 0) AS value, coalesce(sum(v_cash), 0) AS cash, "
              "       coalesce(sum(v_bank), 0) AS bank, count(*) FILTER (WHERE v_value <> 0) AS value_count, "
              "       count(*) FILTER (WHERE v_cash <> 0) AS cash_count, "
              "       count(*) FILTER (WHERE v_bank <> 0) AS bank_count FROM d",
            self._params(scope) | {"st": list(statuses), "f": date_from, "t": date_to})

    def invoice_items(self, invoice_ids: list[int], currency: str | None = None,
                      ex: Executor | None = None) -> list[dict]:
        """أصناف فواتير البيع (بالجنيه): القيمة قبل الخصم · ض.ق.م · الخصم — سطر لكل صنف."""
        if not invoice_ids:
            return []
        return self._x(ex).fetch_all(
            "SELECT s.invoice_id AS doc_id, s.line_no, i.name AS item_name, u.name_ar AS unit_name, s.qty, "
            "       round(s.unit_price * s.fx_rate, 2) AS price, s.net_base + s.discount_base AS value, "
            "       s.vat_base AS vat, s.discount_base AS discount, s.currency_code "
            "FROM sales.sales_invoice_lines s JOIN inv.items i ON i.id = s.item_id "
            "LEFT JOIN inv.units u ON u.id = s.unit_id "
            "WHERE s.invoice_id = ANY(%s) AND (%s::text IS NULL OR s.currency_code = %s) "
            "ORDER BY s.invoice_id, s.line_no", [list(invoice_ids), currency, currency])

    def return_items(self, return_ids: list[int], currency: str | None = None,
                     ex: Executor | None = None) -> list[dict]:
        """أصناف مرتجعات المبيعات (بالجنيه): القيمة قبل الضريبة · ض.ق.م."""
        if not return_ids:
            return []
        return self._x(ex).fetch_all(
            "SELECT s.return_id AS doc_id, s.line_no, i.name AS item_name, u.name_ar AS unit_name, s.qty, "
            "       round(s.unit_price * s.fx_rate, 2) AS price, s.net_base AS value, s.vat_base AS vat, "
            "       0::numeric AS discount, s.currency_code "
            "FROM sales.sales_return_lines s JOIN inv.items i ON i.id = s.item_id "
            "LEFT JOIN inv.units u ON u.id = s.unit_id "
            "WHERE s.return_id = ANY(%s) AND (%s::text IS NULL OR s.currency_code = %s) "
            "ORDER BY s.return_id, s.line_no", [list(return_ids), currency, currency])
