"""شاشة «الجرد والتسويات» — النموذج 1 من mockups/phase6/05_count_cost_split.html (اختيار المستخدم 2026-12-24)، بترتيب شاشة
التحويلات.

```
[جرد جديد][تعديل][حفظ مسودة][ترحيل ✔][إلغاء الترحيل][حذف][إلغاء][🔍 بحث][تحديث][ورقة العدّ][استيراد الفعلي][خروج]   (عرض)
┌ رقم الجرد · التاريخ · المخزن · النوع · ملاحظات · ☐ غير المعدود = صفر · ☐ إخفاء الدفتري                      [الحالة] ┐
┌ 🔍 · [الكل][فيها فرق][لم تُعدّ][⚠ تحتاج توزيعًا] · [✔ الباقي مطابق] · النوع · [＋ صنف غير موجود في الدفتر] ┐ ┌ المراجعة ──┐
│ الكود │ الصنف │ النوع │ الوحدة │ الدفتري │ الفعلي │ الفرق │ سعر التكلفة │ قيمة الفرق                │ │ 📒 القيد   │
└───────────────────────────────────────────────────────────────────────────────────────────────┘ └────────────┘
┌ 🏷 الصنف المحدد: الدفتري · الفعلي · الفرق · قيمة الفرق ┐ ┌ 💰 توزيع الفرق على أسعار التكلفة ──────────────────┐
└───────────────────────────────────────────────────┘ └──────────────────────────────────────────────────┘
```
* «الفعلي» بيتكتب في الجدول (Tab / Enter للصنف اللي بعده) أو في كارت الصنف (Enter ← خانات التوزيع ← الصنف اللي بعده).
* **التوزيع** (``CostSplitPanel``): الصنف اللي ليه أكتر من سعر بيتوزّع فرقه عليها والمتبقي لازم يبقى صفر · السعر الوحيد والصنف
  اللي رصيده هيبقى صفر لوحدهم (``line_state`` في الخدمة). سعر واحد للفرق كله = ``unit_cost`` فبيمشي مع العدّ لو اتغيّر، والموزّع
  على كذا سعر = ``costs`` وبيتلغي لو «الفعلي» اتغيّر.
* «تسوية مباشرة» (نوع): الجدول بيبقى سطور بتتضاف — الكمية ± والسبب.
* «حفظ مسودة» بيبعت السطور اللي اتغيّرت بس (كل سطر بإصداره — كذا جهاز يعدّوا نفس الجرد).
* اللي مالوش «إظهار الدفتري» بيعدّ أعمى (من غير الدفتري والفروق والأسعار والكروت اللي تحت) · واللي بيعرض أو بيرحّل بس من غير
  «إظهار التكلفة والربح» بيشوف الكميات من غير السعر والقيمة · «ورقة العدّ» إكسل و«استيراد الفعلي» منها.
* «ورقة العدّ» بسطر لكل سعر تكلفة: المكتوب قصاد كل سعر ← إجمالي الصنف وتوزيع فرقه لوحدهم (``split_counts``)، والسعر الفاضي
  يفضل برصيده. الأعمى والمخزن الوهمي: سطر للصنف من غير أسعار.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.services.errors import BusinessError, ConcurrentEditError
from app.services.stock_count_service import (
    COUNT_TYPES,
    REASONS,
    ZERO,
    StockCountService,
    count_label,
    counts_of,
    line_state,
    parse_adjust,
    parse_cost,
    parse_counted,
    split_counts,
)
from app.services.stock_ledger_service import KINDS, fmt_qty
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen
from app.ui.common.cost_entry import NEED_BG, cost_qss
from app.ui.common.cost_panel import Caption, cost_text
from app.ui.common.cost_split_panel import CostSplitPanel, signed
from app.ui.common.data_table import default_format
from app.ui.common.document_style import QSS as INVOICE_QSS
from app.ui.common.document_style import _date_edit, _pydate, _qdate, button_qss, money, num
from app.ui.common.line_entry import LineEntryMixin
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.review_card import ReviewCardMixin
from app.ui.dialogs.document_search_dialog import DocumentSearchDialog
from app.ui.screens.journal_entries_screen import ltr
from app.ui.screens.vouchers_screen import BAD, OK_COLOR

QSS = cost_qss(INVOICE_QSS.replace("purchaseInvoiceScreen", "countScreen")) + """
QLabel#bigNumber { font-size:17px; font-weight:900; color:#111827; }
QLineEdit#bigCount { min-height:32px; max-height:36px; font-size:18px; font-weight:900; background:#FFFBEB; }
QLineEdit#bigCount:read-only { background:#F4F6F9; }
"""
WARN = "#B45309"
INPUT_BG = QColor("#FFFBEB")
CARDS_HEIGHT = 178
ROW_CHIPS = (("all", "الكل"), ("diff", "فيها فرق"), ("un", "لم تُعدّ"), ("need", "⚠ تحتاج توزيعًا"))
KIND_COLORS = {"invoice": "#087443", "statement": "#92400E"}
# أعمدة جدول العدّ
C_CODE, C_NAME, C_KIND, C_UNIT, C_BOOK, C_COUNT, C_DIFF, C_REASON, C_COST, C_VALUE = range(10)
HEADERS = ["الكود", "الصنف", "النوع", "الوحدة", "الدفتري", "الفعلي", "الفرق", "السبب", "سعر التكلفة", "قيمة الفرق"]
NUM_COLS = (C_BOOK, C_COUNT, C_DIFF, C_COST, C_VALUE)
BOOK_COLS, COST_COLS = (C_BOOK, C_DIFF), (C_COST, C_VALUE)
NO_STATE: dict[str, Any] = {"state": "none", "diff": None, "after": None, "costs": [], "cost": None, "value": ZERO,
                            "need_cost": False, "clears": False, "error": "", "warning": "", "auto": False, "left": ZERO,
                            "need": False, "entered": False}


def _signed_money(value: Decimal) -> str:
    return ("+" if value > 0 else "") + money(value)


def _left(state: dict[str, Any]) -> Decimal:
    """اللي لسه من الفرق من غير سعر تكلفة."""
    return (state["diff"] or ZERO) - sum((c["qty"] for c in state["costs"]), ZERO)


class _NumberDelegate(QStyledItemDelegate):
    """الأرقام من الشمال لليمين: من غيره «-7» بتبان «7-» في الشاشة العربي."""

    def initStyleOption(self, option, index) -> None:  # noqa: ANN001, N802 - Qt
        super().initStyleOption(option, index)
        option.direction = Qt.LeftToRight


class _CountGrid(QTableWidget):
    """Tab / Enter بينقلوا للسطر اللي بعده في الخانة اللي بتتكتب (زي الإكسل)."""

    edit_column = C_COUNT

    def _editable(self, r: int) -> bool:
        item = self.item(r, self.edit_column)
        return not self.isRowHidden(r) and item is not None and bool(item.flags() & Qt.ItemIsEditable)

    def step(self, forward: bool = True) -> bool:
        here = self.currentRow()
        rows = range(here + 1, self.rowCount()) if forward else range(here - 1, -1, -1)
        row = next((r for r in rows if self._editable(r)), None)
        if row is None:
            return False
        self.setCurrentCell(row, self.edit_column)
        self.scrollToItem(self.item(row, self.edit_column))
        return True

    def keyPressEvent(self, event) -> None:  # noqa: ANN001 - Qt
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
            if self.step(True):
                return
        super().keyPressEvent(event)

    def closeEditor(self, editor, hint) -> None:  # noqa: ANN001 - Qt
        here = self.indexAt(editor.geometry().center()).row() == self.currentRow()
        super().closeEditor(editor, QAbstractItemDelegate.NoHint)
        if not here:                                  # المستخدم راح لسطر تاني والخلية مفتوحة: Qt بيبعت نفس إشارة Enter
            return
        if hint in (QAbstractItemDelegate.EditNextItem, QAbstractItemDelegate.SubmitModelCache):
            self.step(True)
        elif hint == QAbstractItemDelegate.EditPreviousItem:
            self.step(False)


class StockCountsScreen(ReviewCardMixin, LineEntryMixin, BaseScreen):
    MODULE = "inv"
    TARGET = "stock_counts"
    TITLE = "الجرد والتسويات"
    ICON = "🧮"
    FORM_TITLE = "جرد"
    NEW_TEXT = "جرد جديد"
    EXIT_LAST = True
    TOTAL_CAPTION = "صافي الفروق"
    LOCKED_YEAR_NOTE = "لا يمكن تعديل الجرد ولا إلغاء ترحيله."

    _direct_grid = False                                          # الجدول معروض بشكل «تسوية مباشرة»
    _painted = False                                              # الجدول محسوب على وضع التعديل ولا العرض

    def __init__(self, service: StockCountService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or StockCountService()
        self.row_filter = "all"
        self._choices: dict[str, Any] = {"warehouses": [], "items": []}
        self._whs: dict[int, dict[str, Any]] = {}
        self._filling = False
        self.rows: list[dict[str, Any]] = []
        self._states: list[dict[str, Any]] = []
        self._dirty: set[tuple[int, str]] = set()
        self._sel = -1
        self._review: dict[str, Any] | None = None
        self._sheet_key: tuple | None = None                     # (المخزن، التاريخ، النوع) اللي الجدول محسوب عليهم
        self._read_access()
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._refresh_review)
        super().__init__(parent)
        for button, text in ((self.save_button, "حفظ مسودة"), (self.export_button, "ورقة العدّ")):
            button.setText(text)
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(text) + 30)
        self.export_button.setToolTip("أصناف الجرد في ملف إكسل: يُطبع للعدّ عليه، أو يُكتب فيه «الفعلي» ثم يُستورد")

    def _read_access(self) -> None:
        self._show_book = self.service.can_show_book()
        self._see_cost = self.service.can_see_cost_price()

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        box.setTitle("")
        box.setStyleSheet("QGroupBox { border:none; margin:0; padding:0; background:transparent; }")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 6, 12, 8)
        layout.setSpacing(4)
        self.number_edit = QLineEdit()
        self.number_edit.setReadOnly(True)
        self.number_edit.setFixedWidth(132)
        self.number_edit.setToolTip("الرقم الرسمي (SC-2026-00001) يصدر مع أول ترحيل — وللمسودة رقم مؤقت")
        self.date_edit = _date_edit()
        self.date_edit.setFixedWidth(112)
        self.date_edit.setToolTip("يُحسب الرصيد الدفتري في نهاية هذا اليوم")
        self.date_edit.dateChanged.connect(self._on_date)
        self.warehouse = QComboBox()
        self.warehouse.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.warehouse.setMinimumWidth(150)
        self.warehouse.currentTextChanged.connect(self.warehouse.setToolTip)
        self.warehouse.currentIndexChanged.connect(self._on_warehouse)
        self.type_combo = QComboBox()
        self.type_combo.setFixedWidth(128)
        for code, name in COUNT_TYPES.items():
            if code != "direct" or self._show_book:              # التسوية المباشرة محتاجة الدفتري
                self.type_combo.addItem(name if code == "direct" else f"جرد {name}", code)
        self.type_combo.setToolTip("دوري / سنوي / جزئي: تصنيف للتقارير · تسوية مباشرة: كمية ± بسبب، بدون جرد")
        self.type_combo.currentIndexChanged.connect(self._on_type)
        self.description = QLineEdit()
        self.description.setMaxLength(500)
        self.description.setPlaceholderText("اختياري (مثل: جرد آخر الشهر)")
        self.zero_check = QCheckBox("غير المعدود = صفر")
        self.zero_check.setToolTip("جرد شامل: كل صنف له رصيد في المخزن ولم يُكتب له «الفعلي» يُحسب صفرًا، ويُسجَّل عجزًا بكل رصيده")
        self.zero_check.toggled.connect(self._on_zero)
        self.blind_check = QCheckBox("إخفاء الدفتري")
        self.blind_check.setToolTip("جرد أعمى: العدّ بدون ظهور الرصيد الدفتري والفروق")
        self.blind_check.toggled.connect(self._on_blind)
        self.status_label = QLabel("")
        row = self._entry_row([(self._field("رقم الجرد", self.number_edit), 0),
                               (self._field("تاريخ الجرد *", self.date_edit), 0),
                               (self._field("المخزن *", self.warehouse), 4), (self._field("النوع", self.type_combo), 0),
                               (self._field("ملاحظات", self.description), 5), (self.zero_check, 0), (self.blind_check, 0),
                               (self.status_label, 0)], 10)
        for widget in (self.zero_check, self.blind_check, self.status_label):
            row.setAlignment(widget, Qt.AlignBottom)
        layout.addLayout(row)
        self.year_note = QLabel("")
        self.year_note.setWordWrap(True)
        self.year_note.hide()
        layout.addWidget(self.year_note)
        outer.addWidget(card)

    def _build_bar(self) -> QHBoxLayout:
        """البحث والفلاتر فوق الجدول، وإضافة صنف."""
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.row_search = QLineEdit()
        self.row_search.setPlaceholderText("🔍 كود الصنف أو اسمه…")
        self.row_search.setMinimumWidth(150)
        self.row_search.textChanged.connect(self._apply_filter)
        bar.addWidget(self.row_search, 1)
        self.row_buttons = QButtonGroup(self)
        for key, text in ROW_CHIPS:
            chip = QPushButton(text)
            chip.setObjectName("tabChip")
            chip.setCheckable(True)
            chip.setChecked(key == "all")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setProperty("value", key)
            self.row_buttons.addButton(chip)
            bar.addWidget(chip)
        self.need_chip = self.row_buttons.buttons()[-1]
        self.need_chip.setStyleSheet(f"QPushButton#tabChip:!checked {{ background:#FFF7ED; color:{WARN}; "
                                     "border-color:#FDBA74; }")
        self.row_buttons.buttonClicked.connect(self._on_row_filter)
        self.fill_button = QPushButton("✔ الباقي مطابق")
        self.fill_button.setToolTip("كل صنف لم يُعدّ بعد يأخذ رصيده الدفتري (الفعلي = الدفتري)")
        self.fill_button.clicked.connect(self.fill_matching)
        self.item_edit = LookupEdit("اكتب كود الصنف أو اسمه…")
        self.item_edit.returnPressed.connect(self._after_item)
        self.item_button = self._small_button("🔍", self._find_item, "بحث عن صنف")
        self.add_kind = QComboBox()
        for value, text in KINDS.items():
            self.add_kind.addItem(text, value)
        self.add_kind.setToolTip("نوع بضاعة الصنف المضاف: فاتورة أو بيان")
        self.add_kind.setFixedWidth(84)
        self.add_button = QPushButton("＋ صنف غير موجود في الدفتر")
        self.add_button.clicked.connect(self._on_add)
        for button in (self.fill_button, self.add_button):
            button.setStyleSheet(button_qss("white"))
            button.setFixedHeight(30)
        bar.addWidget(self.fill_button)
        bar.addWidget(self.item_edit, 3)
        for widget in (self.item_button, self.add_kind, self.add_button):
            bar.addWidget(widget)
        return bar

    def _build_lines(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(7)
        layout.addLayout(self._build_bar())
        self.grid = grid = _CountGrid(0, len(HEADERS))
        grid.setHorizontalHeaderLabels(HEADERS)
        grid.verticalHeader().setVisible(False)
        grid.verticalHeader().setDefaultSectionSize(30)
        grid.setSelectionMode(QAbstractItemView.SingleSelection)
        grid.setSelectionBehavior(QAbstractItemView.SelectRows)
        grid.setEditTriggers(QAbstractItemView.AllEditTriggers)
        grid.setMinimumHeight(140)
        header = grid.horizontalHeader()
        header.setMinimumSectionSize(48)
        header.setSectionResizeMode(C_NAME, QHeaderView.Stretch)
        for c, width in ((C_CODE, 95), (C_KIND, 62), (C_UNIT, 70), (C_BOOK, 90), (C_COUNT, 90), (C_DIFF, 90),
                         (C_REASON, 120), (C_COST, 118), (C_VALUE, 108)):
            grid.setColumnWidth(c, width)
        self._numbers = _NumberDelegate(grid)
        for c in (C_BOOK, C_COUNT, C_DIFF, C_VALUE):
            grid.setItemDelegateForColumn(c, self._numbers)
        grid.itemChanged.connect(self._on_item_changed)
        grid.currentCellChanged.connect(self._on_current)
        grid.cellClicked.connect(self._on_clicked)
        layout.addWidget(grid, 1)
        return card

    def _build_item_card(self) -> QFrame:
        card, layout, head = self._card("🏷 الصنف المحدد")
        card.setFixedWidth(400)
        self.item_title = Caption()
        head.insertWidget(1, self.item_title, 100)                # الاسم الطويل بيتقصّر، وكامل في التلميح
        self.qty_edit = QLineEdit()
        self.qty_edit.setObjectName("bigCount")
        self.qty_edit.setFixedWidth(112)
        self.qty_edit.setAlignment(Qt.AlignCenter)
        self.qty_edit.setLayoutDirection(Qt.LeftToRight)
        self.qty_edit.textEdited.connect(self._on_card_qty)
        self.qty_edit.returnPressed.connect(self._after_qty)
        self.book_label, self.diff_label, self.value_label = QLabel(""), QLabel(""), QLabel("")
        fields = []
        for text, widget in (("الدفتري", self.book_label), ("الفعلي", self.qty_edit), ("الفرق", self.diff_label),
                             ("قيمة الفرق", self.value_label)):
            if widget is not self.qty_edit:
                widget.setObjectName("bigNumber")
                widget.setFixedHeight(32)
            fields.append((self._field(text, widget), 0 if widget is self.qty_edit else 1))
        self.qty_caption = fields[1][0].findChild(QLabel, "fieldLabel")
        self.value_field = fields[3][0]
        layout.addLayout(self._entry_row(fields, 14))
        self.info_label = QLabel("")
        self.info_label.setObjectName("infoLabel")
        self.info_label.setWordWrap(True)
        self.info_label.setAlignment(Qt.AlignTop | Qt.AlignRight | Qt.AlignAbsolute)
        layout.addWidget(self.info_label, 1)
        return card

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        """الرأس فوق · الأصناف والمراجعة · الصنف المحدد وتوزيع الفرق تحت. قايمة الـ Base مخفية (البحث بنافذة لوحده)."""
        self.setObjectName("countScreen")
        self.setStyleSheet(QSS)
        self.split_panel = CostSplitPanel(lambda text: parse_adjust(text, "التوزيع"), lambda text: parse_cost(text, "السعر"))
        self.split_panel.changed.connect(self._on_split)
        self.split_panel.finished.connect(self.next_item)
        self.cards = QWidget()
        cards = QHBoxLayout(self.cards)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(10)
        cards.addWidget(self._build_item_card())
        cards.addWidget(self.split_panel, 1)
        self.cards.setFixedHeight(CARDS_HEIGHT)
        work = QVBoxLayout()
        work.setSpacing(8)
        work.addWidget(form_box)
        work.addLayout(self._entry_row([(self._build_lines(), 1), (self._build_review(), 0)], 10), 1)
        work.addWidget(self.cards)
        content.addLayout(work)
        list_box.setParent(self)
        list_box.hide()
        self._reload_choices()
        self._apply_columns()
        self._show_item()

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.post_button = self._button("ترحيل ✔", "primary", self.post_count)
        self.post_button.setToolTip("يسجّل الفروق في دفتر المخزون والقيد ويصدر الرقم الرسمي — وأثناء التعديل: حفظ ثم ترحيل")
        self.unpost_button = self._button("إلغاء الترحيل", "lock", self.unpost_count)
        self.unpost_button.setToolTip("تُحذف الحركات والقيد ويعود الجرد مسودة برقمه (يشترط أن تكون السنة مفتوحة)")
        self.find_button = self._button("🔍 بحث", "primary", self.open_lookup)
        self.find_button.setToolTip("كل الجرود والتسويات (F1)")
        self.import_button = self._button("استيراد الفعلي", "export", self.import_excel)
        self.import_button.setToolTip("يقرأ عمود «الفعلي» من ورقة العدّ (إكسل) ويضعه في الجدول — ثم «حفظ»")
        self.post_button.setVisible(self.has_action("post"))
        self.unpost_button.setVisible(self.has_action("unpost"))
        self.import_button.setVisible(self.has_action("import"))
        index = layout.indexOf(self.save_button)
        layout.insertWidget(index + 1, self.post_button)
        layout.insertWidget(index + 2, self.unpost_button)
        layout.insertWidget(layout.indexOf(self.refresh_button), self.find_button)
        layout.addWidget(self.import_button)

    # ---- الاختيارات -----------------------------------------------------------
    def _load_choices(self) -> bool:
        """بتتحمّل من جديد مع «جرد جديد» و«تعديل» و«تحديث». ``False`` = فشل التحميل، واللي متحمّل من قبل بيفضل."""
        try:
            self._choices = self.service.choices()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
            return False
        self._whs = {int(w["id"]): w for w in self._choices["warehouses"]}
        return True

    def _fill_add_choices(self) -> None:
        self.item_edit.set_items([(int(i["id"]), i["code"], f"{i['code']} — {i['name']}")
                                  for i in self._choices["items"] if i["is_active"]], None)

    def _fill_header_choices(self, record: dict | None = None) -> None:
        """المخازن (الموقوف بيظهر على الجرد اللي هو عليه بس) — ومخزن الجرد المفتوح لو ``record``."""
        was, self._filling = self._filling, True
        try:
            current = (record or {}).get("warehouse_id", self.warehouse.currentData())
            if record:                                            # اتسجّل على جهاز تاني بعد فتح الشاشة
                self._whs.setdefault(int(current), {
                    "id": int(current), "name_ar": record["warehouse_name"], "is_virtual": record["is_virtual"],
                    "is_active": record["warehouse_active"]})
            self.warehouse.clear()
            for w in self._whs.values():
                if w["is_active"] or w["id"] == current:
                    self.warehouse.addItem(("👻 " if w["is_virtual"] else "") + w["name_ar"] +
                                           ("" if w["is_active"] else " (موقوف)"), w["id"])
            self.warehouse.setCurrentIndex(self.warehouse.findData(current))
        finally:
            self._filling = was

    def _virtual(self) -> bool:
        return bool(self._whs.get(self.warehouse.currentData(), {}).get("is_virtual"))

    def _direct(self) -> bool:
        return self.type_combo.currentData() == "direct"

    def _doc_id(self) -> int | None:
        """الجرد المفتوح (مش «جديد»)."""
        return None if self.mode == "new" or self.current_id is None else int(self.current_id)

    def _blind(self) -> bool:
        return not self._show_book or (self.blind_check.isChecked() and not self._direct())

    @property
    def _input_column(self) -> int:
        return C_DIFF if self._direct_grid else C_COUNT

    # ---- تغيير الرأس -----------------------------------------------------------------
    def _has_entries(self) -> bool:
        return any(self.grid.item(r, self._input_column).text().strip() for r in range(self.grid.rowCount()))

    def _restore_header(self) -> None:
        """المخزن والتاريخ والنوع اللي الجدول محسوب عليهم."""
        warehouse_id, day, count_type = self._sheet_key
        was, self._filling = self._filling, True
        try:
            self.warehouse.setCurrentIndex(self.warehouse.findData(warehouse_id))
            self.date_edit.setDate(_qdate(day))
            if self.type_combo.currentData() != count_type:
                self.type_combo.setCurrentIndex(self.type_combo.findData(count_type))
                self.zero_check.setVisible(count_type != "direct")
        finally:
            self._filling = was

    def _on_warehouse(self, *_args: Any) -> None:
        if self._filling or self.mode not in EDITING:
            return
        key = self._sheet_key
        if key and key[0] != self.warehouse.currentData() and self._has_entries() and not messages.ask_yes_no(
                self, "تغيير المخزن", "تغيير المخزن يمسح العدّ المكتوب. هل تريد المتابعة؟"):
            self._restore_header()
            return
        self._reload_sheet(keep=False)

    def _on_type(self, *_args: Any) -> None:
        direct = self._direct()
        self.zero_check.setVisible(not direct)
        if self._filling:
            return
        if self.mode in EDITING and direct != self._direct_grid:
            if self._has_entries() and not messages.ask_yes_no(
                    self, "تغيير النوع", "التغيير بين «جرد» و«تسوية مباشرة» يمسح ما كُتب. هل تريد المتابعة؟"):
                self._restore_header()
                return
            if self._reload_sheet(keep=False) and direct:
                self.zero_check.setChecked(False)
        elif self._sheet_key is not None:                         # دوري / سنوي / جزئي: نفس الجدول
            self._sheet_key = (*self._sheet_key[:2], self.type_combo.currentData())
        self.update_extra_buttons()
        self._changed()

    def _on_date(self, *_args: Any) -> None:
        if not self._filling and self.mode in EDITING:
            self._reload_sheet(keep=True)                         # الدفتري بتاريخ تاني — اللي اتكتب بيفضل

    def _on_zero(self, *_args: Any) -> None:
        if not self._filling:
            self._refresh_rows()
            self._changed()

    def _on_blind(self, *_args: Any) -> None:
        self._apply_columns()
        self._refresh_rows()
        self._apply_filter()
        self._changed()

    # ---- جدول العدّ --------------------------------------------------------------------
    def _key(self, row: dict[str, Any]) -> tuple[int, str]:
        return int(row["item_id"]), row["stock_kind"]

    def _inputs(self, r: int) -> dict[str, Any]:
        row, combo = self.rows[r], self.grid.cellWidget(r, C_REASON)
        return {"qty": self.grid.item(r, self._input_column).text().strip(), "cost": row["_cost"],
                "costs": tuple((c["cost"], c["qty"]) for c in row["costs"]),
                "reason": combo.currentData() if combo is not None else ""}

    def _current_key(self) -> tuple[int, str] | None:
        return self._key(self.rows[self._sel]) if 0 <= self._sel < len(self.rows) else None

    def _reload_sheet(self, keep: bool, current: tuple[int, str] | None = None) -> bool:
        """يجيب صفوف الجدول من جديد (مخزن / تاريخ / نوع اتغيّر) — ``keep`` = اللي اتكتب يفضل بإصدار السطر اللي
        اتكتب عليه (عدّ جهاز تاني بعده = تعارض). السيرفر واقع ← ``False`` والجدول والرأس يفضلوا زي ما كانوا."""
        edits = {self._key(row): {**self._inputs(r), "row_version": row["row_version"], "bad": row["_bad"],
                                  "texts": row["_texts"]} for r, row in enumerate(self.rows)
                 if self._key(row) in self._dirty} if keep else {}
        wid, day = self.warehouse.currentData(), _pydate(self.date_edit.date())
        ctype = self.type_combo.currentData() or "periodic"
        try:
            rows = self.service.sheet(wid, day, self._doc_id(), ctype)
            have = {self._key(r) for r in rows}
            missing = [key for key in edits if key not in have]
            if wid and missing:
                rows.extend(self.service.item_states(missing, wid, day))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل الأصناف", exc)
            if self._sheet_key is not None:
                self._restore_header()
                return False
            self._fill_grid()
            return False
        self._read_access()
        current = current or self._current_key()
        self.rows, self._sheet_key = rows, (wid, day, ctype)
        self._direct_grid = ctype == "direct"
        self._dirty = set()
        self._fill_grid(edits, current)
        self._changed()
        return True

    def _cell(self, text: str, numeric: bool = False) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        item.setTextAlignment(Qt.AlignCenter if not numeric else Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        return item

    def _make_row(self, r: int, row: dict[str, Any], edit: dict[str, Any] | None = None) -> None:
        """خلايا السطر · ``edit`` = اللي كان مكتوب عليه قبل ما الجدول يتحمّل من جديد."""
        grid, direct = self.grid, self._direct_grid
        saved = row["adjust_qty"] if direct else row["counted_qty"]
        row["_cost"], row["_known"] = num(row["unit_cost"]), None
        row["_bad"], row["_texts"] = "", None                     # رقم غلط في خانة توزيع، والمكتوب في الخانات
        row["_orig"] = {"qty": "" if saved is None else signed(saved) if direct else fmt_qty(saved), "cost": row["_cost"],
                        "costs": tuple((c["cost"], c["qty"]) for c in row["costs"]),
                        "reason": row.get("reason") or ("damaged" if direct else "")}
        now = edit or row["_orig"]
        if edit:
            row["row_version"], row["_bad"], row["_texts"] = edit["row_version"], edit["bad"], edit["texts"]
        row["_cost"], row["costs"] = now["cost"], [{"cost": c, "qty": q} for c, q in now["costs"]]
        name = row["item_name"] + ("" if row.get("item_active", True) else " (موقوف)")
        cells = {C_CODE: ltr(row["item_code"]), C_NAME: name, C_KIND: KINDS[row["stock_kind"]], C_UNIT: row["unit_name"],
                 self._input_column: now["qty"]}
        for c in range(len(HEADERS)):
            grid.setItem(r, c, self._cell(cells.get(c, ""), c in NUM_COLS))
        grid.item(r, C_NAME).setToolTip(name)
        grid.item(r, C_KIND).setForeground(QColor(KIND_COLORS[row["stock_kind"]]))
        if direct:
            combo = QComboBox()
            for code, text in REASONS.items():
                combo.addItem(text, code)
            combo.setCurrentIndex(max(0, combo.findData(now["reason"])))
            combo.currentIndexChanged.connect(lambda _i, w=combo: self._on_reason(w))
            grid.setCellWidget(r, C_REASON, combo)

    def _fill_grid(self, edits: dict | None = None, current: tuple[int, str] | None = None) -> None:
        self._filling = True
        grid = self.grid
        try:
            grid.clearContents()
            grid.setRowCount(0)
            grid.setRowCount(len(self.rows))
            self._states = [dict(NO_STATE) for _ in self.rows]
            for r, row in enumerate(self.rows):
                self._make_row(r, row, (edits or {}).get(self._key(row)))
                self._mark(r)
            self._sel = next((r for r, row in enumerate(self.rows) if self._key(row) == current), 0 if self.rows else -1)
            if self._sel >= 0:
                grid.setCurrentCell(self._sel, self._input_column)
        finally:
            self._filling = False
        self._apply_columns()
        self._refresh_rows()
        self._apply_filter()

    def _apply_columns(self) -> None:
        """أعمدة الجدول والفلاتر والكروت على حسب: جرد / تسوية مباشرة · أعمى ولا لأ · يشوف السعر ولا لأ."""
        direct, blind = self._direct_grid, self._blind()
        grid = self.grid
        grid.horizontalHeaderItem(C_COUNT).setText("بعد التسوية" if direct else "الفعلي")
        grid.horizontalHeaderItem(C_DIFF).setText("التسوية ±" if direct else "الفرق")
        grid.edit_column = self._input_column
        for c in BOOK_COLS:
            grid.setColumnHidden(c, blind and not (direct and c == C_DIFF))
        for c in COST_COLS:
            grid.setColumnHidden(c, blind or not self._see_cost)
        grid.setColumnHidden(C_REASON, not direct)
        grid.setColumnHidden(C_COUNT, direct and blind)
        self.cards.setVisible(not blind)
        self.split_panel.setVisible(self._see_cost)
        self.value_field.setVisible(self._see_cost)
        self.value_box.setVisible(self._see_cost and not blind)
        self.qty_caption.setText("التسوية ±" if direct else "الفعلي")
        self.fill_button.setVisible(not direct and not blind)
        self.blind_check.setVisible(self._show_book and not direct)
        self.item_edit.setVisible(direct)
        self.item_button.setVisible(direct)
        self.add_button.setText("＋ إضافة صنف" if direct else "＋ صنف غير موجود في الدفتر")
        for chip in self.row_buttons.buttons()[:-1]:
            chip.setVisible(not direct and (chip.property("value") != "diff" or not blind))
        if self.row_filter != "all" and self.row_buttons.checkedButton().isHidden():
            self._use_all_rows()

    def _use_all_rows(self) -> None:
        """زرار الفلتر الشغّال اختفى ← «الكل»."""
        self.row_filter = "all"
        self.row_buttons.buttons()[0].setChecked(True)
        self._apply_filter()

    def _style_input(self, item: QTableWidgetItem, on: bool) -> None:
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        item.setFlags(flags | Qt.ItemIsEditable if on else flags)

    def _state(self, r: int, qty: Decimal | None) -> dict[str, Any]:
        """حسبة السطر — نفس حسبة الخدمة (``line_state``). اللي مايشوفش السعر: الكميات بس."""
        row, direct = self.rows[r], self._direct_grid
        book = row.get("book_qty")
        if book is None:                                          # جرد أعمى (من غير صلاحية): مفيش حسبة
            return dict(NO_STATE)
        if row["posted"]:
            diff = row["diff_qty"]
            return {**NO_STATE, "diff": diff, "after": None if diff is None else book + diff, "costs": row["costs"],
                    "state": "none" if diff is None else "match" if not diff else "short" if diff < 0 else "over",
                    "cost": row["cost"], "value": row["value"] or ZERO, "auto": row["auto_zero"]}
        same = self.grid.item(r, self._input_column).text().strip() == row["_orig"]["qty"] and row.get("line_id")
        return line_state(direct=direct, book=book, counted=None if direct else qty, adjust=qty if direct else None,
                          layers=row.get("layers") or (), known=row.get("known_costs") or (),
                          typed_cost=parse_cost(row["_cost"]), split=row["costs"],
                          seen=row.get("seen_book_qty") if same else None,
                          is_virtual=self._virtual() or not self._see_cost,
                          zero_uncounted=self.zero_check.isChecked() and not direct)

    def _update_row(self, r: int) -> None:
        """حسبة السطر (الفرق · السعر · القيمة) من اللي مكتوب، وخلاياه."""
        row, grid, direct = self.rows[r], self.grid, self._direct_grid
        editing = self.mode in EDITING and not row["posted"]
        entry = grid.item(r, self._input_column)
        text = entry.text().strip()
        try:
            qty = (parse_adjust if direct else parse_counted)(text)
            state = self._state(r, qty)
        except BusinessError as exc:
            state = {**NO_STATE, "state": "bad", "error": str(exc)}
        state["entered"] = state["state"] != "bad" and qty is not None
        state["left"] = ZERO if row["posted"] or not self._see_cost or self._virtual() else _left(state)
        state["need"] = bool(state["left"] or row["_bad"])
        self._states[r] = state
        was, self._filling = self._filling, True
        try:
            self._style_input(entry, editing)
            entry.setToolTip(state["error"] if state["state"] == "bad" else "")
            combo = grid.cellWidget(r, C_REASON)
            if combo is not None:
                combo.setEnabled(editing)
            book, diff, value = row.get("book_qty"), state["diff"], state["value"]
            grid.item(r, C_BOOK).setText("" if book is None else fmt_qty(book))
            if direct:
                after = state["after"]
                grid.item(r, C_COUNT).setText("" if diff is None or after is None else fmt_qty(after))
                grid.item(r, C_COUNT).setForeground(QColor(BAD if after is not None and after < 0 else "#111827"))
            else:
                word, color = ("", "#111827") if diff is None else ("مطابق", OK_COLOR) if not diff else (
                    signed(diff), BAD if diff < 0 else OK_COLOR)
                cell = grid.item(r, C_DIFF)
                cell.setText(("⚠ " if state["warning"] or state["auto"] else "") + word)
                cell.setForeground(QColor(color))
                cell.setToolTip(self._note(state)[0])
            word, color = ("⚠ رقم غير صحيح", BAD) if row["_bad"] else self._cost_word(state)
            cell = grid.item(r, C_COST)
            cell.setText(word)
            cell.setForeground(QColor(color))
            cell.setToolTip("\n".join(ltr(f"{cost_text(c['cost'])}: {signed(c['qty'])}") for c in state["costs"]))
            grid.item(r, C_VALUE).setText(_signed_money(value) if value else "")
            grid.item(r, C_VALUE).setForeground(QColor(BAD if value < 0 else OK_COLOR))
            self._paint_row(r)
        finally:
            self._filling = was
        if r == self._sel:
            self._show_item()

    def _cost_word(self, state: dict[str, Any]) -> tuple[str, str]:
        """خلية «سعر التكلفة»: السعر · «سعران» · «⚠ وزّع -2»."""
        if state["left"]:
            return f"⚠ وزّع {ltr(signed(state['left']))}", WARN
        costs = [c["cost"] for c in state["costs"] if c["qty"]]
        if len(costs) < 2:
            return (cost_text(costs[0]) if costs else "—" if state["entered"] else ""), "#374151"
        return ("سعران" if len(costs) == 2 else f"{len(costs)} {'أسعار' if len(costs) < 11 else 'سعرًا'}"), "#374151"

    def _paint_row(self, r: int) -> None:
        """السطر المحتاج توزيع بلون · خانة الكتابة بلون · السطر المفتوح بلون التحديد (لون الخلية بيغطّيه)."""
        state, selected = self._states[r], r == self._sel
        need = not selected and (state["state"] == "bad" or (not self._blind() and (state["need"] or state["error"])))
        editable = self.mode in EDITING and not self.rows[r]["posted"]
        for c in range(len(HEADERS)):
            self.grid.item(r, c).setBackground(
                INPUT_BG if editable and c == self._input_column and state["state"] != "bad" else NEED_BG if need else QBrush())

    def _refresh_rows(self) -> None:
        was, updates = self._sel, self.grid.updatesEnabled()
        self.grid.setUpdatesEnabled(False)
        self._sel = -1                                            # الكارت مرة واحدة في الآخر
        try:
            for r in range(len(self.rows)):
                self._update_row(r)
            self._sel = was
            if 0 <= was < len(self.rows):
                self._paint_quietly(was)
        finally:
            self._sel = was
            self.grid.setUpdatesEnabled(updates)
        self._painted = self.mode in EDITING
        self._show_need()
        self._show_item()

    def _paint_quietly(self, r: int) -> None:
        was, self._filling = self._filling, True
        try:
            self._paint_row(r)
        finally:
            self._filling = was

    def _show_need(self) -> None:
        n = sum(1 for s in self._states if s["need"])
        self.need_chip.setText(f"⚠ تحتاج توزيعًا {n:,}")
        self.need_chip.setVisible(n > 0 and not self._blind())
        if not n and self.need_chip.isChecked():
            self._use_all_rows()

    def _apply_filter(self, *_args: Any) -> None:
        text, mode = self.row_search.text().strip().lower(), self.row_filter
        for r, (row, state) in enumerate(zip(self.rows, self._states)):
            hit = not text or text in str(row["item_code"]).lower() or text in str(row["item_name"]).lower()
            if hit and mode == "diff":
                hit = state["state"] in ("short", "over", "bad")
            elif hit and mode == "un":
                hit = not state["entered"] and not self._direct_grid
            elif hit and mode == "need":
                hit = state["need"]
            self.grid.setRowHidden(r, not hit)

    def _on_row_filter(self, chip: QPushButton) -> None:
        self.row_filter = chip.property("value")
        self._apply_filter()
        if self.row_filter == "need":
            self._go_missing()

    def _mark(self, r: int) -> None:
        key = self._key(self.rows[r])
        if self._inputs(r) != self.rows[r]["_orig"]:
            self._dirty.add(key)
        else:
            self._dirty.discard(key)

    def _row_changed(self, r: int) -> None:
        self._mark(r)
        self._update_row(r)
        self._show_need()
        self._changed()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != self._input_column:
            return
        row = self.rows[item.row()]
        row["costs"], row["_bad"], row["_texts"] = [], "", None   # التوزيع القديم كان على فرق تاني
        self._row_changed(item.row())

    def _on_reason(self, combo: QComboBox) -> None:
        if self._filling:
            return
        r = next((r for r in range(self.grid.rowCount()) if self.grid.cellWidget(r, C_REASON) is combo), None)
        if r is not None:
            self._mark(r)
        self._changed()

    # ---- الصنف المحدد وتوزيع فرقه ---------------------------------------------------------------
    def select_row(self, r: int) -> None:
        self.grid.setCurrentCell(r, self._input_column)
        self.grid.scrollToItem(self.grid.item(r, self._input_column))

    def _on_current(self, r: int, _c: int, _pr: int, _pc: int) -> None:
        if self._filling or r == self._sel or r < 0:
            return
        old, self._sel = self._sel, r
        for row in (old, r):
            if 0 <= row < len(self.rows):
                self._paint_quietly(row)
        self._show_item()

    def _on_clicked(self, r: int, c: int) -> None:
        if c == C_COST and self.mode in EDITING and self._states[r]["need"]:
            self.split_panel.focus_first()

    def _show_item(self) -> None:
        """كارت الصنف المحدد وكارت توزيع فرقه."""
        found = 0 <= self._sel < len(self.rows)
        row = self.rows[self._sel] if found else {}
        state = self._states[self._sel] if found else NO_STATE
        book, diff, value = row.get("book_qty"), state["diff"], state["value"]
        self.item_title.set_full(f"{row['item_name']} · {KINDS[row['stock_kind']]} · {row['unit_name']}" if found else "")
        text = self.grid.item(self._sel, self._input_column).text() if found else ""
        if self.qty_edit.text() != text:
            self.qty_edit.setText(text)
        self.qty_edit.setReadOnly(not found or self.mode not in EDITING or row["posted"])
        self.book_label.setText("" if book is None else fmt_qty(book))
        self.diff_label.setText("" if diff is None else signed(diff))
        self.value_label.setText(_signed_money(value) if value else "")
        for label, number in ((self.diff_label, diff or ZERO), (self.value_label, value)):
            label.setStyleSheet(f"color:{BAD if number < 0 else OK_COLOR if number > 0 else '#111827'};")
        note, color = self._note(state) if found else ("", "")
        self.info_label.setText(note)
        self.info_label.setStyleSheet(f"color:{color};" if color else "")
        self._show_split(row, state)

    @staticmethod
    def _note(state: dict[str, Any]) -> tuple[str, str]:
        if state["error"]:
            return f"✖ {state['error']}", BAD
        if state["warning"]:
            return f"⚠ {state['warning']}", WARN
        if state["auto"]:
            return "⚠ لم يُعدّ — يُحسب صفرًا", WARN
        return {"none": ("لم يُعدّ بعد", "#64748B"), "match": ("✔ مطابق", OK_COLOR), "short": ("عجز", BAD),
                "over": ("زيادة", OK_COLOR)}[state["state"]]

    def _show_split(self, row: dict[str, Any], state: dict[str, Any]) -> None:
        if not row or not self._see_cost or self._blind() or self._virtual() or state["state"] == "bad":
            self.split_panel.load([], {}, None, note="المخزن الوهمي: تُصحَّح الكميات فقط بدون سعر تكلفة."
                                  if row and self._virtual() else "")
            return
        layers, diff = row.get("layers") or [], state["diff"]
        shares = {c["cost"]: c["qty"] for c in state["costs"]}
        closing = any(layer["qty"] < 0 for layer in layers) or bool(row["costs"])
        editable = self.mode in EDITING and not row["posted"] and diff is not None and not state["clears"] \
            and bool(diff or closing)
        if row["posted"]:
            rows = [{"cost": cost, "qty": None} for cost in shares]
        elif editable:
            rows = self._all_costs(row)
        else:
            rows = layers
        auto = editable and bool(diff) and not (state["need_cost"] or row["costs"] or row["_cost"])
        self.split_panel.load(rows, shares, diff, editable=editable, auto=auto, key=self._key(row),
                              texts=row["_texts"] if row["_bad"] and editable else None,
                              note=self._split_note(row, state, closing, auto))

    def _split_note(self, row: dict[str, Any], state: dict[str, Any], closing: bool, auto: bool) -> str:
        if row["posted"]:
            return "" if state["diff"] or state["costs"] else "الصنف مطابق، ولا توجد له حركة."
        if state["diff"] is None:
            return "اكتب كمية التسوية أولًا." if self._direct_grid else "اكتب الكمية الفعلية أولًا ليظهر الفرق."
        if state["clears"]:
            return "الرصيد بعد الجرد صفر، فيُصفَّر رصيد كل سعر تلقائيًا."
        if not state["diff"]:
            return "الصنف مطابق: يمكن إقفال السعر السالب من سعر آخر، والمجموع صفر." if closing else \
                "الصنف مطابق، ولا يوجد فرق للتوزيع."
        if auto:
            return "الفرق كله على سعر التكلفة الوحيد، ولا يحتاج إلى توزيع."
        return ""

    def _all_costs(self, row: dict[str, Any]) -> list[dict[str, Any]]:
        """كل أسعار الصنف (اللي رصيده خلص بصفر) — مرة واحدة لكل صنف. السيرفر واقع ← أسعار المخزن اللي جت مع الجدول."""
        if row["_known"] is None:
            try:
                row["_known"] = self.service.cost_choices(row["item_id"], row["stock_kind"], self.warehouse.currentData(),
                                                          _pydate(self.date_edit.date()))
            except Exception as exc:  # noqa: BLE001
                row["_known"] = row.get("layers") or []
                messages.show_error(self, "تعذّر تحميل أسعار التكلفة", exc)
        return row["_known"]

    def _on_split(self) -> None:
        """التوزيع اتغيّر: الفرق كله على سعر واحد = ``unit_cost`` · غير كده ``costs``."""
        if not 0 <= self._sel < len(self.rows):
            return
        row, panel = self.rows[self._sel], self.split_panel
        known = {c["cost"] for c in self._all_costs(row)}
        row["_known"] = [*row["_known"], *({"cost": tile.cost, "qty": ZERO} for tile in panel.tiles
                                           if tile.cost not in known)]            # السعر الجديد يفضل ظاهر
        row["_bad"], row["_texts"] = panel.error, panel.texts() if panel.error else None
        if not panel.error:
            shares = panel.shares()
            whole = len(shares) == 1 and bool(panel.diff) and not panel.left
            row["_cost"] = num(shares[0]["cost"]) if whole else ""
            row["costs"] = [] if whole else sorted(shares, key=lambda c: c["cost"])
        self._row_changed(self._sel)

    def _on_card_qty(self, text: str) -> None:
        if 0 <= self._sel < len(self.rows) and self.mode in EDITING:
            self.grid.item(self._sel, self._input_column).setText(text)

    def _after_qty(self) -> None:
        """Enter في «الفعلي»: التوزيع لو ناقص، وإلا الصنف اللي بعده."""
        if self.mode in EDITING and 0 <= self._sel < len(self.rows) and self._states[self._sel]["need"]:
            self.split_panel.focus_first()
        else:
            self.next_item()

    def next_item(self) -> None:
        if self.mode in EDITING and self.grid.step(True):
            self._focus(self.qty_edit)

    def _go_missing(self) -> bool:
        """أول صنف فرقه لسه مااتوزّعش."""
        r = next((r for r, s in enumerate(self._states) if s["need"] and not self.grid.isRowHidden(r)), None)
        if r is None:
            return False
        self.select_row(r)
        if self.mode in EDITING:
            self.split_panel.focus_first()
        return True

    def fill_matching(self) -> None:
        """«✔ الباقي مطابق»: كل اللي مااتعدّش ياخد رصيده الدفتري (اللي رصيده بالسالب بيتساب — «الفعلي» مايبقاش بالسالب)."""
        if self.mode not in EDITING or self._direct_grid or self._blind():
            return
        counts = {r: row["book_qty"] for r, row in enumerate(self.rows)
                  if row["book_qty"] is not None and row["book_qty"] >= 0 and not self.grid.item(r, C_COUNT).text().strip()}
        self._set_counts(counts)
        if counts:
            messages.info(self, "الباقي مطابق", f"سُجِّلت أصناف «مطابقة» (الفعلي = الدفتري): {len(counts):,} — راجع ثم احفظ.")

    def _set_counts(self, counts: dict[int, Decimal], splits: dict[int, list[dict[str, Decimal]]] | None = None) -> None:
        """«الفعلي» لكذا سطر مرة واحدة. العدد اتغيّر ← توزيعه القديم بيتلغي (زي الكتابة) · ``splits`` = توزيع الفرق الجاي
        من ورقة العدّ."""
        self._filling = True
        try:
            for r, qty in counts.items():
                cell, text = self.grid.item(r, C_COUNT), fmt_qty(qty)
                if cell.text().strip() != text:
                    cell.setText(text)
                    self.rows[r]["costs"], self.rows[r]["_bad"], self.rows[r]["_texts"] = [], "", None
                if splits and r in splits:
                    self._put_split(self.rows[r], splits[r], qty)
                self._mark(r)
        finally:
            self._filling = False
        self._refresh_rows()
        self._apply_filter()
        self._changed()

    @staticmethod
    def _put_split(row: dict[str, Any], split: list[dict[str, Decimal]], counted: Decimal) -> None:
        """توزيع جاهز في السطر: الفرق كله على سعر واحد = ``unit_cost`` · غير كده ``costs``."""
        whole = len(split) == 1 and split[0]["qty"] == counted - row["book_qty"]
        row["_cost"] = num(split[0]["cost"]) if whole else ""
        row["costs"], row["_bad"], row["_texts"] = [] if whole else split, "", None

    # ---- إضافة صنف ---------------------------------------------------------------------------
    def _on_add(self) -> None:
        """الجرد: نافذة الأصناف على طول · التسوية المباشرة: الصنف المكتوب جنب الزرار."""
        if self._direct_grid and self.item_edit.currentData():
            self.add_row()
        else:
            self._find_item()

    def _after_item(self) -> None:
        if self.item_edit.currentData():
            self.add_row()

    def add_row(self, item_id: int | None = None, stock_kind: str | None = None) -> bool:
        """صف جديد لصنف مش في الجدول (أو يقف على صفه لو موجود)."""
        if self.mode not in EDITING:
            return False
        item_id = item_id or self.item_edit.currentData()
        kind = stock_kind or self.add_kind.currentData() or "invoice"
        if not item_id or not self.warehouse.currentData():
            messages.warn(self, "إضافة صنف", "اختر المخزن والصنف أولًا.")
            return False
        key = (int(item_id), kind)
        if not self._add_rows([key]):
            return False
        r = next(i for i, row in enumerate(self.rows) if self._key(row) == key)
        self.grid.setRowHidden(r, False)
        self.select_row(r)
        self.item_edit.set_value(None)
        self._focus(self.qty_edit)
        return True

    def _add_rows(self, keys: list[tuple[int, str]]) -> bool:
        """الأصناف اللي مش في الجدول بتتضاف له (باستعلام واحد)."""
        have = {self._key(row) for row in self.rows}
        missing = [key for key in keys if key not in have]
        if not missing:
            return True
        try:
            rows = self.service.item_states(missing, self.warehouse.currentData(), _pydate(self.date_edit.date()))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر إضافة الصنف", exc)
            return False
        self._filling = True
        try:
            for row in rows:
                r = len(self.rows)
                self.rows.append(row)
                self._states.append({**NO_STATE})
                self.grid.insertRow(r)
                self._make_row(r, row)
        finally:
            self._filling = False
        for r in range(len(self.rows) - len(rows), len(self.rows)):
            self._update_row(r)
        return True

    # ---- المراجعة والقيد ----------------------------------------------------------
    def _changed(self, *_args: Any) -> None:
        if not self._filling:
            self._timer.start()

    def _header_data(self) -> dict[str, Any]:
        return {"count_date": _pydate(self.date_edit.date()), "warehouse_id": self.warehouse.currentData(),
                "count_type": self.type_combo.currentData() or "periodic",
                "zero_uncounted": self.zero_check.isChecked(), "description": self.description.text()}

    def _line_data(self, r: int) -> dict[str, Any]:
        row, inp = self.rows[r], self._inputs(r)
        label = f"{row['item_code']} «{row['item_name']}» ({KINDS[row['stock_kind']]})"
        if row["_bad"]:
            raise BusinessError(f"{label}: {row['_bad']}")
        return {"item_id": row["item_id"], "stock_kind": row["stock_kind"],
                "adjust_qty" if self._direct_grid else "counted_qty": inp["qty"], "reason": inp["reason"],
                "unit_cost": inp["cost"], "costs": row["costs"], "row_version": row.get("row_version"), "label": label}

    def _data(self, full: bool = False) -> dict[str, Any]:
        """``full`` = كل السطور المكتوبة (للمعاينة) · غير كده اللي اتغيّر بس (للحفظ)."""
        lines = [self._line_data(r) for r, row in enumerate(self.rows) if not row["posted"] and (
            row["_bad"] or (self.grid.item(r, self._input_column).text().strip() if full else self._key(row) in self._dirty))]
        return {**self._header_data(), "lines": lines}

    def _run_review(self) -> dict[str, Any]:
        try:
            review = self.service.review(self._data(full=True), self._doc_id())
        except Exception as exc:  # noqa: BLE001 - اللوحة للعرض بس
            return {"checks": [("no", messages.error_text(exc))], "ready": False}
        net = review["totals"]["net"]
        review["value"] = None if net is None else ltr(_signed_money(net) or "0.00")
        if review["entry_error"]:
            review["entry_note"] = ("no", review["entry_error"])
        return review

    def _refresh_review(self) -> None:
        if not self.same_viewer():
            return
        self._timer.stop()
        if self.mode not in EDITING and not self.current_record:
            self._clear_review()
            return
        self._review = self._run_review()
        self._sync_access()                                       # المراجعة هي اللي بتجيب الصلاحيات الحالية
        if self._blind():
            self._show_progress()
        else:
            self._show_review(self._review, self._record_status() == "posted")

    def _sync_access(self) -> None:
        """الصلاحية اتغيّرت والشاشة مفتوحة: اللي مابقاش يشوفه بيتشال من الجدول فورًا (حتى لو التحميل فشل بعدها)."""
        access = self._show_book, self._see_cost
        self._read_access()
        if access == (self._show_book, self._see_cost):
            return
        for row in self.rows:
            if not self._show_book:
                row.update(book_qty=None, seen_book_qty=None, diff_qty=None)
            if not self._see_cost:
                row.update(layers=None, known_costs=(), costs=[], unit_cost=None, cost=None, value=None, _cost="", _known=None,
                           _bad="", _texts=None, _orig={**row["_orig"], "cost": "", "costs": ()})
        self._apply_columns()
        self._refresh_rows()
        if self.can("view"):
            self._reload_sheet(keep=True)

    def refresh_screen(self) -> None:
        super().refresh_screen()
        self._sync_access()

    def _show_progress(self) -> None:
        """الجرد الأعمى: اتعدّ كام بس، والمشاكل اللي بتمنع الترحيل لو مالوش الصلاحية (الخدمة بتشيل منها الأرقام)."""
        self._clear_review_card()
        self.review_title.setText("تقدّم العدّ")
        total, counted = len(self._states), sum(1 for s in self._states if s["entered"])
        problems = [] if self._show_book else [c for c in self._review["checks"] if c[0] == "no"]
        bad = sum(1 for s in self._states if s["state"] == "bad")
        if bad:
            problems.append(("no", f"كميات غير صحيحة: {bad:,}"))
        self._show_checks([*problems, ("ok", f"تم عدّ {counted:,} من {total:,}"),
                           ("info", f"أصناف لم تُعدّ: {total - counted:,}"),
                           ("info", "الرصيد الدفتري والفروق وأسعار التكلفة غير ظاهرة.")])

    def _clear_review(self) -> None:
        self._review = None
        self._clear_review_card()

    # ---- الأوضاع ----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.date_edit, self.warehouse, self.type_combo, self.zero_check, self.description, self.item_edit,
                self.item_button, self.add_kind, self.add_button]

    def _is_editable_record(self) -> bool:
        rec = self.current_record or {}
        return rec.get("status") == "draft" and rec.get("year_status") != "closed"

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        if mode not in EDITING:
            rec = self.current_record or {}
            self.edit_button.setEnabled(self.edit_button.isEnabled() and self._is_editable_record())
            self.delete_button.setEnabled(self.delete_button.isEnabled() and self._is_editable_record()
                                          and not rec.get("count_no"))
        if self._painted != (mode in EDITING):                    # الجدول لسه محسوب على الوضع التاني
            self._refresh_rows()
        self._changed()

    def update_extra_buttons(self) -> None:
        rec = self.current_record or {}
        editing = self.mode in EDITING
        year_open = rec.get("year_status") != "closed"
        self.find_button.setEnabled(not editing)
        self.post_button.setEnabled(self.can("post") and (
            (editing and self.can("save")) or
            (not editing and self.current_id is not None and year_open and rec.get("status") == "draft")))
        self.unpost_button.setEnabled(self.can("unpost") and not editing and self.current_id is not None
                                      and year_open and rec.get("status") == "posted")
        self.import_button.setEnabled(editing and self.can("import") and not self._direct())
        self.export_button.setEnabled(self.can("export") and (editing or self.current_id is not None))
        self.fill_button.setEnabled(editing)

    def new_record(self) -> None:
        self._reload_choices()
        super().new_record()
        if self.mode != "new":
            return
        self._show_status(None)
        self._reload_sheet(keep=False)
        self.set_mode("new")
        self._focus(self.qty_edit)

    def edit_record(self) -> None:
        if self.current_id is None or not self.can("edit"):
            return
        self._reload_choices()
        super().edit_record()                                      # بيجيب الجرد من جديد
        if self.mode == "edit" and self._sheet_key is None:        # الجدول ماتحمّلش (الرسالة ظهرت)
            self.set_mode("view")
        elif self.mode == "edit" and not self._is_editable_record():  # جهاز تاني رحّله في الوقت ده
            self.load(self.current_id)
            messages.warn(self, "تعديل", "الجرد مرحّل — ألغِ ترحيله أولًا لتعديله.")

    # ---- الترحيل / إلغاء الترحيل --------------------------------------------------
    def _post_question(self) -> str | None:
        """مشاكل المراجعة (بتوقف الترحيل) ← ``None`` · غير كده نص السؤال بالإجماليات."""
        self._refresh_review()
        review = self._review or {"checks": []}
        bad = "\n".join(f"✖ {text}" for state, text in review["checks"] if state == "no")
        if bad:
            messages.warn(self, "الترحيل", f"لا يمكن ترحيل الجرد قبل إصلاح ما يلي:\n{bad}")
            self._go_missing()
            return None
        text = "ستُسجَّل الفروق في المخازن والقيد، ولا يُعدَّل الجرد بعدها إلا بـ «إلغاء الترحيل»."
        notes = [t for s, t in review["checks"] if s == "warn"]
        if self._blind():                                         # من غير أي تلميح للفروق
            uncounted = review["totals"]["uncounted"] if self.zero_check.isChecked() else 0
            notes = [f"أصناف لم تُعدّ: {uncounted:,} — ستُحسب صفرًا (عجز بكل رصيدها)."] if uncounted else []
        else:
            t = review["totals"]
            text = f"عجز: {t['short_n']:,} · زيادة: {t['over_n']:,} · مطابق: {t['match']:,}\n\n{text}"
        return "\n\n".join([text, *("⚠ " + n for n in notes)])

    def _seen_lines(self) -> dict[tuple[int, str], int]:
        """السطور المحفوظة اللي ظاهرة للمستخدم وإصدارها — الترحيل بيقف لو جهاز تاني غيّرها."""
        return {self._key(row): int(row["row_version"]) for row in self.rows if row["row_version"]}

    def post_count(self) -> None:
        if not self.valid_document_dates() or not self.post_button.isEnabled():
            return
        if self.mode in EDITING:
            try:
                payload = self.collect()
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر الترحيل", exc)
                return
            question = self._post_question()
            if question is None or not messages.ask_yes_no(self, "ترحيل", f"هل تريد حفظ الجرد وترحيله؟\n{question}"):
                return
            try:
                saved = self.service.save_draft(None if self.mode == "new" else int(self.current_id), payload,
                                                expected_version=self.current_version, post=True, seen=self._seen_lines())
            except ConcurrentEditError as exc:
                self.on_conflict(exc)
                return
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر الترحيل", exc)
                return
            self.current_id = saved
            self.mode = "view"
        else:
            if not self.load(self.current_id) or self._sheet_key is None:   # آخر عدّ (جهاز تاني ممكن يكون زوّد سطور)
                return
            question = self._post_question()
            if question is None or not messages.ask_yes_no(
                    self, "ترحيل", f"هل تريد ترحيل الجرد {count_label(self.current_record or {})}؟\n{question}"):
                return
            try:
                self.service.post(int(self.current_id), expected_version=self.current_version, seen=self._seen_lines())
            except Exception as exc:  # noqa: BLE001
                self.report_error("تعذّر الترحيل", exc)
                return
        self._after_action()
        messages.info(self, "تم الترحيل", f"تم ترحيل الجرد برقم {ltr((self.current_record or {}).get('count_no'))}.")

    def unpost_count(self) -> None:
        if not self.unpost_button.isEnabled() or self.current_id is None:
            return
        label = count_label(self.current_record or {})
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"هل تريد إلغاء ترحيل الجرد {label}؟ ستُحذف حركاته وقيده وتعود الأرصدة كما كانت، ويعود "
                                   "الجرد مسودة برقمه."):
            return
        try:
            self.service.unpost(int(self.current_id), expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر إلغاء الترحيل", exc)
            return
        self._after_action()
        messages.info(self, "تم", f"عاد الجرد {label} مسودة — اضغط «تعديل» لتعديله.")

    def _after_action(self) -> None:
        if not self.load(self.current_id):
            self.show_empty()
        self.record_saved.emit(self.current_id)

    # ---- إكسل ---------------------------------------------------------------------
    def export_excel(self, path: str | None = None) -> None:
        """«ورقة العدّ»: أصناف الجدول في ملف إكسل (سطر لكل سعر تكلفة، بالدفتري لو مش أعمى) — يتعدّ عليه ويتستورد تاني."""
        owner = self.export_owner()
        if not self.can("export") or not self.rows:
            return
        if not path:                                              # الزرار بيبعت False
            path, _ = QFileDialog.getSaveFileName(self, "ورقة العدّ", "ورقة_العدّ.xlsx", "Excel (*.xlsx)")
            if not path or owner != self.export_owner() or not self.can("export"):
                return
        rows = []
        for r, row in enumerate(self.rows):
            try:
                counted = None if self._direct_grid else parse_counted(self.grid.item(r, C_COUNT).text())
            except BusinessError:
                counted = None
            state = self._states[r]
            shares = {c["cost"]: c["qty"] for c in state["costs"]}
            rows.append({**row, "counted_qty": counted, "counted_costs":
                         counts_of(row.get("layers") or (), shares) if counted is not None and not state["need"] else {}})
        by_cost = not (self._virtual() or self._direct_grid or any(row["posted"] for row in self.rows))
        try:
            n = self.service.export_sheet(path, rows, blind=self._blind(), by_cost=by_cost)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "ورقة العدّ", f"عدد السطور المصدَّرة: {n:,} — اكتب «الفعلي» في الملف ثم استورده من «استيراد الفعلي».")

    def import_excel(self, path: str | None = None) -> None:
        """«استيراد الفعلي»: بيحط عمود «الفعلي» من الملف في الجدول (من غير حفظ)، ومعاه توزيع الفرق لو الملف بسطر لكل سعر
        تكلفة — أي غلط في الملف ← مفيش حاجة بتتحط."""
        if self.mode not in EDITING or not self.can("import") or self._direct_grid:
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "استيراد الفعلي من إكسل", "", "Excel (*.xlsx)")
            if not path:
                return
        try:
            good, errors = self.service.match_sheet(self.service.read_sheet(path))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر الاستيراد", exc)
            return
        priced = any(line["counts"] for line in good)
        if priced and self._virtual():
            errors.append("المخزن الوهمي كميات فقط بدون أسعار تكلفة — صدّر «ورقة العدّ» منه واستوردها.")
        if self._sheet_errors(errors):
            return
        if not good:
            messages.warn(self, "استيراد الفعلي", "لا يوجد في الملف أي صف مكتوب فيه «الفعلي».")
            return
        keys = [(line["item_id"], line["stock_kind"]) for line in good]
        fresh: dict[tuple[int, str], dict[str, Any]] = {}
        if priced:                                                # توزيع الفرق على رصيد كل سعر دلوقتي
            try:
                fresh = {self._key(row): row for row in self.service.item_states(
                    keys, self.warehouse.currentData(), _pydate(self.date_edit.date()))}
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر تحميل أسعار التكلفة", exc)
                return
        totals, shares, new = {}, {}, []
        for key, line in zip(keys, good, strict=True):
            if not line["counts"]:
                totals[key] = line["counted_qty"]
                continue
            layers = fresh[key]["layers"] or []
            totals[key], shares[key] = split_counts(line["counts"], layers, self.zero_check.isChecked())
            if totals[key] < 0:
                errors.append(f"الصنف «{line['item_code']}» ({KINDS[line['stock_kind']]}): مجموع أسعاره بالسالب "
                              f"({fmt_qty(totals[key])}) — اكتب «الفعلي» للسعر الذي رصيده بالسالب.")
            have = {layer["cost"] for layer in layers}
            new += [f"{line['item_code']} بسعر {cost_text(c['cost'])}" for c in shares[key] if c["cost"] not in have]
        if self._sheet_errors(errors) or not self._add_rows(keys):
            return
        index = {self._key(row): r for r, row in enumerate(self.rows)}
        for key, row in fresh.items():
            self.rows[index[key]].update({k: row[k] for k in ("layers", "known_costs", "book_qty")}, _known=None)
        self._set_counts({index[key]: qty for key, qty in totals.items()},
                         {index[key]: split for key, split in shares.items()})
        text = f"عدد الأصناف المستوردة: {len(good):,} — راجع الفروق ثم احفظ."
        if new:
            more = f" · وأسعار أخرى: {len(new) - 8:,}" if len(new) > 8 else ""
            text += f"\n\n⚠ أسعار تكلفة ليس لها رصيد في المخزن، تأكد منها ({len(new):,}):\n" + " · ".join(new[:8]) + more
        messages.info(self, "استيراد الفعلي", text)

    def _sheet_errors(self, errors: list[str]) -> bool:
        """أغلاط ملف الاستيراد في رسالة واحدة ← فيه أغلاط؟"""
        if errors:
            more = f"\n… وأخطاء أخرى: {len(errors) - 12:,}" if len(errors) > 12 else ""
            messages.warn(self, "أخطاء في الملف", "لم يُستورد شيء — صحّح الملف ثم استورده من جديد:\n\n"
                          + "\n".join(f"✖ {e}" for e in errors[:12]) + more)
        return bool(errors)

    # ---- البحث --------------------------------------------------------------------------------
    def _document_label(self) -> str:
        return count_label(self.current_record or {"draft_no": ""})

    def _search_dialog(self) -> DocumentSearchDialog:
        columns = [("count_no", "رقم الجرد"), ("count_date", "التاريخ"), ("warehouse_name", "المخزن"),
                   ("count_type", "النوع"), ("line_count", "أصناف"), ("description", "ملاحظات"), ("status", "الحالة")]
        if self._see_cost:
            columns.insert(-1, ("net_value", "صافي الفروق"))
        return DocumentSearchDialog(
            "بحث — الجرد والتسويات", columns, self.service.count_counts, self.service.list_counts, self._format_found,
            placeholder="🔍 رقم الجرد أو المخزن أو الصنف…", words=("جرد", "مرحّلة"), period=self.service.search_period(),
            width=960, parent=self)

    @staticmethod
    def _format_found(key: str, value: Any, row: dict) -> str:
        if key == "count_no":
            return count_label(row)
        if key == "status":
            return "مرحّل ✔" if value == "posted" else "مسودة"
        if key == "count_type":
            return COUNT_TYPES.get(value, "")
        if key == "net_value":
            return "" if value is None or row["status"] != "posted" else _signed_money(Decimal(value)) or "0.00"
        return default_format(key, value, row)

    def fetch_rows(self, keyword: str) -> list[dict]:
        return []

    # ---- البيانات ----------------------------------------------------------
    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_count(int(record_id))

    def fill_form(self, record: dict) -> None:
        self._filling = True
        try:
            self.number_edit.setText(count_label(record))
            self.date_edit.setDate(_qdate(record["count_date"]))
            self.description.setText(record.get("description") or "")
            if self.type_combo.findData(record["count_type"]) < 0:   # تسوية مباشرة والمستخدم مالوش «إظهار الدفتري»
                self.type_combo.addItem(COUNT_TYPES[record["count_type"]], record["count_type"])
            self.type_combo.setCurrentIndex(self.type_combo.findData(record["count_type"]))
            self.zero_check.setChecked(bool(record.get("zero_uncounted")))
            self.zero_check.setVisible(record["count_type"] != "direct")
            self._show_status(record)
            self._fill_header_choices(record)
        finally:
            self._filling = False
        current = self._current_key()
        self.rows, self._dirty, self._sheet_key = [], set(), None  # السيرفر واقع ← فاضي، مش العدّ القديم تحت الرأس ده
        self._reload_sheet(keep=False, current=current)

    def clear_form(self) -> None:
        self._filling = True
        try:
            self.number_edit.setText("يصدر مع الترحيل")
            self.description.clear()
            self.date_edit.setDate(_qdate(dt.date.today()))
            self.type_combo.setCurrentIndex(0)
            self.zero_check.setChecked(False)
            self.zero_check.setVisible(True)
            self.status_label.setText("")
            self.status_label.setStyleSheet("")
            self.year_note.hide()
            active = [w for w in self._whs.values() if w["is_active"]]
            first = next((w for w in active if w.get("is_default")), active[0] if active else None)
            self.warehouse.setCurrentIndex(self.warehouse.findData(first["id"]) if first else -1)
        finally:
            self._filling = False
        self.rows, self._dirty, self._sheet_key = [], set(), None
        self._direct_grid = False
        self._fill_grid()
        self._clear_review()

    def collect(self) -> dict:
        return self._data()

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.service.save_draft(None if record_id is None else int(record_id), payload,
                                       expected_version=self.current_version)

    def delete_record(self, record_id: Any) -> None:
        self.service.delete_count(int(record_id), expected_version=self.current_version)
