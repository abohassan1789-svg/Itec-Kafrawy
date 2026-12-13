"""تقرير «💳 تقرير المصروفات» — المرحلة 12 «التقارير» (قرار المستخدم 2026-12-13: «زي تصميم تقرير السندات» ← من غير
نماذج — نفس شكل «💸 تقرير سندات الصرف»، و«نوع المصروف» بدل المورد).

```
┌ [عرض ▶] [تصدير إكسل] [⚙ الأعمدة] [تحديث] [خروج]                                                     ┐
│ النوع [📂 كل الأنواع] 🔍   من [..]  إلى [..]                                                             │
│ (الشهر ده) (آخر شهرين) (آخر 3 شهور) (من أول السنة) (السنة كلها)  بحث [….]  ☐ عليها ض.ق.م  ☐ المسودات     │
│ صرف من [▾]  الخزنة / الحساب البنكي [▾]  العملة [▾]  أمر التوريد [..] 🔍                                 │
│ ┌ المصروفات ┐ ┌ 💵 من الخزائن ┐ ┌ 🏦 من البنوك ┐ ┌ ض.ق.م ┐ ┌ إجمالي المصروفات ┐                           │
│ ╔ التاريخ │ المصروف │ (النوع) │ صرف من │ … │ الإجمالي بالجنيه │ … │ البيان ╗                              │
│ المصروفات ← 💵 إجمالي الخزائن ← 🏦 إجمالي البنوك ← إجمالي المصروفات                                       │
└ N مصروف · دبل كليك على السطر = يفتح المصروف                         › السابق صفحة 1 من 1 التالي ‹ ┘
```
* بيفتح على «📂 كل الأنواع» وآخر شهرين · النوع الرئيسي بيجيب كل اللي تحته · عمود «النوع» بيستخبى لما تختار نوع فرعي.
* **⚙ الأعمدة** (:mod:`app.ui.common.column_chooser`): الافتراضي التاريخ · المصروف · النوع · صرف من · الإجمالي بالجنيه ·
  البيان — والباقي (العملة · المبلغ بالعملة · السعر · قبل الضريبة · ض.ق.م · المستلم · رقم الإيصال · أمر التوريد) من
  القايمة · «المصروف» ثابت · الإكسل بالأعمدة الظاهرة.
* المبالغ بالجنيه · مفيش رسم بياني · الطباعة في آخر المرحلة.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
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
    QVBoxLayout,
    QWidget,
)

from app.services.expense_report_service import PAGE_SIZE, ExpenseReportService
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import BORDER_CARD, FIRST_COLUMN, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import CHIP_STYLE, Opener, _main_window_opener, _pydate, _qdate, ltr

ALL_ID = 0
DOC_SCREEN = "expenses"
COLUMNS_ALL = [("doc_date", "التاريخ"), ("doc_no", "المصروف"), ("expense_type", "النوع"), ("source", "صرف من"),
               ("currency", "العملة"), ("amount_fc", "المبلغ بالعملة"), ("fx_rate", "السعر"),
               ("net", "قبل الضريبة"), ("vat", "ض.ق.م"), ("amount", "الإجمالي بالجنيه"), ("payee", "المستلم"),
               ("description", "البيان"), ("receipt_no", "رقم الإيصال"), ("project", "أمر التوريد")]
DEFAULT_COLUMNS = ("doc_date", "doc_no", "expense_type", "source", "amount", "description")
MONEY_START = 7                                # «قبل الضريبة» — كلام صفوف الإجمالي قبله
MONEY_KEYS = ("net", "vat", "amount")
OUT_COLOR, VAT_COLOR, TRE_COLOR, BANK_COLOR = "#B91C1C", "#B45309", "#087443", "#1D4ED8"
DRAFT_BG = "#FFFBEB"
LOOKUP_STYLE = ("QPushButton { background:#137A38; color:#FFFFFF; border:none; border-radius:6px; font-weight:800; }"
                "QPushButton:hover { background:#0F6B30; }")
ROW_STYLES = {"total_treasury": ("#E8F5EC", GREEN), "total_bank": ("#EFF6FF", BANK_COLOR),
              "grand": ("#0F172A", "#FFFFFF")}
PERIOD_CHIPS = (("month", "الشهر ده"), ("two", "آخر شهرين"), ("quarter", "آخر 3 شهور"), ("ytd", "من أول السنة"),
                ("year", "السنة كلها"))
CARDS = (("docs", "المصروفات", "#2563EB", "#111827", "#FFFFFF"),
         ("treasury", "💵 من الخزائن", "#16A34A", TRE_COLOR, "#FFFFFF"),
         ("bank", "🏦 من البنوك", "#7C3AED", "#6D28D9", "#FFFFFF"),
         ("vat", "ض.ق.م (مدخلات)", "#D97706", VAT_COLOR, "#FFFFFF"),
         ("total", "إجمالي المصروفات", "#DC2626", OUT_COLOR, "#FEF2F2"))
KIND_ITEMS = [(None, "الكل"), ("treasury", "💵 خزائن"), ("bank", "🏦 بنوك")]


def money(value: Any) -> str:
    if value in (None, ""):
        return ""
    v = Decimal(value)
    return f"{v:,.2f}" if v else ""


class ExpenseReportScreen(ColumnChooserMixin, BaseScreen):
    MODULE = "rep"
    TARGET = "expenses_report"
    TITLE = "تقرير المصروفات"
    ICON = "💳"
    LIST_TITLE = "تقرير المصروفات"
    EXIT_LAST = True
    COLUMNS = COLUMNS_ALL
    DEFAULT_COLUMNS = DEFAULT_COLUMNS
    LOCKED_COLUMNS = ("doc_no",)                   # «المصروف» ثابت
    MONEY_START = MONEY_START

    def __init__(self, service: ExpenseReportService | None = None, opener: Opener | None = None,
                 parent: QWidget | None = None, prefs: UserPrefsService | None = None) -> None:
        self.service = service or ExpenseReportService()
        self.opener = opener or _main_window_opener
        self.page = 1
        self.result: dict[str, Any] | None = None
        self._ready = False
        self._from, self._to = self.service.default_period()
        self._sources: list[dict] = []
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        list_layout = self.count_label.parentWidget().layout()
        list_layout.removeWidget(self.count_label)
        list_layout.addLayout(self._build_footer())
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.setToolTip("دبل كليك على السطر = يفتح المصروف")
        self._ready = True
        self._load_choices()
        self.refresh_list()

    # ---- ⚙ الأعمدة ----------------------------------------------------------------
    def auto_hidden_columns(self) -> set[str]:
        """عمود «النوع» بيستخبى لما تختار نوع فرعي (الرئيسي بيجيب أنواع تحته فبيفضل ظاهر)."""
        edit = getattr(self, "type_edit", None)
        chosen = edit.currentData() if edit is not None else None
        if chosen in (None, ALL_ID):
            return set()
        etype = next((t for t in getattr(self, "_types", []) if int(t["id"]) == int(chosen)), None)
        return set() if etype is not None and etype.get("has_children") else {"expense_type"}

    def column_note(self, key: str) -> str:
        if key == "expense_type":
            return "  (بيستخبى لما تختار نوع فرعي)"
        return super().column_note(key)

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.run_button = self._button("عرض ▶", "primary", self.run)
        self.run_button.setToolTip("يعرض التقرير بالفلاتر اللي فوق")
        layout.addWidget(self.run_button)
        layout.addWidget(self.make_columns_button())

    def _order_toolbar(self) -> None:
        """عرض ▶ · تصدير إكسل · ⚙ الأعمدة · تحديث · خروج."""
        layout = self.run_button.parentWidget().layout()
        buttons = (self.run_button, self.export_button, self.columns_button, self.refresh_button, self.exit_button)
        for button in buttons:
            layout.removeWidget(button)
        for i, button in enumerate(buttons):
            layout.insertWidget(i, button)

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
    def _combo(items: list[tuple[Any, str]]) -> QComboBox:
        combo = QComboBox()
        for value, text in items:
            combo.addItem(text, value)
        return combo

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        # الصف الأول: النوع 🔍 · من · إلى
        row = QHBoxLayout()
        row.setSpacing(10)
        self.type_edit = LookupEdit("اكتب كود النوع أو اسمه…")
        self.type_find = self._find_button("اختار نوع المصروف", self._find_type)
        self.from_edit, self.to_edit = QDateEdit(), QDateEdit()
        for edit, value in ((self.from_edit, self._from), (self.to_edit, self._to)):
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
        row.addWidget(self._caption("النوع"))
        row.addWidget(self.type_edit, 5)
        row.addWidget(self.type_find)
        row.addSpacing(8)
        row.addWidget(self._caption("من"))
        row.addWidget(self.from_edit, 2)
        row.addWidget(self._caption("إلى"))
        row.addWidget(self.to_edit, 2)
        layout.insertLayout(0, row)
        # الصف التاني: فترات سريعة · بحث · عليها ض.ق.م · المسودات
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
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("🔍 بحث في رقم المصروف / النوع / البيان / المستلم / رقم الإيصال / أمر التوريد…")
        self.find_edit.setClearButtonEnabled(True)
        self.vat_check = QCheckBox("عليها ض.ق.م")
        self.vat_check.setToolTip("المصروفات اللي عليها ضريبة قيمة مضافة (مدخلات) بس")
        self.drafts_check = QCheckBox("المسودات")
        self.drafts_check.setToolTip("المصروفات اللي لسه مسودة تظهر معلّمة «مسودة» وتدخل في الإجمالي")
        for check in (self.vat_check, self.drafts_check):
            check.setStyleSheet("font-weight:800;")
        row2.addWidget(self.find_edit, 1)
        row2.addSpacing(8)
        row2.addWidget(self.vat_check)
        row2.addWidget(self.drafts_check)
        layout.insertLayout(1, row2)
        # الصف التالت: صرف من · الخزنة / الحساب البنكي · العملة · أمر التوريد 🔍
        row3 = QHBoxLayout()
        row3.setSpacing(10)
        self.kind_combo = self._combo(KIND_ITEMS)
        self.source_combo = self._combo([(None, "كل الخزائن والبنوك")])
        self.currency_combo = self._combo([(None, "كل العملات")])
        self.project_edit = LookupEdit("كل أوامر التوريد")
        self.project_find = self._find_button("اختار أمر التوريد", self._find_project)
        for caption, widget, stretch, button in (
                ("صرف من", self.kind_combo, 1, None), ("الخزنة / الحساب البنكي", self.source_combo, 4, None),
                ("العملة", self.currency_combo, 1, None), ("أمر التوريد", self.project_edit, 3, self.project_find)):
            row3.addWidget(self._caption(caption))
            row3.addWidget(widget, stretch)
            if button is not None:
                row3.addWidget(button)
            row3.addSpacing(6)
        layout.insertLayout(2, row3)
        layout.insertWidget(3, self._build_header())
        layout.insertLayout(4, self._build_cards())
        self._mark_period_chip()
        for edit in (self.type_edit, self.project_edit):
            edit.value_changed.connect(self._on_value)
        self.from_edit.dateChanged.connect(self._on_dates)
        self.to_edit.dateChanged.connect(self._on_dates)
        self.period_buttons.buttonClicked.connect(self._on_period_chip)
        self.kind_combo.currentIndexChanged.connect(self._on_kind)
        for combo in (self.source_combo, self.currency_combo):
            combo.currentIndexChanged.connect(lambda _i: self.run())
        self.find_edit.returnPressed.connect(self.run)
        self.find_edit.textChanged.connect(lambda text: self.run() if not text else None)
        for check in (self.vat_check, self.drafts_check):
            check.toggled.connect(lambda _on: self.run())

    def _build_header(self) -> QFrame:
        card = QFrame()
        card.setObjectName("expHeader")
        card.setStyleSheet(f"QFrame#expHeader {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; "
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
            self.cards[key] = (value, note)
            row.addWidget(card, 1)
        return row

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

    # ---- الاختيارات --------------------------------------------------------------
    def _load_choices(self) -> None:
        try:
            self._types = self.service.expense_types()
            self._sources = self.service.sources()
            currencies = self.service.currencies()
            self._projects = self.service.projects()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل الاختيارات", exc)
            self._types, self._sources, currencies, self._projects = [], [], [], []
        self._fill(self.type_edit, [(int(s["id"]), s["code"], self._type_text(s)) for s in self._types],
                   "📂 كل الأنواع")
        self._fill(self.project_edit, [(int(p["id"]), p["code"], f"{p['code']} — {p['name']}")
                                        for p in self._projects], "كل أوامر التوريد")
        self._fill_sources()
        keep = self.currency_combo.currentData()
        self.currency_combo.blockSignals(True)
        self.currency_combo.clear()
        self.currency_combo.addItem("كل العملات", None)
        for code in currencies:
            self.currency_combo.addItem(code, code)
        self.currency_combo.setCurrentIndex(max(0, self.currency_combo.findData(keep)) if keep else 0)
        self.currency_combo.blockSignals(False)

    def _fill_sources(self) -> None:
        """الخزائن والحسابات البنكية (بنوع «صرف من» لو متختار)."""
        keep = self.source_combo.currentData()
        kind = self.kind_combo.currentData()
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        self.source_combo.addItem("كل الخزائن والبنوك" if not kind else
                                  "كل الخزائن" if kind == "treasury" else "كل البنوك", None)
        for s in self._sources:
            if kind and s["kind"] != kind:
                continue
            icon = "💵" if s["kind"] == "treasury" else "🏦"
            text = f"{icon} {s['name']}" + ("" if s.get("is_active", True) else " (موقوف)")
            self.source_combo.addItem(text, f"{s['kind']}:{int(s['id'])}")
        index = self.source_combo.findData(keep) if keep else 0
        self.source_combo.setCurrentIndex(max(0, index))
        self.source_combo.blockSignals(False)

    @staticmethod
    def _fill(edit: LookupEdit, rows: list[tuple[int, str, str]], all_text: str) -> None:
        keep = edit.currentData()
        items = [(ALL_ID, "0", all_text)] + rows
        edit.blockSignals(True)
        edit.set_items(items, keep if keep in [r[0] for r in items] else ALL_ID)
        edit.blockSignals(False)

    def _lookup(self, title: str, columns: list[tuple[str, str]], rows: list[dict], edit: LookupEdit) -> None:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog(title, columns, rows, parent=self)
        if dialog.exec() and dialog.selected_id is not None:
            edit.set_value(dialog.selected_id)

    @staticmethod
    def _type_text(t: dict) -> str:
        return (f"{t['code']} — {t['name']}" + (" (وكل اللي تحته)" if t.get("has_children") else "")
                + ("" if t.get("is_active", True) else " (موقوف)"))

    def _find_type(self) -> None:
        self._lookup("أنواع المصروفات", [("code", "الكود"), ("name", "النوع")],
                     [{"id": ALL_ID, "code": "—", "name": "📂 كل الأنواع"}]
                     + [{"id": int(s["id"]), "code": s["code"], "name": self._type_text(s).split(" — ", 1)[1]}
                        for s in self._types],
                     self.type_edit)

    def _find_project(self) -> None:
        self._lookup("أوامر التوريد", [("code", "الكود"), ("name", "الاسم")],
                     [{"id": ALL_ID, "code": "—", "name": "كل أوامر التوريد"}]
                     + [{"id": int(p["id"]), "code": p["code"], "name": p["name"]} for p in self._projects],
                     self.project_edit)

    def _on_value(self, value: Any) -> None:
        if value is not None:
            self.run()

    def _on_kind(self, _index: int) -> None:
        self._fill_sources()
        self.run()

    def _on_dates(self, *_args: Any) -> None:
        self._mark_period_chip()
        self.run()

    def _chip_range(self, key: str) -> tuple[dt.date, dt.date]:
        to = _pydate(self.to_edit.date())
        if key == "month":
            return to.replace(day=1), to
        if key in ("two", "quarter"):
            month = to.month - (1 if key == "two" else 2)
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
        pick = lambda edit: None if edit.currentData() in (None, ALL_ID) else int(edit.currentData())  # noqa: E731
        source = self.source_combo.currentData()
        kind, sid = (source.split(":") if source else (None, None))
        return {"date_from": _pydate(self.from_edit.date()), "date_to": _pydate(self.to_edit.date()),
                "expense_type_id": pick(self.type_edit), "source_kind": self.kind_combo.currentData(),
                "treasury_id": int(sid) if kind == "treasury" else None,
                "bank_account_id": int(sid) if kind == "bank" else None,
                "currency_code": self.currency_combo.currentData(), "project_id": pick(self.project_edit),
                "with_vat": self.vat_check.isChecked(), "include_drafts": self.drafts_check.isChecked(),
                "search": self.find_edit.text().strip()}

    def run(self) -> None:
        """«عرض ▶» = التقرير من أول صفحة بالفلاتر الحالية."""
        if not self._ready:
            return
        self.page = 1
        self.refresh_list()

    def refresh_screen(self) -> None:
        self._load_choices()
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
        self.result = self.service.report(page=self.page, page_size=PAGE_SIZE, **self.filters())
        self.page = self.result["page"]
        return self.result["rows"]

    def fetch_record(self, record_id: Any) -> dict | None:
        return None

    def fill_form(self, record: dict) -> None:
        """مفيش فورم."""

    def clear_form(self) -> None:
        """مفيش فورم."""

    def _on_selection(self) -> None:
        """اختيار سطر مابيعملش حاجة (الدبل كليك هو اللي بيفتح المصروف)."""

    def open_lookup(self) -> None:
        """F1 ← خانة «النوع»."""
        self.type_edit.setFocus()
        self.type_edit.selectAll()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if row.get("kind") != "line":
            if key == self._anchor:
                return row.get("label", "")
            if key in MONEY_KEYS:
                return "" if row.get(key) is None else f"{Decimal(row[key]):,.2f}"
            return ""
        if key == "doc_date":
            return value.strftime("%d-%m-%Y") if value else ""
        if key == "doc_no":
            return f"مسودة — {value}" if row.get("is_draft") and not str(value).startswith("مسودة") else str(value)
        if key == "amount":
            return f"{Decimal(value):,.2f}"
        if key == "amount_fc":
            return "" if value is None else f"{Decimal(value):,.2f}"
        if key in MONEY_KEYS:
            return money(value)
        return "" if value is None else str(value)

    def refresh_list(self) -> None:
        self.table.clearSpans()
        self._apply_columns()
        super().refresh_list()
        if not self._ready:
            return
        self._paint_rows()
        self._update_header()
        self._update_cards()
        self._fit_columns()

    def _fit_columns(self) -> None:
        """عرض الأعمدة على أطول كلام في السطور — والبيان واخد الباقي."""
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        bold = QFont(self.table.font())
        bold.setBold(True)
        metrics = QFontMetrics(bold)
        black = QFont(header.font())
        black.setWeight(QFont.Black)
        title_metrics = QFontMetrics(black)
        stretch = self.column_keys().index("description")
        for c, (key, _title) in enumerate(COLUMNS_ALL):
            if key == "description" or self.table.isColumnHidden(c):
                continue
            texts = [self.table.item(r, c).text() for r, row in enumerate(self.table.rows)
                     if self.table.item(r, c) is not None and (row["kind"] == "line" or c >= MONEY_START)]
            head = title_metrics.horizontalAdvance(self.table.horizontalHeaderItem(c).text()) + 40
            width = max([metrics.horizontalAdvance(t) + 28 for t in texts] + [head])
            header.setSectionResizeMode(c, QHeaderView.Interactive)
            self.table.setColumnWidth(c, min(320, width))
        if self.table.isColumnHidden(stretch):
            header.setStretchLastSection(True)
        else:
            header.setSectionResizeMode(stretch, QHeaderView.Stretch)
        self.table.setTextElideMode(Qt.ElideNone)

    def _paint_rows(self) -> None:
        bold = QFont()
        bold.setBold(True)
        cols = len(COLUMNS_ALL)
        col_of = {key: c for c, (key, _t) in enumerate(COLUMNS_ALL)}
        anchor, span = self.anchor_col(), self.label_span()
        for r, row in enumerate(self.table.rows):
            kind = row["kind"]
            if kind == "line":
                for key in ("expense_type", "source", "payee", "description", "project"):
                    item = self.table.item(r, col_of[key])
                    if item is not None:
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                src = self.table.item(r, col_of["source"])
                if src is not None:
                    src.setForeground(QBrush(QColor(TRE_COLOR if row["source_kind"] == "treasury" else BANK_COLOR)))
                amount = self.table.item(r, col_of["amount"])
                if amount is not None:
                    amount.setFont(bold)
                    if row.get("fc"):
                        amount.setToolTip(row["fc"])
                doc = self.table.item(r, col_of["doc_no"])
                if doc is not None:
                    doc.setForeground(QBrush(QColor(OUT_COLOR)))
                    doc.setFont(bold)
                    tip = [row.get("expense_type", ""), row.get("source_name", ""), row.get("payee", "")]
                    if row.get("project"):
                        tip.append(f"أمر التوريد: {row['project']}")
                    if row.get("fc"):
                        tip.append(row["fc"])
                    doc.setToolTip(" · ".join(t for t in tip if t))
                if row.get("is_draft"):
                    for c in range(cols):
                        item = self.table.item(r, c)
                        if item is not None:
                            item.setBackground(QBrush(QColor(DRAFT_BG)))
                elif self.table.item(r, anchor) is not None:
                    self.table.item(r, anchor).setBackground(QColor(FIRST_COLUMN))
                continue
            bg, fg = ROW_STYLES[kind]
            for c in range(cols):
                item = self.table.item(r, c)
                if item is None:
                    continue
                item.setBackground(QBrush(QColor(bg)))
                item.setForeground(QBrush(QColor(fg)))
                item.setFont(bold)
                if c >= MONEY_START and item.text().startswith("-"):
                    item.setText("‎" + item.text())
            if span > 1:
                self.table.setSpan(r, anchor, 1, span)
            label = self.table.item(r, anchor)
            if label is not None:
                label.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)

    def _update_header(self) -> None:
        res = self.result
        if res is None:
            self.title_label.setText(f"{self.ICON} {self.LIST_TITLE}")
            self.summary_label.setText("")
            self.count_label.setText("")
            self._update_paging()
            return
        etype = res["expense_type"]
        title = "📂 كل الأنواع" if etype is None else f"📂 {ltr(etype['code'])}  {etype['name']}"
        if etype is not None and etype.get("has_children"):
            title += " (وكل اللي تحته)"
        extra = [self.source_combo.currentText() if self.source_combo.currentData() else
                 self.kind_combo.currentText() if self.kind_combo.currentData() else "",
                 self.currency_combo.currentText() if self.currency_combo.currentData() else "",
                 self.project_edit.text() if self.project_edit.currentData() else "",
                 "عليها ض.ق.م" if res["with_vat"] else ""]
        extra = [x for x in extra if x]
        if extra:
            title += f"  · {' · '.join(extra)}"
        self.title_label.setText(title)
        state = "شامل المسودات" if res["include_drafts"] else "المرحّل بس"
        self.summary_label.setText(
            f"من {ltr(res['date_from'].strftime('%d-%m-%Y'))} إلى {ltr(res['date_to'].strftime('%d-%m-%Y'))} · "
            f"{state} · المبالغ بالجنيه")
        if not res["docs"]:
            self.count_label.setText("مفيش مصروفات بالفلاتر دي.")
        else:
            self.count_label.setText(f"{res['docs']:,} مصروف · دبل كليك على السطر = يفتح المصروف")
        self._update_paging()

    def _update_cards(self) -> None:
        res = self.result
        for key, (value, note) in self.cards.items():
            if res is None:
                value.setText("—")
                note.setText("")
                continue
            tre, bank, total = res["treasury"], res["bank"], res["amount"]
            pct = lambda x: f"{x / total * 100:,.1f}% من الإجمالي" if total else ""  # noqa: E731
            if key == "docs":
                value.setText(f"{res['docs']:,}")
                note.setText(f"{tre['docs']:,} من خزائن · {bank['docs']:,} من بنوك")
            elif key == "treasury":
                value.setText(f"{tre['amount']:,.2f}")
                note.setText(pct(tre["amount"]))
            elif key == "bank":
                value.setText(f"{bank['amount']:,.2f}")
                note.setText(pct(bank["amount"]))
            elif key == "vat":
                value.setText(f"{res['vat']:,.2f}")
                note.setText("داخلة في الإجمالي")
            else:
                value.setText(f"{total:,.2f}")
                note.setText(f"بالجنيه · قبل الضريبة {res['net']:,.2f}" if res["vat"] else "بالجنيه")

    def _update_paging(self) -> None:
        if not hasattr(self, "prev_button"):
            return
        pages = self.result["pages"] if self.result else 1
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.page_label.setText(f"صفحة {self.page} من {pages}")
        for widget in (self.prev_button, self.next_button, self.page_label):
            widget.setVisible(pages > 1)

    # ---- فتح المصروف -------------------------------------------------------------
    def _on_double_click(self, r: int, _c: int) -> None:
        if 0 <= r < len(self.table.rows):
            self.open_row(self.table.rows[r])

    def open_row(self, row: dict) -> None:
        if row.get("kind") != "line":
            return
        try:
            window = self.opener(DOC_SCREEN)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر فتح المصروف", exc)
            return
        if window is None or not hasattr(window, "load"):
            return
        if window.load(row["doc_id"]) and hasattr(window, "table"):
            if not window.table.select_id(row["doc_id"]):
                window.table.clearSelection()

    # ---- تصدير إكسل (التقرير كله بالأعمدة اللي ظاهرة) ----------------------------------
    def export_excel(self) -> None:
        if not self.can("export") or self.result is None:
            return
        res = self.result
        name = "كل الأنواع" if res["expense_type"] is None else res["expense_type"]["name"]
        title = f"{self.TITLE} {name} {res['date_from']:%d-%m-%Y} — {res['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx".replace("/", "-"),
                                              "Excel (*.xlsx)")
        if not path:
            return
        try:
            full = self.service.report(page=1, page_size=None, **self.filters())
            export_rows_to_excel(Path(path), self.TITLE, self.shown_columns(), full["rows"], self.format_cell)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر التقرير ({full['docs']:,} مصروف).")
