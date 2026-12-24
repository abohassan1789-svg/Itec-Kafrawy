"""شاشة «التحويل بين المخازن» — النموذج 8 «لوحة المراجعة قبل الترحيل» (اختيار المستخدم 2026-11-27)، وكارت «إضافة صنف»
بلوحة أسعار التكلفة زي البيع والمرتجعات (اختياره 2026-12-24).

```
┌ [تحويل جديد][تعديل][حفظ مسودة][ترحيل ✔][إلغاء الترحيل][حذف][إلغاء][تحديث][تصدير إكسل][خروج]          (عرض) ┐
│ ┌ تحويل ┐ الرقم · التاريخ · الحالة          │ ┌ ✔ المراجعة — جاهز للترحيل ┐  │ ┌ التحويلات ┐ 🔍          │
│   من مخزن * [..] [فاتورة]                  │  ✔ من «الرئيسي» ← إلى «الفرع»   │   من [..] إلى [..]      │
│   إلى مخزن * [..] [فاتورة]                 │  ✖ الرصيد لا يكفي في السطر 2     │   [الكل][مسودة][مرحّل]  │
│ ┌ الأصناف ┐ الصنف│الوحدة│الكمية│المتاح│    │ ┌ قبل / بعد ┐                    │   الرقم│التاريخ│من ← إلى│ │
│   سعر التكلفة│القيمة           الإجمالي …   │ ┌ 📒 القيد ┐                     │                          │
│ ┌ 🏷 إضافة صنف ┐ الصنف · الوحدة · سعر التكلفة · الكمية │ ┌ 💰 أسعار التكلفة ┐   │   › السابق  صفحة 1  ‹     │
└────────────────────────────────────────────┴─────────────────────────────────┴──────────────────────────┘
```
* **سعر التكلفة** (``CostEntryMixin``): من مخزن حقيقي = الأسعار اللي عليها رصيد في «من» يوم التحويل · من وهمي لحقيقي = البضاعة
  داخلة، فكل أسعار الصنف ورصيدها في «إلى» · بين وهميين = كميات بس. تغيير المخزن أو النوع بيراجع أسعار السطور كلها.
* اللوحة بتتحسب مع كل تغيير: الشروط ✔ / ✖ / ⚠ / ℹ · رصيد السعر في «من» و«إلى» قبل وبعد · القيد لو الوهمي داخل.
* «حفظ مسودة» · «ترحيل» (وانت بتعدّل = حفظ + ترحيل) · «إلغاء الترحيل» بالصلاحية — زي حركات الخزائن.
* الرصيد مش مكفي ← ممنوع إلا بصلاحية «من غير رصيد» · الطباعة مع مرحلة الطباعة.
"""

from __future__ import annotations

import datetime as dt
from html import escape
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.errors import BusinessError, ConcurrentEditError
from app.services.stock_ledger_service import KINDS, fmt_qty
from app.services.stock_transfer_service import PAGE_SIZE, ROUTE_TYPES, StockTransferService, route_type, transfer_label
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen, align_form_right
from app.ui.common.cost_entry import CostEntryMixin, cost_qss
from app.ui.common.cost_panel import cost_text
from app.ui.common.data_table import default_format
from app.ui.common.date_edit import DateEdit
from app.ui.common.lookup_edit import LookupEdit
from app.ui.screens.journal_entries_screen import BADGE, CHIP_STYLE, STATUS_BADGES, ltr, money
from app.ui.screens.purchase_invoices_screen import QSS as INVOICE_QSS
from app.ui.screens.purchase_invoices_screen import _cell, _dec, num
from app.ui.screens.vouchers_screen import BAD, DRAFT_COLOR, MUTED, OK_COLOR, _pydate, _qdate

GREEN = "#137A38"
STATUS_CHIPS = (("all", "الكل"), ("draft", "مسودة"), ("posted", "مرحّل"))
KIND_ITEMS = (("فاتورة", "invoice"), ("بيان", "statement"))
# أعمدة جدول الأصناف
C_ITEM, C_UNIT, C_QTY, C_AVAIL, C_COST, C_VALUE = range(6)
LINE_HEADERS = ["الصنف", "الوحدة", "الكمية", "المتاح", "سعر التكلفة", "القيمة"]
# علامات لوحة المراجعة: (الرمز، اللون)
MARKS = {"ok": ("✔", OK_COLOR), "no": ("✖", BAD), "warn": ("⚠", "#B45309"), "info": ("ℹ", "#2563EB")}


class StockTransfersScreen(CostEntryMixin, BaseScreen):
    MODULE = "inv"
    TARGET = "stock_transfers"
    TITLE = "التحويل بين المخازن"
    ICON = "⇄"
    FORM_TITLE = "تحويل"
    NEW_TEXT = "تحويل جديد"
    LIST_TITLE = "التحويلات"
    SEARCH_PLACEHOLDER = "🔍 رقم التحويل أو المخزن أو الصنف… (F1)"
    COLUMNS = [("transfer_no", "رقم التحويل"), ("transfer_date", "التاريخ"), ("route", "من ← إلى"),
               ("line_count", "أصناف"), ("status", "الحالة")]
    FORM_STRETCH, LIST_STRETCH = 22, 7
    EXIT_LAST = True

    NAME_COLUMN, COST_COLUMN = C_ITEM, C_COST
    MERGE_KEYS = ("item_id", "unit_id", "layer_cost")
    PICK_COST_TEXT = "اختر سعر التكلفة الذي تنتقل به البضاعة"
    OVER_HINT = "التحويل بأكثر من الرصيد يحتاج إلى صلاحية «من غير رصيد»."
    COSTLESS_NOTE = "بين مخزنين وهميين: تنتقل الكميات فقط بدون سعر تكلفة."

    def __init__(self, service: StockTransferService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or StockTransferService()
        self.page = 1
        self.pages = 1
        self.status = "all"
        self._last_query: tuple | None = None
        self._counts: dict[str, int] | None = None
        self._choices: dict[str, Any] = {"warehouses": [], "items": [], "units": {}}
        self._items: dict[int, dict[str, Any]] = {}
        self._whs: dict[int, dict[str, Any]] = {}
        self._lines: list[dict[str, Any]] = []
        self._sel = -1
        self._priced_at: tuple[int, str] | None = None     # المكان اللي أسعار السطور اتراجعت عليه
        self._filling = False
        self._review: dict[str, Any] | None = None
        today = dt.date.today()
        self._from = today.replace(day=1)
        self._to = (self._from + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_review)
        self._init_costs()
        super().__init__(parent)
        self.save_button.setText("حفظ مسودة")
        self.save_button.setMinimumWidth(self.save_button.fontMetrics().horizontalAdvance("حفظ مسودة") + 30)
        self.count_label.parentWidget().layout().addLayout(self.paging)
        if self.table.rows:
            first = self.table.rows[0]
            self.load(first["id"])
            self.table.select_id(first["id"])

    # ---- البناء ------------------------------------------------------------
    def _side_row(self, side: str) -> QHBoxLayout:
        wh = QComboBox()
        wh.currentIndexChanged.connect(self._on_route)
        kind = QComboBox()
        for text, value in KIND_ITEMS:
            kind.addItem(text, value)
        kind.setToolTip("نوع البضاعة: فاتورة أو بيان")
        kind.currentIndexChanged.connect(self._on_route)
        setattr(self, f"{side}_wh", wh)
        setattr(self, f"{side}_kind", kind)
        row = QHBoxLayout()
        row.addWidget(wh, 3)
        row.addWidget(kind, 1)
        return row

    def build_form(self, box: QGroupBox) -> None:
        self.form_box = box
        form = QFormLayout(box)
        form.setSpacing(7)
        form.setContentsMargins(14, 18, 14, 10)
        self.number_edit = QLineEdit()
        self.number_edit.setReadOnly(True)
        self.number_edit.setToolTip("الرقم الرسمي (TR-2026-00001) يصدر مع أول ترحيل — وللمسودة رقم مؤقت")
        self.date_edit = DateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd/MM/yyyy")
        self.date_edit.setLayoutDirection(Qt.LeftToRight)
        self.date_edit.setDate(_qdate(dt.date.today()))
        self.date_edit.dateChanged.connect(self._on_date)
        self.status_label = QLabel("")
        top = QHBoxLayout()
        top.addWidget(self.number_edit, 2)
        top.addWidget(QLabel("التاريخ *"))
        top.addWidget(self.date_edit, 1)
        top.addWidget(QLabel("الحالة"))
        top.addWidget(self.status_label)
        form.addRow("رقم التحويل", top)
        form.addRow("من مخزن *", self._side_row("from"))
        swap = QHBoxLayout()
        self.swap_button = QPushButton("⇅ اعكس")
        self.swap_button.setCursor(Qt.PointingHandCursor)
        self.swap_button.setToolTip("بدّل «من» و«إلى»")
        self.swap_button.clicked.connect(self._swap)
        self.type_label = QLabel("")
        swap.addWidget(self.swap_button)
        swap.addWidget(self.type_label)
        swap.addStretch(1)
        form.addRow("", swap)
        form.addRow("إلى مخزن *", self._side_row("to"))
        self.description = QLineEdit()
        self.description.setMaxLength(500)
        self.description.setPlaceholderText("اختياري (مثال: طلب الفرع رقم 15)")
        form.addRow("ملاحظات", self.description)
        self.year_note = QLabel("")
        self.year_note.setWordWrap(True)
        self.year_note.hide()
        form.addRow(self.year_note)

    def _build_lines(self) -> QGroupBox:
        box = QGroupBox("الأصناف")
        col = QVBoxLayout(box)
        col.setContentsMargins(10, 18, 10, 8)
        col.setSpacing(4)
        self._make_lines_table(LINE_HEADERS).horizontalHeaderItem(C_AVAIL).setToolTip(
            "رصيد سعر التكلفة في «من» يوم التحويل — ومن المخزن الوهمي: رصيد الصنف فيه")
        col.addWidget(self.lines_table, 1)
        self.total_label = QLabel("")
        self.total_label.setStyleSheet(f"color:{MUTED}; font-weight:900;")
        col.addWidget(self.total_label)
        return box

    def _build_add_card(self) -> QWidget:
        card, layout, _head = self._card("🏷 إضافة صنف")
        self.add_title = card.findChild(QLabel, "sectionTitle")
        self.item_edit = LookupEdit("اكتب كود الصنف أو اسمه…")
        self.item_edit.value_changed.connect(self._on_item)
        self.item_edit.returnPressed.connect(self._after_item)
        self.item_button = self._small_button("🔍", self._find_item, "بحث عن صنف")
        self.add_unit = QComboBox()
        self.add_unit.currentIndexChanged.connect(self._update_info)
        self._make_cost_fields()
        self.add_qty = QLineEdit("1")
        self.add_qty.setMaximumWidth(95)
        self.add_qty.returnPressed.connect(self.add_line)
        self.add_qty.textChanged.connect(self._update_info)
        layout.addLayout(self._entry_row([(self._field("الصنف", self.item_edit, self.item_button), 3),
                                          (self._field("الوحدة", self.add_unit), 1)]))
        layout.addLayout(self._entry_row([*((box, 0) for box in self._cost_boxes),
                                          (self._field("الكمية", self.add_qty), 0),
                                          *((button, 0) for button in self._make_entry_buttons())]))
        self.info_label = QLabel("")
        self.info_label.setObjectName("infoLabel")
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)
        return card

    def _build_review(self) -> QWidget:
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.review_box = QGroupBox("✔ المراجعة")
        rcol = QVBoxLayout(self.review_box)
        rcol.setContentsMargins(10, 18, 10, 8)
        self.checks_label = QLabel("")
        self.checks_label.setWordWrap(True)
        self.checks_label.setTextFormat(Qt.RichText)
        self.checks_label.setAlignment(Qt.AlignTop | Qt.AlignRight)
        rcol.addWidget(self.checks_label)
        col.addWidget(self.review_box)

        self.effect_box = QGroupBox("قبل / بعد")
        ecol = QVBoxLayout(self.effect_box)
        ecol.setContentsMargins(10, 18, 10, 8)
        self.effect_table = QTableWidget(0, 3)
        self.effect_table.setHorizontalHeaderLabels(["الصنف", "«من»", "«إلى»"])
        self.effect_table.verticalHeader().setVisible(False)
        self.effect_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.effect_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.effect_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2):
            self.effect_table.setColumnWidth(c, 125)
        ecol.addWidget(self.effect_table)
        col.addWidget(self.effect_box, 1)

        self.entry_box = QGroupBox("📒 القيد")
        jcol = QVBoxLayout(self.entry_box)
        jcol.setContentsMargins(10, 18, 10, 8)
        self.entry_table = QTableWidget(0, 3)
        self.entry_table.setHorizontalHeaderLabels(["الحساب", "مدين", "دائن"])
        self.entry_table.verticalHeader().setVisible(False)
        self.entry_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.entry_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.entry_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2):
            self.entry_table.setColumnWidth(c, 100)
        self.entry_table.setMaximumHeight(120)
        jcol.addWidget(self.entry_table)
        self.entry_label = QLabel("")
        self.entry_label.setWordWrap(True)
        self.entry_label.setStyleSheet(f"color:{MUTED}; font-weight:700;")
        jcol.addWidget(self.entry_label)
        col.addWidget(self.entry_box)
        return holder

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        """النموذج 8: الفورم والأصناف يمين ولوحة المراجعة في النص، وتحتهم «إضافة صنف» وأسعار التكلفة · التحويلات شمال."""
        self.setStyleSheet(cost_qss(INVOICE_QSS))
        lines = self._build_lines()
        align_form_right(lines)
        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(form_box)
        right.addWidget(lines, 1)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addLayout(right, 14)                                   # RTL: أول عنصر = يمين
        top.addWidget(self._build_review(), 8)
        self._make_cost_panel()
        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        bottom.addWidget(self._build_add_card(), 14)
        bottom.addWidget(self.cost_panel, 8)
        work = QVBoxLayout()
        work.setSpacing(8)
        work.addLayout(top, 1)
        work.addLayout(bottom)
        content.addLayout(work, self.FORM_STRETCH)
        content.addWidget(list_box, self.LIST_STRETCH)
        self._apply_cost_access()
        self._reload_choices()

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.post_button = self._button("ترحيل ✔", "primary", self.post_transfer)
        self.post_button.setToolTip("يحرّك الأصناف في دفتر المخزون ويصدر الرقم الرسمي — وأثناء التعديل: حفظ ثم ترحيل")
        self.unpost_button = self._button("إلغاء الترحيل", "lock", self.unpost_transfer)
        self.unpost_button.setToolTip("تُحذف الحركات (والقيد) ويعود التحويل مسودة برقمه (يشترط أن تكون السنة مفتوحة)")
        self.post_button.setVisible(self.has_action("post"))
        self.unpost_button.setVisible(self.has_action("unpost"))
        index = layout.indexOf(self.save_button)
        layout.insertWidget(index + 1, self.post_button)
        layout.insertWidget(index + 2, self.unpost_button)

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        period = QHBoxLayout()
        self.period_from, self.period_to = DateEdit(), DateEdit()
        for edit, value in ((self.period_from, self._from), (self.period_to, self._to)):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setDate(_qdate(value))
            edit.dateChanged.connect(self._on_period)
        period.addWidget(QLabel("من"))
        period.addWidget(self.period_from, 1)
        period.addWidget(QLabel("إلى"))
        period.addWidget(self.period_to, 1)
        layout.addLayout(period)
        chips = QHBoxLayout()
        chips.setSpacing(5)
        self.status_buttons = QButtonGroup(self)
        self.status_buttons.setExclusive(True)
        for key, text in STATUS_CHIPS:
            chip = QPushButton(text)
            chip.setCheckable(True)
            chip.setChecked(key == "all")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setStyleSheet(CHIP_STYLE)
            chip.setProperty("value", key)
            self.status_buttons.addButton(chip)
            chips.addWidget(chip)
        self.status_buttons.buttonClicked.connect(self._on_status)
        chips.addStretch(1)
        layout.addLayout(chips)
        self.paging = QHBoxLayout()
        self.prev_button = QPushButton("› السابق")
        self.next_button = QPushButton("التالي ‹")
        for button in (self.prev_button, self.next_button):
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(CHIP_STYLE)
        self.prev_button.clicked.connect(lambda: self._go_page(self.page - 1))
        self.next_button.clicked.connect(lambda: self._go_page(self.page + 1))
        self.page_label = QLabel("")
        self.page_label.setStyleSheet(f"color:{MUTED}; font-weight:800;")
        self.paging.addStretch(1)
        self.paging.addWidget(self.prev_button)
        self.paging.addWidget(self.page_label)
        self.paging.addWidget(self.next_button)
        self.paging.addStretch(1)

    # ---- الاختيارات -----------------------------------------------------------
    def _load_choices(self) -> bool:
        """بتتحمّل من جديد مع «تحويل جديد» و«تعديل» و«تحديث» (عشان اللي اتضاف من جهاز تاني يظهر). ``False`` = فشل التحميل،
        واللي متحمّل من قبل بيفضل."""
        try:
            self._choices = self.service.choices()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
            return False
        self._items = {int(i["id"]): i for i in self._choices["items"]}
        self._whs = {int(w["id"]): w for w in self._choices["warehouses"]}
        return True

    def _fill_add_choices(self) -> None:
        self.item_edit.set_items([(int(i["id"]), i["code"], f"{i['code']} — {i['name']}")
                                  for i in self._choices["items"] if i["is_active"]])

    def _fill_header_choices(self, record: dict | None = None) -> None:
        """المخازن (الموقوف بيظهر على التحويل اللي هو عليه بس) — ومخزن التحويل المفتوح ونوعه لو ``record``."""
        rec = record or {}
        was, self._filling = self._filling, True
        try:
            for side in ("from", "to"):
                combo: QComboBox = getattr(self, f"{side}_wh")
                current = rec.get(f"{side}_warehouse_id", combo.currentData())
                if rec:                                    # اتسجّل على جهاز تاني بعد فتح الشاشة
                    self._whs.setdefault(int(current), {
                        "id": int(current), "code": rec[f"{side}_code"], "name_ar": rec[f"{side}_name"],
                        "is_virtual": rec[f"{side}_virtual"], "is_active": True})
                combo.clear()
                for w in self._whs.values():
                    if w["is_active"] or w["id"] == current:
                        text = f"{w['code']} — {w['name_ar']}" + (" 👻 وهمي" if w["is_virtual"] else "") + \
                               ("" if w["is_active"] else " (موقوف)")
                        combo.addItem(text, w["id"])
                combo.setCurrentIndex(combo.findData(current))
                kind = getattr(self, f"{side}_kind")
                kind.setCurrentIndex(max(0, kind.findData(rec.get(f"{side}_kind") or kind.currentData() or "invoice")))
        finally:
            self._filling = was

    def _default_warehouses(self) -> None:
        """«من» = المخزن الافتراضي (أو أول نشط) · «إلى» = أول مخزن تاني حقيقي."""
        active = [w for w in self._choices["warehouses"] if w["is_active"]]
        first = next((w for w in active if w["is_default"]), active[0] if active else None)
        other = next((w for w in active if first and w["id"] != first["id"] and not w["is_virtual"]),
                     next((w for w in active if first and w["id"] != first["id"]), None))
        self._filling = True
        try:
            for side, w in (("from", first), ("to", other)):
                combo = getattr(self, f"{side}_wh")
                combo.setCurrentIndex(combo.findData(w["id"]) if w else -1)
                getattr(self, f"{side}_kind").setCurrentIndex(0)
            self._priced_at = self._side()
        finally:
            self._filling = False

    def _swap(self) -> None:
        if self.mode not in EDITING:
            return
        fw, tw = self.from_wh.currentData(), self.to_wh.currentData()
        fk, tk = self.from_kind.currentData(), self.to_kind.currentData()
        self._filling = True
        try:
            self.from_wh.setCurrentIndex(self.from_wh.findData(tw))
            self.to_wh.setCurrentIndex(self.to_wh.findData(fw))
            self.from_kind.setCurrentIndex(self.from_kind.findData(tk))
            self.to_kind.setCurrentIndex(self.to_kind.findData(fk))
        finally:
            self._filling = False
        self._on_route()

    def _on_route(self, *_args: Any) -> None:
        """«من» أو «إلى» أو النوع اتغيّر: لو مكان رصيد الأسعار اتغيّر معاه، السطور كلها واللوحة بيتراجعوا."""
        if not self._editing() or self._side() == self._priced_at:
            self._changed()
            return
        changed = self._recheck_costs(range(len(self._lines)))
        self._priced_at = self._side()
        self._load_costs(cost=self._lines[self._sel]["layer_cost"] if self._sel >= 0 else None)
        self._refresh_review()
        self._tell_changed_costs("المخزن ونوع البضاعة", changed)

    def _on_date(self, *_args: Any) -> None:
        if self._editing():
            self._reload_costs()
        self._changed()

    # ---- سعر التكلفة ---------------------------------------------------------
    def _is_virtual(self, side: str) -> bool:
        return bool((self._whs.get(getattr(self, f"{side}_wh").currentData() or 0) or {}).get("is_virtual"))

    @property
    def GOODS_IN(self) -> bool:  # noqa: N802 - اسم المشترك
        """من وهمي لحقيقي: البضاعة راجعة، فكل أسعارها ومن غير منع برصيد السعر."""
        return self._is_virtual("from") and not self._is_virtual("to")

    def _costless(self) -> bool:
        return self._is_virtual("from") and self._is_virtual("to")

    def _side(self) -> tuple[int, str] | None:
        """(المخزن، النوع) اللي أسعار السطور عليه: «من»، ولو وهمي «إلى» — ``None`` = لسه مااتحددش أو بين وهميين."""
        side = "to" if self._is_virtual("from") else "from"
        warehouse = getattr(self, f"{side}_wh").currentData()
        return None if warehouse is None or self._costless() else (int(warehouse),
                                                                   getattr(self, f"{side}_kind").currentData())

    @property
    def PICK_ITEM_NOTE(self) -> str:  # noqa: N802
        return self.COSTLESS_NOTE if self._costless() else "اختر المخزنين ثم الصنف لتظهر أسعار تكلفته."

    @property
    def NO_COSTS_NOTE(self) -> str:  # noqa: N802
        return ("لا يوجد سعر تكلفة سابق لهذا الصنف — سجّل شراءه أو رصيده الافتتاحي أولًا." if self.GOODS_IN else
                "لا يوجد رصيد لهذا الصنف في المخزن «من» ونوعه يوم التحويل.")

    @property
    def NO_COSTS_HINT(self) -> str:  # noqa: N802
        return "" if self.GOODS_IN else "\nالتحويل بدون رصيد يحتاج إلى صلاحية «من غير رصيد»."

    def _route(self) -> dict[str, Any]:
        return {"transfer_date": _pydate(self.date_edit.date()), "from_warehouse_id": self.from_wh.currentData(),
                "to_warehouse_id": self.to_wh.currentData(), "from_kind": self.from_kind.currentData(),
                "to_kind": self.to_kind.currentData()}

    def _cost_rows(self, place: tuple[int, int, str]) -> list[dict[str, Any]]:
        return self._cost_rows_many([place])[place]

    def _cost_rows_many(self, places: list[tuple[int, int, str]]) -> dict[tuple, list[dict[str, Any]]]:
        found = self.service.cost_choices_many([place[0] for place in places], **self._route())
        return {place: found[place[0]] for place in places}

    def _place(self, ln: dict[str, Any]) -> tuple[int, int, str]:
        return (int(ln["item_id"]), *self._side())

    def _has_stock(self, ln: dict[str, Any]) -> bool:
        return self._side() is not None

    def _entry_place(self) -> tuple[int, int, str] | None:
        item_id = self._entry_item_id()
        return self._place({"item_id": item_id}) if item_id and self._side() else None

    def _panel_caption(self, item: dict[str, Any]) -> str:
        warehouse, kind = self._side()
        return f"{item['name']} · {self._whs[warehouse]['name_ar']} · {KINDS[kind]}"

    def _after_item(self) -> None:
        if self._entry_item_id():
            self._after_kind()

    def _after_cost(self) -> None:
        self._focus(self.add_qty)

    def _info_text(self, item: dict[str, Any]) -> tuple[str, str]:
        parts = self._factor_text(item)
        return (" · ".join([self.COSTLESS_NOTE, *parts]), "") if self._costless() else self._cost_info(item, parts)

    # ---- «إضافة صنف» ---------------------------------------------------------
    def _on_item(self, item_id: Any) -> None:
        self._fill_units(item_id)
        self._load_costs()
        if item_id and self.item_edit.hasFocus():
            self._after_item()

    def _entry_values(self) -> dict[str, Any]:
        item_id, qty = self._entry_item_id(), _dec(self.add_qty.text())
        if not item_id:
            raise BusinessError("اختر الصنف.")
        if qty <= 0:
            raise BusinessError("اكتب كمية أكبر من صفر.")
        return {"item_id": int(item_id), "unit_id": self.add_unit.currentData(), "qty": qty, "layer_cost": None}

    def _entry_unchanged(self) -> bool:
        try:
            entry = self._entry_values()
        except BusinessError:
            return False
        return all(entry[k] == self._lines[self._sel][k] for k in ("item_id", "unit_id", "qty"))

    def _entry(self) -> dict[str, Any]:
        line = self._entry_values()
        if self._can_pick and self._has_stock(line):
            line["layer_cost"] = self._entry_cost(line)
        return line

    def clear_entry(self) -> None:
        self._sel = -1
        self._filled_missing = False
        self.lines_table.clearSelection()
        self._loading_entry = True
        try:
            self.item_edit.set_value(None)
            self.add_qty.setText("1")
        finally:
            self._loading_entry = False
        self._entry_buttons()
        self._load_costs()

    def _select_row(self, row: int) -> None:
        """السطر في «إضافة صنف» (للتعديل) وأسعار صنفه في اللوحة."""
        self._sel = row
        self._filled_missing = False
        ln, item = self._lines[row], self._items[self._lines[row]["item_id"]]
        self._loading_entry = True
        try:
            self.item_edit.add_missing(ln["item_id"], f"{item['code']} — {item['name']}")     # الموقوف يفضل على سطره
            self.item_edit.set_value(ln["item_id"])
            self._fill_units(ln["item_id"], ln["unit_id"])
            self.add_qty.setText(num(ln["qty"]))
        finally:
            self._loading_entry = False
        self._tint_rows()
        self._entry_buttons()
        self._load_costs(cost=ln["layer_cost"])

    def _show_lines(self) -> None:
        review = self._review or {}
        stock = {n: row for row in review.get("stock") or [] for n in row["rows"]}
        marks = review.get("lines") or {}
        posted, costs, table = self._record_status() == "posted", self._line_costs(), self.lines_table
        self._fit_columns(False)
        try:
            table.setRowCount(len(self._lines))
            for r, ln in enumerate(self._lines):
                item, row, mark = self._items[ln["item_id"]], stock.get(r + 1) or {}, marks.get(r + 1)
                name = _cell(item["name"] + (f"\n{MARKS[mark[0]][0]} {mark[1]}" if mark else ""),
                             color=MARKS[mark[0]][1] if mark else None)
                name.setToolTip(f"{item['code']} — {item['name']}" + (f"\n{mark[1]}" if mark else ""))
                unit = next((n for u, n, _f in self._units(ln["item_id"]) if u == ln["unit_id"]), "")
                avail, value = row.get("from_before"), row.get("value")
                if len(row.get("rows", ())) > 1 and value is not None:      # نفس السعر بوحدتين: قيمة السطر ده لوحده
                    value = self._base_qty(ln) * (ln["layer_cost"] or 0)
                for column, cell in (
                        (C_ITEM, name), (C_UNIT, _cell(unit)),
                        (C_QTY, _cell(fmt_qty(ln["qty"]), number=True, bold=True)),
                        (C_AVAIL, _cell("—" if avail is None else fmt_qty(avail), number=True)),
                        (C_COST, self._cost_cell(ln, costs.get(ln["item_id"], ()), self._has_stock(ln), posted)),
                        (C_VALUE, _cell("" if value is None else money(value), number=True))):
                    table.setItem(r, column, cell)
                table.setRowHeight(r, 44 if mark else 30)
            self._tint_rows()
        finally:
            self._fit_columns(True)

    # ---- لوحة المراجعة ----------------------------------------------------------
    def _changed(self, *_args: Any) -> None:
        if not self._filling:
            self._timer.start()

    def _data(self) -> dict[str, Any]:
        return {**self._route(), "description": self.description.text(), "lines": [dict(ln) for ln in self._lines]}

    def _update_type(self) -> None:
        fw, tw = self.from_wh.currentData(), self.to_wh.currentData()
        if fw is None or tw is None:
            self.type_label.setText("")
            self.type_label.setStyleSheet("")
            return
        name, color = ROUTE_TYPES[route_type(fw, tw, self._is_virtual("from"), self._is_virtual("to"))]
        self.type_label.setText(name)
        self.type_label.setStyleSheet(BADGE.format(bg=color, fg="#FFFFFF", bd=color))
        self.form_box.setStyleSheet(f"QGroupBox#formBox {{ border-top:3px solid {color}; }}"
                                    f"QGroupBox#formBox::title {{ color:{color}; }}")

    def _refresh_review(self) -> None:
        if not self.same_viewer():
            return
        self._timer.stop()
        self._update_type()
        if self.mode not in EDITING and not self.current_record:
            self._clear_review()
            return
        try:
            review = self.service.review(self._data(), int(self.current_id) if self.current_id is not None else None)
        except Exception as exc:  # noqa: BLE001 - اللوحة للعرض بس
            review = {"checks": [("no", messages.error_text(exc))], "ready": False}
        self._review = review
        self._sync_cost_visibility()                       # بعد المراجعة: هي اللي بتجيب الصلاحيات الحالية
        self._show_lines()
        self._show_review(review, self._record_status() == "posted")

    def _sync_cost_visibility(self) -> None:
        super()._sync_cost_visibility()
        self.lines_table.setColumnHidden(C_VALUE, not self._see_cost)

    def _clear_review(self) -> None:
        self._review = None
        self.checks_label.setText("")
        self.review_box.setTitle("✔ المراجعة")
        self.effect_table.setRowCount(0)
        self.entry_table.setRowCount(0)
        self.entry_label.setText("")
        self.total_label.setText("")
        self._show_lines()

    def _show_review(self, review: dict[str, Any], posted: bool) -> None:
        title, color = ("✔ مرحّل", OK_COLOR) if posted else ("✔ المراجعة — جاهز للترحيل", OK_COLOR) if review["ready"] \
            else ("✖ المراجعة — توجد مشاكل", BAD)
        self.review_box.setTitle(title)
        self.review_box.setStyleSheet(f"QGroupBox::title {{ color:{color}; }}")
        self.checks_label.setText("".join(
            f"<div style='margin:2px 0'><b style='color:{MARKS[state][1]}'>{MARKS[state][0]}</b>&nbsp; {escape(text)}</div>"
            for state, text in review["checks"]))
        value = review.get("value")
        self.total_label.setText(" · ".join([
            f"عدد السطور: {len(self._lines)}", *([f"القيمة {ltr(money(value))}"] if value is not None else []),
            *(["اضغط على سطر لتعديله بالأسفل"] if self.mode in EDITING else [])]) if self._lines else "")

        stock, costs = review.get("stock") or [], self._line_costs()
        self.effect_box.setTitle("الرصيد الآن" if posted else "قبل / بعد")
        self.effect_table.setRowCount(len(stock))
        for r, row in enumerate(stock):
            cost = row.get("layer_cost")
            name = f"{row['item_name']}" + ("" if cost is None else f" · {cost_text(cost, costs.get(row['item_id'], ()))}")
            self.effect_table.setItem(r, 0, _cell(name))
            self.effect_table.item(r, 0).setToolTip(f"{row['item_code']} — {name}")
            for column, side, good in ((1, "from", None), (2, "to", OK_COLOR)):
                before, after = row[f"{side}_before"], row[f"{side}_after"]
                text = "—" if before is None else fmt_qty(before) if posted else f"{fmt_qty(before)} ← {fmt_qty(after)}"
                self.effect_table.setItem(r, column, _cell(text, number=True, color=BAD if (after or 0) < 0 else
                                                           None if posted else good))

        self.entry_box.setTitle("📒 القيد المرحّل" if posted else "📒 القيد عند الترحيل")
        entry = review.get("entry") or []
        self.entry_table.setRowCount(len(entry))
        for r, row in enumerate(entry):
            self.entry_table.setItem(r, 0, _cell(f"{row['account_code']} {row['account_name']}"))
            for column, side in ((1, "debit"), (2, "credit")):
                self.entry_table.setItem(r, column, _cell(money(row[side]) if row[side] else "", number=True))
        self.entry_table.setVisible(bool(entry))
        state, text = review.get("entry_note") or ("info", "")
        self.entry_label.setText(f"{MARKS[state][0]} {text}" if text else "")

    # ---- الأوضاع ----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.date_edit, self.from_wh, self.from_kind, self.to_wh, self.to_kind, self.description,
                self.swap_button, self.item_edit, self.item_button, self.add_unit, self.add_qty]

    def _is_editable_record(self) -> bool:
        rec = self.current_record or {}
        return rec.get("status") == "draft" and rec.get("year_status") != "closed"

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        editing = mode in EDITING
        self.cost_panel.set_editable(self._panel_editable())
        self._entry_buttons()
        if not editing:
            rec = self.current_record or {}
            self.edit_button.setEnabled(self.edit_button.isEnabled() and self._is_editable_record())
            self.delete_button.setEnabled(self.delete_button.isEnabled() and self._is_editable_record()
                                          and not rec.get("transfer_no"))
        for chip in self.status_buttons.buttons():
            chip.setEnabled(not editing)
        self.period_from.setEnabled(not editing)
        self.period_to.setEnabled(not editing)
        self._update_paging(editing)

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
        self._reload_choices()
        super().new_record()
        if self.mode != "new":
            return
        self.number_edit.setText("يصدر مع الترحيل")
        self._show_status(None)
        self._default_warehouses()
        self.clear_entry()
        self._refresh_review()
        self.item_edit.setFocus()

    def edit_record(self) -> None:
        if self.current_id is None or not self.can("edit"):
            return
        self._reload_choices()
        super().edit_record()                                      # بيجيب التحويل من جديد
        if self.mode == "edit" and not self._is_editable_record():  # جهاز تاني رحّله في الوقت ده
            self.load(self.current_id)
            messages.warn(self, "تعديل", "التحويل مرحّل — ألغِ ترحيله أولًا لتعديله.")
        self._fill_missing_costs()

    def save(self) -> None:
        if self._cost_settled():
            super().save()

    # ---- الترحيل / إلغاء الترحيل --------------------------------------------------
    def post_transfer(self) -> None:
        if not self.valid_document_dates() or not self.post_button.isEnabled() or not self._cost_settled():
            return
        self._refresh_review()
        problems = "\n".join(f"✖ {text}" for state, text in self._review["checks"] if state == "no")
        if problems:
            messages.warn(self, "الترحيل", f"لا يمكن ترحيل التحويل قبل إصلاح ما يلي:\n{problems}")
            if self._sel >= 0 or not self._entry_item_id():          # صنف جديد بيتكتب تحت ← يفضل زي ما هو
                self._go_missing()
            return
        if self.mode in EDITING:
            try:
                payload = self.collect()
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر الترحيل", exc)
                return
            if not messages.ask_yes_no(self, "ترحيل", "هل تريد حفظ التحويل وترحيله؟ ستتحرك الأصناف بين المخزنين، ولا "
                                                       "يُعدَّل بعدها إلا بـ «إلغاء الترحيل»."):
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
            if not messages.ask_yes_no(self, "ترحيل", f"هل تريد ترحيل التحويل {transfer_label(self.current_record or {})}؟"):
                return
            try:
                self.service.post(int(self.current_id), expected_version=self.current_version)
            except Exception as exc:  # noqa: BLE001
                self.report_error("تعذّر الترحيل", exc)
                return
        self._after_action()
        messages.info(self, "تم الترحيل",
                      f"تم ترحيل التحويل برقم {ltr((self.current_record or {}).get('transfer_no'))}.")

    def unpost_transfer(self) -> None:
        if not self.unpost_button.isEnabled() or self.current_id is None:
            return
        label = transfer_label(self.current_record or {})
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"هل تريد إلغاء ترحيل التحويل {label}؟ ستُحذف حركاته (وقيده إن وُجد) ويعود مسودة "
                                   "برقمه."):
            return
        try:
            self.service.unpost(int(self.current_id), expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر إلغاء الترحيل", exc)
            return
        self._after_action()
        messages.info(self, "تم", f"عاد التحويل {label} مسودة — اضغط «تعديل» لتعديله.")

    def _after_action(self) -> None:
        self.refresh_list()
        if not self.load(self.current_id):
            self.show_empty()
        else:
            self.table.select_id(self.current_id)
        self.record_saved.emit(self.current_id)

    # ---- القائمة والصفحات --------------------------------------------------------
    def _query(self, keyword: str) -> tuple:
        return self._from, self._to, self.status, keyword

    def _on_period(self, *_args: Any) -> None:
        self._from, self._to = _pydate(self.period_from.date()), _pydate(self.period_to.date())
        self._after_filter()

    def _on_status(self, chip: QPushButton) -> None:
        self.status = chip.property("value")
        self._after_filter()

    def _after_filter(self) -> None:
        self.page = 1
        self.refresh_list()
        if self.mode == "view" and self.current_id is not None and not self.table.select_id(self.current_id):
            self.show_empty()

    def _go_page(self, page: int) -> None:
        self.page = max(1, min(self.pages, page))
        self.refresh_list()

    def _update_paging(self, editing: bool = False) -> None:
        if not hasattr(self, "prev_button"):
            return
        self.prev_button.setEnabled(not editing and self.page > 1)
        self.next_button.setEnabled(not editing and self.page < self.pages)
        self.page_label.setText(f"صفحة {self.page} من {self.pages}")

    def fetch_rows(self, keyword: str) -> list[dict]:
        query = self._query(keyword)
        if query != self._last_query:
            self._last_query = query
            self.page = 1
        self._counts = self.service.count_transfers(*query)
        self.pages = max(1, -(-self._counts["total"] // PAGE_SIZE))
        self.page = min(self.page, self.pages)
        rows = self.service.list_transfers(*query, page=self.page, page_size=PAGE_SIZE)
        for row in rows:
            kinds = "" if row["from_kind"] == row["to_kind"] else \
                f" ({KINDS[row['from_kind']]} ← {KINDS[row['to_kind']]})"
            row["route"] = f"{row['from_name']} ← {row['to_name']}{kinds}"
        return rows

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if key == "transfer_no":
            return value or f"مسودة {row.get('draft_no')}"
        if key == "status":
            return "مرحّل" if value == "posted" else "مسودة"
        return default_format(key, value, row)

    def refresh_list(self) -> None:
        super().refresh_list()
        cols = [k for k, _t in self.COLUMNS]
        status_col, route_col = cols.index("status"), cols.index("route")
        for r, row in enumerate(self.table.rows):
            for col, color in ((status_col, OK_COLOR if row.get("status") == "posted" else DRAFT_COLOR),
                               (route_col, ROUTE_TYPES.get(row.get("route_type"), ("", GREEN))[1])):
                item = self.table.item(r, col)
                if item is not None:
                    item.setForeground(QColor(color))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
        counts = self._counts
        if counts is not None:
            self.count_label.setText(f"{counts['total']:,} تحويل في الفترة · مسودة {counts['drafts']:,} · "
                                     f"مرحّل {counts['posted']:,}")
        self._update_paging(self.mode in EDITING)

    # ---- البيانات ----------------------------------------------------------
    def _show_status(self, record: dict | None) -> None:
        if not record:
            self.status_label.setText("جديد")
            self.status_label.setStyleSheet(BADGE.format(bg="#EFF6FF", fg="#1D4ED8", bd="#BFDBFE"))
            self.year_note.hide()
            return
        text, bg, fg, bd = STATUS_BADGES[record["status"]]
        self.status_label.setText(text)
        self.status_label.setStyleSheet(BADGE.format(bg=bg, fg=fg, bd=bd))
        note = ""
        if record.get("year_status") == "closed":
            note = f"🔒 السنة المالية {record['year_code']} مقفلة — لا يمكن تعديل التحويل ولا إلغاء ترحيله."
        elif record["status"] == "posted" and record.get("posted_by_name"):
            when = record["posted_at"].astimezone().strftime("%d/%m/%Y %H:%M") if record.get("posted_at") else ""
            note = f"✔ رحّله {ltr(record['posted_by_name'])} — {ltr(when)}"
        self.year_note.setText(note)
        self.year_note.setStyleSheet(f"color:{'#5B21B6' if record.get('year_status') == 'closed' else MUTED}; "
                                     "font-weight:800;")
        self.year_note.setVisible(bool(note))

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_transfer(int(record_id))

    def fill_form(self, record: dict) -> None:
        self._filling = True
        try:
            self.number_edit.setText(record.get("transfer_no") or
                                     f"مسودة {record.get('draft_no')} — الرقم الرسمي يصدر مع الترحيل")
            self.date_edit.setDate(_qdate(record["transfer_date"]))
            self.description.setText(record.get("description") or "")
            self._show_status(record)
            self._fill_header_choices(record)
            for ln in record["lines"]:
                self._learn_item(ln)
            self._lines = [{"item_id": int(ln["item_id"]), "unit_id": int(ln["unit_id"]), "qty": ln["qty"],
                            "layer_cost": ln.get("layer_cost")} for ln in record["lines"]]
            self._priced_at = self._side()
            self.clear_entry()
        finally:
            self._filling = False
        self._refresh_review()

    def clear_form(self) -> None:
        self._filling = True
        try:
            for edit in (self.number_edit, self.description):
                edit.clear()
            self.date_edit.setDate(_qdate(dt.date.today()))
            self.status_label.setText("")
            self.status_label.setStyleSheet("")
            self.year_note.hide()
            self._lines = []
            self.clear_entry()
        finally:
            self._filling = False
        self._clear_review()

    def collect(self) -> dict:
        return self._data()

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.service.save_draft(None if record_id is None else int(record_id), payload,
                                       expected_version=self.current_version)

    def delete_record(self, record_id: Any) -> None:
        self.service.delete_transfer(int(record_id), expected_version=self.current_version)
