"""شاشة «المصروفات» — النموذج 1 «زي سند الصرف + تبويب التوزيع» (اختيار المستخدم 2026-12-01).

تعديلات المستخدم (2026-12-01): **القايمة اللي على الشمال اتشالت** والفورم بقى بعرض الشاشة · زرار **«🔍 بحث»** فوق
بيفتح نافذة منبثقة فيها كل المصروفات (فلتر تاريخ / حالة / كلمة + صفحات) ← تختار صف ← «اختيار» ← المصروف ينزل في
الشاشة (تعدّله أو تحذفه) · **خانة «العملة» جنب الخزنة / البنك** بتظهر على طول (عملة الخزنة اللي اخترتها) وسعرها جنبها.

```
┌ [🔍 بحث][مصروف جديد][تعديل][حفظ مسودة][ترحيل ✔][إلغاء الترحيل][حذف][إلغاء][تحديث][تصدير إكسل][خروج]   (عرض) ┐
│ ┌ المصروف ───────────────────────────────────────────────────────────────────────────┐ │
│ │ رقم المصروف · التاريخ · الحالة                                                          │ │
│ │ نوع المصروف 🔍            │ صرفنا من [خزنة/بنك] [الاسم] 🔍  العملة [EGP — جنيه] (سعر USD) │ │
│ │ المبلغ ☑ عليه ض.ق.م         │ المستلم                                                     │ │
│ │ البيان                      │ رقم الإيصال                                                 │ │
│ │ التحميل على [عام/أمر/توزيع] │ أمر التوريد 🔍                                              │ │
│ └──────────────────────────────────────────────────────────────────────────────┘ │
│ ⚠️ الرصيد مش هيكفي (ممنوع إلا بصلاحية «من غير رصيد»)                                        │
│ [إجمالي المصروف]        │ [🧾 التحميل على أوامر التوريد][📒 القيد]                            │
│ [رصيد الخزنة ← بعده]    │                                                                   │
│ [النوع في الشهر]         │                                                                   │
└──────────────────────────────────────────────────────────────────────────────────┘
```
* المصروف واحد لكل مستند · العملة = عملة الخزنة / البنك (السعر بيظهر لو مش الأساسية ويتعدّل).
* **التحميل**: من غير (مصروف عام) · أمر توريد واحد · **توزيع على أكتر من أمر** — في تبويب التوزيع: «⚖ بالتساوي» ·
  «📊 بنسبة قيمة الأمر» · أو اكتب المبلغ بإيدك (يدوي) · «＋ أمر توريد» (اختيار أكتر من أمر بـ Ctrl / Shift) —
  والمجموع لازم = المصروف بالظبط قبل الترحيل.
* الرصيد مش مكفي: من غير صلاحية «من غير رصيد» الترحيل ممنوع · بالصلاحية تحذير وسؤال.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.errors import BusinessError, ConcurrentEditError
from app.services.expense_service import PAGE_SIZE, ExpenseService, expense_label
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen, export_rows_to_excel
from app.ui.common.data_table import DataTable, default_format
from app.ui.common.date_edit import DateEdit, valid_input_dates
from app.ui.common.lookup_edit import LookupEdit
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
    OUTLINE_BUTTON,
    PAY_BG,
    ROW_GAP,
    ROW_HEIGHT,
    VALUE_STYLE,
    WARN_STYLE,
    WHITE_BUTTON,
    _ColumnLayout,
    _num_item,
    _pydate,
    _qdate,
    _text_item,
    amount_of,
    rate_text,
    signed,
)

EXPENSE_COLOR = "#B91C1C"
MID_LABEL = 80           # عرض عنوان الخانة التانية في السطر
BLOCK_STYLE = ("color:#B91C1C; background:#FEE2E2; border:1px solid #FECACA; border-radius:6px; padding:6px 10px; "
               "font-weight:900;")
MODES = (("none", "من غير — مصروف عام"), ("single", "أمر توريد واحد"), ("multi", "توزيع على أكتر من أمر"))
(L_NO, L_CODE, L_NAME, L_WORTH, L_SHARE, L_AMOUNT, L_DROP) = range(7)
ALLOC_HEADERS = ["#", "أمر التوريد", "المشروع", "قيمة الأمر", "النسبة", "المبلغ المحمّل", ""]
(E_ACCOUNT, E_PROJECT, E_DEBIT, E_CREDIT) = range(4)


class ExpensesScreen(BaseScreen):
    MODULE = "acc"
    TARGET = "expenses"
    TITLE = "المصروفات"
    ICON = "💸"
    FORM_TITLE = "المصروف"
    NEW_TEXT = "مصروف جديد"
    LIST_TITLE = "المصروفات"
    SEARCH_PLACEHOLDER = "🔍 رقم المصروف أو النوع أو البيان… (F1)"
    # أعمدة نافذة «🔍 بحث» وتصدير الإكسل (القايمة نفسها مستخبية — الـ Base محتاجها بس).
    COLUMNS = [("expense_no", "الرقم"), ("expense_date", "التاريخ"), ("type_name", "النوع"),
               ("source_name", "صرفنا من"), ("description", "البيان"), ("payee", "المستلم"),
               ("total_amount", "المبلغ"), ("status", "الحالة")]
    EXIT_LAST = True

    def __init__(self, service: ExpenseService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or ExpenseService()
        self._choices: dict[str, Any] = self._no_choices()
        self._filling = False
        self._allocs: list[dict[str, Any]] = []        # الموزّع: أوامر التوريد ونصيب كل أمر
        self._split = "equal"                          # equal · ratio · manual
        self._split_for: Decimal | None = None         # المبلغ اللي التوزيع الحالي محسوب عليه
        self._note = ""
        self._tax_code_id: int | None = None           # كود ض.ق.م بتاع المصروف المحفوظ
        self._rate_touched = False
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_side)
        super().__init__(parent)
        self.save_button.setText("حفظ مسودة")
        self.save_button.setMinimumWidth(self.save_button.fontMetrics().horizontalAdvance("حفظ مسودة") + 30)
        try:                                                        # الشاشة بتفتح على آخر مصروف اتعمل
            latest = self.service.list_expenses(None, None, page=1, page_size=1)
        except Exception:  # noqa: BLE001 - الشاشة بتفتح فاضية
            latest = []
        if latest:
            self.load(latest[0]["id"])

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        box.setStyleSheet(f"QGroupBox#formBox {{ border-top:3px solid {EXPENSE_COLOR}; }}"
                          f"QGroupBox#formBox::title {{ color:{EXPENSE_COLOR}; }}")
        form = QFormLayout(box)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(ROW_GAP)
        form.setContentsMargins(14, 20, 14, 12)
        # ---- الخانات ----
        self.number_edit = QLineEdit()
        self.number_edit.setReadOnly(True)
        self.number_edit.setToolTip("الرقم الرسمي (EXP-2026-00001) بيتاخد مع أول ترحيل — والمسودة ليها رقم مؤقت")
        self.date_edit = DateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd/MM/yyyy")
        self.date_edit.setLayoutDirection(Qt.LeftToRight)
        self.date_edit.setDate(_qdate(dt.date.today()))
        self.date_edit.dateChanged.connect(self._on_date)
        self.status_label = QLabel("")
        self.type_edit = LookupEdit("اكتب اسم النوع أو كوده… *")
        self.type_edit.value_changed.connect(self._on_type)
        self.type_find = self._lookup_button(self._find_type, "اختار نوع المصروف من القايمة")
        self.source_kind = QComboBox()
        self.source_kind.addItem("💵 خزنة", "treasury")
        self.source_kind.addItem("🏦 بنك", "bank")
        self.source_kind.currentIndexChanged.connect(self._on_source_kind)
        self.source_edit = LookupEdit("اختار الخزنة… *")
        self.source_edit.setClearButtonEnabled(False)            # اسم الخزنة / البنك ياخد العرض كله
        self.source_edit.value_changed.connect(self._on_source)
        self.source_find = self._lookup_button(self._find_source, "اختار الخزنة أو الحساب البنكي من القايمة")
        self.amount_edit = QLineEdit()
        self.amount_edit.setLayoutDirection(Qt.LeftToRight)
        self.amount_edit.setPlaceholderText("0.00")
        self.amount_edit.textChanged.connect(self._changed)
        self.vat_check = QCheckBox("عليه ض.ق.م")
        self.vat_check.setToolTip("المبلغ قبل الضريبة — الضريبة بتتقيّد على «ض.ق.م مدخلات» وبتتدفع مع المصروف")
        self.vat_check.toggled.connect(self._changed)
        self.rate_label = QLabel("السعر")
        self.rate_edit = QLineEdit()
        self.rate_edit.setLayoutDirection(Qt.LeftToRight)
        self.rate_edit.setPlaceholderText("سعر الصرف")
        self.rate_edit.setToolTip("سعر عملة الخزنة / البنك بالجنيه بتاريخ المصروف (من جدول أسعار الصرف — وتقدر تعدّله)")
        self.rate_edit.setMaximumWidth(78)
        self.rate_edit.textEdited.connect(self._on_rate_edited)
        self.currency_edit = QLineEdit()                          # عملة الخزنة / البنك — بتظهر أول ما تختار
        self.currency_edit.setReadOnly(True)
        self.currency_edit.setFocusPolicy(Qt.NoFocus)
        self.currency_edit.setToolTip("عملة الخزنة / الحساب البنكي اللي اخترته — المصروف بيتسجل بيها")
        self.currency_edit.setStyleSheet("QLineEdit { background:#F4F6F9; color:#1D4ED8; font-weight:800; }")
        self.currency_edit.setMinimumWidth(140)
        self.currency_edit.setMaximumWidth(165)
        self.payee_edit = QLineEdit()
        self.payee_edit.setMaxLength(150)
        self.payee_edit.setPlaceholderText("اختياري — اللي استلم الفلوس")
        self._payee_model = QStringListModel([])
        completer = QCompleter(self._payee_model, self.payee_edit)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self.payee_edit.setCompleter(completer)
        self.description = QLineEdit()
        self.description.setMaxLength(500)
        self.description.setPlaceholderText("المصروف ده عن إيه (زي: فاتورة كهرباء المقر — نوفمبر)")
        self.description.textChanged.connect(self._changed)
        self.receipt_no = QLineEdit()
        self.receipt_no.setMaxLength(40)
        self.receipt_no.setPlaceholderText("اختياري")
        self.mode_combo = QComboBox()
        for value, text in MODES:
            self.mode_combo.addItem(text, value)
        self.mode_combo.currentIndexChanged.connect(self._on_mode)
        self.project_edit = LookupEdit("اختياري")
        self.project_edit.value_changed.connect(self._on_project)
        self.project_find = self._lookup_button(self._find_project, "اختار أمر التوريد من القايمة")
        self.type_note = QLabel("")
        self.type_note.setStyleSheet(f"color:{BLUE}; font-weight:700;")
        self.year_note = QLabel("")
        self.year_note.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)      # RTL: آخر السطر
        for note in (self.type_note, self.year_note):                    # النص الطويل مايزقّش عرض الفورم
            note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            note.setMinimumHeight(20)
        for widget in (self.number_edit, self.date_edit, self.type_edit, self.source_kind, self.source_edit,
                       self.amount_edit, self.rate_edit, self.currency_edit, self.payee_edit, self.description,
                       self.receipt_no, self.mode_combo, self.project_edit):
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

        def halves(right: QHBoxLayout, left: QHBoxLayout, title: str) -> QHBoxLayout:
            """خانتين في السطر: النص اليمين (تبع عنوان السطر) + عنوان وخانة النص الشمال — النصّين بنفس العرض."""
            label = QLabel(title)
            label.setMinimumWidth(MID_LABEL)
            label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            left.insertWidget(0, label)
            both = QHBoxLayout()
            both.setSpacing(14)
            both.addLayout(right, 7)                 # النص الشمال أعرض: خزنة / بنك + الاسم + 🔍 + العملة وسعرها
            both.addLayout(left, 18)
            return both

        form.addRow("رقم المصروف", row((self.number_edit, 2), "التاريخ *", (self.date_edit, 1), "الحالة",
                                       self.status_label))
        self.source_kind.setMaximumWidth(88)
        form.addRow("نوع المصروف *", halves(row((self.type_edit, 1), self.type_find),
                                           row(self.source_kind, (self.source_edit, 1), self.source_find,
                                               "العملة", self.currency_edit, self.rate_label, self.rate_edit),
                                           "صرفنا من *"))
        form.addRow("المبلغ *", halves(row((self.amount_edit, 1), self.vat_check),
                                      row((self.payee_edit, 1)), "المستلم"))
        form.addRow("البيان *", halves(row((self.description, 1)), row((self.receipt_no, 1)), "رقم الإيصال"))
        form.addRow("التحميل على", halves(row((self.mode_combo, 1)),
                                          row((self.project_edit, 1), self.project_find), "أمر التوريد"))
        # سطر واحد للملاحظتين (حساب النوع يمين · «اترحّل بواسطة» شمال) عشان التبويبات تاخد مساحتها.
        form.addRow(row((self.type_note, 1), (self.year_note, 1)))

    def _lookup_button(self, slot, tip: str) -> QPushButton:
        """أيقونة البحث 🔍 جنب خانة الاختيار — بتفتح نافذة تختار منها."""
        button = QPushButton("🔍")
        button.setFixedSize(34, ROW_HEIGHT)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(LOOKUP_STYLE)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def _build_allocations(self) -> QWidget:
        """تبويب «التحميل على أوامر التوريد»: أزرار التوزيع + سطور الأوامر ونصيب كل أمر + الملخص."""
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(8, 8, 8, 6)
        col.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.split_equal_button = QPushButton("⚖ بالتساوي")
        self.split_equal_button.setToolTip("المصروف بيتقسم على الأوامر بالتساوي — وفرق القروش على آخر أمر")
        self.split_equal_button.clicked.connect(lambda: self.apply_split("equal"))
        self.split_ratio_button = QPushButton("📊 بنسبة قيمة الأمر")
        self.split_ratio_button.setToolTip("كل أمر توريد بياخد من المصروف بنسبة قيمته — وفرق القروش على آخر أمر")
        self.split_ratio_button.clicked.connect(lambda: self.apply_split("ratio"))
        self.alloc_add_button = QPushButton("＋ أمر توريد")
        self.alloc_add_button.setStyleSheet(OUTLINE_BUTTON)
        self.alloc_add_button.setToolTip("ضيف أمر توريد أو أكتر للتوزيع (Ctrl / Shift لاختيار كذا أمر)")
        self.alloc_add_button.clicked.connect(self.add_projects)
        self.alloc_clear_button = QPushButton("↺ صفّر التوزيع")
        self.alloc_clear_button.setStyleSheet(WHITE_BUTTON)
        self.alloc_clear_button.clicked.connect(self.clear_allocations)
        for b in (self.split_equal_button, self.split_ratio_button, self.alloc_add_button, self.alloc_clear_button):
            b.setCursor(Qt.PointingHandCursor)
            bar.addWidget(b)
        bar.addStretch(1)
        col.addLayout(bar)
        self.alloc_table = QTableWidget(0, len(ALLOC_HEADERS))
        self.alloc_table.setHorizontalHeaderLabels(ALLOC_HEADERS)
        self.alloc_table.verticalHeader().setVisible(False)
        self.alloc_table.verticalHeader().setDefaultSectionSize(28)
        self.alloc_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.alloc_table.setEditTriggers(QAbstractItemView.AllEditTriggers)
        header = self.alloc_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(L_NAME, QHeaderView.Stretch)
        self.alloc_table.setMinimumHeight(104)
        self.alloc_table.itemChanged.connect(self._on_alloc_item)
        self.alloc_table.cellClicked.connect(self._on_alloc_click)
        col.addWidget(self.alloc_table, 1)
        self.alloc_summary = QLabel("")
        self.alloc_summary.setWordWrap(True)
        col.addWidget(self.alloc_summary)
        return box

    def _build_kpis(self) -> QWidget:
        """الكروت التلاتة فوق بعض في عمود يمين التبويبات (زي إجماليات الفواتير)."""
        bar = QWidget()
        bar.setFixedWidth(330)
        row = QVBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.kpi_values: dict[str, QLabel] = {}
        self.kpi_captions: dict[str, QLabel] = {}
        self.kpi_notes: dict[str, QLabel] = {}
        cards = (("amount", "إجمالي المصروف", BLUE), ("source", "رصيد الخزنة ← بعد المصروف", OK_COLOR),
                 ("month", "مصروفات النوع في الشهر", "#7C3AED"))
        for key, title, color in cards:
            card = QFrame()
            card.setObjectName("kpi")
            card.setStyleSheet(KPI_STYLE.format(color=color))
            col = QVBoxLayout(card)
            col.setContentsMargins(10, 6, 10, 6)
            col.setSpacing(1)
            caption = QLabel(title)
            caption.setStyleSheet(f"color:{MUTED}; font-weight:800; border:none;")
            value = QLabel("—")
            value.setStyleSheet(VALUE_STYLE)
            note = QLabel("")
            note.setStyleSheet(f"color:{BLUE}; font-weight:700; font-size:11px; border:none;")
            note.hide()
            col.addWidget(caption)
            col.addWidget(value)
            col.addWidget(note)
            row.addWidget(card)
            caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.kpi_values[key] = value
            self.kpi_captions[key] = caption
            self.kpi_notes[key] = note
        row.addStretch(1)
        return bar

    def _build_entry(self) -> QGroupBox:
        self.entry_box = QGroupBox("القيد اللي هيتعمل لما يترحّل")
        col = QVBoxLayout(self.entry_box)
        col.setContentsMargins(10, 18, 10, 8)
        col.setSpacing(6)
        self.entry_table = QTableWidget(0, 4)
        self.entry_table.setHorizontalHeaderLabels(["الحساب", "أمر التوريد", "مدين", "دائن"])
        self.entry_table.verticalHeader().setVisible(False)
        self.entry_table.verticalHeader().setDefaultSectionSize(23)   # 5 سطور (3 أوامر + ض.ق.م + الخزنة) من غير سكرول
        self.entry_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.entry_table.setSelectionMode(QAbstractItemView.NoSelection)
        header = self.entry_table.horizontalHeader()
        header.setSectionResizeMode(E_ACCOUNT, QHeaderView.Stretch)
        self.entry_table.setColumnWidth(E_PROJECT, 110)
        for c in (E_DEBIT, E_CREDIT):
            self.entry_table.setColumnWidth(c, 120)
        self.entry_table.setMinimumHeight(110)
        col.addWidget(self.entry_table)
        self.entry_label = QLabel("")
        self.entry_label.setWordWrap(True)
        col.addWidget(self.entry_label)
        return self.entry_box

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        """الفورم بعرض الشاشة ← تنبيه الرصيد ← الكروت يمين والتبويبات جنبها. القايمة مستخبية (البحث بزرار)."""
        list_box.setParent(self)                                    # الـ Base محتاجها — مابتبانش
        list_box.hide()
        holder = QWidget()
        right = _ColumnLayout(holder)
        right.setContentsMargins(0, 0, 4, 0)
        right.setSpacing(10)
        right.addWidget(form_box)
        self.funds_label = QLabel("")
        self.funds_label.setWordWrap(True)
        self.funds_label.setStyleSheet(WARN_STYLE)
        self.funds_label.hide()
        right.addWidget(self.funds_label)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_allocations(), "🧾 التحميل على أوامر التوريد")
        self.tabs.addTab(self._build_entry(), "📒 القيد")
        bottom = QWidget()
        lower = QHBoxLayout(bottom)
        lower.setContentsMargins(0, 0, 0, 0)
        lower.setSpacing(10)
        lower.addWidget(self._build_kpis())                         # RTL: أول عنصر = يمين
        lower.addWidget(self.tabs, 1)
        right.addWidget(bottom, 1)
        scroll = QScrollArea()                                      # الشاشة الصغيرة: سكرول بدل ما البنود تتلزّق
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background:transparent; }")
        holder.setObjectName("expenseHolder")
        holder.setStyleSheet("QWidget#expenseHolder { background:transparent; }")
        scroll.setWidget(holder)
        scroll.viewport().setAutoFillBackground(False)
        self.form_scroll = scroll
        content.addWidget(scroll, 1)
        self._load_choices()

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.find_button = self._button("🔍 بحث", "new", self.open_lookup)
        self.find_button.setToolTip("كل المصروفات في نافذة — اختار صف ودوس «اختيار» عشان ينزل في الشاشة (F1)")
        layout.insertWidget(0, self.find_button)                    # أول زرار فوق
        self.post_button = self._button("ترحيل ✔", "primary", self.post_expense)
        self.post_button.setToolTip("بيعمل القيد ويرحّله وبياخد الرقم الرسمي — وانت بتعدّل = حفظ + ترحيل")
        self.unpost_button = self._button("إلغاء الترحيل", "lock", self.unpost_expense)
        self.unpost_button.setToolTip("القيد بيتمسح والمصروف بيرجع مسودة برقمه ويتعدّل (السنة لازم مفتوحة)")
        self.post_button.setVisible(self.has_action("post"))
        self.unpost_button.setVisible(self.has_action("unpost"))
        index = layout.indexOf(self.save_button)
        layout.insertWidget(index + 1, self.post_button)
        layout.insertWidget(index + 2, self.unpost_button)

    # ---- الاختيارات -----------------------------------------------------------
    @staticmethod
    def _no_choices() -> dict[str, Any]:
        return {"types": [], "treasuries": [], "banks": [], "projects": [], "vat": None, "payees": [],
                "currencies": {}, "base_currency": "EGP"}

    def _load_choices(self) -> None:
        """بتتحمّل من جديد مع «مصروف جديد» و«تعديل» (عشان اللي اتضاف من جهاز تاني يظهر)."""
        try:
            self._choices = self.service.choices()
        except Exception:  # noqa: BLE001 - الرسالة بتطلع مع تحميل القائمة
            self._choices = self._no_choices()
        if hasattr(self, "_payee_model"):
            self._payee_model.setStringList(list(self._choices.get("payees") or []))
        vat = self._choices.get("vat")
        if hasattr(self, "vat_check"):
            self.vat_check.setText(f"عليه ض.ق.م {rate_text(vat['rate'])}%" if vat else "عليه ض.ق.م")

    def _base(self) -> str:
        return self._choices.get("base_currency") or "EGP"

    def _type(self) -> dict[str, Any] | None:
        tid = self.type_edit.currentData() if hasattr(self, "type_edit") else None
        return next((t for t in self._choices["types"] if t["id"] == tid), None)

    def _type_rows(self) -> list[tuple[int, str, str]]:
        """الأنواع النشطة **الفرعية بس** (النوع اللي تحته أنواع مايتسجلش عليه مصروف) — الاسم بس في الخانة
        (الكود بيتكتب برضه وبيتلاقى · وباين في قايمة 🔍)."""
        return [(t["id"], t["code"], t["name_ar"]) for t in self._choices["types"]
                if t["is_active"] and not t["has_children"]]

    def _source_rows(self, kind: str) -> list[tuple[int, str, str]]:
        # العملة مش في الاسم — ليها خانة لوحدها جنبه («العملة»).
        if kind == "treasury":
            return [(t["id"], t["code"], f"{t['code']} — {t['name_ar']}")
                    for t in self._choices["treasuries"] if t["is_active"]]
        return [(b["id"], b["code"], f"{b['bank_name']} — {b['code']}" +
                 (f" ({b['account_number']})" if b.get("account_number") else ""))
                for b in self._choices["banks"] if b["is_active"]]

    def _source(self) -> dict[str, Any] | None:
        """الخزنة / الحساب البنكي المختار (منه العملة)."""
        if not hasattr(self, "source_edit"):
            return None
        kind, sid = self.source_kind.currentData(), self.source_edit.currentData()
        rows = self._choices["treasuries"] if kind == "treasury" else self._choices["banks"]
        return next((r for r in rows if r["id"] == sid), None)

    def _currency(self) -> str:
        source = self._source()
        return source["currency_code"] if source else self._base()

    def _project(self, project_id: Any) -> dict[str, Any] | None:
        return next((p for p in self._choices["projects"] if p["id"] == project_id), None)

    def _project_rows(self) -> list[tuple[int, str, str]]:
        return [(p["id"], p["code"], f"{p['code']} — {p['name']}") for p in self._choices["projects"]
                if p["status"] == "open"]

    def _mode(self) -> str:
        return self.mode_combo.currentData() or "none"

    def _set_lookups(self, record: dict | None = None) -> None:
        rec = record or {}
        self._filling = True
        try:
            self.type_edit.set_items(self._type_rows(), rec.get("expense_type_id"), rec.get("type_name"))
            kind = rec.get("source_kind") or "treasury"
            self.source_kind.setCurrentIndex(0 if kind == "treasury" else 1)
            self._fill_source(kind, rec)
            self.rate_edit.setText(rate_text(rec.get("fx_rate")) if rec.get("fx_rate") is not None else "1")
            self._rate_touched = False
            mode = rec.get("alloc_mode") or "none"
            self.mode_combo.setCurrentIndex(max(0, [m for m, _t in MODES].index(mode)))
            first = (rec.get("allocations") or [{}])[0] if mode == "single" else {}
            self.project_edit.set_items(self._project_rows(), first.get("project_id"),
                                        f"{first.get('project_code', '')} — {first.get('project_name', '')}")
        finally:
            self._filling = False

    def _fill_source(self, kind: str, rec: dict | None = None) -> None:
        rec = rec or {}
        if kind == "treasury":
            value = rec.get("treasury_id")
            text = f"{rec.get('treasury_code', '')} — {rec.get('treasury_name', '')}"
            placeholder = "اختار الخزنة… *"
        else:
            value = rec.get("bank_account_id")
            text = f"{rec.get('bank_name', '')} — {rec.get('bank_code', '')}"
            placeholder = "اختار الحساب البنكي… *"
        self.source_edit.set_items(self._source_rows(kind), value, text, placeholder=placeholder)

    # ---- أيقونات البحث 🔍 -------------------------------------------------------
    def _pick_from(self, title: str, columns: list[tuple[str, str]], rows: list[dict], multi: bool = False) -> Any:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog(title, columns, rows, parent=self, multi=multi)
        if not dialog.exec():
            return [] if multi else None
        return dialog.selected_ids if multi else dialog.selected_id

    def _find_type(self) -> None:
        if self.mode not in EDITING:
            return
        names = {t["id"]: t["name_ar"] for t in self._choices["types"]}
        rows = [{"id": t["id"], "code": t["code"], "name_ar": t["name_ar"],
                 "parent": names.get(t["parent_id"], ""), "account": f"{t['account_code']} {t['account_name']}"}
                for t in self._choices["types"] if t["is_active"] and not t["has_children"]]
        picked = self._pick_from("أنواع المصروفات", [("code", "الكود"), ("name_ar", "النوع"), ("parent", "تحت"),
                                                     ("account", "الحساب")], rows)
        if picked is not None:
            self.type_edit.set_value(picked)

    def _find_source(self) -> None:
        """الخزن والحسابات البنكية في قايمة واحدة (والعملة قصاد كل واحد)."""
        if self.mode not in EDITING:
            return
        rows = [{"id": f"treasury:{t['id']}", "kind": "💵 خزنة", "code": t["code"], "name": t["name_ar"],
                 "currency_code": t["currency_code"]} for t in self._choices["treasuries"] if t["is_active"]]
        rows += [{"id": f"bank:{b['id']}", "kind": "🏦 بنك", "code": b["code"],
                  "name": f"{b['bank_name']}" + (f" ({b['account_number']})" if b.get("account_number") else ""),
                  "currency_code": b["currency_code"]} for b in self._choices["banks"] if b["is_active"]]
        picked = self._pick_from("الخزن والبنوك", [("kind", "النوع"), ("code", "الكود"), ("name", "الاسم"),
                                                   ("currency_code", "العملة")], rows)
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

    def _project_dialog_rows(self, skip: set[int] | None = None) -> list[dict]:
        return [{"id": p["id"], "code": p["code"], "name": p["name"], "amount": p["amount"],
                 "currency_code": p["currency_code"]} for p in self._choices["projects"]
                if p["status"] == "open" and p["id"] not in (skip or set())]

    _PROJECT_COLUMNS = [("code", "رقم الأمر"), ("name", "المشروع"), ("amount", "قيمة الأمر"), ("currency_code", "العملة")]

    def _find_project(self) -> None:
        if self.mode not in EDITING or self._mode() != "single":
            return
        picked = self._pick_from("أوامر التوريد", self._PROJECT_COLUMNS, self._project_dialog_rows())
        if picked is not None:
            self.project_edit.set_value(picked)

    # ---- العملة وسعر الصرف ---------------------------------------------
    def _set_rate_from_table(self) -> None:
        cur = self._currency()
        if cur == self._base():
            self.rate_edit.setText("1")
        else:
            try:
                rate = self.service.rate_for(cur, _pydate(self.date_edit.date()))
            except Exception:  # noqa: BLE001 - السعر بيتكتب بالإيد
                rate = None
            self.rate_edit.setText(rate_text(rate))
        self._rate_touched = False
        self._sync_rate_enabled()

    def _show_currency(self) -> None:
        """خانة «العملة» جنب الخزنة / البنك: عملته على طول أول ما يتختار (ومن غير خزنة ← فاضية)."""
        if not hasattr(self, "currency_edit"):
            return
        source = self._source()
        if source is None:
            self.currency_edit.setText("")
            self.currency_edit.setPlaceholderText("اختار الخزنة الأول")
            return
        code = source["currency_code"]
        name = (self._choices.get("currencies") or {}).get(code)
        self.currency_edit.setText(f"{code} — {name}" if name else code)
        self.currency_edit.setCursorPosition(0)

    def _sync_rate_enabled(self) -> None:
        self._show_currency()
        foreign = self._currency() != self._base()
        self.rate_edit.setEnabled(self.mode in EDITING and foreign)
        self.rate_edit.setVisible(foreign)
        self.rate_label.setVisible(foreign)
        self.rate_label.setText(f"سعر {self._currency()}" if foreign else "السعر")

    def _on_rate_edited(self, *_args: Any) -> None:
        self._rate_touched = True
        self._changed()

    def _on_date(self, *_args: Any) -> None:
        if self._filling or self.mode not in EDITING:
            return
        if not self._rate_touched:
            self._set_rate_from_table()
        self._changed()

    def _on_source_kind(self, *_args: Any) -> None:
        if self._filling:
            return
        kind = self.source_kind.currentData()
        rows = self._source_rows(kind)
        self._fill_source(kind)
        if self.mode in EDITING and rows:
            self.source_edit.set_value(rows[0][0])
        self._on_source()

    def _on_source(self, *_args: Any) -> None:
        """الخزنة / البنك اتغيّر ← العملة بتاعته (في خانتها على طول) وسعرها بتاريخ المصروف."""
        self._show_currency()
        if self._filling:
            return
        if self.mode in EDITING:
            self._set_rate_from_table()
        self._changed()

    def _on_type(self, *_args: Any) -> None:
        self._show_type_note()
        self._changed()

    def _show_type_note(self) -> None:
        t = self._type()
        if t is None:
            self.type_note.setText("")
            return
        text = f"الحساب: {t['account_code']} {t['account_name']}"
        if t["requires_cost_center"]:
            text += " · لازم أمر توريد"
        self.type_note.setText(text)
        self.type_note.setToolTip("الحساب محتاج مركز تكلفة — المصروف لازم يتحمّل على أمر توريد (ومركز التكلفة منه)"
                                  if t["requires_cost_center"] else "")

    # ---- التحميل على أوامر التوريد --------------------------------------------
    def _amount(self) -> Decimal:
        return amount_of(self.amount_edit.text())

    def _alloc_view(self) -> list[dict[str, Any]]:
        """السطور المعروضة: الموزّع من ``_allocs`` · الأمر الواحد من خانته بالمبلغ كله · العام فاضي."""
        mode = self._mode()
        if mode == "multi":
            return self._allocs
        if mode == "single":
            p = self._project(self.project_edit.currentData())
            return [self._alloc_row(p, self._amount())] if p else []
        return []

    @staticmethod
    def _alloc_row(p: dict[str, Any], amount: Decimal) -> dict[str, Any]:
        return {"project_id": p["id"], "project_code": p["code"], "project_name": p["name"],
                "project_amount": p["amount"], "project_currency": p["currency_code"], "amount": amount}

    def _alloc_payload(self) -> list[dict[str, Any]]:
        return [{"project_id": a["project_id"], "amount": a["amount"]} for a in self._allocs]

    def _resplit(self, quiet: bool = False) -> None:
        """بيعيد حساب نصيب كل أمر (بالتساوي / بالنسبة) — اليدوي زي ما هو."""
        amount = self._amount()
        self._split_for = amount
        if self._split == "manual" or not self._allocs:
            return
        try:
            parts = self.service.split(amount, [a["project_id"] for a in self._allocs], self._split,
                                       _pydate(self.date_edit.date()))
        except BusinessError as exc:
            self._split = "manual"                             # النسبة مش ممكنة ← المبالغ زي ما هي ويكمّل يدوي
            self._note = str(exc)
            if not quiet:
                messages.warn(self, "التوزيع", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            if not quiet:
                messages.show_error(self, "تعذّر التوزيع", exc)
            return
        for a, value in zip(self._allocs, parts):
            a["amount"] = value
        self._note = ""

    def apply_split(self, method: str) -> None:
        """«⚖ بالتساوي» / «📊 بنسبة قيمة الأمر»."""
        if self.mode not in EDITING or self._mode() != "multi":
            return
        if not self._allocs:
            messages.warn(self, "التوزيع", "ضيف أوامر التوريد الأول («＋ أمر توريد»).")
            return
        if self._amount() <= 0:
            messages.warn(self, "التوزيع", "اكتب مبلغ المصروف الأول.")
            return
        self._split = method
        self._resplit()
        self._refresh_allocations()
        self._changed()

    def add_projects(self) -> None:
        """«＋ أمر توريد»: أمر أو أكتر (Ctrl / Shift) بيتضافوا للتوزيع — وبيتوزّع من جديد لو مش يدوي."""
        if self.mode not in EDITING or self._mode() != "multi":
            return
        have = {a["project_id"] for a in self._allocs}
        picked = self._pick_from("أوامر التوريد", self._PROJECT_COLUMNS, self._project_dialog_rows(have), multi=True)
        added = [self._alloc_row(p, Decimal("0")) for p in (self._project(i) for i in picked or []) if p]
        if not added:
            return
        self._allocs += added
        self._resplit()
        self._refresh_allocations()
        self._changed()

    def clear_allocations(self) -> None:
        if self.mode not in EDITING:
            return
        self._allocs = []
        self._split, self._note = "equal", ""
        self._refresh_allocations()
        self._changed()

    def _on_mode(self, *_args: Any) -> None:
        if self._filling:
            return
        mode = self._mode()
        if self.mode in EDITING:
            if mode == "multi" and not self._allocs:           # الأمر اللي كان مختار بيبقى أول سطر في التوزيع
                p = self._project(self.project_edit.currentData())
                self._allocs = [self._alloc_row(p, self._amount())] if p else []
                self._split = "equal"
            elif mode == "single" and self.project_edit.currentData() is None and self._allocs:
                self.project_edit.set_value(self._allocs[0]["project_id"])
            if mode != "multi":
                self._allocs = []
            self._note = ""
            if mode != "none" and hasattr(self, "tabs"):
                self.tabs.setCurrentIndex(0)
        self._sync_project_enabled()
        self._refresh_allocations()
        self._changed()

    def _on_project(self, *_args: Any) -> None:
        if self._filling:
            return
        self._refresh_allocations()
        self._changed()

    def _sync_project_enabled(self) -> None:
        single = self.mode in EDITING and self._mode() == "single"
        self.project_edit.setEnabled(single)
        self.project_find.setEnabled(single)
        self.project_edit.setPlaceholderText("اختار أمر التوريد… *" if self._mode() == "single" else
                                             "في تبويب التوزيع" if self._mode() == "multi" else "مصروف عام")

    def _refresh_allocations(self) -> None:
        """سطور التحميل + الملخص (المصروف · اتوزّع · الباقي)."""
        if not hasattr(self, "alloc_table"):
            return
        mode, editing = self._mode(), self.mode in EDITING
        multi = mode == "multi"
        rows = self._alloc_view()
        amount = self._amount()
        t = self.alloc_table
        t.blockSignals(True)
        t.setRowCount(len(rows))
        for r, a in enumerate(rows):
            value = Decimal(a["amount"])
            share = (value / amount * 100) if amount > 0 else Decimal("0")
            worth = Decimal(a.get("project_amount") or 0)
            cur = a.get("project_currency") or ""
            t.setItem(r, L_NO, _text_item(str(r + 1)))
            t.setItem(r, L_CODE, _text_item(str(a.get("project_code") or "؟"), bold=True))
            t.setItem(r, L_NAME, _text_item(str(a.get("project_name") or "")))
            t.setItem(r, L_WORTH, _num_item((money(worth) + (f" {cur}" if cur and cur != self._base() else ""))
                                            if worth else "—"))
            t.setItem(r, L_SHARE, _num_item(f"{share:.1f}%"))
            cell = QTableWidgetItem(money(value))
            cell.setTextAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
            cell.setFlags((Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable) if editing and multi
                          else (Qt.ItemIsEnabled | Qt.ItemIsSelectable))
            cell.setBackground(QColor("#FEE2E2" if multi and value <= 0 else PAY_BG))
            t.setItem(r, L_AMOUNT, cell)
            drop = _text_item("✕" if editing and multi else "", color=BAD)
            drop.setTextAlignment(Qt.AlignCenter)
            drop.setToolTip("شيل أمر التوريد من التوزيع" if editing and multi else "")
            t.setItem(r, L_DROP, drop)
        t.blockSignals(False)
        if hasattr(self, "tabs"):
            self.tabs.setTabText(0, "🧾 التحميل على أوامر التوريد" + (f" ({len(rows)})" if rows else ""))
        bad = False
        if mode == "none":
            text = "مصروف عام — مش محمّل على أمر توريد (غيّر «التحميل على» لو عايز تحمّله على أمر أو توزّعه)."
        elif mode == "single":
            if rows:
                text = (f"المصروف كله ({ltr(money(amount))}) محمّل على أمر التوريد {rows[0]['project_code']} — "
                        "ومركز تكلفته بيتاخد منه لوحده.")
            else:
                text, bad = "✖ اختار أمر التوريد اللي المصروف محمّل عليه.", True
        else:
            allocated = sum((Decimal(a["amount"]) for a in rows), Decimal("0"))
            rest = amount - allocated
            how = {"equal": "بالتساوي", "ratio": "بنسبة قيمة الأمر", "manual": "يدوي"}[self._split]
            parts = [f"المصروف {ltr(money(amount))}", f"اتوزّع {ltr(money(allocated))} على {len(rows)} ({how})"]
            if len(rows) < 2:
                parts.append("✖ التوزيع محتاج أمرين توريد على الأقل")
                bad = True
            if rest > 0:
                parts.append(f"✖ فاضل {ltr(money(rest))} مااتوزّعش")
                bad = True
            elif rest < 0:
                parts.append(f"✖ زايد {ltr(money(-rest))} عن المصروف")
                bad = True
            elif rows:
                parts.append("✔ الباقي 0.00")
            if any(Decimal(a["amount"]) <= 0 for a in rows):
                parts.append("✖ فيه أمر توريد مبلغه صفر")
                bad = True
            text = " · ".join(parts)
        if self._note:
            text += f"\n💡 {self._note}"
        neutral = mode == "none"
        fg, bg, bd = ((BLUE, "#EFF6FF", "#BFDBFE") if neutral else
                      (BAD, "#FEE2E2", "#FECACA") if bad else (OK_COLOR, "#ECFDF3", "#B7E4C7"))
        self.alloc_summary.setText(text)
        self.alloc_summary.setStyleSheet(f"color:{fg}; background:{bg}; border:1px solid {bd}; border-radius:6px; "
                                         "padding:5px 10px; font-weight:800;")
        on = editing and multi
        self.split_equal_button.setStyleSheet(GREEN_BUTTON if multi and self._split == "equal" else WHITE_BUTTON)
        self.split_ratio_button.setStyleSheet(GREEN_BUTTON if multi and self._split == "ratio" else WHITE_BUTTON)
        for b in (self.split_equal_button, self.split_ratio_button, self.alloc_add_button):
            b.setEnabled(on)
        self.alloc_clear_button.setEnabled(on and bool(self._allocs))

    def _on_alloc_item(self, item: QTableWidgetItem) -> None:
        """المبلغ اتعدّل بالإيد ← التوزيع بقى «يدوي» (صفر أو فاضي = شيل الأمر)."""
        if (item.column() != L_AMOUNT or self.mode not in EDITING or self._mode() != "multi"
                or not 0 <= item.row() < len(self._allocs)):
            return
        value = amount_of(item.text())
        if value <= 0:
            del self._allocs[item.row()]
        else:
            self._allocs[item.row()]["amount"] = value
        self._split, self._note = "manual", ""
        self._refresh_allocations()
        self._changed()

    def _on_alloc_click(self, row: int, column: int) -> None:
        if (column == L_DROP and self.mode in EDITING and self._mode() == "multi"
                and 0 <= row < len(self._allocs)):
            del self._allocs[row]
            self._resplit(quiet=True)
            self._refresh_allocations()
            self._changed()

    # ---- الكروت ومعاينة القيد -------------------------------------------------
    def _changed(self, *_args: Any) -> None:
        if not self._filling:
            self._timer.start()

    def _data(self) -> dict[str, Any]:
        kind = self.source_kind.currentData()
        source = self.source_edit.currentData()
        mode = self._mode()
        has_vat = self.vat_check.isChecked()
        return {"expense_date": _pydate(self.date_edit.date()), "expense_type_id": self.type_edit.currentData(),
                "source_kind": kind, "treasury_id": source if kind == "treasury" else None,
                "bank_account_id": source if kind == "bank" else None, "amount": self.amount_edit.text(),
                "has_vat": has_vat, "tax_code_id": self._tax_code_id if has_vat else None,
                "fx_rate": self.rate_edit.text(), "payee": self.payee_edit.text(),
                "receipt_no": self.receipt_no.text(), "description": self.description.text(),
                "alloc_mode": mode, "split_method": self._split if mode == "multi" else None,
                "project_id": self.project_edit.currentData() if mode == "single" else None,
                "allocations": self._alloc_payload() if mode == "multi" else []}

    def _refresh_side(self) -> None:
        """الكروت (الإجمالي · رصيد الخزنة / البنك · مصروفات النوع في الشهر) + تنبيه الرصيد + التحميل + القيد."""
        if not self.can_view_now():
            self._clear_side()
            return
        self._timer.stop()
        rec = self.current_record or {}
        editing = self.mode in EDITING
        if not editing and not rec:
            self._clear_side()
            return
        if (editing and self._mode() == "multi" and self._split != "manual"
                and self._split_for != self._amount()):          # المبلغ اتغيّر ← التوزيع يتحسب من جديد
            self._resplit(quiet=True)
        self._refresh_allocations()
        data = self._data()
        posted = not editing and rec.get("status") == "posted"
        kind = data["source_kind"]
        what = "الخزنة" if kind == "treasury" else "البنك"
        when = "دلوقتي (المصروف جوّاه)" if posted else "← بعد المصروف"
        try:
            info = self.service.side_info(data, posted=posted, expense_id=self.current_id)
        except Exception:  # noqa: BLE001 - الكروت للعرض بس
            info = None
        if info is None:
            self._clear_side(keep_entry=True)
        else:
            cur, foreign = info["currency_code"], info["foreign"]
            tag = " بالجنيه" if foreign else ""
            self.kpi_captions["amount"].setText("إجمالي المصروف" + (" (بالضريبة)" if info["vat"] else "") + tag)
            vat_note = (f"  <span style='font-size:11px; font-weight:700; color:{BLUE};'>منه ض.ق.م "
                        f"{money(info['vat'])}</span>") if info["vat"] else ""
            self.kpi_values["amount"].setText((ltr(money(info["total_base"])) + vat_note) if info["amount"] else "—")
            self._kpi_note("amount", f"{ltr(money(info['total']))} {cur} × {ltr(rate_text(data.get('fx_rate')) or '؟')}"
                           if foreign and info["amount"] else "")

            def pair(before: Decimal | None, after: Decimal | None) -> str:
                if before is None:
                    return "—"
                return signed(before) if posted else f"{signed(before)}  ←  {signed(after)}"

            self.kpi_captions["source"].setText(f"رصيد {what}{tag} {when}")
            self.kpi_values["source"].setText(pair(info["source"], info["source_after"]))
            low = info["source_after"] is not None and info["source_after"] < 0
            self.kpi_values["source"].setStyleSheet(
                f"{VALUE_STYLE} color:{BAD if low else OK_COLOR};" if info["source"] is not None else VALUE_STYLE)
            self._kpi_note("source", (f"منه بعملة {cur}: {pair(info['source_fc'], info['source_fc_after'])}"
                                      if info["source_fc"] is not None else ""))
            t = self._type()
            day = data["expense_date"]
            self.kpi_captions["month"].setText(f"«{t['name_ar']}» في {day:%m/%Y}" if t else
                                               "مصروفات النوع في الشهر")
            self.kpi_values["month"].setText(
                "—" if info["month"] is None else ltr(money(info["month"])) if posted
                else f"{ltr(money(info['month']))}  ←  {ltr(money(info['month_after']))}")
            self._show_funds(info, kind)
        self._refresh_entry(data, posted)

    def _show_funds(self, info: dict[str, Any], kind: str) -> None:
        if not info["short"]:
            self.funds_label.hide()
            return
        what = "الخزنة" if kind == "treasury" else "الحساب البنكي"
        if self.service.can_overdraw():
            self.funds_label.setText(f"⚠️ رصيد {what} «{info['source_name']}» مش هيكفي — معاك صلاحية «من غير رصيد» "
                                     "فهتتسأل وقت الترحيل.")
            self.funds_label.setStyleSheet(WARN_STYLE)
        else:
            self.funds_label.setText(f"✖ رصيد {what} «{info['source_name']}» مش هيكفي — الترحيل ممنوع "
                                     "(محتاج صلاحية «من غير رصيد»).")
            self.funds_label.setStyleSheet(BLOCK_STYLE)
        self.funds_label.show()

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
        for key in ("amount", "source", "month"):
            self.kpi_values[key].setText("—")
            self.kpi_values[key].setStyleSheet(VALUE_STYLE)
            self._kpi_note(key, "")
        self.funds_label.hide()
        if not keep_entry:
            self.entry_table.setRowCount(0)
            self.entry_label.setText("")
            self.entry_label.setStyleSheet("")
            self.entry_box.setTitle("القيد اللي هيتعمل لما يترحّل")

    def _refresh_entry(self, data: dict[str, Any], posted: bool) -> None:
        rows: list[dict[str, Any]] = []
        error = ""
        if posted:
            self.entry_box.setTitle("القيد المرحّل")
            entry = self.service.entry_for(int(self.current_id)) if self.current_id is not None else None
            for line in (entry or {}).get("lines") or []:
                rows.append({"account": f"{line['account_code']} {line['account_name']}{self._fc_note(line)}",
                             "project": line.get("project_code") or "", "debit": line["debit"],
                             "credit": line["credit"]})
        else:
            self.entry_box.setTitle("القيد اللي هيتعمل لما يترحّل")
            preview, error = self._preview(data)
            for line in preview:
                rows.append({"account": f"{line['account_code']} {line['account_name']}{self._fc_note(line)}",
                             "project": line.get("project_code") or "", "debit": line["debit"],
                             "credit": line["credit"]})
        self.entry_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            self.entry_table.setItem(r, E_ACCOUNT, QTableWidgetItem(row["account"]))
            self.entry_table.setItem(r, E_PROJECT, QTableWidgetItem(row["project"] or "—"))
            for c, key in ((E_DEBIT, "debit"), (E_CREDIT, "credit")):
                item = QTableWidgetItem(money(row[key]) if row[key] else "")
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
                self.entry_table.setItem(r, c, item)
        if error:
            self.entry_label.setText(f"✖ {error}")
            self._paint_entry(False)
        elif rows:
            d = sum((Decimal(r["debit"]) for r in rows), Decimal("0"))
            c = sum((Decimal(r["credit"]) for r in rows), Decimal("0"))
            prefix = f"{ltr(expense_label(self.current_record or {}))} · " if posted else ""
            self.entry_label.setText(f"✔ {prefix}متوازن · مدين {ltr(money(d))} = دائن {ltr(money(c))}")
            self._paint_entry(d == c)
        else:
            self.entry_label.setText("")
            self.entry_label.setStyleSheet("")

    @staticmethod
    def _fc_note(line: dict[str, Any]) -> str:
        if not line.get("currency_code") or line.get("amount_fc") in (None, ""):
            return ""
        return f"  ({ltr(money(line['amount_fc']))} {line['currency_code']} × {ltr(rate_text(line.get('fx_rate')))})"

    def _paint_entry(self, ok: bool) -> None:
        fg, bg, bd = (OK_COLOR, "#ECFDF3", "#B7E4C7") if ok else (BAD, "#FEE2E2", "#FECACA")
        self.entry_label.setStyleSheet(f"color:{fg}; background:{bg}; border:1px solid {bd}; border-radius:6px; "
                                       "padding:6px 10px; font-weight:900;")

    # ---- الأوضاع ----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.date_edit, self.type_edit, self.type_find, self.source_kind, self.source_edit,
                self.source_find, self.amount_edit, self.vat_check, self.rate_edit, self.payee_edit,
                self.description, self.receipt_no, self.mode_combo]

    def _is_editable_record(self) -> bool:
        rec = self.current_record or {}
        return rec.get("status") == "draft" and rec.get("year_status") != "closed"

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        editing = mode in EDITING
        if not editing:
            rec = self.current_record or {}
            self.edit_button.setEnabled(self.edit_button.isEnabled() and self._is_editable_record())
            self.delete_button.setEnabled(self.delete_button.isEnabled() and self._is_editable_record()
                                          and not rec.get("expense_no"))
        self.find_button.setEnabled(not editing)                    # البحث بيتقفل وانت بتعدّل (احفظ أو الغي الأول)
        self._sync_rate_enabled()
        self._sync_project_enabled()
        self._refresh_allocations()
        if hasattr(self, "entry_table"):
            self._changed()

    def update_extra_buttons(self) -> None:
        rec = self.current_record or {}
        editing = self.mode in EDITING
        year_open = rec.get("year_status") != "closed"
        self.post_button.setEnabled(self.can("post") and (
            (editing and self.can("save")) or
            (not editing and self.current_id is not None and year_open and rec.get("status") == "draft")))
        self.unpost_button.setEnabled(self.can("unpost") and not editing and self.current_id is not None
                                      and year_open and rec.get("status") == "posted")

    def new_record(self) -> None:
        self._load_choices()
        super().new_record()
        if self.mode != "new":
            return
        self.date_edit.setDate(_qdate(dt.date.today()))
        self.number_edit.setText("بيتاخد مع الترحيل")
        self._show_status(None)
        self._allocs, self._split, self._split_for, self._note, self._tax_code_id = [], "equal", None, "", None
        self._set_lookups()
        rows = self._source_rows("treasury")
        if rows:
            self.source_edit.set_value(rows[0][0])
        self._set_rate_from_table()
        self._show_type_note()
        self.set_mode("new")
        self.type_edit.setFocus()

    def edit_record(self) -> None:
        if self.current_id is None or not self.can("edit"):
            return
        self._load_choices()
        super().edit_record()                                      # بيجيب المصروف من جديد
        if self.mode == "edit" and not self._is_editable_record():  # جهاز تاني رحّله في الوقت ده
            self.load(self.current_id)
            messages.warn(self, "تعديل", "المصروف ده مرحّل — الغي ترحيله الأول عشان تعدّله.")

    # ---- الترحيل / إلغاء الترحيل --------------------------------------------------
    def _confirm_post(self, data: dict[str, Any]) -> bool:
        """قبل الترحيل: الرصيد مش مكفي (ممنوع من غير الصلاحية · بيها سؤال) + تحذير «ممكن يكون متكرر»."""
        if not self.can_view_now():
            return False
        try:
            state = self.service.funds_state(data)
            warnings = self.service.warnings(data, expense_id=self.current_id)
        except Exception:  # noqa: BLE001 - الترحيل نفسه هيطلّع الغلط
            return True
        if state is not None:
            if state["blocked"]:
                messages.warn(self, "✖ الرصيد مش مكفي",
                              f"{state['message']}\n\nمالكش صلاحية «من غير رصيد» على المصروفات — الترحيل ممنوع.")
                return False
            if not messages.ask_yes_no(self, "⚠️ الرصيد مش مكفي", f"{state['message']}\n\nتكمّل الترحيل؟"):
                return False
        if warnings and not messages.ask_yes_no(self, "⚠️ تنبيه", "\n".join(warnings) + "\n\nتكمّل الترحيل؟"):
            return False
        return True

    def post_expense(self) -> None:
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
            if not messages.ask_yes_no(self, "ترحيل", "هيتحفظ المصروف ويترحّل بقيد — بعد الترحيل مايتعدّلش غير "
                                                       "بـ «إلغاء الترحيل». تكمّل؟"):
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
            if not messages.ask_yes_no(self, "ترحيل", f"ترحيل المصروف {expense_label(rec)}؟"):
                return
            try:
                self.service.post(int(self.current_id), expected_version=self.current_version)
            except Exception as exc:  # noqa: BLE001
                self.report_error("تعذّر الترحيل", exc)
                return
        self._after_action()
        messages.info(self, "تم الترحيل",
                      f"اترحّل المصروف برقم {ltr((self.current_record or {}).get('expense_no'))}.")

    def unpost_expense(self) -> None:
        if not self.unpost_button.isEnabled() or self.current_id is None:
            return
        label = expense_label(self.current_record or {})
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"قيد المصروف {label} هيتمسح والمصروف هيرجع مسودة (برقمه) وتقدر تعدّله. تكمّل؟"):
            return
        try:
            self.service.unpost(int(self.current_id), expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر إلغاء الترحيل", exc)
            return
        self._after_action()
        messages.info(self, "تم", f"المصروف {label} رجع مسودة — دوس «تعديل» عشان تعدّله.")

    def _after_action(self) -> None:
        self.refresh_list()
        if not self.load(self.current_id):
            self.show_empty()
        self.record_saved.emit(self.current_id)

    # ---- البحث (نافذة منبثقة) والتصدير ---------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        """القايمة اللي ورا مستخبية (البحث بقى بزرار «🔍 بحث») — مفيش استعلام على الفاضي."""
        return []

    def open_lookup(self) -> None:
        """«🔍 بحث» (أو F1): نافذة بكل المصروفات ← تختار صف ← «اختيار» ← المصروف ينزل في الشاشة."""
        if self.mode in EDITING:
            return
        try:
            dialog = ExpenseSearchDialog(self.service, self.format_cell, self)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر البحث", exc)
            return
        if dialog.exec() and dialog.selected_id is not None:
            self.load(dialog.selected_id)

    def export_excel(self) -> None:
        """تصدير كل المصروفات (من غير فلتر) لإكسل."""
        owner = self.export_owner()
        if not self.can("export"):
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self.TITLE}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            rows = self.service.list_expenses(None, None, page_size=None)
            export_rows_to_excel(Path(path), self.TITLE, self.COLUMNS, rows, self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر {len(rows):,} مصروف.")

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if key == "expense_no":
            return value or f"مسودة {row.get('draft_no')}"
        if key == "total_amount":
            code = row.get("currency_code")
            return money(value) + (f" {code}" if code and code != self._base() else "")
        if key == "status":
            return "مرحّل" if value == "posted" else "مسودة"
        if key in ("description", "payee", "source_name"):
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
        self.status_label.setText(text)
        self.status_label.setStyleSheet(BADGE.format(bg=bg, fg=fg, bd=bd))
        note = ""
        if record.get("year_status") == "closed":
            note = f"🔒 السنة المالية {record['year_code']} مقفولة — المصروف ده مايتعدّلش ولا يتلغى ترحيله."
        elif record["status"] == "posted" and record.get("posted_by_name"):
            when = record["posted_at"].astimezone().strftime("%d/%m/%Y %H:%M") if record.get("posted_at") else ""
            note = f"✔ اترحّل بواسطة {ltr(record['posted_by_name'])} — {ltr(when)}"
        self.year_note.setText(note)
        self.year_note.setStyleSheet(f"color:{'#5B21B6' if record.get('year_status') == 'closed' else MUTED}; "
                                     "font-weight:800;")

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_expense(int(record_id))

    def fill_form(self, record: dict) -> None:
        self._filling = True
        try:
            self.number_edit.setText(record.get("expense_no") or
                                     f"مسودة {record.get('draft_no')} — الرقم الرسمي بيتاخد مع الترحيل")
            self.date_edit.setDate(_qdate(record["expense_date"]))
            self.amount_edit.setText(money(record.get("amount")))
            self.vat_check.setChecked(record.get("tax_code_id") is not None)
            self.payee_edit.setText(record.get("payee") or "")
            self.description.setText(record.get("description") or "")
            self.receipt_no.setText(record.get("receipt_no") or "")
            self._show_status(record)
        finally:
            self._filling = False
        self._tax_code_id = record.get("tax_code_id")
        multi = record.get("alloc_mode") == "multi"
        self._allocs = ([{**a, "amount": Decimal(a["amount"])} for a in record.get("allocations") or []]
                        if multi else [])
        self._split = (record.get("split_method") or "manual") if multi else "equal"
        self._split_for = Decimal(record["amount"])
        self._note = ""
        self._set_lookups(record)
        self._show_type_note()
        self._sync_rate_enabled()
        self._sync_project_enabled()
        self._refresh_allocations()
        self._changed()

    def clear_form(self) -> None:
        self._filling = True
        try:
            for edit in (self.number_edit, self.amount_edit, self.payee_edit, self.description, self.receipt_no):
                edit.clear()
            self.vat_check.setChecked(False)
            self.date_edit.setDate(_qdate(dt.date.today()))
            self.status_label.setText("")
            self.status_label.setStyleSheet("")
            self.year_note.setText("")
        finally:
            self._filling = False
        self._allocs, self._split, self._split_for, self._note, self._tax_code_id = [], "equal", None, "", None
        self._set_lookups()
        self._show_type_note()
        self._sync_rate_enabled()
        self._sync_project_enabled()
        self._refresh_allocations()
        if hasattr(self, "entry_table"):
            self._clear_side()

    def collect(self) -> dict:
        self.date_edit.require_valid()
        return self._data()

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.service.save_draft(None if record_id is None else int(record_id), payload,
                                       expected_version=self.current_version)

    def delete_record(self, record_id: Any) -> None:
        self.service.delete_expense(int(record_id), expected_version=self.current_version)


class ExpenseSearchDialog(QDialog):
    """«🔍 بحث» في المصروفات: كل الإدخالات (من غير فلتر تاريخ في الأول) + فلتر حالة وكلمة + صفحات ←
    تدوس على صف ← «اختيار» (أو دبل كليك / Enter) ← المصروف بينزل في الشاشة.

    (شاشة صرف نسب المهندسين بتورثها: الثوابت والدوال ``counts / rows / summary / colors`` بس بتتغيّر.)"""

    TITLE = "المصروفات"
    COLUMNS = ExpensesScreen.COLUMNS
    STRETCH = "description"                                    # العمود اللي بياخد باقي العرض
    STATUSES = (("الكل", "all"), ("مسودات", "draft"), ("مرحّلة", "posted"))
    PLACEHOLDER = "🔍 رقم المصروف أو النوع أو البيان أو المستلم أو رقم الإيصال…"
    CHOOSE_TIP = "ينزّل المصروف المحدد في الشاشة (تعدّله أو تحذفه)"
    SIZE = (1080, 580)

    def counts(self, *args: Any) -> dict[str, Any]:
        return self.service.count_expenses(*args)

    def rows(self, *args: Any) -> list[dict]:
        return self.service.list_expenses(*args, page=self.page, page_size=PAGE_SIZE)

    def summary(self, c: dict[str, Any]) -> str:
        return (f"{c['total']:,} مصروف · مسودة {c['drafts']:,} · مرحّل {c['posted']:,} "
                f"({money(c['posted_amount'])} جنيه)")

    def colors(self, row: dict) -> dict[str, str]:
        return {"status": OK_COLOR if row.get("status") == "posted" else DRAFT_COLOR, "total_amount": EXPENSE_COLOR}

    def __init__(self, service: Any, formatter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.selected_id: Any = None
        self.page = 1
        self.pages = 1
        self.setWindowTitle(f"🔍 بحث — {self.TITLE}")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(*self.SIZE)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.all_dates = QCheckBox("كل التواريخ")
        self.all_dates.setChecked(True)
        self.all_dates.setToolTip("شيل العلامة عشان تحدد فترة")
        today = dt.date.today()
        self.date_from, self.date_to = DateEdit(), DateEdit()
        for edit, value in ((self.date_from, today.replace(month=1, day=1)), (self.date_to, today)):
            edit.setLayoutDirection(Qt.LeftToRight)                 # قبل الشكل: من غيرها Qt بيعكسه لسنة/شهر/يوم
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
            edit.setEnabled(False)
        self.status = QComboBox()
        for text, value in self.STATUSES:
            self.status.addItem(text, value)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText(self.PLACEHOLDER)
        self.keyword.setClearButtonEnabled(True)
        top.addWidget(self.all_dates)
        for widget, label in ((self.date_from, "من"), (self.date_to, "إلى"), (self.status, "الحالة")):
            top.addWidget(QLabel(label))
            top.addWidget(widget)
        top.addWidget(self.keyword, 1)
        layout.addLayout(top)
        self.table = DataTable(self.COLUMNS, formatter=formatter)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode([k for k, _t in self.COLUMNS].index(self.STRETCH), QHeaderView.Stretch)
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
        self.choose_button.setToolTip(self.CHOOSE_TIP)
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
        self.all_dates.toggled.connect(self._on_all_dates)
        for edit in (self.date_from, self.date_to):
            edit.dateChanged.connect(lambda _d: self._go(1))
        self._go(1)
        self.keyword.setFocus()

    def _on_all_dates(self, checked: bool) -> None:
        self.date_from.setEnabled(not checked)
        self.date_to.setEnabled(not checked)
        self._go(1)

    def _args(self) -> tuple:
        if self.all_dates.isChecked():
            return None, None, self.status.currentData(), self.keyword.text().strip()
        self.date_from.require_valid()
        self.date_to.require_valid()
        return (_pydate(self.date_from.date()), _pydate(self.date_to.date()), self.status.currentData(),
                self.keyword.text().strip())

    def _go(self, page: int) -> None:
        try:
            counts = self.counts(*self._args())
            self.pages = max(1, -(-counts["total"] // PAGE_SIZE))
            self.page = min(max(1, page), self.pages)
            rows = self.rows(*self._args())
        except Exception as exc:  # noqa: BLE001
            self.table.set_rows([])
            self.count.clear()
            messages.show_error(self, "تعذّر البحث", exc)
            return
        self.table.set_rows(rows)
        cols = [k for k, _t in self.COLUMNS]
        for r, row in enumerate(rows):
            for key, color in self.colors(row).items():
                self.table.item(r, cols.index(key)).setForeground(QColor(color))
        self.table.clearSelection()                                 # «اختيار» بيستنى لحد ما تدوس على صف
        self.count.setText(f"{self.summary(counts)} · صفحة {self.page} من {self.pages}")
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < self.pages)
        self._sync_choose()

    def _sync_choose(self) -> None:
        self.choose_button.setEnabled(self.table.current_id() is not None and bool(self.table.selectedItems()))

    def _choose(self) -> None:
        if not valid_input_dates(self):
            return
        if not self.table.selectedItems():
            return
        record_id = self.table.current_id()
        if record_id is None:
            return
        self.selected_id = record_id
        self.accept()
