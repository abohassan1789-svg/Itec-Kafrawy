"""«📊 قائمة الدخل» — المرحلة 12 «التقارير» (أول القوائم المالية — النموذج 1 «القايمة الكلاسيكية (عمود واحد + النسبة)»،
اختيار المستخدم 2026-12-13 — mockups/phase12/06_income_statement.html).

```
┌ [عرض ▶] [طباعة / PDF] [تصدير إكسل] [⚙ الأعمدة] [تحديث] [خروج]                                                     ┐
│ من [..]  إلى [..]   (من أول السنة) (الشهر ده) (الشهر اللي فات) (الربع ده) (السنة اللي فاتت)              │
│ مركز التكلفة [..] 🔍  أمر التوريد [..] 🔍   مستوى التفصيل (الأقسام)(الحسابات الرئيسية)(كل الحسابات)  ☑ %   │
│ ┌ صافي المبيعات ┐ ┌ مجمل الربح ┐ ┌ المصروفات التشغيلية ┐ ┌ صافي الربح / الخسارة ┐                       │
│ ╔ الكود │ البند │ المبلغ │ % من صافي المبيعات ╗                                                        │
│   الإيرادات ← ▸ 41 المبيعات ← ▸ 42 المردودات ← صافي المبيعات ← … ← صافي الربح (قبل الضرايب)              │
│ 💱 فروق العملة: المحققة … · غير المحققة … · الصافي …                                                    │
└ N حساب · كليك على ▸ يفتح الفرعي · دبل كليك على حساب = «📒 دفتر الأستاذ» بنفس الفترة                     ┘
```
* بيفتح على **من أول السنة المالية لحد آخر الشهر ده** و«الحسابات الرئيسية» · الخصم والمصروفات بين قوسين.
* **⚙ الأعمدة**: «الكود» و«% من صافي المبيعات» (والـ ☑ فوق هو نفس عمود النسبة) · «البند» و«المبلغ» ثابتين.
* المبالغ بالجنيه · الطباعة والإكسل بالصفوف والأعمدة الظاهرة مع شريط فروق العملة.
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

from app.printing.income_statement import income_pdf, paren, percent
from app.printing.statement_job import StatementRequest
from app.services.errors import BusinessError
from app.services.income_statement_service import DEFAULT_LEVEL, LEVELS, IncomeStatementService, end_of_month, \
    visible_rows
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.date_edit import DateEdit
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import BORDER_CARD, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import CHIP_STYLE, Opener, _main_window_opener, _pydate, _qdate, ltr
from app.ui.screens.trade_report_print import ReportPrintMixin

ALL_ID = 0
LEDGER_SCREEN = "general_ledger"
COLUMNS_ALL = [("code", "الكود"), ("name", "البند"), ("amount", "المبلغ (بالجنيه)"), ("pct", "% من صافي المبيعات")]
LOCKED_COLUMNS = ("name", "amount")
MONEY_START = 2
NEG_COLOR, LOSS_COLOR, PROFIT_COLOR = "#B91C1C", "#B91C1C", "#087443"
LOOKUP_STYLE = ("QPushButton { background:#137A38; color:#FFFFFF; border:none; border-radius:6px; font-weight:800; }"
                "QPushButton:hover { background:#0F6B30; }")
ROW_STYLES = {"section": ("#F1F5F9", "#0F172A"), "subtotal": ("#E8F5EC", GREEN),
              "section_total": ("#FFFFFF", "#111827"), "net": ("#0F172A", "#FFFFFF"),
              "net_loss": ("#7F1D1D", "#FFFFFF"), "fx": ("#FFFBEB", "#92400E")}
PERIOD_CHIPS = (("ytd", "من أول السنة"), ("month", "الشهر ده"), ("last_month", "الشهر اللي فات"),
                ("quarter", "الربع ده"), ("last_year", "السنة اللي فاتت"))
CARDS = (("ns", "صافي المبيعات", "#2563EB", "#111827", "#FFFFFF"),
         ("gp", "مجمل الربح", "#16A34A", "#087443", "#FFFFFF"),
         ("opex", "المصروفات التشغيلية", "#D97706", "#B45309", "#FFFFFF"),
         ("np", "صافي الربح", "#0F766E", "#087443", "#F0FDF4"))


class IncomeStatementScreen(ReportPrintMixin, ColumnChooserMixin, BaseScreen):
    DATE_FILTERS = True
    MODULE = "rep"
    TARGET = "income_statement"
    TITLE = "قائمة الدخل"
    ICON = "📊"
    LIST_TITLE = "قائمة الدخل"
    EXIT_LAST = True
    COLUMNS = COLUMNS_ALL
    DEFAULT_COLUMNS = None                          # كل الأعمدة
    LOCKED_COLUMNS = LOCKED_COLUMNS
    MONEY_START = MONEY_START

    def __init__(self, service: IncomeStatementService | None = None, opener: Opener | None = None,
                 parent: QWidget | None = None, prefs: UserPrefsService | None = None,
                 today: dt.date | None = None) -> None:
        self.service = service or IncomeStatementService()
        self.opener = opener or _main_window_opener
        self.today = today or dt.date.today()
        self.result: dict[str, Any] | None = None
        self.level = DEFAULT_LEVEL
        self.open_groups: set[str] = set()
        self._requery = True
        self._ready = False
        self._from, self._to = self.service.default_period(self.today)
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        list_layout = self.count_label.parentWidget().layout()
        list_layout.removeWidget(self.count_label)
        list_layout.addWidget(self._build_fx_strip())
        list_layout.addWidget(self.count_label)
        self.table.cellClicked.connect(self._on_click)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.setToolTip("كليك على ▸ يفتح الحسابات الفرعية · دبل كليك على حساب = «📒 دفتر الأستاذ» بنفس الفترة")
        self._ready = True
        self._load_choices()
        self.run()

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def _make_print_request(self) -> StatementRequest:
        scope = [LEVELS[self.level]]
        for label, edit, all_text in (("مركز التكلفة", self.cc_edit, "كل مراكز التكلفة"),
                                      ("أمر التوريد", self.project_edit, "كل أوامر التوريد")):
            if edit.currentData() is None:
                raise BusinessError(f"راجع اختيار {label} قبل الطباعة. اختار قيمة من القائمة أو اختار الكل.")
            scope.append(f"{label} {edit.text()}" if edit.currentData() else all_text)
        service = type(self.service)
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.statement,
            filters=self.filters(), columns=tuple(self.shown_columns()), render=income_pdf,
            options=dict(level=self.level, open_groups=frozenset(self.open_groups), scope=tuple(scope), cards=CARDS),
        )

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("font-weight:800;")
        return label

    @staticmethod
    def _find_button(tip: str, slot) -> QPushButton:
        button = QPushButton("🔍")
        button.setFixedSize(34, 30)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(LOOKUP_STYLE)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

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
        # الصف الأول: من · إلى · فترات سريعة
        row = QHBoxLayout()
        row.setSpacing(8)
        self.from_edit, self.to_edit = DateEdit(), DateEdit()
        for edit, value in ((self.from_edit, self._from), (self.to_edit, self._to)):
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
            edit.setMinimumWidth(120)
        row.addWidget(self._caption("من"))
        row.addWidget(self.from_edit)
        row.addWidget(self._caption("إلى"))
        row.addWidget(self.to_edit)
        row.addSpacing(14)
        self.period_buttons = QButtonGroup(self)
        self.period_buttons.setExclusive(True)
        for key, text in PERIOD_CHIPS:
            row.addWidget(self._chip(text, key, self.period_buttons))
        row.addStretch(1)
        layout.insertLayout(0, row)
        # الصف التاني: مركز التكلفة 🔍 · أمر التوريد 🔍 · مستوى التفصيل · ☑ %
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.cc_edit = LookupEdit("كل مراكز التكلفة")
        self.cc_find = self._find_button("اختار مركز التكلفة", self._find_cc)
        self.project_edit = LookupEdit("كل أوامر التوريد")
        self.project_find = self._find_button("اختار أمر التوريد", self._find_project)
        row2.addWidget(self._caption("مركز التكلفة"))
        row2.addWidget(self.cc_edit, 3)
        row2.addWidget(self.cc_find)
        row2.addSpacing(8)
        row2.addWidget(self._caption("أمر التوريد"))
        row2.addWidget(self.project_edit, 3)
        row2.addWidget(self.project_find)
        row2.addSpacing(12)
        row2.addWidget(self._caption("مستوى التفصيل"))
        self.level_buttons = QButtonGroup(self)
        self.level_buttons.setExclusive(True)
        for value, text in LEVELS.items():
            chip = self._chip(text, value, self.level_buttons)
            chip.setChecked(value == self.level)
            row2.addWidget(chip)
        row2.addSpacing(12)
        self.pct_check = QCheckBox("% من صافي المبيعات")
        self.pct_check.setStyleSheet("font-weight:800;")
        self.pct_check.setToolTip("عمود النسبة من صافي المبيعات (نفس «⚙ الأعمدة»)")
        self.pct_check.setChecked("pct" in self.visible_keys)
        row2.addWidget(self.pct_check)
        layout.insertLayout(1, row2)
        layout.insertWidget(2, self._build_header())
        layout.insertLayout(3, self._build_cards())
        self._mark_period_chip()
        for edit in (self.cc_edit, self.project_edit):
            edit.value_changed.connect(self._on_value)
        self.from_edit.dateChanged.connect(self._on_dates)
        self.to_edit.dateChanged.connect(self._on_dates)
        self.period_buttons.buttonClicked.connect(self._on_period_chip)
        self.level_buttons.buttonClicked.connect(self._on_level)
        self.pct_check.toggled.connect(lambda on: self.set_column_visible("pct", on))

    def _build_header(self) -> QFrame:
        card = QFrame()
        card.setObjectName("isHeader")
        card.setStyleSheet(f"QFrame#isHeader {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; "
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
        self.cards: dict[str, tuple[QLabel, QLabel, QLabel, QFrame]] = {}
        for key, title, bar, fg, bg in CARDS:
            card = QFrame()
            card.setObjectName(f"card_{key}")
            card.setStyleSheet(self._card_style(key, bar, bg))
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

    @staticmethod
    def _card_style(key: str, bar: str, bg: str) -> str:
        return (f"QFrame#card_{key} {{ background:{bg}; border:1px solid {BORDER_CARD}; "
                f"border-top:4px solid {bar}; border-radius:10px; }}")

    def _build_fx_strip(self) -> QLabel:
        self.fx_label = QLabel("")
        self.fx_label.setObjectName("fxStrip")
        self.fx_label.setWordWrap(True)
        self.fx_label.setTextFormat(Qt.RichText)
        self.fx_label.setStyleSheet("QLabel#fxStrip { background:#FFFBEB; border:1px solid #FCD34D; "
                                    "border-radius:6px; padding:6px 10px; color:#78350F; font-weight:700; }")
        return self.fx_label

    # ---- الاختيارات --------------------------------------------------------------
    def _load_choices(self) -> None:
        try:
            self._centers = self.service.cost_centers()
            self._projects = self.service.projects()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل الاختيارات", exc)
            self._centers, self._projects = [], []
        self._fill(self.cc_edit, [(int(c["id"]), str(c["code"]), f"{c['code']} — {c['name']}"
                                   + ("" if c["is_leaf"] else " (بكل اللي تحته)")) for c in self._centers],
                   "كل مراكز التكلفة")
        self._fill(self.project_edit, [(int(p["id"]), str(p["code"]), f"{p['code']} — {p['name']}")
                                       for p in self._projects], "كل أوامر التوريد")

    @staticmethod
    def _fill(edit: LookupEdit, rows: list[tuple[int, str, str]], all_text: str) -> None:
        keep = edit.currentData()
        items = [(ALL_ID, "0", f"🧮 {all_text}")] + rows
        edit.blockSignals(True)
        edit.set_items(items, keep if keep in [r[0] for r in items] else ALL_ID)
        edit.blockSignals(False)

    def _lookup(self, title: str, rows: list[dict], edit: LookupEdit) -> None:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog(title, [("code", "الكود"), ("name", "الاسم")], rows, parent=self)
        if dialog.exec() and dialog.selected_id is not None:
            edit.set_value(dialog.selected_id)

    def _find_cc(self) -> None:
        self._lookup("مراكز التكلفة", [{"id": ALL_ID, "code": "—", "name": "كل مراكز التكلفة"}]
                     + [{"id": int(c["id"]), "code": c["code"], "name": c["name"]} for c in self._centers],
                     self.cc_edit)

    def _find_project(self) -> None:
        self._lookup("أوامر التوريد", [{"id": ALL_ID, "code": "—", "name": "كل أوامر التوريد"}]
                     + [{"id": int(p["id"]), "code": p["code"], "name": p["name"]} for p in self._projects],
                     self.project_edit)

    def _on_value(self, value: Any) -> None:
        if value is not None:
            self.run()

    def _on_dates(self, *_args: Any) -> None:
        self._mark_period_chip()
        self.run()

    def _chip_range(self, key: str) -> tuple[dt.date, dt.date]:
        today = self.today
        if key == "ytd":
            return self.service.year_start(today), end_of_month(today)
        if key == "month":
            return today.replace(day=1), end_of_month(today)
        if key == "last_month":
            last = today.replace(day=1) - dt.timedelta(days=1)
            return last.replace(day=1), last
        if key == "quarter":
            first = today.replace(month=(today.month - 1) // 3 * 3 + 1, day=1)
            return first, end_of_month(first.replace(month=first.month + 2))
        start = self.service.year_start(today) - dt.timedelta(days=1)          # السنة اللي فاتت
        return self.service.year_start(start), start

    def _on_period_chip(self, chip: QPushButton) -> None:
        start, end = self._chip_range(chip.property("value"))
        self._ready, ready = False, self._ready
        self.from_edit.setDate(_qdate(start))
        self.to_edit.setDate(_qdate(end))
        self._ready = ready
        self._mark_period_chip()
        self.run()

    def _mark_period_chip(self) -> None:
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

    def _on_level(self, chip: QPushButton) -> None:
        self.set_level(int(chip.property("value")))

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

    def show_period(self, date_from: dt.date, date_to: dt.date, cost_center_id: int | None = None,
                    project_id: int | None = None) -> None:
        """يفتح القايمة على فترة معيّنة (من «🏛 الميزانية العمومية» بالدبل كليك على صافي ربح السنة)."""
        self._ready, ready = False, self._ready
        try:
            self.from_edit.setDate(_qdate(date_from))
            self.to_edit.setDate(_qdate(date_to))
            for edit, value in ((self.cc_edit, cost_center_id), (self.project_edit, project_id)):
                edit.set_value(int(value) if value else ALL_ID)
        finally:
            self._ready = ready
        self._mark_period_chip()
        self.run()

    def filters(self) -> dict[str, Any]:
        pick = lambda edit: None if edit.currentData() in (None, ALL_ID) else int(edit.currentData())  # noqa: E731
        return {"date_from": _pydate(self.from_edit.date()), "date_to": _pydate(self.to_edit.date()),
                "cost_center_id": pick(self.cc_edit), "project_id": pick(self.project_edit)}

    def run(self) -> None:
        """«عرض ▶» = القايمة من القاعدة بالفلاتر الحالية."""
        if not self._ready:
            return
        self._requery = True
        self.refresh_list()

    def refresh_screen(self) -> None:
        self._load_choices()
        self.run()

    # ---- البيانات ----------------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        if not self._ready or self.invalid_filters():
            return []
        if self._requery or self.result is None:
            self._requery = False
            self.result = None
            self.result = self.service.statement(**self.filters())
        return visible_rows(self.result, self.level, self.open_groups)

    def fetch_record(self, record_id: Any) -> dict | None:
        return None

    def fill_form(self, record: dict) -> None:
        """مفيش فورم."""

    def clear_form(self) -> None:
        """مفيش فورم."""

    def _on_selection(self) -> None:
        """اختيار سطر مابيعملش حاجة (الكليك بيفتح / يقفل والدبل كليك بيفتح دفتر الأستاذ)."""

    def open_lookup(self) -> None:
        """F1 ← خانة «مركز التكلفة»."""
        self.cc_edit.setFocus()
        self.cc_edit.selectAll()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        kind = row.get("kind")
        if kind in ("section", "subtotal", "net", "section_total", "fx"):
            if key == self._anchor:
                return row.get("name", "")
            if key == "amount":
                return paren(row.get("amount"))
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
            return f"{indent}{row['name']}"
        if key == "amount":
            return paren(value)
        if key == "pct":
            return percent(value)
        return "" if value is None else str(value)

    def refresh_list(self) -> None:
        self.table.clearSpans()
        self._apply_columns()
        if not super().refresh_list():
            self.result = None
        self.update_extra_buttons()
        if not getattr(self, "_ready", False):
            return
        if hasattr(self, "pct_check"):
            self.pct_check.blockSignals(True)
            self.pct_check.setChecked("pct" in self.shown_keys())
            self.pct_check.blockSignals(False)
        self._paint_rows()
        self._update_header()
        self._update_cards()
        self._update_fx()
        self._fit_columns()

    def _fit_columns(self) -> None:
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        widths = {"code": 90, "amount": 190, "pct": 170}
        for c, (key, _title) in enumerate(COLUMNS_ALL):
            if key == "name":
                header.setSectionResizeMode(c, QHeaderView.Stretch)
            else:
                header.setSectionResizeMode(c, QHeaderView.Interactive)
                self.table.setColumnWidth(c, widths[key])
        self.table.setTextElideMode(Qt.ElideNone)

    def _paint_rows(self) -> None:
        bold = QFont()
        bold.setBold(True)
        cols = len(COLUMNS_ALL)
        col_of = {key: c for c, (key, _t) in enumerate(COLUMNS_ALL)}
        anchor, span = self.anchor_col(), self.label_span()
        for r, row in enumerate(self.table.rows):
            kind = row["kind"]
            items = [self.table.item(r, c) for c in range(cols)]
            for c, item in enumerate(items):
                if item is None:
                    continue
                key = COLUMNS_ALL[c][0]
                align = Qt.AlignRight if key == "name" or (key == "code" and kind not in ("group", "account")) \
                    else Qt.AlignHCenter if key == "code" else Qt.AlignLeft
                item.setTextAlignment(align | Qt.AlignAbsolute | Qt.AlignVCenter)
                if key in ("amount", "pct") and item.text().startswith("-"):
                    item.setText("‎" + item.text())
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
                    tip = "كليك = يفتح / يقفل الحسابات الفرعية · دبل كليك = «📒 دفتر الأستاذ»" \
                        if row.get("has_children") else "دبل كليك = «📒 دفتر الأستاذ» للحساب ده بنفس الفترة"
                else:
                    tip = "دبل كليك = «📒 دفتر الأستاذ» للحساب ده بنفس الفترة"
                if row.get("fx"):
                    tip += " · " + ("فروق عملة محققة" if row["fx"] == "real" else "فروق عملة غير محققة (إعادة التقييم)")
                for item in items:
                    if item is not None:
                        item.setToolTip(tip)
                continue
            style = "net_loss" if kind == "net" and row.get("loss") else kind
            bg, fg = ROW_STYLES[style]
            for item in items:
                if item is None:
                    continue
                item.setBackground(QBrush(QColor(bg)))
                item.setForeground(QBrush(QColor(fg)))
                item.setFont(bold)
            if kind == "section":
                self.table.setSpan(r, anchor, 1, cols - anchor)
            elif span > 1:
                self.table.setSpan(r, anchor, 1, span)

    def _update_header(self) -> None:
        res = self.result
        if res is None:
            self.title_label.setText(f"{self.ICON} {self.LIST_TITLE}")
            self.summary_label.setText("")
            self.count_label.setText("")
            return
        scope = [self.cc_edit.text() if self.cc_edit.currentData() else "",
                 self.project_edit.text() if self.project_edit.currentData() else ""]
        scope = [s for s in scope if s]
        self.title_label.setText(f"{self.ICON} {self.LIST_TITLE} — " + (" · ".join(scope) if scope else "الشركة كلها"))
        self.summary_label.setText(
            f"من {ltr(res['date_from'].strftime('%d-%m-%Y'))} إلى {ltr(res['date_to'].strftime('%d-%m-%Y'))} · "
            "القيود المرحّلة بس (من غير قيد الإقفال) · المبالغ بالجنيه · = ميزان المراجعة لنفس الفترة")
        if not res["accounts"]:
            self.count_label.setText("مفيش حركة على حسابات الإيرادات والمصروفات في الفترة دي.")
        else:
            self.count_label.setText(f"{res['accounts']:,} حساب اتحرّك · كليك على ▸ يفتح الفرعي · "
                                     "دبل كليك على حساب = «📒 دفتر الأستاذ» بنفس الفترة")

    def _update_cards(self) -> None:
        res = self.result
        for key, (caption, value, note, card) in self.cards.items():
            if res is None:
                value.setText("—")
                note.setText("")
                continue
            t, m = res["totals"], res["margins"]
            if key == "ns":
                value.setText(paren(t["ns"]))
                note.setText(f"المبيعات {paren(t['sales'])} − المردودات {paren(-t['returns'])}")
            elif key == "gp":
                value.setText(paren(t["gp"]))
                margin = f"هامش {percent(m['gp'])} · " if m["gp"] is not None else ""
                note.setText(f"{margin}التكلفة {paren(-t['cogs'])}")
            elif key == "opex":
                value.setText(paren(-t["opex"]))
                note.setText(f"{percent(m['opex'])} من صافي المبيعات" if m["opex"] is not None else "")
            else:
                loss = res["loss"]
                after = " بعد الضرايب" if res["has_tax"] else ""
                caption.setText(("صافي الخسارة" if loss else "صافي الربح") + after)
                value.setText(paren(res["final"]))
                value.setStyleSheet(f"color:{LOSS_COLOR if loss else PROFIT_COLOR}; font-weight:900; font-size:18px;")
                card.setStyleSheet(self._card_style(key, "#DC2626" if loss else "#0F766E",
                                                    "#FEF2F2" if loss else "#F0FDF4"))
                margin = f"هامش {percent(m['np'])} · " if m["np"] is not None else ""
                note.setText(f"{margin}= ميزان المراجعة ✔")

    def _update_fx(self) -> None:
        res = self.result
        if res is None or not res["fx"]["any"]:
            self.fx_label.hide()
            return
        fx = res["fx"]
        parts = []
        for kind in ("real", "unreal"):
            d = fx[kind]
            detail = " − ".join(f"{ltr(a['code'])} {paren(abs(a['amount']))}" for a in d["accounts"])
            parts.append(f"{d['name']} <b>{paren(d['net'])}</b>" + (f" <small>({detail})</small>" if detail else ""))
        self.fx_label.setText("💱 فروق العملة في الفترة: " + " · ".join(parts)
                              + f" · <b>الصافي {paren(fx['net'])}</b>")
        self.fx_label.show()

    # ---- كليك / دبل كليك ---------------------------------------------------------
    def _on_click(self, r: int, _c: int) -> None:
        if 0 <= r < len(self.table.rows):
            row = self.table.rows[r]
            if row["kind"] == "group" and row.get("has_children"):
                self.toggle_group(row["group"])

    def _on_double_click(self, r: int, _c: int) -> None:
        if 0 <= r < len(self.table.rows):
            self.open_ledger(self.table.rows[r])

    def open_ledger(self, row: dict) -> None:
        """يفتح «📒 دفتر الأستاذ» للحساب بنفس الفترة ومركز التكلفة وأمر التوريد."""
        if row.get("kind") not in ("group", "account") or not row.get("account_id") or self.result is None:
            return
        try:
            window = self.opener(LEDGER_SCREEN)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر فتح دفتر الأستاذ", exc)
            return
        if window is None or not hasattr(window, "show_account"):
            return
        res = self.result
        window.show_account(int(row["account_id"]), res["date_from"], res["date_to"],
                            cost_center_id=res["cost_center_id"], project_id=res["project_id"])

    # ---- تصدير إكسل (الصفوف والأعمدة اللي ظاهرة + فروق العملة) ---------------------------
    def export_rows(self) -> list[dict]:
        rows = list(self.table.rows)
        res = self.result
        if res is not None and res["fx"]["any"]:
            fx = res["fx"]
            for kind in ("real", "unreal"):
                rows.append({"id": f"fx:{kind}", "kind": "fx", "name": f"💱 فروق العملة {fx[kind]['name']}",
                             "amount": fx[kind]["net"], "pct": None})
            rows.append({"id": "fx:net", "kind": "fx", "name": "💱 صافي فروق العملة", "amount": fx["net"],
                         "pct": None})
        return rows

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export") or self.result is None:
            return
        res = self.result
        title = f"{self.TITLE} {res['date_from']:%d-%m-%Y} — {res['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx".replace("/", "-"),
                                              "Excel (*.xlsx)")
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
        messages.info(self, "تصدير إكسل", "اتصدّرت قائمة الدخل.")
