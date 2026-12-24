"""شاشة «مرتجع المشتريات» — النموذج 1 «زي فاتورة الشراء بالظبط» (اختيار المستخدم 2026-11-28 —
mockups/phase7/03_purchase_return.html). الشكل والمشترك كله في ``ReturnScreen``؛ وهنا الفرق:

* **البضاعة خارجة**: المربوط بفاتورة بيطلع بسعر تكلفة سطر الشراء · الحر بيتختار من الأسعار اللي عليها رصيد بتاريخ المرتجع.
  أكتر من رصيد السعر ممنوع إلا بصلاحية «من غير رصيد» — وللمربوط كمان، لو البضاعة اتباعت.
* نوع البضاعة على المرتجع كله مش على السطر ← تغييره بيراجع أسعار السطور الحرة.
* سعر الحر = آخر سعر شراء.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.printing.returns import purchase_return_pdf
from app.services.purchase_return_service import PurchaseReturnService
from app.services.return_print_service import PurchaseReturnPrintService
from app.ui.common import messages
from app.ui.common.return_screen import ReturnScreen
from app.ui.dialogs.return_dialogs import ReturnParty
from app.ui.screens.purchase_invoices_screen import _pydate

SUPPLIER = ReturnParty(
    key="supplier", one="مورد", name="المورد", plural="الموردين", note_key="supplier_note_no",
    note_label="رقم إشعار المورد", invoice_ref_key="supplier_invoice_no", invoice_ref_label="رقم فاتورة المورد",
    invoices="فواتير المشتريات", returns="مرتجعات المشتريات", moved="شراء")


class PurchaseReturnsScreen(ReturnScreen):
    PARTY = SUPPLIER
    SERVICE = PurchaseReturnService
    PRINT_TARGET = "purchase_returns"
    PRINT_SERVICE = PurchaseReturnPrintService
    PRINT_RENDER = staticmethod(purchase_return_pdf)

    MODULE = "purch"
    TARGET = "purchase_returns"
    TITLE = "مرتجع المشتريات"
    COLUMNS = SUPPLIER.columns

    KIND_ON_LINE = False
    NO_COSTS_HINT = "\nالإرجاع بدون رصيد يحتاج إلى صلاحية «من غير رصيد»."
    OVER_HINT = "الإرجاع بأكثر من الرصيد يحتاج إلى صلاحية «من غير رصيد»."
    PICK_COST_TEXT = "اختر سعر التكلفة الذي تخرج به البضاعة"
    BALANCE_TIP = "رصيد سعر التكلفة المختار في المخزن بتاريخ المرتجع بعد باقي سطوره"

    DOC_NAME = "مرتجع مشتريات"
    NUMBER_SAMPLE = "PRT-2026-0001"
    SUBTITLE = "رجوع بضاعة إلى المورد — تخرج من المخزن بسعر تكلفتها، ويُنشأ القيد تلقائيًا"
    NOTE_HINT = "Credit Note — اختياري"
    PAY_TEXTS = ("آجل (يقل رصيد المورد)", "نقدي (ردّ المورد المبلغ)")
    SOURCE_LABEL = "دخل المبلغ في"
    SOURCE_TIP = "«نقدي» = قيد قبض مستقل في الخزينة أو البنك يُرحَّل مع المرتجع"
    VAT_LABEL = "قيمة الضريبة (عكس المدخلات)"
    POST_TIP = "تخرج البضاعة من المخزن ويُنشأ القيد"
    POSTED_TEXT = "✔ مرحّل — خرجت البضاعة من المخزن وأُنشئ القيد"
    POST_QUESTION = "هل تريد ترحيل المرتجع؟ ستخرج البضاعة من المخزن ويُنشأ القيد"
    UNPOST_QUESTION = "هل تريد إلغاء ترحيل المرتجع؟ ستعود البضاعة إلى المخزن ويُحذف القيد"

    @property
    def supplier_edit(self):  # noqa: ANN201
        return self.party_edit

    def _cost_rows(self, place: tuple[int, int, str]) -> list[dict[str, Any]]:
        return self.service.cost_layers(*place, _pydate(self.date_edit.date()))

    def _cost_rows_many(self, places: list[tuple[int, int, str]]) -> dict[tuple, list[dict[str, Any]]]:
        return self.service.cost_layers_many(places, _pydate(self.date_edit.date()))

    def _free_price(self, item_id: int) -> tuple[Decimal | None, str]:
        return self.service.last_cost(item_id), "آخر سعر شراء"

    def _on_date(self, *_args: Any) -> None:
        if self._editing():
            self._reload_costs()
        super()._on_date()

    def _on_kind(self, *_args: Any) -> None:
        editing = self._editing()
        changed = self._recheck_free_costs() if editing else []
        was, self._loading_entry = self._loading_entry, True      # تحميل واحد للأسعار بعد ما الفواتير تتحدّث
        try:
            self._set_combo(self.add_kind, self.kind_combo.currentData())
        finally:
            self._loading_entry = was
        super()._on_kind()
        if editing and self._free():
            self._load_costs(cost=self._lines[self._sel]["unit_cost"] if self._sel >= 0 else None)
        if changed:
            messages.info(self, "نوع البضاعة", f"تغيّر سعر التكلفة في السطور: {'، '.join(map(str, changed))} — "
                                               "راجعها قبل الترحيل.")

    def _recheck_free_costs(self) -> list[int]:
        """النوع على المستند كله ← أسعار السطور الحرة بتتراجع: اللي مالوش رصيد في النوع الجديد بيتفضّى، والوحيد بيتحط،
        ولو الأسعار مااتحملتش بيتفضّوا كلهم. بيرجّع أرقام السطور اللي سعرها اتغيّر."""
        free = {n: ln["unit_cost"] for n, ln in enumerate(self._lines) if not ln["source_line_id"]}
        if not self._fill_costs(free, drop_finished=True):
            for n in free:
                self._lines[n]["unit_cost"] = None
        return [n + 1 for n, cost in free.items() if cost is not None and self._lines[n]["unit_cost"] != cost]


__all__ = ["PurchaseReturnsScreen", "SUPPLIER"]
