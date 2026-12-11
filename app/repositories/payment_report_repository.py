"""SQL تقرير «💸 تقرير سندات الصرف» (المرحلة 12 — النموذج 1 «سطر لكل سند») — قراية بس.

* مفيش جداول للتقرير: سطر لكل «سند صرف» (``cash.supplier_payments``) ومعاه من توزيعه على فواتير الشراء
  (``cash.voucher_allocations``): أرقام الفواتير · الموزّع بالجنيه بسعر الفاتورة.
* المبالغ **بالجنيه**: ``amount_base`` (= المبلغ بعملة السند × سعره — اللي خرج من الخزنة / البنك) · **الدفعة المقدمة** =
  اللي مااتوزّعش × سعر السند · **فرق العملة** = المبلغ بالجنيه − الموزّع بسعر الفواتير − الدفعة المقدمة (زي القيد).
* «صرف من» = خزنة (``cash.treasuries``) أو حساب بنكي (``cash.bank_accounts`` — اسمه = اسم حسابه في الدليل).
* **الفلاتر** (``params``): الفترة · الحالة (``st``) · المورد · نوع المصدر (``kind``: treasury / bank) · الخزنة
  (``tre``) أو الحساب البنكي (``bnk``) · العملة · أمر التوريد · ``adv`` = اللي فيها دفعة مقدمة · البحث (رقم السند /
  المورد / البيان / رقم الدفتر / أرقام الفواتير).
* ``lines`` بصفحات (``LIMIT/OFFSET``) ومعاها ``total_rows`` · ``summary`` = إجماليات كل مصدر على كل السندات.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db

_VOUCHERS = """
    SELECT v.id, v.voucher_no, v.draft_no, v.status, v.voucher_date, v.supplier_id, s.code AS supplier_code,
           s.name_ar AS supplier_name, v.source_kind, v.treasury_id, v.bank_account_id,
           coalesce(t.name_ar, ba.name_ar) AS source_name, coalesce(t.code, b.code) AS source_code,
           v.amount, v.currency_code, v.fx_rate, v.amount_base AS amount_bs, v.description, v.paper_no,
           v.project_id, p.code AS project_code, p.name AS project_name,
           coalesce(al.invoices, '') AS invoices, coalesce(al.alloc_base, 0) AS alloc_base,
           round((v.amount - coalesce(al.alloc_fc, 0)) * v.fx_rate, 2) AS advance
      FROM cash.supplier_payments v
      JOIN party.suppliers s ON s.id = v.supplier_id
      LEFT JOIN cash.treasuries t ON t.id = v.treasury_id
      LEFT JOIN cash.bank_accounts b ON b.id = v.bank_account_id
      LEFT JOIN acc.accounts ba ON ba.id = b.account_id
      LEFT JOIN acc.projects p ON p.id = v.project_id
      LEFT JOIN LATERAL (
            SELECT string_agg(coalesce(pi.invoice_no, 'مسودة ' || pi.draft_no), ' · '
                              ORDER BY pi.invoice_date, pi.id) AS invoices,
                   sum(a.amount) AS alloc_fc, sum(a.amount_base) AS alloc_base
              FROM cash.voucher_allocations a
              JOIN purch.purchase_invoices pi ON pi.id = a.purchase_invoice_id
             WHERE a.supplier_payment_id = v.id) al ON true
     WHERE v.voucher_date BETWEEN %(f)s AND %(t)s AND v.status = ANY(%(st)s)
       AND (%(sup)s::int IS NULL OR v.supplier_id = %(sup)s)
       AND (%(kind)s::text IS NULL OR v.source_kind = %(kind)s)
       AND (%(tre)s::int IS NULL OR v.treasury_id = %(tre)s)
       AND (%(bnk)s::int IS NULL OR v.bank_account_id = %(bnk)s)
       AND (%(cur)s::text IS NULL OR v.currency_code = %(cur)s)
       AND (%(prj)s::int IS NULL OR v.project_id = %(prj)s)
"""

_FILTERED = f"""
    SELECT x.*, x.amount_bs - x.alloc_base - x.advance AS fx_diff
      FROM ({_VOUCHERS}) x
     WHERE (NOT %(adv)s OR x.advance > 0)
       AND (%(q)s = '' OR concat_ws(' ', x.voucher_no, 'مسودة ' || x.draft_no, x.supplier_name, x.description,
                                    x.paper_no, x.invoices) ILIKE '%%' || %(q)s || '%%')
"""


class PaymentReportRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات --------------------------------------------------------------
    def suppliers(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM party.suppliers ORDER BY seq")

    def treasuries(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM cash.treasuries ORDER BY seq")

    def bank_accounts(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT b.id, b.code, a.name_ar AS name, b.currency_code, b.is_active "
            "FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id "
            "JOIN cash.banks bk ON bk.id = b.bank_id ORDER BY bk.seq, b.seq")

    def currencies(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT DISTINCT currency_code AS code FROM cash.supplier_payments ORDER BY 1")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- التقرير -----------------------------------------------------------------
    def summary(self, params: dict[str, Any], ex: Executor | None = None) -> list[dict]:
        """لكل مصدر (treasury / bank): عدد السندات + المبلغ بالجنيه والدفعات المقدمة وفرق العملة."""
        return self._x(ex).fetch_all(
            f"SELECT source_kind, count(*) AS docs, coalesce(sum(amount_bs), 0) AS amount, "
            f"       coalesce(sum(advance), 0) AS advance, coalesce(sum(fx_diff), 0) AS fx_diff "
            f"  FROM ({_FILTERED}) y GROUP BY source_kind", params)

    def lines(self, params: dict[str, Any], limit: int | None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """السندات بالترتيب (التاريخ ← السند) — صفحة واحدة."""
        page = " LIMIT %(lim)s OFFSET %(off)s" if limit else ""
        return self._x(ex).fetch_all(
            f"SELECT y.*, count(*) OVER () AS total_rows FROM ({_FILTERED}) y "
            f"ORDER BY y.voucher_date, y.id{page}",
            params | {"lim": limit, "off": offset})
