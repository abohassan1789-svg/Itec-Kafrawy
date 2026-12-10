"""SQL تقريري «🏭 كشف حساب مورد إجمالي» و«🏭 كشف حساب مورد تفصيلي» (المرحلة 12) — قراية بس.

نفس كود كشف العميل (:mod:`app.repositories.party_statement_repository`) بالعكس:
* السطور = ``l.supplier_id`` (حساب الموردين — طبيعته **دائن**: ``SIGN = -1``) · بيانات المورد من
  ``party.suppliers`` (والمجموعة ``party.supplier_groups``).
* التفصيلي: فاتورة الشراء ← القيمة (أصنافها + ض.ق.م + خصم) · مردود الشراء ← سداد نقدي (بأصنافه) · الشيكات
  الصادرة (والمظهَّرة للمورد من شيكات العملاء) ← سداد بشيك / بنك (الملغي بالسالب) · سند الصرف / صرف فاتورة الشراء
  النقدية / قبض مرتجع الشراء ← بنك لو القيد فيه حساب بنكي، وإلا نقدي · القيد اليدوي: الدائن ← القيمة · المدين ←
  سداد نقدي (الخصم المكتسب).
* الشيكات الصادرة اللي لسه ماتصرفتش (``direction='out'`` و``status='issued'``) للعلم.
"""

from __future__ import annotations

from typing import Any

from app.database.db import Executor
from app.repositories.party_statement_repository import PartyStatementRepository

CASH_DOCS = ("supplier_payment", "purchase_payment", "purchase_refund")


class SupplierStatementRepository(PartyStatementRepository):
    PARTY = "supplier"
    TABLE = "party.suppliers"
    SIGN = -1
    VALUE_DOC = "purchase_invoice"
    RETURN_DOC = "purchase_return"
    CHEQUE_DOCS = ("cheque_out", "cheque_in")
    CASH_DOCS = CASH_DOCS
    CHEQUE_DIRECTION = "out"
    CHEQUE_STATUSES = ("issued",)
    PROJECT_OWNER = None

    # ---- الاختيارات ------------------------------------------------------------------
    def suppliers(self, ex: Executor | None = None) -> list[dict]:
        return self.holders(ex)

    def supplier(self, supplier_id: int, ex: Executor | None = None) -> dict | None:
        return self.holder(supplier_id, ex)

    # ---- أصناف التفصيلي -------------------------------------------------------------
    def invoice_items(self, invoice_ids: list[int], currency: str | None = None,
                      ex: Executor | None = None) -> list[dict]:
        """أصناف فواتير الشراء (بالجنيه): القيمة قبل الخصم (الكمية × السعر) · ض.ق.م · الخصم (خصم السطر + نصيبه من
        خصم الفاتورة) — القيمة − الخصم = صافي السطر بالجنيه بالظبط."""
        if not invoice_ids:
            return []
        return self._x(ex).fetch_all(
            "SELECT s.invoice_id AS doc_id, s.line_no, i.name AS item_name, u.name_ar AS unit_name, s.qty, "
            "       round(s.unit_price * s.fx_rate, 2) AS price, round(s.gross_amount * s.fx_rate, 2) AS value, "
            "       s.vat_base AS vat, round(s.gross_amount * s.fx_rate, 2) - s.net_base AS discount, s.currency_code "
            "FROM purch.purchase_invoice_lines s JOIN inv.items i ON i.id = s.item_id "
            "LEFT JOIN inv.units u ON u.id = s.unit_id "
            "WHERE s.invoice_id = ANY(%s) AND (%s::text IS NULL OR s.currency_code = %s) "
            "ORDER BY s.invoice_id, s.line_no", [list(invoice_ids), currency, currency])

    def return_items(self, return_ids: list[int], currency: str | None = None,
                     ex: Executor | None = None) -> list[dict[str, Any]]:
        """أصناف مرتجعات المشتريات (بالجنيه): القيمة قبل الضريبة · ض.ق.م."""
        if not return_ids:
            return []
        return self._x(ex).fetch_all(
            "SELECT s.return_id AS doc_id, s.line_no, i.name AS item_name, u.name_ar AS unit_name, s.qty, "
            "       round(s.unit_price * s.fx_rate, 2) AS price, s.net_base AS value, s.vat_base AS vat, "
            "       0::numeric AS discount, s.currency_code "
            "FROM purch.purchase_return_lines s JOIN inv.items i ON i.id = s.item_id "
            "LEFT JOIN inv.units u ON u.id = s.unit_id "
            "WHERE s.return_id = ANY(%s) AND (%s::text IS NULL OR s.currency_code = %s) "
            "ORDER BY s.return_id, s.line_no", [list(return_ids), currency, currency])
