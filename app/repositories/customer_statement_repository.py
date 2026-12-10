"""SQL تقريري «👤 كشف حساب عميل إجمالي» و«👤 كشف حساب عميل تفصيلي» (المرحلة 12) — قراية بس.

الكود مشترك مع «🏭 كشف حساب مورد» في :mod:`app.repositories.party_statement_repository` — هنا العميل:
* السطور = ``l.customer_id`` (حساب العملاء — طبيعته **مدين**) · بيانات العميل من ``party.customers``.
* التفصيلي: فاتورة البيع ← القيمة · مردود البيع ← تحصيل نقدي · شيكات العملاء ← تحصيل بشيك / بنك (الراجع بالسالب) ·
  سند القبض / قبض الفاتورة النقدية / صرف المرتجع / سند صرف العملاء ← بنك لو القيد فيه حساب بنكي، وإلا نقدي ·
  القيد اليدوي: المدين ← القيمة · الدائن ← تحصيل نقدي (الخصم المسموح به).
* الشيكات اللي لسه في الحافظة / تحت التحصيل للعلم · أمر التوريد بتاع العميل (``acc.projects.customer_id``).
"""

from __future__ import annotations

from typing import Any

from app.database.db import Executor
from app.repositories.party_statement_repository import PartyStatementRepository

CASH_DOCS = ("customer_receipt", "sales_receipt", "sales_refund", "customer_payment")


class CustomerStatementRepository(PartyStatementRepository):
    PARTY = "customer"
    TABLE = "party.customers"
    SIGN = 1
    VALUE_DOC = "sales_invoice"
    RETURN_DOC = "sales_return"
    CHEQUE_DOCS = ("cheque_in",)
    CASH_DOCS = CASH_DOCS
    CHEQUE_DIRECTION = "in"
    CHEQUE_STATUSES = ("portfolio", "under_collection")
    PROJECT_OWNER = "customer_id"

    # ---- الاختيارات ------------------------------------------------------------------
    def customers(self, ex: Executor | None = None) -> list[dict]:
        return self.holders(ex)

    def customer(self, customer_id: int, ex: Executor | None = None) -> dict | None:
        return self.holder(customer_id, ex)

    # ---- أصناف التفصيلي -------------------------------------------------------------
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
                     ex: Executor | None = None) -> list[dict[str, Any]]:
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
