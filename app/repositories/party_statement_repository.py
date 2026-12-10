"""SQL مشترك لكشوف حساب الأطراف (المرحلة 12): «👤 كشف حساب عميل» و«🏭 كشف حساب مورد» (إجمالي + تفصيلي) — قراية بس.

مبني على الكود المشترك مع الخزينة والبنك (:mod:`app.repositories.cash_statement_repository`) — الفرق في **شرط
السطور** (``SCOPE``): سطور القيود اللي عليها **الطرف** (``l.customer_id`` / ``l.supplier_id``) على أي حساب (مطابق
لدفتر الأستاذ بالقرش) + فلتر **العملة** (عملة السطر؛ والفاضي = العملة الأساسية؛ وسطور إعادة التقييم من غير عملة ←
عملتها من ``acc.fx_revaluation_lines``) + فلتر **أمر التوريد** (``l.project_id``).

* ``scope`` = ``{"holder_id": None | id, "currency": None | "USD", "project_id": None | id}`` (بدل قايمة الحسابات)
  — ``holder_id=None`` = **كل العملاء / كل الموردين** (قرار المستخدم: الطرف مش شرط).
* ``SIGN`` = طبيعة الحساب: العميل مدين (+1) · المورد دائن (−1) — المبالغ والرصيد الجاري (``run``) من القاعدة
  بالمدين − الدائن زي دفتر الأستاذ، والـ Service هو اللي بيقلب الإشارة للعرض.
* التفصيلي: كل سطر بيتقسم على ``v_value`` (القيمة) · ``v_cash`` (نقدي) · ``v_bank`` (بشيك / بنك) بحيث
  **القيمة − النقدي − البنك = الزيادة في الرصيد** (العميل: المدين − الدائن · المورد: الدائن − المدين) دايماً
  (فالرصيد التراكمي = رصيد الإجمالي = دفتر الأستاذ):
    - الفاتورة ← القيمة · المرتجع ← نقدي · الشيكات ← بشيك / بنك (الراجع بالسالب)
    - مستندات النقدية (``CASH_DOCS``: سند القبض / الصرف · قبض / صرف الفاتورة النقدية…) ← بنك لو القيد فيه حساب
      بنكي، وإلا نقدي
    - القيد اليدوي: اللي بيزوّد الرصيد ← القيمة · واللي بيقلّله ← نقدي (الخصم المسموح به / المكتسب)
    - الباقي (أرصدة افتتاحية · إعادة تقييم…) ← القيمة بإشارتها.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor
from app.repositories.cash_statement_repository import HOLDERS, CashStatementRepository, _moves


def line_currency(party: str) -> str:
    """عملة السطر: عملته · سطر إعادة التقييم (من غير عملة) ← عملة سطره في المستند · والفاضي = العملة الأساسية."""
    return (
        "coalesce(nullif(l.currency_code, ''), "
        "  CASE WHEN e.source_type IN ('fx_revaluation', 'fx_revaluation_rev') THEN "
        "    (SELECT r.currency_code FROM acc.fx_revaluation_lines r WHERE r.revaluation_id = e.source_id "
        f"       AND r.account_id = l.account_id AND r.{party}_id = l.{party}_id "
        "     ORDER BY (abs(r.diff) = abs(l.debit - l.credit)) DESC, r.id LIMIT 1) END, "
        "  (SELECT c.code FROM core.currencies c WHERE c.is_base))")


def detail_columns(sign: int, return_doc: str, cheque_docs: tuple[str, ...]) -> str:
    """أعمدة التفصيلي (بعد mv): القيمة · نقدي · بشيك / بنك — القيمة − النقدي − البنك = الزيادة في الرصيد."""
    inc, dec = ("mv.debit", "mv.credit") if sign > 0 else ("mv.credit", "mv.debit")
    net = f"({inc} - {dec})"
    cheques = ", ".join(f"'{d}'" for d in cheque_docs)
    return (
        f"  CASE WHEN mv.source_type = 'manual' THEN {inc} "
        f"       WHEN mv.source_type IN ('{return_doc}', {cheques}) OR mv.source_type = ANY(%(cash_docs)s) THEN 0 "
        f"       ELSE {net} END AS v_value, "
        f"  CASE WHEN mv.source_type = 'manual' THEN {dec} "
        f"       WHEN mv.source_type = '{return_doc}' THEN -{net} "
        f"       WHEN mv.source_type = ANY(%(cash_docs)s) AND NOT bk.is_bank THEN -{net} "
        "       ELSE 0 END AS v_cash, "
        f"  CASE WHEN mv.source_type IN ({cheques}) THEN -{net} "
        f"       WHEN mv.source_type = ANY(%(cash_docs)s) AND bk.is_bank THEN -{net} "
        "       ELSE 0 END AS v_bank ")


BANK_SIDE = (
    " LEFT JOIN LATERAL (SELECT EXISTS (SELECT 1 FROM acc.journal_lines x "
    "                                   JOIN cash.bank_accounts ba ON ba.account_id = x.account_id "
    "                                   WHERE x.entry_id = mv.entry_id) AS is_bank) bk ON true ")


class PartyStatementRepository(CashStatementRepository):
    """الأساس — الكلاس اللي بيورث بيحدد الطرف ومستنداته (العميل / المورد)."""

    PARTY = ""                          # customer · supplier (عمود السطر ``l.<PARTY>_id`` ومفتاح ``HOLDERS``)
    TABLE = ""                          # party.customers · party.suppliers
    SIGN = 1                            # طبيعة الحساب: مدين +1 · دائن −1
    VALUE_DOC = ""                      # الفاتورة (أصنافها في «القيمة»)
    RETURN_DOC = ""                     # المرتجع (أصنافه في «نقدي»)
    CHEQUE_DOCS: tuple[str, ...] = ()   # الشيكات ← «بشيك / بنك»
    CASH_DOCS: tuple[str, ...] = ()     # مستندات النقدية ← نقدي أو بنك (على حسب الحساب)
    CHEQUE_DIRECTION = ""               # الشيكات اللي لسه مفتوحة (للعلم): in / out
    CHEQUE_STATUSES: tuple[str, ...] = ()
    PROJECT_OWNER: str | None = None    # عمود صاحب أمر التوريد في ``acc.projects`` (العميل) — المورد مالوش

    def __init__(self, db: Database | None = None) -> None:
        super().__init__(self.PARTY, db)
        col = f"l.{self.PARTY}_id"
        self.LINE_CURRENCY = line_currency(self.PARTY)
        self.SCOPE = (f"{col} IS NOT NULL AND (%(acc)s::int IS NULL OR {col} = %(acc)s) "
                      "AND (%(prj)s::int IS NULL OR l.project_id = %(prj)s) "
                      f"AND (%(cur)s::text IS NULL OR {self.LINE_CURRENCY} = %(cur)s)")
        self.DETAIL_COLUMNS = detail_columns(self.SIGN, self.RETURN_DOC, self.CHEQUE_DOCS)

    def _params(self, scope: Any) -> dict[str, Any]:
        hid = scope.get("holder_id")
        return {"acc": int(hid) if hid else None, "cur": scope.get("currency") or None,
                "prj": scope.get("project_id"), "cash_docs": list(self.CASH_DOCS)}

    # ---- الاختيارات ------------------------------------------------------------------
    def holder(self, holder_id: int, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(f"SELECT h.* FROM ({HOLDERS[self.PARTY]}) h WHERE h.id = %s", [holder_id])

    def currencies(self, holder_id: int | None = None, ex: Executor | None = None) -> list[str]:
        """عملات حركات الطرف (أو كل الأطراف من النوع ده) في كل الفترات — العملة الأساسية الأول."""
        rows = self._x(ex).fetch_all(
            f"SELECT DISTINCT {self.LINE_CURRENCY} AS code FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id "
            f"WHERE l.{self.PARTY}_id IS NOT NULL AND (%(c)s::int IS NULL OR l.{self.PARTY}_id = %(c)s)",
            {"c": holder_id})
        base = self._x(ex).fetch_value("SELECT code FROM core.currencies WHERE is_base")
        codes = sorted(r["code"] for r in rows if r["code"])
        return sorted(codes, key=lambda c: c != base)

    def projects(self, holder_id: int | None = None, ex: Executor | None = None) -> list[dict]:
        """أوامر التوريد اللي عليها حركة للطرف (ولكل الأطراف: أي أمر عليه حركة) + بتاعة العميل نفسه."""
        party = self.PARTY
        owner = ("(%(c)s::int IS NULL AND p.{o} IS NOT NULL) OR p.{o} = %(c)s OR ".format(o=self.PROJECT_OWNER)
                 if self.PROJECT_OWNER else "")
        return self._x(ex).fetch_all(
            "SELECT p.id, p.code, p.name FROM acc.projects p "
            f"WHERE {owner}p.id IN (SELECT l.project_id FROM acc.journal_lines l WHERE l.{party}_id IS NOT NULL "
            f"               AND (%(c)s::int IS NULL OR l.{party}_id = %(c)s) AND l.project_id IS NOT NULL) "
            "ORDER BY p.order_date DESC, p.code DESC", {"c": holder_id})

    def last_move(self, scope: Any, statuses: list[str], ex: Executor | None = None) -> Any:
        """تاريخ آخر حركة للطرف بنفس الفلاتر (كل الفترات) — لما الفترة تطلع فاضية."""
        return self._x(ex).fetch_value(
            "SELECT max(e.entry_date) FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
            f"WHERE {self.SCOPE} AND e.status = ANY(%(st)s)", self._params(scope) | {"st": list(statuses)})

    def open_cheques(self, holder_id: int | None, project_id: int | None = None,
                     ex: Executor | None = None) -> list[dict]:
        """شيكات الطرف (أو كل الأطراف) اللي لسه مفتوحة — العميل: في الحافظة / تحت التحصيل · المورد: صادرة لسه
        ماتصرفتش — للعلم. البنك: بنك الساحب (الوارد) أو بنك حسابنا (الصادر)."""
        party = self.PARTY
        return self._x(ex).fetch_all(
            "SELECT c.id, c.cheque_ref, c.cheque_no, c.due_date, c.amount, c.status, "
            "       coalesce(b.name_ar, ab.name_ar) AS bank_name, "
            f"      pt.name_ar AS {party}_name, pt.name_ar AS holder_name "
            "FROM cash.cheques c LEFT JOIN cash.banks b ON b.id = c.drawer_bank_id "
            "LEFT JOIN cash.bank_accounts ba ON ba.id = c.bank_account_id LEFT JOIN cash.banks ab ON ab.id = ba.bank_id "
            f"JOIN {self.TABLE} pt ON pt.id = c.{party}_id "
            "WHERE c.direction = %(dir)s AND c.status = ANY(%(sts)s) "
            f"  AND (%(c)s::int IS NULL OR c.{party}_id = %(c)s) "
            "  AND (%(p)s::int IS NULL OR c.project_id = %(p)s) ORDER BY c.due_date, c.id",
            {"c": holder_id, "p": project_id, "dir": self.CHEQUE_DIRECTION, "sts": list(self.CHEQUE_STATUSES)})

    # ---- الإجمالي --------------------------------------------------------------------
    def lines(self, scope: Any, date_from: date, date_to: date, statuses: list[str], net_transfers: bool = False,
              source_type: str | None = None, search: str = "", limit: int | None = None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """حركات الطرف (أو كل الأطراف) بالترتيب والرصيد الجاري (المدين − الدائن، من غير الرصيد السابق) + الطرف
        (``<party>_code`` / ``<party>_name``) + أمر التوريد + أعمدة التفصيلي. كل الأطراف: القيد اللي سطوره على
        الأطراف صافيه صفر (تحويل من طرف لطرف) مابيظهرش."""
        party = self.PARTY
        pattern = f"%{search.strip()}%" if search and search.strip() else None
        return self._x(ex).fetch_all(
            _moves(net_transfers, self.SCOPE)
            + "SELECT q.* FROM ("
              "  SELECT mv.*, dt.name_ar AS doc_type_name, p.code AS project_code, p.name AS project_name, "
              f"        pt.code AS {party}_code, pt.name_ar AS {party}_name, "
              "         bk.is_bank, " + self.DETAIL_COLUMNS + ", count(*) OVER () AS total_rows "
              "  FROM mv "
              "  LEFT JOIN acc.posting_doc_types dt ON dt.code = mv.source_type "
              "  LEFT JOIN acc.projects p ON p.id = mv.project_id "
              f" LEFT JOIN {self.TABLE} pt ON pt.id = mv.{party}_id "
              + BANK_SIDE +
              "  WHERE (%(type)s::text IS NULL OR mv.source_type = %(type)s) "
              "    AND (%(q)s::text IS NULL OR mv.description ILIKE %(q)s OR mv.entry_no ILIKE %(q)s "
              "         OR mv.source_no ILIKE %(q)s OR p.code ILIKE %(q)s OR p.name ILIKE %(q)s "
              "         OR pt.name_ar ILIKE %(q)s OR pt.code ILIKE %(q)s)"
              ") q ORDER BY q.rn LIMIT %(lim)s OFFSET %(off)s",
            self._params(scope) | {"st": list(statuses), "f": date_from, "t": date_to, "type": source_type,
                                   "q": pattern, "lim": limit, "off": max(0, int(offset))})

    # ---- التفصيلي --------------------------------------------------------------------
    def detail_totals(self, scope: Any, date_from: date, date_to: date, statuses: list[str],
                      net_transfers: bool = False, ex: Executor | None = None) -> dict:
        """مجموع أعمدة التفصيلي على كل حركة الفترة (القيمة · نقدي · بنك) وعدد كل واحد."""
        return self._x(ex).fetch_one(
            _moves(net_transfers, self.SCOPE)
            + ", d AS (SELECT " + self.DETAIL_COLUMNS + " FROM mv " + BANK_SIDE + ") "
              "SELECT coalesce(sum(v_value), 0) AS value, coalesce(sum(v_cash), 0) AS cash, "
              "       coalesce(sum(v_bank), 0) AS bank, count(*) FILTER (WHERE v_value <> 0) AS value_count, "
              "       count(*) FILTER (WHERE v_cash <> 0) AS cash_count, "
              "       count(*) FILTER (WHERE v_bank <> 0) AS bank_count FROM d",
            self._params(scope) | {"st": list(statuses), "f": date_from, "t": date_to})

    def invoice_items(self, invoice_ids: list[int], currency: str | None = None,
                      ex: Executor | None = None) -> list[dict]:
        """أصناف الفواتير (بالجنيه): ``doc_id`` · الصنف · الكمية · السعر · القيمة قبل الخصم · ض.ق.م · الخصم."""
        raise NotImplementedError

    def return_items(self, return_ids: list[int], currency: str | None = None,
                     ex: Executor | None = None) -> list[dict]:
        """أصناف المرتجعات (بالجنيه): القيمة قبل الضريبة · ض.ق.م."""
        raise NotImplementedError
