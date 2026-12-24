"""شاشة «مرتجع المبيعات» — المرحلة 8. قرار المستخدم 2026-11-28: «هي هي نفس التصميم ونفس كل حاجة زي مرتجع المشتريات — بس
دي تبع العميل». الشكل والمشترك كله في ``ReturnScreen``؛ وهنا الفرق:

* **البضاعة داخلة**: المربوط بفاتورة بيرجع بنوع وسعر تكلفة سطر البيع · الحر بيتختار من كل أسعار الصنف ومنها اللي رصيده
  صفر، ومفيش منع برصيد. الرصيد في اللوحة = رصيد المخزن + باقي سطور المرتجع نفسه.
* سعر الحر = آخر سعر للعميل أو سعر البيع · «عميل نقدي» مرتجعه نقدي بس · والأمر بيملى عميله.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from PySide6.QtWidgets import QLineEdit, QWidget

from app.printing.returns import sales_return_pdf
from app.services.return_print_service import SalesReturnPrintService
from app.services.sales_return_service import SalesReturnService
from app.ui.common.party_edit import drop_other_order, fill_order_customer
from app.ui.common.return_screen import C_COST, C_KIND, C_NAME, C_PRICE, C_SRC, C_TOTAL, FREE, HEADERS, ReturnScreen
from app.ui.dialogs.return_dialogs import InvoicePickerDialog, ReturnParty

CUSTOMER = ReturnParty(
    key="customer", one="عميل", name="العميل", plural="العملاء", note_key="customer_ref", note_label="رقم مرجع العميل",
    invoice_ref_key="customer_ref", invoice_ref_label="رقم أمر العميل", invoices="فواتير المبيعات",
    returns="مرتجعات المبيعات", moved="بيع")


class SalesReturnsScreen(ReturnScreen):
    PARTY = CUSTOMER
    SERVICE = SalesReturnService
    PRINT_TARGET = "sales_returns"
    PRINT_SERVICE = SalesReturnPrintService
    PRINT_RENDER = staticmethod(sales_return_pdf)

    MODULE = "sales"
    TARGET = "sales_returns"
    TITLE = "مرتجع المبيعات"
    COLUMNS = CUSTOMER.columns

    GOODS_IN = True
    PICK_ITEM_NOTE = "اختر الصنف لتظهر أسعار تكلفته."
    NO_COSTS_NOTE = "لا يوجد سعر تكلفة سابق لهذا الصنف — سجّل شراءه أو رصيده الافتتاحي أولًا."
    NO_COSTS_HINT = ""
    PICK_COST_TEXT = "اختر سعر التكلفة الذي تعود به البضاعة"
    BALANCE_TIP = "رصيد سعر التكلفة المختار في المخزن مع باقي سطور هذا المرتجع"

    DOC_NAME = "مرتجع مبيعات"
    NUMBER_SAMPLE = "SRT-2026-0001"
    SUBTITLE = "رجوع بضاعة من العميل — تعود إلى المخزن بسعر تكلفتها، ويُنشأ القيد تلقائيًا"
    NOTE_HINT = "رقم المرتجع / الإشعار عند العميل — اختياري"
    PAY_TEXTS = ("آجل (يقل رصيد العميل)", "نقدي (رُدّ المبلغ إلى العميل)")
    SOURCE_LABEL = "صُرف المبلغ من"
    SOURCE_TIP = "«نقدي» = قيد صرف مستقل من الخزينة أو البنك يُرحَّل مع المرتجع"
    VAT_LABEL = "قيمة الضريبة (عكس المخرجات)"
    POST_TIP = "تعود البضاعة إلى المخزن ويُنشأ القيد"
    POSTED_TEXT = "✔ مرحّل — عادت البضاعة إلى المخزن وأُنشئ القيد"
    POST_QUESTION = "هل تريد ترحيل المرتجع؟ ستعود البضاعة إلى المخزن ويُنشأ القيد"
    UNPOST_QUESTION = "هل تريد إلغاء ترحيل المرتجع؟ ستخرج البضاعة من المخزن ويُحذف القيد"

    @property
    def customer_edit(self):  # noqa: ANN201
        return self.party_edit

    def _more_pay_fields(self) -> list[QWidget]:
        self.tax_no_edit = QLineEdit()
        self.tax_no_edit.setReadOnly(True)
        return [self._field("الرقم الضريبي للعميل", self.tax_no_edit)]

    def _cost_rows(self, place: tuple[int, int, str]) -> list[dict[str, Any]]:
        return self.service.cost_choices(*place)

    def _free_price(self, item_id: int) -> tuple[Decimal | None, str]:
        info = self.service.item_prices(item_id, self.party_edit.currentData())
        return (info["last_price"], "آخر سعر للعميل") if info["last_price"] else (info["sale_price"], "سعر البيع")

    def _orders(self, project_id: int | None = None) -> list[dict[str, Any]]:
        return self.service.orders(project_id, self.party_edit.currentData())

    def _on_project(self, *_args: Any) -> None:
        if self._editing():
            fill_order_customer(self.project_edit, self.party_edit)
        super()._on_project()

    def _on_party(self, party_id: Any) -> None:
        customer = (self.party_edit.row() if party_id else None) or {}
        self.tax_no_edit.setText(customer.get("tax_reg_no") or ("—" if customer else ""))
        drop_other_order(self.project_edit, self.party_edit)
        super()._on_party(party_id)
        if self._editing() and customer.get("is_system"):    # «عميل نقدي» مرتجعه نقدي بس
            self._set_combo(self.pay_combo, "cash")

    def fill_form(self, record: dict) -> None:
        super().fill_form(record)
        self.tax_no_edit.setText(record.get("customer_tax_no") or "—")

    def clear_form(self) -> None:
        super().clear_form()
        self.tax_no_edit.clear()


__all__ = ["C_COST", "C_KIND", "C_NAME", "C_PRICE", "C_SRC", "C_TOTAL", "CUSTOMER", "FREE", "HEADERS",
           "InvoicePickerDialog", "SalesReturnsScreen"]
