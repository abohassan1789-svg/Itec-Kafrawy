"""«🏛 الميزانية العمومية» (قائمة المركز المالي) — المرحلة 12 «التقارير» (تاني القوائم المالية — النموذج 3 «جنب بعض»،
اختيار المستخدم 2026-12-13 — mockups/phase12/07_balance_sheet.html).

```
┌ [عرض ▶] [تصدير إكسل] [⚙ الأعمدة] [تحديث] [خروج]                                                       ┐
│ في تاريخ [..]  (النهارده)(آخر الشهر ده)(آخر الشهر اللي فات)(آخر السنة اللي فاتت)                          │
│ مستوى التفصيل (الأقسام)(الحسابات الرئيسية)(كل الحسابات)   ☑ % من إجمالي الأصول   ☑ بعد الإقفال             │
│ ┌ إجمالي الأصول ┐ ┌ إجمالي الخصوم ┐ ┌ حقوق الملكية ┐ ┌ رأس المال العامل ┐                                    │
│ ╔ 🏦 الأصول │ في … ╗  ╔ 📄 الخصوم وحقوق الملكية │ في … ╗                                                    │
│ ⚖ الأصول … = الخصوم … + حقوق الملكية … ✔ متوازنة                                                        │
│ نسبة التداول · السريعة · النقدية · المديونية · الملكية                                                    │
└ N حساب · كليك على ▸ يفتح الفرعي · دبل كليك = «📒 دفتر الأستاذ» (وعلى صافي ربح السنة = «📊 قائمة الدخل»)     ┘
```
* الجدول اليمين (``self.table``) = الأصول · الشمال (``self.le_table``) = الخصوم وحقوق الملكية — نفس الأعمدة.
* بيفتح على **آخر الشهر ده** و«الحسابات الرئيسية» · السالب بين قوسين (مجمع الإهلاك · مسحوبات الشركاء).
* **⚙ الأعمدة**: «الكود» و«% من إجمالي الأصول» (والـ ☑ فوق هو نفس عمود النسبة — مقفول افتراضياً زي النموذج 3).
* الإكسل: الأصول ثم الخصوم وحقوق الملكية. الطباعة: الجانبان جنب بعض بالصفوف والأعمدة الظاهرة + التوازن والنسب.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.printing.balance_sheet import balance_sheet_pdf, ratio_text
from app.printing.income_statement import paren, percent
from app.printing.statement_job import StatementRequest
from app.services.balance_sheet_service import DEFAULT_LEVEL, LEVELS, SIDE_NAMES, BalanceSheetService, visible_rows
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import BORDER_CARD, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import CHIP_STYLE, Opener, _main_window_opener, _pydate, _qdate, ltr
from app.ui.screens.trade_report_print import ReportPrintMixin

LEDGER_SCREEN = "general_ledger"
INCOME_SCREEN = "income_statement"
COLUMNS_ALL = [("code", "الكود"), ("name", "البند"), ("amount", "المبلغ (بالجنيه)"), ("pct", "% من إجمالي الأصول")]
LOCKED_COLUMNS = ("name", "amount")
MONEY_START = 2
NEG_COLOR = "#B91C1C"
ROW_STYLES = {"section": ("#F1F5F9", "#0F172A"), "section_total": ("#E8F5EC", GREEN),
              "subtotal": ("#E8F5EC", GREEN), "grand": ("#1F2D3D", "#FFFFFF"),
              "profit": ("#F0FDF4", "#087443"), "profit_loss": ("#FEF2F2", "#B91C1C"),
              "part": ("#DCFCE7", "#065F46"), "check": ("#E8F5EC", GREEN), "ratio": ("#FFFFFF", "#111827")}
DATE_CHIPS = (("today", "النهارده"), ("month_end", "آخر الشهر ده"), ("last_month_end", "آخر الشهر اللي فات"),
              ("last_year_end", "آخر السنة اللي فاتت"))
CARDS = (("assets", "إجمالي الأصول", "#2563EB", "#111827", "#FFFFFF"),
         ("liab", "إجمالي الخصوم", "#DC2626", "#B91C1C", "#FFFFFF"),
         ("eq", "حقوق الملكية", "#16A34A", "#087443", "#FFFFFF"),
         ("wc", "رأس المال العامل", "#7C3AED", "#6D28D9", "#FFFFFF"))
TOTAL_KINDS = ("section", "section_total", "subtotal", "grand", "part", "check", "ratio")


class BalanceSheetScreen(ReportPrintMixin, ColumnChooserMixin, BaseScreen):
    DATE_FILTERS = True
    MODULE = "rep"
    TARGET = "balance_sheet"
    TITLE = "الميزانية العمومية"
    ICON = "🏛"
    LIST_TITLE = "الميزانية العمومية (قائمة المركز المالي)"
    EXIT_LAST = True
    COLUMNS = COLUMNS_ALL
    DEFAULT_COLUMNS = ("code", "name", "amount")    # النموذج 3 من غير عمود النسبة (☑ بيظهّره)
    LOCKED_COLUMNS = LOCKED_COLUMNS
    MONEY_START = MONEY_START

    def __init__(self, service: BalanceSheetService | None = None, opener: Opener | None = None,
                 parent: QWidget | None = None, prefs: UserPrefsService | None = None,
                 today: dt.date | None = None) -> None:
        self.service = service or BalanceSheetService()
        self.opener = opener or _main_window_opener
        self.today = today or dt.date.today()
        self.result: dict[str, Any] | None = None
        self.level = DEFAULT_LEVEL
        self.open_groups: set[str] = set()
        self._requery = True
        self._ready = False
        self._as_of = self.service.default_date(self.today)
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        self._build_sides()
        for table in (self.table, self.le_table):
            table.cellClicked.connect(lambda r, c, t=table: self._on_click(t, r, c))
            table.cellDoubleClicked.connect(lambda r, c, t=table: self._on_double_click(t, r, c))
            table.setToolTip("كليك على ▸ يفتح الحسابات الفرعية · دبل كليك على حساب = «📒 دفتر الأستاذ» من أول "
                             "السنة · وعلى صافي ربح السنة = «📊 قائمة الدخل»")
        self._ready = True
        self.run()

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def _make_print_request(self) -> StatementRequest:
        service = type(self.service)
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.statement,
            filters=self.filters(), columns=tuple(self.shown_columns()), render=balance_sheet_pdf,
            options=dict(level=self.level, open_groups=frozenset(self.open_groups)),
        )

    def _build_sides(self) -> None:
        """الجدولين جنب بعض (الأصول يمين) + شريط التوازن والنسب تحتهم."""
        layout = self.table.parentWidget().layout()
        index = layout.indexOf(self.table)
        layout.removeWidget(self.table)
        self.le_table = DataTable(self.COLUMNS, formatter=self.format_cell)
        sides = QHBoxLayout()
        sides.setSpacing(10)
        sides.addWidget(self.table, 1)                    # RTL: أول عنصر = يمين
        sides.addWidget(self.le_table, 1)
        layout.insertLayout(index, sides, 1)
        self.balance_label = QLabel("")
        self.balance_label.setObjectName("bsCheck")
        self.balance_label.setTextFormat(Qt.RichText)
        self.balance_label.setWordWrap(True)
        layout.insertWidget(index + 1, self.balance_label)
        layout.insertLayout(index + 2, self._build_ratios())

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("font-weight:800;")
        return label

    @staticmethod
    def _chip(text: str, value: Any, group: QButtonGroup) -> QPushButton:
        chip = QPushButton(text)
        chip.setCheckable(True)
        chip.setCursor(Qt.PointingHandCursor)
        chip.setStyleSheet(CHIP_STYLE)
        chip.setProperty("value", value)
        group.addButton(chip)
        return chip

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        # الصف الأول: في تاريخ · تواريخ سريعة · مستوى التفصيل · ☑ % · ☑ بعد الإقفال
        row = QHBoxLayout()
        row.setSpacing(8)
        self.date_edit = DateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setLayoutDirection(Qt.LeftToRight)
        self.date_edit.setDisplayFormat("dd/MM/yyyy")
        self.date_edit.setDate(_qdate(self._as_of))
        self.date_edit.setMinimumWidth(120)
        row.addWidget(self._caption("في تاريخ"))
        row.addWidget(self.date_edit)
        row.addSpacing(6)
        self.date_buttons = QButtonGroup(self)
        self.date_buttons.setExclusive(True)
        for key, text in DATE_CHIPS:
            row.addWidget(self._chip(text, key, self.date_buttons))
        row.addSpacing(14)
        self.closing_check = QCheckBox("بعد الإقفال")
        self.closing_check.setStyleSheet("font-weight:800;")
        self.closing_check.setToolTip("يدخّل قيد إقفال السنة (ربح السنة المقفولة يبان جوه «الأرباح المحتجزة») — "
                                      "الإجمالي واحد في الحالتين")
        row.addWidget(self.closing_check)
        row.addStretch(1)
        layout.insertLayout(0, row)
        # الصف التاني: مستوى التفصيل · ☑ %
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._caption("مستوى التفصيل"))
        self.level_buttons = QButtonGroup(self)
        self.level_buttons.setExclusive(True)
        for value, text in LEVELS.items():
            chip = self._chip(text, value, self.level_buttons)
            chip.setChecked(value == self.level)
            row.addWidget(chip)
        row.addSpacing(14)
        self.pct_check = QCheckBox("% من إجمالي الأصول")
        self.pct_check.setStyleSheet("font-weight:800;")
        self.pct_check.setToolTip("عمود النسبة من إجمالي الأصول (نفس «⚙ الأعمدة»)")
        self.pct_check.setChecked("pct" in self.visible_keys)
        row.addWidget(self.pct_check)
        row.addStretch(1)
        layout.insertLayout(1, row)
        layout.insertWidget(2, self._build_header())
        layout.insertLayout(3, self._build_cards())
        self._mark_date_chip()
        self.date_edit.dateChanged.connect(self._on_date)
        self.date_buttons.buttonClicked.connect(self._on_date_chip)
        self.level_buttons.buttonClicked.connect(lambda chip: self.set_level(int(chip.property("value"))))
        self.pct_check.toggled.connect(lambda on: self.set_column_visible("pct", on))
        self.closing_check.toggled.connect(lambda _on: self.run())

    def _build_header(self) -> QFrame:
        card = QFrame()
        card.setObjectName("bsHeader")
        card.setStyleSheet(f"QFrame#bsHeader {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; "
                           f"border-right:4px solid {GREEN}; border-radius:6px; }}")
        box = QVBoxLayout(card)
        box.setContentsMargins(10, 6, 10, 6)
        box.setSpacing(2)
        self.title_label = QLabel("")
        self.title_label.setStyleSheet("font-weight:900; font-size:15px;")
        self.summary_label = QLabel("")
        self.summary_label.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:700;")
        self.summary_label.setWordWrap(False)
        box.addWidget(self.title_label)
        box.addWidget(self.summary_label)
        return card

    def _build_cards(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        self.cards: dict[str, tuple[QLabel, QLabel, QLabel, QFrame]] = {}
        for key, title, bar, fg, bg in CARDS:
            card = QFrame()
            card.setObjectName(f"card_{key}")
            card.setStyleSheet(f"QFrame#card_{key} {{ background:{bg}; border:1px solid {BORDER_CARD}; "
                               f"border-top:4px solid {bar}; border-radius:10px; }}")
            box = QVBoxLayout(card)
            box.setContentsMargins(12, 4, 12, 4)
            box.setSpacing(0)
            caption = QLabel(title)
            caption.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:800;")
            value = QLabel("—")
            value.setStyleSheet(f"color:{fg}; font-weight:900; font-size:18px;")
            value.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
            note = QLabel("")
            note.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:700; font-size:11px;")
            box.addWidget(caption)
            box.addWidget(value)
            box.addWidget(note)
            self.cards[key] = (caption, value, note, card)
            row.addWidget(card, 1)
        return row

    def _build_ratios(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.ratio_labels: dict[str, tuple[QLabel, QLabel]] = {}
        for key in ("current", "quick", "cash", "debt", "equity"):
            card = QFrame()
            card.setObjectName(f"ratio_{key}")
            card.setStyleSheet(f"QFrame#ratio_{key} {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; "
                               "border-radius:8px; }")
            box = QHBoxLayout(card)
            box.setContentsMargins(10, 4, 10, 4)
            box.setSpacing(6)
            top = QLabel("")
            top.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:800;")
            value = QLabel("—")
            value.setStyleSheet("font-weight:900; font-size:15px;")
            value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
            box.addWidget(top)
            box.addWidget(value, 1)
            self.ratio_labels[key] = (top, value)
            row.addWidget(card, 1)
        return row

    # ---- الفلاتر -----------------------------------------------------------------
    def _on_date(self, *_args: Any) -> None:
        self._mark_date_chip()
        self.run()

    def _on_date_chip(self, chip: QPushButton) -> None:
        self.set_date(self.service.quick_dates(self.today)[chip.property("value")])

    def set_date(self, as_of: dt.date) -> None:
        self._ready, ready = False, self._ready
        self.date_edit.setDate(_qdate(as_of))
        self._ready = ready
        self._mark_date_chip()
        self.run()

    def _mark_date_chip(self) -> None:
        current = _pydate(self.date_edit.date())
        try:
            dates = self.service.quick_dates(self.today)
        except Exception:  # noqa: BLE001
            dates = {}
        found = False
        self.date_buttons.setExclusive(False)
        for chip in self.date_buttons.buttons():
            on = not found and dates.get(chip.property("value")) == current
            found = found or on
            chip.setChecked(on)
        self.date_buttons.setExclusive(True)

    def set_level(self, level: int) -> None:
        """مستوى التفصيل (1 الأقسام · 2 الحسابات الرئيسية · 3 كل الحسابات) — من غير ما يقرا من القاعدة تاني."""
        self.level = int(level) if int(level) in LEVELS else DEFAULT_LEVEL
        self.open_groups = set()
        for chip in self.level_buttons.buttons():
            chip.setChecked(int(chip.property("value")) == self.level)
        self.refresh_list()

    def toggle_group(self, key: str) -> None:
        """▸ / ▾ على الحساب الرئيسي (في «الحسابات الرئيسية» بس)."""
        if self.level != 2:
            return
        self.open_groups.symmetric_difference_update({key})
        self.refresh_list()

    def filters(self) -> dict[str, Any]:
        return {"as_of": _pydate(self.date_edit.date()), "include_closing": self.closing_check.isChecked()}

    def run(self) -> None:
        """«عرض ▶» = الميزانية من القاعدة في التاريخ الحالي."""
        if not self._ready:
            return
        self._requery = True
        self.refresh_list()

    def refresh_screen(self) -> None:
        self.run()

    # ---- البيانات ----------------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        if not self._ready or self.invalid_filters():
            return []
        if self._requery or self.result is None:
            self._requery = False
            self.result = None
            self.result = self.service.statement(**self.filters())
        return visible_rows(self.result, "assets", self.level, self.open_groups)

    def fetch_record(self, record_id: Any) -> dict | None:
        return None

    def fill_form(self, record: dict) -> None:
        """مفيش فورم."""

    def clear_form(self) -> None:
        """مفيش فورم."""

    def _on_selection(self) -> None:
        """اختيار سطر مابيعملش حاجة (الكليك بيفتح / يقفل والدبل كليك بيفتح دفتر الأستاذ)."""

    def open_lookup(self) -> None:
        """F1 ← خانة التاريخ."""
        self.date_edit.setFocus()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        kind = row.get("kind")
        if kind in TOTAL_KINDS:
            if key == self._anchor:
                return row.get("name", "")
            if key == "amount":
                return row["text"] if "text" in row else paren(row.get("amount"))
            if key == "pct":
                return percent(row.get("pct"))
            return ""
        if key == "name":
            indent = "      " * int(row.get("depth") or 0)
            if kind == "group":
                if getattr(self, "_exporting", False):
                    return row["name"]
                mark = ("▾" if row.get("open") else "▸") if row.get("has_children") else "  "
                return f"{mark} {row['name']}"
            if kind == "profit":
                return row["name"] if getattr(self, "_exporting", False) else f"📊 {row['name']}"
            return f"{indent}{row['name']}"
        if key == "amount":
            return paren(value)
        if key == "pct":
            return percent(value)
        return "" if value is None else str(value)

    def _clear_statement(self) -> None:
        self.result = None
        self.open_groups.clear()
        if not getattr(self, "_ready", False):
            return
        for table in (self.table, self.le_table):
            table.clearSpans()
            table.set_rows([])
        self.update_extra_buttons()
        self._update_header()
        self._update_cards()
        self._update_balance()
        for _, value in self.ratio_labels.values():
            value.setText("—")
            value.parentWidget().setToolTip("")

    def refresh_list(self) -> None:
        self.table.clearSpans()
        self._apply_columns()
        if not super().refresh_list():
            self._clear_statement()
            return
        self.update_extra_buttons()
        if not getattr(self, "_ready", False):
            return
        self.le_table.clearSpans()
        shown = set(self.shown_keys())
        for c, (key, _t) in enumerate(self.COLUMNS):
            self.le_table.setColumnHidden(c, key not in shown)
        self.le_table.set_rows(visible_rows(self.result, "le", self.level, self.open_groups)
                               if self.result is not None else [])
        self.pct_check.blockSignals(True)
        self.pct_check.setChecked("pct" in shown)
        self.pct_check.blockSignals(False)
        for table in (self.table, self.le_table):
            self._paint_rows(table)
            self._fit_columns(table)
        self._update_header()
        self._update_cards()
        self._update_balance()
        self._update_ratios()

    def _fit_columns(self, table: DataTable) -> None:
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        widths = {"code": 70, "amount": 150, "pct": 100}
        side = "assets" if table is self.table else "le"
        as_of = self.result["as_of"].strftime("%d-%m-%Y") if self.result else ""
        titles = {"name": SIDE_NAMES[side], "amount": f"في {as_of}" if as_of else "المبلغ (بالجنيه)",
                  "pct": "% من الأصول"}
        for c, (key, title) in enumerate(COLUMNS_ALL):
            item = table.horizontalHeaderItem(c)
            if item is not None:
                item.setText(titles.get(key, title))
            if key == "name":
                header.setSectionResizeMode(c, QHeaderView.Stretch)
            else:
                header.setSectionResizeMode(c, QHeaderView.Interactive)
                table.setColumnWidth(c, widths[key])
        table.setTextElideMode(Qt.ElideNone)

    def _paint_rows(self, table: DataTable) -> None:
        bold = QFont()
        bold.setBold(True)
        cols = len(COLUMNS_ALL)
        col_of = {key: c for c, (key, _t) in enumerate(COLUMNS_ALL)}
        anchor, span = self.anchor_col(), self.label_span()
        for r, row in enumerate(table.rows):
            kind = row["kind"]
            items = [table.item(r, c) for c in range(cols)]
            for c, item in enumerate(items):
                if item is None:
                    continue
                key = COLUMNS_ALL[c][0]
                align = Qt.AlignRight if key == "name" or (key == "code" and kind in TOTAL_KINDS) \
                    else Qt.AlignHCenter if key == "code" else Qt.AlignLeft
                item.setTextAlignment(align | Qt.AlignAbsolute | Qt.AlignVCenter)
            if kind in ("group", "account"):
                amount = Decimal(row.get("amount") or 0)
                for key in ("amount", "pct"):
                    item = items[col_of[key]]
                    if item is not None and amount < 0:
                        item.setForeground(QBrush(QColor(NEG_COLOR)))
                if kind == "group":
                    for item in items:
                        if item is not None:
                            item.setFont(bold)
                tip = ("كليك = يفتح / يقفل الحسابات الفرعية · " if kind == "group" and row.get("has_children")
                       else "") + "دبل كليك = «📒 دفتر الأستاذ» للحساب ده من أول السنة لحد التاريخ"
                if row.get("carried") and abs(Decimal(row["carried"])) >= Decimal("0.005"):
                    tip += f" · فيه أرباح سنين لسه ماتقفلتش {paren(row['carried'])} (زي ميزان المراجعة)"
                for item in items:
                    if item is not None:
                        item.setToolTip(tip)
                continue
            style = ("profit_loss" if row.get("loss") else "profit") if kind == "profit" else kind
            bg, fg = ROW_STYLES[style]
            for item in items:
                if item is None:
                    continue
                item.setBackground(QBrush(QColor(bg)))
                item.setForeground(QBrush(QColor(fg)))
                item.setFont(bold)
                if kind == "profit":
                    item.setToolTip("دبل كليك = «📊 قائمة الدخل» من أول السنة لحد التاريخ")
            if kind == "section":
                table.setSpan(r, anchor, 1, cols - anchor)
            elif kind in TOTAL_KINDS and span > 1:
                table.setSpan(r, anchor, 1, span)

    def _update_header(self) -> None:
        res = self.result
        if res is None:
            self.title_label.setText(f"{self.ICON} {self.LIST_TITLE}")
            self.summary_label.setText("")
            self.count_label.setText("")
            return
        self.title_label.setText(f"{self.ICON} {self.LIST_TITLE} — في {ltr(res['as_of'].strftime('%d-%m-%Y'))}")
        closing = "بعد قيد إقفال السنة" if res["include_closing"] else "من غير قيد الإقفال"
        text = (f"القيود المرحّلة بس ({closing}) · بالجنيه · = ميزان المراجعة لنفس التاريخ · ربح السنة من "
                f"{ltr(res['year_start'].strftime('%d-%m-%Y'))} = «📊 قائمة الدخل»")
        carried = ""
        if abs(res["carried"]) >= Decimal("0.005"):
            carried = f" · أرباح سنين لسه ماتقفلتش {paren(res['carried'])} على «الأرباح المحتجزة» (زي الميزان)"
        self.summary_label.setText(text)
        self.summary_label.setToolTip(text + carried)
        if not res["accounts"] and abs(res["totals"]["profit"]) < Decimal("0.005"):
            self.count_label.setText("مفيش أرصدة لحد التاريخ ده.")
        else:
            self.count_label.setText(f"{res['accounts']:,} حساب ليه رصيد · كليك على ▸ يفتح الفرعي · دبل كليك على "
                                     "حساب = «📒 دفتر الأستاذ» · وعلى صافي ربح السنة = «📊 قائمة الدخل»" + carried)

    def _update_cards(self) -> None:
        res = self.result
        for key, (caption, value, note, _card) in self.cards.items():
            if res is None:
                value.setText("—")
                note.setText("")
                continue
            t = res["totals"]
            share = lambda v: next((percent(r["value"]) for r in res["ratios"]  # noqa: E731
                                    if r["key"] == v and r["value"] is not None), "")
            if key == "assets":
                value.setText(paren(t["assets"]))
                note.setText(f"متداولة {paren(t['ca'])} · غير متداولة {paren(t['nca'])}")
            elif key == "liab":
                value.setText(paren(t["liab"]))
                pre = f"{share('debt')} من الأصول · " if share("debt") else ""
                note.setText(f"{pre}متداولة {paren(t['cl'])}")
            elif key == "eq":
                value.setText(paren(t["eq"]))
                pre = f"{share('equity')} من الأصول · " if share("equity") else ""
                word = "خسارة" if res["profit_loss"] else "ربح"
                note.setText(f"{pre}منها {word} السنة {paren(t['profit'])}")
            else:
                value.setText(paren(t["wc"]))
                current = next(r for r in res["ratios"] if r["key"] == "current")
                note.setText(f"المتداولة − الخصوم المتداولة · نسبة التداول {ratio_text(current)}")

    def _balance_text(self) -> str:
        t = self.result["totals"]
        status = "✔ متوازنة" if self.result["balanced"] else f"✖ فرق {paren(t['diff'])}"
        return (f"⚖ الأصول {paren(t['assets'])} = الخصوم {paren(t['liab'])} + حقوق الملكية {paren(t['eq'])} "
                f"{status}")

    def _update_balance(self) -> None:
        if self.result is None:
            self.balance_label.setText("")
            return
        ok = self.result["balanced"]
        bg, border, fg = ("#E8F5EC", "#BFE6CF", GREEN) if ok else ("#FEF2F2", "#FECACA", "#B91C1C")
        self.balance_label.setStyleSheet(f"QLabel#bsCheck {{ background:{bg}; border:1px solid {border}; "
                                         f"border-radius:6px; padding:6px 10px; color:{fg}; font-weight:800; }}")
        as_of = ltr(self.result["as_of"].strftime("%d-%m-%Y"))
        self.balance_label.setText(f"{self._balance_text()} <span style='color:{TEXT_MUTED}'>· = ميزان المراجعة "
                                   f"في {as_of}</span>")

    def _update_ratios(self) -> None:
        res = self.result
        for r in (res["ratios"] if res else []):
            top, value = self.ratio_labels[r["key"]]
            top.setText(r["name"])
            value.setText(ratio_text(r))
            top.parentWidget().setToolTip(f"{r['name']} = {r['note']}")

    # ---- كليك / دبل كليك ---------------------------------------------------------
    def _on_click(self, table: DataTable, r: int, _c: int) -> None:
        if 0 <= r < len(table.rows):
            row = table.rows[r]
            if row["kind"] == "group" and row.get("has_children"):
                self.toggle_group(row["group"])

    def _on_double_click(self, table: DataTable, r: int, _c: int) -> None:
        if 0 <= r < len(table.rows):
            self.open_row(table.rows[r])

    def open_row(self, row: dict) -> None:
        """حساب ← «📒 دفتر الأستاذ» من أول السنة لحد التاريخ · صافي ربح السنة ← «📊 قائمة الدخل» بنفس الفترة."""
        res = self.result
        if res is None:
            return
        if not self.can_view_now():
            self._clear_statement()
            return
        if row.get("kind") == "profit":
            key, method, args = INCOME_SCREEN, "show_period", (res["year_start"], res["as_of"])
        elif row.get("kind") in ("group", "account") and row.get("account_id"):
            key, method, args = LEDGER_SCREEN, "show_account", (int(row["account_id"]), res["year_start"],
                                                                 res["as_of"])
        else:
            return
        try:
            window = self.opener(key)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر فتح الشاشة", exc)
            return
        if window is not None and hasattr(window, method):
            getattr(window, method)(*args)

    # ---- تصدير إكسل (الجانبين بالصفوف والأعمدة اللي ظاهرة + التوازن والنسب) -------------------
    def export_rows(self) -> list[dict]:
        res = self.result
        if res is None:
            return []
        rows: list[dict] = []
        for side, table in (("assets", self.table), ("le", self.le_table)):
            rows.append({"id": f"part:{side}", "kind": "part", "name": SIDE_NAMES[side], "amount": None,
                         "pct": None, "text": ""})
            rows.extend(table.rows)
        t = res["totals"]
        rows.append({"id": "check", "kind": "check", "name": "⚖ الأصول = الخصوم + حقوق الملكية",
                     "amount": t["diff"], "pct": None,
                     "text": "✔ متوازنة" if res["balanced"] else f"✖ فرق {paren(t['diff'])}"})
        for r in res["ratios"]:
            rows.append({"id": f"ratio:{r['key']}", "kind": "ratio", "name": f"{r['name']} ({r['note']})",
                         "amount": None, "pct": None, "text": ratio_text(r)})
        return rows

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export") or self.result is None:
            return
        title = f"{self.TITLE} في {self.result['as_of']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        self._exporting = True                       # الإكسل من غير علامات ▸ / ▾
        try:
            export_rows_to_excel(Path(path), self.TITLE, self.shown_columns(), self.export_rows(), self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        finally:
            self._exporting = False
        messages.info(self, "تصدير إكسل", "اتصدّرت الميزانية العمومية.")
