"""شاشة «الصرف الوهمي» (إذن صرف وهمي) — قرار المستخدم 2026-11-29: «خلّي الصرف الوهمي زي فاتورة المبيعات أو الصرف في
التصميم» ← **نفس شاشة فاتورة البيع (النموذج 1)** بشكل الفاتورة السعودية («إضافة صنف» تحت والإجماليات يمين).

اللي بيفرق (``SalesInvoicesScreen`` هي الأساس):
* المخزن الافتراضي و«المخزن» في «إضافة صنف» = **المخازن الوهمية بس** · الأصناف المخزنية بس · «المتاح» = رصيد الوهمي.
* مفيش «نوع الدفع» ولا استحقاق ولا خزنة ولا رقم إلكتروني (مستند متابعة — مفيش قيد ورصيد العميل مابيتأثرش) ·
  مفيش تكلفة ولا ربح (الوهمي كميات بس).
* زرار **«🧾 حوّل لفاتورة بيع»** للإذن المرحّل: مسودة فاتورة بيع بنفس العميل والأصناف والأسعار (تتفتح من «فاتورة البيع»).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QGroupBox, QLabel, QWidget

from app.services.fake_dispatch_service import FakeDispatchService
from app.services.sales_invoice_service import invoice_label
from app.ui.common import messages
from app.ui.common.base_screen import EDITING
from app.ui.screens.sales_invoices_screen import SalesInvoicesScreen


class FakeDispatchesScreen(SalesInvoicesScreen):
    TARGET = "fake_dispatches"
    TITLE = "الصرف الوهمي"
    ICON = "📤"
    COLUMNS = [("invoice_no", "رقم الإذن"), ("invoice_date", "التاريخ"), ("customer_name", "العميل"),
               ("customer_ref", "رقم أمر العميل"), ("total", "الإجمالي"), ("status", "الحالة")]
    SUBTITLE = "إذن صرف وهمي — الكمية بتطلع من المخزن الوهمي بس · مفيش قيد ورصيد العميل مابيتأثرش"
    NUMBER_LABEL = "رقم الإذن"
    DOC_WORD = "الإذن"
    POST_ASK = "ترحيل الإذن؟ الكمية هتطلع من المخزن الوهمي (من غير قيد — الإجمالي {total} ج للمتابعة بس)."
    POSTED_MSG = "اترحّل الإذن {label} ✔"
    POSTED_TEXT = "✔ مرحّل — الكمية طلعت من المخزن الوهمي (من غير قيد)"
    UNPOST_ASK = "إلغاء ترحيل الإذن؟ الكمية هترجع المخزن الوهمي (والإذن هيرجع مسودة برقمه)."
    SEARCH_TITLE = "بحث — الصرف الوهمي"

    def __init__(self, service: FakeDispatchService | None = None, parent: QWidget | None = None) -> None:
        super().__init__(service=service or FakeDispatchService(), parent=parent)

    # ---- المخازن والأصناف ---------------------------------------------------------
    @staticmethod
    def _wh_allowed(w: dict[str, Any]) -> bool:
        return bool(w["is_virtual"])

    @staticmethod
    def _item_allowed(i: dict[str, Any]) -> bool:
        return not i["is_service"]

    def clear_form(self) -> None:
        super().clear_form()
        if self.wh_combo.currentData() is None and self.wh_combo.count():
            self._filling = True
            try:
                self.wh_combo.setCurrentIndex(0)             # أول مخزن وهمي
                self._set_combo(self.add_wh, self.wh_combo.currentData())
            finally:
                self._filling = False

    # ---- البناء --------------------------------------------------------------------
    def _build_toolbar(self):  # noqa: ANN202 - QFrame
        bar = super()._build_toolbar()
        self.einv_button.setVisible(False)
        self.convert_button = self._tb("🧾 حوّل لفاتورة بيع", "white", self.convert_to_invoice,
                                       "مسودة فاتورة بيع بنفس العميل والأصناف والأسعار (من مخزن حقيقي)")
        layout = bar.layout()
        layout.insertWidget(layout.indexOf(self.unpost_button) + 1, self.convert_button)
        self.convert_button.setVisible(self.service.can_convert())
        return bar

    def build_form(self, box: QGroupBox) -> None:
        super().build_form(box)
        self._hide_field(self.pay_combo)
        self._hide_field(self.einv_edit)
        self.due_box.setVisible(False)
        self.source_box.setVisible(False)
        self.wh_combo.setToolTip("المخزن الوهمي اللي الأصناف بتطلع منه (وكل سطر يتغيّر)")
        self.credit_edit.setToolTip("رصيد العميل بالجنيه للعلم — الصرف الوهمي مابيأثرش عليه")
        self.tab_group.button(1).setText("العملة والأسعار")

    @staticmethod
    def _hide_field(widget: QWidget) -> None:
        """الخانة وعنوانها (اللي جوه ``_field``)."""
        box = widget.parentWidget()
        if box is not None and box.findChild(QLabel, "fieldLabel") is not None:
            box.setVisible(False)
        widget.setVisible(False)

    def _on_pay(self, *_args: Any) -> None:
        self.due_box.setVisible(False)
        self.source_box.setVisible(False)
        self._changed()

    # ---- الأزرار --------------------------------------------------------------------
    def update_extra_buttons(self) -> None:
        super().update_extra_buttons()
        rec = self.current_record or {}
        self.convert_button.setEnabled(self.mode not in EDITING and self.current_id is not None
                                       and rec.get("status") == "posted" and not rec.get("converted_invoice_id")
                                       and self.service.can_convert())
        if rec.get("converted_invoice_id"):
            self.convert_button.setToolTip(f"اتحوّل لفاتورة البيع {self.service.converted_label(rec)}")
        else:
            self.convert_button.setToolTip("مسودة فاتورة بيع بنفس العميل والأصناف والأسعار (من مخزن حقيقي)")

    def _refresh_review(self) -> None:
        super()._refresh_review()
        rec = self.current_record or {}
        if self.mode == "view" and rec.get("converted_invoice_id"):
            self.review_label.setText(self.review_label.text() +
                                      f"\n🧾 اتحوّل لفاتورة البيع {self.service.converted_label(rec)}")

    def convert_to_invoice(self) -> None:
        if not self.convert_button.isEnabled() or self.current_record is None:
            return
        if not messages.ask_yes_no(self, "حوّل لفاتورة بيع",
                                   f"تعمل مسودة فاتورة بيع من الإذن {invoice_label(self.current_record)}؟\n"
                                   "بنفس العميل والأصناف والأسعار، من المخزن الحقيقي الافتراضي وبتاريخ النهارده — "
                                   "وتراجعها وترحّلها من شاشة «فاتورة البيع»."):
            return
        try:
            result = self.service.convert_to_invoice(self.current_id, expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر التحويل لفاتورة بيع", exc)
            return
        self.load(self.current_id)
        messages.info(self, "حوّل لفاتورة بيع",
                      f"اتعملت مسودة فاتورة البيع رقم {result['draft_no']} ✔ — افتحها من «المبيعات» ← «فاتورة البيع» "
                      "(🔍 بحث ← المسودات) وراجع المخزن والأسعار ورحّلها.")
