"""SQL تقرير «🧾 تقرير المشتريات والمرتجعات» (المرحلة 12 — النموذج 1 «سطر لكل صنف») — قراية بس.

* مفيش جداول للتقرير: سطور فواتير الشراء (``purch.purchase_invoice_lines``) + سطور مرتجعاتها
  (``purch.purchase_return_lines``) — كل نوع في ``KINDS`` والاستعلام بيبنيه
  :mod:`app.repositories.document_lines_report` · **المرتجع بالسالب** (الكمية والمبالغ) فالصافي = المشتريات − المرتجعات.
* المبالغ **بالجنيه** من أعمدة ``*_base`` (السعر والخصم = بعملة السطر × سعره) · والعملة الأجنبية للعلم
  (``total_amount`` بعملة السطر + ``currency_code`` + ``fx_rate``).
* **الفلاتر** (``params``): الفترة · الحالة (``st``: المرحّل بس أو + المسودات) · المورد (``party``) · الصنف · فئات الصنف
  (``cats`` — الفئة وكل اللي تحتها، بيحسبها الـ Service) · المخزن (مخزن السطر) · أمر التوريد · النوع
  (``kind``: purchase / return) · فاتورة / بيان · نقدي / آجل · ``noe`` = فواتير الشراء (مش البيان ولا المرتجع)
  اللي مالهاش رقم إلكتروني · البحث (رقم المستند / المورد / رقم المورد / الصنف / الرقم الإلكتروني).
* ``totals`` = إجماليات كل نوع على كل السطور وعدد سطور كل يوم · ``lines`` = سطور صفحة واحدة.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date

from app.database.db import Executor
from app.repositories.document_lines_report import DocumentKind, DocumentLinesRepository

KINDS = (
    DocumentKind(
        "purchase", "purch.purchase_invoices", "purch.purchase_invoice_lines", "invoice_id", "invoice_date",
        "invoice_no", ref="supplier_invoice_no", e_invoice="h.e_invoice_no",
        discount="round((l.line_discount + l.header_discount) * l.fx_rate, 2)",
        where="(%(kind)s::text IS NULL OR %(kind)s = 'purchase') "
              "AND (NOT %(noe)s OR (h.stock_kind = 'invoice' AND coalesce(btrim(h.e_invoice_no), '') = ''))"),
    DocumentKind(
        "return", "purch.purchase_returns", "purch.purchase_return_lines", "return_id", "return_date", "return_no",
        ref="supplier_note_no", discount="0::numeric", sign="-",
        reason="(SELECT rr.name_ar FROM purch.return_reasons rr WHERE rr.id = h.reason_id)",
        source="(SELECT src.invoice_no FROM purch.purchase_invoice_lines sl JOIN purch.purchase_invoices src "
               "ON src.id = sl.invoice_id WHERE sl.id = l.source_line_id)",
        where="(%(kind)s::text IS NULL OR %(kind)s = 'return') AND NOT %(noe)s"),
)


class PurchaseReportRepository(DocumentLinesRepository):
    KINDS = KINDS
    PARTY, PARTY_TABLE = "supplier", "party.suppliers"

    # ---- الاختيارات --------------------------------------------------------------
    def suppliers(self, ex: Executor | None = None, supplier_id: int | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM party.suppliers "
            "WHERE %(id)s::int IS NULL OR id = %(id)s ORDER BY seq", {"id": supplier_id})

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
            "SELECT id, code, name_ar AS name, is_active FROM inv.warehouses ORDER BY code")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])
