"""شاشة «فاتورة البيع / إذن الصرف» — شكل الفاتورة السعودية (النموذج 1 من mockups/phase8/01_sales_invoice.html) + سعر التكلفة
المختار بالنموذج 2 «لوحة الأسعار ظاهرة دائمًا» (mockups/phase8/03_sales_chosen_cost.html — اختيار المستخدم 2026-12-24).

```
🧾 فاتورة البيع [مسودة]                                              المستخدم · التاريخ
[🔍][＋ جديد][⧉ تكرار][💾 حفظ][✎ تعديل][⟳ تحديث][✔✔ ترحيل][↩ إلغاء الترحيل][🔢][🗑][✕][⇥] إظهار: ☐ مخزن ☐ وحدة ☑ كمية ☑ خصم
┌ 📅 بيانات الفاتورة  [الأساسية][الدفع والعملة][إضافية] ───────────────────────────────────────────────┐
│  رقم الفاتورة · التاريخ · أمر التوريد 🔍 · العميل 🔍 · رقم أمر العميل · النوع · المخزن · الرقم الضريبي │
└──────────────────────────────────────────────────────────────────────────────────────────────────────┘
┌ ◔ الإجماليات ──────┐ ┌ ☰ تفاصيل الفاتورة ─────────────────────────────────────────────────────────────┐
│ … ■ النهائي        │ │ اسم الصنف │ نوع البضاعة▾ │ سعر التكلفة │ الكمية │ السعر │ خصم % │ … │ الإجمالي │
│ التكلفة والربح 🔒  │ │                                                                                │
└────────────────────┘ └────────────────────────────────────────────────────────────────────────────────┘
┌ 🏷 إضافة صنف: [الصنف 🔍][رقم][المخزن][الوحدة] ─────────────────┐ ┌ 💰 أسعار التكلفة ─────────────────────┐
│ [نوع البضاعة][سعر التكلفة][الرصيد][سعر البيع][الكمية][خصم %]… │ │ [100.00 الرصيد 5] [200.00 الرصيد 12] … │
│ المتاح · يبقى من السعر المختار        [＋ إضافة][تفريغ][حذف] │ │                                        │
└────────────────────────────────────────────────────────────────┘ └────────────────────────────────────────┘
```
* **الصنف ← نوع البضاعة ← سعر التكلفة ← سعر البيع ← الكمية** (Enter بينقل بينهم) · اللوحة (``CostPanel``) فيها الأسعار اللي
  عليها رصيد بس، **والرصيد بعد خصم باقي سطور الفاتورة نفسها** · السعر الوحيد بيتختار لوحده.
* الضغط على سطر في الجدول بينزّله تحت ويعرض أسعار صنفه؛ والضغط على سعر بيتحط على السطر على طول لو مفيش تعديل تاني فيه.
* أكتر من رصيد السعر ممنوع إلا بصلاحية «من غير رصيد» (بتنبيه) — في الإضافة وفي الجدول، والترحيل بيتأكد تاني جوه القفل.
* **🔍 جنب الصنف بيختار أكتر من صنف** (Ctrl / Shift) ← بينزلوا في الجدول بالقيم الافتراضية، والسطر اللي ليه كذا سعر بيتعلّم
  «اختر السعر» لحد ما يتختار. تغيير نوع الفاتورة أو مخزنها الافتراضي بيمشي على السطور الجديدة بس.
* سعر التكلفة للي بيسجّل أو يعدّل أو معاه «إظهار التكلفة والربح»، واللوحة للي بيسجّل أو يعدّل · «التكلفة · الربح» بالصلاحية بس.
* الإجماليات والمراجعة وانت بتكتب (✔ / ✖ / ⚠) · «ترحيل» بيوقف لو فيه ✖.
* ``SHOW_COSTS = False`` («الصرف الوهمي» بيورث الشاشة دي): كميات بس — من غير نوع بضاعة ولا تكلفة ولا لوحة.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from app.printing.sales_invoice import sales_invoice_pdf
from app.security.session import SESSION
from app.services.sales_invoice_print_service import SalesInvoicePrintService
from app.services.errors import BusinessError, ConcurrentEditError
from app.services.permission_service import PermissionService
from app.services.sales_invoice_service import PAGE_SIZE, SalesInvoiceService, fmt_rate, invoice_label
from app.services.stock_ledger_service import KINDS, NO_COST, fmt_qty, price_count
from app.ui.common import messages
from app.ui.common.date_edit import DateEdit, valid_input_dates
from app.ui.common.base_screen import EDITING, MODE_NAMES, BaseScreen, align_form_right, export_rows_to_excel
from app.ui.common.cost_panel import CostPanel, cost_text
from app.ui.common.data_table import DataTable
from app.ui.common.invoice_print import InvoicePrintMixin
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.party_edit import PartyEdit, drop_other_order, fill_order_customer, order_edit, order_settled
from app.ui.screens.purchase_invoices_screen import (
    MARK_COLORS,
    QSS as _PURCHASE_QSS,
    STATUS_STYLE,
    _cell,
    _date_edit,
    _dec,
    _pydate,
    _qdate,
    button_qss,
    money,
    num,
)

MULTI = "__multi__"
QSS = _PURCHASE_QSS.replace("QWidget#purchaseInvoiceScreen", "QWidget#salesInvoiceScreen").replace(
    "QTableWidget::item { padding:3px; color:#374151; }",          # لون الـ item هنا كان بيغطّي الأحمر بتاع السطر الناقص
    "QTableWidget { color:#374151; }\nQTableWidget::item { padding:3px; }") + """
QTableWidget QComboBox { min-height:22px; max-height:26px; border-radius:4px; padding:0 4px; }
QLabel#profitValue { color:#7C3AED; font-size:13px; font-weight:800; }
QLabel#sumCaption { font-size:12px; font-weight:700; }
QFrame#summaryRow QLineEdit { min-height:18px; max-height:20px; padding:0 6px; }
QWidget#keyField { background:#F0FDF4; border-radius:6px; }
"""
(C_CODE, C_NAME, C_WH, C_KIND, C_COST, C_UNIT, C_QTY, C_PRICE, C_DISC, C_CUR, C_PRE, C_TAXR, C_VAT,
 C_TOTAL) = range(14)
# عناوين قصيرة عشان «اسم الصنف» ياخد عرض في 1366×768.
HEADERS = ["رقم الصنف", "اسم الصنف", "المخزن", "نوع البضاعة", "سعر التكلفة", "الوحدة", "الكمية", "السعر", "خصم %",
           "العملة", "قبل الضريبة", "ض %", "الضريبة", "الإجمالي"]
EDIT_COLUMNS = {C_QTY: "qty", C_PRICE: "unit_price", C_DISC: "discount_pct"}
NEED_BG = QColor("#FFF7ED")                    # السطر اللي فيه ✖
INFO_COLORS = {"no": "#B91C1C", "warn": "#B45309", "": "#475569"}
ZERO = Decimal("0")


def lines_without_cost(n: int) -> str:
    return {1: "سطر واحد ينقصه سعر التكلفة", 2: "سطران ينقصهما سعر التكلفة"}.get(
        n, f"{n} {'سطور' if n < 11 else 'سطرًا'} ينقصها سعر التكلفة")


class _KindCombo(QComboBox):
    """«نوع البضاعة»: Enter بينقل للخانة اللي بعدها."""

    entered = Signal()

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.entered.emit()
            return
        super().keyPressEvent(event)


class SalesInvoicesScreen(InvoicePrintMixin, BaseScreen):
    PRINT_TARGET = "sales_invoices"
    PRINT_KIND = "مبيعات"
    PRINT_SERVICE = SalesInvoicePrintService
    PRINT_RENDER = staticmethod(sales_invoice_pdf)
    MODULE = "sales"
    TARGET = "sales_invoices"
    TITLE = "فاتورة البيع"
    ICON = "🧾"
    NEW_TEXT = "جديد"
    COLUMNS = [("invoice_no", "رقم الفاتورة"), ("invoice_date", "التاريخ"), ("customer_name", "العميل"),
               ("customer_ref", "رقم أمر العميل"), ("total", "الإجمالي"), ("status", "الحالة")]
    # النصوص اللي بتتغيّر في «الصرف الوهمي» (fake_dispatches_screen بيورث الشاشة دي):
    SHOW_COSTS = True                          # نوع البضاعة وسعر التكلفة واللوحة
    SUBTITLE = "إذن الصرف — تخرج البضاعة من المخزن بسعر التكلفة المختار، ويُنشأ القيد تلقائيًا"
    NUMBER_LABEL = "رقم الفاتورة"
    DOC_WORD = "الفاتورة"
    POST_ASK = "هل تريد ترحيل الفاتورة؟ ستخرج البضاعة من المخزن ويُنشأ القيد ({total} ج)."
    POSTED_MSG = "تم ترحيل الفاتورة {label} ✔"
    POSTED_TEXT = "✔ مرحّلة — خرجت البضاعة من المخزن وأُنشئ القيد"
    UNPOST_ASK = ("هل تريد إلغاء ترحيل الفاتورة؟ ستعود البضاعة إلى أسعار تكلفتها في المخزن ويُحذف القيد "
                  "(وتعود الفاتورة مسودة برقمها).")
    SEARCH_TITLE = "بحث — فواتير البيع"

    def __init__(self, service: SalesInvoiceService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or SalesInvoiceService()
        self._choices: dict[str, Any] = {}
        self._lines: list[dict[str, Any]] = []
        self._sel = -1
        self._filling = False
        self._painting = False
        self._discount = Decimal("0")
        self._review: dict[str, Any] | None = None
        self._terms = 0
        self._customer_tax: int | None = None
        self._loading_entry = False
        self._found: list[dict[str, Any]] | None = []  # أسعار صنف «إضافة صنف» قبل خصم سطور الفاتورة · None = فشل التحميل
        self._panel_args: dict[str, Any] = {}
        self._filled_missing = False                   # السعر لسه متحطوط على سطر كان ناقصه
        self._read_cost_access()
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._refresh_review)
        self._load_choices()
        super().__init__(parent)
        latest = self.service.list_invoices(None, None, page_size=1)
        if latest:
            self.load(latest[0]["id"])
        else:
            self._refresh_review()

    # ---- البناء ------------------------------------------------------------
    def _load_choices(self) -> None:
        try:
            self._choices = self.service.choices()
        except Exception as exc:  # noqa: BLE001
            self._choices = {"warehouses": [], "items": [], "units": {}, "tax_codes": [],
                             "currencies": [], "treasuries": [], "banks": [], "employees": [],
                             "base_currency": "EGP"}
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
        self._items = {int(i["id"]): i for i in self._choices["items"]}
        self._by_code = {str(i["code"]).upper(): int(i["id"]) for i in self._choices["items"]}
        self._whs = {int(w["id"]): w for w in self._choices["warehouses"]}
        self._taxes = {int(t["id"]): t for t in self._choices["tax_codes"]}
        self._base = self._choices.get("base_currency") or "EGP"

    def _build_ui(self) -> None:
        self.setObjectName("salesInvoiceScreen")
        self.setStyleSheet(QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 8)
        root.setSpacing(6)
        root.addWidget(self._build_title())
        root.addWidget(self._build_toolbar())
        self.msg_label = QLabel("")
        self.msg_label.setWordWrap(True)
        self.msg_label.setVisible(False)
        root.addWidget(self.msg_label)
        form_box = QGroupBox()
        form_box.setStyleSheet("QGroupBox { border:none; margin:0; padding:0; background:transparent; }")
        self.build_form(form_box)
        align_form_right(form_box)
        root.addWidget(form_box)
        root.addLayout(self._build_details_row(), 1)
        root.addLayout(self._build_add_row())
        hidden = self._build_list_box()          # الـ Base محتاجها (البحث F1 بنافذة لوحدها) — مابتبانش
        hidden.setParent(self)
        hidden.hide()

    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(6)
        head = QHBoxLayout()
        label = QLabel(title)
        label.setObjectName("sectionTitle")
        head.addWidget(label)
        head.addStretch(1)
        layout.addLayout(head)
        return card, layout, head

    def _build_title(self) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(4, 0, 4, 0)
        left = QVBoxLayout()
        left.setSpacing(0)
        top = QHBoxLayout()
        title = QLabel(f"{self.ICON}  {self.TITLE}")
        title.setObjectName("titleLabel")
        top.addWidget(title)
        self.status_badge = QLabel("")
        top.addWidget(self.status_badge)
        if self.TARGET == self.PRINT_TARGET:
            self.print_button = self._tb("طباعة / PDF", "green", self.preview_invoice,
                                         "معاينة المستند المحفوظ بعملته وطباعة كل الأصناف")
            top.addWidget(self.print_button)
        top.addStretch(1)
        left.addLayout(top)
        sub = QLabel(self.SUBTITLE)
        sub.setObjectName("subtitleLabel")
        left.addWidget(sub)
        row.addLayout(left, 1)
        user = (SESSION.user or {}).get("full_name") or SESSION.username or ""
        meta = QLabel(f"المستخدم: {user}\nالتاريخ: {dt.date.today():%d-%m-%Y}")
        meta.setObjectName("metaLabel")
        meta.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        row.addWidget(meta)
        return box

    def _tb(self, text: str, kind: str, slot, tip: str = "") -> QPushButton:
        button = QPushButton(text)
        button.setFixedHeight(34)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(button_qss(kind))
        font = QFont(button.font())
        font.setPixelSize(12)
        font.setBold(True)
        button.setFont(font)
        button.setMinimumWidth(QFontMetrics(font).horizontalAdvance(text) + 20)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def _build_toolbar(self) -> QFrame:
        bar = QFrame()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.find_button = self._tb("🔍", "green", self.open_lookup, "بحث عن فاتورة (F1)")
        self.find_button.setMinimumWidth(40)
        self.new_button = self._tb("＋ جديد", "green", self.new_record)
        self.dup_button = self._tb("⧉ تكرار", "green", self.duplicate_invoice, "فاتورة جديدة بنفس العميل والأصناف، والسعر الذي نفد رصيده يُختار من جديد")
        self.save_button = self._tb("💾 حفظ", "green", self.save, "حفظ مسودة")
        self.edit_button = self._tb("✎ تعديل", "blue", self.edit_record)
        self.refresh_button = self._tb("⟳ تحديث", "blue", self.refresh_screen)
        self.post_button = self._tb("✔✔ ترحيل", "blue", self.post_invoice,
                                    "تخرج البضاعة من المخزن ويُنشأ القيد (أثناء التعديل = حفظ + ترحيل)")
        self.unpost_button = self._tb("↩ إلغاء الترحيل", "blue", self.unpost_invoice)
        self.einv_button = self._tb("🔢 الرقم الإلكتروني", "white", self.edit_e_invoice,
                                    "كتابة الرقم الإلكتروني (من المنظومة) — حتى بعد الترحيل")
        self.delete_button = self._tb("🗑 حذف", "red", self.delete)
        self.cancel_button = self._tb("✕ إلغاء", "white", self.cancel)
        self.export_button = self._tb("⇩ تصدير", "gray", self.export_excel, "أصناف الفاتورة المفتوحة إلى إكسل")
        self.exit_button = self._tb("⇥ خروج", "gray", self.close)
        shown = [(self.find_button, True), (self.new_button, self.has_action("create")),
                 (self.dup_button, self.has_action("create")), (self.save_button, self.has_action("save")),
                 (self.edit_button, self.has_action("edit")), (self.refresh_button, True),
                 (self.post_button, self.has_action("post")), (self.unpost_button, self.has_action("unpost")),
                 (self.einv_button, self.has_action("edit")), (self.delete_button, self.has_action("delete")),
                 (self.cancel_button, self.has_action("create") or self.has_action("edit")),
                 (self.export_button, self.has_action("export")), (self.exit_button, True)]
        for button, visible in shown:
            layout.addWidget(button)
            button.setVisible(visible)
        layout.addSpacing(8)
        show = QLabel("إظهار:")
        show.setObjectName("fieldLabel")
        layout.addWidget(show)
        self.show_wh = QCheckBox("المخزن")
        self.show_unit = QCheckBox("الوحدة")
        self.show_qty = QCheckBox("الكمية")
        self.show_disc = QCheckBox("الخصم")
        for box, shown_first in ((self.show_wh, not self.SHOW_COSTS), (self.show_unit, not self.SHOW_COSTS),
                                 (self.show_qty, True), (self.show_disc, True)):
            box.setToolTip(f"إظهار عمود {box.text()} في الجدول")
            box.setChecked(shown_first)
            box.toggled.connect(self._apply_columns)
            layout.addWidget(box)
        self.show_qty.setVisible(self.SHOW_COSTS)
        layout.addStretch(1)
        self.mode_badge = QLabel(MODE_NAMES["view"])
        self.mode_badge.setAlignment(Qt.AlignCenter)
        self.mode_badge.setMinimumWidth(54)
        self.mode_badge.setStyleSheet("background:#E7F6EE; color:#087443; border:1px solid #BFE6CF; "
                                      "border-radius:8px; padding:5px 8px; font-weight:900; font-size:12px;")
        layout.addWidget(self.mode_badge)
        return bar

    def _field(self, label: str, widget: QWidget, button=None) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        lay.addWidget(caption)
        if button is None:
            lay.addWidget(widget)
        else:
            row = QHBoxLayout()
            row.setSpacing(4)
            row.addWidget(widget, 1)
            row.addWidget(button)
            lay.addLayout(row)
        return box

    def _lookup_button(self, slot, tip: str = "") -> QPushButton:
        button = QPushButton("🔍")
        button.setObjectName("lookupButton")
        button.setFixedSize(30, 28)
        button.setCursor(Qt.PointingHandCursor)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def build_form(self, box: QGroupBox) -> None:
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        card, layout, head = self._card("📅 بيانات الفاتورة")
        self.form_head = head                        # «الصرف الوهمي» بيحط خانة «التأثير على الحسابات» جنب العنوان
        outer.addWidget(card)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.pages = QStackedWidget()
        for n, title in enumerate(("الأساسية", "الدفع والعملة", "إضافية")):
            chip = QPushButton(title)
            chip.setObjectName("tabChip")
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setChecked(n == 0)
            self.tab_group.addButton(chip, n)
            head.insertWidget(head.count() - 1, chip)
        self.tab_group.idClicked.connect(self.pages.setCurrentIndex)

        # --- الأساسية
        self.number_edit = QLineEdit()
        self.number_edit.setReadOnly(True)
        self.number_edit.setToolTip("الرقم الرسمي (INV-2026-00001) يُصرف مع أول ترحيل، وللمسودة رقم مؤقت")
        self.date_edit = _date_edit()
        self.date_edit.dateChanged.connect(self._on_date)
        self.customer_edit = PartyEdit(
            "اكتب كود العميل أو اسمه… ثم Enter", self.service.customers,
            columns=[("code", "الكود"), ("name_ar", "الاسم"), ("currency_code", "العملة"), ("limit", "حد الائتمان")],
            to_row=lambda c: {"code": c["code"], "name_ar": c["name_ar"], "currency_code": c["currency_code"],
                              "limit": money(c["credit_limit"]) if Decimal(c["credit_limit"] or 0) else "—"})
        self.customer_edit.value_changed.connect(self._on_customer)
        self.customer_button = self._lookup_button(self.customer_edit.open_search)
        self.tax_no_edit = QLineEdit()
        self.tax_no_edit.setReadOnly(True)
        self.ref_edit = QLineEdit()
        self.ref_edit.setPlaceholderText("رقم أمر الشراء عند العميل (اختياري)")
        self.ref_edit.textChanged.connect(self._changed)
        self.kind_combo = QComboBox()
        self.kind_combo.addItem("فاتورة", "invoice")
        self.kind_combo.addItem("بيان", "statement")
        self.kind_combo.currentIndexChanged.connect(self._on_kind)
        self.wh_combo = QComboBox()
        self.wh_combo.setToolTip("المخزن الذي تخرج منه السطور الجديدة، ويمكن تغييره لكل سطر — المخزن الوهمي في «الصرف الوهمي»")
        self.wh_combo.currentIndexChanged.connect(self._on_header_wh)
        self.project_edit = order_edit(
            lambda pid: self.service.orders(pid, self.customer_edit.currentData()))
        self.project_edit.value_changed.connect(self._on_project)
        self.wh_pick = self._lookup_button(lambda: self._pick(self.wh_combo, "المخازن"))
        self.project_button = self._lookup_button(self.project_edit.open_search)
        page1 = self._grid([self._field(self.NUMBER_LABEL, self.number_edit), self._field("التاريخ", self.date_edit),
                            self._field("أمر التوريد", self.project_edit, self.project_button),
                            self._field("اسم العميل", self.customer_edit, self.customer_button),
                            self._field("رقم أمر العميل", self.ref_edit), self._field("النوع", self.kind_combo),
                            self._field("المخزن الافتراضي", self.wh_combo, self.wh_pick),
                            self._field("الرقم الضريبي للعميل", self.tax_no_edit)])
        # --- الدفع والعملة
        self.pay_combo = QComboBox()
        self.pay_combo.addItem("آجل", "credit")
        self.pay_combo.addItem("نقدي", "cash")
        self.pay_combo.currentIndexChanged.connect(self._on_pay)
        self.due_edit = _date_edit()
        self.due_edit.dateChanged.connect(self._changed)
        self.source_combo = QComboBox()
        self.source_combo.setToolTip("«نقدي» = قيد قبض مستقل في الخزنة أو البنك يُرحَّل مع الفاتورة")
        self.source_combo.currentIndexChanged.connect(self._changed)
        self.due_box = self._field("تاريخ الاستحقاق", self.due_edit)
        self.source_pick = self._lookup_button(lambda: self._pick(self.source_combo, "الخزائن والبنوك"))
        self.source_box = self._field("القبض في", self.source_combo, self.source_pick)
        self.currency_combo = QComboBox()
        self.currency_combo.setToolTip("عملة واحدة للفاتورة كلها (بسعرها في تاريخ الفاتورة) — أو «متعدد العملات»")
        self.currency_combo.currentIndexChanged.connect(self._on_currency)
        self.rate_edit = QLineEdit()
        self.rate_edit.setPlaceholderText("سعر الصرف")
        self.rate_edit.setToolTip("قيمة الوحدة من العملة بالجنيه (من «أسعار الصرف» في تاريخ الفاتورة، ويمكن تعديلها)")
        self.rate_edit.textChanged.connect(self._changed)
        cur_row = QWidget()
        cur_lay = QHBoxLayout(cur_row)
        cur_lay.setContentsMargins(0, 0, 0, 0)
        cur_lay.setSpacing(4)
        cur_lay.addWidget(self.currency_combo, 2)
        self.currency_pick = self._lookup_button(lambda: self._pick(self.currency_combo, "العملات"))
        cur_lay.addWidget(self.currency_pick)
        cur_lay.addWidget(self.rate_edit, 1)
        self.incl_combo = QComboBox()
        self.incl_combo.addItem("غير شاملة الضريبة", False)
        self.incl_combo.addItem("شاملة الضريبة", True)
        self.incl_combo.currentIndexChanged.connect(self._changed)
        self.credit_edit = QLineEdit()
        self.credit_edit.setReadOnly(True)
        self.credit_edit.setToolTip("رصيد العميل بالجنيه / حد الائتمان (الحد صفر = بدون حد)")
        page2 = self._grid([self._field("نوع الدفع", self.pay_combo), self.due_box, self.source_box,
                            self._field("العملة وسعر الصرف", cur_row), self._field("الأسعار", self.incl_combo),
                            self._field("رصيد العميل / حد الائتمان", self.credit_edit)])
        # --- إضافية
        self.einv_edit = QLineEdit()
        self.einv_edit.setPlaceholderText("اختياري — يُكتب لاحقًا")
        self.einv_edit.textChanged.connect(self._changed)
        self.employee_combo = QComboBox()
        self.employee_combo.currentIndexChanged.connect(self._changed)
        self.employee_pick = self._lookup_button(lambda: self._pick(self.employee_combo, "الموظفين"))
        self.note_edit = QLineEdit()
        self.note_edit.textChanged.connect(self._changed)
        page3 = self._grid([self._field("الرقم الإلكتروني", self.einv_edit),
                            self._field("الموظف المسؤول", self.employee_combo, self.employee_pick), self._field("ملاحظات", self.note_edit)])
        for page in (page1, page2, page3):
            self.pages.addWidget(page)
        layout.addWidget(self.pages)
        self._fill_header_choices()

    @staticmethod
    def _grid(fields: list[QWidget]) -> QWidget:
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        for n, field in enumerate(fields):
            grid.addWidget(field, n // 4, n % 4)
        for c in range(4):
            grid.setColumnStretch(c, 1)
        return page

    def _build_details_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        totals, tl, _h = self._card("◔ الإجماليات")
        tl.setContentsMargins(12, 6, 12, 6)
        tl.setSpacing(3)                             # الكارت كله يبان في شاشة 1366×768 بشريط المهام
        totals.setFixedWidth(320)
        totals.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.pre_value = self._summary(tl, "إجمالي الفاتورة قبل الضريبة")
        self.disc_pct_edit = QLineEdit("0.00")
        self.disc_pct_edit.setFixedWidth(62)
        self.disc_pct_edit.setToolTip("نسبة خصم الفاتورة %")
        self.disc_pct_edit.editingFinished.connect(self._on_disc_pct)
        self.disc_amount_edit = QLineEdit("0.00")
        self.disc_amount_edit.setFixedWidth(100)
        self.disc_amount_edit.setToolTip("يُوزَّع خصم الفاتورة على الأصناف بالقيمة (ويُقيَّد على «خصم مسموح به»)")
        self.disc_amount_edit.editingFinished.connect(self._on_disc_amount)
        self._summary(tl, "الخصم: % / قيمة", self.disc_pct_edit, self.disc_amount_edit)
        self.after_value = self._summary(tl, "الإجمالي بعد الخصم")
        self.vat_value = self._summary(tl, "قيمة الضريبة")
        net = QFrame()
        net.setObjectName("netBox")
        nl = QHBoxLayout(net)
        nl.setContentsMargins(12, 2, 12, 2)
        self.net_caption = QLabel("الإجمالي النهائي شامل الضريبة")
        self.net_caption.setObjectName("netLabel")
        self.net_caption.setWordWrap(True)
        self.net_value = QLabel("0.00")
        self.net_value.setObjectName("netValue")
        self.net_value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        nl.addWidget(self.net_caption, 1)
        nl.addWidget(self.net_value)
        tl.addWidget(net)
        self.egp_box = QFrame()
        self.egp_box.setObjectName("egpBox")
        el = QVBoxLayout(self.egp_box)
        el.setContentsMargins(12, 2, 12, 2)
        el.setSpacing(1)
        self.egp_label = QLabel("")
        self.egp_label.setWordWrap(True)
        self.egp_label.setStyleSheet("color:#1D4ED8; font-size:12px; font-weight:800;")
        el.addWidget(self.egp_label)
        tl.addWidget(self.egp_box)
        self.profit_row = QFrame()
        self.profit_row.setObjectName("summaryRow")
        pl = QHBoxLayout(self.profit_row)
        pl.setContentsMargins(10, 1, 10, 1)
        pl.addWidget(self._caption("التكلفة · الربح"), 1)
        self.profit_value = QLabel("")
        self.profit_value.setObjectName("profitValue")
        self.profit_value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        pl.addWidget(self.profit_value)
        tl.addWidget(self.profit_row)
        self.profit_row.setVisible(self._show_cost)
        self.review_label = QLabel("")
        self.review_label.setWordWrap(True)
        self.review_label.setAlignment(Qt.AlignTop | Qt.AlignLeading)
        self.review_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)     # بياخد الباقي، والكل في التلميح
        self.review_label.setMinimumHeight(22)
        tl.addWidget(self.review_label, 1)
        row.addWidget(totals)
        details, dl, dh = self._card("☰ تفاصيل الفاتورة")
        self.lines_hint = QLabel("")
        self.lines_hint.setObjectName("infoLabel")
        dh.addWidget(self.lines_hint)
        self.lines_table = QTableWidget(0, len(HEADERS))
        self.lines_table.setHorizontalHeaderLabels(HEADERS)
        self.lines_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.lines_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.lines_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.lines_table.setAlternatingRowColors(True)
        self.lines_table.verticalHeader().setVisible(False)
        self.lines_table.verticalHeader().setDefaultSectionSize(30)
        header = self.lines_table.horizontalHeader()
        self._fit_columns(True)
        header.setMinimumSectionSize(48)
        self.lines_table.setMinimumHeight(140)
        self.lines_table.cellClicked.connect(self._on_row)
        self.lines_table.itemChanged.connect(self._on_cell_edited)
        self.lines_table.setColumnHidden(C_CUR, True)
        dl.addWidget(self.lines_table, 1)
        footer = QFrame()
        footer.setObjectName("tableFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(14, 4, 14, 4)
        cap = QLabel("إجمالي الأصناف قبل الضريبة")
        cap.setStyleSheet("color:#0B3B23; font-weight:800;")
        self.items_total_label = QLabel("0.00")
        self.items_total_label.setObjectName("sumValue")
        fl.addWidget(cap)
        fl.addStretch(1)
        fl.addWidget(self.items_total_label)
        dl.addWidget(footer)
        row.addWidget(details, 1)
        return row

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sumCaption")
        return label

    def _summary(self, layout: QVBoxLayout, label: str, *editors: QLineEdit) -> QLabel | QLineEdit:
        frame = QFrame()
        frame.setObjectName("summaryRow")
        h = QHBoxLayout(frame)
        h.setContentsMargins(10, 1, 10, 1)
        h.addWidget(self._caption(label), 1)
        if not editors:
            editors = (QLabel("0.00"),)
            editors[0].setObjectName("sumValue")
        for editor in editors:
            editor.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
            h.addWidget(editor)
        layout.addWidget(frame)
        return editors[0]

    def _build_add_row(self) -> QHBoxLayout:
        self.cost_panel = CostPanel()
        self.cost_panel.picked.connect(self._on_cost_picked)
        self.cost_panel.accepted.connect(self._on_cost_accepted)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._build_add_card(), 146)
        row.addWidget(self.cost_panel, 100)
        self._apply_cost_access()
        self._apply_columns()
        self._fill_add_choices()
        self._load_costs()
        return row

    def _build_add_card(self) -> QFrame:
        card, layout, _h = self._card("🏷 إضافة صنف")
        self.add_title = card.findChild(QLabel, "sectionTitle")
        self.item_edit = LookupEdit("اكتب كود الصنف أو اسمه…")
        self.item_edit.value_changed.connect(self._on_item)
        self.item_edit.returnPressed.connect(self._after_item)
        self.item_button = self._lookup_button(self._find_items,
                                               "اختيار صنف أو أكثر (Ctrl + ضغطة / Shift + ضغطة) — تنزل في الجدول")
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("ITM-0001")
        self.code_edit.setMaximumWidth(100)
        self.code_edit.editingFinished.connect(self._on_code)
        self.add_wh = QComboBox()
        self.add_wh.currentIndexChanged.connect(self._load_costs)
        self.add_unit = QComboBox()
        self.add_unit.currentIndexChanged.connect(self._on_unit)
        self.add_kind = _KindCombo()
        for kind, name in KINDS.items():
            self.add_kind.addItem(name, kind)
        self.add_kind.setToolTip("رصيد البضاعة الذي يخرج منه الصنف — والضريبة على نوع الفاتورة نفسها")
        self.add_kind.currentIndexChanged.connect(self._load_costs)
        self.add_kind.entered.connect(self._after_kind)
        self.add_price = QLineEdit()
        self.add_qty = QLineEdit("1")
        self.add_disc = QLineEdit()
        self.add_disc.setPlaceholderText("0")
        for edit in (self.add_qty, self.add_price, self.add_disc):
            edit.setMaximumWidth(95)
            edit.returnPressed.connect(self._after_price if edit is self.add_price and self.SHOW_COSTS else self.add_line)
        self.add_qty.textChanged.connect(self._update_info)
        self.add_tax = QComboBox()
        self.add_cur = QComboBox()
        self.add_cur.currentIndexChanged.connect(self._on_line_currency)
        self.add_rate = QLineEdit()
        self.add_rate.setMaximumWidth(80)
        self.add_rate.setPlaceholderText("السعر")
        self.add_button = QPushButton("＋ إضافة إلى الفاتورة")
        self.add_button.setStyleSheet(button_qss("green"))
        self.add_button.setFixedHeight(34)
        self.add_button.clicked.connect(self.add_line)
        self.clear_button = QPushButton("✎ تفريغ")
        self.clear_button.setStyleSheet(button_qss("white"))
        self.clear_button.setFixedHeight(34)
        self.clear_button.clicked.connect(self.clear_entry)
        self.remove_button = QPushButton("🗑 حذف الصنف")
        self.remove_button.setStyleSheet(button_qss("white") + "QPushButton { color:#DC2626; }")
        self.remove_button.setFixedHeight(34)
        self.remove_button.clicked.connect(self.remove_line)
        item_box = self._field("الصنف", self.item_edit, self.item_button)
        item_box.setMinimumWidth(240)
        self.add_wh_box = self._field("المخزن", self.add_wh)
        self.add_unit_box = self._field("الوحدة", self.add_unit)
        self.add_disc_box = self._field("الخصم %", self.add_disc)
        self.add_kind_box = self._key_field("نوع البضاعة", self.add_kind, 92)
        self._cost_boxes = [self._key_field("سعر التكلفة", self.cost_panel.cost_edit, 108),
                            self._key_field("الرصيد", self.cost_panel.balance_edit, 96)]
        self.add_kind_box.setVisible(self.SHOW_COSTS)
        self.add_cur_box = QWidget()
        cl = QHBoxLayout(self.add_cur_box)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(4)
        cl.addWidget(self._field("العملة", self.add_cur))
        cl.addWidget(self._field("سعر الصرف", self.add_rate))
        what = [(item_box, 3), (self._field("رقم الصنف", self.code_edit), 0), (self.add_wh_box, 1), (self.add_unit_box, 1)]
        price = self._field("سعر البيع" if self.SHOW_COSTS else "السعر", self.add_price)
        qty = self._field("الكمية", self.add_qty)
        rest = [(self.add_disc_box, 0), (self._field("الضريبة", self.add_tax), 1), (self.add_cur_box, 0)]
        self.info_label = QLabel("")
        self.info_label.setObjectName("infoLabel")
        self.info_label.setWordWrap(self.SHOW_COSTS)
        buttons = [self.add_button, self.clear_button, self.remove_button]
        if self.SHOW_COSTS:                          # الصنف ← النوع ← التكلفة ← سعر البيع ← الكمية، وجنبهم لوحة الأسعار
            layout.addLayout(self._entry_row(what))
            layout.addLayout(self._entry_row([(self.add_kind_box, 0), *((box, 0) for box in self._cost_boxes),
                                              (price, 0), (qty, 0), *rest]))
            layout.addLayout(self._entry_row([(self.info_label, 1), *((button, 0) for button in buttons)]))
        else:
            row = self._entry_row([*what, (qty, 0), (price, 0), *rest])
            column = QVBoxLayout()
            column.addStretch(1)
            column.addLayout(self._entry_row([(button, 0) for button in buttons], 6))
            row.addLayout(column)
            layout.addLayout(row)
            layout.addWidget(self.info_label)
            for box in (self.add_kind_box, *self._cost_boxes):
                box.setParent(card)                  # مابيبانوش، ومالكهم الكارت
        return card

    @staticmethod
    def _entry_row(widgets: list[tuple[QWidget, int]], spacing: int = 8) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(spacing)
        for widget, stretch in widgets:
            row.addWidget(widget, stretch)
        return row

    def _key_field(self, label: str, widget: QWidget, width: int) -> QWidget:
        """خانات اختيار التكلفة بخلفية خضرا فاتحة زي النموذج."""
        box = self._field(label, widget)
        box.setObjectName("keyField")
        box.setAttribute(Qt.WA_StyledBackground)
        widget.setFixedWidth(width)
        return box

    # ---- الاختيارات ---------------------------------------------------------
    def _fill_header_choices(self) -> None:
        self.customer_edit.set_party(None)
        self.wh_combo.blockSignals(True)
        self.wh_combo.clear()
        for w in self._choices["warehouses"]:
            if w["is_active"] and self._wh_allowed(w):
                self.wh_combo.addItem(f"{w['code']} — {w['name_ar']}", int(w["id"]))
        self.wh_combo.blockSignals(False)
        self.project_edit.set_party(None)
        self.employee_combo.blockSignals(True)
        self.employee_combo.clear()
        self.employee_combo.addItem("— بدون —", None)
        for e in self._choices["employees"]:
            if e["is_active"]:
                self.employee_combo.addItem(f"{e['code']} — {e['name_ar']}", int(e["id"]))
        self.employee_combo.blockSignals(False)
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        for t in self._choices["treasuries"]:
            if t["is_active"] and t["is_base_currency"]:
                self.source_combo.addItem(f"💵 {t['name_ar']}", f"treasury:{int(t['id'])}")
        for b in self._choices["banks"]:
            if b["is_active"] and b["is_base_currency"]:
                self.source_combo.addItem(f"🏦 {b['bank_name']} — {b['code']}", f"bank:{int(b['id'])}")
        self.source_combo.blockSignals(False)
        self.currency_combo.blockSignals(True)
        self.currency_combo.clear()
        for c in self._choices["currencies"]:
            if c["is_active"]:
                self.currency_combo.addItem(f"{c['code']} — {c['name_ar']}", c["code"])
        self.currency_combo.addItem("🌐 متعدد العملات (لكل صنف عملته)", MULTI)
        self.currency_combo.blockSignals(False)

    def _fill_add_choices(self) -> None:
        self.item_edit.set_items([(int(i["id"]), i["code"], f"{i['code']} — {i['name']}")
                                  for i in self._choices["items"] if i["is_active"] and self._item_allowed(i)])
        self.add_wh.blockSignals(True)
        self.add_wh.clear()
        for w in self._choices["warehouses"]:
            if w["is_active"] and self._wh_allowed(w):
                self.add_wh.addItem(w["name_ar"], int(w["id"]))
        self.add_wh.blockSignals(False)
        self.add_tax.clear()
        self.add_tax.addItem("— بدون —", None)
        for t in self._choices["tax_codes"]:
            if t["is_active"]:
                self.add_tax.addItem(t["name_ar"], int(t["id"]))
        self.add_cur.blockSignals(True)
        self.add_cur.clear()
        for c in self._choices["currencies"]:
            if c["is_active"]:
                self.add_cur.addItem(c["code"], c["code"])
        self.add_cur.blockSignals(False)

    @staticmethod
    def _wh_allowed(w: dict[str, Any]) -> bool:
        """المخازن اللي تتختار هنا: الحقيقية (الوهمي في «الصرف الوهمي»)."""
        return not w["is_virtual"]

    @staticmethod
    def _item_allowed(i: dict[str, Any]) -> bool:
        return True

    @staticmethod
    def _set_combo(combo: QComboBox, value: Any, text: str | None = None) -> None:
        index = combo.findData(value)
        if index < 0 and value is not None and text:
            combo.addItem(f"{text} (موقوف)", value)
            index = combo.count() - 1
        combo.setCurrentIndex(max(index, 0) if combo.count() else -1)

    # ---- الأحداث (الرأس) -----------------------------------------------------
    def _editing(self) -> bool:
        return self.mode in EDITING and not self._filling

    def _changed(self, *_args: Any) -> None:
        if not self._filling:
            self._timer.start()

    def _mode(self) -> str:
        return "multi" if self.currency_combo.currentData() == MULTI else "single"

    def _currency(self) -> str:
        data = self.currency_combo.currentData()
        return self._base if data in (None, MULTI) else str(data)

    def _on_customer(self, customer_id: Any) -> None:
        cust = self.customer_edit.row() if customer_id else None
        self.tax_no_edit.setText((cust or {}).get("tax_reg_no") or ("—" if cust else ""))
        self._terms = int((cust or {}).get("payment_terms_days") or 0)
        self._customer_tax = None
        if cust and cust.get("vat_tax_code_id") and Decimal(cust.get("vat_rate") or 0) == 0:
            self._customer_tax = int(cust["vat_tax_code_id"])
        drop_other_order(self.project_edit, self.customer_edit)
        if self._editing() and cust:
            if self._mode() == "single":
                self._set_combo(self.currency_combo, cust["currency_code"])
            self.due_edit.setDate(self.date_edit.date().addDays(self._terms))
            if cust["is_system"]:
                self._set_combo(self.pay_combo, "cash")             # «عميل نقدي» نقدي بس
        self._show_credit()
        self._changed()

    def _show_credit(self) -> None:
        customer_id = self.customer_edit.currentData()
        cust = self.customer_edit.row() if customer_id else None
        if not cust:
            self.credit_edit.clear()
            return
        try:
            bal = self.service.customer_balance(int(customer_id))["base"]
        except Exception:  # noqa: BLE001
            bal = Decimal("0")
        limit = Decimal(cust.get("credit_limit") or 0)
        self.credit_edit.setText(f"{money(bal)} / " + (money(limit) if limit else "بدون حد"))

    def _on_project(self, *_args: Any) -> None:
        if self._editing():
            fill_order_customer(self.project_edit, self.customer_edit)
        self._changed()

    def _on_date(self, *_args: Any) -> None:
        if self._editing():
            self.due_edit.setDate(self.date_edit.date().addDays(self._terms))
            if self._mode() == "single" and self._currency() != self._base:
                self._refresh_rate()
            chosen = self.cost_panel.cost()              # الرصيد بتاريخ الفاتورة، والمختار يفضل لو لسه عليه رصيد
            self._load_costs(cost=chosen if self._sel >= 0 else None)      # وسعر السطر المفتوح بيفضل حتى لو من غير رصيد
            if chosen is not None and self.cost_panel.has(chosen):
                self.cost_panel.set_cost(chosen)
                self._update_info()
        self._changed()

    def _refresh_rate(self) -> None:
        rate = self.service.rate_on(self._currency(), _pydate(self.date_edit.date()))
        self.rate_edit.setText(num(rate) if rate else "")

    def _on_currency(self, *_args: Any) -> None:
        multi = self._mode() == "multi"
        base = self._currency() == self._base
        self.rate_edit.setEnabled(self.mode in EDITING and not multi and not base)
        if self._editing():
            if multi or base:
                self.rate_edit.setText("" if multi else "1")
            else:
                self._refresh_rate()
            if multi:
                self._discount = Decimal("0")
                for ln in self._lines:
                    if not ln.get("currency_code") or ln.get("currency_code") == MULTI:
                        ln["currency_code"], ln["fx_rate"] = self._base, Decimal("1")
        self._apply_multi()
        self._changed()

    def _apply_multi(self) -> None:
        multi = self._mode() == "multi"
        self.add_cur_box.setVisible(multi)
        self.lines_table.setColumnHidden(C_CUR, not multi)
        editing = self.mode in EDITING
        for edit in (self.disc_pct_edit, self.disc_amount_edit):
            edit.setEnabled(editing and not multi)
            edit.setToolTip("«متعدد العملات»: الخصم على السطر فقط" if multi else "")

    def _on_kind(self, *_args: Any) -> None:
        statement = self.kind_combo.currentData() == "statement"
        self.add_tax.setEnabled(self.mode in EDITING and not statement)
        self.incl_combo.setEnabled(self.mode in EDITING and not statement)
        if self._sel < 0:                            # السطر الجديد بس — السطور الموجودة بنوعها وتكلفتها
            self._set_combo(self.add_kind, self.kind_combo.currentData())
        self._update_info()
        self._changed()

    def _on_pay(self, *_args: Any) -> None:
        cash = self.pay_combo.currentData() == "cash"
        self.due_box.setVisible(not cash)
        self.source_box.setVisible(cash)
        self._changed()

    def unused_dates(self) -> tuple[DateEdit, ...]:
        return (self.due_edit,) if self.pay_combo.currentData() == "cash" else ()

    def _on_header_wh(self, *_args: Any) -> None:
        if self._editing() and self._sel < 0:
            self._set_combo(self.add_wh, self.wh_combo.currentData())
        self._changed()

    def _on_disc_pct(self) -> None:
        if not self._editing():
            return
        base = (self._review or {}).get("calc") or {}
        pct = _dec(self.disc_pct_edit.text())
        self._discount = (Decimal(base.get("items_total") or 0) * pct / 100).quantize(Decimal("0.01"))
        self._refresh_review()

    def _on_disc_amount(self) -> None:
        if not self._editing():
            return
        self._discount = _dec(self.disc_amount_edit.text()).quantize(Decimal("0.01"))
        self._refresh_review()

    # ---- الأسعار الافتراضية -----------------------------------------------------
    def _units(self, item_id: Any) -> list[tuple[int, str, Decimal]]:
        return self._choices["units"].get(int(item_id), []) if item_id else []

    def _unit_factor(self, item_id: Any, unit_id: Any) -> Decimal:
        return next((f for u, _n, f in self._units(item_id) if u == unit_id), Decimal("1"))

    def _header_rate(self) -> Decimal:
        return Decimal("1") if self._currency() == self._base else _dec(self.rate_edit.text())

    def _price_for(self, item_id: int, factor: Decimal, rate: Decimal) -> Decimal | None:
        """سعر البيع × المعامل ÷ سعر الصرف — ولو الصنف مالوش سعر ← آخر سعر للعميل ده."""
        if rate <= 0:
            return None
        item = self._items.get(int(item_id)) or {}
        if item.get("sale_price") is not None:
            return (Decimal(item["sale_price"]) * factor / rate).quantize(Decimal("0.01"))
        try:
            return self.service.default_price(int(item_id), factor, rate, self.customer_edit.currentData())
        except Exception:  # noqa: BLE001
            return None

    def _default_tax(self, item: dict[str, Any]) -> int | None:
        if self.kind_combo.currentData() == "statement":
            return None
        tax = self._customer_tax or item.get("tax_code_id")
        return tax if tax in self._taxes else None

    def _default_wh(self, item: dict[str, Any]) -> int | None:
        if item["is_service"]:
            return None
        wh = item.get("default_warehouse_id")
        if not wh or wh not in self._whs or not self._wh_allowed(self._whs[wh]) or not self._whs[wh]["is_active"]:
            wh = self.wh_combo.currentData()
        return wh

    def _new_line(self, item_id: int, currency: str, rate: Decimal, prices: dict[int, Decimal]) -> dict[str, Any]:
        item = self._items[item_id]
        price = (prices.get(item_id) if item.get("sale_price") is None
                 else self._price_for(item_id, Decimal("1"), rate))
        return {"item_id": int(item_id), "warehouse_id": self._default_wh(item), "unit_id": int(item["unit_id"]),
                "qty": Decimal("1"), "unit_price": price if price is not None else Decimal("0"),
                "discount_pct": Decimal("0"), "tax_code_id": self._default_tax(item),
                "currency_code": currency, "fx_rate": rate, "stock_kind": self.kind_combo.currentData(),
                "layer_cost": None}

    # ---- أسعار التكلفة ---------------------------------------------------------------
    def _read_cost_access(self) -> None:
        self._show_cost = self.service.can_show_cost()
        self._see_cost = self.SHOW_COSTS and self.service.can_see_cost_price()
        self._can_pick = self.SHOW_COSTS and self.service.can_pick_cost()

    def _apply_cost_access(self) -> None:
        for box in (*self._cost_boxes, self.cost_panel):
            box.setVisible(self._can_pick)
        if not self._can_pick:
            self.cost_panel.load([])

    def _place(self, ln: dict[str, Any]) -> tuple[int, int, str]:
        """(الصنف، المخزن، نوع البضاعة) — مكان رصيد السطر."""
        return (int(ln["item_id"]), int(ln["warehouse_id"]), ln.get("stock_kind") or self.kind_combo.currentData())

    def _has_stock(self, ln: dict[str, Any]) -> bool:
        return bool(ln.get("warehouse_id")) and not (self._items.get(int(ln["item_id"])) or {}).get("is_service")

    def _needs_cost(self, ln: dict[str, Any]) -> bool:
        return self._has_stock(ln) and ln.get("layer_cost") is None

    def _base_qty(self, ln: dict[str, Any]) -> Decimal:
        return _dec(ln["qty"]) * self._unit_factor(ln["item_id"], ln["unit_id"])

    def _left(self, place: tuple[int, int, str], rows: list[dict[str, Any]], skip: int = -1,
              keep: Decimal | None = None) -> list[dict[str, Any]]:
        """أسعار المكان بعد خصم باقي سطور الفاتورة (ما عدا ``skip``): اللي فاضل منه حاجة بس، و``keep`` (سعر السطر نفسه)
        بيفضل ظاهر. لو كله خلص، صاحب «من غير رصيد» يشوفهم زي ما هم عشان يقدر يكمّل."""
        used: dict[Decimal, Decimal] = {}
        if self._record_status() != "posted":             # المرحّلة سطورها طلعت من الرصيد خلاص
            for n, ln in enumerate(self._lines):
                if n != skip and self._has_stock(ln) and ln.get("layer_cost") is not None and self._place(ln) == place:
                    cost = _dec(ln["layer_cost"])
                    used[cost] = used.get(cost, ZERO) + self._base_qty(ln)
        left = [{"cost": r["cost"], "qty": r["qty"] - used.get(r["cost"], ZERO)} for r in rows]
        if keep is not None and all(r["cost"] != keep for r in left):
            left.append({"cost": keep, "qty": -used.get(keep, ZERO)})
            left.sort(key=lambda r: r["cost"])
        if all(r["qty"] <= 0 for r in left) and self.service.can_negative():
            return left
        return [r for r in left if r["qty"] > 0 or r["cost"] == keep]

    def _load_costs(self, *_args: Any, cost: Decimal | None = None) -> None:
        """اللوحة على الصنف والمخزن والنوع اللي في «إضافة صنف» (``cost`` = سعر السطر اللي بيتعدّل)."""
        if self._loading_entry:
            return
        if self._can_pick:
            item = self._items.get(int(self.item_edit.currentData())) if self.item_edit.currentData() else None
            note, unit, caption = "اختر الصنف لتظهر أسعاره التي عليها رصيد.", "", ""
            self._found = []
            if item is not None and item["is_service"]:
                note = "صنف خدمي — لا مخزون له ولا تكلفة."
            elif item is not None and self.add_wh.currentData():
                place = (int(item["id"]), int(self.add_wh.currentData()), self.add_kind.currentData())
                unit = item["unit_name"]
                caption = f"{item['name']} · {self.add_wh.currentText()} · {self.add_kind.currentText()}"
                note = "لا يوجد رصيد لهذا الصنف في المخزن ونوع البضاعة المختارين."
                try:
                    self._found = self.service.cost_layers(*place, _pydate(self.date_edit.date()))
                except Exception as exc:  # noqa: BLE001 - اللوحة بس اللي تقف، والفاتورة المفتوحة زي ما هي
                    self._found = None
                    note = f"تعذّر تحميل أسعار التكلفة: {messages.error_text(exc)}"
            self._panel_args = {"unit_name": unit, "caption": caption, "note": note}
            self._show_costs(cost)
            self._adopt_single()
        self._update_info()

    def _entry_place(self) -> tuple[int, int, str] | None:
        item_id, wh = self.item_edit.currentData(), self.add_wh.currentData()
        return (int(item_id), int(wh), self.add_kind.currentData()) if item_id and wh else None

    def _show_costs(self, cost: Decimal | None) -> None:
        """اللوحة من آخر أسعار اتحمّلت بعد خصم سطور الفاتورة دلوقتي (من غير استعلام)."""
        place = self._entry_place()
        rows = self._left(place, self._found, self._sel, cost) if self._found and place else []
        self.cost_panel.load(rows, cost=cost, **self._panel_args)

    def _recount(self) -> None:
        """سطور الفاتورة اتغيّرت ← المتبقي في اللوحة، والمختار زي ما هو."""
        if self._can_pick and self._found:
            self._show_costs(self.cost_panel.cost())
        self._update_info()

    def _adopt_single(self) -> None:
        """السطر المفتوح ناقصه السعر ومافاضلش غير سعر واحد ← بيتحط عليه على طول."""
        if (self.mode in EDITING and 0 <= self._sel < len(self._lines) and self._needs_cost(self._lines[self._sel])
                and self.cost_panel.cost() is not None and self._entry_unchanged()):
            self._lines[self._sel]["layer_cost"] = self.cost_panel.cost()
            self._timer.start()

    def _fill_costs(self, numbers: Any, *, drop_finished: bool = False) -> None:
        """السطور اللي من غير تكلفة: الصنف اللي ليه سعر واحد بياخده، واللي ليه كذا سعر يستنى المستخدم.
        ``drop_finished`` (تكرار الفاتورة) = السعر اللي رصيده خلص بيتفضّى الأول."""
        rows = [n for n in numbers if self._has_stock(self._lines[n])]
        if not rows or not self._can_pick:
            return
        try:
            layers = self.service.cost_layers_many(list({self._place(self._lines[n]) for n in rows}),
                                                   _pydate(self.date_edit.date()))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل أسعار التكلفة", exc)
            return
        if drop_finished:
            for n in rows:
                if self._lines[n].get("layer_cost") not in [r["cost"] for r in layers[self._place(self._lines[n])]]:
                    self._lines[n]["layer_cost"] = None
        for n in rows:
            ln = self._lines[n]
            if ln.get("layer_cost") is None:
                place = self._place(ln)
                left = self._left(place, layers[place], n)
                if len(left) == 1:
                    ln["layer_cost"] = left[0]["cost"]

    def _go_missing(self) -> bool:
        """اللوحة على أول سطر ناقصه سعر التكلفة."""
        if not self._can_pick or self.mode not in EDITING:
            return False
        for row, ln in enumerate(self._lines):
            if self._needs_cost(ln):
                self._select_row(row)                    # السعر الوحيد الباقي بيتحط لوحده ← اللي بعده
                if self._needs_cost(ln):
                    return True
        return False

    def _over_text(self, ln: dict[str, Any], have: Decimal) -> str:
        """رسالة تخطي رصيد السعر (فاضية = مسموح)."""
        need = self._base_qty(ln)
        if need <= have or self.service.can_negative():
            return ""
        item = self._items[int(ln["item_id"])]
        return (f"رصيد «{item['name']}» على سعر التكلفة {cost_text(_dec(ln['layer_cost']))} هو {fmt_qty(max(have, ZERO))} "
                f"{item['unit_name']}، والكمية المطلوبة {fmt_qty(need)} {item['unit_name']}.\n"
                "قلّل الكمية أو اختر سعر تكلفة آخر. البيع بأكثر من الرصيد يحتاج إلى صلاحية «من غير رصيد».")

    def _over_in_table(self, row: int, **change: Any) -> bool:
        """الكمية أو الوحدة زادت في الجدول عن رصيد سعر السطر ← رسالة والتعديل مايتسجّلش."""
        old = self._lines[row]
        new = {**old, **change}
        if (not self._can_pick or old.get("layer_cost") is None or not self._has_stock(old)
                or self._base_qty(new) <= self._base_qty(old) or self.service.can_negative()):
            return False
        cost, place = _dec(old["layer_cost"]), self._place(old)
        try:
            found = self.service.cost_layers(*place, _pydate(self.date_edit.date()))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل أسعار التكلفة", exc)
            return True
        have = next(r["qty"] for r in self._left(place, found, row, cost) if r["cost"] == cost)
        text = self._over_text(new, have)
        if text:
            messages.warn(self, "الرصيد لا يكفي", text)
        return bool(text)

    def _on_cost_picked(self, cost: Decimal) -> None:
        """سطر من الجدول من غير تعديل تاني فيه ← السعر بيتحط عليه على طول (والانتقال للي بعده في ``_on_cost_accepted``:
        اللي ساب الخانة بس بيفضل على نفس السطر)."""
        self._recount()
        if self.mode in EDITING and 0 <= self._sel < len(self._lines) and self._entry_unchanged():
            ln = self._lines[self._sel]
            was = ln.get("layer_cost")
            text = self._over_text({**ln, "layer_cost": cost}, self.cost_panel.available())
            if text:
                messages.warn(self, "الرصيد لا يكفي", text)
                self.cost_panel.set_cost(None if was is None else _dec(was))
            else:
                ln["layer_cost"] = cost
                self._filled_missing = self._filled_missing or was is None
                self._show_lines()
                self._timer.start()
        self._update_info()

    def _on_cost_accepted(self) -> None:
        """ضغطة على السعر أو Enter: السطر اللي كان ناقصه ← الناقص اللي بعده · غير كده ← سعر البيع."""
        if self._filled_missing and not self._go_missing():
            self.clear_entry()
        if not self.item_edit.currentData():
            self.item_edit.setFocus()
        elif self.cost_panel.needs_choice():
            self.cost_panel.cost_edit.setFocus()
        else:
            self._focus(self.add_price)

    # ---- «إضافة صنف» -------------------------------------------------------
    @staticmethod
    def _focus(edit: QLineEdit) -> None:
        edit.setFocus()
        edit.selectAll()

    def _after_item(self) -> None:
        """الصنف ← نوع البضاعة (الخدمي ← سعر البيع على طول)."""
        if self.SHOW_COSTS and self.item_edit.currentData():
            if self.add_kind.isEnabled():
                self.add_kind.setFocus()
            else:
                self._focus(self.add_price)

    def _after_kind(self) -> None:
        self._focus(self.cost_panel.cost_edit if self.cost_panel.needs_choice() else self.add_price)

    def _after_price(self) -> None:
        self._focus(self.add_qty)

    def _on_item(self, item_id: Any) -> None:
        item = self._items.get(int(item_id)) if item_id else None
        self.code_edit.setText(item["code"] if item else "")
        self.add_unit.blockSignals(True)
        self.add_unit.clear()
        for unit_id, name, factor in self._units(item_id):
            self.add_unit.addItem(name if factor == 1 else f"{name} ({fmt_qty(factor)})", unit_id)
        self.add_unit.blockSignals(False)
        service = bool(item and item["is_service"])
        self.add_wh.setEnabled(self.mode in EDITING and not service)
        self.add_kind.setEnabled(self.mode in EDITING and not service)
        if item and self._sel < 0 and self.mode in EDITING:
            was, self._loading_entry = self._loading_entry, True      # تحميل واحد للأسعار بعد المخزن والنوع
            try:
                self._set_combo(self.add_wh, self._default_wh(item))
                self._set_combo(self.add_kind, self.kind_combo.currentData())
            finally:
                self._loading_entry = was
            self._set_combo(self.add_tax, self._default_tax(item))
            self._prefill_price()
        self._load_costs()
        if item and self.item_edit.hasFocus():
            self._after_item()

    def _on_code(self) -> None:
        item_id = self._by_code.get(self.code_edit.text().strip().upper())
        if item_id and item_id != self.item_edit.currentData():
            self.item_edit.set_value(item_id)

    def _on_unit(self, *_args: Any) -> None:
        if self.mode in EDITING and self._sel < 0:
            self._prefill_price()
        self._update_info()

    def _on_line_currency(self, *_args: Any) -> None:
        code = self.add_cur.currentData()
        if not code:
            return
        if code == self._base:
            self.add_rate.setText("1")
            self.add_rate.setEnabled(False)
        else:
            self.add_rate.setEnabled(self.mode in EDITING)
            rate = self.service.rate_on(code, _pydate(self.date_edit.date()))
            self.add_rate.setText(num(rate) if rate else "")
        if self.mode in EDITING and self._sel < 0:
            self._prefill_price()

    def _factor(self) -> Decimal:
        return self._unit_factor(self.item_edit.currentData(), self.add_unit.currentData())

    def _entry_rate(self) -> Decimal:
        if self._mode() == "multi":
            return Decimal("1") if self.add_cur.currentData() == self._base else _dec(self.add_rate.text())
        return self._header_rate()

    def _prefill_price(self) -> None:
        item_id = self.item_edit.currentData()
        if not item_id:
            return
        price = self._price_for(int(item_id), self._factor(), self._entry_rate())
        if price is not None:
            self.add_price.setText(num(price))

    def _update_info(self, *_args: Any) -> None:
        item = self._items.get(int(self.item_edit.currentData())) if self.item_edit.currentData() else None
        if item is None:
            text, level = "اختر الصنف — أو اضغط 🔍 لاختيار أكثر من صنف", ""
        else:
            text, level = self._info_text(item)
        self.info_label.setText(text)
        self.info_label.setStyleSheet(f"color:{INFO_COLORS[level]};")

    def _factor_text(self, item: dict[str, Any]) -> list[str]:
        factor = self._factor()
        name = next((n for u, n, _f in self._units(item["id"]) if u == self.add_unit.currentData()), "")
        return [f"{name} = {fmt_qty(factor)} {item['unit_name']}"] if factor != 1 else []

    def _info_text(self, item: dict[str, Any]) -> tuple[str, str]:
        """المتاح من الصنف، والباقي من السعر المختار بعد الكمية المكتوبة ← (النص، درجته)."""
        if item["is_service"]:
            return "صنف خدمي — لا مخزون له ولا تكلفة", ""
        parts = self._factor_text(item)
        if not self._can_pick:
            return " · ".join(parts), ""
        panel, unit = self.cost_panel, item["unit_name"]
        rows, cost, negative = panel.rows(), panel.cost(), self.service.can_negative()
        if not rows:
            return "✖ " + panel.note_label.text(), "no"
        total = sum((r["qty"] for r in rows if r["qty"] > 0), ZERO)
        if self._found and all(not r["qty"] for r in self._found):
            return " · ".join(["⚠ لا يوجد رصيد — المعروض آخر سعر شراء، والبيع مسموح بصلاحيتك", *parts]), "warn"
        text = (f"المتاح من «{self.add_kind.currentText()}» في «{self.add_wh.currentText()}»: {fmt_qty(total)} {unit} "
                f"على {price_count(len(rows)).replace('سعران', 'سعرين')}")
        if cost is not None and self.mode in EDITING:
            need, have = _dec(self.add_qty.text()) * self._factor(), panel.available()
            if need > have:
                short = f"رصيد سعر التكلفة {panel.cost_edit.text()} هو {fmt_qty(max(have, ZERO))} {unit}، والمطلوب {fmt_qty(need)}"
                return ((f"⚠ {short} — مسموح بصلاحيتك", "warn") if negative else (f"✖ {short}", "no"))
            parts.insert(0, f"يبقى من هذا السعر: {fmt_qty(have - need)} {unit}")
        return " · ".join([text, *parts]), ""

    def _entry_values(self) -> dict[str, Any]:
        """اللي مكتوب في «إضافة صنف» من غير سعر التكلفة."""
        item_id = self.item_edit.currentData()
        if not item_id:
            raise BusinessError("اختر الصنف.")
        item = self._items[int(item_id)]
        qty = _dec(self.add_qty.text())
        if qty <= 0:
            raise BusinessError("اكتب كمية أكبر من صفر.")
        price = _dec(self.add_price.text())
        if price < 0:
            raise BusinessError("لا يُقبل سعر بالسالب.")
        line = {"item_id": int(item_id), "warehouse_id": None if item["is_service"] else self.add_wh.currentData(),
                "unit_id": self.add_unit.currentData() or int(item["unit_id"]), "qty": qty, "unit_price": price,
                "discount_pct": _dec(self.add_disc.text()),
                "tax_code_id": None if self.kind_combo.currentData() == "statement" else self.add_tax.currentData(),
                "currency_code": self.add_cur.currentData() if self._mode() == "multi" else self._currency(),
                "fx_rate": self._entry_rate(),
                "stock_kind": self.add_kind.currentData() if self.SHOW_COSTS else None, "layer_cost": None}
        if not item["is_service"] and not line["warehouse_id"]:
            raise BusinessError("اختر المخزن.")
        return line

    def _entry_unchanged(self) -> bool:
        """«إضافة صنف» لسه زي السطر المفتوح (ما عدا سعر التكلفة)."""
        try:
            entry = self._entry_values()
        except BusinessError:
            return False
        ln = self._lines[self._sel]
        same = ["item_id", "unit_id", "stock_kind", "warehouse_id"]
        if self.kind_combo.currentData() != "statement":
            same.append("tax_code_id")
        if self._mode() == "multi":
            same += ["currency_code", "fx_rate"]
        return (all(entry[k] == ln.get(k) for k in same)
                and all(entry[k] == _dec(ln.get(k)) for k in ("qty", "unit_price", "discount_pct")))

    def _entry(self) -> dict[str, Any]:
        """السطر كامل بسعر التكلفة المختار، بعد التأكد من رصيده."""
        line = self._entry_values()
        if not self._can_pick or not self._has_stock(line):
            return line
        panel, old = self.cost_panel, self._lines[self._sel] if 0 <= self._sel < len(self._lines) else None
        self._recount()
        line["layer_cost"] = panel.cost()
        if self._found is None:                          # الأسعار مااتحملتش: التعديل اللي مابيزوّدش البضاعة بس
            if (old is not None and old.get("layer_cost") == line["layer_cost"] and self._has_stock(old)
                    and self._place(old) == self._place(line) and self._base_qty(line) <= self._base_qty(old)):
                return line
            raise BusinessError(panel.note_label.text())
        if line["layer_cost"] is None:
            if old is not None and old.get("layer_cost") is None:
                return line                              # السطر كان ناقصه السعر أصلًا ← باقي التعديل يتسجّل ويفضل متعلّم
            raise BusinessError(f"{NO_COST} أولًا." if panel.rows() else
                                panel.note_label.text() + "\nالبيع بدون رصيد يحتاج إلى صلاحية «من غير رصيد».")
        text = self._over_text(line, panel.available())
        if text:
            raise BusinessError(text)
        return line

    def add_line(self) -> None:
        if self.mode not in EDITING:
            return
        try:
            line = self._entry()
        except BusinessError as exc:
            messages.warn(self, "إضافة صنف", str(exc))
            if self.cost_panel.needs_choice() and self._can_pick:
                self.cost_panel.cost_edit.setFocus()
            return
        if 0 <= self._sel < len(self._lines):
            self._lines[self._sel] = line
        else:
            same = next((ln for ln in self._lines if all(ln.get(k) == line.get(k) for k in (
                "item_id", "warehouse_id", "unit_id", "unit_price", "discount_pct", "tax_code_id", "currency_code",
                "fx_rate", "stock_kind", "layer_cost"))), None)
            if same is not None:
                same["qty"] = _dec(same["qty"]) + line["qty"]
            else:
                self._lines.append(line)
        self.clear_entry()
        self._show_lines()
        self._refresh_review()
        self.item_edit.setFocus()

    def add_items(self, item_ids: list[int]) -> int:
        """الاختيار المتعدد: كل صنف سطر جديد بالقيم الافتراضية في الجدول (ويتعدّل هناك) ← عدد اللي اتضاف."""
        if self.mode not in EDITING:
            return 0
        ids = [int(i) for i in item_ids if i and int(i) in self._items and self._item_allowed(self._items[int(i)])]
        if not ids:
            return 0
        multi = self._mode() == "multi"
        currency = (self.add_cur.currentData() or self._base) if multi else self._currency()
        if multi:
            rate = Decimal("1") if currency == self._base else (
                self.service.rate_on(currency, _pydate(self.date_edit.date())) or Decimal("0"))
        else:
            rate = self._header_rate()
        missing = [i for i in ids if self._items[i].get("sale_price") is None]
        prices = self.service.default_prices(missing, Decimal("1"), rate, self.customer_edit.currentData()) if missing else {}
        self._lines.extend(self._new_line(i, currency, rate, prices) for i in ids)
        added = len(ids)
        row = len(self._lines) - added
        self.clear_entry()
        self._fill_costs(range(row, len(self._lines)))
        self._refresh_review()
        self.lines_table.setFocus()
        self.lines_table.setCurrentCell(row, C_QTY)
        self._go_missing()                               # الصنف اللي ليه كذا سعر: اللوحة عليه على طول
        return added

    def clear_entry(self) -> None:
        self._sel = -1
        self._filled_missing = False
        self.lines_table.clearSelection()
        self._loading_entry = True
        try:
            self.item_edit.set_value(None)
            self.code_edit.clear()
            self.add_qty.setText("1")
            self.add_price.clear()
            self.add_disc.clear()
            self._set_combo(self.add_wh, self.wh_combo.currentData())
            self._set_combo(self.add_kind, self.kind_combo.currentData())
            self._set_combo(self.add_cur, self._base)
        finally:
            self._loading_entry = False
        self._entry_buttons()
        self._load_costs()

    def remove_line(self) -> None:
        if self.mode not in EDITING or not 0 <= self._sel < len(self._lines):
            return
        del self._lines[self._sel]
        self.clear_entry()
        self._show_lines()
        self._refresh_review()

    def _on_row(self, row: int, col: int = 0) -> None:
        if not 0 <= row < len(self._lines):
            return
        if self.mode in EDITING and col in EDIT_COLUMNS:
            return                                   # الخانة بتتعدّل في الجدول نفسه
        self._select_row(row)

    def _select_row(self, row: int) -> None:
        """السطر في «إضافة صنف» (للتعديل) وأسعار صنفه في اللوحة."""
        self._sel = row
        self._filled_missing = False
        ln = self._lines[row]
        item, wh = self._items.get(int(ln["item_id"])), ln.get("warehouse_id")
        self._loading_entry = True
        try:
            if item is not None:                         # الموقوف اللي على مستند قديم يفضل على سطره
                self.item_edit.add_missing(int(ln["item_id"]), f"{item['code']} — {item['name']}")
            self.item_edit.set_value(ln["item_id"])
            self._set_combo(self.add_unit, ln["unit_id"])
            self._set_combo(self.add_wh, wh or self.wh_combo.currentData(), (self._whs.get(wh or 0) or {}).get("name_ar"))
            self._set_combo(self.add_kind, ln.get("stock_kind") or self.kind_combo.currentData())
            self.add_qty.setText(num(ln["qty"]))
            self.add_price.setText(num(ln["unit_price"]))
            self.add_disc.setText(num(ln.get("discount_pct")) if _dec(ln.get("discount_pct")) else "")
            self._set_combo(self.add_tax, ln.get("tax_code_id"))
            if self._mode() == "multi":
                self._set_combo(self.add_cur, ln.get("currency_code"))
                self.add_rate.setText(num(ln.get("fx_rate")))
        finally:
            self._loading_entry = False
        self._tint_rows()
        self._entry_buttons()
        cost = ln.get("layer_cost")
        self._load_costs(cost=None if cost is None else _dec(cost))

    def _entry_buttons(self) -> None:
        editing = self.mode in EDITING
        updating = 0 <= self._sel < len(self._lines)
        self.add_button.setText("✎ تحديث السطر" if updating else "＋ إضافة إلى الفاتورة")
        self.add_button.setStyleSheet(button_qss("blue" if updating else "green"))
        self.clear_button.setText("＋ سطر جديد" if updating else "✎ تفريغ")
        self.add_button.setEnabled(editing)
        self.clear_button.setEnabled(editing)
        self.remove_button.setEnabled(editing and updating)
        if self.add_title is not None:
            self.add_title.setText(f"🏷 تعديل السطر {self._sel + 1}" if updating else "🏷 إضافة صنف")

    # ---- التعديل في الجدول --------------------------------------------------------
    def _on_cell_edited(self, cell) -> None:  # noqa: ANN001 - QTableWidgetItem
        if self._painting or self.mode not in EDITING:
            return
        row, col = cell.row(), cell.column()
        key = EDIT_COLUMNS.get(col)
        if key is None or not 0 <= row < len(self._lines):
            return
        text = cell.text().replace("%", "").strip()
        value = _dec(text)
        if key == "qty" and value <= 0:
            messages.warn(self, "تعديل الكمية", "اكتب كمية أكبر من صفر.")
            self._timer.start()
            return
        if value < 0 or (key == "discount_pct" and value > 100):
            messages.warn(self, "تعديل السطر", "الرقم غير مقبول.")
            self._timer.start()
            return
        if key == "qty" and self._over_in_table(row, qty=value):
            self._timer.start()
            return
        self._lines[row][key] = value
        self._sync_entry(row, {"qty": self.add_qty, "unit_price": self.add_price, "discount_pct": self.add_disc}[key], value)
        self._timer.start()

    def _sync_entry(self, row: int, *values: Any) -> None:
        """اللي اتعدّل في الجدول ينزل في السطر المفتوح تحت (الخانة دي بس)، والمتبقي في اللوحة يتحسب من جديد.
        ``values`` = خانة ثم قيمتها…"""
        if row == self._sel:
            self._loading_entry = True
            try:
                for widget, value in zip(values[::2], values[1::2]):
                    if isinstance(widget, QComboBox):
                        self._set_combo(widget, value)
                    else:
                        widget.setText(num(value))
            finally:
                self._loading_entry = False
        self._recount()

    def _on_cell_unit(self, row: int, combo: QComboBox) -> None:
        if self._painting or self.mode not in EDITING or not 0 <= row < len(self._lines):
            return
        ln = self._lines[row]
        new_unit = combo.currentData()
        if new_unit is None or new_unit == ln["unit_id"]:
            return
        old = self._unit_factor(ln["item_id"], ln["unit_id"])
        new = self._unit_factor(ln["item_id"], new_unit)
        if self._over_in_table(row, unit_id=int(new_unit)):
            self._timer.start()
            return
        ln["unit_id"] = int(new_unit)
        if old:
            ln["unit_price"] = (_dec(ln["unit_price"]) * new / old).quantize(Decimal("0.01"))   # نفس سعر الأساسية
        self._sync_entry(row, self.add_unit, ln["unit_id"], self.add_price, ln["unit_price"])
        self._timer.start()

    def _on_cell_kind(self, row: int, combo: QComboBox) -> None:
        """نوع بضاعة السطر اتغيّر ← أسعار النوع التاني (الوحيد بيتختار لوحده)."""
        if self._painting or self.mode not in EDITING or not 0 <= row < len(self._lines):
            return
        self._lines[row]["stock_kind"], self._lines[row]["layer_cost"] = combo.currentData(), None
        self._fill_costs([row])
        if self._sel == row or self.item_edit.currentData() is None:
            self._select_row(row)
        else:                                            # صنف جديد بيتكتب تحت ← يفضل زي ما هو
            self._recount()
        self._timer.start()

    def _on_cell_currency(self, row: int, combo: QComboBox) -> None:
        if self._painting or self.mode not in EDITING or not 0 <= row < len(self._lines):
            return
        ln = self._lines[row]
        code = combo.currentData()
        if not code or code == ln.get("currency_code"):
            return
        rate = Decimal("1") if code == self._base else (
            self.service.rate_on(code, _pydate(self.date_edit.date())) or Decimal("0"))
        ln["currency_code"], ln["fx_rate"] = code, rate
        price = self._price_for(ln["item_id"], self._unit_factor(ln["item_id"], ln["unit_id"]), rate)
        if price is not None:
            ln["unit_price"] = price
        self._sync_entry(row, self.add_cur, code, self.add_rate, rate, self.add_price, ln["unit_price"])
        self._timer.start()

    def _table_editing(self) -> bool:
        focus = QApplication.focusWidget()
        return isinstance(focus, QLineEdit) and self.lines_table.isAncestorOf(focus)

    # ---- الجدول والإجماليات ----------------------------------------------------
    def _apply_columns(self, *_args: Any) -> None:
        """أعمدة الجدول من علامات «إظهار» — وخانات «إضافة صنف» ظاهرة دايمًا (طلب المستخدم 2026-12-24)."""
        for column, box, field in ((C_WH, self.show_wh, self.add_wh_box), (C_UNIT, self.show_unit, self.add_unit_box),
                                   (C_DISC, self.show_disc, self.add_disc_box)):
            self.lines_table.setColumnHidden(column, not box.isChecked())
            field.setVisible(self.SHOW_COSTS or box.isChecked())
        self.lines_table.setColumnHidden(C_QTY, not self.show_qty.isChecked())
        for column in (C_CODE, C_TAXR):                      # الكود في التلميح وملف الإكسل · ونسبة الضريبة في التلميح
            self.lines_table.setColumnHidden(column, self.SHOW_COSTS)
        self.lines_table.setColumnHidden(C_KIND, not self.SHOW_COSTS)
        self.lines_table.setColumnHidden(C_COST, not self._see_cost)

    def _combo_cell(self, items: list[tuple[str, Any]], value: Any, slot) -> QComboBox:
        combo = QComboBox()
        for text, data in items:
            combo.addItem(text, data)
        idx = combo.findData(value)
        combo.setCurrentIndex(max(idx, 0))
        combo.currentIndexChanged.connect(lambda _i, c=combo: slot(c))
        return combo

    def _fit_columns(self, on: bool) -> None:
        """مقاس الأعمدة على المكتوب. بيقف وقت الكتابة: من غير كده كل خلية بتقيس الجدول كله (50 سطر = ثانية)."""
        header = self.lines_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents if on else QHeaderView.Fixed)
        if on:
            header.setSectionResizeMode(C_NAME, QHeaderView.Stretch)

    def _show_lines(self) -> None:
        calc = {c["line"]: c for c in ((self._review or {}).get("calc") or {}).get("lines") or []}
        marks = (self._review or {}).get("lines") or {}
        posted = self._record_status() == "posted"
        costs: dict[int, list[Decimal]] = {}
        for ln in self._lines:
            if ln.get("layer_cost") is not None:
                costs.setdefault(int(ln["item_id"]), []).append(_dec(ln["layer_cost"]))
        statement = self.kind_combo.currentData() == "statement"
        editing = self.mode in EDITING
        multi = self._mode() == "multi"
        t = self.lines_table
        self._painting = True
        self._fit_columns(False)
        try:
            t.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.SelectedClicked |
                              QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed
                              if editing else QAbstractItemView.NoEditTriggers)
            t.setRowCount(len(self._lines))
            currencies = [(c["code"], c["code"]) for c in self._choices["currencies"] if c["is_active"]]
            for r, ln in enumerate(self._lines):
                item = self._items.get(int(ln["item_id"])) or {"code": "", "name": "", "is_service": False}
                c = calc.get(r + 1)
                unit = next((n for u, n, _f in self._units(ln["item_id"]) if u == ln["unit_id"]), "")
                wh = "—" if item["is_service"] else (self._whs.get(ln.get("warehouse_id") or 0) or {}).get("name_ar", "")
                tax = self._taxes.get(ln.get("tax_code_id") or 0)
                name = item["name"] + (" (خدمي)" if item["is_service"] else "")
                mark = marks.get(r + 1)
                t.setItem(r, C_CODE, _cell(item["code"]))
                name_cell = _cell(name + (f"\n{'✖' if mark[0] == 'no' else '⚠'} {mark[1]}" if mark else ""),
                                  color=MARK_COLORS.get(mark[0]) if mark else None)
                name_cell.setToolTip(f"{item['code']} — {name}" + (f"\n{mark[1]}" if mark else ""))
                t.setItem(r, C_NAME, name_cell)
                t.setItem(r, C_WH, _cell(wh))
                t.setItem(r, C_UNIT, _cell(unit))
                stock = self._has_stock(ln)
                kind = ln.get("stock_kind") or self.kind_combo.currentData()
                t.setItem(r, C_KIND, _cell(KINDS[kind] if stock else "—"))
                t.setItem(r, C_COST, self._cost_cell(ln, costs.get(int(ln["item_id"]), ()), stock, posted))
                t.removeCellWidget(r, C_UNIT)
                t.removeCellWidget(r, C_CUR)
                kind_box = t.cellWidget(r, C_KIND)       # خانة لكل سطر بترجع تتبني مع كل رقم بيتكتب ← بتتستعمل تاني
                if not (editing and stock and self.SHOW_COSTS):
                    if kind_box is not None:
                        t.removeCellWidget(r, C_KIND)
                elif kind_box is not None:
                    kind_box.blockSignals(True)
                    kind_box.setCurrentIndex(kind_box.findData(kind))
                    kind_box.blockSignals(False)
                else:
                    t.setCellWidget(r, C_KIND, self._combo_cell(
                        [(name, key) for key, name in KINDS.items()], kind,
                        lambda combo, row=r: self._on_cell_kind(row, combo)))
                units = self._units(ln["item_id"])
                if editing and len(units) > 1:
                    t.setCellWidget(r, C_UNIT, self._combo_cell(
                        [(n if f == 1 else f"{n} ({fmt_qty(f)})", u) for u, n, f in units], ln["unit_id"],
                        lambda combo, row=r: self._on_cell_unit(row, combo)))
                qty_cell = _cell(fmt_qty(_dec(ln["qty"])), number=True)
                price_cell = _cell(num(ln["unit_price"]) if editing else money(ln["unit_price"]), number=True)
                disc_cell = _cell(num(ln.get("discount_pct")) if _dec(ln.get("discount_pct")) else
                                  ("0" if editing else "—"))
                for cell in (qty_cell, price_cell, disc_cell):
                    if editing:
                        cell.setFlags(cell.flags() | Qt.ItemIsEditable)
                        cell.setToolTip("اضغط مرتين أو اكتب مباشرة للتعديل")
                t.setItem(r, C_QTY, qty_cell)
                t.setItem(r, C_PRICE, price_cell)
                t.setItem(r, C_DISC, disc_cell)
                t.setItem(r, C_CUR, _cell(f"{ln.get('currency_code')} × {num(ln.get('fx_rate'))}"))
                if editing and multi:
                    t.setCellWidget(r, C_CUR, self._combo_cell(
                        currencies, ln.get("currency_code"), lambda combo, row=r: self._on_cell_currency(row, combo)))
                pre = (c["gross_amount"] - c["line_discount"]) if c else None
                t.setItem(r, C_PRE, _cell(money(pre), number=True))
                t.setItem(r, C_TAXR, _cell("—" if statement or not tax else f"{num(tax['rate'])}%"))
                vat_cell = _cell(money(c["vat_amount"]) if c else "", number=True)
                vat_cell.setToolTip("بدون ضريبة" if statement or not tax else f"{tax['name_ar']} — {num(tax['rate'])}%")
                t.setItem(r, C_VAT, vat_cell)
                t.setItem(r, C_TOTAL, _cell(money(c["total_amount"]) if c else "", number=True, bold=True))
                t.setRowHeight(r, 44 if mark else 30)
            self._tint_rows()
        finally:
            self._painting = False
            self._fit_columns(True)
        what = "النوع والكمية" if self.SHOW_COSTS else "الكمية"
        self.lines_hint.setText(f"عدد السطور: {len(self._lines)}" + (
            f" · {what} والسعر والخصم والوحدة تُعدَّل في الجدول · اضغط على اسم الصنف لتعديل السطر بالأسفل" if editing else ""))

    def _tint_rows(self) -> None:
        """السطر المفتوح تحت بلون التحديد، والسطر اللي فيه ✖ بلون (لون الخلية بيغطّي التحديد)."""
        if 0 <= self._sel < self.lines_table.rowCount():     # selectRow مابيحددش حاجة هنا، والخلية الحالية ماتتحركش
            self.lines_table.selectionModel().select(self.lines_table.model().index(self._sel, C_NAME),
                                                     QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        marks = (self._review or {}).get("lines") or {}
        was, self._painting = self._painting, True
        try:
            for r in range(self.lines_table.rowCount()):
                need = r != self._sel and marks.get(r + 1, ("",))[0] == "no"
                for column in range(self.lines_table.columnCount()):
                    cell = self.lines_table.item(r, column)
                    if cell is not None:
                        cell.setBackground(NEED_BG if need else QBrush())
        finally:
            self._painting = was

    def _cost_cell(self, ln: dict[str, Any], costs: Any, stock: bool, posted: bool):  # noqa: ANN202 - QTableWidgetItem
        """«سعر التكلفة» في الجدول (الضغط عليه بينزّل السطر واللوحة تعرض أسعاره)."""
        cost = ln.get("layer_cost")
        if not self._see_cost:
            return _cell("")
        if not stock or (cost is None and posted):
            return _cell("—")
        if cost is None:
            return _cell("اختر السعر", color=MARK_COLORS["no"], bold=True)
        cell = _cell(cost_text(_dec(cost), costs), number=True)
        cell.setToolTip(f"سعر تكلفة الوحدة الأساسية: {num(cost)}")
        return cell

    def _sync_cost_visibility(self) -> None:
        could_pick = self._can_pick
        self._read_cost_access()
        self.profit_row.setVisible(self._show_cost)
        self.lines_table.setColumnHidden(C_COST, not self._see_cost)
        if self._can_pick != could_pick:
            self._apply_cost_access()
        if not self._show_cost:
            self.profit_value.clear()
            self.review_label.setToolTip("")
            if self._review:
                self._review["profit"] = None

    def _refresh_review(self) -> None:
        if not self.same_viewer():
            return
        self._timer.stop()
        if self._table_editing():
            self._timer.start()                      # لسه بيكتب في خانة في الجدول — استنى
            return
        try:
            data = self.collect()
            review = self.service.review(data, self.current_id if self.mode != "new" else None)
        except Exception as exc:  # noqa: BLE001
            review = {"checks": [("no", messages.error_text(exc))], "calc": None, "lines": {}, "ready": False}
        self._review = review
        self._sync_cost_visibility()
        self._show_totals(review.get("calc"))
        self._show_lines()
        checks = review.get("checks") or []
        problems = [c[1] for c in checks if c[0] == "no"]
        warns = [c[1] for c in checks if c[0] == "warn"]
        posted = self._record_status() == "posted"
        if not self._lines:
            text, color = "أضف الأصناف من «إضافة صنف» بالأسفل (🔍 = أكثر من صنف)", "#64748B"
        elif self._can_pick and (missing := sum(self._needs_cost(ln) for ln in self._lines)) and not posted:
            text, color = f"✖ {lines_without_cost(missing)}", "#B91C1C"
        elif problems:
            text, color = f"✖ {len(problems)} مشكلة قبل الترحيل — {problems[0]}", "#B91C1C"
        elif posted and self.mode == "view":
            text, color = self.POSTED_TEXT, "#087443"
        else:
            text, color = ("✔ جاهزة للترحيل" + (f" · ⚠ {len(warns)} تنبيه" if warns else "")), "#087443"
        self.review_label.setText(text)
        self.review_label.setStyleSheet(f"font-weight:800; font-size:12px; padding:1px 4px; color:{color};")
        self.review_label.setToolTip("\n".join(f"{ {'ok': '✔', 'no': '✖', 'warn': '⚠', 'info': 'ℹ'}[c[0]]} {c[1]}"
                                               for c in checks))

    def _show_totals(self, calc: dict[str, Any] | None) -> None:
        calc = calc or {}
        z = Decimal("0")
        multi = self._mode() == "multi"
        cur = self._base if multi else self._currency()
        self.pre_value.setText(money(calc.get("items_total", z)))
        self.items_total_label.setText(money(calc.get("items_total", z)))
        if not self.disc_pct_edit.hasFocus():
            self.disc_pct_edit.setText(money(calc.get("discount_pct", z)).replace(",", ""))
        if not self.disc_amount_edit.hasFocus():
            self.disc_amount_edit.setText(money(calc.get("discount_amount", self._discount)).replace(",", ""))
        self.after_value.setText(money(calc.get("net_amount", z)))
        self.vat_value.setText(money(calc.get("vat_amount", z)))
        self.net_caption.setText(f"الإجمالي النهائي شامل الضريبة ({cur})")
        self.net_value.setText(money(calc.get("total_amount", z)))
        if multi and calc.get("by_currency"):
            rows = [f"{code}: {money(v['total'])} ← {money(v['total_base'])} ج" for code, v in calc["by_currency"].items()]
            self.egp_label.setText("تفصيل العملات:\n" + "\n".join(rows))
            self.egp_box.setVisible(True)
        elif cur != self._base and calc:
            self.egp_label.setText(f"بالجنيه × {fmt_rate(calc.get('rate'))} = {money(calc.get('total_base'))}")
            self.egp_box.setVisible(True)
        else:
            self.egp_box.setVisible(False)
        profit = (self._review or {}).get("profit") if self._review is not None else None
        if self._show_cost and profit:
            self.profit_value.setText(f"{money(profit['cost'])} · {money(profit['profit'])} ({num(profit['margin'])}%)")
        elif self._show_cost:
            self.profit_value.setText("—")

    # ---- الأوضاع -----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.date_edit, self.customer_edit, self.customer_button, self.ref_edit, self.kind_combo,
                self.wh_pick, self.project_button, self.source_pick, self.currency_pick, self.employee_pick,
                self.wh_combo, self.project_edit, self.pay_combo, self.due_edit, self.source_combo,
                self.currency_combo, self.incl_combo, self.einv_edit, self.employee_combo, self.note_edit,
                self.item_edit, self.item_button, self.code_edit, self.add_wh, self.add_unit, self.add_kind, self.add_qty,
                self.add_price, self.add_disc, self.add_tax, self.add_cur, self.add_rate]

    def _record_status(self) -> str | None:
        return (self.current_record or {}).get("status") if self.current_id is not None else None

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        self.cost_panel.set_editable(mode in EDITING)
        status = self._record_status()
        if mode == "view" and status == "posted":
            self.edit_button.setEnabled(False)
        if mode == "view" and (self.current_record or {}).get("invoice_no"):
            self.delete_button.setEnabled(False)
        self.rate_edit.setEnabled(mode in EDITING and self._mode() == "single" and self._currency() != self._base)
        self._on_kind()
        self._apply_multi()
        self._entry_buttons()
        if not self._filling:
            self._show_lines()                       # الخانات القابلة للتعديل في الجدول بتتفتح / تتقفل
        key = "new" if mode == "new" else (status or "new")
        text, bg, fg = STATUS_STYLE.get(key, STATUS_STYLE["new"])
        self.status_badge.setText(text)
        self.status_badge.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:10px; padding:3px 12px; "
                                        "font-weight:800; font-size:12px;")

    def update_extra_buttons(self) -> None:
        editing = self.mode in EDITING
        status = self._record_status()
        self.find_button.setEnabled(not editing)
        self.dup_button.setEnabled(not editing and self.current_id is not None and self.can("create"))
        self.post_button.setEnabled(self.can("post") and (editing and self.can("save") or status == "draft"))
        self.unpost_button.setEnabled(not editing and status == "posted" and self.can("unpost"))
        self.einv_button.setEnabled(not editing and status == "posted" and self.can("edit"))
        if self.TARGET == self.PRINT_TARGET:
            self.print_button.setEnabled(self._print_allowed())

    # ---- الأزرار -----------------------------------------------------------
    def new_record(self) -> None:
        super().new_record()
        if self.mode == "new":
            self.project_edit.setFocus()

    def edit_record(self) -> None:
        super().edit_record()
        missing = [n for n, ln in enumerate(self._lines) if self._needs_cost(ln)] if self.mode == "edit" else []
        if missing and self._can_pick:                   # مسودة من «الصرف الوهمي» أو من غير تكلفة
            self._fill_costs(missing)
            self._refresh_review()
            self._go_missing()

    def duplicate_invoice(self) -> None:
        """«تكرار»: فاتورة جديدة بنفس العميل والأصناف (من غير الأرقام) بتاريخ النهارده. سعر التكلفة اللي رصيده خلص بيتفضّى."""
        if self.current_record is None or not self.can("create"):
            return
        source = dict(self.current_record)
        lines = [dict(ln) for ln in self._lines]
        super().new_record()
        self._filling = True
        try:
            self._fill_header(source)
            self.date_edit.setDate(_qdate(dt.date.today()))
            self.due_edit.setDate(self.date_edit.date().addDays(self._terms))
            self.ref_edit.clear()
            self.einv_edit.clear()
            self.number_edit.setText("يتولّد مع الترحيل")
            self._lines = lines
            self._discount = Decimal(source.get("discount_amount") or 0)
        finally:
            self._filling = False
        self.set_mode("new")
        self._fill_costs(range(len(self._lines)), drop_finished=True)
        self._refresh_review()
        self._go_missing()

    def _problems(self) -> str:
        review = self._review or {}
        bad = [c[1] for c in review.get("checks") or [] if c[0] == "no"]
        return "\n".join(f"✖ {b}" for b in bad)

    def _cost_settled(self) -> bool:
        """السعر الظاهر في اللوحة هو اللي على السطر المفتوح — وإلا الفاتورة تتسجّل بسعر غير اللي المستخدم شايفه."""
        if self.mode in EDITING and self._can_pick and 0 <= self._sel < len(self._lines):
            shown, ln = self.cost_panel.cost(), self._lines[self._sel]
            if shown is not None and (ln.get("layer_cost") is None or _dec(ln["layer_cost"]) != shown):
                messages.warn(self, "سعر التكلفة", f"السعر المختار للسطر {self._sel + 1} لم يُعتمد بعد — اضغط "
                                                   "«تحديث السطر» لاعتماده، أو «سطر جديد» لتركه كما كان.")
                return False
        return True

    def save(self) -> None:
        if not self._cost_settled():
            return
        if self.mode in EDITING and not order_settled(self, self.project_edit):
            return
        super().save()

    def post_invoice(self) -> None:
        if not self.valid_document_dates():
            return
        if not self.post_button.isEnabled() or not self._cost_settled():
            return
        if self.mode in EDITING and not order_settled(self, self.project_edit):
            return
        self._refresh_review()
        problems = self._problems()
        if problems:
            messages.warn(self, "الترحيل", f"لا يمكن ترحيل {self.DOC_WORD} قبل إصلاح ما يلي:\n{problems}")
            if self._sel >= 0 or self.item_edit.currentData() is None:       # صنف جديد بيتكتب تحت ← يفضل زي ما هو
                self._go_missing()
            return
        total = ((self._review or {}).get("calc") or {}).get("total_base")
        if not messages.ask_yes_no(self, f"ترحيل {self.DOC_WORD}", self.POST_ASK.format(total=money(total))):
            return
        try:
            if self.mode in EDITING:
                saved = self.service.save_draft(None if self.mode == "new" else self.current_id, self.collect(),
                                                expected_version=None if self.mode == "new" else self.current_version,
                                                post=True)
                self.current_id = saved
                self.mode = "view"
            else:
                self.service.post(self.current_id, expected_version=self.current_version)
        except ConcurrentEditError as exc:
            if self.mode in EDITING:
                self.on_conflict(exc)
            else:
                self.report_error("تعذّر الترحيل", exc)
            return
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر الترحيل", exc)
            return
        self.load(self.current_id)
        self._show_credit()
        messages.info(self, "الترحيل", self.POSTED_MSG.format(label=invoice_label(self.current_record or {})))

    def unpost_invoice(self) -> None:
        if not self.unpost_button.isEnabled():
            return
        if not messages.ask_yes_no(self, "إلغاء الترحيل", self.UNPOST_ASK):
            return
        try:
            self.service.unpost(self.current_id, expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر إلغاء الترحيل", exc)
            return
        self.load(self.current_id)
        self._show_credit()

    def edit_e_invoice(self) -> None:
        if not self.einv_button.isEnabled() or self.current_record is None:
            return
        text, ok = QInputDialog.getText(self, "الرقم الإلكتروني", "الرقم الإلكتروني للفاتورة (من المنظومة):",
                                        text=self.current_record.get("e_invoice_no") or "")
        if not ok:
            return
        try:
            self.service.set_e_invoice_no(self.current_id, text, expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر حفظ الرقم الإلكتروني", exc)
            return
        self.load(self.current_id)

    def refresh_screen(self) -> None:
        self._load_choices()
        self._filling = True
        try:
            self._fill_header_choices()
            self._fill_add_choices()
        finally:
            self._filling = False
        super().refresh_screen()
        if self.current_id is None:
            self._refresh_review()

    def open_lookup(self) -> None:
        if self.mode in EDITING:
            return
        dialog = SalesInvoiceSearchDialog(self.service, self, title=self.SEARCH_TITLE)
        if dialog.exec() and dialog.selected_id is not None:
            self.load(dialog.selected_id)

    def _pick(self, combo: QComboBox, title: str) -> None:
        """🔍 جنب أي خانة اختيار: نفس اختيارات القايمة في نافذة بحث."""
        from app.ui.dialogs.lookup_dialog import LookupDialog

        rows = [{"id": combo.itemData(i), "name": combo.itemText(i)} for i in range(combo.count())
                if combo.itemData(i) is not None]
        dialog = LookupDialog(title, [("name", "الاسم")], rows, parent=self)
        if dialog.exec() and dialog.selected_id is not None:
            self._set_combo(combo, dialog.selected_id)

    def _item_rows(self) -> list[dict[str, Any]]:
        return [{"id": i["id"], "code": i["code"], "name": i["name"], "unit_name": i["unit_name"],
                 "price": money(i["sale_price"]) if i["sale_price"] is not None else "—",
                 "kind": "خدمي" if i["is_service"] else "مخزني"} for i in self._choices["items"]
                if i["is_active"] and self._item_allowed(i)]

    def _find_items(self) -> None:
        """🔍 الأصناف: صنف واحد ← بينزل في «إضافة صنف» · أكتر من صنف (Ctrl / Shift) ← بينزلوا في الجدول على طول."""
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog("الأصناف (Ctrl / Shift = أكثر من صنف)",
                              [("code", "الكود"), ("name", "الاسم"), ("unit_name", "الوحدة"), ("price", "سعر البيع"),
                               ("kind", "النوع")], self._item_rows(), parent=self, multi=True)
        if not dialog.exec() or not dialog.selected_ids:
            return
        if len(dialog.selected_ids) == 1:
            self.item_edit.set_value(dialog.selected_ids[0])
            if self.SHOW_COSTS:
                self._after_item()
            else:
                self._focus(self.add_qty)
        else:
            self.add_items(list(dialog.selected_ids))

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export") or not self._lines:
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل",
                                              f"{invoice_label(self.current_record or {'draft_no': ''})}.xlsx",
                                              "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        self._sync_cost_visibility()
        visible = [c for c in range(len(HEADERS)) if c == C_CODE or not self.lines_table.isColumnHidden(c)]
        columns = [(str(c), HEADERS[c]) for c in visible]
        rows = [{str(c): (self.lines_table.item(r, c).text() if self.lines_table.item(r, c) else "")
                 for c in visible} for r in range(self.lines_table.rowCount())]
        try:
            export_rows_to_excel(Path(path), self.TITLE, columns, rows, lambda _k, v, _r: v,
                                 before_save=self._cost_guard(owner, C_COST in visible))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"تم تصدير {len(rows)} صنف.")

    def _cost_guard(self, owner, with_cost: bool):  # noqa: ANN001, ANN202
        """قبل كتابة الملف: ``export_guard`` + لو فيه سعر التكلفة، لسه معاه صلاحية يشوفه."""
        guard = self.export_guard(owner)

        def check() -> None:
            guard()
            if with_cost:
                PermissionService.require_any(self.code("view"), self.code("show_cost"), self.code("create"),
                                              self.code("edit"))

        return check

    # ---- الـ Base -------------------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        return []

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_invoice(int(record_id))

    def _fill_header(self, rec: dict[str, Any]) -> None:
        self.date_edit.setDate(_qdate(rec["invoice_date"]))
        self.customer_edit.set_party(rec["customer_id"])
        self._on_customer(rec["customer_id"])
        self.ref_edit.setText(rec.get("customer_ref") or "")
        self._set_combo(self.kind_combo, rec.get("stock_kind") or "invoice")
        self._set_combo(self.wh_combo, rec.get("warehouse_id"), rec.get("warehouse_name"))
        self.project_edit.set_party(rec.get("project_id"))
        self._set_combo(self.employee_combo, rec.get("employee_id"), rec.get("employee_name"))
        self._set_combo(self.pay_combo, rec.get("pay_kind") or "credit")
        if rec.get("due_date"):
            self.due_edit.setDate(_qdate(rec["due_date"]))
        if rec.get("pay_kind") == "cash":
            source = f"{rec['source_kind']}:{rec['treasury_id'] or rec['bank_account_id']}"
            self._set_combo(self.source_combo, source, rec.get("treasury_name") or rec.get("bank_name"))
        self._set_combo(self.currency_combo, MULTI if rec.get("currency_mode") == "multi" else rec["currency_code"],
                        rec["currency_code"])
        self.rate_edit.setText(num(rec.get("fx_rate")) if rec.get("currency_mode") != "multi" else "")
        self._set_combo(self.incl_combo, bool(rec.get("prices_include_vat")))
        self.einv_edit.setText(rec.get("e_invoice_no") or "")
        self.note_edit.setText(rec.get("description") or "")
        self._on_pay()
        self._apply_multi()

    def fill_form(self, record: dict) -> None:
        self._filling = True
        try:
            self._fill_header(record)
            self.number_edit.setText(invoice_label(record))
            self._discount = Decimal(record.get("discount_amount") or 0)
            self._lines = [{"item_id": int(ln["item_id"]), "warehouse_id": ln["warehouse_id"],
                            "unit_id": int(ln["unit_id"]), "qty": Decimal(ln["qty"]),
                            "unit_price": Decimal(ln["unit_price"]), "discount_pct": Decimal(ln["discount_pct"]),
                            "tax_code_id": ln["tax_code_id"], "currency_code": ln["currency_code"],
                            "fx_rate": Decimal(ln["fx_rate"]), "stock_kind": ln.get("stock_kind"),
                            "layer_cost": ln.get("layer_cost")} for ln in record.get("lines") or []]
            self._sel = -1
            self.clear_entry()
        finally:
            self._filling = False
        self._refresh_review()

    def clear_form(self) -> None:
        self._filling = True
        try:
            today = dt.date.today()
            self.number_edit.setText("يتولّد مع الترحيل")
            self.date_edit.setDate(_qdate(today))
            self.customer_edit.set_value(None)
            self.tax_no_edit.clear()
            self.credit_edit.clear()
            self._terms, self._customer_tax = 0, None
            self.ref_edit.clear()
            self.kind_combo.setCurrentIndex(0)
            default_wh = next((int(w["id"]) for w in self._choices["warehouses"]
                               if w["is_default"] and w["is_active"] and self._wh_allowed(w)), None)
            self._set_combo(self.wh_combo, default_wh)
            self.project_edit.set_party(None)
            self.employee_combo.setCurrentIndex(0)
            self.pay_combo.setCurrentIndex(0)
            self.due_edit.setDate(_qdate(today))
            if self.source_combo.count():
                self.source_combo.setCurrentIndex(0)
            self._set_combo(self.currency_combo, self._base)
            self.rate_edit.setText("1")
            self.incl_combo.setCurrentIndex(0)
            self.einv_edit.clear()
            self.note_edit.clear()
            self._discount = Decimal("0")
            self._lines = []
            self.clear_entry()
            self._on_pay()
        finally:
            self._filling = False
        self.pages.setCurrentIndex(0)
        self.tab_group.button(0).setChecked(True)
        self._refresh_review()

    def collect(self) -> dict:
        self.date_edit.require_valid()
        if self.due_edit not in self.unused_dates():
            self.due_edit.require_valid()
        kind, _sep, sid = str(self.source_combo.currentData() or "").partition(":")
        source = (kind or None, int(sid) if sid else None)
        mode = self._mode()
        return {"invoice_date": _pydate(self.date_edit.date()), "customer_id": self.customer_edit.currentData(),
                "customer_ref": self.ref_edit.text(), "e_invoice_no": self.einv_edit.text(),
                "stock_kind": self.kind_combo.currentData(), "prices_include_vat": bool(self.incl_combo.currentData()),
                "pay_kind": self.pay_combo.currentData(), "due_date": _pydate(self.due_edit.date()),
                "source_kind": source[0], "treasury_id": source[1] if source[0] == "treasury" else None,
                "bank_account_id": source[1] if source[0] == "bank" else None,
                "warehouse_id": self.wh_combo.currentData(), "project_id": self.project_edit.currentData(),
                "employee_id": self.employee_combo.currentData(),
                "currency_mode": mode, "currency_code": self._currency(),
                "fx_rate": self.rate_edit.text() if mode == "single" else "1",
                "discount_amount": self._discount if mode == "single" else 0,
                "description": self.note_edit.text(),
                "lines": [{**ln, "fx_rate": ln["fx_rate"] if mode == "multi" else self.rate_edit.text()}
                          for ln in self._lines]}

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.service.save_draft(record_id, payload,
                                       expected_version=None if record_id is None else self.current_version)

    def delete_record(self, record_id: Any) -> None:
        self.service.delete_invoice(int(record_id), expected_version=self.current_version)


class SalesInvoiceSearchDialog(QDialog):
    """البحث عن فاتورة بيع (F1): فترة + حالة + كلمة (رقم / عميل / رقم أمر العميل / الرقم الإلكتروني / صنف) + صفحات."""

    COLUMNS = [("invoice_no", "رقم الفاتورة"), ("invoice_date", "التاريخ"), ("customer_name", "العميل"),
               ("customer_ref", "رقم أمر العميل"), ("e_invoice_no", "الرقم الإلكتروني"), ("total", "الإجمالي"),
               ("status", "الحالة")]

    def __init__(self, service: SalesInvoiceService, parent: QWidget | None = None,
                 title: str = "بحث — فواتير البيع") -> None:
        super().__init__(parent)
        self.service = service
        self.selected_id: Any = None
        self.page = 1
        self.setWindowTitle(title)
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(960, 560)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        today = dt.date.today()
        self.date_from, self.date_to = _date_edit(), _date_edit()
        self.date_from.setDate(_qdate(today.replace(month=1, day=1)))
        self.status = QComboBox()
        for text, value in (("الكل", "all"), ("مسودات", "draft"), ("مرحّلة", "posted")):
            self.status.addItem(text, value)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText("🔍 رقم الفاتورة أو العميل أو رقم أمر العميل أو الرقم الإلكتروني أو الصنف…")
        for w, label in ((self.date_from, "من"), (self.date_to, "إلى"), (self.status, "الحالة")):
            top.addWidget(QLabel(label))
            top.addWidget(w)
        top.addWidget(self.keyword, 1)
        layout.addLayout(top)
        self.table = DataTable(self.COLUMNS, formatter=self._format)
        layout.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        self.count = QLabel("")
        bottom.addWidget(self.count, 1)
        self.prev_button = QPushButton("→ السابق")
        self.next_button = QPushButton("التالي ←")
        choose = QPushButton("فتح")
        choose.setStyleSheet(button_qss("green"))
        close = QPushButton("إغلاق")
        close.setStyleSheet(button_qss("gray"))
        for b in (self.prev_button, self.next_button, choose, close):
            bottom.addWidget(b)
        layout.addLayout(bottom)
        self.prev_button.clicked.connect(lambda: self._go(self.page - 1))
        self.next_button.clicked.connect(lambda: self._go(self.page + 1))
        choose.clicked.connect(self._choose)
        close.clicked.connect(self.reject)
        self.table.doubleClicked.connect(lambda _i: self._choose())
        self.keyword.returnPressed.connect(lambda: self._go(1))
        self.keyword.textChanged.connect(lambda _t: self._go(1))
        for w in (self.date_from, self.date_to):
            w.dateChanged.connect(lambda _d: self._go(1))
        self.status.currentIndexChanged.connect(lambda _i: self._go(1))
        self._go(1)
        self.keyword.setFocus()

    @staticmethod
    def _format(key: str, value: Any, row: dict) -> str:
        if key == "invoice_no":
            return invoice_label(row)
        if key == "invoice_date":
            return value.strftime("%d-%m-%Y") if value else ""
        if key == "total":
            return f"{money(row['total_amount'])} {row['currency_code'] if row['currency_mode'] == 'single' else 'ج'}"
        if key == "status":
            return "مرحّلة ✔" if value == "posted" else "مسودة"
        return "" if value is None else str(value)

    def _args(self) -> tuple:
        self.date_from.require_valid()
        self.date_to.require_valid()
        return (_pydate(self.date_from.date()), _pydate(self.date_to.date()), self.status.currentData(),
                self.keyword.text().strip())

    def _go(self, page: int) -> None:
        try:
            counts = self.service.count_invoices(*self._args())
            pages = max(1, -(-counts["total"] // PAGE_SIZE))
            self.page = min(max(1, page), pages)
            rows = self.service.list_invoices(*self._args(), page=self.page)
        except Exception as exc:  # noqa: BLE001
            self.table.set_rows([])
            self.count.clear()
            messages.show_error(self, "تعذّر البحث", exc)
            return
        self.table.set_rows(rows)
        if rows:
            self.table.select_index(0)
        self.count.setText(f"{counts['total']} فاتورة (مسودات {counts['drafts']} · مرحّلة {counts['posted']}) · "
                           f"صفحة {self.page} من {pages}")
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)

    def _choose(self) -> None:
        if not valid_input_dates(self):
            return
        record_id = self.table.current_id()
        if record_id is None:
            return
        self.selected_id = record_id
        self.accept()
