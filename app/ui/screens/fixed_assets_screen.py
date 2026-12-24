"""شاشة «سجل الأصول الثابتة» — النموذج 1 «فورم بعرض الشاشة + 🔍 بحث منبثق» (اختيار المستخدم 2026-12-06).

```
┌ [🔍 بحث][أصل جديد][تعديل][حفظ مسودة][ترحيل ✔][إلغاء الترحيل][حذف][إلغاء][تحديث][تصدير إكسل][خروج]      (عرض) ┐
│ ┌ الأصل ────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ كود الأصل · الحالة · رقم القيد                                                                 │ │
│ │ اسم الأصل *                    │ الفئة * 🔍                                                    │ │
│ │ طريقة الإضافة *                │ دفعنا من [خزنة/بنك] 🔍 · أو المورد 🔍 · أو ☐ متسجّل + المجمع       │ │
│ │ تاريخ الشراء * · بداية الإهلاك *│ التكلفة * ☐ عليه ض.ق.م                                        │ │
│ │ الخردة · العمر (سنين) *         │ طريقة الإهلاك [ثابت/متناقص] · النسبة %                         │ │
│ └──────────────────────────────────────────────────────────────────────────────────┘ │
│ [التكلفة]             │ [📋 بيانات إضافية][📉 جدول الإهلاك][📒 القيد][📎 المرفقات (n)]                   │
│ [القسط الشهري]        │                                                                            │
│ [مجمع الإهلاك]        │                                                                            │
│ [القيمة الدفترية]     │                                                                            │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```
* **تعديل أصل مرحّل** (رد المستخدم: «بصلاحية»): «تعديل» بيفتح **البيانات الإدارية بس** (المسؤول · المكان ·
  المسلسل · الفاتورة · الملاحظات · إيقاف الإهلاك) لصاحب صلاحية «تعديل بعد الترحيل» — المالية بإلغاء الترحيل.
* الأصل القديم: «مجمع الإهلاك أول المدة» بيتحسب لوحده من الجدول (لحد آخر شهر قبل أول سنة) ويتعدّل.
* «📎 المرفقات» (المرحلة «هـ» — النموذج 7): ``fixed_asset_attachments_panel`` — الملف جوه القاعدة، متجمّعة حسب
  التصنيف، وبتتضاف حتى للأصل المرحّل بصلاحية «تعديل».
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.errors import BusinessError, ConcurrentEditError
from app.services.fixed_asset_attachment_service import FixedAssetAttachmentService
from app.services.fixed_asset_service import (
    KIND_NAMES,
    METHOD_NAMES,
    PAGE_SIZE,
    FixedAssetService,
    default_declining_rate,
    months_of,
    yearly_schedule,
)
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen, export_rows_to_excel
from app.ui.common.data_table import DataTable, default_format
from app.ui.common.date_edit import DateEdit
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.party_edit import PartyEdit
from app.ui.screens.fixed_asset_attachments_panel import TAB_TEXT, AssetAttachmentsPanel
from app.ui.screens.journal_entries_screen import BADGE, CHIP_STYLE, STATUS_BADGES, ltr, money
from app.ui.screens.vouchers_screen import (
    BAD,
    BLUE,
    DRAFT_COLOR,
    GREEN_BUTTON,
    KPI_STYLE,
    LOOKUP_STYLE,
    MUTED,
    OK_COLOR,
    ROW_GAP,
    ROW_HEIGHT,
    VALUE_STYLE,
    WARN_STYLE,
    WHITE_BUTTON,
    _ColumnLayout,
    _pydate,
    _qdate,
    rate_text,
)

ASSET_COLOR = "#0F766E"
MID_LABEL = 92
BLOCK_STYLE = ("color:#B91C1C; background:#FEE2E2; border:1px solid #FECACA; border-radius:6px; padding:6px 10px; "
               "font-weight:900;")
(E_ACCOUNT, E_DEBIT, E_CREDIT) = range(3)
SCHED_HEADERS = ["السنة", "الشهور", "إهلاك السنة", "المجمع آخر السنة", "القيمة الدفترية"]
# الأصل المرحّل: الجدول بالشهر وقصاد كل شهر حالته في «📉 الإهلاك» (0063).
MONTH_HEADERS = ["الشهر", "#", "الإهلاك", "المجمع", "القيمة الدفترية", "الترحيل"]
PROGRESS = {"opening": ("مجمع أول المدة", MUTED, "#F8FAFC"), "posted": ("✔ {doc}", "#087443", "#ECFDF3"),
            "draft": ("📝 مسودة {doc}", "#92400E", "#FFFBEB"), "frozen": ("⏸ موقوف — اتخطّى", "#1D4ED8", "#EFF6FF"),
            "due": ("⏳ مستحق", "#B45309", ""), "future": ("لسه", MUTED, ""),
            # بيع / استبعاد الأصول (0064): الإهلاك لحد البيع اتسجّل مع المستند · بعده الأصل خرج من الخدمة.
            "disposal": ("🏷️ لحد البيع {doc}", "#9D174D", "#FDF2F8"), "sold": ("✖ بعد البيع — خرج من الخدمة", MUTED, "#F8FAFC")}
SOLD_STYLE = ("color:#9D174D; background:#FDF2F8; border:1px solid #F9A8D4; border-radius:8px; padding:6px 12px; "
              "font-weight:900;")
SCRAP_STYLE = ("color:#334155; background:#F1F5F9; border:1px solid #CBD5E1; border-radius:8px; padding:6px 12px; "
               "font-weight:900;")
DISPOSAL_TAB = "🏷️ البيع / الاستبعاد"
DISPOSAL_KINDS = {"cash": "💵 بيع نقدي", "credit": "🧾 بيع آجل", "scrap": "🗑 استبعاد / تكهين"}


def _num(text: str) -> Decimal | None:
    try:
        value = Decimal(str(text or "").strip().replace(",", ""))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _plain_number(value: Any) -> str:
    """رقم من غير أصفار زيادة (3.00 ← 3 · 66.6700 ← 66.67)."""
    if value in (None, ""):
        return ""
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


class FixedAssetsScreen(BaseScreen):
    MODULE = "acc"
    TARGET = "fixed_assets"
    TITLE = "سجل الأصول الثابتة"
    ICON = "🏢"
    FORM_TITLE = "الأصل"
    NEW_TEXT = "أصل جديد"
    LIST_TITLE = "الأصول"
    SEARCH_PLACEHOLDER = "🔍 كود الأصل أو اسمه أو الرقم المسلسل… (F1)"
    # أعمدة نافذة «🔍 بحث» وتصدير الإكسل (القايمة نفسها مستخبية — الـ Base محتاجها بس).
    COLUMNS = [("code", "الكود"), ("name_ar", "اسم الأصل"), ("category_name", "الفئة"),
               ("acquisition_kind", "الإضافة"), ("purchase_date", "تاريخ الشراء"), ("cost", "التكلفة"),
               ("custodian_name", "المسؤول"), ("status", "الحالة")]
    EXIT_LAST = True

    def __init__(self, service: FixedAssetService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or FixedAssetService()
        self._choices: dict[str, Any] = self._no_choices()
        self._filling = False
        self._admin_edit = False                       # تعديل أصل مرحّل: البيانات الإدارية بس
        self._accum_touched = False                    # «مجمع أول المدة» اتكتب بالإيد
        self._tax_code_id: int | None = None
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_side)
        super().__init__(parent)
        self.save_button.setText("حفظ مسودة")
        self.save_button.setMinimumWidth(self.save_button.fontMetrics().horizontalAdvance("حفظ مسودة") + 30)
        try:                                                        # الشاشة بتفتح على آخر أصل
            latest = self.service.latest_id()
        except Exception:  # noqa: BLE001 - الشاشة بتفتح فاضية
            latest = None
        if latest:
            self.load(latest)

    # ---- البناء ------------------------------------------------------------
    @staticmethod
    def _date_edit() -> DateEdit:
        edit = DateEdit()
        edit.setCalendarPopup(True)
        edit.setDisplayFormat("dd/MM/yyyy")
        edit.setLayoutDirection(Qt.LeftToRight)
        edit.setDate(_qdate(dt.date.today()))
        return edit

    @staticmethod
    def _number_edit(placeholder: str = "0.00") -> QLineEdit:
        edit = QLineEdit()
        edit.setLayoutDirection(Qt.LeftToRight)
        edit.setPlaceholderText(placeholder)
        return edit

    def build_form(self, box: QGroupBox) -> None:
        box.setStyleSheet(f"QGroupBox#formBox {{ border-top:3px solid {ASSET_COLOR}; }}"
                          f"QGroupBox#formBox::title {{ color:{ASSET_COLOR}; }}")
        form = QFormLayout(box)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(ROW_GAP)
        form.setContentsMargins(14, 20, 14, 12)
        # ---- الخانات ----
        self.code_edit = QLineEdit()
        self.code_edit.setReadOnly(True)
        self.code_edit.setToolTip("كود الأصل (AST-001) بيتاخد مع أول حفظ")
        self.status_label = QLabel("")
        self.entry_edit = QLineEdit()
        self.entry_edit.setReadOnly(True)
        self.entry_edit.setToolTip("رقم قيد الإضافة (FA-2026-00001) بيتاخد مع أول ترحيل")
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(150)
        self.name_edit.setPlaceholderText("مثلاً: لابتوب Dell — المكتب الفني")
        self.name_edit.textChanged.connect(self._changed)
        self.category_edit = LookupEdit("اكتب اسم الفئة… *")
        self.category_edit.value_changed.connect(self._on_category)
        self.category_find = self._lookup_button(self._find_category, "اختار الفئة من القايمة")
        self.kind_combo = QComboBox()
        for value, text in KIND_NAMES.items():
            self.kind_combo.addItem(text, value)
        self.kind_combo.currentIndexChanged.connect(self._on_kind)
        # طريقة الإضافة ← الخانة اللي جنبها (نقدي: الخزنة / البنك · آجل: المورد · قديم: متسجّل + المجمع)
        self.source_kind = QComboBox()
        self.source_kind.addItem("💵 خزنة", "treasury")
        self.source_kind.addItem("🏦 بنك", "bank")
        self.source_kind.setMaximumWidth(88)
        self.source_kind.currentIndexChanged.connect(self._on_source_kind)
        self.source_edit = LookupEdit("اختار الخزنة… *")
        self.source_edit.value_changed.connect(self._changed)
        self.source_find = self._lookup_button(self._find_source, "اختار الخزنة أو الحساب البنكي من القايمة")
        self.supplier_edit = PartyEdit("اكتب اسم المورد أو كوده… *", self.service.suppliers, "الموردين",
                                       columns=[("code", "الكود"), ("name_ar", "المورد")])
        self.supplier_edit.value_changed.connect(self._changed)
        self.supplier_find = self._lookup_button(self.supplier_edit.open_search, "اختار المورد من القايمة")
        self.registered_check = QCheckBox("رصيده متسجّل في الأرصدة الافتتاحية (من غير قيد)")
        self.registered_check.setToolTip("علّم لو تكلفة الأصل ومجمعه داخلين في «الأرصدة الافتتاحية» — "
                                         "من غير علامة بيتعمل قيد افتتاحي من هنا")
        self.registered_check.toggled.connect(self._changed)
        self.accum_edit = self._number_edit()
        self.accum_edit.setToolTip("مجمع الإهلاك لحد آخر شهر قبل أول سنة في البرنامج — محسوب من الجدول ويتعدّل")
        self.accum_edit.setMaximumWidth(130)
        self.accum_edit.textEdited.connect(self._on_accum_edited)
        self.purchase_date = self._date_edit()
        self.purchase_date.dateChanged.connect(self._on_purchase_date)
        self.start_date = self._date_edit()
        self.start_date.setToolTip("الإهلاك بيبدأ من أول الشهر ده (الشهر كامل)")
        self.start_date.dateChanged.connect(self._changed)
        self.cost_edit = self._number_edit()
        self.cost_edit.textChanged.connect(self._changed)
        self.vat_check = QCheckBox("عليه ض.ق.م")
        self.vat_check.setToolTip("التكلفة قبل الضريبة — الضريبة بتتقيّد على «ض.ق.م مدخلات»")
        self.vat_check.toggled.connect(self._changed)
        self.salvage_edit = self._number_edit()
        self.salvage_edit.textChanged.connect(self._changed)
        self.life_edit = self._number_edit("بالسنين")
        self.life_edit.setMaximumWidth(110)
        self.life_edit.textChanged.connect(self._on_life)
        self.life_note = QLabel("")
        self.life_note.setStyleSheet(f"color:{BLUE}; font-weight:700;")
        self.method_combo = QComboBox()
        for value, text in METHOD_NAMES.items():
            self.method_combo.addItem(text, value)
        self.method_combo.currentIndexChanged.connect(self._on_method)
        self.rate_label = QLabel("النسبة في السنة %")
        self.rate_edit = self._number_edit("%")
        self.rate_edit.setMaximumWidth(90)
        self.rate_edit.setToolTip("القسط المتناقص: النسبة في السنة من القيمة الدفترية (المقترح ضعف نسبة القسط الثابت)")
        self.rate_edit.textChanged.connect(self._changed)
        self.category_note = QLabel("")
        self.category_note.setStyleSheet(f"color:{BLUE}; font-weight:700;")
        self.year_note = QLabel("")
        self.year_note.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for note in (self.category_note, self.year_note, self.life_note):
            note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            note.setMinimumHeight(20)
        for widget in (self.code_edit, self.entry_edit, self.name_edit, self.category_edit, self.kind_combo,
                       self.source_kind, self.source_edit, self.supplier_edit, self.accum_edit, self.purchase_date,
                       self.start_date, self.cost_edit, self.salvage_edit, self.life_edit, self.method_combo,
                       self.rate_edit):
            widget.setMinimumHeight(ROW_HEIGHT)

        # ---- الترتيب ----
        def row(*items: Any) -> QHBoxLayout:
            lay = QHBoxLayout()
            lay.setSpacing(8)
            for it in items:
                if isinstance(it, str):
                    lay.addWidget(QLabel(it))
                elif isinstance(it, tuple):
                    lay.addWidget(it[0], it[1])
                else:
                    lay.addWidget(it)
            return lay

        def halves(right: Any, left: QHBoxLayout, title: str) -> QHBoxLayout:
            label = QLabel(title)
            label.setMinimumWidth(MID_LABEL)
            label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            left.insertWidget(0, label)
            both = QHBoxLayout()
            both.setSpacing(14)
            if isinstance(right, QHBoxLayout):
                both.addLayout(right, 10)
            else:
                both.addWidget(right, 10)
            both.addLayout(left, 14)
            return both

        def page(*items: Any) -> QWidget:
            w = QWidget()
            lay = row(*items)
            lay.setContentsMargins(0, 0, 0, 0)
            w.setLayout(lay)
            return w

        self.how_stack = QStackedWidget()
        self.how_stack.addWidget(page(self.source_kind, (self.source_edit, 1), self.source_find))     # cash
        self.how_stack.addWidget(page((self.supplier_edit, 1), self.supplier_find))                   # credit
        self.how_stack.addWidget(page(self.registered_check, QLabel("مجمع أول المدة"), self.accum_edit))  # opening
        self.how_label = QLabel("دفعنا من *")
        self.how_label.setMinimumWidth(MID_LABEL)
        self.how_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        how_row = QHBoxLayout()
        how_row.setSpacing(14)
        how_row.addWidget(self.kind_combo, 10)
        how_left = QHBoxLayout()
        how_left.setSpacing(8)
        how_left.addWidget(self.how_label)
        how_left.addWidget(self.how_stack, 1)
        how_row.addLayout(how_left, 14)

        form.addRow("كود الأصل", row((self.code_edit, 2), "الحالة", self.status_label, "رقم القيد",
                                     (self.entry_edit, 2)))
        form.addRow("اسم الأصل *", halves(row((self.name_edit, 1)), row((self.category_edit, 1), self.category_find),
                                         "الفئة *"))
        form.addRow("طريقة الإضافة *", how_row)
        form.addRow("تاريخ الشراء *", halves(row((self.purchase_date, 1), "بداية الإهلاك *", (self.start_date, 1)),
                                            row((self.cost_edit, 1), self.vat_check), "التكلفة *"))
        form.addRow("قيمة الخردة", halves(row((self.salvage_edit, 1), "العمر (سنين) *", self.life_edit),
                                         row((self.method_combo, 1), self.rate_label, self.rate_edit),
                                         "طريقة الإهلاك"))
        form.addRow(row((self.category_note, 1), (self.life_note, 1), (self.year_note, 1)))

    def _lookup_button(self, slot, tip: str) -> QPushButton:
        button = QPushButton("🔍")
        button.setFixedSize(34, ROW_HEIGHT)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(LOOKUP_STYLE)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def _build_admin(self) -> QWidget:
        """تبويب «بيانات إضافية»: البيانات الإدارية (بتتعدّل بعد الترحيل بصلاحية)."""
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(10, 10, 10, 8)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(ROW_GAP)
        self.custodian_edit = LookupEdit("اختياري — من الموظفين")
        self.custodian_find = self._lookup_button(self._find_custodian, "اختار الموظف المسؤول عن الأصل")
        self.location_edit = QLineEdit()
        self.location_edit.setMaxLength(150)
        self.location_edit.setPlaceholderText("اختياري — مثلاً: المقر — المكتب الفني")
        self.serial_edit = QLineEdit()
        self.serial_edit.setMaxLength(60)
        self.serial_edit.setPlaceholderText("اختياري — الرقم المسلسل / رقم اللوحة")
        self.invoice_edit = QLineEdit()
        self.invoice_edit.setMaxLength(40)
        self.invoice_edit.setPlaceholderText("اختياري")
        self.notes_edit = QLineEdit()
        self.notes_edit.setMaxLength(500)
        self.notes_edit.setPlaceholderText("اختياري")
        self.frozen_check = QCheckBox("إيقاف الإهلاك مؤقتاً")
        self.frozen_check.setToolTip("الأصل مش شغال (عطلان / متخزّن) — قيود الإهلاك الشهرية بتقف لحد ما تشيل العلامة")
        for w in (self.custodian_edit, self.location_edit, self.serial_edit, self.invoice_edit, self.notes_edit):
            w.setMinimumHeight(ROW_HEIGHT)
        cust = QHBoxLayout()
        cust.setSpacing(6)
        cust.addWidget(self.custodian_edit, 1)
        cust.addWidget(self.custodian_find)
        grid.addWidget(QLabel("المسؤول عنه (العهدة)"), 0, 0)
        grid.addLayout(cust, 0, 1)
        grid.addWidget(QLabel("المكان"), 0, 2)
        grid.addWidget(self.location_edit, 0, 3)
        grid.addWidget(QLabel("الرقم المسلسل / اللوحة"), 1, 0)
        grid.addWidget(self.serial_edit, 1, 1)
        grid.addWidget(QLabel("رقم فاتورة الشراء"), 1, 2)
        grid.addWidget(self.invoice_edit, 1, 3)
        grid.addWidget(QLabel("ملاحظات"), 2, 0)
        grid.addWidget(self.notes_edit, 2, 1, 1, 3)
        grid.addWidget(self.frozen_check, 3, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        grid.setRowStretch(4, 1)
        return box

    def _build_schedule(self) -> QWidget:
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(8, 8, 8, 6)
        col.setSpacing(6)
        self.sched_table = QTableWidget(0, len(SCHED_HEADERS))
        self.sched_table.setHorizontalHeaderLabels(SCHED_HEADERS)
        self.sched_table.verticalHeader().setVisible(False)
        self.sched_table.verticalHeader().setDefaultSectionSize(26)
        self.sched_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.sched_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.sched_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.sched_table.setMinimumHeight(130)
        col.addWidget(self.sched_table, 1)
        self.sched_label = QLabel("")
        self.sched_label.setWordWrap(True)
        self.sched_label.setStyleSheet(f"color:{MUTED}; font-weight:700;")
        col.addWidget(self.sched_label)
        return box

    def _build_entry(self) -> QGroupBox:
        self.entry_box = QGroupBox("القيد اللي هيتعمل لما يترحّل")
        col = QVBoxLayout(self.entry_box)
        col.setContentsMargins(10, 18, 10, 8)
        col.setSpacing(6)
        self.entry_table = QTableWidget(0, 3)
        self.entry_table.setHorizontalHeaderLabels(["الحساب", "مدين", "دائن"])
        self.entry_table.verticalHeader().setVisible(False)
        self.entry_table.verticalHeader().setDefaultSectionSize(24)
        self.entry_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.entry_table.setSelectionMode(QAbstractItemView.NoSelection)
        header = self.entry_table.horizontalHeader()
        header.setSectionResizeMode(E_ACCOUNT, QHeaderView.Stretch)
        for c in (E_DEBIT, E_CREDIT):
            self.entry_table.setColumnWidth(c, 130)
        self.entry_table.setMinimumHeight(100)
        col.addWidget(self.entry_table)
        self.entry_label = QLabel("")
        self.entry_label.setWordWrap(True)
        col.addWidget(self.entry_label)
        return self.entry_box

    def _build_disposal(self) -> QGroupBox:
        """تبويب «🏷️ البيع / الاستبعاد»: مستند الأصل (لو فيه) + أرقامه — الإهلاك لحد البيع والدفترية والسعر والنتيجة."""
        box = QGroupBox("بيع / استبعاد الأصل")
        col = QVBoxLayout(box)
        col.setContentsMargins(10, 18, 10, 8)
        col.setSpacing(6)
        self.disposal_table = QTableWidget(0, 2)
        self.disposal_table.setHorizontalHeaderLabels(["البيان", "القيمة"])
        self.disposal_table.verticalHeader().setVisible(False)
        self.disposal_table.verticalHeader().setDefaultSectionSize(24)
        self.disposal_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.disposal_table.setSelectionMode(QAbstractItemView.NoSelection)
        header = self.disposal_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        self.disposal_table.setMinimumHeight(100)
        col.addWidget(self.disposal_table, 1)
        self.disposal_label = QLabel("")
        self.disposal_label.setWordWrap(True)
        self.disposal_label.setStyleSheet(f"color:{MUTED}; font-weight:700;")
        col.addWidget(self.disposal_label)
        return box

    def _refresh_disposal(self) -> None:
        """شريط «مباع» + تبويب «🏷️ البيع / الاستبعاد» للأصل المفتوح."""
        rec = self.current_record or {}
        info = None
        if self.mode not in EDITING and self.current_id is not None and rec.get("status") == "posted":
            try:
                info = self.service.disposal_info(int(self.current_id))
            except Exception:  # noqa: BLE001 - للعرض بس
                info = None
        self.tabs.setTabText(self.disposal_index, DISPOSAL_TAB + (" ✔" if info and info["status"] == "posted"
                                                                  else " 📝" if info else ""))
        if info is None:
            self.sold_label.hide()
            self.disposal_table.setRowCount(0)
            self.disposal_label.setText("الأصل في الخدمة — لسه مااتباعش ولا اتستبعد. البيع / الاستبعاد من شاشة "
                                        "«🏷️ بيع / استبعاد الأصول» (تحت «📉 الإهلاك»)." if rec.get("status") == "posted"
                                        else "البيع / الاستبعاد للأصل المرحّل بس.")
            return
        scrap = info["kind"] == "scrap"
        posted = info["status"] == "posted"
        word = "اتستبعد" if scrap else "مباع"
        if posted:
            self.sold_label.setText(f"{'🗑' if scrap else '🏷️'} {word} — {info['doc_no']} بتاريخ "
                                    f"{info['disposal_date']:%d/%m/%Y} · الأصل خرج من الخدمة ومن «📉 الإهلاك»")
            self.sold_label.setStyleSheet(SCRAP_STYLE if scrap else SOLD_STYLE)
        else:
            self.sold_label.setText(f"📝 الأصل في مسودة {'استبعاد' if scrap else 'بيع'} {info['doc_no']} بتاريخ "
                                    f"{info['disposal_date']:%d/%m/%Y} — لسه مااترحّلتش")
            self.sold_label.setStyleSheet(WARN_STYLE)
        self.sold_label.show()
        party = (info.get("customer_name") or info.get("treasury_name")
                 or (f"{info.get('bank_name')} — {info.get('bank_code')}" if info.get("bank_name") else "")
                 or info.get("reason") or "")
        months = ""
        if info["depr_months"]:
            months = (f" ({info['depr_months']} شهر: {info['depr_from']:%m/%Y}"
                      + (f" ← {info['depr_to']:%m/%Y}" if info["depr_to"] != info["depr_from"] else "") + ")")
        gl = Decimal(info["gain_loss"] or 0)
        rows = [("المستند", f"{info['doc_no']} — {'مرحّل ✔' if posted else 'مسودة'}"),
                ("النوع", DISPOSAL_KINDS.get(info["kind"], "")), ("التاريخ", f"{info['disposal_date']:%d/%m/%Y}"),
                ("السبب" if scrap else ("العميل" if info["kind"] == "credit" else "الخزنة / البنك"), party),
                ("التكلفة", money(info["cost"])), ("المجمع لحد آخر ترحيل", money(info["accum_before"])),
                ("إهلاك لحد البيع", money(info["depr_amount"]) + months),
                ("المجمع عند البيع", money(info["accum_total"])), ("القيمة الدفترية", money(info["book_value"]))]
        if not scrap:
            rows += [("سعر البيع", money(info["price"])), ("ض.ق.م", money(info["vat_amount"]))]
        rows.append(("مكسب" if gl > 0 else "خسارة" if gl < 0 else "مكسب / خسارة", money(abs(gl))))
        if posted and info.get("posted_by_name"):
            rows.append(("اترحّل بواسطة", f"{info['posted_by_name']} — {info['posted_at'].astimezone():%d/%m/%Y %H:%M}"))
        self.disposal_table.setRowCount(len(rows))
        for r, (key, value) in enumerate(rows):
            k = QTableWidgetItem(key)
            k.setForeground(QColor(MUTED))
            v = QTableWidgetItem(value)
            if key in ("خسارة",):
                v.setForeground(QColor(BAD))
            elif key == "مكسب":
                v.setForeground(QColor(OK_COLOR))
            self.disposal_table.setItem(r, 0, k)
            self.disposal_table.setItem(r, 1, v)
        self.disposal_label.setText("إلغاء ترحيل البيع (من شاشة «🏷️ بيع / استبعاد الأصول») بيرجّع الأصل «في الخدمة» "
                                    "ويمسح قيده وسطور إهلاك البيع." if posted
                                    else "رحّل المستند من شاشة «🏷️ بيع / استبعاد الأصول».")

    def _build_kpis(self) -> QWidget:
        """الكروت الأربعة فوق بعض في عمود يمين التبويبات."""
        bar = QWidget()
        bar.setFixedWidth(300)
        col = QVBoxLayout(bar)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.kpi_values: dict[str, QLabel] = {}
        self.kpi_captions: dict[str, QLabel] = {}
        self.kpi_notes: dict[str, QLabel] = {}
        cards = (("cost", "التكلفة", BLUE), ("monthly", "القسط الشهري (أول شهر)", "#7C3AED"),
                 ("accum", "مجمع الإهلاك", BAD), ("book", "القيمة الدفترية", OK_COLOR))
        for key, title, color in cards:
            card = QFrame()
            card.setObjectName("kpi")
            card.setStyleSheet(KPI_STYLE.format(color=color))
            inner = QVBoxLayout(card)
            inner.setContentsMargins(10, 6, 10, 6)
            inner.setSpacing(1)
            caption = QLabel(title)
            caption.setStyleSheet(f"color:{MUTED}; font-weight:800; border:none;")
            value = QLabel("—")
            value.setStyleSheet(VALUE_STYLE)
            note = QLabel("")
            note.setStyleSheet(f"color:{BLUE}; font-weight:700; font-size:11px; border:none;")
            note.hide()
            for w in (caption, value, note):
                inner.addWidget(w)
                w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            col.addWidget(card)
            self.kpi_values[key] = value
            self.kpi_captions[key] = caption
            self.kpi_notes[key] = note
        col.addStretch(1)
        return bar

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        """الفورم بعرض الشاشة ← التنبيه ← الكروت يمين والتبويبات جنبها. القايمة مستخبية (البحث بزرار)."""
        list_box.setParent(self)                                    # الـ Base محتاجها — مابتبانش
        list_box.hide()
        holder = QWidget()
        right = _ColumnLayout(holder)
        right.setContentsMargins(0, 0, 4, 0)
        right.setSpacing(10)
        right.addWidget(form_box)
        # شريط «مباع / اتستبعد» (0064): الأصل في مستند بيع / استبعاد.
        self.sold_label = QLabel("")
        self.sold_label.setWordWrap(True)
        self.sold_label.hide()
        right.addWidget(self.sold_label)
        self.alert_label = QLabel("")
        self.alert_label.setWordWrap(True)
        self.alert_label.setStyleSheet(WARN_STYLE)
        self.alert_label.hide()
        right.addWidget(self.alert_label)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_admin(), "📋 بيانات إضافية")
        self.tabs.addTab(self._build_schedule(), "📉 جدول الإهلاك")
        self.tabs.addTab(self._build_entry(), "📒 القيد")
        # «📎 المرفقات» (المرحلة 10ب «هـ» — النموذج 7): الملف جوه القاعدة · مجمّعة حسب التصنيف.
        self.attachments = AssetAttachmentsPanel(FixedAssetAttachmentService(self.service.db), self)
        self.attachments.count_changed.connect(self._on_attachments_count)
        self.attachments_index = self.tabs.addTab(self.attachments, TAB_TEXT)
        self.disposal_index = self.tabs.addTab(self._build_disposal(), DISPOSAL_TAB)
        bottom = QWidget()
        lower = QHBoxLayout(bottom)
        lower.setContentsMargins(0, 0, 0, 0)
        lower.setSpacing(10)
        lower.addWidget(self._build_kpis())                         # RTL: أول عنصر = يمين
        lower.addWidget(self.tabs, 1)
        right.addWidget(bottom, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background:transparent; }")
        holder.setObjectName("assetHolder")
        holder.setStyleSheet("QWidget#assetHolder { background:transparent; }")
        scroll.setWidget(holder)
        scroll.viewport().setAutoFillBackground(False)
        self.form_scroll = scroll
        content.addWidget(scroll, 1)
        self._load_choices()

    def _on_attachments_count(self, count: int) -> None:
        self.tabs.setTabText(self.attachments_index, f"{TAB_TEXT} ({count})" if count else TAB_TEXT)

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.find_button = self._button("🔍 بحث", "new", self.open_lookup)
        self.find_button.setToolTip("كل الأصول في نافذة — اختار صف ودوس «اختيار» عشان ينزل في الشاشة (F1)")
        layout.insertWidget(0, self.find_button)
        self.categories_button = self._button("📂 الفئات", "rate", self.open_categories)
        self.categories_button.setToolTip("فئات الأصول: إضافة / تعديل / إيقاف — كل فئة بحساب أصل ومجمع إهلاك "
                                          "(موجودين أو يتعملوا جداد) ومصروف إهلاك")
        layout.insertWidget(1, self.categories_button)
        self.post_button = self._button("ترحيل ✔", "primary", self.post_asset)
        self.post_button.setToolTip("بيعمل قيد الإضافة ويرحّله وبياخد رقمه — وانت بتعدّل = حفظ + ترحيل")
        self.unpost_button = self._button("إلغاء الترحيل", "lock", self.unpost_asset)
        self.unpost_button.setToolTip("قيد الإضافة بيتمسح والأصل بيرجع مسودة برقمه ويتعدّل")
        self.post_button.setVisible(self.has_action("post"))
        self.unpost_button.setVisible(self.has_action("unpost"))
        index = layout.indexOf(self.save_button)
        layout.insertWidget(index + 1, self.post_button)
        layout.insertWidget(index + 2, self.unpost_button)

    # ---- الاختيارات -----------------------------------------------------------
    @staticmethod
    def _no_choices() -> dict[str, Any]:
        return {"categories": [], "treasuries": [], "banks": [], "employees": [], "vat": None,
                "first_year_start": None}

    def _load_choices(self) -> None:
        try:
            self._choices = self.service.choices()
        except Exception:  # noqa: BLE001 - الرسالة بتطلع مع تحميل الأصل
            self._choices = self._no_choices()
        vat = self._choices.get("vat")
        if hasattr(self, "vat_check"):
            self.vat_check.setText(f"عليه ض.ق.م {rate_text(vat['rate'])}%" if vat else "عليه ض.ق.م")

    def open_categories(self) -> None:
        """«📂 الفئات»: النافذة بتاخد نفس اتصال الشاشة · بعد أي حفظ قايمة الفئات في الشاشة بتتحدّث."""
        from app.services.asset_category_service import AssetCategoryService
        from app.ui.screens.asset_categories_dialog import AssetCategoriesDialog

        dialog = AssetCategoriesDialog(AssetCategoryService(self.service.db), parent=self)
        dialog.changed.connect(self._categories_changed)
        self._categories_dialog = dialog                             # للاختبارات
        dialog.exec()

    def _categories_changed(self) -> None:
        """الفئات اتغيّرت: القايمة تتحدّث والفئة المختارة تفضل زي ما هي."""
        current = self.category_edit.currentData()
        old = self._category()
        self._load_choices()
        new = self._category()
        text = (new or old or {}).get("name_ar")
        self._filling = True
        try:
            self.category_edit.set_items(self._category_rows(), current, text)
        finally:
            self._filling = False
        self._show_category_note()

    def _category(self) -> dict[str, Any] | None:
        cid = self.category_edit.currentData() if hasattr(self, "category_edit") else None
        return next((c for c in self._choices["categories"] if c["id"] == cid), None)

    def _category_rows(self) -> list[tuple[int, str, str]]:
        return [(c["id"], c["code"], c["name_ar"]) for c in self._choices["categories"] if c["is_active"]]

    def _source_rows(self, kind: str) -> list[tuple[int, str, str]]:
        if kind == "treasury":
            return [(t["id"], t["code"], f"{t['code']} — {t['name_ar']}")
                    for t in self._choices["treasuries"] if t["is_active"]]
        return [(b["id"], b["code"], f"{b['bank_name']} — {b['code']}" +
                 (f" ({b['account_number']})" if b.get("account_number") else ""))
                for b in self._choices["banks"] if b["is_active"]]

    def _employee_rows(self) -> list[tuple[int, str, str]]:
        return [(e["id"], e["code"], e["name_ar"]) for e in self._choices["employees"] if e["is_active"]]

    def _kind(self) -> str:
        return self.kind_combo.currentData() or "cash"

    def _set_lookups(self, record: dict | None = None) -> None:
        rec = record or {}
        self._filling = True
        try:
            self.category_edit.set_items(self._category_rows(), rec.get("category_id"), rec.get("category_name"))
            kind = rec.get("acquisition_kind") or "cash"
            self.kind_combo.setCurrentIndex(max(0, list(KIND_NAMES).index(kind)))
            self.how_stack.setCurrentIndex(list(KIND_NAMES).index(kind))
            source_kind = rec.get("source_kind") or "treasury"
            self.source_kind.setCurrentIndex(0 if source_kind == "treasury" else 1)
            self._fill_source(source_kind, rec)
            self.supplier_edit.set_party(rec.get("supplier_id"))
            self.custodian_edit.set_items(self._employee_rows(), rec.get("custodian_employee_id"),
                                          rec.get("custodian_name"))
            method = rec.get("method") or "straight"
            self.method_combo.setCurrentIndex(max(0, list(METHOD_NAMES).index(method)))
        finally:
            self._filling = False
        self._sync_kind()
        self._sync_method()

    def _fill_source(self, kind: str, rec: dict | None = None) -> None:
        rec = rec or {}
        if kind == "treasury":
            value, text, placeholder = (rec.get("treasury_id"), f"{rec.get('treasury_code', '')} — "
                                        f"{rec.get('treasury_name', '')}", "اختار الخزنة… *")
        else:
            value, text, placeholder = (rec.get("bank_account_id"), f"{rec.get('bank_name', '')} — "
                                        f"{rec.get('bank_code', '')}", "اختار الحساب البنكي… *")
        self.source_edit.set_items(self._source_rows(kind), value, text, placeholder=placeholder)

    # ---- أيقونات البحث 🔍 -------------------------------------------------------
    def _pick_from(self, title: str, columns: list[tuple[str, str]], rows: list[dict]) -> Any:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog(title, columns, rows, parent=self)
        if not dialog.exec():
            return None
        return dialog.selected_id

    def _can_pick(self, admin: bool = False) -> bool:
        return self.mode in EDITING and (admin or not self._admin_edit)

    def _find_category(self) -> None:
        if not self._can_pick():
            return
        rows = [{"id": c["id"], "code": c["code"], "name_ar": c["name_ar"],
                 "asset": f"{c['asset_account_code']} {c['asset_account_name']}",
                 "accum": f"{c['accum_account_code']} {c['accum_account_name']}",
                 "life": f"{_plain_number(c['default_life_years'])} سنين"}
                for c in self._choices["categories"] if c["is_active"]]
        picked = self._pick_from("فئات الأصول", [("code", "الكود"), ("name_ar", "الفئة"), ("asset", "حساب الأصل"),
                                                 ("accum", "مجمع الإهلاك"), ("life", "العمر الافتراضي")], rows)
        if picked is not None:
            self.category_edit.set_value(picked)

    def _find_source(self) -> None:
        if not self._can_pick():
            return
        rows = [{"id": f"treasury:{t['id']}", "kind": "💵 خزنة", "code": t["code"], "name": t["name_ar"]}
                for t in self._choices["treasuries"] if t["is_active"]]
        rows += [{"id": f"bank:{b['id']}", "kind": "🏦 بنك", "code": b["code"],
                  "name": f"{b['bank_name']}" + (f" ({b['account_number']})" if b.get("account_number") else "")}
                 for b in self._choices["banks"] if b["is_active"]]
        picked = self._pick_from("الخزن والبنوك (بالعملة الأساسية)", [("kind", "النوع"), ("code", "الكود"),
                                                                     ("name", "الاسم")], rows)
        if picked is None:
            return
        kind, _sep, raw = str(picked).partition(":")
        self._filling = True
        try:
            self.source_kind.setCurrentIndex(0 if kind == "treasury" else 1)
            self._fill_source(kind)
        finally:
            self._filling = False
        self.source_edit.set_value(int(raw))

    def _find_custodian(self) -> None:
        if not self._can_pick(admin=True):
            return
        rows = [{"id": e["id"], "code": e["code"], "name_ar": e["name_ar"], "job": e.get("job_title") or ""}
                for e in self._choices["employees"] if e["is_active"]]
        picked = self._pick_from("الموظفين", [("code", "الكود"), ("name_ar", "الموظف"), ("job", "الوظيفة")], rows)
        if picked is not None:
            self.custodian_edit.set_value(picked)

    # ---- التغييرات ----------------------------------------------------------
    def _on_category(self, *_args: Any) -> None:
        cat = self._category()
        if cat and not self._filling and self.mode in EDITING and not self._admin_edit:
            if not self.life_edit.text().strip():                   # العمر الافتراضي للفئة
                self.life_edit.setText(_plain_number(cat["default_life_years"]))
            if cat.get("default_method") and self.method_combo.currentData() != cat["default_method"] \
                    and self.mode == "new":
                self.method_combo.setCurrentIndex(list(METHOD_NAMES).index(cat["default_method"]))
        self._show_category_note()
        self._changed()

    def _show_category_note(self) -> None:
        cat = self._category()
        self.category_note.setText(
            f"الحساب: {cat['asset_account_code']} · المجمع: {cat['accum_account_code']} · المصروف: "
            f"{cat['expense_account_code']}" if cat else "")

    def _on_kind(self, *_args: Any) -> None:
        self._sync_kind()
        if not self._filling and self.mode in EDITING and self._kind() == "opening":
            first = self._choices.get("first_year_start")
            if first and _pydate(self.purchase_date.date()) >= first:     # القديم لازم قبل أول سنة
                day = dt.date(first.year - 1, 1, 1)
                self.purchase_date.setDate(_qdate(day))
                self.start_date.setDate(_qdate(day))
            self._accum_touched = False
        self._changed()

    def _sync_kind(self) -> None:
        kind = self._kind()
        self.how_stack.setCurrentIndex(list(KIND_NAMES).index(kind))
        self.how_label.setText({"cash": "دفعنا من *", "credit": "المورد *", "opening": "الأصل القديم"}[kind])
        self.vat_check.setEnabled(self.mode in EDITING and not self._admin_edit and kind != "opening")
        if kind == "opening" and not self._filling:
            self.vat_check.setChecked(False)

    def _on_source_kind(self, *_args: Any) -> None:
        if self._filling:
            return
        kind = self.source_kind.currentData()
        rows = self._source_rows(kind)
        self._fill_source(kind)
        if self.mode in EDITING and rows:
            self.source_edit.set_value(rows[0][0])
        self._changed()

    def _on_purchase_date(self, *_args: Any) -> None:
        if not self._filling and self.mode in EDITING and _pydate(self.start_date.date()) < _pydate(
                self.purchase_date.date()):
            self.start_date.setDate(self.purchase_date.date())      # بداية الإهلاك مش قبل الشراء
        self._changed()

    def _on_life(self, *_args: Any) -> None:
        life = _num(self.life_edit.text())
        if life and life > 0:
            self.life_note.setText(f"= {_plain_number((Decimal('100') / life).quantize(Decimal('0.01')))}% في السنة · "
                                   f"{months_of(life)} شهر")
        else:
            self.life_note.setText("")
        self._changed()

    def _on_method(self, *_args: Any) -> None:
        self._sync_method()
        if (not self._filling and self.mode in EDITING and self.method_combo.currentData() == "declining"
                and not self.rate_edit.text().strip()):
            life = _num(self.life_edit.text())
            if life and life > 0:
                self.rate_edit.setText(_plain_number(default_declining_rate(life)))
        self._changed()

    def _sync_method(self) -> None:
        declining = self.method_combo.currentData() == "declining"
        self.rate_label.setVisible(declining)
        self.rate_edit.setVisible(declining)

    def _on_accum_edited(self, *_args: Any) -> None:
        self._accum_touched = True
        self._changed()

    def _changed(self, *_args: Any) -> None:
        if not self._filling:
            self._timer.start()

    # ---- البيانات ----------------------------------------------------------
    def _data(self) -> dict[str, Any]:
        kind = self._kind()
        source_kind = self.source_kind.currentData()
        source = self.source_edit.currentData()
        has_vat = self.vat_check.isChecked() and kind != "opening"
        method = self.method_combo.currentData()
        return {"name_ar": self.name_edit.text(), "category_id": self.category_edit.currentData(),
                "acquisition_kind": kind, "purchase_date": _pydate(self.purchase_date.date()),
                "depreciation_start": _pydate(self.start_date.date()), "cost": self.cost_edit.text(),
                "salvage_value": self.salvage_edit.text(), "life_years": self.life_edit.text(),
                "method": method, "declining_rate": self.rate_edit.text() if method == "declining" else None,
                "opening_registered": kind == "opening" and self.registered_check.isChecked(),
                "opening_accum": (self.accum_edit.text() if kind == "opening" and self._accum_touched else None),
                "source_kind": source_kind if kind == "cash" else None,
                "treasury_id": source if kind == "cash" and source_kind == "treasury" else None,
                "bank_account_id": source if kind == "cash" and source_kind == "bank" else None,
                "supplier_id": self.supplier_edit.currentData() if kind == "credit" else None,
                "has_vat": has_vat, "tax_code_id": self._tax_code_id if has_vat else None,
                "custodian_employee_id": self.custodian_edit.currentData(), "location": self.location_edit.text(),
                "serial_no": self.serial_edit.text(), "invoice_ref": self.invoice_edit.text(),
                "notes": self.notes_edit.text(), "depreciation_frozen": self.frozen_check.isChecked()}

    def _refresh_side(self) -> None:
        """الكروت + مجمع أول المدة المقترح + جدول الإهلاك + القيد + التنبيهات."""
        if not self.can_view_now():
            self._clear_side()
            self.alert_label.hide()
            return
        self._timer.stop()
        rec = self.current_record or {}
        editing = self.mode in EDITING
        self._refresh_disposal()
        if not editing and not rec:
            self._clear_side()
            return
        data = self._data()
        posted = not editing and rec.get("status") == "posted"
        if posted:
            data["opening_accum"] = rec.get("opening_accum")
        elif editing and data["acquisition_kind"] == "opening" and not self._accum_touched:
            try:
                suggested = self.service.suggested_opening_accum(data)
            except Exception:  # noqa: BLE001 - للعرض بس
                suggested = None
            if suggested is not None:
                self._filling = True
                self.accum_edit.setText(money(suggested))
                self._filling = False
                data["opening_accum"] = suggested
        elif not editing and data["acquisition_kind"] == "opening":
            data["opening_accum"] = rec.get("opening_accum")
        try:
            info = self.service.side_info(data, posted=posted, asset_id=self.current_id if posted else None)
        except Exception:  # noqa: BLE001 - الكروت للعرض بس
            info = None
        if info is None:
            self._clear_side(keep_entry=True)
        else:
            self.kpi_values["cost"].setText(ltr(money(info["cost"])) if info["cost"] else "—")
            self._kpi_note("cost", f"+ ض.ق.م {ltr(money(info['vat']))} = {ltr(money(info['total']))}"
                           if info["vat"] else "")
            self.kpi_values["monthly"].setText(ltr(money(info["monthly"])) if info["monthly"] else "—")
            method = METHOD_NAMES.get(data.get("method") or "straight", "")
            self._kpi_note("monthly", f"{method} · {info['months']} شهر" if info["months"] else "")
            self.kpi_values["accum"].setText(ltr(money(info["accumulated"])))
            self._kpi_note("accum", "مجمع أول المدة + قيود «📉 الإهلاك» المرحّلة" if posted else
                           "لسه ماتضافش — بيبدأ بعد الترحيل")
            self.kpi_values["book"].setText(ltr(money(info["book_value"])) if info["cost"] else "—")
            self._kpi_note("book", f"اتهلك {info['percent']}% · فاضل {info['months_left']} شهر" if info["cost"] else "")
            self._fill_schedule(info["rows"], data, posted)
        self._refresh_alerts(data, editing)
        self._refresh_entry(data, posted)

    def _fill_months(self, rows: list[dict[str, Any]], data: dict[str, Any]) -> bool:
        """الأصل المرحّل: صف لكل شهر + حالته في «📉 الإهلاك» (✔ رقم القيد · 📝 مسودة · ⏸ اتخطّى · ⏳ مستحق)."""
        try:
            months = self.service.depreciation_progress(int(self.current_id), rows,
                                                        frozen=bool(data.get("depreciation_frozen")))
        except Exception:  # noqa: BLE001 - للعرض بس ← الجدول بالسنة
            return False
        self.sched_table.setColumnCount(len(MONTH_HEADERS))
        self.sched_table.setHorizontalHeaderLabels(MONTH_HEADERS)
        self.sched_table.setRowCount(len(months))
        current = None
        for r, m in enumerate(months):
            text, color, bg = PROGRESS[m["state"]]
            label = f"لحد {m['period']:%m/%Y}" if m["state"] == "opening" else f"{m['period']:%m/%Y}"
            cells = [label, str(m["no"] or "—"), money(m["amount"]) if m["amount"] else "—",
                     money(m["accumulated"]) if m["accumulated"] is not None else "—",
                     money(m["book_value"]) if m["book_value"] is not None else "—",
                     text.format(doc=m["doc_no"] or "")]
            for c, value in enumerate(cells):
                item = QTableWidgetItem(value)
                if 1 <= c <= 4:
                    item.setTextAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
                if c == 5:
                    item.setForeground(QColor(color))
                if bg:
                    item.setBackground(QColor(bg))
                self.sched_table.setItem(r, c, item)
            if current is None and m["state"] in ("due", "future"):
                current = r
        if current is not None:
            self.sched_table.scrollToItem(self.sched_table.item(max(0, current - 2), 0))
        done = sum(1 for m in months if m["state"] == "posted")
        self.sched_label.setText(f"✔ اترحّل {done} شهر من «📉 الإهلاك» · الشهر = الشهر اللي اتهلك فيه فعلاً "
                                 "(المتأخر والموقوف بيزحّلوا الجدول ومفيش شهر بيضيع)")
        return True

    def _fill_schedule(self, rows: list[dict[str, Any]], data: dict[str, Any], posted: bool = False) -> None:
        if posted and rows and self.current_id and self._fill_months(rows, data):
            return
        if self.sched_table.columnCount() != len(SCHED_HEADERS):
            self.sched_table.setColumnCount(len(SCHED_HEADERS))
            self.sched_table.setHorizontalHeaderLabels(SCHED_HEADERS)
        years = yearly_schedule(rows)
        self.sched_table.setRowCount(len(years))
        this_year = dt.date.today().year
        for r, y in enumerate(years):
            label = (f"قبل البرنامج (لحد {y['until']:%m/%Y})" if y["opening"] else str(y["year"]))
            cells = [label, str(y["months"]), money(y["amount"]), money(y["accumulated"]), money(y["book_value"])]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c >= 1:
                    item.setTextAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
                if y.get("year") == this_year:
                    item.setBackground(QColor("#FFFBEB"))
                if y["opening"]:
                    item.setForeground(QColor(MUTED))
                self.sched_table.setItem(r, c, item)
        if not rows:
            self.sched_label.setText("اكتب التكلفة والعمر وبداية الإهلاك عشان يظهر جدول الإهلاك.")
            return
        first = next((r for r in rows if not r["opening"]), None)
        cat = self._category()
        where = (f"مدين {cat['expense_account_code']} {cat['expense_account_name']} / دائن "
                 f"{cat['accum_account_code']}") if cat else "مدين مصروف الإهلاك / دائن المجمع"
        self.sched_label.setText(
            (f"أول قسط {first['period']:%m/%Y}: {ltr(money(first['amount']))} · " if first else "") +
            f"آخر شهر بياخد فرق القروش ويوصل للخردة · القيد الشهري (شاشة «📉 الإهلاك» بعد الترحيل): {where}")

    def _refresh_alerts(self, data: dict[str, Any], editing: bool) -> None:
        """تنبيهات وانت بتعدّل: الرصيد مش مكفي (النقدي) · مسلسل متكرر · مقارنة «المتسجّل» برصيد الحساب."""
        lines: list[str] = []
        blocked = False
        if editing and not self._admin_edit and self.same_viewer():
            try:
                state = self.service.funds_state(data)
                lines += self.service.warnings(data, asset_id=self.current_id)
            except Exception:  # noqa: BLE001 - الحفظ هيطلّع الغلط بالعربي
                state = None
            if state is not None:
                blocked = state["blocked"]
                lines.insert(0, ("✖ " if blocked else "⚠️ ") + state["message"] +
                             (" — الترحيل ممنوع (محتاج صلاحية «من غير رصيد»)." if blocked
                              else " — معاك صلاحية «من غير رصيد» فهتتسأل وقت الترحيل."))
        if not lines:
            self.alert_label.hide()
            return
        self.alert_label.setText("\n".join(f"• {t}" if not t.startswith(("✖", "⚠")) else t for t in lines))
        self.alert_label.setStyleSheet(BLOCK_STYLE if blocked else WARN_STYLE)
        self.alert_label.show()

    def _preview(self, data: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
        try:
            return self.service.preview(data), ""
        except BusinessError as exc:
            return [], str(exc)
        except Exception:  # noqa: BLE001
            return [], "مش قادر أجهّز القيد دلوقتي."

    def _kpi_note(self, key: str, text: str) -> None:
        self.kpi_notes[key].setText(text)
        self.kpi_notes[key].setVisible(bool(text))

    def _clear_side(self, keep_entry: bool = False) -> None:
        for key in ("cost", "monthly", "accum", "book"):
            self.kpi_values[key].setText("—")
            self._kpi_note(key, "")
        self.alert_label.hide()
        self.sched_table.setRowCount(0)
        self.sched_label.setText("")
        if not keep_entry:
            self.entry_table.setRowCount(0)
            self.entry_label.setText("")
            self.entry_label.setStyleSheet("")
            self.entry_box.setTitle("القيد اللي هيتعمل لما يترحّل")

    def _refresh_entry(self, data: dict[str, Any], posted: bool) -> None:
        rows: list[dict[str, Any]] = []
        error = ""
        registered = data["acquisition_kind"] == "opening" and data["opening_registered"]
        if posted:
            self.entry_box.setTitle("قيد الإضافة المرحّل")
            entry = self.service.entry_for(int(self.current_id)) if self.current_id is not None else None
            for line in (entry or {}).get("lines") or []:
                rows.append({"account": f"{line['account_code']} {line['account_name']}", "debit": line["debit"],
                             "credit": line["credit"]})
        else:
            self.entry_box.setTitle("القيد اللي هيتعمل لما يترحّل")
            preview, error = self._preview(data)
            for line in preview:
                rows.append({"account": f"{line['account_code']} {line['account_name']}", "debit": line["debit"],
                             "credit": line["credit"]})
        self.entry_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            self.entry_table.setItem(r, E_ACCOUNT, QTableWidgetItem(row["account"]))
            for c, key in ((E_DEBIT, "debit"), (E_CREDIT, "credit")):
                item = QTableWidgetItem(money(row[key]) if row[key] else "")
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
                self.entry_table.setItem(r, c, item)
        if error:
            self.entry_label.setText(f"✖ {error}")
            self._paint_entry(False)
        elif registered and not rows:
            cat = self._category()
            where = f" على {cat['asset_account_code']} و{cat['accum_account_code']}" if cat else ""
            self.entry_label.setText(f"📝 «متسجّل في الأرصدة الافتتاحية» — مفيش قيد إضافة: التكلفة والمجمع لازم "
                                     f"يكونوا داخلين في «الأرصدة الافتتاحية»{where}.")
            self.entry_label.setStyleSheet(WARN_STYLE)
        elif rows:
            d = sum((Decimal(r["debit"]) for r in rows), Decimal("0"))
            c = sum((Decimal(r["credit"]) for r in rows), Decimal("0"))
            prefix = f"{ltr((self.current_record or {}).get('entry_no') or '')} · " if posted else ""
            self.entry_label.setText(f"✔ {prefix}متوازن · مدين {ltr(money(d))} = دائن {ltr(money(c))}")
            self._paint_entry(d == c)
        else:
            self.entry_label.setText("")
            self.entry_label.setStyleSheet("")

    def _paint_entry(self, ok: bool) -> None:
        fg, bg, bd = (OK_COLOR, "#ECFDF3", "#B7E4C7") if ok else (BAD, "#FEE2E2", "#FECACA")
        self.entry_label.setStyleSheet(f"color:{fg}; background:{bg}; border:1px solid {bd}; border-radius:6px; "
                                       "padding:6px 10px; font-weight:900;")

    # ---- الأوضاع ----------------------------------------------------------
    def _financial_widgets(self) -> list[QWidget]:
        return [self.name_edit, self.category_edit, self.category_find, self.kind_combo, self.source_kind,
                self.source_edit, self.source_find, self.supplier_edit, self.supplier_find, self.registered_check,
                self.accum_edit, self.purchase_date, self.start_date, self.cost_edit, self.vat_check,
                self.salvage_edit, self.life_edit, self.method_combo, self.rate_edit]

    def _admin_widgets(self) -> list[QWidget]:
        return [self.custodian_edit, self.custodian_find, self.location_edit, self.serial_edit, self.invoice_edit,
                self.notes_edit, self.frozen_check]

    def editable_widgets(self) -> list[QWidget]:
        if self._admin_edit:
            return self._admin_widgets()
        return self._financial_widgets() + self._admin_widgets()

    def _is_draft_editable(self) -> bool:
        rec = self.current_record or {}
        return rec.get("status") == "draft" and rec.get("year_status") != "closed"

    def set_mode(self, mode: str) -> None:
        if mode not in EDITING:
            self._admin_edit = False
            for widget in self._financial_widgets():                 # كان مقفول وانت بتعدّل الإداري
                widget.setEnabled(False)
        super().set_mode(mode)
        editing = mode in EDITING
        if self._admin_edit:
            for widget in self._financial_widgets():
                widget.setEnabled(False)
        if not editing:
            rec = self.current_record or {}
            posted = rec.get("status") == "posted"
            self.edit_button.setEnabled(self.edit_button.isEnabled() and (
                self._is_draft_editable() or (posted and self.can("edit_posted"))))
            self.edit_button.setToolTip("الأصل مرحّل: تعديل البيانات الإدارية بس (المسؤول · المكان · المسلسل …)"
                                        if posted else "")
            self.delete_button.setEnabled(self.delete_button.isEnabled() and self._is_draft_editable()
                                          and not rec.get("entry_no"))
        self.save_button.setText("حفظ البيانات الإدارية" if self._admin_edit else "حفظ مسودة")
        self.find_button.setEnabled(not editing)
        self._sync_kind()
        self._sync_method()
        if hasattr(self, "entry_table"):
            self._changed()

    def update_extra_buttons(self) -> None:
        rec = self.current_record or {}
        editing = self.mode in EDITING
        year_open = rec.get("year_status") != "closed"
        self.post_button.setEnabled(self.can("post") and not self._admin_edit and (
            (editing and self.can("save")) or
            (not editing and self.current_id is not None and year_open and rec.get("status") == "draft")))
        self.unpost_button.setEnabled(self.can("unpost") and not editing and self.current_id is not None
                                      and year_open and rec.get("status") == "posted")

    def new_record(self) -> None:
        self._load_choices()
        super().new_record()
        if self.mode != "new":
            return
        today = dt.date.today()
        self.purchase_date.setDate(_qdate(today))
        self.start_date.setDate(_qdate(today))
        self.code_edit.setText(self._next_code())
        self.entry_edit.setText("بيتاخد مع الترحيل")
        self._show_status(None)
        self._tax_code_id = None
        self._accum_touched = False
        self._set_lookups()
        rows = self._source_rows("treasury")
        if rows:
            self.source_edit.set_value(rows[0][0])
        self._show_category_note()
        self.set_mode("new")
        self.name_edit.setFocus()

    def _next_code(self) -> str:
        try:
            return f"{self.service.next_code()} (بيتاخد مع الحفظ)"
        except Exception:  # noqa: BLE001
            return "بيتاخد مع الحفظ"

    def edit_record(self) -> None:
        """المسودة: كل حاجة · المرحّل: البيانات الإدارية بس بصلاحية «تعديل بعد الترحيل» (رد المستخدم)."""
        if self.current_id is None or not self.can("edit"):
            return
        self._load_choices()
        if not self.load(self.current_id):                          # آخر نسخة + آخر إصدار
            return
        rec = self.current_record or {}
        if rec.get("status") == "posted":
            if not self.can("edit_posted"):
                messages.warn(self, "تعديل", "الأصل ده مرحّل — تعديله محتاج صلاحية «تعديل بعد الترحيل» "
                                             "(البيانات الإدارية بس) أو «إلغاء الترحيل» للبيانات المالية.")
                return
            self._admin_edit = True
        elif rec.get("year_status") == "closed":
            messages.warn(self, "تعديل", f"السنة المالية {rec.get('year_code')} مقفولة — الأصل ده مايتعدّلش.")
            return
        self.set_mode("edit")
        if self._admin_edit:
            self.tabs.setCurrentIndex(0)
            self.custodian_edit.setFocus()

    # ---- الترحيل / إلغاء الترحيل --------------------------------------------------
    def _confirm_post(self, data: dict[str, Any]) -> bool:
        if not self.can_view_now():
            return False
        try:
            state = self.service.funds_state(data)
            warnings = self.service.warnings(data, asset_id=self.current_id)
        except Exception:  # noqa: BLE001 - الترحيل نفسه هيطلّع الغلط
            return True
        if state is not None:
            if state["blocked"]:
                messages.warn(self, "✖ الرصيد مش مكفي",
                              f"{state['message']}\n\nمالكش صلاحية «من غير رصيد» على الأصول — الترحيل ممنوع.")
                return False
            if not messages.ask_yes_no(self, "⚠️ الرصيد مش مكفي", f"{state['message']}\n\nتكمّل الترحيل؟"):
                return False
        if warnings and not messages.ask_yes_no(self, "⚠️ تنبيه", "\n".join(warnings) + "\n\nتكمّل الترحيل؟"):
            return False
        return True

    def post_asset(self) -> None:
        if not self.valid_document_dates():
            return
        if not self.post_button.isEnabled():
            return
        if self.mode in EDITING:
            try:
                payload = self.collect()
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر الترحيل", exc)
                return
            if not self._confirm_post(payload):
                return
            if not messages.ask_yes_no(self, "ترحيل", "هيتحفظ الأصل ويترحّل بقيد الإضافة — بعد الترحيل بياناته المالية "
                                                       "ماتتعدّلش غير بـ «إلغاء الترحيل». تكمّل؟"):
                return
            try:
                saved = self.service.save_draft(None if self.mode == "new" else int(self.current_id), payload,
                                                expected_version=self.current_version, post=True)
            except ConcurrentEditError as exc:
                self.on_conflict(exc)
                return
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر الترحيل", exc)
                return
            self.current_id = saved
            self.mode = "view"
        else:
            rec = self.current_record or {}
            if not self._confirm_post(self.service.record_data(rec)):
                return
            if not messages.ask_yes_no(self, "ترحيل", f"ترحيل الأصل {rec.get('code')} «{rec.get('name_ar')}»؟"):
                return
            try:
                self.service.post(int(self.current_id), expected_version=self.current_version)
            except Exception as exc:  # noqa: BLE001
                self.report_error("تعذّر الترحيل", exc)
                return
        self._after_action()
        rec = self.current_record or {}
        messages.info(self, "تم الترحيل", f"اترحّل الأصل {ltr(rec.get('code'))} برقم قيد {ltr(rec.get('entry_no'))}.")

    def unpost_asset(self) -> None:
        if not self.unpost_button.isEnabled() or self.current_id is None:
            return
        rec = self.current_record or {}
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"قيد إضافة الأصل {rec.get('code')} هيتمسح والأصل هيرجع مسودة (برقم قيده) وتقدر "
                                   "تعدّله. تكمّل؟"):
            return
        try:
            self.service.unpost(int(self.current_id), expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر إلغاء الترحيل", exc)
            return
        self._after_action()
        messages.info(self, "تم", f"الأصل {rec.get('code')} رجع مسودة — دوس «تعديل» عشان تعدّله.")

    def _after_action(self) -> None:
        self.refresh_list()
        if not self.load(self.current_id):
            self.show_empty()
        self.record_saved.emit(self.current_id)

    # ---- البحث (نافذة منبثقة) والتصدير ---------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        return []

    def open_lookup(self) -> None:
        if self.mode in EDITING:
            return
        try:
            dialog = FixedAssetSearchDialog(self.service, self._choices["categories"], self.format_cell, self)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر البحث", exc)
            return
        if dialog.exec() and dialog.selected_id is not None:
            self.load(dialog.selected_id)

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export"):
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self.TITLE}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            rows = self.service.list_assets(page_size=None)
            export_rows_to_excel(Path(path), self.TITLE, self.COLUMNS, rows, self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر {len(rows):,} أصل.")

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if key == "cost":
            return money(value)
        if key == "status":
            return "مرحّل" if value == "posted" else "مسودة"
        if key == "acquisition_kind":
            if value == "opening":
                return "قديم — متسجّل" if row.get("opening_registered") else "قديم — قيد افتتاحي"
            return {"cash": "شراء نقدي", "credit": "شراء آجل"}.get(value, value or "")
        if key in ("custodian_name", "category_name"):
            return value or ""
        return default_format(key, value, row)

    # ---- البيانات ----------------------------------------------------------
    def _show_status(self, record: dict | None) -> None:
        if not record:
            self.status_label.setText("جديد")
            self.status_label.setStyleSheet(BADGE.format(bg="#EFF6FF", fg="#1D4ED8", bd="#BFDBFE"))
            self.year_note.setText("")
            return
        text, bg, fg, bd = STATUS_BADGES[record["status"]]
        if record["status"] == "posted" and record.get("disposal_status") == "posted":
            scrap = record.get("disposal_kind") == "scrap"
            text = ("🗑 اتستبعد" if scrap else "🏷️ مباع") + f" — {record['disposal_no']}"
            bg, fg, bd = ("#F1F5F9", "#334155", "#CBD5E1") if scrap else ("#FDF2F8", "#9D174D", "#F9A8D4")
        elif record["status"] == "posted":
            text = "في الخدمة" + (" — الإهلاك موقوف" if record.get("depreciation_frozen") else "")
        self.status_label.setText(text)
        self.status_label.setStyleSheet(BADGE.format(bg=bg, fg=fg, bd=bd))
        note = ""
        if record.get("year_status") == "closed":
            note = f"🔒 السنة المالية {record['year_code']} مقفولة — بيانات الأصل المالية ماتتعدّلش."
        elif record["status"] == "posted" and record.get("posted_by_name"):
            when = record["posted_at"].astimezone().strftime("%d/%m/%Y %H:%M") if record.get("posted_at") else ""
            note = f"✔ اترحّل بواسطة {ltr(record['posted_by_name'])} — {ltr(when)}"
        self.year_note.setText(note)
        self.year_note.setStyleSheet(f"color:{'#5B21B6' if record.get('year_status') == 'closed' else MUTED}; "
                                     "font-weight:800;")

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_asset(int(record_id))

    def fill_form(self, record: dict) -> None:
        self._filling = True
        try:
            self.code_edit.setText(record.get("code") or "")
            self.entry_edit.setText(record.get("entry_no") or "بيتاخد مع الترحيل")
            self.name_edit.setText(record.get("name_ar") or "")
            self.purchase_date.setDate(_qdate(record["purchase_date"]))
            self.start_date.setDate(_qdate(record["depreciation_start"]))
            self.cost_edit.setText(money(record.get("cost")))
            self.vat_check.setChecked(record.get("tax_code_id") is not None)
            self.salvage_edit.setText(money(record.get("salvage_value")))
            self.life_edit.setText(_plain_number(record.get("life_years")))
            self.rate_edit.setText(_plain_number(record.get("declining_rate")))
            self.registered_check.setChecked(bool(record.get("opening_registered")))
            self.accum_edit.setText(money(record.get("opening_accum")))
            self.location_edit.setText(record.get("location") or "")
            self.serial_edit.setText(record.get("serial_no") or "")
            self.invoice_edit.setText(record.get("invoice_ref") or "")
            self.notes_edit.setText(record.get("notes") or "")
            self.frozen_check.setChecked(bool(record.get("depreciation_frozen")))
            self._show_status(record)
        finally:
            self._filling = False
        self._tax_code_id = record.get("tax_code_id")
        self._accum_touched = record.get("acquisition_kind") == "opening"   # المحفوظ بيفضل زي ما هو
        self._set_lookups(record)
        self._on_life()
        self._show_category_note()
        self._changed()
        if hasattr(self, "attachments"):
            self.attachments.set_asset(record)

    def clear_form(self) -> None:
        self._filling = True
        try:
            for edit in (self.code_edit, self.entry_edit, self.name_edit, self.cost_edit, self.salvage_edit,
                         self.life_edit, self.rate_edit, self.accum_edit, self.location_edit, self.serial_edit,
                         self.invoice_edit, self.notes_edit):
                edit.clear()
            for check in (self.vat_check, self.registered_check, self.frozen_check):
                check.setChecked(False)
            self.status_label.setText("")
            self.status_label.setStyleSheet("")
            self.year_note.setText("")
            self.life_note.setText("")
        finally:
            self._filling = False
        self._tax_code_id = None
        self._accum_touched = False
        self._set_lookups()
        self._show_category_note()
        if hasattr(self, "entry_table"):
            self._clear_side()
        if hasattr(self, "attachments"):
            self.attachments.set_asset(None)

    def collect(self) -> dict:
        return self._data()

    def save_record(self, payload: dict, record_id: Any) -> Any:
        if self._admin_edit and record_id is not None:
            self.service.save_admin(int(record_id), payload, expected_version=self.current_version)
            return record_id
        return self.service.save_draft(None if record_id is None else int(record_id), payload,
                                       expected_version=self.current_version)

    def delete_record(self, record_id: Any) -> None:
        self.service.delete_asset(int(record_id), expected_version=self.current_version)


class FixedAssetSearchDialog(QDialog):
    """«🔍 بحث» في الأصول: فلتر الفئة والحالة وكلمة + صفحات ← تدوس على صف ← «اختيار» (أو دبل كليك / Enter)."""

    def __init__(self, service: FixedAssetService, categories: list[dict], formatter,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.selected_id: Any = None
        self.page = 1
        self.pages = 1
        self.setWindowTitle("🔍 بحث — الأصول الثابتة")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(1080, 560)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.category = QComboBox()
        self.category.addItem("كل الفئات", None)
        for c in categories:
            self.category.addItem(c["name_ar"], c["id"])
        self.status = QComboBox()
        for text, value in (("الكل", "all"), ("مسودات", "draft"), ("مرحّلة", "posted")):
            self.status.addItem(text, value)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText("🔍 كود الأصل أو اسمه أو المسلسل أو المكان أو المسؤول…")
        self.keyword.setClearButtonEnabled(True)
        for widget, label in ((self.category, "الفئة"), (self.status, "الحالة")):
            top.addWidget(QLabel(label))
            top.addWidget(widget)
        top.addWidget(self.keyword, 1)
        layout.addLayout(top)
        self.table = DataTable(FixedAssetsScreen.COLUMNS, formatter=formatter)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode([k for k, _t in FixedAssetsScreen.COLUMNS].index("name_ar"), QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        self.count = QLabel("")
        self.count.setStyleSheet(f"color:{MUTED}; font-weight:800;")
        bottom.addWidget(self.count, 1)
        self.prev_button = QPushButton("› السابق")
        self.next_button = QPushButton("التالي ‹")
        for b in (self.prev_button, self.next_button):
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(CHIP_STYLE)
            bottom.addWidget(b)
        self.choose_button = QPushButton("✔ اختيار")
        self.choose_button.setStyleSheet(GREEN_BUTTON)
        self.choose_button.setToolTip("ينزّل الأصل المحدد في الشاشة")
        close = QPushButton("إغلاق")
        close.setStyleSheet(WHITE_BUTTON)
        for b in (self.choose_button, close):
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(34)
            b.setMinimumWidth(110)
            bottom.addWidget(b)
        layout.addLayout(bottom)
        self.prev_button.clicked.connect(lambda: self._go(self.page - 1))
        self.next_button.clicked.connect(lambda: self._go(self.page + 1))
        self.choose_button.clicked.connect(self._choose)
        close.clicked.connect(self.reject)
        self.table.doubleClicked.connect(lambda _i: self._choose())
        self.table.itemSelectionChanged.connect(self._sync_choose)
        self.keyword.textChanged.connect(lambda _t: self._go(1))
        self.keyword.returnPressed.connect(self._choose)
        self.status.currentIndexChanged.connect(lambda _i: self._go(1))
        self.category.currentIndexChanged.connect(lambda _i: self._go(1))
        self._go(1)
        self.keyword.setFocus()

    def _args(self) -> tuple:
        return self.category.currentData(), self.status.currentData(), self.keyword.text().strip()

    def _go(self, page: int) -> None:
        try:
            counts = self.service.count_assets(*self._args())
            self.pages = max(1, -(-counts["total"] // PAGE_SIZE))
            self.page = min(max(1, page), self.pages)
            rows = self.service.list_assets(*self._args(), page=self.page, page_size=PAGE_SIZE)
        except Exception as exc:  # noqa: BLE001
            self.table.set_rows([])
            self.count.clear()
            messages.show_error(self, "تعذّر البحث", exc)
            return
        self.table.set_rows(rows)
        cols = [k for k, _t in FixedAssetsScreen.COLUMNS]
        for r, row in enumerate(rows):
            item = self.table.item(r, cols.index("status"))
            if item is not None:
                item.setForeground(QColor(OK_COLOR if row.get("status") == "posted" else DRAFT_COLOR))
        self.table.clearSelection()
        self.count.setText(f"{counts['total']:,} أصل · مسودة {counts['drafts']:,} · مرحّل {counts['posted']:,} "
                           f"(تكلفة {money(counts['posted_cost'])}) · صفحة {self.page} من {self.pages}")
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < self.pages)
        self._sync_choose()

    def _sync_choose(self) -> None:
        self.choose_button.setEnabled(self.table.current_id() is not None and bool(self.table.selectedItems()))

    def _choose(self) -> None:
        if not self.table.selectedItems():
            return
        record_id = self.table.current_id()
        if record_id is None:
            return
        self.selected_id = record_id
        self.accept()
