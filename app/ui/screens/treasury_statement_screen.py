"""تقرير «💵 كشف حساب خزينة» — المرحلة 12 «التقارير» (النموذج 2 من غير الرسم البياني — اختيار المستخدم
وردوده 2026-12-10).

```
┌ [عرض ▶] [تصدير إكسل] [تحديث] [خروج]                                                        ┐
│ الخزنة [TRS-001 — … / 🧮 كل الخزائن] 🔍   العملة [الكل ▾]   من [..]   إلى [..]                 │
│ (الشهر ده) (آخر 3 شهور) (من أول السنة) (السنة كلها)  نوع المستند [الكل ▾]  بحث [….]  ☐ المسودات │
│ ┌ رصيد أول المدة ┐ ┌ المقبوضات ┐ ┌ المدفوعات ┐ ┌ رصيد آخر المدة ┐                               │
│ ╔ التاريخ │ (الخزنة) │ نوع المستند │ رقمه │ البيان │ الطرف │ مقبوضات │ مدفوعات │ الرصيد ╗ ┌ ملخص  ┐ │
│ ⏮ رصيد سابق ← الحركات بالرصيد بعد كل حركة ← إجمالي الفترة ← ⏭ رصيد آخر المدة       │ بالنوع │ │
└ N حركة · دبل كليك على السطر = يفتح المستند                         › السابق صفحة 1 من 1 التالي ‹ ┘
```
* شاشة لوحدها في «📈 التقارير» · صلاحيتين: عرض · تصدير (مش مربوطة بشاشة «كشف الحساب» في «الحسابات»).
* «كل الخزائن» بيظهر عمود «الخزنة» · العملة بتفلتر الخزائن (في «كل الخزائن») · المسودات بتشيك بوكس.
* مفيش رسم بياني ولا تجميع باليوم (ردود المستخدم) · الطباعة PDF في آخر المرحلة 12.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.services.treasury_statement_service import PAGE_SIZE, TreasuryStatementService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import BORDER_CARD, FIRST_COLUMN, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import (
    CHIP_STYLE,
    DOC_LATER,
    DOC_SCREENS,
    Opener,
    _main_window_opener,
    _pydate,
    _qdate,
    ltr,
)

ALL_ID = 0                                     # «🧮 كل الخزائن» في خانة الخزنة
IN_COLOR, OUT_COLOR, NEG_COLOR = "#087443", "#B91C1C", "#B91C1C"
LOOKUP_STYLE = ("QPushButton { background:#137A38; color:#FFFFFF; border:none; border-radius:6px; font-weight:800; }"
                "QPushButton:hover { background:#0F6B30; }")
ROW_STYLES = {"prev": ("#EFF6FF", "#1D4ED8"), "carry": ("#EFF6FF", "#1D4ED8"),
              "total": ("#E8F5EC", GREEN), "end": (GREEN, "#FFFFFF")}
DRAFT_BG = "#FFFBEB"
PERIOD_CHIPS = (("month", "الشهر ده"), ("quarter", "آخر 3 شهور"), ("ytd", "من أول السنة"), ("year", "السنة كلها"))
# الكارت ← (العنوان، لون الشريط، لون الرقم، الخلفية)
CARDS = (("prev", "رصيد أول المدة", "#2563EB", "#111827", "#FFFFFF"),
         ("debit", "المقبوضات", "#16A34A", IN_COLOR, "#FFFFFF"),
         ("credit", "المدفوعات", "#DC2626", OUT_COLOR, "#FFFFFF"),
         ("end", "رصيد آخر المدة", GREEN, GREEN, "#E8F5EC"))
TREASURY_COL = 1
LABEL_SPAN = 6                                 # صفوف الرصيد والإجمالي: الكلام ممدود على أول 6 أعمدة


def money(value: Any) -> str:
    if value in (None, ""):
        return ""
    v = Decimal(value)
    return f"{v:,.2f}" if v else ""


def amount(value: Any) -> str:
    """الرصيد: «1,500.00» · بالسالب «-200.00» · الصفر «0.00»."""
    v = Decimal(value or 0)
    return "0.00" if abs(v) < Decimal("0.005") else f"{v:,.2f}"


class TreasuryStatementScreen(BaseScreen):
    MODULE = "rep"
    TARGET = "treasury_statement"
    TITLE = "كشف حساب خزينة"
    ICON = "💵"
    LIST_TITLE = "كشف حساب خزينة"
    COLUMNS = [("entry_date", "التاريخ"), ("treasury_code", "الخزنة"), ("doc_type_name", "نوع المستند"),
               ("doc_no", "رقم المستند"), ("description", "البيان"), ("party", "الطرف"),
               ("debit", "مقبوضات"), ("credit", "مدفوعات"), ("balance", "الرصيد")]
    EXIT_LAST = True

    def __init__(self, service: TreasuryStatementService | None = None, opener: Opener | None = None,
                 parent: QWidget | None = None) -> None:
        self.service = service or TreasuryStatementService()
        self.opener = opener or _main_window_opener
        self.page = 1
        self.result: dict[str, Any] | None = None
        self._ready = False
        self._treasuries: list[dict] = []
        self._from, self._to = self.service.default_period()
        super().__init__(parent)
        self.search.hide()                                   # البحث بتاعنا في صف الفلاتر
        self._order_toolbar()
        self._wrap_table()
        list_layout = self.count_label.parentWidget().layout()
        list_layout.removeWidget(self.count_label)
        list_layout.addLayout(self._build_footer())
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.setToolTip("دبل كليك على السطر = يفتح المستند")
        self._ready = True
        self._load_choices()
        self.refresh_list()

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)                                      # مفيش فورم — تقرير بس

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.run_button = self._button("عرض ▶", "primary", self.run)
        self.run_button.setToolTip("يعرض الكشف بالفلاتر اللي فوق")
        layout.addWidget(self.run_button)

    def _order_toolbar(self) -> None:
        """عرض ▶ · تصدير إكسل · تحديث · خروج."""
        layout = self.run_button.parentWidget().layout()
        buttons = (self.run_button, self.export_button, self.refresh_button, self.exit_button)
        for button in buttons:
            layout.removeWidget(button)
        for i, button in enumerate(buttons):
            layout.insertWidget(i, button)

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("font-weight:800;")
        return label

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        # الصف الأول: الخزنة 🔍 · العملة · من · إلى
        row = QHBoxLayout()
        row.setSpacing(10)
        self.treasury_edit = LookupEdit("اكتب كود الخزنة أو اسمها…")
        self.treasury_find = QPushButton("🔍")
        self.treasury_find.setFixedSize(34, 30)
        self.treasury_find.setCursor(Qt.PointingHandCursor)
        self.treasury_find.setStyleSheet(LOOKUP_STYLE)
        self.treasury_find.setToolTip("اختار الخزنة من القايمة")
        self.treasury_find.clicked.connect(self._find_treasury)
        self.currency_combo = QComboBox()
        self.from_edit, self.to_edit = QDateEdit(), QDateEdit()
        for edit, value in ((self.from_edit, self._from), (self.to_edit, self._to)):
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)             # قبل الـ format (الـ RTL بيقلب الأجزاء)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
        row.addWidget(self._caption("الخزنة"))
        row.addWidget(self.treasury_edit, 5)
        row.addWidget(self.treasury_find)
        row.addSpacing(8)
        row.addWidget(self._caption("العملة"))
        row.addWidget(self.currency_combo, 1)
        row.addSpacing(8)
        row.addWidget(self._caption("من"))
        row.addWidget(self.from_edit, 2)
        row.addWidget(self._caption("إلى"))
        row.addWidget(self.to_edit, 2)
        layout.insertLayout(0, row)
        # الصف التاني: فترات سريعة · نوع المستند · بحث · المسودات
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.period_buttons = QButtonGroup(self)
        self.period_buttons.setExclusive(True)
        for key, text in PERIOD_CHIPS:
            chip = QPushButton(text)
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setStyleSheet(CHIP_STYLE)
            chip.setProperty("value", key)
            self.period_buttons.addButton(chip)
            row2.addWidget(chip)
        row2.addSpacing(14)
        self.type_combo = QComboBox()
        self.type_combo.addItem("الكل", None)
        self.type_combo.setMinimumWidth(170)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("🔍 بحث في البيان / الطرف / الرقم…")
        self.find_edit.setClearButtonEnabled(True)
        self.drafts_check = QCheckBox("إظهار المسودات")
        self.drafts_check.setToolTip("القيود اللي لسه مسودة (مش مترحّلة) تظهر معلّمة «مسودة» وتدخل في الرصيد")
        self.drafts_check.setStyleSheet("font-weight:800;")
        row2.addWidget(self._caption("نوع المستند"))
        row2.addWidget(self.type_combo)
        row2.addSpacing(8)
        row2.addWidget(self.find_edit, 1)
        row2.addSpacing(8)
        row2.addWidget(self.drafts_check)
        layout.insertLayout(1, row2)
        layout.insertWidget(2, self._build_header())
        layout.insertLayout(3, self._build_cards())
        self._mark_period_chip()
        self.treasury_edit.value_changed.connect(self._on_treasury)
        self.currency_combo.currentIndexChanged.connect(self._on_currency)
        self.from_edit.dateChanged.connect(self._on_dates)
        self.to_edit.dateChanged.connect(self._on_dates)
        self.period_buttons.buttonClicked.connect(self._on_period_chip)
        self.type_combo.currentIndexChanged.connect(lambda _i: self.run())
        self.find_edit.returnPressed.connect(self.run)
        self.find_edit.textChanged.connect(lambda text: self.run() if not text else None)
        self.drafts_check.toggled.connect(lambda _on: self.run())

    def _build_header(self) -> QFrame:
        card = QFrame()
        card.setObjectName("trsHeader")
        card.setStyleSheet(f"QFrame#trsHeader {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; "
                           f"border-right:4px solid {GREEN}; border-radius:6px; }}")
        box = QVBoxLayout(card)
        box.setContentsMargins(10, 6, 10, 6)
        box.setSpacing(2)
        self.title_label = QLabel("")
        self.title_label.setStyleSheet("font-weight:900; font-size:15px;")
        self.summary_label = QLabel("")
        self.summary_label.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:700;")
        self.summary_label.setWordWrap(True)
        box.addWidget(self.title_label)
        box.addWidget(self.summary_label)
        return card

    def _build_cards(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        self.cards: dict[str, tuple[QLabel, QLabel]] = {}
        for key, title, bar, fg, bg in CARDS:
            card = QFrame()
            card.setObjectName(f"card_{key}")
            card.setStyleSheet(f"QFrame#card_{key} {{ background:{bg}; border:1px solid {BORDER_CARD}; "
                               f"border-top:4px solid {bar}; border-radius:10px; }}")
            box = QVBoxLayout(card)
            box.setContentsMargins(14, 8, 14, 8)
            box.setSpacing(1)
            caption = QLabel(title)
            caption.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:800;")
            value = QLabel("—")
            value.setStyleSheet(f"color:{fg}; font-weight:900; font-size:20px;")
            value.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
            note = QLabel("")
            note.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:700; font-size:11px;")
            box.addWidget(caption)
            box.addWidget(value)
            box.addWidget(note)
            self.cards[key] = (value, note)
            row.addWidget(card, 1)
        return row

    def _wrap_table(self) -> None:
        """الجدول شمال و«ملخص بنوع الحركة» يمين جنبه (مكان الرسم البياني اللي اتشال)."""
        layout = self.table.parentWidget().layout()
        index = layout.indexOf(self.table)
        layout.removeWidget(self.table)
        side = QFrame()
        side.setObjectName("typeSide")
        side.setFixedWidth(330)
        side.setStyleSheet(f"QFrame#typeSide {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; "
                           "border-radius:8px; }")
        box = QVBoxLayout(side)
        box.setContentsMargins(8, 8, 8, 8)
        box.setSpacing(6)
        title = QLabel("🧾 ملخص بنوع الحركة")
        title.setStyleSheet(f"color:{GREEN}; font-weight:900; font-size:14px;")
        self.type_table = QTableWidget(0, 4)
        self.type_table.setHorizontalHeaderLabels(["النوع", "عدد", "داخل", "خارج"])
        self.type_table.verticalHeader().hide()
        self.type_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.type_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.type_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.type_table.setToolTip("دبل كليك على نوع = يفلتر الكشف عليه")
        self.type_table.cellDoubleClicked.connect(self._on_type_double_click)
        header = self.type_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3):
            header.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        box.addWidget(title)
        box.addWidget(self.type_table, 1)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.table, 1)
        row.addWidget(side)
        layout.insertLayout(index, row, 1)

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.addWidget(self.count_label, 1)
        self.prev_button = QPushButton("› السابق")
        self.next_button = QPushButton("التالي ‹")
        for button in (self.prev_button, self.next_button):
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(CHIP_STYLE)
        self.prev_button.clicked.connect(lambda: self._go_page(self.page - 1))
        self.next_button.clicked.connect(lambda: self._go_page(self.page + 1))
        self.page_label = QLabel("")
        self.page_label.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:800;")
        footer.addWidget(self.prev_button)
        footer.addWidget(self.page_label)
        footer.addWidget(self.next_button)
        return footer

    # ---- الاختيارات والفلاتر -------------------------------------------------------
    def _load_choices(self) -> None:
        try:
            self._treasuries = self.service.treasuries()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل الخزائن", exc)
            self._treasuries = []
        self.currency_combo.blockSignals(True)
        self.currency_combo.clear()
        self.currency_combo.addItem("كل العملات", None)
        for code in dict.fromkeys(t["currency_code"] for t in self._treasuries):
            self.currency_combo.addItem(code, code)
        self.currency_combo.blockSignals(False)
        self._fill_treasuries(ALL_ID)

    def _fill_treasuries(self, keep: Any) -> None:
        currency = self.currency_combo.currentData()
        rows = [(ALL_ID, "0", "🧮 كل الخزائن" + (f" ({currency})" if currency else ""))]
        for t in self._treasuries:
            if currency and t["currency_code"] != currency:
                continue
            text = f"{t['code']} — {t['name']}"
            if t["currency_code"] != "EGP":
                text += f" ({t['currency_code']})"
            if not t.get("is_active", True):
                text += " (موقوفة)"
            rows.append((int(t["id"]), str(t["code"]), text))
        ids = [r[0] for r in rows]
        self.treasury_edit.blockSignals(True)
        self.treasury_edit.set_items(rows, keep if keep in ids else ALL_ID)
        self.treasury_edit.blockSignals(False)

    def _find_treasury(self) -> None:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        rows = [{"id": ALL_ID, "code": "—", "name": "🧮 كل الخزائن", "currency": "الكل"}]
        rows += [{"id": int(t["id"]), "code": t["code"], "name": t["name"], "currency": t["currency_code"]}
                 for t in self._treasuries]
        dialog = LookupDialog("الخزائن", [("code", "الكود"), ("name", "الخزنة"), ("currency", "العملة")], rows,
                              parent=self)
        if dialog.exec() and dialog.selected_id is not None:
            if dialog.selected_id != ALL_ID:
                self.currency_combo.blockSignals(True)
                self.currency_combo.setCurrentIndex(0)
                self.currency_combo.blockSignals(False)
                self._fill_treasuries(dialog.selected_id)
            self.treasury_edit.set_value(dialog.selected_id)

    def _on_treasury(self, value: Any) -> None:
        if value is not None:
            self.run()

    def _on_currency(self, _index: int) -> None:
        self._fill_treasuries(self.treasury_edit.currentData())
        self.run()

    def _on_dates(self, *_args: Any) -> None:
        self._mark_period_chip()
        self.run()

    def _chip_range(self, key: str) -> tuple[dt.date, dt.date]:
        """الشهر ده / آخر 3 شهور لحد «إلى» · من أول السنة لحد النهارده · السنة كلها (سنة «إلى»)."""
        to = _pydate(self.to_edit.date())
        if key == "month":
            return to.replace(day=1), to
        if key == "quarter":
            month = to.month - 2
            year = to.year + (month - 1) // 12
            return dt.date(year, (month - 1) % 12 + 1, 1), to
        if key == "ytd":
            today = dt.date.today()
            return self.service.year_start(today), today
        return self.service.year_start(to), self.service.year_end(to)

    def _on_period_chip(self, chip: QPushButton) -> None:
        start, end = self._chip_range(chip.property("value"))
        self._ready, ready = False, self._ready
        self.from_edit.setDate(_qdate(start))
        self.to_edit.setDate(_qdate(end))
        self._ready = ready
        self._mark_period_chip()
        self.run()

    def _mark_period_chip(self) -> None:
        """أول فترة سريعة بتطابق «من» و«إلى» بتتعلّم (ولو مفيش ← ولا واحدة)."""
        start, end = _pydate(self.from_edit.date()), _pydate(self.to_edit.date())
        found = False
        self.period_buttons.setExclusive(False)
        for chip in self.period_buttons.buttons():
            try:
                on = not found and self._chip_range(chip.property("value")) == (start, end)
            except Exception:  # noqa: BLE001
                on = False
            found = found or on
            chip.setChecked(on)
        self.period_buttons.setExclusive(True)

    def filters(self) -> dict[str, Any]:
        value = self.treasury_edit.currentData()
        is_all = value in (None, ALL_ID)
        return {"treasury_id": None if is_all else int(value),
                "currency": self.currency_combo.currentData() if is_all else None,
                "date_from": _pydate(self.from_edit.date()), "date_to": _pydate(self.to_edit.date()),
                "include_drafts": self.drafts_check.isChecked(), "source_type": self.type_combo.currentData(),
                "search": self.find_edit.text().strip()}

    def run(self) -> None:
        """«عرض ▶» = الكشف من أول صفحة بالفلاتر الحالية."""
        if not self._ready:
            return
        self.page = 1
        self.refresh_list()

    def refresh_screen(self) -> None:
        keep = self.treasury_edit.currentData()
        self._load_choices()
        self._fill_treasuries(keep)
        self.refresh_list()

    def _go_page(self, page: int) -> None:
        pages = self.result["pages"] if self.result else 1
        self.page = max(1, min(pages, page))
        self.refresh_list()

    # ---- البيانات ----------------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        if not self._ready:
            return []
        self.result = None
        self.result = self.service.statement(page=self.page, page_size=PAGE_SIZE, **self.filters())
        self.page = self.result["page"]
        return self.result["rows"]

    def fetch_record(self, record_id: Any) -> dict | None:
        return None

    def fill_form(self, record: dict) -> None:
        """مفيش فورم."""

    def clear_form(self) -> None:
        """مفيش فورم."""

    def _on_selection(self) -> None:
        """اختيار سطر مابيعملش حاجة (الدبل كليك هو اللي بيفتح المستند)."""

    def open_lookup(self) -> None:
        """F1 ← خانة «الخزنة»."""
        self.treasury_edit.setFocus()
        self.treasury_edit.selectAll()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        kind = row.get("kind")
        if kind != "line":
            if key == "entry_date":
                return row.get("label", "")
            if key in ("debit", "credit") and kind == "total":
                return f"{Decimal(row[key]):,.2f}"
            if key == "balance" and kind in ("prev", "carry", "end"):
                return amount(row["balance"])
            return ""
        if key == "entry_date":
            return value.strftime("%d-%m-%Y") if value else ""
        if key in ("debit", "credit"):
            return money(value)
        if key == "balance":
            return amount(value)
        return "" if value is None else str(value)

    def refresh_list(self) -> None:
        self.table.clearSpans()
        super().refresh_list()
        if not self._ready:                       # وقت البناء (قبل الكروت والملخص)
            return
        self.table.setColumnHidden(TREASURY_COL, not (self.result and self.result["is_all"]))
        self._paint_rows()
        self._update_header()
        self._update_cards()
        self._update_types()
        self._fit_columns()

    def _fit_columns(self) -> None:
        """عرض الأعمدة على أطول كلام (بالخط العريض) — والبيان واخد الباقي."""
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        bold = QFont(self.table.font())
        bold.setBold(True)
        metrics = QFontMetrics(bold)
        desc = next(c for c, (k, _t) in enumerate(self.COLUMNS) if k == "description")
        for c, (key, title) in enumerate(self.COLUMNS):
            if key == "description":
                continue
            texts = [title] + [self.table.item(r, c).text() for r, row in enumerate(self.table.rows)
                               if self.table.item(r, c) is not None
                               and (row["kind"] == "line" or c >= LABEL_SPAN)]
            header.setSectionResizeMode(c, QHeaderView.Interactive)
            self.table.setColumnWidth(c, min(320, max(metrics.horizontalAdvance(t) for t in texts) + 28))
        header.setSectionResizeMode(desc, QHeaderView.Stretch)
        self.table.setTextElideMode(Qt.ElideNone)

    def _paint_rows(self) -> None:
        bold = QFont()
        bold.setBold(True)
        cols = len(self.COLUMNS)
        bal = cols - 1
        for r, row in enumerate(self.table.rows):
            kind = row["kind"]
            if kind == "line":
                for c, color in ((cols - 3, IN_COLOR), (cols - 2, OUT_COLOR)):
                    item = self.table.item(r, c)
                    if item is not None and item.text():
                        item.setForeground(QBrush(QColor(color)))
                        item.setFont(bold)
                for c in (4, 5):
                    item = self.table.item(r, c)
                    if item is not None:
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                party = self.table.item(r, 5)
                if party is not None and row.get("party_kind_name"):
                    party.setToolTip(row["party_kind_name"])
                treasury = self.table.item(r, TREASURY_COL)
                if treasury is not None:
                    treasury.setToolTip(row.get("treasury_name") or "")
                balance = self.table.item(r, bal)
                if balance is not None:
                    balance.setFont(bold)
                    if Decimal(row["balance"]) < 0:
                        balance.setForeground(QBrush(QColor(NEG_COLOR)))
                        balance.setText("\u200e" + balance.text())      # علامة السالب على الشمال (RTL)
                if row.get("is_draft"):
                    for c in range(cols):
                        item = self.table.item(r, c)
                        if item is not None:
                            item.setBackground(QBrush(QColor(DRAFT_BG)))
                elif self.table.item(r, 0) is not None:
                    self.table.item(r, 0).setBackground(QColor(FIRST_COLUMN))
                continue
            bg, fg = ROW_STYLES[kind]
            for c in range(cols):
                item = self.table.item(r, c)
                if item is None:
                    continue
                item.setBackground(QBrush(QColor(bg)))
                item.setForeground(QBrush(QColor(fg)))
                item.setFont(bold)
            balance = self.table.item(r, bal)
            if balance is not None and kind != "total" and Decimal(row["balance"]) < 0:
                balance.setText("‎" + balance.text())          # علامة السالب على الشمال (RTL)
            self.table.setSpan(r, 0, 1, LABEL_SPAN)
            label = self.table.item(r, 0)
            if label is not None:
                label.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)

    def _update_header(self) -> None:
        res = self.result
        if res is None:
            self.title_label.setText("💵 اختار الخزنة")
            self.summary_label.setText("")
            self.count_label.setText("")
            self._update_paging()
            return
        if res["is_all"]:
            title = "🧮 كل الخزائن" + (f" — عملة {res['currency']}" if res["currency"] else "")
            title += f"  ({len(res['treasuries'])} خزنة)"
        else:
            t = res["treasuries"][0]
            title = f"💵 {ltr(t['code'])}  {t['name']}"
            if t["currency_code"] != "EGP":
                title += f"  — عملة {t['currency_code']} (الأرقام بالجنيه)"
        self.title_label.setText(title)
        state = "شامل المسودات" if res["include_drafts"] else "المرحّل بس"
        text = (f"من {ltr(res['date_from'].strftime('%d-%m-%Y'))} إلى {ltr(res['date_to'].strftime('%d-%m-%Y'))} · "
                f"{state} · الأرصدة بالجنيه")
        if res["is_all"]:
            text += " · التحويل بين خزنتين مابيظهرش (صافيه صفر)"
        self.summary_label.setText(text)
        shown = f"{res['shown']:,} من {res['lines']:,} حركة (فلتر)" if res["filtered"] else f"{res['lines']:,} حركة"
        self.count_label.setText(f"{shown} في الفترة · دبل كليك على السطر = يفتح المستند")
        self._update_paging()

    def _update_cards(self) -> None:
        res = self.result
        for key, (value, note) in self.cards.items():
            if res is None:
                value.setText("—")
                note.setText("")
                continue
            value.setText(amount(res[key]))
            fg = next(c[3] for c in CARDS if c[0] == key)
            negative = key in ("prev", "end") and Decimal(res[key]) < 0
            value.setStyleSheet(f"color:{NEG_COLOR if negative else fg}; font-weight:900; font-size:20px;")
        if res is None:
            return
        self.cards["prev"][1].setText(f"قبل {res['date_from'].strftime('%d-%m-%Y')}")
        self.cards["debit"][1].setText(f"{res['in_count']:,} حركة")
        self.cards["credit"][1].setText(f"{res['out_count']:,} حركة")
        self.cards["end"][1].setText(f"في {res['date_to'].strftime('%d-%m-%Y')}")

    def _update_types(self) -> None:
        res = self.result
        types = res["by_type"] if res else []
        self.type_table.setRowCount(len(types))
        for r, t in enumerate(types):
            cells = (t["type_name"], f"{t['lines']:,}", money(t["debit"]), money(t["credit"]))
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, t["source_type"])
                if c:
                    item.setTextAlignment(Qt.AlignCenter)
                if c == 2:
                    item.setForeground(QBrush(QColor(IN_COLOR)))
                if c == 3:
                    item.setForeground(QBrush(QColor(OUT_COLOR)))
                self.type_table.setItem(r, c, item)
        # قايمة «نوع المستند» = الأنواع اللي ليها حركة في الفترة (من غير ما تعيد العرض)
        current = self.type_combo.currentData()
        self.type_combo.blockSignals(True)
        self.type_combo.clear()
        self.type_combo.addItem("الكل", None)
        for t in types:
            self.type_combo.addItem(t["type_name"], t["source_type"])
        index = self.type_combo.findData(current) if current else 0
        self.type_combo.setCurrentIndex(max(0, index))
        self.type_combo.blockSignals(False)

    def _on_type_double_click(self, r: int, _c: int) -> None:
        item = self.type_table.item(r, 0)
        if item is None:
            return
        index = self.type_combo.findData(item.data(Qt.UserRole))
        if index >= 0:
            self.type_combo.setCurrentIndex(index)

    def _update_paging(self) -> None:
        if not hasattr(self, "prev_button"):
            return
        pages = self.result["pages"] if self.result else 1
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.page_label.setText(f"صفحة {self.page} من {pages}")
        for widget in (self.prev_button, self.next_button, self.page_label):
            widget.setVisible(pages > 1)

    # ---- فتح المستند -------------------------------------------------------------
    def _on_double_click(self, r: int, _c: int) -> None:
        if 0 <= r < len(self.table.rows):
            self.open_row(self.table.rows[r])

    def open_row(self, row: dict) -> None:
        if row.get("kind") != "line":
            return
        key = DOC_SCREENS.get(row.get("source_type"))
        if key is None:
            messages.info(self, "فتح المستند", DOC_LATER.format(name=row.get("doc_type_name") or row.get("doc_no")))
            return
        try:
            window = self.opener(key)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر فتح المستند", exc)
            return
        if window is None:
            return
        if key == "journal_entries" and hasattr(window, "load"):
            if window.load(row["entry_id"]) and hasattr(window, "table"):
                if not window.table.select_id(row["entry_id"]):
                    window.table.clearSelection()

    # ---- تصدير إكسل (الكشف كله — مش الصفحة بس) --------------------------------------
    def export_excel(self) -> None:
        if not self.can("export") or self.result is None:
            return
        res = self.result
        name = "كل الخزائن" if res["is_all"] else f"{res['treasuries'][0]['code']} {res['treasuries'][0]['name']}"
        title = f"كشف حساب خزينة {name}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx".replace("/", "-"),
                                              "Excel (*.xlsx)")
        if not path:
            return
        try:
            full = self.service.statement(page=1, page_size=None, **self.filters())
            columns = [c for c in self.COLUMNS if full["is_all"] or c[0] != "treasury_code"]
            export_rows_to_excel(Path(path), "كشف حساب خزينة", columns, full["rows"], self.format_cell)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر الكشف ({full['shown']:,} حركة).")
