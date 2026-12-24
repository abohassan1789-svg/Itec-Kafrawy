"""شاشة المرتجعات — المشترك بين «مرتجع المبيعات» و«مرتجع المشتريات» (نفس التصميم — قرار المستخدم 2026-11-28) بشكل الفاتورة
السعودية وأخضر البرنامج.

```
↩ المرتجع [مسودة]                                                      المستخدم · التاريخ
[🔍][＋ جديد][💾 حفظ][✎ تعديل][⟳ تحديث][✔✔ ترحيل][↩ إلغاء الترحيل][🗑 حذف][✕ إلغاء][⇩ تصدير][⇥ خروج] ☐ مخزن ☐ وحدة
┌ 📅 بيانات المرتجع  [الأساسية][الدفع والعملة][إضافية] ─────────────────────────────────────────────┐
│  رقم المرتجع · التاريخ · أمر التوريد 🔍 · الطرف 🔍 · رقم المستند عنده · النوع · المخزن · السبب ⚙    │
└────────────────────────────────────────────────────────────────────────────────────────────────┘
┌ ◔ الإجماليات (320) ┐ ┌ ☰ تفاصيل المرتجع ───────────────────────────────────────────────────────┐
│ قبل الضريبة · ض.ق.م │ │ اسم الصنف │ نوع البضاعة │ سعر التكلفة │ الكمية │ السعر │ الفاتورة │ … │ الإجمالي│
│ ■ الإجمالي          │ │                                                                           │
└────────────────────┘ └──────────────────────────────────────────────────────────────────────────┘
┌ 🏷 إضافة صنف                   [📋 الفواتير][⤺ إرجاع كل الفاتورة] ┐ ┌ 💰 أسعار التكلفة ──────────────┐
│ [من فاتورة ▾][الصنف من الفاتورة ▾ / الصنف 🔍][المخزن][الوحدة]   │ │ [100.00 الرصيد 2] [115.00 الرصيد 5] │
│ [نوع البضاعة][سعر التكلفة][الرصيد][السعر][الكمية][الضريبة]       │ │                                  │
│ المتبقي للإرجاع · الرصيد بعدها      [＋ إضافة][تفريغ][حذف]       │ │                                  │
└───────────────────────────────────────────────────────────────┘ └──────────────────────────────────┘
```
* «من فاتورة» = فواتير الطرف المرحّلة (بنفس النوع والعملة) — أو «بدون فاتورة» (الصنف من كل الأصناف، والسعر من
  ``_free_price``). المرتجع الواحد ممكن يبقى من أكتر من فاتورة · «📋» = الواجهة المنبثقة.
* **سعر التكلفة** (``CostEntryMixin`` ونفس لوحة شاشة البيع): المربوط بفاتورة بسعر سطرها ومايتغيّرش (اللوحة سعر واحد
  مقفول) · الحر بيتختار من ``_cost_rows``.
* السعر بيتملى بسعر الفاتورة (بعد الخصومات — قبل الضريبة) ويتغيّر.
* الضغط على سطر بينزّله تحت ويبقى «تحديث السطر» (الجدول نفسه للقراية) · المراجعة بتتحسب وانت بتكتب و«ترحيل» بيوقف لو فيه ✖.
* «⚙» جنب «سبب المرتجع» = نافذة الأسباب (إضافة · تعديل · إيقاف · مسح).

الشاشة بتورث ``ReturnScreen`` وتحدد ``PARTY`` و``SERVICE`` والنصوص، وتكتب ``_cost_rows`` و``_free_price``، ومعاهم اللي
بيختلف عندها.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyledItemDelegate,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from app.security.session import SESSION
from app.services.errors import BusinessError, ConcurrentEditError
from app.services.purchase_return_service import return_label
from app.services.stock_ledger_service import KINDS, fmt_qty
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, MODE_NAMES, BaseScreen, align_form_right, export_rows_to_excel
from app.ui.common.cost_entry import CostEntryMixin
from app.ui.common.invoice_print import InvoicePrintMixin
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.party_edit import order_edit, order_settled
from app.ui.dialogs.return_dialogs import QSS, InvoicePickerDialog, ReasonsDialog, ReturnParty, ReturnSearchDialog
from app.ui.screens.purchase_invoices_screen import (
    MARK_COLORS,
    _cell,
    _date_edit,
    _dec,
    _pydate,
    _qdate,
    button_qss,
    money,
    num,
)

STATUS_STYLE = {"draft": ("مسودة", "#FEF3C7", "#92400E"), "posted": ("مرحّل ✔", "#E7F6EE", "#087443"),
                "new": ("جديد", "#EFF6FF", "#1D4ED8")}
(C_CODE, C_NAME, C_WH, C_KIND, C_COST, C_UNIT, C_QTY, C_PRICE, C_SRC, C_PRE, C_TAXR, C_VAT, C_TOTAL) = range(13)
# نفس عناوين فاتورة البيع القصيرة عشان «اسم الصنف» ياخد عرض في 1366×768.
HEADERS = ["رقم الصنف", "اسم الصنف", "المخزن", "نوع البضاعة", "سعر التكلفة", "الوحدة", "الكمية", "السعر",
           "الفاتورة الأصلية", "قبل الضريبة", "ض %", "الضريبة", "الإجمالي"]
FREE = "__free__"


class _DetailsDelegate(QStyledItemDelegate):
    """تفاصيل الاختيار في القايمة المفتوحة بس: في الخانة المقفولة كانت بتقص المهم («63» تبان «3»، ورقم الفاتورة من غير أوله)."""

    ROLE = Qt.UserRole + 1

    def initStyleOption(self, option, index) -> None:  # noqa: ANN001, N802 - Qt
        super().initStyleOption(option, index)
        option.text += index.data(self.ROLE) or ""


class ReturnScreen(CostEntryMixin, InvoicePrintMixin, BaseScreen):
    COST_KEY = "unit_cost"
    NAME_COLUMN, COST_COLUMN = C_NAME, C_COST
    PICK_ITEM_TEXT = "اختر الفاتورة ثم الصنف، أو «بدون فاتورة» لأي صنف"
    ICON = "↩"
    NEW_TEXT = "جديد"

    # ---- اللي كل شاشة بتحدده -------------------------------------------------------------
    PARTY: ReturnParty
    SERVICE: type
    KIND_ON_LINE = True                        # نوع البضاعة على السطر (وإلا على المستند كله)
    DOC_NAME: str                              # عنوان الطباعة
    NUMBER_SAMPLE: str
    SUBTITLE: str
    NOTE_HINT: str                             # خانة رقم المستند عند الطرف
    PAY_TEXTS: tuple[str, str]                 # آجل · نقدي
    SOURCE_LABEL: str                          # الخزينة أو البنك في النقدي
    SOURCE_TIP: str
    VAT_LABEL: str
    BALANCE_TIP: str                           # خانة «الرصيد» بتاعة سعر التكلفة
    PICK_COST_TEXT: str
    POST_TIP: str
    POSTED_TEXT: str
    POST_QUESTION: str
    UNPOST_QUESTION: str

    def _free_price(self, item_id: int) -> tuple[Decimal | None, str]:
        """سعر الوحدة الأساسية بالجنيه للسطر الحر ← (السعر، اسمه)."""
        raise NotImplementedError

    def _orders(self, project_id: int | None = None) -> list[dict[str, Any]]:
        return self.service.orders(project_id)

    def __init__(self, service: Any = None, parent: QWidget | None = None) -> None:
        self.service = service or self.SERVICE()
        self._choices: dict[str, Any] = {}
        self._lines: list[dict[str, Any]] = []
        self._sel = -1
        self._filling = False
        self._review: dict[str, Any] | None = None
        self._src_lines: dict[int, dict] = {}            # سطور الفاتورة المختارة في «إضافة صنف» (id ← السطر)
        self._was_free: bool | None = None               # «بدون فاتورة» كانت مختارة قبل آخر تغيير
        self._price_info: tuple[Any, tuple] = (None, (None, ""))      # آخر سعر اتجاب للصنف الحر
        self._auto_price = ""                            # السعر اللي اتملى لوحده (المكتوب باليد مابيتغيّرش)
        self._auto_source: tuple[str, str] | None = None  # كمية وسعر سطر الفاتورة زي ما اتملوا
        self._init_costs()
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._refresh_review)
        self._load_choices()
        super().__init__(parent)
        latest = self.service.list_returns(None, None, page_size=1)
        if latest:
            self.load(latest[0]["id"])
        else:
            self._refresh_review()

    # ---- البناء ------------------------------------------------------------
    def _load_choices(self) -> bool:
        """``False`` = فشل التحميل. وقت «تحديث» الاختيارات المحمّلة من قبل بتفضل، والمستند المفتوح زي ما هو."""
        try:
            self._choices = self.service.choices()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
            if self._choices:
                return False
            self._choices = {"warehouses": [], "items": [], "units": {}, "tax_codes": [],
                             "currencies": [], "treasuries": [], "banks": [], "base_currency": "EGP",
                             "reasons": []}
        self._items = {int(i["id"]): i for i in self._choices["items"]}
        self._whs = {int(w["id"]): w for w in self._choices["warehouses"]}
        self._taxes = {int(t["id"]): t for t in self._choices["tax_codes"]}
        self._base = self._choices.get("base_currency") or "EGP"
        return True

    def _build_ui(self) -> None:
        self.setObjectName("returnScreen")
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
        hidden = self._build_list_box()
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
        self.print_button = self._tb("طباعة / PDF", "green", self.preview_invoice, "معاينة المرتجع المحفوظ وطباعته")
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
        self.find_button = self._tb("🔍", "green", self.open_lookup, "بحث عن مرتجع (F1)")
        self.find_button.setMinimumWidth(40)
        self.new_button = self._tb("＋ جديد", "green", self.new_record)
        self.save_button = self._tb("💾 حفظ", "green", self.save, "حفظ مسودة")
        self.edit_button = self._tb("✎ تعديل", "blue", self.edit_record)
        self.refresh_button = self._tb("⟳ تحديث", "blue", self.refresh_screen)
        self.post_button = self._tb("✔✔ ترحيل", "blue", self.post_return,
                                    f"{self.POST_TIP} (أثناء التعديل = حفظ + ترحيل)")
        self.unpost_button = self._tb("↩ إلغاء الترحيل", "blue", self.unpost_return)
        self.delete_button = self._tb("🗑 حذف", "red", self.delete)
        self.cancel_button = self._tb("✕ إلغاء", "white", self.cancel)
        self.export_button = self._tb("⇩ تصدير", "gray", self.export_excel, "أصناف المرتجع المفتوح إلى إكسل")
        self.exit_button = self._tb("⇥ خروج", "gray", self.close)
        shown = [(self.find_button, True), (self.new_button, self.has_action("create")),
                 (self.save_button, self.has_action("save")), (self.edit_button, self.has_action("edit")),
                 (self.refresh_button, True), (self.post_button, self.has_action("post")),
                 (self.unpost_button, self.has_action("unpost")), (self.delete_button, self.has_action("delete")),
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
        for box in (self.show_wh, self.show_unit):
            box.setToolTip(f"إظهار عمود {box.text()} في الجدول")
            box.toggled.connect(self._apply_columns)
            layout.addWidget(box)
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

    def _small_button(self, text: str, slot, tip: str = "") -> QPushButton:
        button = QPushButton(text)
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
        card, layout, head = self._card("📅 بيانات المرتجع")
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

        self.number_edit = QLineEdit()
        self.number_edit.setReadOnly(True)
        self.number_edit.setToolTip(f"الرقم الرسمي ({self.NUMBER_SAMPLE}) يصدر مع أول ترحيل — وللمسودة رقم مؤقت")
        self.date_edit = _date_edit()
        self.date_edit.dateChanged.connect(self._on_date)
        self.party_edit = self.PARTY.search_field(f"اكتب كود أو اسم {self.PARTY.name}… ثم Enter", self.service)
        self.party_edit.value_changed.connect(self._on_party)
        self.party_button = self._small_button("🔍", self.party_edit.open_search)
        self.project_edit = order_edit(self._orders)
        self.project_edit.value_changed.connect(self._on_project)
        self.project_button = self._small_button("🔍", self.project_edit.open_search)
        self.note_no_edit = QLineEdit()
        self.note_no_edit.setPlaceholderText(self.NOTE_HINT)
        self.note_no_edit.textChanged.connect(self._changed)
        self.kind_combo = QComboBox()
        self.kind_combo.addItem("فاتورة", "invoice")
        self.kind_combo.addItem("بيان", "statement")
        self.kind_combo.currentIndexChanged.connect(self._on_kind)
        self.wh_combo = QComboBox()
        self.wh_combo.setToolTip("مخزن الأصناف التي بدون فاتورة (المرتبط بفاتورة يبدأ بمخزن سطرها)")
        self.wh_combo.currentIndexChanged.connect(self._on_header_wh)
        self.reason_combo = QComboBox()
        self.reason_combo.currentIndexChanged.connect(self._changed)
        self.reason_button = self._small_button("⚙", self.manage_reasons, "أسباب المرتجع (إضافة · تعديل · إيقاف)")
        page1 = self._grid([self._field("رقم المرتجع", self.number_edit), self._field("التاريخ", self.date_edit),
                            self._field("أمر التوريد", self.project_edit, self.project_button),
                            self._field(f"اسم {self.PARTY.name}", self.party_edit, self.party_button),
                            self._field(self.PARTY.note_label, self.note_no_edit), self._field("النوع", self.kind_combo),
                            self._field("المخزن الافتراضي", self.wh_combo),
                            self._field("سبب المرتجع", self.reason_combo, self.reason_button)])
        self.pay_combo = QComboBox()
        for text, kind in zip(self.PAY_TEXTS, ("credit", "cash")):
            self.pay_combo.addItem(text, kind)
        self.pay_combo.currentIndexChanged.connect(self._on_pay)
        self.source_combo = QComboBox()
        self.source_combo.setToolTip(self.SOURCE_TIP)
        self.source_combo.currentIndexChanged.connect(self._changed)
        self.source_box = self._field(self.SOURCE_LABEL, self.source_combo)
        self.currency_combo = QComboBox()
        self.currency_combo.setToolTip("عملة المرتجع — الأصناف المرتبطة بفاتورة تأخذ سعر صرف فاتورتها")
        self.currency_combo.currentIndexChanged.connect(self._on_currency)
        self.rate_edit = QLineEdit()
        self.rate_edit.setPlaceholderText("سعر الصرف")
        self.rate_edit.setToolTip("للأصناف التي بدون فاتورة (قيمة وحدة العملة بالجنيه)")
        self.rate_edit.textChanged.connect(self._changed)
        self.rate_edit.textChanged.connect(self._reprice)
        cur_row = QWidget()
        cur_lay = QHBoxLayout(cur_row)
        cur_lay.setContentsMargins(0, 0, 0, 0)
        cur_lay.setSpacing(4)
        cur_lay.addWidget(self.currency_combo, 2)
        cur_lay.addWidget(self.rate_edit, 1)
        page2 = self._grid([self._field("نوع المرتجع", self.pay_combo), self.source_box,
                            self._field("العملة وسعر الصرف", cur_row), *self._more_pay_fields()])
        self.note_edit = QLineEdit()
        self.note_edit.textChanged.connect(self._changed)
        page3 = self._grid([self._field("ملاحظات", self.note_edit)])
        for page in (page1, page2, page3):
            self.pages.addWidget(page)
        layout.addWidget(self.pages)
        self._fill_header_choices()

    def _more_pay_fields(self) -> list[QWidget]:
        return []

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
        self.pre_value = self._summary(tl, "إجمالي المرتجع قبل الضريبة")
        self.vat_value = self._summary(tl, self.VAT_LABEL)
        net = QFrame()
        net.setObjectName("netBox")
        nl = QHBoxLayout(net)
        nl.setContentsMargins(12, 6, 12, 6)
        self.net_caption = QLabel("الإجمالي شامل الضريبة")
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
        el.setContentsMargins(12, 5, 12, 5)
        self.egp_label = QLabel("")
        self.egp_label.setWordWrap(True)
        self.egp_label.setStyleSheet("color:#1D4ED8; font-weight:800;")
        el.addWidget(self.egp_label)
        tl.addWidget(self.egp_box)
        self.balance_value = self._summary(tl, f"رصيد {self.PARTY.name}")
        self.balance_value.setStyleSheet("font-size:12px;")                  # رقمين: قبل ← بعد
        self.review_label = QLabel("")
        self.review_label.setWordWrap(True)
        self.review_label.setAlignment(Qt.AlignTop | Qt.AlignLeading)
        self.review_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)     # بياخد الباقي، والكل في التلميح
        self.review_label.setMinimumHeight(34)
        tl.addWidget(self.review_label, 1)
        row.addWidget(totals)
        details, dl, dh = self._card("☰ تفاصيل المرتجع")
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
        dl.addWidget(self.lines_table, 1)
        footer = QFrame()
        footer.setObjectName("tableFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(14, 4, 14, 4)
        cap = QLabel("إجمالي المرتجع قبل الضريبة")
        cap.setStyleSheet("color:#0B3B23; font-weight:800;")
        self.items_total_label = QLabel("0.00")
        self.items_total_label.setObjectName("sumValue")
        fl.addWidget(cap)
        fl.addStretch(1)
        fl.addWidget(self.items_total_label)
        dl.addWidget(footer)
        row.addWidget(details, 1)
        return row

    def _summary(self, layout: QVBoxLayout, label: str) -> QLabel:
        frame = QFrame()
        frame.setObjectName("summaryRow")
        h = QHBoxLayout(frame)
        h.setContentsMargins(10, 2, 10, 2)
        caption = QLabel(label)
        caption.setObjectName("sumCaption")
        h.addWidget(caption, 1)
        value = QLabel("0.00")
        value.setObjectName("sumValue")
        value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        h.addWidget(value)
        layout.addWidget(frame)
        return value

    def _build_add_row(self) -> QHBoxLayout:
        self._make_cost_panel().balance_edit.setToolTip(self.BALANCE_TIP)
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
        card, layout, head = self._card("🏷 إضافة صنف")
        self.add_title = card.findChild(QLabel, "sectionTitle")
        self.inv_combo = QComboBox()
        self.inv_combo.setToolTip(f"فواتير {self.PARTY.name} المرحّلة (بنفس النوع والعملة) — أو «بدون فاتورة»")
        self.inv_combo.setItemDelegate(_DetailsDelegate(self.inv_combo))
        self.inv_combo.view().setMinimumWidth(340)
        self.inv_combo.currentIndexChanged.connect(self._on_invoice)
        self.src_combo = QComboBox()
        self.src_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.src_combo.setItemDelegate(_DetailsDelegate(self.src_combo))
        self.src_combo.view().setMinimumWidth(460)
        self.src_combo.currentIndexChanged.connect(self._on_source)
        self.item_edit = LookupEdit("اكتب كود الصنف أو اسمه…")
        self.item_edit.value_changed.connect(self._on_item)
        self.item_edit.returnPressed.connect(self._after_item)
        self.item_button = self._small_button("🔍", self._find_item, "بحث عن صنف")
        self.add_wh = QComboBox()
        self.add_wh.currentIndexChanged.connect(self._load_costs)
        self.add_unit = QComboBox()
        self.add_unit.currentIndexChanged.connect(self._on_unit)
        self._make_cost_fields()
        self.add_kind.setToolTip("رصيد البضاعة الذي يعود إليه الصنف — والضريبة على نوع المرتجع نفسه")
        self.add_price = QLineEdit()
        self.add_price.returnPressed.connect(self._after_price)
        self.add_qty = QLineEdit("1")
        self.add_qty.returnPressed.connect(self.add_line)
        self.add_qty.textChanged.connect(self._update_info)
        for edit in (self.add_qty, self.add_price):
            edit.setMaximumWidth(95)
        self.add_tax = QComboBox()
        self.add_button = QPushButton("＋ إضافة إلى المرتجع")
        self.add_button.setStyleSheet(button_qss("green"))
        self.add_button.clicked.connect(self.add_line)
        self.clear_button = QPushButton("✎ تفريغ")
        self.clear_button.setStyleSheet(button_qss("white"))
        self.clear_button.clicked.connect(self.clear_entry)
        self.remove_button = QPushButton("🗑 حذف الصنف")
        self.remove_button.setStyleSheet(button_qss("white") + "QPushButton { color:#DC2626; }")
        self.remove_button.clicked.connect(self.remove_line)
        self.all_button = QPushButton("⤺ إرجاع كل الفاتورة")
        self.all_button.setStyleSheet(button_qss("white") + "QPushButton { color:#137A38; border-color:#137A38; }")
        self.all_button.setToolTip("ينزل كل المتبقي من الفاتورة المختارة في المرتجع")
        self.all_button.clicked.connect(self.return_all)
        # «📋 فواتير المبيعات / المشتريات» (طلب المستخدم 2026-11-28): واجهة منبثقة — الفواتير فوق وتفاصيل المختارة تحت.
        self.pick_button = QPushButton(f"📋 {self.PARTY.invoices}")
        self.pick_button.setStyleSheet(button_qss("green"))
        self.pick_button.setCursor(Qt.PointingHandCursor)
        self.pick_button.setToolTip(f"اختيار الأصناف المرتجعة من {self.PARTY.invoices} المرحّلة")
        self.pick_button.clicked.connect(self.pick_from_invoices)
        buttons = (self.add_button, self.clear_button, self.remove_button, self.pick_button, self.all_button)
        for b in buttons:
            font = QFont(b.font())
            font.setPixelSize(12)
            font.setBold(True)
            b.setFont(font)
            b.setMinimumWidth(QFontMetrics(font).horizontalAdvance(b.text()) + 24)
            b.setFixedHeight(34 if b in buttons[:3] else 26)
        head.addWidget(self.pick_button)                 # مع الفاتورة مش مع السطر، وسطر الأزرار مايتزحمش
        head.addWidget(self.all_button)
        inv_box = self._field("من فاتورة", self.inv_combo)
        inv_box.setMinimumWidth(240)                     # رقم الفاتورة وتاريخها كاملين
        self.src_box = self._field("الصنف من الفاتورة", self.src_combo)
        self.item_box = self._field("الصنف", self.item_edit, self.item_button)
        for box in (self.src_box, self.item_box):
            box.setMinimumWidth(240)
        layout.addLayout(self._entry_row([(inv_box, 2), (self.src_box, 3), (self.item_box, 3),
                                          (self._field("المخزن", self.add_wh), 1), (self._field("الوحدة", self.add_unit), 1)]))
        layout.addLayout(self._entry_row([*([(self.add_kind_box, 0)] if self.KIND_ON_LINE else ()),
                                          *((box, 0) for box in self._cost_boxes),
                                          (self._field("السعر", self.add_price), 0), (self._field("الكمية", self.add_qty), 0),
                                          (self._field("الضريبة", self.add_tax), 1)]))
        self.info_label = QLabel("")
        self.info_label.setObjectName("infoLabel")
        self.info_label.setWordWrap(True)
        layout.addLayout(self._entry_row([(self.info_label, 1), *((b, 0) for b in buttons[:3])]))
        return card

    # ---- الاختيارات ---------------------------------------------------------
    def _fill_header_choices(self) -> None:
        self.project_edit.set_party(None)
        self.party_edit.set_party(None)
        self.wh_combo.blockSignals(True)
        self.wh_combo.clear()
        for w in self._choices["warehouses"]:
            if w["is_active"] and not w["is_virtual"]:
                self.wh_combo.addItem(f"{w['code']} — {w['name_ar']}", int(w["id"]))
        self.wh_combo.blockSignals(False)
        self._fill_reasons()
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
        self.currency_combo.blockSignals(False)

    def _fill_reasons(self, keep: Any = None) -> None:
        current = keep if keep is not None else self.reason_combo.currentData()
        self.reason_combo.blockSignals(True)
        self.reason_combo.clear()
        self.reason_combo.addItem("— بدون —", None)
        for r in self._choices.get("reasons") or []:
            if r["is_active"] or r["id"] == current:
                self.reason_combo.addItem(r["name_ar"] + ("" if r["is_active"] else " (موقوف)"), int(r["id"]))
        self._set_combo(self.reason_combo, current)
        self.reason_combo.blockSignals(False)

    def _fill_add_choices(self) -> None:
        self.item_edit.set_items([(int(i["id"]), i["code"], f"{i['code']} — {i['name']}")
                                  for i in self._choices["items"] if i["is_active"]])
        self.add_wh.blockSignals(True)
        self.add_wh.clear()
        for w in self._choices["warehouses"]:
            if w["is_active"] and not w["is_virtual"]:
                self.add_wh.addItem(w["name_ar"], int(w["id"]))
        self.add_wh.blockSignals(False)
        self.add_tax.clear()
        self.add_tax.addItem("— بدون —", None)
        for t in self._choices["tax_codes"]:
            if t["is_active"]:
                self.add_tax.addItem(t["name_ar"], int(t["id"]))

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

    def _currency(self) -> str:
        return str(self.currency_combo.currentData() or self._base)

    def _on_party(self, party_id: Any) -> None:
        row = self.party_edit.row() if party_id else None
        if self._editing() and row:
            linked = [ln for ln in self._lines if ln.get("source_line_id")]
            if linked and any(ln.get("party_id") != party_id for ln in linked):
                opened = self._lines[self._sel] if 0 <= self._sel < len(self._lines) else None
                self._lines = [ln for ln in self._lines if not ln.get("source_line_id")]
                self._sel = next((n for n, ln in enumerate(self._lines) if ln is opened), -1)
                if opened is not None and self._sel < 0:
                    self.clear_entry()
                self._show_lines()
                messages.info(self, f"تغيير {self.PARTY.name}",
                              f"أُزيل {len(linked)} صنف مرتبط بفواتير {self.PARTY.name} السابق.")
            self._set_combo(self.currency_combo, row["currency_code"])
        self._fill_invoices()
        self._reprice()
        self._changed()

    def _on_project(self, *_args: Any) -> None:
        self._changed()

    def _on_date(self, *_args: Any) -> None:
        if self._editing() and self._currency() != self._base:
            self._refresh_rate()
        self._changed()

    def _refresh_rate(self) -> None:
        try:
            rate = self.service.rate_on(self._currency(), _pydate(self.date_edit.date()))
        except Exception as exc:  # noqa: BLE001 - الخانة تفضى، والمستند يقف لحد ما يتكتب سعر الصرف
            rate = None
            messages.show_error(self, "تعذّر تحميل سعر الصرف", exc)
        self.rate_edit.setText(num(rate) if rate else "")

    def _on_currency(self, *_args: Any) -> None:
        base = self._currency() == self._base
        self.rate_edit.setEnabled(self.mode in EDITING and not base)
        if self._editing():
            if base:
                self.rate_edit.setText("1")
            else:
                self._refresh_rate()
        self._fill_invoices()
        self._reprice()
        self._changed()

    def _on_kind(self, *_args: Any) -> None:
        if self._sel < 0 and self._free():           # السطر الجديد بس — السطور الموجودة بنوعها وتكلفتها
            self._set_combo(self.add_kind, self.kind_combo.currentData())
        self._entry_access()
        self._fill_invoices()
        self._changed()

    def _on_header_wh(self, *_args: Any) -> None:
        if self._editing() and self._sel < 0 and self._free():
            self._set_combo(self.add_wh, self.wh_combo.currentData())
        self._changed()

    def _on_pay(self, *_args: Any) -> None:
        self.source_box.setVisible(self.pay_combo.currentData() == "cash")
        self._changed()

    # ---- «إضافة صنف» -------------------------------------------------------
    def _free(self) -> bool:
        return self.inv_combo.currentData() in (None, FREE)

    def _fill_invoices(self) -> None:
        """فواتير الطرف المرحّلة بنفس النوع والعملة (اللي لسه فيها حاجة ترجع) + «بدون فاتورة»."""
        keep = self.inv_combo.currentData()
        self.inv_combo.blockSignals(True)
        self.inv_combo.clear()
        sid = self.party_edit.currentData()
        if sid:
            try:
                rows = self.PARTY.open_invoices(self.service)(int(sid), self.kind_combo.currentData(), self._currency(),
                                                              exclude_return_id=self.current_id)
            except Exception:  # noqa: BLE001
                rows = []
            for r in rows:
                if r["remaining_lines"]:
                    self.inv_combo.addItem(f"{r['invoice_no']} · {r['invoice_date']:%d-%m-%Y}", int(r["id"]))
                    if ref := r[self.PARTY.invoice_ref_key]:
                        self.inv_combo.setItemData(self.inv_combo.count() - 1, f" · {ref}", _DetailsDelegate.ROLE)
        self.inv_combo.addItem("— بدون فاتورة —", FREE)
        typing = self._editing() and keep == FREE and (self._sel >= 0 or self.item_edit.currentData())   # صنف حر بيتكتب ← يفضل
        if sid != getattr(self, "_inv_party", None) and not typing:      # طرف جديد ← أحدث فاتورة ليه
            keep = None
        self._inv_party = sid
        index = self.inv_combo.findData(keep)
        self.inv_combo.setCurrentIndex(index if index >= 0 else 0)
        self.inv_combo.blockSignals(False)
        if index < 0 and self._sel >= 0:             # فاتورة السطر المفتوح مابقتش في القايمة ← مايتحدّثش بسطر تاني
            self.clear_entry()
        self._on_invoice()

    def _on_invoice(self, *_args: Any) -> None:
        free = self._free()
        self.src_box.setVisible(not free)
        self.item_box.setVisible(free)
        self.all_button.setVisible(not free)
        self._src_lines = {}
        self.src_combo.blockSignals(True)
        self.src_combo.clear()
        if not free:
            try:
                rows = self.service.invoice_lines(int(self.inv_combo.currentData()), self.current_id)
            except Exception:  # noqa: BLE001
                rows = []
            for r in rows:
                self._src_lines[int(r["id"])] = r
                self._learn_item(r)
                left = self._left(r)
                self.src_combo.addItem(f"{r['item_code']} — {r['item_name']}", int(r["id"]))
                self.src_combo.setItemData(self.src_combo.count() - 1,
                                           f" · {self.PARTY.moved} {fmt_qty(Decimal(r['qty']))} {r['unit_name']} · "
                                           f"المتبقي {fmt_qty(left / Decimal(r['factor']))}", _DetailsDelegate.ROLE)
        self.src_combo.blockSignals(False)
        changed, self._was_free = free != self._was_free, free
        self._entry_buttons()
        if not free:
            self._on_source()
        elif changed:
            self._start_free()
        else:
            self._recount()

    def _learn_item(self, src: dict[str, Any]) -> None:
        """صنف في الفاتورة اتسجّل على جهاز تاني بعد فتح الشاشة ← بياناته من سطرها لحد «تحديث»."""
        item_id = int(src["item_id"])
        if item_id not in self._items:
            self._items[item_id] = {"id": item_id, "code": src["item_code"], "name": src["item_name"],
                                    "unit_id": src["base_unit_id"], "unit_name": src["base_unit_name"],
                                    "is_service": src["is_service"]}
            units = {int(src["base_unit_id"]): (src["base_unit_name"], Decimal("1"))}
            units.setdefault(int(src["unit_id"]), (src["unit_name"], Decimal(src["factor"])))
            self._choices["units"][item_id] = [(unit_id, *unit) for unit_id, unit in units.items()]

    def _start_free(self) -> None:
        """من سطر فاتورة لـ «بدون فاتورة»: الوحدات من الصنف الحر، والسطر الجديد بالقيم الافتراضية."""
        was, self._loading_entry = self._loading_entry, True
        try:
            item_id = self.item_edit.currentData()
            self._fill_units(item_id, self.add_unit.currentData())
            if self.mode in EDITING and self._sel < 0:
                self._set_combo(self.add_wh, self.wh_combo.currentData())
                self._set_combo(self.add_kind, self.kind_combo.currentData())
                self.add_qty.setText("1")
                self.add_price.clear()
                self._prefill_price()
        finally:
            self._loading_entry = was
        self._entry_access()
        self._load_costs()

    def _left(self, src: dict[str, Any], skip: int = -1) -> Decimal:
        """الفاضل من سطر الفاتورة بالوحدة الأساسية بعد اللي في المرتجع ده (غير السطر ``skip``)."""
        used = sum((_dec(ln["qty"]) * self._unit_factor(ln["item_id"], ln["unit_id"])
                    for n, ln in enumerate(self._lines) if n != skip and ln.get("source_line_id") == int(src["id"])),
                   Decimal("0"))
        return max(Decimal("0"), Decimal(src["remaining_base"]) - used)

    def _src(self) -> dict[str, Any] | None:
        """سطر الفاتورة المختار (``None`` في «بدون فاتورة»)."""
        return None if self._free() else self._src_lines.get(self.src_combo.currentData() or 0)

    def _entry_item_id(self) -> int | None:
        if self._free():
            return self.item_edit.currentData()
        src = self._src()
        return int(src["item_id"]) if src else None

    # ---- سعر التكلفة (الباقي في CostEntryMixin) ----------------------------------------------------
    def _linked_cost(self) -> tuple[bool, Decimal | None]:
        return not self._free(), (self._src() or {}).get("source_cost")

    def _needs_cost(self, ln: dict[str, Any]) -> bool:
        return not ln.get("source_line_id") and super()._needs_cost(ln)

    def _panel_caption(self, item: dict[str, Any]) -> str:
        src = self._src()
        return (f"سعر {src['invoice_no']} (لا يتغيّر) · " if src else "") + super()._panel_caption(item)

    def _source_line(self, src: dict[str, Any]) -> dict[str, Any]:
        """سطر مرتجع من سطر الفاتورة بوحدته ومخزنه وسعره — ونوع بضاعته وسعر تكلفته (من غير الكمية)."""
        statement = self.kind_combo.currentData() == "statement"
        return {"source_line_id": int(src["id"]), "item_id": int(src["item_id"]), "unit_id": int(src["unit_id"]),
                "warehouse_id": src["warehouse_id"], "unit_price": Decimal(src["source_price"]),
                "tax_code_id": None if statement else src["tax_code_id"], "invoice_no": src["invoice_no"],
                "invoice_id": int(src["invoice_id"]), "party_id": src[self.PARTY.id_key],
                "stock_kind": src["stock_kind"] if self.KIND_ON_LINE else None, "unit_cost": src.get("source_cost")}

    def _entry_access(self) -> None:
        """المخزن للمخزني بس · والنوع والضريبة للسطر الحر بس (المربوط من فاتورته)."""
        editing, free = self.mode in EDITING, self._free()
        service = bool((self._items.get(int(self._entry_item_id() or 0)) or {}).get("is_service"))
        self.add_wh.setEnabled(editing and not service)
        self.add_kind.setEnabled(editing and free and not service and self.KIND_ON_LINE)
        self.add_tax.setEnabled(editing and free and self.kind_combo.currentData() != "statement")

    def _fill_units(self, item_id: Any, unit_id: Any = None) -> None:
        self.add_unit.blockSignals(True)
        self.add_unit.clear()
        for uid, name, factor in self._units(item_id):
            self.add_unit.addItem(name if factor == 1 else f"{name} ({fmt_qty(factor)})", uid)
        self._set_combo(self.add_unit, unit_id)
        self.add_unit.blockSignals(False)

    def _on_source(self, *_args: Any) -> None:
        src = self._src()
        if src is not None:
            was, self._loading_entry = self._loading_entry, True      # تحميل واحد للأسعار بعد المخزن والنوع
            try:
                self._fill_units(src["item_id"], int(src["unit_id"]))
                self._set_combo(self.add_kind, src["stock_kind"])
                if self.mode in EDITING and self._sel < 0:
                    if src["warehouse_id"]:
                        self._set_combo(self.add_wh, int(src["warehouse_id"]), src["warehouse_name"])
                    self.add_qty.setText(num(self._left(src) / Decimal(src["factor"])))
                    self.add_price.setText(num(Decimal(src["source_price"]).quantize(Decimal("0.01"))))
                    self._auto_source = (self.add_qty.text(), self.add_price.text())
                    self._set_combo(self.add_tax, src["tax_code_id"])
            finally:
                self._loading_entry = was
        self._entry_access()
        self._load_costs()

    def _on_item(self, item_id: Any) -> None:
        if not self._free():
            return
        item = self._items.get(int(item_id)) if item_id else None
        self._fill_units(item_id)
        self._entry_access()
        if item and self._sel < 0 and self.mode in EDITING:
            was, self._loading_entry = self._loading_entry, True      # تحميل واحد للأسعار بعد المخزن والنوع
            try:
                self._set_combo(self.add_wh, self.wh_combo.currentData())
                self._set_combo(self.add_kind, self.kind_combo.currentData())
            finally:
                self._loading_entry = was
            self._set_combo(self.add_tax, item.get("tax_code_id"))
            self._prefill_price()
        self._load_costs()
        if item and self.item_edit.hasFocus():
            self._after_item()

    def _on_unit(self, *_args: Any) -> None:
        if self.mode in EDITING and self._sel < 0:
            src = self._src()
            if self._free():
                self._prefill_price()
            elif src:
                self.add_price.setText(num((Decimal(src["base_price"]) * self._factor()).quantize(Decimal("0.01"))))
        self._update_info()

    def _rate(self) -> Decimal:
        return Decimal("1") if self._currency() == self._base else _dec(self.rate_edit.text())

    def _price(self, item_id: int) -> tuple[Decimal | None, str]:
        """``_free_price`` باستعلام واحد لكل صنف بيتكتب."""
        key = (int(item_id), self.party_edit.currentData())
        if self._price_info[0] != key:
            try:
                self._price_info = (key, self._free_price(key[0]))
            except Exception:  # noqa: BLE001 - السعر بيتكتب باليد
                return None, ""
        return self._price_info[1]

    def _prefill_price(self) -> None:
        item_id = self.item_edit.currentData()
        if not item_id:
            return
        base_price, rate = self._price(item_id)[0], self._rate()
        if not base_price:                               # سعر الصنف اللي قبله مايفضلش · والمكتوب باليد يفضل
            if self.add_price.text() == self._auto_price:
                self.add_price.clear()
        else:                                            # من غير سعر صرف: فاضي أحسن من رقم بعملة تانية
            self.add_price.setText(num((Decimal(base_price) * self._factor() / rate).quantize(Decimal("0.01")))
                                   if rate > 0 else "")
        self._auto_price = self.add_price.text()

    def _reprice(self, *_args: Any) -> None:
        """الطرف أو العملة أو سعر الصرف اتغيّر وصنف حر جديد بيتكتب ← سعره يتحسب من جديد لو لسه اللي اتملى لوحده."""
        if (self._editing() and self._sel < 0 and self._free() and self.item_edit.currentData()
                and self.add_price.text() == self._auto_price):
            self._prefill_price()

    def _typing_new(self) -> bool:
        """سطر جديد بيتكتب تحت ولسه مااتضافش."""
        if self._sel >= 0:
            return False
        if self._free():
            return bool(self.item_edit.currentData())
        return self._src() is not None and self._auto_source != (self.add_qty.text(), self.add_price.text())

    def _info_text(self, item: dict[str, Any]) -> tuple[str, str]:
        """المتبقي من الفاتورة أو آخر سعر، ورصيد سعر التكلفة بعد الكمية المكتوبة ← (النص، درجته)."""
        src, unit, parts = self._src(), item["unit_name"], []
        if src:
            parts.append(f"{self.PARTY.moved} {fmt_qty(Decimal(src['base_qty']))} · أُرجع سابقًا "
                         f"{fmt_qty(Decimal(src['returned_qty'] or 0))} · المتبقي {fmt_qty(self._left(src, self._sel))} {unit}")
            parts.append(f"سعر الفاتورة: {money(src['base_price'])} {self._currency()} / {unit}")
        elif self.mode in EDITING:
            price, name = self._price(item["id"])
            if price:
                parts.append(f"{name}: {money(price)} ج / {unit}")
        parts += self._factor_text(item)
        if item["is_service"]:
            return " · ".join(["صنف خدمي — لا مخزون له ولا تكلفة", *parts]), ""
        if not self._can_pick:
            return " · ".join(parts), ""
        if not self.cost_panel.rows():
            return "✖ " + self.cost_panel.note_label.text(), "no"
        text, level = "", ""
        if self.mode in EDITING:
            text, level = (self.PICK_COST_TEXT, "") if self.cost_panel.cost() is None else self._after_text(unit)
        return " · ".join([text, *parts] if text else parts), level

    def _entry_values(self) -> dict[str, Any]:
        """اللي مكتوب في «إضافة صنف» — المربوط بنوع وسعر تكلفة سطر الفاتورة، والحر من غير سعر التكلفة."""
        qty = _dec(self.add_qty.text())
        if qty <= 0:
            raise BusinessError("اكتب كمية أكبر من صفر.")
        price = _dec(self.add_price.text())
        if price < 0:
            raise BusinessError("لا يُقبل سعر بالسالب.")
        statement = self.kind_combo.currentData() == "statement"
        if self._free():
            item_id = self.item_edit.currentData()
            if not item_id:
                raise BusinessError("اختر الصنف.")
            item = self._items[int(item_id)]
            line = {"source_line_id": None, "item_id": int(item_id), "unit_id": self.add_unit.currentData()
                    or int(item["unit_id"]), "tax_code_id": None if statement else self.add_tax.currentData(),
                    "invoice_no": None, "invoice_id": None, "party_id": None,
                    "stock_kind": self.add_kind.currentData() if self.KIND_ON_LINE else None, "unit_cost": None}
        else:
            src = self._src()
            if src is None:
                raise BusinessError("اختر الصنف من الفاتورة.")
            item = self._items.get(int(src["item_id"])) or {"is_service": src["is_service"]}
            line = {**self._source_line(src), "unit_id": self.add_unit.currentData() or int(src["unit_id"])}
            factor = self._unit_factor(line["item_id"], line["unit_id"])
            if qty * factor > self._left(src, self._sel):
                raise BusinessError(f"الكمية أكثر من المتبقي للإرجاع من {src['invoice_no']} "
                                    f"(المتبقي {fmt_qty(self._left(src, self._sel) / factor)}).")
        line.update({"warehouse_id": None if item.get("is_service") else self.add_wh.currentData(), "qty": qty,
                     "unit_price": price})
        if not item.get("is_service") and not line["warehouse_id"]:
            raise BusinessError("اختر المخزن.")
        return line

    def _entry_unchanged(self) -> bool:
        try:
            entry = self._entry_values()
        except BusinessError:
            return False
        ln = self._lines[self._sel]
        same = ["source_line_id", "item_id", "unit_id", "stock_kind", "warehouse_id"]
        if self.kind_combo.currentData() != "statement":
            same.append("tax_code_id")
        return (all(entry[k] == ln.get(k) for k in same)
                and all(entry[k] == _dec(ln.get(k)) for k in ("qty", "unit_price")))

    def _entry(self) -> dict[str, Any]:
        """السطر كامل بسعر التكلفة المختار (والمربوط سعره من فاتورته: بيتراجع رصيده بس، لو البضاعة خارجة)."""
        line = self._entry_values()
        if self._can_pick and self._has_stock(line) and not (self.GOODS_IN and line["source_line_id"]):
            line["unit_cost"] = self._entry_cost(line)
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
            self._put_line(line)
        self.clear_entry()
        self._show_lines()
        self._refresh_review()
        if self._free():
            self.item_edit.setFocus()

    def _put_line(self, line: dict[str, Any]) -> None:
        """سطر جديد — أو كميته على سطر زيه بالظبط."""
        same = next((ln for ln in self._lines if all(ln.get(k) == line.get(k) for k in (
            "source_line_id", "item_id", "warehouse_id", "unit_id", "unit_price", "tax_code_id", "stock_kind",
            "unit_cost"))), None)
        if same is None:
            self._lines.append(line)
        else:
            same["qty"] = _dec(same["qty"]) + line["qty"]

    def return_all(self) -> None:
        """«⤺ إرجاع كل الفاتورة»: كل الفاضل من الفاتورة المختارة (بوحدة الفاتورة وسعرها ومخزنها)."""
        if self.mode not in EDITING or self._free():
            return
        added = 0
        for src in self._src_lines.values():
            left = self._left(src)
            if left <= 0:
                continue
            factor = Decimal(src["factor"])
            self._lines.append({**self._source_line(src), "qty": (left / factor).normalize()})
            added += 1
        if not added:
            messages.info(self, "إرجاع كل الفاتورة", "لا توجد كميات متبقية للإرجاع من هذه الفاتورة.")
        self.clear_entry()
        self._show_lines()
        self._refresh_review()

    def pick_from_invoices(self) -> None:
        """«📋 فواتير المبيعات / المشتريات»: الواجهة المنبثقة ← الأصناف المختارة بتنزل في المرتجع (والطرف لو لسه فاضي)."""
        if self.mode not in EDITING:
            return
        used: dict[int, Decimal] = {}
        for ln in self._lines:
            if source_id := ln.get("source_line_id"):
                used[int(source_id)] = used.get(int(source_id), Decimal("0")) + self._base_qty(ln)
        party = self.party_edit.currentData()
        dialog = InvoicePickerDialog(self.service, self.PARTY, self, party_id=party,
                                     lock_party=bool(party and self._lines),
                                     stock_kind=self.kind_combo.currentData() or "invoice",
                                     currency_code=self._currency() if party else None,
                                     exclude_return_id=self.current_id if self.mode != "new" else None, used=used)
        if not dialog.exec() or not dialog.result:
            return
        if dialog.result_party != party:
            self.party_edit.set_value(dialog.result_party)       # بيشيل أصناف فواتير الطرف القديم
        if dialog.result_currency and dialog.result_currency != self._currency():
            self._set_combo(self.currency_combo, dialog.result_currency)
        for src, qty in dialog.result:
            self._learn_item(src)
            self._put_line({**self._source_line(src), "qty": qty})
        self._fill_invoices()
        self.clear_entry()
        self._show_lines()
        self._refresh_review()

    def clear_entry(self) -> None:
        self._sel = -1
        self._filled_missing = False
        self._price_info = (None, (None, ""))
        self.lines_table.clearSelection()
        self._loading_entry = True
        try:
            self.item_edit.set_value(None)
            self.add_qty.setText("1")
            self.add_price.clear()
            self._set_combo(self.add_wh, self.wh_combo.currentData())
            self._set_combo(self.add_kind, self.kind_combo.currentData())
            if not self._free():
                self._on_source()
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

    def _on_row(self, row: int, _col: int = 0) -> None:
        if 0 <= row < len(self._lines):
            self._select_row(row)

    def _select_row(self, row: int) -> None:
        """السطر في «إضافة صنف» (للتعديل) وأسعار صنفه في اللوحة."""
        self._sel = row
        self._filled_missing = False
        ln = self._lines[row]
        item, wh = self._items.get(int(ln["item_id"])), ln.get("warehouse_id")
        self._filling = self._loading_entry = True
        try:
            if ln.get("source_line_id"):
                index = self.inv_combo.findData(ln["invoice_id"])
                if index < 0:
                    self.inv_combo.addItem(ln.get("invoice_no") or "فاتورة", ln["invoice_id"])
                    index = self.inv_combo.count() - 1
                self.inv_combo.setCurrentIndex(index)
                if ln["source_line_id"] not in self._src_lines:      # سطور الفاتورة مااتحملتش المرة اللي فاتت
                    self._on_invoice()
                self._set_combo(self.src_combo, ln["source_line_id"])
            else:
                self._set_combo(self.inv_combo, FREE)
                if item is not None:                     # الموقوف اللي على مستند قديم يفضل على سطره
                    self.item_edit.add_missing(int(ln["item_id"]), f"{item['code']} — {item['name']}")
                self.item_edit.set_value(ln["item_id"])
                self._set_combo(self.add_tax, ln.get("tax_code_id"),
                                (self._taxes.get(ln.get("tax_code_id") or 0) or {}).get("name_ar"))
            self._fill_units(ln["item_id"], ln["unit_id"])
            self._set_combo(self.add_wh, wh or self.wh_combo.currentData(), (self._whs.get(wh or 0) or {}).get("name_ar"))
            self._set_combo(self.add_kind, ln.get("stock_kind") or self.kind_combo.currentData())
            self.add_qty.setText(num(ln["qty"]))
            self.add_price.setText(num(ln["unit_price"]))
        finally:
            self._filling = self._loading_entry = False
        self._tint_rows()
        self._entry_buttons()
        cost = ln.get("unit_cost")
        self._load_costs(cost=None if cost is None else _dec(cost))

    def _entry_buttons(self) -> None:
        editing = self.mode in EDITING
        updating = 0 <= self._sel < len(self._lines)
        self.add_button.setText("✎ تحديث السطر" if updating else "＋ إضافة إلى المرتجع")
        self.add_button.setStyleSheet(button_qss("blue" if updating else "green"))
        self.clear_button.setText("＋ سطر جديد" if updating else "✎ تفريغ")
        self.add_button.setEnabled(editing)
        self.clear_button.setEnabled(editing)
        self.remove_button.setEnabled(editing and updating)
        self.all_button.setEnabled(editing and not self._free())
        self.pick_button.setEnabled(editing)
        self._entry_access()
        self.inv_combo.setEnabled(editing)
        self.src_combo.setEnabled(editing)
        if self.add_title is not None:
            self.add_title.setText(f"🏷 تعديل السطر {self._sel + 1}" if updating else "🏷 إضافة صنف")

    # ---- الجدول والإجماليات ----------------------------------------------------
    def _apply_columns(self, *_args: Any) -> None:
        """أعمدة الجدول من علامات «إظهار» — وخانات «إضافة صنف» ظاهرة دايمًا (زي شاشة البيع)."""
        self.lines_table.setColumnHidden(C_WH, not self.show_wh.isChecked())
        self.lines_table.setColumnHidden(C_UNIT, not self.show_unit.isChecked())
        for column in (C_CODE, C_TAXR):                      # الكود في التلميح وملف الإكسل · ونسبة الضريبة في التلميح
            self.lines_table.setColumnHidden(column, True)
        self.lines_table.setColumnHidden(C_KIND, not self.KIND_ON_LINE)
        self.lines_table.setColumnHidden(C_COST, not self._see_cost)

    def _show_lines(self) -> None:
        calc = {c["line"]: c for c in ((self._review or {}).get("calc") or {}).get("lines") or []}
        marks = (self._review or {}).get("lines") or {}
        posted = self._record_status() == "posted"
        costs = self._line_costs()
        statement = self.kind_combo.currentData() == "statement"
        t = self.lines_table
        self._fit_columns(False)
        try:
            t.setRowCount(len(self._lines))
            for r, ln in enumerate(self._lines):
                item = self._items.get(int(ln["item_id"])) or {"code": "", "name": "", "is_service": False}
                c = calc.get(r + 1)
                unit = next((n for u, n, _f in self._units(ln["item_id"]) if u == ln["unit_id"]), "")
                wh = "—" if item["is_service"] else (self._whs.get(ln.get("warehouse_id") or 0) or {}).get("name_ar", "")
                tax = self._taxes.get(ln.get("tax_code_id") or 0)
                name = item["name"] + (" (خدمي)" if item["is_service"] else "")
                mark = marks.get(r + 1)
                stock = self._has_stock(ln)
                t.setItem(r, C_CODE, _cell(item["code"]))
                name_cell = _cell(name + (f"\n{'✖' if mark[0] == 'no' else '⚠'} {mark[1]}" if mark else ""),
                                  color=MARK_COLORS.get(mark[0]) if mark else None)
                name_cell.setToolTip(f"{item['code']} — {name}" + (f"\n{mark[1]}" if mark else ""))
                t.setItem(r, C_NAME, name_cell)
                t.setItem(r, C_WH, _cell(wh))
                t.setItem(r, C_KIND, _cell(KINDS[ln.get("stock_kind") or self.kind_combo.currentData()] if stock else "—"))
                t.setItem(r, C_COST, self._cost_cell(ln, costs.get(int(ln["item_id"]), ()), stock, posted))
                t.setItem(r, C_UNIT, _cell(unit))
                t.setItem(r, C_QTY, _cell(fmt_qty(_dec(ln["qty"])), number=True, bold=True))
                t.setItem(r, C_PRICE, _cell(money(ln["unit_price"]), number=True))
                t.setItem(r, C_SRC, _cell(ln.get("invoice_no") or "— بدون —"))
                t.setItem(r, C_PRE, _cell(money(c["net_amount"]) if c else "", number=True))
                t.setItem(r, C_TAXR, _cell("—" if statement or not tax else f"{num(tax['rate'])}%"))
                vat_cell = _cell(money(c["vat_amount"]) if c else "", number=True)
                vat_cell.setToolTip("بدون ضريبة" if statement or not tax else f"{tax['name_ar']} — {num(tax['rate'])}%")
                t.setItem(r, C_VAT, vat_cell)
                t.setItem(r, C_TOTAL, _cell(money(c["total_amount"]) if c else "", number=True, bold=True))
                t.setRowHeight(r, 44 if mark else 30)
            self._tint_rows()
        finally:
            self._fit_columns(True)
        invoices = sorted({ln["invoice_no"] for ln in self._lines if ln.get("invoice_no")})
        self.lines_hint.setText(f"عدد السطور: {len(self._lines)}" + (f" · من {'، '.join(invoices)}" if invoices else "")
                                + (" · اضغط على سطر لتعديله بالأسفل" if self.mode in EDITING else ""))

    def _refresh_review(self) -> None:
        if not self.same_viewer():
            return
        self._timer.stop()
        try:
            data = self.collect()
            review = self.service.review(data, self.current_id if self.mode != "new" else None)
        except Exception as exc:  # noqa: BLE001
            review = {"checks": [("no", messages.error_text(exc))], "calc": None, "lines": {}, "ready": False}
        self._review = review
        self._sync_cost_visibility()
        self._show_totals(review.get("calc"), review.get(self.PARTY.key))
        self._show_lines()
        checks = review.get("checks") or []
        problems = [c[1] for c in checks if c[0] == "no"]
        warns = [c[1] for c in checks if c[0] == "warn"]
        if not self._lines:
            text, color = "اختر الفاتورة والأصناف المرتجعة من «إضافة صنف» بالأسفل", "#64748B"
        elif missing := self._missing_text():
            text, color = f"✖ {missing}", "#B91C1C"
        elif problems:
            text, color = f"✖ {len(problems)} مشكلة قبل الترحيل — {problems[0]}", "#B91C1C"
        elif self.current_record and self.current_record.get("status") == "posted" and self.mode == "view":
            text, color = self.POSTED_TEXT, "#087443"
        else:
            text, color = ("✔ جاهز للترحيل" + (f" · ⚠ {len(warns)} تنبيه" if warns else "")), "#087443"
        self.review_label.setText(text)
        self.review_label.setStyleSheet(f"font-weight:800; font-size:12px; padding:1px 4px; color:{color};")
        self.review_label.setToolTip("\n".join(f"{ {'ok': '✔', 'no': '✖', 'warn': '⚠', 'info': 'ℹ'}[c[0]]} {c[1]}"
                                               for c in checks))

    def _show_totals(self, calc: dict[str, Any] | None, party: dict[str, Any] | None) -> None:
        calc = calc or {}
        z = Decimal("0")
        cur = self._currency()
        self.pre_value.setText(money(calc.get("net_amount", z)))
        self.items_total_label.setText(money(calc.get("net_amount", z)))
        self.vat_value.setText(money(calc.get("vat_amount", z)))
        self.net_caption.setText(f"الإجمالي شامل الضريبة ({cur})")
        self.net_value.setText(money(calc.get("total_amount", z)))
        if cur != self._base and calc:
            rates = " · ".join(f"× {r}" for r in calc.get("by_rate") or {})
            self.egp_label.setText(f"بالجنيه ({rates}) = {money(calc.get('total_base'))}")
            self.egp_box.setVisible(True)
        else:
            self.egp_box.setVisible(False)
        if party:
            same = party["before"] == party["after"]
            self.balance_value.setText(money(party["after"]) if same else
                                       f"\u200f{money(party['before'])} \u200f← {money(party['after'])}")
        else:
            self.balance_value.setText("—")

    # ---- الأوضاع -----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.date_edit, self.party_edit, self.party_button, self.note_no_edit, self.kind_combo,
                self.wh_combo, self.reason_combo, self.pay_combo, self.source_combo, self.currency_combo,
                self.project_edit, self.project_button, self.note_edit, self.inv_combo, self.src_combo,
                self.item_edit, self.item_button, self.add_wh, self.add_unit, self.add_kind, self.add_qty, self.add_price]

    def _record_status(self) -> str | None:
        return (self.current_record or {}).get("status") if self.current_id is not None else None

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        self.cost_panel.set_editable(self._panel_editable())
        status = self._record_status()
        if mode == "view" and status == "posted":
            self.edit_button.setEnabled(False)
        if mode == "view" and (self.current_record or {}).get("return_no"):
            self.delete_button.setEnabled(False)
        self.rate_edit.setEnabled(mode in EDITING and self._currency() != self._base)
        self.reason_button.setEnabled(self.can("create") or self.can("edit"))
        self._entry_buttons()
        key = "new" if mode == "new" else (status or "new")
        text, bg, fg = STATUS_STYLE.get(key, STATUS_STYLE["new"])
        self.status_badge.setText(text)
        self.status_badge.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:10px; padding:3px 12px; "
                                        "font-weight:800; font-size:12px;")

    def _print_title(self):
        return self.DOC_NAME

    def update_extra_buttons(self) -> None:
        self.print_button.setEnabled(self._print_allowed())
        editing = self.mode in EDITING
        status = self._record_status()
        self.find_button.setEnabled(not editing)
        self.post_button.setEnabled(self.can("post") and (editing and self.can("save") or status == "draft"))
        self.unpost_button.setEnabled(not editing and status == "posted" and self.can("unpost"))

    # ---- الأزرار -----------------------------------------------------------
    def new_record(self) -> None:
        super().new_record()
        if self.mode == "new":
            self.project_edit.setFocus()

    def _problems(self) -> str:
        review = self._review or {}
        return "\n".join(f"✖ {c[1]}" for c in review.get("checks") or [] if c[0] == "no")

    def edit_record(self) -> None:
        super().edit_record()
        if self.mode == "edit":
            self.clear_entry()                           # سطر الفاتورة المختار بكميته وسعره ومخزنه (العرض مابيملاش)
        self._fill_missing_costs()                       # مسودة قديمة من غير سعر تكلفة

    def save(self) -> None:
        if not self._cost_settled():
            return
        if self.mode in EDITING and not order_settled(self, self.project_edit):
            return
        super().save()

    def post_return(self) -> None:
        if not self.valid_document_dates():
            return
        if not self.post_button.isEnabled() or not self._cost_settled():
            return
        if self.mode in EDITING and not order_settled(self, self.project_edit):
            return
        self._refresh_review()
        problems = self._problems()
        if problems:
            messages.warn(self, "الترحيل", f"لا يمكن ترحيل المرتجع قبل إصلاح ما يلي:\n{problems}")
            if not self._typing_new():                   # صنف جديد بيتكتب تحت ← يفضل زي ما هو
                self._go_missing()
            return
        total = ((self._review or {}).get("calc") or {}).get("total_base")
        if not messages.ask_yes_no(self, "ترحيل المرتجع",
                                   f"{self.POST_QUESTION} ({money(total)} ج)."):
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
        messages.info(self, "الترحيل", f"تم ترحيل المرتجع {return_label(self.current_record or {})} ✔")

    def unpost_return(self) -> None:
        if not self.unpost_button.isEnabled():
            return
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"{self.UNPOST_QUESTION} (ويعود المرتجع مسودة برقمه)."):
            return
        try:
            self.service.unpost(self.current_id, expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر إلغاء الترحيل", exc)
            return
        self.load(self.current_id)

    def refresh_screen(self) -> None:
        if self._load_choices():
            self._filling = True
            try:
                self._fill_header_choices()
                self._fill_add_choices()
            finally:
                self._filling = False
        super().refresh_screen()
        if self.current_id is None:
            self._refresh_review()

    def manage_reasons(self) -> None:
        dialog = ReasonsDialog(self.service, self)
        dialog.exec()
        try:
            self._choices["reasons"] = self.service.reasons()
        except Exception:  # noqa: BLE001
            return
        self._fill_reasons(dialog.selected_id or self.reason_combo.currentData())
        self._changed()

    def open_lookup(self) -> None:
        if self.mode in EDITING:
            return
        dialog = ReturnSearchDialog(self.service, self.PARTY, self)
        if dialog.exec() and dialog.selected_id is not None:
            self.load(dialog.selected_id)

    def _find_item(self) -> None:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        rows = [{"id": i["id"], "code": i["code"], "name": i["name"], "unit_name": i["unit_name"]}
                for i in self._choices["items"] if i["is_active"]]
        dialog = LookupDialog("الأصناف", [("code", "الكود"), ("name", "الاسم"), ("unit_name", "الوحدة")], rows,
                              parent=self)
        if dialog.exec() and dialog.selected_id is not None:
            self.item_edit.set_value(dialog.selected_id)
            self._after_item()

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export") or not self._lines:
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل",
                                              f"{return_label(self.current_record or {'draft_no': ''})}.xlsx",
                                              "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        self._sync_cost_visibility()
        visible = [c for c in range(len(HEADERS)) if c == C_CODE or not self.lines_table.isColumnHidden(c)]
        rows = self._export_rows(visible)
        columns = [(str(c), HEADERS[c]) for c in visible]
        try:
            export_rows_to_excel(Path(path), self.TITLE, columns, rows, lambda _k, v, _r: v,
                                 before_save=self._cost_guard(owner, C_COST in visible, self.service.SHOW_COST))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"تم تصدير {len(rows)} صنف.")

    # ---- الـ Base -------------------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        return []

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_return(int(record_id))

    def fill_form(self, record: dict) -> None:
        self._filling = True
        try:
            self.date_edit.setDate(_qdate(record["return_date"]))
            self.party_edit.set_party(record[self.PARTY.id_key])
            self.number_edit.setText(return_label(record))
            self.note_no_edit.setText(record.get(self.PARTY.note_key) or "")
            self._set_combo(self.kind_combo, record.get("stock_kind") or "invoice")
            self._set_combo(self.wh_combo, record.get("warehouse_id"), record.get("warehouse_name"))
            self._fill_reasons(record.get("reason_id"))
            self._set_combo(self.pay_combo, record.get("pay_kind") or "credit")
            if record.get("pay_kind") == "cash":
                source = f"{record['source_kind']}:{record['treasury_id'] or record['bank_account_id']}"
                self._set_combo(self.source_combo, source, record.get("treasury_name") or record.get("bank_name"))
            self._set_combo(self.currency_combo, record["currency_code"], record["currency_code"])
            self.rate_edit.setText(num(record.get("fx_rate")))
            self.project_edit.set_party(record.get("project_id"))
            self.note_edit.setText(record.get("description") or "")
            self._lines = [{"source_line_id": ln["source_line_id"], "item_id": int(ln["item_id"]),
                            "warehouse_id": ln["warehouse_id"], "unit_id": int(ln["unit_id"]),
                            "qty": Decimal(ln["qty"]), "unit_price": Decimal(ln["unit_price"]),
                            "tax_code_id": ln["tax_code_id"], "stock_kind": ln.get("stock_kind"),
                            "unit_cost": ln.get("unit_cost"), "invoice_no": ln.get("source_invoice_no"),
                            "invoice_id": ln.get("source_invoice_id"),
                            "party_id": record[self.PARTY.id_key] if ln["source_line_id"] else None}
                           for ln in record.get("lines") or []]
            self._sel = -1
            self._on_pay()
            self._fill_invoices()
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
            self.party_edit.set_value(None)
            self.note_no_edit.clear()
            self.kind_combo.setCurrentIndex(0)
            default_wh = next((int(w["id"]) for w in self._choices["warehouses"]
                               if w["is_default"] and w["is_active"] and not w["is_virtual"]), None)
            self._set_combo(self.wh_combo, default_wh)
            self._fill_reasons(None)
            self.reason_combo.setCurrentIndex(0)
            self.pay_combo.setCurrentIndex(0)
            if self.source_combo.count():
                self.source_combo.setCurrentIndex(0)
            self._set_combo(self.currency_combo, self._base)
            self.rate_edit.setText("1")
            self.project_edit.set_party(None)
            self.note_edit.clear()
            self._lines = []
            self._fill_invoices()
            self.clear_entry()
            self._on_pay()
        finally:
            self._filling = False
        self.pages.setCurrentIndex(0)
        self.tab_group.button(0).setChecked(True)
        self._refresh_review()

    def collect(self) -> dict:
        kind, _sep, sid = str(self.source_combo.currentData() or "").partition(":")
        source = (kind or None, int(sid) if sid else None)
        return {"return_date": _pydate(self.date_edit.date()), self.PARTY.id_key: self.party_edit.currentData(),
                self.PARTY.note_key: self.note_no_edit.text(), "reason_id": self.reason_combo.currentData(),
                "stock_kind": self.kind_combo.currentData(), "pay_kind": self.pay_combo.currentData(),
                "source_kind": source[0], "treasury_id": source[1] if source[0] == "treasury" else None,
                "bank_account_id": source[1] if source[0] == "bank" else None,
                "warehouse_id": self.wh_combo.currentData(), "project_id": self.project_edit.currentData(),
                "currency_code": self._currency(), "fx_rate": self.rate_edit.text(),
                "description": self.note_edit.text(),
                "lines": [{k: ln.get(k) for k in ("source_line_id", "item_id", "warehouse_id", "unit_id", "qty",
                                                  "unit_price", "tax_code_id", "stock_kind", "unit_cost")}
                          for ln in self._lines]}

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.service.save_draft(record_id, payload,
                                       expected_version=None if record_id is None else self.current_version)

    def delete_record(self, record_id: Any) -> None:
        self.service.delete_return(int(record_id), expected_version=self.current_version)


__all__ = ["C_COST", "C_KIND", "C_NAME", "C_PRICE", "C_SRC", "C_TOTAL", "FREE", "HEADERS", "ReturnScreen"]
