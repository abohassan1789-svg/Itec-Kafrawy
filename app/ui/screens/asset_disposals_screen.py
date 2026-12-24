"""شاشة «🏷️ بيع / استبعاد الأصول» — النموذج 1 من mockups/phase10b/04_asset_disposal.html (اختيار المستخدم 2026-12-09):
«شاشة لوحدها بشكل الفاتورة: البيانات فوق + الأصول (كذا أصل) + «إضافة أصل» تحت + الإجماليات يمين».

```
🏷️ بيع / استبعاد الأصول                                                            المستخدم · التاريخ
[🔍 بحث][＋ جديد][💾 حفظ مسودة][🔄 إعادة حساب][✔ ترحيل][↩ إلغاء الترحيل][🗑 حذف المسودة][⇩ تصدير][⇥ خروج]
┌ 📅 بيانات المستند  [💵 بيع نقدي][🧾 بيع آجل][🗑 استبعاد / تكهين] ─────────────────────────────────────────┐
│ الرقم · الحالة · التاريخ · الخزنة / البنك 🔍 (أو العميل 🔍 + الرصيد والحد · أو السبب) · ☑ ض.ق.م · ☑ المتأخر │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────┘
┌ ∑ الإجماليات ─────┐ ┌ [📋 الأصول (n)] [📉 الإهلاك لحد البيع] [📒 القيد] ─────────────────────────────┐
│ النوع · العدد ·   │ │ # │ الكود │ الأصل │ الفئة │ التكلفة │ المجمع قبل │ إهلاك لحد البيع │ … │ مكسب/(خسارة) │
│ التكلفة · المجمع · │ │                                                                              │
│ الدفترية · السعر · │ ├ 🏷 إضافة أصل: [الأصل 🔍][سعر البيع] [➕ إضافة أصل][🗑 حذف الأصل] ──────────────┤
│ ■ داخل الخزنة      │ └──────────────────────────────────────────────────────────────────────────────┘
│ ■ مكسب / خسارة     │
│ ✔ جاهز؟            │
└───────────────────┘
```
* «💾 حفظ مسودة» = الأرقام بتتحسب وتتحفظ برقم DSP · «✔ ترحيل» = قيد واحد (الإهلاك لحد البيع + البيع) · الأرقام
  اتغيّرت من ساعة الحفظ (إهلاك اترحّل من جهاز تاني) ← «🔄 إعادة حساب» · «↩ إلغاء الترحيل» بالصلاحية · البيع بخسارة
  ← رسالة تأكيد فيها مبلغ الخسارة.
* سعر البيع بيتعدّل من الجدول نفسه (دبل كليك على الخانة) · «🔍 بحث» (F1) = المستندات بفلتر فترة وحالة ونوع وصفحات.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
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
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.security.session import SESSION
from app.services.asset_disposal_service import KIND_NAMES, PAGE_SIZE, REASONS, AssetDisposalService, doc_label
from app.services.depreciation_service import month_name
from app.services.errors import BusinessError, ConcurrentEditError
from app.ui.common import messages
from app.ui.common.base_screen import MODE_NAMES, BaseScreen, export_rows_to_excel
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit, valid_input_dates
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.party_edit import PartyEdit
from app.ui.screens.purchase_invoices_screen import QSS as _PURCHASE_QSS
from app.ui.screens.purchase_invoices_screen import GREEN, _date_edit, _pydate, _qdate, button_qss, money

QSS = _PURCHASE_QSS.replace("QWidget#purchaseInvoiceScreen", "QWidget#assetDisposalScreen") + (
    "QTabWidget::pane { border:1px solid #E5E7EB; border-radius:0 8px 8px 8px; background:#FFFFFF; top:-1px; }"
    "QTabBar::tab { background:#EEF2F6; color:#475569; font-weight:800; font-size:12px; padding:7px 18px; "
    "border:1px solid #E5E7EB; border-bottom:none; border-top-left-radius:8px; border-top-right-radius:8px; "
    "margin-left:3px; }"
    f"QTabBar::tab:selected {{ background:#FFFFFF; color:{GREEN}; }}"
    "QFrame#lossBox { background:#FEF2F2; border:1px solid #FECACA; border-radius:10px; }"
    "QLabel#lossLabel, QLabel#lossValue { color:#B91C1C; font-weight:900; }"
    "QLabel#lossValue { font-size:17px; } QLabel#lossLabel { font-size:12px; }")
OK, BAD, WARN, MUTED, INFO = "#087443", "#B91C1C", "#92400E", "#64748B", "#1D4ED8"
ZERO = Decimal("0")
# الفئة والمجمع عند البيع وضريبة السطر في التلميح (والإجماليات يمين) — عشان الجدول يكفي على 1366.
(L_NO, L_CODE, L_NAME, L_COST, L_ACC0, L_DEPR, L_BOOK, L_PRICE, L_GL, L_NOTE) = range(10)
LINE_HEADERS = ["#", "الكود", "الأصل", "التكلفة", "المجمع قبل", "إهلاك لحد البيع", "الدفترية", "سعر البيع",
                "مكسب / (خسارة)", "ملاحظة"]
DEPR_HEADERS = ["الكود", "الأصل", "الشهر", "النوع", "الإهلاك"]
ENTRY_HEADERS = ["الحساب", "الاسم", "مدين", "دائن"]
BADGES = {"posted": ("مرحّل ✔", "#E7F6EE", OK), "draft": ("مسودة", "#FEF3C7", WARN),
          "new": ("جديد — لسه مااتحفظش", "#EFF6FF", INFO)}
CHECK_MARKS = {"ok": ("✔", OK), "no": ("✖", BAD), "warn": ("⚠", WARN), "info": ("ℹ", INFO)}


def _d(value: Any) -> str:
    return f"{value:%d/%m/%Y}" if isinstance(value, (dt.date, dt.datetime)) else str(value or "")


def _item(text: str, *, number: bool = False, color: str | None = None, bold: bool = False,
          right: bool = False, editable: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    align = Qt.AlignLeft | Qt.AlignAbsolute if number else (Qt.AlignRight if right else Qt.AlignCenter)
    item.setTextAlignment(align | Qt.AlignVCenter)
    if not editable:
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    if color:
        item.setForeground(QColor(color))
    if bold:
        font = item.font()
        font.setBold(True)
        item.setFont(font)
    return item


def _table(headers: list[str], stretch: int) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(28)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return table


def gain_text(value: Any) -> str:
    v = Decimal(value or 0)
    return f"({money(-v)})" if v < 0 else money(v)


class AssetDisposalsScreen(BaseScreen):
    MODULE = "acc"
    TARGET = "asset_disposals"
    TITLE = "بيع / استبعاد الأصول"
    ICON = "🏷️"
    COLUMNS = [("doc_no", "رقم المستند"), ("disposal_date", "التاريخ"), ("kind", "النوع"), ("party", "الجهة"),
               ("asset_count", "الأصول"), ("total_amount", "الإجمالي"), ("result", "مكسب / (خسارة)"),
               ("status", "الحالة")]

    def __init__(self, service: AssetDisposalService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or AssetDisposalService()
        self.doc: dict[str, Any] | None = None           # المستند المحفوظ المفتوح (None = جديد)
        self.lines: list[dict[str, Any]] = []            # [{asset_id, price}]
        self.state: dict[str, Any] | None = None
        self.stale = ""
        self.dirty = False
        self._choices: dict[str, Any] = {}
        self._loading = False
        super().__init__(parent)
        self.new_doc()

    # ---- البناء ------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setObjectName("assetDisposalScreen")
        self.setStyleSheet(QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 8)
        root.setSpacing(6)
        root.addWidget(self._build_title())
        root.addWidget(self._build_toolbar())
        self.message_label = QLabel("")
        self.message_label.setWordWrap(True)
        self.message_label.hide()
        root.addWidget(self.message_label)
        root.addWidget(self._build_doc_card())
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._build_side())                 # RTL: أول عنصر = يمين
        row.addWidget(self._build_main(), 1)
        root.addLayout(row, 1)
        hidden = self._build_list_box()                   # الـ Base محتاجها — مابتبانش
        hidden.setParent(self)
        hidden.hide()

    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(6)
        head = QHBoxLayout()
        if title:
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
        title = QLabel(f"{self.ICON}  {self.TITLE}")
        title.setObjectName("titleLabel")
        left.addWidget(title)
        sub = QLabel("بيع نقدي · بيع آجل على عميل · استبعاد / تكهين — كذا أصل في المستند · الإهلاك لحد البيع (شهر "
                     "البيع كامل) · قيد واحد للمستند")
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
        button.setMinimumWidth(QFontMetrics(font).horizontalAdvance(text) + 24)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def _build_toolbar(self) -> QFrame:
        bar = QFrame()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.search_button = self._tb("🔍 بحث", "green", self.open_lookup, "المستندات بفلتر فترة وحالة (F1)")
        self.new_doc_button = self._tb("＋ جديد", "green", self.ask_new, "مستند جديد")
        self.refresh_button = self._tb("⟳ تحديث", "blue", self.refresh_doc, "يقرا المستند والأصول من القاعدة تاني")
        self.draft_button = self._tb("💾 حفظ مسودة", "green", self.save_draft,
                                     "الأرقام بتتحسب وتتحفظ مسودة برقم DSP")
        self.recalc_button = self._tb("🔄 إعادة حساب", "white", self.recalculate,
                                      "يحسب المسودة من جديد (إهلاك اترحّل / أصل اتغيّر من ساعة الحفظ)")
        self.post_button = self._tb("✔ ترحيل", "green", self.post_doc, "قيد واحد: الإهلاك لحد البيع + البيع")
        self.unpost_button = self._tb("↩ إلغاء الترحيل", "white", self.unpost_doc,
                                      "القيد وسطور إهلاك البيع بيتمسحوا والأصول بترجع «في الخدمة»")
        self.unpost_button.setStyleSheet(
            "QPushButton { background:#C2410C; color:#FFFFFF; border:1px solid #C2410C; border-radius:8px; "
            "padding:3px 9px; font-size:12px; font-weight:800; } QPushButton:hover { background:#9A3412; }"
            "QPushButton:disabled { background:#EAECEF; color:#AEB6C0; border-color:#EAECEF; }")
        self.delete_draft_button = self._tb("🗑 حذف المسودة", "red", self.delete_doc,
                                            "المسودة بتتمسح ورقمها بيرجع للمستند الجاي")
        self.export_button = self._tb("⇩ تصدير", "gray", self.export_excel, "أصول المستند لإكسل")
        self.exit_button = self._tb("⇥ خروج", "gray", self.close)
        for button, visible in ((self.search_button, True), (self.new_doc_button, self.has_action("create")),
                                (self.refresh_button, True),
                                (self.draft_button, self.has_action("save")),
                                (self.recalc_button, self.has_action("save")),
                                (self.post_button, self.has_action("post")),
                                (self.unpost_button, self.has_action("unpost")),
                                (self.delete_draft_button, self.has_action("delete")),
                                (self.export_button, self.has_action("export")), (self.exit_button, True)):
            layout.addWidget(button)
            button.setVisible(visible)
        layout.addStretch(1)
        self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button = (
            QPushButton() for _ in range(5))
        for button in (self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button):
            button.setParent(bar)
            button.hide()
        self.mode_badge = QLabel(MODE_NAMES["view"])
        self.mode_badge.setParent(bar)
        self.mode_badge.hide()
        return bar

    def _lookup_button(self, slot) -> QPushButton:
        button = QPushButton("🔍")
        button.setObjectName("lookupButton")
        button.setFixedSize(30, 28)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        return label

    @staticmethod
    def _pair(widget: QWidget, button: QPushButton) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(widget, 1)
        row.addWidget(button)
        return box

    def _build_doc_card(self) -> QFrame:
        card, layout, head = self._card("📅 بيانات المستند")
        self.kind_group = QButtonGroup(self)
        self.kind_group.setExclusive(True)
        self.kind_chips: dict[str, QPushButton] = {}
        for kind in ("cash", "credit", "scrap"):
            chip = QPushButton(KIND_NAMES[kind])
            chip.setObjectName("tabChip")
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            self.kind_group.addButton(chip)
            self.kind_chips[kind] = chip
            head.insertWidget(head.count() - 1, chip)
            chip.toggled.connect(lambda on, k=kind: on and self._on_kind(k))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.no_edit = QLineEdit()
        self.no_edit.setReadOnly(True)
        self.status_label = QLabel("")
        self.date_edit = _date_edit()
        self.date_edit.dateChanged.connect(lambda _d: self._changed())
        # الدفع: خزنة / بنك (نقدي) · العميل (آجل) · السبب (استبعاد)
        self.pay_stack = QStackedWidget()
        cash = QWidget()
        crow = QHBoxLayout(cash)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.setSpacing(4)
        self.source_combo = QComboBox()
        self.source_combo.addItem("خزنة", "treasury")
        self.source_combo.addItem("بنك", "bank")
        self.source_combo.setMaximumWidth(70)
        self.source_combo.currentIndexChanged.connect(self._on_source)
        self.source_edit = LookupEdit("اكتب كود أو اسم الخزنة / البنك…")
        self.source_edit.value_changed.connect(lambda _v: self._changed())
        crow.addWidget(self.source_combo)
        crow.addWidget(self._pair(self.source_edit, self._lookup_button(self._find_source)), 1)
        self.pay_stack.addWidget(cash)
        credit = QWidget()
        krow = QHBoxLayout(credit)
        krow.setContentsMargins(0, 0, 0, 0)
        krow.setSpacing(4)
        self.customer_edit = PartyEdit(
            "اكتب كود أو اسم العميل… ثم Enter", self.service.customers,
            columns=[("code", "الكود"), ("name", "العميل"), ("limit", "حد الائتمان")],
            to_row=lambda c: {"code": c["code"], "name": c["name_ar"],
                              "limit": money(c["credit_limit"]) if Decimal(c["credit_limit"] or 0) else "من غير حد"})
        self.customer_edit.value_changed.connect(lambda _v: self._changed())
        krow.addWidget(self._pair(self.customer_edit, self._lookup_button(self.customer_edit.open_search)), 1)
        self.pay_stack.addWidget(credit)
        self.reason_combo = QComboBox()
        self.reason_combo.setEditable(True)
        self.reason_combo.addItems(REASONS)
        self.reason_combo.currentTextChanged.connect(lambda _t: self._changed())
        self.pay_stack.addWidget(self.reason_combo)
        self.pay_caption = self._label("الخزنة / البنك *")
        self.customer_info = QLabel("")
        self.customer_info.setStyleSheet(f"color:{INFO}; font-size:11px; font-weight:800;")
        self.vat_check = QCheckBox("عليه ض.ق.م 14% على سعر البيع")
        self.vat_check.toggled.connect(lambda _c: self._changed())
        self.catch_check = QCheckBox("احسب الشهور المتأخرة مع البيع")
        self.catch_check.setChecked(True)
        self.catch_check.setToolTip("الشهور اللي لسه مااترحّلتش للأصل + شهر البيع كامل — لو اتشالت المجمع = لحد آخر "
                                    "شهر اترحّل في «📉 الإهلاك»")
        self.catch_check.toggled.connect(lambda _c: self._changed())
        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("بيع أصول ثابتة")
        self.desc_edit.textEdited.connect(lambda _t: self._mark_dirty())
        grid.addWidget(self._label("رقم المستند"), 0, 0)
        grid.addWidget(self.no_edit, 0, 1)
        grid.addWidget(self._label("الحالة"), 0, 2)
        grid.addWidget(self.status_label, 0, 3)
        grid.addWidget(self._label("التاريخ *"), 0, 4)
        grid.addWidget(self.date_edit, 0, 5)
        grid.addWidget(self.pay_caption, 0, 6)
        grid.addWidget(self.pay_stack, 0, 7)
        grid.addWidget(self.customer_info, 1, 7)
        grid.addWidget(self._label("ض.ق.م"), 1, 0)
        grid.addWidget(self.vat_check, 1, 1, 1, 2)
        grid.addWidget(self.catch_check, 1, 3, 1, 2)
        grid.addWidget(self._label("البيان"), 1, 5)
        grid.addWidget(self.desc_edit, 1, 6)
        for col, stretch in ((1, 2), (3, 1), (5, 2), (7, 4)):
            grid.setColumnStretch(col, stretch)
        layout.addLayout(grid)
        return card

    def _sum_row(self, caption: str) -> tuple[QFrame, QLabel, QLabel]:
        frame = QFrame()
        frame.setObjectName("summaryRow")
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 3, 10, 3)
        label = QLabel(caption)
        value = QLabel("")
        value.setObjectName("sumValue")
        value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(value)
        return frame, label, value

    def _big(self, name: str) -> tuple[QFrame, QLabel, QLabel]:
        box = QFrame()
        box.setObjectName(name)
        row = QHBoxLayout(box)
        row.setContentsMargins(12, 6, 12, 6)
        caption = QLabel("")
        value = QLabel("")
        if name == "lossBox":
            caption.setObjectName("lossLabel")
            value.setObjectName("lossValue")
        else:
            caption.setObjectName("netLabel")
            value.setObjectName("netValue")
        row.addWidget(caption)
        row.addStretch(1)
        row.addWidget(value)
        return box, caption, value

    def _build_side(self) -> QFrame:
        card, layout, _h = self._card("∑ الإجماليات")
        card.setFixedWidth(300)
        self.side: dict[str, QLabel] = {}
        self.side_frames: dict[str, QFrame] = {}
        for key, caption in (("kind", "النوع"), ("count", "عدد الأصول"), ("cost", "التكلفة"),
                             ("accum", "المجمع عند البيع"), ("book", "القيمة الدفترية"), ("price", "سعر البيع"),
                             ("vat", "ض.ق.م")):
            frame, _l, self.side[key] = self._sum_row(caption)
            self.side_frames[key] = frame
            layout.addWidget(frame)
        self.depr_note = QLabel("")
        self.depr_note.setStyleSheet(f"color:{MUTED}; font-size:11px; font-weight:700;")
        layout.addWidget(self.depr_note)
        self.net_box, self.net_caption, self.net_value = self._big("netBox")
        layout.addWidget(self.net_box)
        self.gl_box_gain, self.gain_caption, self.gain_value = self._big("netBox")
        self.gl_box_loss, self.loss_caption, self.loss_value = self._big("lossBox")
        layout.addWidget(self.gl_box_gain)
        layout.addWidget(self.gl_box_loss)
        self.checks_label = QLabel("")
        self.checks_label.setWordWrap(True)
        self.checks_label.setTextFormat(Qt.RichText)
        self.checks_label.setStyleSheet("font-size:11px;")
        layout.addWidget(self.checks_label)
        layout.addStretch(1)
        return card

    def _build_main(self) -> QFrame:
        card, layout, _h = self._card("")
        self.tabs = QTabWidget()
        # الأصول + «إضافة أصل» تحت
        assets = QWidget()
        alay = QVBoxLayout(assets)
        alay.setContentsMargins(8, 8, 8, 8)
        alay.setSpacing(6)
        self.line_table = _table(LINE_HEADERS, stretch=L_NOTE)
        self.line_table.itemChanged.connect(self._on_price_cell)
        alay.addWidget(self.line_table, 1)
        add = QFrame()
        add.setObjectName("tableFooter")
        arow = QHBoxLayout(add)
        arow.setContentsMargins(10, 6, 10, 6)
        arow.setSpacing(8)
        arow.addWidget(self._label("🏷 إضافة أصل (في الخدمة بس)"))
        self.asset_edit = LookupEdit("اكتب كود أو اسم الأصل…")
        arow.addWidget(self._pair(self.asset_edit, self._lookup_button(self._find_asset)), 3)
        self.price_caption = self._label("سعر البيع")
        arow.addWidget(self.price_caption)
        self.price_edit = QLineEdit()
        self.price_edit.setPlaceholderText("0.00")
        self.price_edit.setMaximumWidth(120)
        self.price_edit.returnPressed.connect(self.add_line)
        arow.addWidget(self.price_edit)
        self.add_button = QPushButton("➕ إضافة أصل")
        self.add_button.setStyleSheet(button_qss("green"))
        self.add_button.setFixedHeight(32)
        self.add_button.clicked.connect(self.add_line)
        self.remove_button = QPushButton("🗑 حذف الأصل")
        self.remove_button.setStyleSheet(button_qss("white") + "QPushButton { color:#DC2626; }")
        self.remove_button.setFixedHeight(32)
        self.remove_button.clicked.connect(self.remove_line)
        arow.addWidget(self.add_button)
        arow.addWidget(self.remove_button)
        self.add_frame = add
        alay.addWidget(add)
        self.tabs.addTab(assets, "📋 الأصول")
        # الإهلاك لحد البيع
        depr = QWidget()
        dlay = QVBoxLayout(depr)
        dlay.setContentsMargins(8, 8, 8, 8)
        dlay.setSpacing(6)
        self.depr_table = _table(DEPR_HEADERS, stretch=1)
        dlay.addWidget(self.depr_table, 1)
        self.depr_info = QLabel("")
        self.depr_info.setObjectName("infoLabel")
        self.depr_info.setWordWrap(True)
        dlay.addWidget(self.depr_info)
        self.tabs.addTab(depr, "📉 الإهلاك لحد البيع")
        # القيد
        entry = QWidget()
        elay = QVBoxLayout(entry)
        elay.setContentsMargins(8, 8, 8, 8)
        elay.setSpacing(6)
        self.entry_info = QLabel("")
        self.entry_info.setObjectName("infoLabel")
        self.entry_info.setWordWrap(True)
        elay.addWidget(self.entry_info)
        self.entry_table = _table(ENTRY_HEADERS, stretch=1)
        elay.addWidget(self.entry_table, 1)
        self.tabs.addTab(entry, "📒 القيد")
        layout.addWidget(self.tabs, 1)
        return card

    # ---- نقاط الـ Base (الشاشة ليها فورمها) -----------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def fetch_rows(self, keyword: str) -> list[dict]:
        return []

    def fetch_record(self, record_id: Any) -> dict | None:
        return None

    def fill_form(self, record: dict) -> None:
        pass

    def clear_form(self) -> None:
        pass

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        self._update_buttons()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if key == "disposal_date":
            return _d(value)
        if key == "kind":
            return KIND_NAMES.get(value, "")
        if key == "party":
            return (row.get("customer_name") or row.get("treasury_name")
                    or (f"{row.get('bank_name')} — {row.get('bank_code')}" if row.get("bank_name") else "")
                    or row.get("reason") or "")
        if key == "total_amount":
            return money(value)
        if key == "result":
            return gain_text(Decimal(row.get("gain_amount") or 0) - Decimal(row.get("loss_amount") or 0))
        if key == "status":
            return "مرحّل ✔" if value == "posted" else "مسودة"
        return str(value if value is not None else "")

    # ---- الحالة -------------------------------------------------------------
    @property
    def kind(self) -> str:
        return next((k for k, chip in self.kind_chips.items() if chip.isChecked()), "cash")

    @property
    def posted(self) -> bool:
        return bool(self.doc) and self.doc["status"] == "posted"

    def _load_choices(self) -> None:
        try:
            self._choices = self.service.choices(self.doc["id"] if self.doc else None)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
            self._choices = {}
        c = self._choices
        self._fill_sources(self.source_edit.currentData())
        self.asset_edit.set_items([(a["id"], a["code"], f"{a['code']} — {a['name_ar']}")
                                   for a in c.get("assets") or []])
        vat = c.get("vat")
        self.vat_check.setText(f"عليه ض.ق.م {Decimal(vat['rate']).normalize():f}% على سعر البيع" if vat
                               else "ض.ق.م (مفيش كود ضريبة مبيعات نشط)")

    def _fill_sources(self, value: Any = None) -> None:
        c = self._choices
        if self.source_combo.currentData() == "bank":
            rows = [(b["id"], b["code"], f"{b['bank_name']} — {b['code']}") for b in c.get("banks") or []]
        else:
            rows = [(t["id"], t["code"], f"{t['code']} — {t['name_ar']}") for t in c.get("treasuries") or []]
        self.source_edit.set_items(rows, value)

    def data(self) -> dict[str, Any]:
        source = self.source_combo.currentData()
        return {"kind": self.kind, "disposal_date": _pydate(self.date_edit.date()), "source_kind": source,
                "treasury_id": self.source_edit.currentData() if source == "treasury" else None,
                "bank_account_id": self.source_edit.currentData() if source == "bank" else None,
                "customer_id": self.customer_edit.currentData(), "reason": self.reason_combo.currentText(),
                "has_vat": self.vat_check.isChecked(), "catch_up": self.catch_check.isChecked(),
                "description": self.desc_edit.text(),
                "lines": [{"asset_id": ln["asset_id"], "price": ln["price"]} for ln in self.lines]}

    def _set_inputs(self, doc: dict[str, Any] | None) -> None:
        self._loading = True
        try:
            kind = (doc or {}).get("kind") or "cash"
            self.kind_chips[kind].setChecked(True)
            self.pay_stack.setCurrentIndex(("cash", "credit", "scrap").index(kind))
            self.date_edit.setDate(_qdate((doc or {}).get("disposal_date") or dt.date.today()))
            self.source_combo.setCurrentIndex(1 if (doc or {}).get("source_kind") == "bank" else 0)
            self._fill_sources((doc or {}).get("treasury_id") or (doc or {}).get("bank_account_id"))
            if doc is None and self.source_edit.currentData() is None and self._choices.get("treasuries"):
                self.source_edit.set_value(self._choices["treasuries"][0]["id"])
            self.customer_edit.set_value((doc or {}).get("customer_id"))
            self.reason_combo.setCurrentText((doc or {}).get("reason") or REASONS[0])
            self.vat_check.setChecked(bool((doc or {}).get("tax_code_id")) if doc else bool(self._choices.get("vat")))
            self.catch_check.setChecked(True if doc is None else bool(doc["catch_up"]))
            self.desc_edit.setText((doc or {}).get("description") or "")
        finally:
            self._loading = False

    def new_doc(self) -> None:
        self.doc = None
        self.lines = []
        self.stale = ""
        self._load_choices()
        self._set_inputs(None)
        self.dirty = False
        self.tabs.setCurrentIndex(0)
        self._recompute()

    def ask_new(self) -> None:
        if self.dirty and not messages.ask_yes_no(self, "جديد", "فيه تعديلات لسه متحفظتش — تسيبها وتبدأ مستند جديد؟"):
            return
        self.new_doc()

    def refresh_doc(self) -> None:
        if self.dirty and not messages.ask_yes_no(self, "تحديث", "فيه تعديلات لسه متحفظتش — تسيبها؟"):
            return
        if self.doc:
            self.load(self.doc["id"])
        else:
            self._load_choices()
            self._recompute()

    def load(self, record_id: Any) -> bool:
        try:
            doc = self.service.get_doc(int(record_id))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التحميل", exc)
            return False
        if doc is None:
            messages.warn(self, self.TITLE, "المستند ده مش موجود (ممكن يكون اتمسح).")
            self.new_doc()
            return False
        self.doc = doc
        self.current_id, self.current_record = doc["id"], doc
        self.current_version = doc["row_version"]
        self.lines = [{"asset_id": ln["asset_id"], "price": ln["price"]} for ln in doc["lines"]]
        self._load_choices()
        self._set_inputs(doc)
        try:
            self.stale = self.service.stale_message(doc)
        except Exception:  # noqa: BLE001
            self.stale = ""
        self.dirty = False
        self._recompute()
        return True

    def _mark_dirty(self) -> None:
        if not self._loading:
            self.dirty = True

    def _changed(self) -> None:
        if self._loading:
            return
        self.dirty = True
        self._recompute()

    def _on_kind(self, kind: str) -> None:
        self.pay_stack.setCurrentIndex(("cash", "credit", "scrap").index(kind))
        self._changed()

    def _on_source(self) -> None:
        self._fill_sources()
        self._changed()

    # ---- الحساب والعرض ---------------------------------------------------------
    def _posted_state(self) -> dict[str, Any]:
        """المستند المرحّل: الأرقام المحفوظة + سطور الإهلاك اللي اتسجّلت + القيد المرحّل."""
        d = self.doc
        lines = []
        rows_by_asset: dict[int, list] = {}
        for r in self.service.depreciation_of(d["id"]):
            rows_by_asset.setdefault(int(r["asset_id"]), []).append(
                {"period": r["period"], "amount": r["amount"], "late": r["period"] < d["disposal_date"].replace(day=1)})
        for ln in d["lines"]:
            lines.append({**ln, "rows": rows_by_asset.get(int(ln["asset_id"]), []), "note": "", "error": ""})
        totals = {k: d[k] for k in ("asset_count", "total_cost", "total_depr", "total_accum", "total_book",
                                    "total_price", "vat_amount", "total_amount", "gain_amount", "loss_amount")}
        who = f" بواسطة {d.get('posted_by_name') or ''}" if d.get("posted_by_name") else ""
        when = f" — {d['posted_at'].astimezone():%d/%m/%Y %H:%M}" if d.get("posted_at") else ""
        return {"calc": {"lines": lines, "totals": totals, "errors": [],
                         "sale_period": d["disposal_date"].replace(day=1)},
                "checks": [("ok", f"مرحّل{who}{when}")], "entry": self.service.posted_entry(d["id"]),
                "customer": None, "ready": False, "last_run": None, "exit_period": None}

    def _recompute(self) -> None:
        try:
            if self.posted:
                self.state = self._posted_state()
            else:
                self.state = self.service.state(self.data(), self.doc["id"] if self.doc else None)
        except BusinessError as exc:
            self.state = {"calc": {"lines": [], "totals": {}, "errors": [str(exc)], "sale_period": None},
                          "checks": [("no", str(exc))], "entry": [], "customer": None, "ready": False}
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر الحساب", exc)
            self.state = None
        self._fill()

    def _fill(self) -> None:
        s = self.state or {}
        calc = s.get("calc") or {}
        lines = calc.get("lines") or []
        t = calc.get("totals") or {}
        kind = self.kind
        posted = self.posted
        # رقم المستند والحالة
        self.no_edit.setText(self.doc["doc_no"] if self.doc else "(بيتصرف مع «حفظ مسودة»)")
        status = "posted" if posted else ("draft" if self.doc else "new")
        text, bg, fg = BADGES[status]
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:9px; padding:2px 10px; "
                                        "font-size:12px; font-weight:800;")
        self.pay_caption.setText({"cash": "الخزنة / البنك *", "credit": "العميل *", "scrap": "السبب *"}[kind])
        cust = s.get("customer")
        self.customer_info.setText(
            f"الرصيد {money(cust['balance'])} · حد الائتمان {money(cust['limit']) if cust['limit'] else 'من غير حد'}"
            f" · بعد البيع {money(cust.get('after', cust['balance']))}" if kind == "credit" and cust else "")
        self.desc_edit.setPlaceholderText("استبعاد أصول ثابتة" if kind == "scrap" else "بيع أصول ثابتة")
        for w in (self.date_edit, self.source_combo, self.source_edit, self.customer_edit, self.reason_combo,
                  self.vat_check, self.catch_check, self.desc_edit, *self.kind_chips.values()):
            w.setEnabled(not posted)
        self.vat_check.setEnabled(not posted and kind != "scrap" and bool(self._choices.get("vat")))
        self.add_frame.setVisible(not posted)
        self.price_caption.setVisible(kind != "scrap")
        self.price_edit.setVisible(kind != "scrap")
        # جدول الأصول
        self._loading = True
        try:
            self.line_table.setRowCount(len(lines))
            for i, ln in enumerate(lines):
                note = ln.get("error") or ln.get("note") or ""
                color = BAD if ln.get("error") else (WARN if note.startswith("⚠") else MUTED)
                gl = Decimal(ln.get("gain_loss") or 0)
                price_cell = _item("—" if kind == "scrap" else money(ln["price"]), number=True, bold=True,
                                   editable=not posted and kind != "scrap")
                if not posted and kind != "scrap":
                    price_cell.setBackground(QColor("#FFFBEB"))
                tip = (f"{ln['name_ar']} — {ln.get('category_name') or ''}\n"
                       f"المجمع لحد آخر ترحيل {money(ln['accum_before'])} + إهلاك لحد البيع {money(ln['depr_amount'])}"
                       f" = المجمع عند البيع {money(ln['accum_total'])}"
                       + (f"\nض.ق.م {money(ln['vat_amount'])}" if Decimal(ln["vat_amount"] or 0) else "")
                       + (f"\n{note}" if note else ""))
                cells = {L_NO: _item(str(i + 1)), L_CODE: _item(ln["code"], bold=True),
                         L_NAME: _item(ln["name_ar"], right=True),
                         L_COST: _item(money(ln["cost"]), number=True),
                         L_ACC0: _item(money(ln["accum_before"]), number=True),
                         L_DEPR: _item(money(ln["depr_amount"]), number=True,
                                       color=WARN if Decimal(ln["depr_amount"] or 0) else None),
                         L_BOOK: _item(money(ln["book_value"]), number=True, bold=True),
                         L_PRICE: price_cell,
                         L_GL: _item(gain_text(gl), number=True, bold=True, color=BAD if gl < 0 else OK),
                         L_NOTE: _item(("✖ " if ln.get("error") else "") + note, right=True, color=color)}
                for c, cell in cells.items():
                    cell.setToolTip(tip if c != L_PRICE or posted or kind == "scrap"
                                    else tip + "\n(دبل كليك عشان تعدّل السعر)")
                    self.line_table.setItem(i, c, cell)
            self.line_table.setEditTriggers(QAbstractItemView.NoEditTriggers if posted
                                            else QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        finally:
            self._loading = False
        self.tabs.setTabText(0, f"📋 الأصول ({len(lines)})")
        # الإهلاك لحد البيع
        rows = [(ln, r) for ln in lines for r in ln.get("rows") or []]
        notes = [ln for ln in lines if not ln.get("rows") and (ln.get("note") or ln.get("error"))]
        self.depr_table.clearSpans()
        self.depr_table.setRowCount(len(rows) + len(notes) + (1 if lines else 0))
        n = 0
        for ln, r in rows:
            late = r.get("late")
            for c, cell in enumerate([_item(ln["code"], bold=True), _item(ln["name_ar"], right=True),
                                      _item(month_name(r["period"])),
                                      _item("⏳ متأخر — مااترحّلش" if late else "🏷️ شهر البيع",
                                            color=WARN if late else "#9D174D", bold=True),
                                      _item(money(r["amount"]), number=True)]):
                self.depr_table.setItem(n, c, cell)
            n += 1
        for ln in notes:
            text = ln.get("error") or ln.get("note")
            for c, cell in enumerate([_item(ln["code"], bold=True), _item(ln["name_ar"], right=True),
                                      _item(("✖ " if ln.get("error") else "ℹ ") + text, right=True,
                                            color=BAD if ln.get("error") else MUTED)]):
                cell.setBackground(QColor("#F8FAFC"))
                self.depr_table.setItem(n, c, cell)
            self.depr_table.setSpan(n, 2, 1, 3)
            n += 1
        if lines:
            for c, cell in enumerate([_item(""), _item("إجمالي الإهلاك لحد البيع (مدين مصروف الإهلاك / دائن المجمع)",
                                                       right=True, bold=True), _item(""), _item(""),
                                      _item(money(t.get("total_depr") or 0), number=True, bold=True)]):
                cell.setBackground(QColor("#E8F5EC"))
                self.depr_table.setItem(n, c, cell)
        last = s.get("last_run")
        exit_period = s.get("exit_period")
        info = []
        if posted:
            info.append("الشهور دي اتسجّلت للأصول في سطور الإهلاك — «📉 الإهلاك» مابيحسبهاش تاني والأصول خرجت منه.")
        else:
            info.append(f"آخر شهر اترحّل في «📉 الإهلاك»: {month_name(last['period'])} ({last['doc_no']})"
                        if last else "لسه مفيش شهر إهلاك اترحّل")
            info.append("الشهور دي بتتسجّل للأصل في سطور الإهلاك مع الترحيل فـ«📉 الإهلاك» مابيحسبهاش تاني")
            if exit_period:
                info.append(f"الأصل بيخرج من الإهلاك من {month_name(exit_period)}")
        self.depr_info.setText(" · ".join(info))
        # القيد
        entry = s.get("entry") or []
        self._fill_entry(entry, kind)
        entry_no = (self.doc or {}).get("entry_no") if posted else None
        self.entry_info.setText(f"رقم القيد: {entry_no or (self.doc or {}).get('doc_no') or '(بيتصرف مع الترحيل)'} · "
                                f"التاريخ: {_d(_pydate(self.date_edit.date()))} · قيد واحد للمستند"
                                + ("" if entry else "\nالقيد بيبان لما الأصول والأسعار تكمل من غير أخطاء."))
        # الإجماليات يمين
        self.side["kind"].setText(KIND_NAMES[kind])
        self.side["count"].setText(str(t.get("asset_count") or 0))
        self.side["cost"].setText(money(t.get("total_cost") or 0))
        self.side["accum"].setText(money(t.get("total_accum") or 0))
        self.side["book"].setText(money(t.get("total_book") or 0))
        self.side["price"].setText(money(t.get("total_price") or 0))
        self.side["vat"].setText(money(t.get("vat_amount") or 0))
        self.depr_note.setText(f"منه إهلاك لحد البيع {money(t.get('total_depr') or 0)}")
        for key in ("price", "vat"):
            self.side_frames[key].setVisible(kind != "scrap")
        self.net_box.setVisible(kind != "scrap")
        source_word = "البنك" if self.source_combo.currentData() == "bank" else "الخزنة"
        self.net_caption.setText("على العميل" if kind == "credit" else f"داخل {source_word}")
        self.net_value.setText(money(t.get("total_amount") or 0))
        gl = Decimal(t.get("gain_amount") or 0) - Decimal(t.get("loss_amount") or 0)
        loss = gl < 0
        self.gl_box_gain.setVisible(not loss)
        self.gl_box_loss.setVisible(loss)
        if loss:
            self.loss_caption.setText("خسارة الاستبعاد" if kind == "scrap" else "خسارة البيع")
            self.loss_value.setText(money(-gl))
        else:
            self.gain_caption.setText("مكسب البيع")
            self.gain_value.setText(money(gl))
        checks = s.get("checks") or []
        self.checks_label.setText("<br>".join(
            f"<span style='color:{CHECK_MARKS[k][1]}; font-weight:800; font-size:11px;'>{CHECK_MARKS[k][0]} {msg}</span>"
            for k, msg in checks))
        # رسالة «الأرقام اتغيّرت»
        if self.stale and not posted:
            self.message_label.setText("✖ " + self.stale)
            self.message_label.setStyleSheet("color:#B91C1C; background:#FEE2E2; border:1px solid #FECACA; "
                                             "border-radius:8px; padding:6px 12px; font-weight:800;")
            self.message_label.show()
        else:
            self.message_label.hide()
        self._update_buttons()

    def _fill_entry(self, entry: list[dict[str, Any]], kind: str) -> None:
        sale_word = "الاستبعاد" if kind == "scrap" else "البيع"
        rows: list[tuple[str, dict | None]] = []
        section = None
        for ln in entry:
            sec = ln.get("section") or (sale_word if ln.get("role") is not None else None)
            if sec and sec != section:
                rows.append((f"— {sec} —", None))
                section = sec
            rows.append(("", ln))
        self.entry_table.clearSpans()
        self.entry_table.setRowCount(len(rows) + (1 if entry else 0))
        debit = credit = ZERO
        for i, (title, ln) in enumerate(rows):
            if ln is None:
                cell = _item(title, bold=True, color=GREEN)
                cell.setBackground(QColor("#F1F5F9"))
                self.entry_table.setItem(i, 0, cell)
                self.entry_table.setSpan(i, 0, 1, len(ENTRY_HEADERS))
                continue
            d, c = Decimal(ln["debit"] or 0), Decimal(ln["credit"] or 0)
            debit, credit = debit + d, credit + c
            for col, cell in enumerate([_item(ln["account_code"], bold=True), _item(ln["account_name"], right=True),
                                        _item(money(d) if d else "", number=True),
                                        _item(money(c) if c else "", number=True)]):
                self.entry_table.setItem(i, col, cell)
        if entry:
            last = len(rows)
            balanced = "متوازن ✔" if debit == credit else "مش متوازن ✖"
            for col, cell in enumerate([_item(""), _item(f"الإجمالي ({balanced})", right=True, bold=True),
                                        _item(money(debit), number=True, bold=True),
                                        _item(money(credit), number=True, bold=True)]):
                cell.setBackground(QColor("#E8F5EC"))
                self.entry_table.setItem(last, col, cell)

    def _update_buttons(self) -> None:
        if not hasattr(self, "checks_label"):
            return
        s = self.state or {}
        draft = bool(self.doc) and self.doc["status"] == "draft"
        posted = self.posted
        self.new_doc_button.setEnabled(self.can("create"))
        self.draft_button.setEnabled(not posted and bool(self.lines) and self.can("save")
                                     and self.can("edit" if self.doc else "create"))
        self.recalc_button.setEnabled(draft and not self.dirty and self.can("save"))
        self.post_button.setEnabled(draft and not self.dirty and not self.stale and bool(s.get("ready"))
                                    and self.can("post"))
        self.unpost_button.setEnabled(posted and self.can("unpost"))
        self.delete_draft_button.setEnabled(draft and self.can("delete"))
        self.export_button.setEnabled(bool(self.lines) and self.can("export"))
        self.add_button.setEnabled(not posted)
        self.remove_button.setEnabled(not posted and bool(self.lines))

    # ---- الأصول ----------------------------------------------------------------
    def add_line(self) -> None:
        if self.posted:
            return
        asset_id = self.asset_edit.currentData()
        if asset_id is None:
            messages.warn(self, "إضافة أصل", "اختار الأصل الأول.")
            return
        if any(ln["asset_id"] == asset_id for ln in self.lines):
            messages.warn(self, "إضافة أصل", "الأصل موجود في المستند.")
            return
        price = self.price_edit.text().strip() if self.kind != "scrap" else ""
        self.lines.append({"asset_id": asset_id, "price": price.replace(",", "") or "0"})
        self.asset_edit.set_value(None)
        self.price_edit.clear()
        self._changed()

    def remove_line(self) -> None:
        if self.posted:
            return
        row = self.line_table.currentRow()
        if not 0 <= row < len(self.lines):
            messages.warn(self, "حذف الأصل", "اختار الأصل من الجدول الأول.")
            return
        del self.lines[row]
        self._changed()

    def _on_price_cell(self, item: QTableWidgetItem) -> None:
        if self._loading or item.column() != L_PRICE or self.posted:
            return
        row = item.row()
        if 0 <= row < len(self.lines):
            self.lines[row]["price"] = item.text().replace(",", "").strip() or "0"
            self._changed()

    # ---- البحث (🔍) ----------------------------------------------------------------
    def _pick(self, title: str, columns: list[tuple[str, str]], rows: list[dict]) -> Any:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog(title, columns, rows, parent=self)
        if dialog.exec() and dialog.selected_id is not None:
            return dialog.selected_id
        return None

    def _find_asset(self) -> None:
        rows = [{"id": a["id"], "code": a["code"], "name": a["name_ar"], "category": a["category_name"],
                 "cost": money(a["cost"])} for a in self._choices.get("assets") or []]
        picked = self._pick("الأصول في الخدمة", [("code", "الكود"), ("name", "الأصل"), ("category", "الفئة"),
                                                 ("cost", "التكلفة")], rows)
        if picked is not None:
            self.asset_edit.set_value(picked)
            self.price_edit.setFocus()

    def _find_source(self) -> None:
        if self.source_combo.currentData() == "bank":
            rows = [{"id": b["id"], "code": b["code"], "name": b["bank_name"]} for b in self._choices.get("banks") or []]
            title = "الحسابات البنكية"
        else:
            rows = [{"id": t["id"], "code": t["code"], "name": t["name_ar"]}
                    for t in self._choices.get("treasuries") or []]
            title = "الخزائن"
        picked = self._pick(title, [("code", "الكود"), ("name", "الاسم")], rows)
        if picked is not None:
            self.source_edit.set_value(picked)

    def open_lookup(self) -> None:
        """«🔍 بحث» (F1): المستندات بفلتر فترة وحالة ونوع وصفحات ← «اختيار» ← المستند بينزل في الشاشة."""
        if self.dirty and not messages.ask_yes_no(self, "بحث", "فيه تعديلات لسه متحفظتش — تسيبها؟"):
            return
        try:
            dialog = AssetDisposalSearchDialog(self.service, self.format_cell, self)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر البحث", exc)
            return
        if dialog.exec() and dialog.selected_id is not None:
            self.load(dialog.selected_id)

    # ---- العمليات ------------------------------------------------------------
    def _fail(self, title: str, exc: Exception) -> None:
        messages.show_error(self, "اتعدّل من جهاز تاني" if isinstance(exc, ConcurrentEditError) else title, exc)
        if self.doc:
            self.load(self.doc["id"])

    def save_draft(self) -> None:
        if not self.valid_document_dates():
            return
        if self.posted:
            return
        try:
            doc_id = self.service.save_draft(self.doc["id"] if self.doc else None, self.data(),
                                             self.doc["row_version"] if self.doc else None)
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتحفظش", exc)
            return
        self.load(doc_id)
        d = self.doc or {}
        messages.info(self, "حفظ مسودة", f"✔ اتحفظت المسودة {d.get('doc_no', '')} — {d.get('asset_count', 0)} أصل · "
                                         f"القيمة الدفترية {money(d.get('total_book') or 0)}.")

    def recalculate(self) -> None:
        if not self.doc:
            return
        try:
            self.service.recalculate(self.doc["id"], self.doc["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتحسبش", exc)
            return
        self.load(self.doc["id"])
        messages.info(self, "إعادة حساب", f"✔ اتحسب {doc_label(self.doc)} من جديد.")

    def post_doc(self) -> None:
        if not self.valid_document_dates():
            return
        d = self.doc
        if not d or d["status"] != "draft":
            return
        loss = Decimal(d["loss_amount"] or 0)
        gain = Decimal(d["gain_amount"] or 0)
        text = (f"ترحيل {doc_label(d)}؟\n{d['asset_count']} أصل — القيمة الدفترية {money(d['total_book'])}\n"
                + (f"الإجمالي {money(d['total_amount'])}\n" if d["kind"] != "scrap" else "")
                + (f"⚠ فيه خسارة {money(loss)}" if loss else "") + (f"\nمكسب {money(gain)}" if gain else ""))
        if not messages.ask_yes_no(self, "ترحيل", text.strip()):
            return
        try:
            no = self.service.post(d["id"], d["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااترحّلش", exc)
            return
        self.load(d["id"])
        messages.info(self, "ترحيل", f"✔ اترحّل {no} — والأصول خرجت من «📉 الإهلاك».")

    def unpost_doc(self) -> None:
        d = self.doc
        if not d or d["status"] != "posted":
            return
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"إلغاء ترحيل {doc_label(d)}؟\nالقيد وسطور إهلاك البيع هيتمسحوا والأصول ترجع «في "
                                   "الخدمة» والمستند يرجع مسودة."):
            return
        try:
            self.service.unpost(d["id"], d["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتلغاش", exc)
            return
        self.load(d["id"])
        messages.info(self, "إلغاء الترحيل", f"✔ اتلغى ترحيل {d['doc_no']} — رجع مسودة.")

    def delete_doc(self) -> None:
        d = self.doc
        if not d or d["status"] != "draft":
            return
        if not messages.ask_yes_no(self, "حذف المسودة", f"حذف المسودة {d['doc_no']}؟\nرقمها هيرجع للمستند الجاي."):
            return
        try:
            self.service.delete_draft(d["id"], d["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتمسحتش", exc)
            return
        self.new_doc()

    def export_excel(self) -> None:
        owner = self.export_owner()
        calc = (self.state or {}).get("calc") or {}
        rows = calc.get("lines") or []
        if not self.can("export") or not rows:
            return
        title = f"{self.TITLE} {(self.doc or {}).get('doc_no') or ''}".strip()
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        columns = [("code", "الكود"), ("name_ar", "الأصل"), ("category_name", "الفئة"), ("cost", "التكلفة"),
                   ("accum_before", "المجمع لحد آخر ترحيل"), ("depr_amount", "إهلاك لحد البيع"),
                   ("accum_total", "المجمع عند البيع"), ("book_value", "القيمة الدفترية"), ("price", "سعر البيع"),
                   ("vat_amount", "ض.ق.م"), ("gain_loss", "مكسب / (خسارة)")]

        def fmt(key: str, value: Any, _row: dict) -> str:
            if key == "gain_loss":
                return gain_text(value)
            if isinstance(value, Decimal):
                return money(value)
            return str(value or "")

        try:
            export_rows_to_excel(Path(path), title, columns, rows, fmt,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر {len(rows)} أصل.")

    def closeEvent(self, event) -> None:  # noqa: ANN001 - Qt
        if self.dirty and not messages.ask_yes_no(self, "خروج", "فيه بيانات لسه متحفظتش. عايز تخرج من غير حفظ؟"):
            event.ignore()
            return
        QWidget.closeEvent(self, event)


class AssetDisposalSearchDialog(QDialog):
    """«🔍 بحث»: المستندات بفلتر فترة (السنة دي في الأول) وحالة ونوع وكلمة + صفحات ← «اختيار» ← المستند في الشاشة."""

    def __init__(self, service: AssetDisposalService, formatter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.selected_id: Any = None
        self.page = 1
        self.pages = 1
        self.setWindowTitle("🔍 بحث — بيع / استبعاد الأصول")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(1040, 540)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        today = dt.date.today()
        self.date_from, self.date_to = DateEdit(), DateEdit()
        for edit, value in ((self.date_from, today.replace(month=1, day=1)), (self.date_to, today.replace(month=12, day=31))):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setDate(_qdate(value))
        self.status = QComboBox()
        for text, value in (("الكل", "all"), ("مسودات", "draft"), ("مرحّلة", "posted")):
            self.status.addItem(text, value)
        self.kind = QComboBox()
        self.kind.addItem("كل الأنواع", None)
        for k, text in KIND_NAMES.items():
            self.kind.addItem(text, k)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText("🔍 رقم المستند أو العميل أو كود / اسم الأصل…")
        self.keyword.setClearButtonEnabled(True)
        for widget, label in ((self.date_from, "من"), (self.date_to, "إلى"), (self.status, "الحالة"),
                              (self.kind, "النوع")):
            top.addWidget(QLabel(label))
            top.addWidget(widget)
        top.addWidget(self.keyword, 1)
        layout.addLayout(top)
        self.table = DataTable(AssetDisposalsScreen.COLUMNS, formatter=formatter)
        layout.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        self.count = QLabel("")
        self.count.setStyleSheet(f"color:{MUTED}; font-weight:800;")
        bottom.addWidget(self.count, 1)
        self.prev_button = QPushButton("› السابق")
        self.next_button = QPushButton("التالي ‹")
        self.choose_button = QPushButton("✔ اختيار")
        self.choose_button.setStyleSheet(button_qss("green"))
        close = QPushButton("إغلاق")
        close.setStyleSheet(button_qss("white"))
        for b in (self.prev_button, self.next_button, self.choose_button, close):
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(32)
            bottom.addWidget(b)
        layout.addLayout(bottom)
        self.prev_button.clicked.connect(lambda: self._go(self.page - 1))
        self.next_button.clicked.connect(lambda: self._go(self.page + 1))
        self.choose_button.clicked.connect(self._choose)
        close.clicked.connect(self.reject)
        self.table.doubleClicked.connect(lambda _i: self._choose())
        self.table.itemSelectionChanged.connect(self._sync)
        self.keyword.textChanged.connect(lambda _t: self._go(1))
        self.keyword.returnPressed.connect(self._choose)
        for combo in (self.status, self.kind):
            combo.currentIndexChanged.connect(lambda _i: self._go(1))
        for edit in (self.date_from, self.date_to):
            edit.dateChanged.connect(lambda _d: self._go(1))
        self._go(1)
        self.keyword.setFocus()

    def _args(self) -> tuple:
        self.date_from.require_valid()
        self.date_to.require_valid()
        return (_pydate(self.date_from.date()), _pydate(self.date_to.date()), self.status.currentData(),
                self.keyword.text().strip(), self.kind.currentData())

    def _go(self, page: int) -> None:
        try:
            total = self.service.count_docs(*self._args())
            self.pages = max(1, -(-total // PAGE_SIZE))
            self.page = min(max(1, page), self.pages)
            rows = self.service.list_docs(*self._args(), page=self.page, page_size=PAGE_SIZE)
        except Exception as exc:  # noqa: BLE001
            self.table.set_rows([])
            self.count.clear()
            messages.show_error(self, "تعذّر البحث", exc)
            return
        self.table.set_rows(rows)
        self.table.clearSelection()
        self.count.setText(f"{total:,} مستند · صفحة {self.page} من {self.pages}")
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < self.pages)
        self._sync()

    def _sync(self) -> None:
        self.choose_button.setEnabled(self.table.current_id() is not None and bool(self.table.selectedItems()))

    def _choose(self) -> None:
        if not valid_input_dates(self):
            return
        if not self.table.selectedItems():
            return
        record_id = self.table.current_id()
        if record_id is not None:
            self.selected_id = record_id
            self.accept()
