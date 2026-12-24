"""شاشة «الصرف الوهمي» (إذن صرف وهمي) — قرار المستخدم 2026-11-29: «خلّي الصرف الوهمي زي فاتورة المبيعات أو الصرف في
التصميم» ← **نفس شاشة فاتورة البيع (النموذج 1)** بشكل الفاتورة السعودية («إضافة صنف» تحت والإجماليات يمين).

اللي بيفرق (``SalesInvoicesScreen`` هي الأساس):
* المخزن الافتراضي و«المخزن» في «إضافة صنف» = **المخازن الوهمية بس** · الأصناف المخزنية بس · «المتاح» = رصيد الوهمي.
* مفيش «نوع الدفع» ولا استحقاق ولا خزنة ولا رقم إلكتروني (مستند متابعة — مفيش قيد ورصيد العميل مابيتأثرش) ·
  مفيش تكلفة ولا ربح (الوهمي كميات بس).
* زرار **«🧾 حوّل لفاتورة بيع»** للإذن المرحّل: مسودة فاتورة بيع بنفس العميل والأصناف والأسعار (تتفتح من «فاتورة البيع»).
* خانة **«التأثير على الحسابات»** (طلب المستخدم 2026-12-02 — سكريبت 0059) جنب عنوان «بيانات الفاتورة»: من غير علامة
  الشاشة زي ما هي · بعلامة «نوع الدفع» (آجل بالاستحقاق / نقدي في خزنة أو بنك) بيظهر والترحيل بيعمل قيد على العميل
  والمبيعات وض.ق.م (والكمية برضه من الوهمي من غير تكلفة) — والإذن ده مايتحوّلش لفاتورة بيع.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QCheckBox, QGroupBox, QLabel, QWidget

from app.printing.fake_dispatch import fake_dispatch_pdf
from app.services.fake_dispatch_print_service import FakeDispatchPrintService
from app.services.fake_dispatch_service import FakeDispatchService
from app.services.sales_invoice_service import invoice_label
from app.services.stock_ledger_service import fmt_qty
from app.ui.common import messages
from app.ui.common.base_screen import EDITING
from app.ui.screens.sales_invoices_screen import SalesInvoicesScreen, money


class FakeDispatchesScreen(SalesInvoicesScreen):
    TARGET = "fake_dispatches"
    PRINT_TARGET = TARGET
    PRINT_SERVICE = FakeDispatchPrintService
    PRINT_RENDER = staticmethod(fake_dispatch_pdf)
    SHOW_COSTS = False                         # كميات بس: من غير نوع بضاعة ولا تكلفة ولا لوحة أسعار
    TITLE = "الصرف الوهمي"
    ICON = "📤"
    COLUMNS = [("invoice_no", "رقم الإذن"), ("invoice_date", "التاريخ"), ("customer_name", "العميل"),
               ("customer_ref", "رقم أمر العميل"), ("total", "الإجمالي"), ("status", "الحالة")]
    SUBTITLE = ("إذن صرف وهمي — الكمية بتطلع من المخزن الوهمي بس · من غير قيد ورصيد العميل مابيتأثرش "
                "إلا لو علّمت «التأثير على الحسابات»")
    NUMBER_LABEL = "رقم الإذن"
    DOC_WORD = "الإذن"
    POSTED_MSG = "اترحّل الإذن {label} ✔"
    SEARCH_TITLE = "بحث — الصرف الوهمي"
    CONVERT_TIP = "مسودة فاتورة بيع بنفس العميل والأصناف والأسعار (من مخزن حقيقي)"
    AFFECT_TIP = ("من غير علامة: مستند متابعة — كمية بس من المخزن الوهمي من غير قيد.\n"
                  "بعلامة: الترحيل بيعمل قيد (العميل · المبيعات · ض.ق.م) ورصيد العميل بيتأثر — آجل أو نقدي — "
                  "والكمية برضه من المخزن الوهمي من غير تكلفة مبيعات.")

    def _print_title(self):
        return "إذن صرف وهمي"

    # النصوص دي بتتغيّر حسب خانة «التأثير على الحسابات».
    @property
    def POST_ASK(self) -> str:  # noqa: N802 - نفس اسم ثابت الشاشة الأساسية
        if self._affects():
            return ("ترحيل الإذن؟ الكمية هتطلع من المخزن الوهمي، والقيد هيتعمل على العميل والمبيعات "
                    "({total} ج — «التأثير على الحسابات»).")
        return "ترحيل الإذن؟ الكمية هتطلع من المخزن الوهمي (من غير قيد — الإجمالي {total} ج للمتابعة بس)."

    @property
    def POSTED_TEXT(self) -> str:  # noqa: N802
        if (self.current_record or {}).get("affects_accounts"):
            return "✔ مرحّل — الكمية طلعت من المخزن الوهمي والقيد اتعمل (العميل · المبيعات · ض.ق.م)"
        return "✔ مرحّل — الكمية طلعت من المخزن الوهمي (من غير قيد)"

    @property
    def UNPOST_ASK(self) -> str:  # noqa: N802
        if (self.current_record or {}).get("affects_accounts"):
            return ("إلغاء ترحيل الإذن؟ الكمية هترجع المخزن الوهمي والقيد هيتمسح (رصيد العميل هيرجع) — "
                    "والإذن هيرجع مسودة برقمه.")
        return "إلغاء ترحيل الإذن؟ الكمية هترجع المخزن الوهمي (والإذن هيرجع مسودة برقمه)."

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
        was, self._filling = self._filling, True
        try:
            self.affect_check.setChecked(False)              # الإذن الجديد مستند متابعة (من غير قيد) لحد ما يتعلّم
        finally:
            self._filling = was
        super().clear_form()
        if self.wh_combo.currentData() is None and self.wh_combo.count():
            self._filling = True
            try:
                self.wh_combo.setCurrentIndex(0)             # أول مخزن وهمي
                self._set_combo(self.add_wh, self.wh_combo.currentData())
            finally:
                self._filling = False

    def _info_text(self, item: dict[str, Any]) -> tuple[str, str]:
        parts = []
        try:
            info = self.service.item_info(int(item["id"]), self.add_wh.currentData(),
                                          self.kind_combo.currentData() or "invoice")
        except Exception:  # noqa: BLE001 - سطر المعلومات بس
            info = {}
        if info.get("available") is not None:
            parts.append(f"المتاح في «{self.add_wh.currentText()}»: {fmt_qty(info['available'])} {item['unit_name']}")
        if item.get("sale_price") is not None:
            parts.append(f"سعر البيع: {money(item['sale_price'])} ج / {item['unit_name']}")
        return " · ".join([*parts, *self._factor_text(item), "Enter = إضافة"]), ""

    # ---- البناء --------------------------------------------------------------------
    def _build_toolbar(self):  # noqa: ANN202 - QFrame
        bar = super()._build_toolbar()
        self.einv_button.setVisible(False)
        self.convert_button = self._tb("🧾 حوّل لفاتورة بيع", "white", self.convert_to_invoice, self.CONVERT_TIP)
        layout = bar.layout()
        layout.insertWidget(layout.indexOf(self.unpost_button) + 1, self.convert_button)
        self.convert_button.setVisible(self.service.can_convert())
        return bar

    def build_form(self, box: QGroupBox) -> None:
        super().build_form(box)
        self.affect_check = QCheckBox("التأثير على الحسابات")
        self.affect_check.setToolTip(self.AFFECT_TIP)
        self.affect_check.setCursor(self.customer_button.cursor())
        self.affect_check.setStyleSheet("QCheckBox { font-weight:800; color:#B45309; padding:0 14px; }"
                                        "QCheckBox:disabled { color:#94A3B8; }")
        self.affect_check.toggled.connect(self._on_affect)
        self.form_head.insertWidget(1, self.affect_check)    # جنب العنوان — باينة في كل التبويبات
        self._show_field(self.einv_edit, False)
        self.wh_combo.setToolTip("المخزن الوهمي اللي الأصناف بتطلع منه (وكل سطر يتغيّر)")
        self.source_combo.setToolTip("«نقدي» = قيد قبض لوحده في الخزنة / البنك بيترحّل مع الإذن")
        self._apply_affect()

    @staticmethod
    def _show_field(widget: QWidget, visible: bool) -> None:
        """الخانة وعنوانها (اللي جوه ``_field``)."""
        box = widget.parentWidget()
        if box is not None and box.findChild(QLabel, "fieldLabel") is not None:
            box.setVisible(visible)
        widget.setVisible(visible)

    # ---- «التأثير على الحسابات» ---------------------------------------------------------
    def _affects(self) -> bool:
        check = getattr(self, "affect_check", None)
        return check is not None and check.isChecked()

    def _apply_affect(self) -> None:
        """من غير العلامة: مفيش نوع دفع ولا استحقاق ولا خزنة (مستند متابعة) · بالعلامة: زي فاتورة البيع."""
        on = self._affects()
        self._show_field(self.pay_combo, on)
        self.tab_group.button(1).setText("الدفع والعملة" if on else "العملة والأسعار")
        self.credit_edit.setToolTip("رصيد العميل بالجنيه / حد الائتمان — الإذن الآجل بيزوّد الرصيد ده" if on else
                                    "رصيد العميل بالجنيه للعلم — الصرف الوهمي مابيأثرش عليه")
        self._on_pay()

    def _on_affect(self, *_args: Any) -> None:
        self._apply_affect()
        if self._filling or not self._affects() or self.mode not in EDITING:
            return
        cust = self.customer_edit.row()
        if cust and cust["is_system"]:
            self._set_combo(self.pay_combo, "cash")          # «عميل نقدي» نقدي بس
        self.due_edit.setDate(self.date_edit.date().addDays(self._terms))
        self.pages.setCurrentIndex(1)                        # يبان «نوع الدفع» على طول
        self.tab_group.button(1).setChecked(True)

    def _on_pay(self, *_args: Any) -> None:
        if self._affects():
            super()._on_pay()
            return
        self.due_box.setVisible(False)
        self.source_box.setVisible(False)
        self._changed()

    def editable_widgets(self) -> list[QWidget]:
        return [*super().editable_widgets(), self.affect_check]

    def _fill_header(self, rec: dict[str, Any]) -> None:
        self.affect_check.setChecked(bool(rec.get("affects_accounts")))
        super()._fill_header(rec)
        self._apply_affect()

    def collect(self) -> dict:
        return {**super().collect(), "affects_accounts": self._affects()}

    # ---- الأزرار --------------------------------------------------------------------
    def update_extra_buttons(self) -> None:
        super().update_extra_buttons()
        rec = self.current_record or {}
        self.convert_button.setEnabled(self.mode not in EDITING and self.current_id is not None
                                       and rec.get("status") == "posted" and not rec.get("converted_invoice_id")
                                       and not rec.get("affects_accounts") and self.service.can_convert())
        if rec.get("converted_invoice_id"):
            self.convert_button.setToolTip(f"اتحوّل لفاتورة البيع {self.service.converted_label(rec)}")
        elif rec.get("affects_accounts") and self.current_id is not None:
            self.convert_button.setToolTip("الإذن ده مأثّر على الحسابات (ليه قيد) — مايتحوّلش لفاتورة بيع "
                                           "عشان مايتحسبش مرتين")
        else:
            self.convert_button.setToolTip(self.CONVERT_TIP)

    def _refresh_review(self) -> None:
        super()._refresh_review()
        rec = self.current_record or {}
        if self._affects() and self.review_label.text().startswith("✔ جاهزة"):
            self.review_label.setText(self.review_label.text() + "\n📒 الترحيل هيعمل قيد على العميل والمبيعات")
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
