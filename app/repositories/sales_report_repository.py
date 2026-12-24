"""SQL تقرير «📊 تقرير المبيعات والمرتجعات والصرف الوهمي» (المرحلة 12 — نفس تصميم «🧾 تقرير المشتريات») — قراية بس.

* مفيش جداول للتقرير: سطور فواتير البيع (``sales.sales_invoice_lines``) + سطور مرتجعاتها
  (``sales.sales_return_lines``) + سطور الصرف الوهمي (``sales.fake_dispatch_lines``) — كل نوع في ``KINDS`` والاستعلام
  بيبنيه :mod:`app.repositories.document_lines_report` · **المرتجع بالسالب** (الكمية والمبالغ والتكلفة) فالصافي = المبيعات − المرتجعات.
* **الصرف الوهمي** (قرار المستخدم 2026-12-11): ``bucket`` بيحدد هو داخل في الإجمالي ولا لأ —
  ``sale`` = الفاتورة + الإذن **المأثّر على الحسابات** (عليه قيد مبيعات وعلى رصيد العميل) · ``return`` = المرتجع ·
  ``fake`` = الإذن اللي **من غير تأثير** (كمية بس — بيظهر بـ ``fake`` = ☑ «الصرف الوهمي» أو النوع «صرف وهمي»
  ومابيدخلش في الصافي).
* المبالغ **بالجنيه** من أعمدة ``*_base`` (السعر = بعملة السطر × سعره · الخصم = ``discount_base``) · والعملة الأجنبية
  للعلم (``total_amount`` بعملة السطر + ``currency_code`` + ``fx_rate``).
* **التكلفة** (``line_cost``) = اللي اتقيّد في «تكلفة المبيعات» (``booked_value`` من دفتر المخزون لنفس السطر — زي
  قيد الفاتورة والمرتجع) · الخدمي = صفر · الصرف الوهمي والمسودة (مالهاش حركة) = ``NULL`` ومابتدخلش في الربح.
* **الفلاتر** (``params``): الفترة · الحالة (``st``) · العميل (``party``) · الصنف · فئات الصنف (``cats``) · المخزن (مخزن السطر) ·
  أمر التوريد · النوع (``kind``: sale / return / fake) · فاتورة / بيان · نقدي / آجل · ``noe`` = فواتير البيع (مش
  البيان ولا المرتجع ولا الوهمي) اللي مالهاش رقم إلكتروني · البحث.
* ``totals`` = إجماليات كل ``bucket`` على كل السطور وعدد سطور كل يوم · ``lines`` = سطور صفحة واحدة.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date

from app.database.db import Executor
from app.repositories.document_lines_report import DocumentKind, DocumentLinesRepository

KINDS = (
    DocumentKind(
        "sale", "sales.sales_invoices", "sales.sales_invoice_lines", "invoice_id", "invoice_date", "invoice_no",
        ref="customer_ref", discount="l.discount_base", e_invoice="h.e_invoice_no", movement="sales_invoice",
        goods_kind="l.stock_kind",
        where="(%(kind)s::text IS NULL OR %(kind)s = 'sale') "
              "AND (NOT %(noe)s OR (h.stock_kind = 'invoice' AND coalesce(btrim(h.e_invoice_no), '') = ''))"),
    DocumentKind(
        "fake", "sales.fake_dispatches", "sales.fake_dispatch_lines", "dispatch_id", "dispatch_date", "dispatch_no",
        ref="customer_ref", discount="l.discount_base",
        bucket="CASE WHEN h.affects_accounts THEN 'sale' ELSE 'fake' END",
        source="(SELECT coalesce(ci.invoice_no, 'مسودة ' || ci.draft_no) FROM sales.sales_invoices ci "
               "WHERE ci.id = h.converted_invoice_id)",
        where="(CASE WHEN %(kind)s::text IS NULL THEN h.affects_accounts OR %(fake)s "
              "WHEN %(kind)s = 'sale' THEN h.affects_accounts ELSE %(kind)s = 'fake' END) AND NOT %(noe)s"),
    DocumentKind(
        "return", "sales.sales_returns", "sales.sales_return_lines", "return_id", "return_date", "return_no",
        ref="customer_ref", discount="0::numeric", sign="-", movement="sales_return",
        goods_kind="l.stock_kind",
        reason="(SELECT rr.name_ar FROM sales.return_reasons rr WHERE rr.id = h.reason_id)",
        source="(SELECT src.invoice_no FROM sales.sales_invoice_lines sl JOIN sales.sales_invoices src "
               "ON src.id = sl.invoice_id WHERE sl.id = l.source_line_id)",
        where="(%(kind)s::text IS NULL OR %(kind)s = 'return') AND NOT %(noe)s"),
)


class SalesReportRepository(DocumentLinesRepository):
    KINDS = KINDS
    PARTY, PARTY_TABLE, PARTY_SEARCH = "customer", "party.customers", ("name_ar", "code")

    # ---- الاختيارات --------------------------------------------------------------
    def customers(self, ex: Executor | None = None, customer_id: int | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM party.customers "
            "WHERE %(id)s::int IS NULL OR id = %(id)s ORDER BY is_system DESC, length(code), code", {"id": customer_id})

    def items(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT i.id, i.code, i.name, i.is_service, i.is_active, i.category_id, u.name_ar AS unit_name "
            "FROM inv.items i JOIN inv.units u ON u.id = i.unit_id ORDER BY i.seq")

    def categories(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, coalesce(name_ar, name) AS name, parent_id, is_active FROM inv.item_categories "
            "ORDER BY code")

    def warehouses(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, is_active, is_virtual FROM inv.warehouses ORDER BY code")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])
