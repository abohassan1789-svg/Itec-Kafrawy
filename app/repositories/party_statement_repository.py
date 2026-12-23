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
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor
from app.repositories.cash_statement_repository import HOLDERS, CashStatementRepository, _moves
from app.repositories.report_pages import page_days

# سطور النطاق في الفترة (من غير القيود اللي بتلغي بعضها ``skip``) — أساس تجميعات «كل الأطراف».
_LINES = "FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
_IN_PERIOD = ("WHERE {scope} AND e.status = ANY(%(st)s) AND e.entry_date BETWEEN %(f)s AND %(t)s "
              "AND l.entry_id <> ALL(%(skip)s::int[]) ")
_PERIOD = _LINES + _IN_PERIOD
_ORDER = "entry_date, entry_id, line_id"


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


# نفس ``is_bank`` لسطور كتير مرة واحدة: القيود اللي فيها حساب بنكي بتتجمع مرة وتتربط، بدل سؤال لكل سطر.
BANK_ENTRIES = (
    " LEFT JOIN (SELECT DISTINCT x.entry_id FROM acc.journal_lines x "
    "            WHERE x.account_id IN (SELECT ba.account_id FROM cash.bank_accounts ba)) be ON be.entry_id = mv.entry_id "
    " CROSS JOIN LATERAL (SELECT be.entry_id IS NOT NULL AS is_bank) bk ")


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

    # ---- كل الأطراف: ملخص الفترة مرة واحدة ---------------------------------------------
    # الكشف الأصلي بيحسب الرصيد الجاري ورقم السطر لكل حركات الفترة (مئات الآلاف) عشان يعرض صفحة واحدة.
    # هنا: تجميع واحد باليوم ونوع المستند (بيتوزّع على الأنوية) ← منه الملخص بنوع الحركة وعدد سطور ورصيد كل يوم،
    # والرصيد الجاري بيتحسب لأيام الصفحة المطلوبة بس. النتيجة نفس الأصلي بالظبط.
    _memo: tuple[Any, Any, Any] | None = None

    def _period(self, scope: Any, date_from: date, date_to: date, statuses: list[str], ex: Executor | None) -> dict:
        """``params`` (ومعاها ``skip``) · ``types`` (الملخص بنوع الحركة) · ``days`` = {اليوم: {النوع: عدد السطور}} ·
        ``before`` = {اليوم: (عدد السطور قبله، المدين − الدائن قبله)} — من نفس لقطة الـ transaction."""
        x = self._x(ex)
        params = self._params(scope) | {"st": list(statuses), "f": date_from, "t": date_to}
        key = repr(sorted(params.items()))
        if ex is not None and self._memo and self._memo[0] is ex and self._memo[1] == key:
            return self._memo[2]
        party = self.PARTY
        # القيد اللي سطوره على الأطراف صافيها صفر لازم يكون فيه سطر مدين وسطر دائن على أطراف (السطر يا مدين يا دائن)
        # ← المرشّحين من الفهرس بالتوازي، والشرط بالظبط (نفس النطاق والفترة) عليهم بس.
        likely = [r["entry_id"] for r in x.fetch_all(
            "SELECT DISTINCT d.entry_id FROM acc.journal_lines d JOIN acc.journal_lines c ON c.entry_id = d.entry_id "
            f"WHERE d.{party}_id IS NOT NULL AND d.debit > 0 AND c.{party}_id IS NOT NULL AND c.credit > 0")]
        params["skip"] = sorted(r["entry_id"] for r in x.fetch_all(
            "SELECT l.entry_id " + _PERIOD.format(scope=self.SCOPE) + "AND l.entry_id = ANY(%(likely)s::int[]) "
            "GROUP BY l.entry_id HAVING count(*) > 1 AND sum(l.debit - l.credit) = 0",
            params | {"skip": [], "likely": likely})) if likely else []
        rows = x.fetch_all(
            "SELECT e.entry_date, e.source_type, count(*) AS lines, sum(l.debit) AS debit, sum(l.credit) AS credit, "
            "       count(*) FILTER (WHERE l.debit > 0) AS in_count, count(*) FILTER (WHERE l.credit > 0) AS out_count "
            + _PERIOD.format(scope=self.SCOPE) + "GROUP BY e.entry_date, e.source_type", params)
        types: dict[str, dict[str, Any]] = {}
        days: dict[date, dict[str, int]] = {}
        net: dict[date, Decimal] = {}
        for r in rows:
            t = types.setdefault(r["source_type"], {"source_type": r["source_type"], "lines": 0, "debit": Decimal(0),
                                                    "credit": Decimal(0), "in_count": 0, "out_count": 0})
            for k in ("lines", "debit", "credit", "in_count", "out_count"):
                t[k] += r[k]
            days.setdefault(r["entry_date"], {})[r["source_type"]] = r["lines"]
            net[r["entry_date"]] = net.get(r["entry_date"], Decimal(0)) + r["debit"] - r["credit"]
        # الاسم والترتيب من القاعدة (نفس ترتيب الحروف بتاع الأصلي لما المبلغ يتساوى).
        names = {r["code"]: r for r in x.fetch_all(
            "SELECT c.code, coalesce(t.name_ar, c.code) AS type_name, "
            "       row_number() OVER (ORDER BY coalesce(t.name_ar, c.code)) AS rank "
            "FROM unnest(%s::text[]) AS c(code) LEFT JOIN acc.posting_doc_types t ON t.code = c.code", [list(types)])}
        for code, t in types.items():
            t["type_name"] = names[code]["type_name"]
        ordered = sorted(types.values(), key=lambda t: (-(t["debit"] + t["credit"]), names[t["source_type"]]["rank"]))
        before, count, run = {}, 0, Decimal(0)
        for day in sorted(days):
            before[day] = (count, run)
            count += sum(days[day].values())
            run += net[day]
        out = {"params": params, "types": ordered, "days": days, "before": before}
        if ex is not None:
            self._memo = (ex, key, out)
        return out

    def by_type(self, scope: Any, date_from: date, date_to: date, statuses: list[str], net_transfers: bool,
                ex: Executor | None = None) -> list[dict]:
        if not net_transfers:
            return super().by_type(scope, date_from, date_to, statuses, net_transfers, ex)
        return [dict(t) for t in self._period(scope, date_from, date_to, statuses, ex)["types"]]

    def balances(self, scope: Any, date_from: date, date_to: date, statuses: list[str],
                 ex: Executor | None = None) -> list[dict]:
        """سطر لكل طرف عليه رصيد أو حركة: ``opening`` (مدين − دائن قبل «من») · ``debit`` و``credit`` جوه الفترة.

        المجموع = ``previous_balance`` لليوم اللي بعد «إلى» (تفاصيل كارت الأرصدة في لوحة المؤشرات)."""
        return self._x(ex).fetch_all(
            f"SELECT x.*, p.code, p.name_ar AS name FROM (SELECT l.{self.PARTY}_id AS id, "
            "        coalesce(sum(l.debit - l.credit) FILTER (WHERE e.entry_date < %(f)s), 0) AS opening, "
            "        coalesce(sum(l.debit) FILTER (WHERE e.entry_date >= %(f)s), 0) AS debit, "
            "        coalesce(sum(l.credit) FILTER (WHERE e.entry_date >= %(f)s), 0) AS credit "
            f" {_LINES} WHERE {self.SCOPE} AND e.status = ANY(%(st)s) AND e.entry_date <= %(t)s GROUP BY 1) x "
            f"JOIN {self.TABLE} p ON p.id = x.id WHERE x.opening <> 0 OR x.debit <> 0 OR x.credit <> 0 ORDER BY p.code",
            self._params(scope) | {"st": list(statuses), "f": date_from, "t": date_to})

    def top(self, scope: Any, date_to: date, statuses: list[str], sign: int, limit: int,
            ex: Executor | None = None) -> list[dict]:
        """أكبر أرصدة ``balances`` آخر يوم ``date_to`` (‏``sign`` = طبيعة الرصيد) من غير الصفر، ومع كل سطر ``total`` =
        رصيد كل الأطراف — مرور واحد، والأطراف مابترجعش كلها."""
        return self._x(ex).fetch_all(
            f"SELECT x.*, p.code, p.name_ar AS name FROM (SELECT l.{self.PARTY}_id AS id, "
            "        %(sign)s::int * sum(l.debit - l.credit) AS balance, "
            "        %(sign)s::int * sum(sum(l.debit - l.credit)) OVER () AS total "
            f" {_LINES} WHERE {self.SCOPE} AND e.status = ANY(%(st)s) AND e.entry_date <= %(t)s GROUP BY 1) x "
            f"JOIN {self.TABLE} p ON p.id = x.id WHERE x.balance <> 0 ORDER BY x.balance DESC, p.code LIMIT %(lim)s",
            self._params(scope) | {"st": list(statuses), "t": date_to, "sign": sign, "lim": limit})

    def monthly(self, scope: Any, date_from: date, date_to: date, statuses: list[str],
                ex: Executor | None = None) -> dict[date | None, Decimal]:
        """{أول الشهر: مدين − دائن} لحد «إلى»، و``None`` = الرصيد قبل «من» كله — مرور واحد على الدفتر زي ``balances``."""
        return {r["month"]: r["net"] for r in self._x(ex).fetch_all(
            "SELECT CASE WHEN e.entry_date >= %(f)s THEN date_trunc('month', e.entry_date)::date END AS month, "
            f"       sum(l.debit - l.credit) AS net {_LINES} "
            f"WHERE {self.SCOPE} AND e.status = ANY(%(st)s) AND e.entry_date <= %(t)s GROUP BY 1",
            self._params(scope) | {"st": list(statuses), "f": date_from, "t": date_to})}

    # ---- الاختيارات ------------------------------------------------------------------
    def holder(self, holder_id: int, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(f"SELECT h.* FROM ({HOLDERS[self.PARTY]}) h WHERE h.id = %s", [holder_id])

    def currencies(self, holder_id: int | None = None, ex: Executor | None = None) -> list[str]:
        """عملات حركات الطرف في كل الفترات — ولكل الأطراف: كل العملات المتسجّلة من غير مسح الحركات (قرار المستخدم
        2026-12-22) — العملة الأساسية الأول."""
        used = "" if holder_id is None else (
            f"WHERE c.code IN (SELECT {self.LINE_CURRENCY} FROM acc.journal_lines l "
            f"JOIN acc.journal_entries e ON e.id = l.entry_id WHERE l.{self.PARTY}_id = %(c)s) ")
        return [r["code"] for r in self._x(ex).fetch_all(
            f"SELECT c.code FROM core.currencies c {used}ORDER BY c.is_base DESC, c.code", {"c": holder_id})]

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
        if net_transfers and limit is not None:
            return self._page(scope, date_from, date_to, statuses, source_type, pattern, limit, max(0, int(offset)), ex)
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

    def _page(self, scope: Any, date_from: date, date_to: date, statuses: list[str], source_type: str | None,
              pattern: str | None, limit: int, offset: int, ex: Executor | None) -> list[dict]:
        """صفحة من كشف «كل الأطراف»: الرصيد الجاري ورقم السطر بيتحسبوا جوه أيام الصفحة بس، وبيتزوّد عليهم اللي
        قبل اليوم من ملخص الفترة. البحث بيحدّد سطور الصفحة الأول (من غير رصيد) وبعدين نفس الحساب لأيامها."""
        party = self.PARTY
        period = self._period(scope, date_from, date_to, statuses, ex)
        params = period["params"] | {"type": source_type, "q": pattern}
        only = ""
        if pattern is None:
            counts = {day: (types.get(source_type, 0) if source_type else sum(types.values()))
                      for day, types in period["days"].items()}
            total = sum(counts.values())
            days, skip = page_days({d: n for d, n in counts.items() if n}, limit, offset)
        else:
            found = self._x(ex).fetch_all(
                "SELECT l.id, e.entry_date, count(*) OVER () AS total_rows " + _LINES +
                f"LEFT JOIN acc.projects p ON p.id = l.project_id LEFT JOIN {self.TABLE} pt ON pt.id = l.{party}_id "
                + _IN_PERIOD.format(scope=self.SCOPE) +
                "AND (%(type)s::text IS NULL OR e.source_type = %(type)s) "
                "AND (coalesce(nullif(btrim(l.description), ''), e.description) ILIKE %(q)s OR e.entry_no ILIKE %(q)s "
                "     OR e.source_no ILIKE %(q)s OR p.code ILIKE %(q)s OR p.name ILIKE %(q)s "
                "     OR pt.name_ar ILIKE %(q)s OR pt.code ILIKE %(q)s) "
                "ORDER BY e.entry_date, l.entry_id, l.id LIMIT %(lim)s OFFSET %(off)s", params | {"lim": limit, "off": offset})
            total = found[0]["total_rows"] if found else 0
            days, skip = sorted({r["entry_date"] for r in found}), 0
            params["ids"] = [r["id"] for r in found]
            only = "AND mv.line_id = ANY(%(ids)s::int[]) "
        if not days:
            return []
        b, rest = _moves(True, self.SCOPE + " AND e.entry_date = ANY(%(days)s::date[])").split("), mv AS (")
        rows = self._x(ex).fetch_all(
            b + "), mv AS (SELECT b.*, sum(b.debit - b.credit) OVER w AS run, row_number() OVER w AS rn FROM b "
            "WHERE NOT (b.entry_cnt > 1 AND b.entry_net = 0) "
            "WINDOW w AS (PARTITION BY b.entry_date ORDER BY b.entry_id, b.line_id ROWS UNBOUNDED PRECEDING)), "
            "pg AS (SELECT mv.* FROM mv WHERE (%(type)s::text IS NULL OR mv.source_type = %(type)s) " + only +
            f"ORDER BY {_ORDER} LIMIT %(lim)s OFFSET %(off)s) "
            "SELECT mv.*, dt.name_ar AS doc_type_name, p.code AS project_code, p.name AS project_name, "
            f"      pt.code AS {party}_code, pt.name_ar AS {party}_name, "
            "       bk.is_bank, " + self.DETAIL_COLUMNS +
            "FROM pg mv "
            "LEFT JOIN acc.posting_doc_types dt ON dt.code = mv.source_type "
            "LEFT JOIN acc.projects p ON p.id = mv.project_id "
            f"LEFT JOIN {self.TABLE} pt ON pt.id = mv.{party}_id "
            + BANK_SIDE + f"ORDER BY {_ORDER}", params | {"days": days, "lim": limit, "off": skip})
        for row in rows:
            count, run = period["before"][row["entry_date"]]
            row["run"] += run
            row["rn"] += count
            row["total_rows"] = total
        return rows

    # ---- التفصيلي --------------------------------------------------------------------
    def detail_totals(self, scope: Any, date_from: date, date_to: date, statuses: list[str],
                      net_transfers: bool = False, ex: Executor | None = None) -> dict:
        """مجموع أعمدة التفصيلي على كل حركة الفترة (القيمة · نقدي · بنك) وعدد كل واحد."""
        totals = ("SELECT coalesce(sum(v_value), 0) AS value, coalesce(sum(v_cash), 0) AS cash, "
                  "       coalesce(sum(v_bank), 0) AS bank, count(*) FILTER (WHERE v_value <> 0) AS value_count, "
                  "       count(*) FILTER (WHERE v_cash <> 0) AS cash_count, "
                  "       count(*) FILTER (WHERE v_bank <> 0) AS bank_count FROM d")
        if net_transfers:                     # كل الأطراف: من غير رصيد جاري ولا ترتيب — جمع مباشر لسطور الفترة
            period = self._period(scope, date_from, date_to, statuses, ex)
            return self._x(ex).fetch_one(
                "WITH d AS (SELECT " + self.DETAIL_COLUMNS + " FROM (SELECT l.entry_id, l.debit, l.credit, e.source_type "
                + _PERIOD.format(scope=self.SCOPE) + ") mv " + BANK_ENTRIES + ") " + totals, period["params"])
        return self._x(ex).fetch_one(
            _moves(net_transfers, self.SCOPE)
            + ", d AS (SELECT " + self.DETAIL_COLUMNS + " FROM mv " + BANK_SIDE + ") " + totals,
            self._params(scope) | {"st": list(statuses), "f": date_from, "t": date_to})

    def invoice_items(self, invoice_ids: list[int], currency: str | None = None,
                      ex: Executor | None = None) -> list[dict]:
        """أصناف الفواتير (بالجنيه): ``doc_id`` · الصنف · الكمية · السعر · القيمة قبل الخصم · ض.ق.م · الخصم."""
        raise NotImplementedError

    def return_items(self, return_ids: list[int], currency: str | None = None,
                     ex: Executor | None = None) -> list[dict]:
        """أصناف المرتجعات (بالجنيه): القيمة قبل الضريبة · ض.ق.م."""
        raise NotImplementedError
