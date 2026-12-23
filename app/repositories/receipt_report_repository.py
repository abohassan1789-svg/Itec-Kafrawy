"""SQL تقرير «💰 تقرير سندات القبض» (المرحلة 12 — زي «💸 تقرير سندات الصرف» بالظبط) — قراية بس.

* مفيش جداول للتقرير: سطر لكل «سند قبض» (``cash.customer_receipts``) ومعاه من توزيعه على فواتير البيع
  (``cash.receipt_allocations``): أرقام الفواتير · الموزّع بالجنيه بسعر الفاتورة.
* المبالغ **بالجنيه**: ``amount_base`` (= المبلغ بعملة السند × سعره — اللي دخل الخزنة / البنك) · **الدفعة المقدمة** =
  اللي مااتوزّعش × سعر السند · **فرق العملة** = المبلغ بالجنيه − الموزّع بسعر الفواتير − الدفعة المقدمة (زي القيد).
  **الإشارة في سند القبض عكس سند الصرف:** القيد = مدين الخزنة بالمبلغ بالجنيه · دائن العميل بالتوزيع بسعر الفواتير
  + الباقي بسعر السند ← **الموجب = مكسب** (استلمنا جنيه أكتر ← «فروق عملة دائنة») و**السالب = خسارة** («فروق عملة
  مدينة») — في سند الصرف الموجب كان خسارة (دفعنا جنيه أكتر).
* «قبض في» = خزنة (``cash.treasuries``) أو حساب بنكي (``cash.bank_accounts`` — اسمه = اسم حسابه في الدليل).
* **الفلاتر** (``params``): الفترة · الحالة (``st``) · العميل · نوع المصدر (``kind``: treasury / bank) · الخزنة
  (``tre``) أو الحساب البنكي (``bnk``) · العملة · أمر التوريد · ``adv`` = اللي فيها دفعة مقدمة · البحث (رقم السند /
  العميل / البيان / رقم الدفتر / أرقام الفواتير).
* ``lines`` بصفحات: سندات الصفحة بتتحدّد الأول من جدول السندات وبعدين تفاصيلها هي بس (الفواتير والأسماء) ·
  ``summary`` = إجماليات كل مصدر على كل السندات (ومنها عدد السندات كلها) من غير تفاصيل — البحث بيجهّز كل السندات مرة واحدة للإجماليات والصفحة.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db

_SELECT = """
    SELECT v.id, v.voucher_no, v.draft_no, v.status, v.voucher_date, v.customer_id, s.code AS customer_code,
           s.name_ar AS customer_name, v.source_kind, v.treasury_id, v.bank_account_id,
           coalesce(t.name_ar, ba.name_ar) AS source_name, coalesce(t.code, b.code) AS source_code,
           v.amount, v.currency_code, v.fx_rate, v.amount_base AS amount_bs, v.description, v.paper_no,
           v.project_id, p.code AS project_code, p.name AS project_name,
           coalesce(al.invoices, '') AS invoices, coalesce(al.alloc_base, 0) AS alloc_base,
           round((v.amount - coalesce(al.alloc_fc, 0)) * v.fx_rate, 2) AS advance
      FROM cash.customer_receipts v
      JOIN party.customers s ON s.id = v.customer_id
      LEFT JOIN cash.treasuries t ON t.id = v.treasury_id
      LEFT JOIN cash.bank_accounts b ON b.id = v.bank_account_id
      LEFT JOIN acc.accounts ba ON ba.id = b.account_id
      LEFT JOIN acc.projects p ON p.id = v.project_id
      LEFT JOIN LATERAL (
            SELECT string_agg(coalesce(pi.invoice_no, 'مسودة ' || pi.draft_no), ' · '
                              ORDER BY pi.invoice_date, pi.id) AS invoices,
                   sum(a.amount) AS alloc_fc, sum(a.amount_base) AS alloc_base
              FROM cash.receipt_allocations a
              JOIN sales.sales_invoices pi ON pi.id = a.sales_invoice_id
             WHERE a.customer_receipt_id = v.id) al ON true
"""

_WHERE = """v.voucher_date BETWEEN %(f)s AND %(t)s AND v.status = ANY(%(st)s)
       AND (%(cus)s::int IS NULL OR v.customer_id = %(cus)s)
       AND (%(kind)s::text IS NULL OR v.source_kind = %(kind)s)
       AND (%(tre)s::int IS NULL OR v.treasury_id = %(tre)s)
       AND (%(bnk)s::int IS NULL OR v.bank_account_id = %(bnk)s)
       AND (%(cur)s::text IS NULL OR v.currency_code = %(cur)s)
       AND (%(prj)s::int IS NULL OR v.project_id = %(prj)s)
"""

_VOUCHERS = f"{_SELECT} WHERE {_WHERE}"

# الدفعة المقدمة من غير باقي تفاصيل السند (الفلتر والإجماليات مش محتاجين أسماء ولا أرقام فواتير).
_ADVANCE = (f"round((v.amount - coalesce((SELECT sum(a.amount) FROM cash.receipt_allocations a "
            f"WHERE a.customer_receipt_id = v.id), 0)) * v.fx_rate, 2)")

_FILTERED = f"""
    SELECT x.*, x.amount_bs - x.alloc_base - x.advance AS fx_diff
      FROM ({_VOUCHERS}) x
     WHERE (NOT %(adv)s OR x.advance > 0)
       AND (%(q)s = '' OR concat_ws(' ', x.voucher_no, 'مسودة ' || x.draft_no, x.customer_name, x.description,
                                    x.paper_no, x.invoices) ILIKE '%%' || %(q)s || '%%')
"""


class ReceiptReportRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات --------------------------------------------------------------
    def customers(self, ex: Executor | None = None, customer_id: int | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM party.customers "
            "WHERE %(id)s::int IS NULL OR id = %(id)s ORDER BY is_system DESC, length(code), code", {"id": customer_id})

    def treasuries(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM cash.treasuries ORDER BY seq")

    def bank_accounts(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT b.id, b.code, a.name_ar AS name, b.currency_code, b.is_active "
            "FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id "
            "JOIN cash.banks bk ON bk.id = b.bank_id ORDER BY bk.seq, b.seq")

    def currencies(self, ex: Executor | None = None) -> list[dict]:
        """كل العملات المتسجّلة من غير مسح السندات (زي كشوف الأطراف) — الأساسية الأول."""
        return self._x(ex).fetch_all("SELECT code FROM core.currencies ORDER BY is_base DESC, code")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    _memo: tuple[Any, Any, list[dict]] | None = None

    def _matches(self, params: dict[str, Any], ex: Executor | None) -> list[dict]:
        """البحث: اللي طابق بالترتيب (الرقم والمصدر والمبالغ بس) — مرة واحدة للإجماليات والصفحة في نفس الـ transaction."""
        key = repr(sorted(params.items()))
        if ex is not None and self._memo and self._memo[0] is ex and self._memo[1] == key:
            return self._memo[2]
        rows = self._x(ex).fetch_all(
            f"SELECT y.id, y.source_kind, y.amount_bs AS amount, y.advance, y.fx_diff "
            f"FROM ({_FILTERED}) y ORDER BY y.voucher_date, y.id", params)
        if ex is not None:
            self._memo = (ex, key, rows)
        return rows

    def _found(self, params: dict[str, Any], ex: Executor | None) -> list[dict]:
        kinds: dict[str, dict] = {}
        for row in self._matches(params, ex):
            kind = kinds.setdefault(row["source_kind"], {"source_kind": row["source_kind"], "docs": 0,
                                                             "amount": 0, "advance": 0, "fx_diff": 0})
            kind["docs"] += 1
            for column in ("amount", "advance", "fx_diff"):
                kind[column] += row[column]
        return list(kinds.values())

    # ---- التقرير -----------------------------------------------------------------
    def _where(self, params: dict[str, Any]) -> str:
        """شروط الإجماليات (لوحة المؤشرات بتزوّد عليها أوامر المهندس)."""
        return _WHERE

    def summary(self, params: dict[str, Any], ex: Executor | None = None) -> list[dict]:
        """لكل مصدر (treasury / bank): عدد السندات + المبلغ بالجنيه والدفعات المقدمة وفرق العملة."""
        x = self._x(ex)
        if params["q"]:                       # البحث بيدوّر في أرقام الفواتير كمان ← لازم تفاصيل كل سند
            return self._found(params, ex)
        where = self._where(params)
        # السندات اللي مالهاش توزيع: جمع مباشر من جدول السندات (بيتوزّع على الأنوية) ·
        # اللي ليها توزيع: مجموع توزيع كل سند الأول.
        free = x.fetch_all(
            f"SELECT v.source_kind, count(*) AS docs, coalesce(sum(v.amount_base), 0) AS amount, "
            f"       coalesce(sum(round(v.amount * v.fx_rate, 2)), 0) AS advance, 0::numeric AS alloc_base "
            f"  FROM cash.customer_receipts v WHERE {where} "
            f"   AND NOT EXISTS (SELECT 1 FROM cash.receipt_allocations a WHERE a.customer_receipt_id = v.id) "
            f"   AND (NOT %(adv)s OR round(v.amount * v.fx_rate, 2) > 0) GROUP BY v.source_kind", params)
        used = x.fetch_all(
            f"SELECT y.source_kind, count(*) AS docs, coalesce(sum(y.amount_base), 0) AS amount, "
            f"       coalesce(sum(y.advance), 0) AS advance, coalesce(sum(y.alloc_base), 0) AS alloc_base "
            f"  FROM (SELECT v.id, v.source_kind, v.amount_base, sum(a.amount_base) AS alloc_base, "
            f"               round((v.amount - sum(a.amount)) * v.fx_rate, 2) AS advance "
            f"          FROM cash.customer_receipts v JOIN cash.receipt_allocations a ON a.customer_receipt_id = v.id "
            f"         WHERE {where} GROUP BY v.id) y "
            f" WHERE (NOT %(adv)s OR y.advance > 0) GROUP BY y.source_kind", params)
        kinds: dict[str, dict] = {}
        for row in free + used:
            kind = kinds.setdefault(row["source_kind"], {"source_kind": row["source_kind"], "docs": 0, "amount": 0,
                                                         "advance": 0, "alloc_base": 0})
            for column in ("docs", "amount", "advance", "alloc_base"):
                kind[column] += row[column]
        return [{"source_kind": k["source_kind"], "docs": k["docs"], "amount": k["amount"], "advance": k["advance"],
                 "fx_diff": k["amount"] - k["alloc_base"] - k["advance"]} for k in kinds.values()]

    def lines(self, params: dict[str, Any], limit: int | None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """السندات بالترتيب (التاريخ ← السند) — صفحة واحدة (عدد السندات كلها من ``summary``)."""
        x = self._x(ex)
        if not limit and not params["q"]:     # «كله» للطباعة والإكسل
            return x.fetch_all(f"SELECT y.* FROM ({_FILTERED}) y ORDER BY y.voucher_date, y.id", params)
        if params["q"]:                       # البحث: اللي طابق اتحدّد مرة (``_matches``) ← صفحته
            ids = [r["id"] for r in self._matches(params, ex)][offset:offset + limit if limit else None]
        else:                                 # سندات الصفحة الأول (من جدول السندات بس) وبعدين تفاصيلها هي بس
            ids = [r["id"] for r in x.fetch_all(
                f"SELECT v.id FROM cash.customer_receipts v WHERE {_WHERE} AND (NOT %(adv)s OR {_ADVANCE} > 0) "
                f"ORDER BY v.voucher_date, v.id LIMIT %(lim)s OFFSET %(off)s", params | {"lim": limit, "off": offset})]
        return self.rows(ids, ex)

    def ids(self, params: dict[str, Any], ex: Executor | None = None) -> list[int]:
        """أرقام كل السندات بشروط الإجماليات، الأحدث الأول (تفاصيل كارت لوحة المؤشرات بتاخد صفحاتها منها)."""
        return self._x(ex).fetch_value(
            f"SELECT array_agg(v.id ORDER BY v.voucher_date DESC, v.id DESC) FROM cash.customer_receipts v "
            f"WHERE {self._where(params)}", params) or []

    def rows(self, ids: list[int], ex: Executor | None = None) -> list[dict]:
        """تفاصيل السندات دي بترتيب التقرير (التاريخ ثم الرقم)."""
        if not ids:
            return []
        return self._x(ex).fetch_all(
            f"SELECT x.*, x.amount_bs - x.alloc_base - x.advance AS fx_diff "
            f"FROM ({_SELECT} WHERE v.id = ANY(%(ids)s::int[])) x ORDER BY x.voucher_date, x.id", {"ids": ids})
