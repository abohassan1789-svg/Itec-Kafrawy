"""تقرير «📒 دفتر الأستاذ» — المرحلة 12 «التقارير» (النموذج 1 «حساب ورا حساب» — اختيار المستخدم وردوده 2026-12-10).

```
┌ [عرض ▶] [تصدير إكسل] [⚙ الأعمدة] [تحديث] [خروج]                                                     ┐
│ الحساب [📚 كل الدليل / كود — اسم / N حسابات] 🔍   مستوى التجميع [كل حساب فرعي لوحده ▾]   من [..]  إلى [..] │
│ (الشهر ده) (آخر شهرين) (آخر 3 شهور) (من أول السنة) (السنة كلها)  بحث [….]  ☐ المسودات  ☐ مالهاش حركة  ☐ كل شهر │
│ مركز التكلفة [..] 🔍   أمر التوريد [..] 🔍   الطرف [النوع ▾] [..]                                         │
│ ┌ الحسابات ┐ ┌ إجمالي المدين ┐ ┌ إجمالي الدائن ┐ ┌ المدين − الدائن (✅ متوازن) ┐                        │
│ ╔ التاريخ │ المستند │ (نوع المستند) │ (الحساب) │ البيان │ (مركز التكلفة) │ (أمر التوريد) │ (الطرف) │ مدين │ دائن │ الرصيد ╗ │
│ 📒 الحساب ← رصيد سابق ← الحركات بالرصيد بعد كل حركة ← (إجمالي الشهر) ← إجمالي الحركة ← رصيد آخر المدة  …   │
│ إجمالي الدفتر ← الرصيد آخر المدة — كل الحسابات                                                         │
└ N حركة · دبل كليك على السطر = يفتح المستند                                    › السابق صفحة 1 من 1 التالي ‹ ┘
```
* بيفتح على «📚 كل الدليل» وآخر شهرين من غير ما تختار حاجة · 🔍 جنب الحساب = اختيار حساب أو **كذا حساب**
  (Ctrl / Shift + كليك).
* **مستوى التجميع**: «كل حساب فرعي لوحده» (الافتراضي) أو المستوى 1–4 = كل حساب في المستوى ده كشف واحد بكل اللي تحته.
* **⚙ الأعمدة**: المستخدم بيختار الأعمدة اللي تظهر (الستة الأساسيين افتراضياً) واختياره بيتحفظ له في القاعدة ·
  «البيان» ثابت · الإكسل بيطلّع الأعمدة اللي ظاهرة.
* الأرصدة بالجنيه «X مدين / X دائن» زي «📑 كشف الحساب ودفتر الأستاذ» · مفيش رسم بياني · الطباعة في آخر المرحلة.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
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
    QVBoxLayout,
    QWidget,
)

from app.printing.general_ledger import general_ledger_pdf
from app.printing.statement_job import StatementRequest
from app.services.errors import BusinessError
from app.services.general_ledger_service import LEVELS, PAGE_SIZE, PARTY_NAMES, GeneralLedgerService
from app.services.statement_service import balance_text
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.date_edit import DateEdit
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.party_edit import PARTY_TITLES, PartyEdit
from app.ui.common.statement_preview import StatementPreview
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

ALL_ID = 0                                     # «📚 كل الدليل» / «الكل» في خانات الاختيار
MULTI_ID = -1                                  # «N حسابات» (اختيار كذا حساب من 🔍)
ALL_TEXT = "📚 كل الدليل"
PREF_KEY = "general_ledger.columns"
COLUMNS_ALL = [("entry_date", "التاريخ"), ("doc_no", "المستند"), ("doc_type_name", "نوع المستند"),
               ("account", "الحساب"), ("description", "البيان"), ("cost_center", "مركز التكلفة"),
               ("project", "أمر التوريد"), ("party", "الطرف"), ("debit", "مدين"), ("credit", "دائن"),
               ("balance", "الرصيد")]
DEFAULT_COLUMNS = ("entry_date", "doc_no", "description", "debit", "credit", "balance")
LOCKED_COLUMNS = ("description",)              # «البيان» ثابت (عليه كلام صفوف الرصيد والإجمالي)
MONEY_START = 8                                # أول عمود فلوس (مدين)
DEBIT_COLOR, CREDIT_COLOR = "#087443", "#1D4ED8"
DRAFT_BG = "#FFFBEB"
LOOKUP_STYLE = ("QPushButton { background:#137A38; color:#FFFFFF; border:none; border-radius:6px; font-weight:800; }"
                "QPushButton:hover { background:#0F6B30; }")
# نوع الصف ← (الخلفية، لون الكلام) — نفس ألوان النموذج 1
ROW_STYLES = {
    "group": ("#1F2D3D", "#FFFFFF"), "prev": ("#EFF6FF", "#1D4ED8"), "carry": ("#EFF6FF", "#1D4ED8"),
    "month": ("#F8FAFC", "#475569"), "total": ("#E8F5EC", GREEN), "end": (GREEN, "#FFFFFF"),
    "grand_total": ("#0F172A", "#FFFFFF"), "grand_end": ("#0F6B30", "#FFFFFF"),
}
BALANCE_KINDS = ("prev", "carry", "end", "grand_end")
AMOUNT_KINDS = ("month", "total", "grand_total")
PERIOD_CHIPS = (("month", "الشهر ده"), ("two", "آخر شهرين"), ("quarter", "آخر 3 شهور"), ("ytd", "من أول السنة"),
                ("year", "السنة كلها"))
CARDS = (("groups", "الحسابات اللي في الدفتر", "#2563EB", "#111827", "#FFFFFF"),
         ("debit", "إجمالي المدين (الفترة)", "#16A34A", DEBIT_COLOR, "#FFFFFF"),
         ("credit", "إجمالي الدائن (الفترة)", "#DC2626", CREDIT_COLOR, "#FFFFFF"),
         ("diff", "المدين − الدائن", GREEN, GREEN, "#E8F5EC"))


def money(value: Any) -> str:
    if value in (None, ""):
        return ""
    v = Decimal(value)
    return f"{v:,.2f}" if v else ""


class GeneralLedgerScreen(ColumnChooserMixin, BaseScreen):
    DATE_FILTERS = True
    MODULE = "rep"
    TARGET = "general_ledger"
    TITLE = "دفتر الأستاذ"
    ICON = "📒"
    LIST_TITLE = "دفتر الأستاذ"
    EXIT_LAST = True
    COLUMNS = COLUMNS_ALL
    DEFAULT_COLUMNS = DEFAULT_COLUMNS
    LOCKED_COLUMNS = LOCKED_COLUMNS
    MONEY_START = MONEY_START

    def __init__(self, service: GeneralLedgerService | None = None, opener: Opener | None = None,
                 prefs: UserPrefsService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or GeneralLedgerService()
        self.opener = opener or _main_window_opener
        self.page = 1
        self.result: dict[str, Any] | None = None
        self._ready = False
        self._accounts: list[dict] = []
        self._multi_ids: list[int] = []
        self._from, self._to = self.service.default_period()
        self._init_columns(prefs, self.service.db)          # «⚙ الأعمدة» (مشتركة لكل التقارير)
        super().__init__(parent)
        self.search.hide()                                   # البحث بتاعنا في صف الفلاتر
        self._order_toolbar()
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
        self.run_button.setToolTip("يعرض الدفتر بالفلاتر اللي فوق")
        layout.addWidget(self.run_button)
        self.print_button = self._button("طباعة / PDF", "primary", self.preview_report)
        layout.addWidget(self.print_button)
        layout.addWidget(self.make_columns_button())

    def _order_toolbar(self) -> None:
        """عرض ▶ · طباعة · تصدير إكسل · ⚙ الأعمدة · تحديث · خروج."""
        layout = self.run_button.parentWidget().layout()
        buttons = (self.run_button, self.print_button, self.export_button, self.columns_button,
                   self.refresh_button, self.exit_button)
        for button in buttons:
            layout.removeWidget(button)
        for i, button in enumerate(buttons):
            layout.insertWidget(i, button)

    def update_extra_buttons(self):
        self.print_button.setEnabled(self.result is not None and self.can("view") and self.can("export"))

    def _make_print_request(self):
        for label, edit in (("الحساب", self.account_edit), ("مركز التكلفة", self.cc_edit),
                            ("أمر التوريد", self.project_edit), ("الطرف", self.party_edit)):
            if edit.isEnabled() and edit.currentData() is None:
                raise BusinessError(f"راجع اختيار {label} قبل الطباعة. اختار قيمة من القائمة أو اختار الكل.")
        filters = self.filters()
        dimensions = []
        for key, label, edit in (("cost_center_id", "مركز التكلفة", self.cc_edit),
                                 ("project_id", "أمر التوريد", self.project_edit),
                                 ("party_id", self.party_kind_combo.currentText(), self.party_edit)):
            if filters[key]:
                dimensions.append(f"{label}  {edit.text()}")
        return StatementRequest(
            settings=self.service.db.settings, service_type=type(self.service), filters=filters,
            columns=tuple(self.shown_columns()), render=general_ledger_pdf,
            options=dict(dimensions=tuple(dimensions), styles=ROW_STYLES.copy(),
                         debit_color=DEBIT_COLOR, credit_color=CREDIT_COLOR, draft_bg=DRAFT_BG),
        )

    def _make_preview(self):
        return StatementPreview(self, self.TITLE, self._make_print_request())

    def preview_report(self):
        self.update_extra_buttons()
        if not self.print_button.isEnabled():
            return
        try:
            preview = self._make_preview()
            try:
                preview.exec()
            finally:
                preview.deleteLater()
        except Exception as exc:
            messages.show_error(self, "تعذّرت معاينة دفتر الأستاذ", exc)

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

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        # الصف الأول: الحساب 🔍 · مستوى التجميع · من · إلى
        row = QHBoxLayout()
        row.setSpacing(10)
        self.account_edit = LookupEdit("اكتب كود الحساب أو اسمه…")
        self.account_find = self._find_button("اختار حساب أو كذا حساب (Ctrl / Shift + كليك)", self._find_account)
        self.level_combo = QComboBox()
        self.level_combo.addItem("كل حساب فرعي لوحده", None)
        for level in LEVELS:
            self.level_combo.addItem(f"المستوى {level} (كشف واحد بكل اللي تحته)", level)
        self.level_combo.setToolTip("المستوى 1–4 = كل حساب في المستوى ده كشف واحد بكل حركات اللي تحته")
        self.from_edit, self.to_edit = DateEdit(), DateEdit()
        for edit, value in ((self.from_edit, self._from), (self.to_edit, self._to)):
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)             # قبل الـ format (الـ RTL بيقلب الأجزاء)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
        row.addWidget(self._caption("الحساب"))
        row.addWidget(self.account_edit, 5)
        row.addWidget(self.account_find)
        row.addSpacing(8)
        row.addWidget(self._caption("مستوى التجميع"))
        row.addWidget(self.level_combo, 3)
        row.addSpacing(8)
        row.addWidget(self._caption("من"))
        row.addWidget(self.from_edit, 2)
        row.addWidget(self._caption("إلى"))
        row.addWidget(self.to_edit, 2)
        layout.insertLayout(0, row)
        # الصف التاني: فترات سريعة · بحث · المسودات · الحسابات اللي مالهاش حركة · إجمالي كل شهر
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
        self.find_edit.setPlaceholderText("🔍 بحث في البيان / الطرف / الرقم…")
        self.find_edit.setClearButtonEnabled(True)
        self.drafts_check = QCheckBox("المسودات")
        self.drafts_check.setToolTip("القيود اللي لسه مسودة (مش مترحّلة) تظهر معلّمة «مسودة» وتدخل في الرصيد")
        self.empty_check = QCheckBox("الحسابات اللي مالهاش حركة")
        self.empty_check.setToolTip("الحسابات اللي مالهاش رصيد ولا حركة في الفترة تظهر برصيد صفر")
        self.monthly_check = QCheckBox("إجمالي كل شهر")
        self.monthly_check.setToolTip("سطر «إجمالي الشهر» جوه كل حساب بعد آخر حركة في الشهر")
        for check in (self.drafts_check, self.empty_check, self.monthly_check):
            check.setStyleSheet("font-weight:800;")
        row2.addWidget(self.find_edit, 1)
        row2.addSpacing(8)
        row2.addWidget(self.drafts_check)
        row2.addWidget(self.empty_check)
        row2.addWidget(self.monthly_check)
        layout.insertLayout(1, row2)
        # الصف التالت: مركز التكلفة · أمر التوريد · الطرف
        row3 = QHBoxLayout()
        row3.setSpacing(10)
        self.cc_edit = LookupEdit("كل مراكز التكلفة")
        self.cc_find = self._find_button("اختار مركز التكلفة (الرئيسي = كل اللي تحته)", self._find_cc)
        self.project_edit = LookupEdit("كل أوامر التوريد")
        self.project_find = self._find_button("اختار أمر التوريد", self._find_project)
        self.party_kind_combo = QComboBox()
        self.party_kind_combo.addItem("كل الأطراف", None)
        for kind, name in PARTY_NAMES.items():
            self.party_kind_combo.addItem(name, kind)
        self.party_edit = PartyEdit("اختار نوع الطرف الأول", include_inactive=True)
        self.party_find = self._find_button("اختار الطرف", self.party_edit.open_search)
        row3.addWidget(self._caption("مركز التكلفة"))
        row3.addWidget(self.cc_edit, 3)
        row3.addWidget(self.cc_find)
        row3.addSpacing(8)
        row3.addWidget(self._caption("أمر التوريد"))
        row3.addWidget(self.project_edit, 3)
        row3.addWidget(self.project_find)
        row3.addSpacing(8)
        row3.addWidget(self._caption("الطرف"))
        row3.addWidget(self.party_kind_combo, 1)
        row3.addWidget(self.party_edit, 3)
        row3.addWidget(self.party_find)
        layout.insertLayout(2, row3)
        layout.insertWidget(3, self._build_header())
        layout.insertLayout(4, self._build_cards())
        self._mark_period_chip()
        self.account_edit.value_changed.connect(self._on_account)
        self.level_combo.currentIndexChanged.connect(lambda _i: self.run())
        self.from_edit.dateChanged.connect(self._on_dates)
        self.to_edit.dateChanged.connect(self._on_dates)
        self.period_buttons.buttonClicked.connect(self._on_period_chip)
        self.find_edit.returnPressed.connect(self.run)
        self.find_edit.textChanged.connect(lambda text: self.run() if not text else None)
        for check in (self.drafts_check, self.empty_check, self.monthly_check):
            check.toggled.connect(lambda _on: self.run())
        self.cc_edit.value_changed.connect(self._on_value)
        self.project_edit.value_changed.connect(self._on_value)
        self.party_kind_combo.currentIndexChanged.connect(self._on_party_kind)
        self.party_edit.value_changed.connect(self._on_value)

    def _build_header(self) -> QFrame:
        card = QFrame()
        card.setObjectName("glHeader")
        card.setStyleSheet(f"QFrame#glHeader {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; "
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
        self.cards: dict[str, tuple[QLabel, QLabel, QLabel]] = {}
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
            self.cards[key] = (value, note, caption)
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
            self._accounts = self.service.accounts()
            centers = self.service.cost_centers()
            projects = self.service.projects()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل الدليل", exc)
            self._accounts, centers, projects = [], [], []
        self._centers, self._projects = centers, projects
        self._fill_accounts(self.account_edit.currentData() if self.account_edit.currentData() is not None
                            else ALL_ID)
        self._fill(self.cc_edit, [(int(c["id"]), str(c["code"]), f"{c['code']} — {c['name']}"
                                   + ("" if c["is_leaf"] else " (بكل اللي تحته)")) for c in centers],
                   "كل مراكز التكلفة")
        self._fill(self.project_edit, [(int(p["id"]), str(p["code"]), f"{p['code']} — {p['name']}")
                                       for p in projects], "كل أوامر التوريد")
        if self.party_kind_combo.currentData():
            self.party_edit.reload()
        else:
            self._set_party_kind()

    @staticmethod
    def _fill(edit: LookupEdit, rows: list[tuple[int, str, str]], all_text: str) -> None:
        keep = edit.currentData()
        items = [(ALL_ID, "0", f"🧮 {all_text}")] + rows
        edit.blockSignals(True)
        edit.set_items(items, keep if keep in [r[0] for r in items] else ALL_ID)
        edit.blockSignals(False)

    def _fill_accounts(self, keep: Any) -> None:
        rows = [(ALL_ID, "0", ALL_TEXT)]
        if self._multi_ids:
            codes = [a["code"] for a in self._accounts if int(a["id"]) in self._multi_ids]
            rows.append((MULTI_ID, "", f"{len(codes)} حسابات: {'، '.join(codes[:6])}{'…' if len(codes) > 6 else ''}"))
        for a in self._accounts:
            text = f"{a['code']} — {a['name']}" + ("" if a["is_leaf"] else " (رئيسي)")
            if not a.get("is_active", True):
                text += " (موقوف)"
            rows.append((int(a["id"]), str(a["code"]), text))
        ids = [r[0] for r in rows]
        self.account_edit.blockSignals(True)
        self.account_edit.set_items(rows, keep if keep in ids else ALL_ID)
        self.account_edit.blockSignals(False)

    def _set_party_kind(self) -> None:
        """نوع الطرف ← البحث في النوع ده (وقت الطلب بس) والاختيار بيرجع «الكل»."""
        kind = self.party_kind_combo.currentData()
        if kind:
            self.party_edit.set_source(partial(self.service.parties, kind), PARTY_TITLES[kind],
                                       extras=[(ALL_ID, f"🧮 كل {PARTY_TITLES[kind]}")],
                                       placeholder="اكتب الكود أو الاسم ثم Enter…")
        else:
            self.party_edit.set_items([(ALL_ID, "0", "🧮 كل الأطراف")], ALL_ID)
        self.party_edit.setEnabled(bool(kind))
        self.party_find.setEnabled(bool(kind))

    def _find_account(self) -> None:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        rows = [{"id": ALL_ID, "code": "—", "name": ALL_TEXT, "type": "", "level": ""}]
        rows += [{"id": int(a["id"]), "code": a["code"], "name": ("   " * (int(a["level"]) - 1)) + a["name"],
                  "type": "فرعي" if a["is_leaf"] else "رئيسي", "level": int(a["level"])} for a in self._accounts]
        dialog = LookupDialog("الحسابات — Ctrl / Shift + كليك لكذا حساب",
                              [("code", "الكود"), ("name", "الحساب"), ("type", "النوع"), ("level", "المستوى")],
                              rows, parent=self, multi=True)
        if dialog.exec() and dialog.selected_ids:
            self.choose_accounts(dialog.selected_ids)

    def choose_accounts(self, ids: list[int]) -> None:
        """اختيار الحساب من 🔍: واحد ← هو · أكتر من واحد ← «N حسابات» · «كل الدليل» وسطهم ← كل الدليل."""
        ids = [int(i) for i in ids]
        if ALL_ID in ids or not ids:
            self._multi_ids = []
            self._fill_accounts(ALL_ID)
            self.account_edit.set_value(ALL_ID)
            self.run()
            return
        if len(ids) == 1:
            self._multi_ids = []
            self._fill_accounts(ids[0])
            self.run()
            return
        self._multi_ids = list(dict.fromkeys(ids))
        self._fill_accounts(MULTI_ID)
        self.run()

    def show_account(self, account_id: int, date_from: dt.date, date_to: dt.date,
                     cost_center_id: int | None = None, project_id: int | None = None) -> None:
        """يفتح الدفتر على حساب واحد بفترة وفلاتر معيّنة (من «📊 قائمة الدخل» بالدبل كليك) — المرحّل بس."""
        self._ready, ready = False, self._ready
        try:
            self._multi_ids = []
            self._fill_accounts(int(account_id))
            self.account_edit.set_value(int(account_id))
            self.from_edit.setDate(_qdate(date_from))
            self.to_edit.setDate(_qdate(date_to))
            for edit, value in ((self.cc_edit, cost_center_id), (self.project_edit, project_id)):
                edit.set_value(int(value) if value else ALL_ID)
            self.drafts_check.setChecked(False)
        finally:
            self._ready = ready
        self._mark_period_chip()
        self.run()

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

    def _on_account(self, value: Any) -> None:
        if value is not None:
            if value != MULTI_ID and self._multi_ids:
                self._multi_ids = []
                self._fill_accounts(value)
            self.run()

    def _on_value(self, value: Any) -> None:
        if value is not None:
            self.run()

    def _on_party_kind(self, _index: int) -> None:
        self._set_party_kind()
        self.run()

    def _on_dates(self, *_args: Any) -> None:
        self._mark_period_chip()
        self.run()

    def _chip_range(self, key: str) -> tuple[dt.date, dt.date]:
        """الشهر ده / آخر شهرين / آخر 3 شهور لحد «إلى» · من أول السنة لحد النهارده · السنة كلها (سنة «إلى»)."""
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
        value = self.account_edit.currentData()
        if value == MULTI_ID:
            accounts = list(self._multi_ids)
        elif value in (None, ALL_ID):
            accounts = None
        else:
            accounts = [int(value)]
        pick = lambda edit: None if edit.currentData() in (None, ALL_ID) else int(edit.currentData())  # noqa: E731
        kind = self.party_kind_combo.currentData()
        return {"account_ids": accounts, "level": self.level_combo.currentData(),
                "date_from": _pydate(self.from_edit.date()), "date_to": _pydate(self.to_edit.date()),
                "cost_center_id": pick(self.cc_edit), "project_id": pick(self.project_edit),
                "party_kind": kind, "party_id": pick(self.party_edit) if kind else None,
                "include_drafts": self.drafts_check.isChecked(), "show_empty": self.empty_check.isChecked(),
                "monthly": self.monthly_check.isChecked(), "search": self.find_edit.text().strip()}

    def run(self) -> None:
        """«عرض ▶» = الدفتر من أول صفحة بالفلاتر الحالية."""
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
        if not self._ready or self.invalid_filters():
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
        """F1 ← خانة «الحساب»."""
        self.account_edit.setFocus()
        self.account_edit.selectAll()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        kind = row.get("kind")
        if kind != "line":
            if kind == "group":
                return row.get("label", "") if key == self._anchor else ""
            if key == self._anchor:
                return row.get("label", "")
            if key in ("debit", "credit") and kind == "month":
                return money(row[key])
            if key in ("debit", "credit") and kind in AMOUNT_KINDS:
                return f"{Decimal(row[key]):,.2f}"
            if key == "balance" and kind in BALANCE_KINDS:
                return balance_text(row["balance"])
            return ""
        if key == "entry_date":
            return value.strftime("%d-%m-%Y") if value else ""
        if key in ("debit", "credit"):
            return money(value)
        if key == "balance":
            return balance_text(value)
        return "" if value is None else str(value)

    def refresh_list(self) -> None:
        self.table.clearSpans()
        self._apply_columns()
        if not super().refresh_list():
            self.result = None
        self.update_extra_buttons()
        if not self._ready:                       # وقت البناء (قبل الكروت)
            return
        self._paint_rows()
        self._update_header()
        self._update_cards()
        self._fit_columns()

    def _fit_columns(self) -> None:
        """عرض الأعمدة على أطول كلام في سطور الحركات — والبيان واخد الباقي."""
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        bold = QFont(self.table.font())
        bold.setBold(True)
        metrics = QFontMetrics(bold)
        black = QFont(header.font())
        black.setWeight(QFont.Black)
        title_metrics = QFontMetrics(black)
        desc = next(c for c, (k, _t) in enumerate(COLUMNS_ALL) if k == "description")
        for c, (key, _title) in enumerate(COLUMNS_ALL):
            if key == "description" or self.table.isColumnHidden(c):
                continue
            texts = [self.table.item(r, c).text() for r, row in enumerate(self.table.rows)
                     if self.table.item(r, c) is not None and (row["kind"] == "line" or c >= MONEY_START)]
            head = title_metrics.horizontalAdvance(self.table.horizontalHeaderItem(c).text()) + 40
            width = max([metrics.horizontalAdvance(t) + 28 for t in texts] + [head])
            header.setSectionResizeMode(c, QHeaderView.Interactive)
            self.table.setColumnWidth(c, min(320, width))
        header.setSectionResizeMode(desc, QHeaderView.Stretch)
        self.table.setTextElideMode(Qt.ElideNone)

    def _paint_rows(self) -> None:
        bold = QFont()
        bold.setBold(True)
        cols = len(COLUMNS_ALL)
        col_of = {key: c for c, (key, _t) in enumerate(COLUMNS_ALL)}
        anchor = col_of[self._anchor]
        for r, row in enumerate(self.table.rows):
            kind = row["kind"]
            if kind == "line":
                for key, color in (("debit", DEBIT_COLOR), ("credit", CREDIT_COLOR)):
                    item = self.table.item(r, col_of[key])
                    if item is not None and item.text():
                        item.setForeground(QBrush(QColor(color)))
                        item.setFont(bold)
                for key in ("description", "account", "party", "cost_center"):
                    item = self.table.item(r, col_of[key])
                    if item is not None:
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                party = self.table.item(r, col_of["party"])
                if party is not None and row.get("party_kind_name"):
                    party.setToolTip(row["party_kind_name"])
                project = self.table.item(r, col_of["project"])
                if project is not None and row.get("project_name"):
                    project.setToolTip(row["project_name"])
                balance = self.table.item(r, col_of["balance"])
                if balance is not None:
                    balance.setFont(bold)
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
            span = (cols if kind == "group" else MONEY_START) - anchor
            if span > 1:
                self.table.setSpan(r, anchor, 1, span)
            label = self.table.item(r, anchor)
            if label is not None:
                label.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)

    def _update_header(self) -> None:
        res = self.result
        if res is None:
            self.title_label.setText(f"{self.ICON} {self.TITLE}")
            self.summary_label.setText("")
            self.count_label.setText("")
            self._update_paging()
            return
        if res["is_all"]:
            title = ALL_TEXT
        elif len(res["accounts"]) == 1:
            a = res["accounts"][0]
            title = f"📒 {ltr(a['code'])}  {a['name']}" + ("" if a["is_leaf"] else "  (رئيسي)")
        else:
            title = f"📒 {len(res['accounts'])} حسابات: " + "، ".join(ltr(a["code"]) for a in res["accounts"][:8])
        level = res["level"]
        title += f"  — {'كل حساب فرعي لوحده' if level is None else f'تجميع بالمستوى {level}'}"
        extra = [self.cc_edit.text() if res["cost_center_id"] else "",
                 self.project_edit.text() if res["project_id"] else "",
                 self.party_edit.text() if res["party_id"] else ""]
        extra = [x for x in extra if x]
        if extra:
            title += f"  · {' · '.join(extra)}"
        self.title_label.setText(title)
        state = "شامل المسودات" if res["include_drafts"] else "المرحّل بس"
        self.summary_label.setText(
            f"من {ltr(res['date_from'].strftime('%d-%m-%Y'))} إلى {ltr(res['date_to'].strftime('%d-%m-%Y'))} · "
            f"{state} · الأرصدة بالجنيه (زي «كشف الحساب ودفتر الأستاذ»)"
            + (" · فلاتر مركز التكلفة / أمر التوريد / الطرف داخلة في الرصيد السابق" if res["dim_filtered"] else ""))
        if not res["groups"]:
            self.count_label.setText("مفيش حسابات ليها رصيد أو حركة بالفلاتر دي.")
        else:
            shown = (f"{res['shown']:,} من {res['lines']:,} حركة (بحث)" if res["filtered"]
                     else f"{res['lines']:,} حركة")
            self.count_label.setText(f"{res['groups']:,} حساب · {shown} في الفترة · "
                                     "دبل كليك على السطر = يفتح المستند")
        self._update_paging()

    def _update_cards(self) -> None:
        res = self.result
        one = bool(res and res["groups"] == 1)
        titles = {"groups": "رصيد أول المدة" if one else "الحسابات اللي في الدفتر",
                  "diff": "رصيد آخر المدة" if one else "المدين − الدائن"}
        for key, (value, note, caption) in self.cards.items():
            caption.setText(titles.get(key, next(c[1] for c in CARDS if c[0] == key)))
            if res is None:
                value.setText("—")
                note.setText("")
                continue
            if key == "groups":
                value.setText(balance_text(res["prev"]) if one else f"{res['groups']:,}")
                note.setText(f"قبل {res['date_from'].strftime('%d-%m-%Y')}" if one
                             else f"{res['lines']:,} حركة في الفترة")
            elif key == "diff":
                if one:
                    value.setText(balance_text(res["end"]))
                    note.setText(f"في {res['date_to'].strftime('%d-%m-%Y')}")
                else:
                    value.setText(f"{res['debit'] - res['credit']:,.2f}")
                    if res["dim_filtered"]:
                        note.setText("فيه فلتر — الإجمالي للي ظاهر بس")
                    elif res["is_all"]:
                        note.setText("✅ متوازن" if res["balanced"] else "⚠ فيه فرق (من المسودات)")
                    else:
                        note.setText("صافي حركة الفترة")
            else:
                value.setText(f"{Decimal(res[key]):,.2f}")
                note.setText("كل الحسابات" if not one else "حركة الفترة")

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

    # ---- تصدير إكسل (الدفتر كله بالأعمدة اللي ظاهرة) -----------------------------------
    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export") or self.result is None:
            return
        res = self.result
        if res["is_all"]:
            name = "كل الدليل"
        elif len(res["accounts"]) == 1:
            name = f"{res['accounts'][0]['code']} {res['accounts'][0]['name']}"
        else:
            name = f"{len(res['accounts'])} حسابات"
        title = f"{self.TITLE} {name} {res['date_from']:%d-%m-%Y} — {res['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx".replace("/", "-"),
                                              "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            full = self.service.statement(page=1, page_size=None, **self.filters())
            export_rows_to_excel(Path(path), self.TITLE, self.shown_columns(), full["rows"], self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر الدفتر ({full['groups']:,} حساب · {full['lines']:,} حركة).")
