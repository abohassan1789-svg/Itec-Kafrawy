"""تقرير «📊 تقرير المبيعات والمرتجعات والصرف الوهمي» — المرحلة 12 «التقارير» (قرار المستخدم 2026-12-11: «التصميم
هيكون زي تقرير المشتريات» ← نفس النموذج 1 «سطر لكل صنف» بتاع ``mockups/phase12/04_purchases_report.html``، والعميل
بدل المورد).

```
┌ [عرض ▶] [طباعة / PDF] [تصدير إكسل] [⚙ الأعمدة] [تحديث] [خروج]                                                     ┐
│ العميل [👥 كل العملاء] 🔍   الصنف [📦 كل الأصناف] 🔍   من [..]  إلى [..]                                  │
│ (الشهر ده) (آخر شهرين) … بحث [….]  ☐ من غير رقم إلكتروني  ☐ الصرف الوهمي  ☐ المسودات                      │
│ النوع [▾]  فئة الصنف [..] 🔍  المخزن [▾]  فاتورة / بيان [▾]  نقدي / آجل [▾]  أمر التوريد [..] 🔍           │
│ ┌ المستندات ┐ ┌ المبيعات ┐ ┌ المرتجعات ┐ ┌ ض.ق.م ┐ ┌ صافي المبيعات ┐                                      │
│ ╔ التاريخ │ المستند │ (العميل) │ الصنف │ الوحدة │ … │ الكمية │ السعر │ (الخصم) │ الصافي │ ض.ق.م │ الإجمالي ╗  │
│ السطور (المرتجع بالسالب وأحمر · الوهمي من غير تأثير رمادي) ← إجمالي المبيعات ← إجمالي المرتجعات ←           │
│ صافي المبيعات ← (الصرف الوهمي من غير تأثير — مش داخل في الصافي)                                          │
└ N سطر · دبل كليك على السطر = يفتح الفاتورة / المرتجع / الإذن             › السابق صفحة 1 من 1 التالي ‹ ┘
```
* بيفتح على «👥 كل العملاء» وآخر شهرين · عمود «العميل» بيظهر في «كل العملاء» بس.
* **الصرف الوهمي** (رد المستخدم): المأثّر على الحسابات داخل مع المبيعات · اللي من غير تأثير بـ ☑ «الصرف الوهمي»
  (أو النوع «صرف وهمي») بسطور رمادي وإجمالي لوحده بعد الصافي.
* **⚙ الأعمدة** (:mod:`app.ui.common.column_chooser`): الافتراضي زي المشتريات — والباقي (المخزن · أمر التوريد ·
  فاتورة / بيان · نقدي / آجل · الرقم الإلكتروني · مرجع العميل · الخصم · **التكلفة · الربح** · بالعملة) من القايمة ·
  «الصنف» ثابت · الإكسل بالأعمدة الظاهرة.
* المبالغ بالجنيه · طباعة كل السطور المطابقة بالأعمدة الظاهرة.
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

from dataclasses import replace
from app.printing.sales import sales_pdf
from app.services.sales_report_service import (
    DOC_KINDS,
    PAGE_SIZE,
    PAY_KINDS,
    STOCK_KINDS,
    SalesReportService,
)
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.date_edit import DateEdit
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.party_edit import PartyEdit
from app.ui.common.theme import BORDER_CARD, FIRST_COLUMN, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import CHIP_STYLE, Opener, _main_window_opener, _pydate, _qdate, ltr
from app.ui.screens.trade_report_print import TradeReportPrintMixin

ALL_ID = 0
DOC_SCREENS = {"sale": "sales_invoices", "return": "sales_returns", "fake": "fake_dispatches"}
COLUMNS_ALL = [("doc_date", "التاريخ"), ("doc_no", "المستند"), ("customer", "العميل"), ("item", "الصنف"),
               ("unit", "الوحدة"), ("warehouse", "المخزن"), ("project", "أمر التوريد"),
               ("stock_kind", "فاتورة / بيان"), ("goods_kind", "نوع البضاعة"), ("pay_kind", "نقدي / آجل"), ("e_invoice_no", "الرقم الإلكتروني"),
               ("ref_no", "مرجع العميل"), ("qty", "الكمية"), ("price", "السعر"), ("discount", "الخصم"),
               ("net", "الصافي"), ("vat", "ض.ق.م"), ("total", "الإجمالي"), ("cost", "التكلفة"),
               ("profit", "الربح"), ("fc", "بالعملة")]
DEFAULT_COLUMNS = ("doc_date", "doc_no", "customer", "item", "unit", "qty", "price", "net", "vat", "total")
MONEY_START = 12                               # «الكمية» — كلام صفوف الإجمالي قبلها
MONEY_KEYS = ("discount", "net", "vat", "total", "cost", "profit")
IN_COLOR, RET_COLOR, FAKE_COLOR = "#087443", "#B91C1C", "#6B7280"
RET_BG, DRAFT_BG, FAKE_BG = "#FFF5F5", "#FFFBEB", "#F3F4F6"
LOOKUP_STYLE = ("QPushButton { background:#137A38; color:#FFFFFF; border:none; border-radius:6px; font-weight:800; }"
                "QPushButton:hover { background:#0F6B30; }")
ROW_STYLES = {"total_sale": ("#E8F5EC", GREEN), "total_return": ("#FEF2F2", RET_COLOR),
              "grand": ("#0F172A", "#FFFFFF"), "total_fake": ("#E5E7EB", "#374151")}
PERIOD_CHIPS = (("month", "الشهر ده"), ("two", "آخر شهرين"), ("quarter", "آخر 3 شهور"), ("ytd", "من أول السنة"),
                ("year", "السنة كلها"))
CARDS = (("docs", "المستندات", "#2563EB", "#111827", "#FFFFFF"),
         ("sale", "المبيعات (قبل الضريبة)", "#16A34A", IN_COLOR, "#FFFFFF"),
         ("return", "المرتجعات (قبل الضريبة)", "#DC2626", RET_COLOR, "#FFFFFF"),
         ("vat", "ض.ق.م (صافي)", "#7C3AED", "#6D28D9", "#FFFFFF"),
         ("total", "صافي المبيعات", GREEN, GREEN, "#E8F5EC"))


def money(value: Any) -> str:
    if value in (None, ""):
        return ""
    v = Decimal(value)
    return f"{v:,.2f}" if v else ""


def qty_text(value: Any) -> str:
    return f"{Decimal(value):,.6f}".rstrip("0").rstrip(".")


class SalesReportScreen(TradeReportPrintMixin, ColumnChooserMixin, BaseScreen):
    DATE_FILTERS = True
    MODULE = "rep"
    TARGET = "sales_report"
    TITLE = "تقرير المبيعات"
    ICON = "📊"
    LIST_TITLE = "تقرير المبيعات والمرتجعات"
    EXIT_LAST = True
    COLUMNS = COLUMNS_ALL
    DEFAULT_COLUMNS = DEFAULT_COLUMNS
    LOCKED_COLUMNS = ("item",)                     # «الصنف» ثابت
    MONEY_START = MONEY_START
    render_pdf = staticmethod(sales_pdf)
    print_cards = CARDS
    print_draft_bg = DRAFT_BG

    def __init__(self, service: SalesReportService | None = None, opener: Opener | None = None,
                 parent: QWidget | None = None, prefs: UserPrefsService | None = None) -> None:
        self.service = service or SalesReportService()
        self.opener = opener or _main_window_opener
        self.page = 1
        self.result: dict[str, Any] | None = None
        self._ready = False
        self._from, self._to = self.service.default_period()
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        list_layout = self.count_label.parentWidget().layout()
        list_layout.removeWidget(self.count_label)
        list_layout.addLayout(self._build_footer())
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.setToolTip("دبل كليك على السطر = يفتح الفاتورة / المرتجع / الإذن")
        self._ready = True
        self._load_choices()
        if not self.SKIP_FIRST_LOAD:
            self.refresh_list()

    # ---- ⚙ الأعمدة ----------------------------------------------------------------
    def auto_hidden_columns(self) -> set[str]:
        """عمود «العميل» في «كل العملاء» بس."""
        edit = getattr(self, "customer_edit", None)
        hidden = {"customer"} if edit is not None and edit.currentData() not in (None, ALL_ID) else set()
        if not self.service.can_show_cost():
            hidden.update(("cost", "profit"))
        return hidden

    def column_note(self, key: str) -> str:
        if key == "customer":
            return "  (في «كل العملاء» بس)"
        return super().column_note(key)

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def _print_party(self):
        return "العميل", self.customer_edit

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
        # الصف الأول: العميل 🔍 · الصنف 🔍 · من · إلى
        row = QHBoxLayout()
        row.setSpacing(10)
        self.customer_edit = PartyEdit("اكتب كود العميل أو اسمه…", self.service.customers,
                                       columns=[("code", "الكود"), ("name", "العميل")],
                                       extras=[(ALL_ID, "👥 كل العملاء")], include_inactive=True)
        self.customer_find = self._find_button("اختار العميل", self.customer_edit.open_search)
        self.item_edit = LookupEdit("اكتب كود الصنف أو اسمه…")
        self.item_find = self._find_button("اختار الصنف", self._find_item)
        self.from_edit, self.to_edit = DateEdit(), DateEdit()
        for edit, value in ((self.from_edit, self._from), (self.to_edit, self._to)):
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
        row.addWidget(self._caption("العميل"))
        row.addWidget(self.customer_edit, 4)
        row.addWidget(self.customer_find)
        row.addSpacing(8)
        row.addWidget(self._caption("الصنف"))
        row.addWidget(self.item_edit, 4)
        row.addWidget(self.item_find)
        row.addSpacing(8)
        row.addWidget(self._caption("من"))
        row.addWidget(self.from_edit, 2)
        row.addWidget(self._caption("إلى"))
        row.addWidget(self.to_edit, 2)
        layout.insertLayout(0, row)
        # الصف التاني: فترات سريعة · بحث · من غير رقم إلكتروني · الصرف الوهمي · المسودات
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
        self.find_edit.setPlaceholderText("🔍 بحث في رقم المستند / العميل / مرجع العميل / الصنف…")
        self.find_edit.setClearButtonEnabled(True)
        self.noe_check = QCheckBox("من غير رقم إلكتروني")
        self.noe_check.setToolTip("فواتير البيع (مش البيان ولا المرتجع ولا الصرف الوهمي) اللي لسه مالهاش رقم إلكتروني")
        self.fake_check = QCheckBox("الصرف الوهمي")
        self.fake_check.setToolTip("أذون الصرف الوهمي اللي من غير «التأثير على الحسابات» (كمية بس) تظهر رمادي بإجمالي "
                                   "لوحده — ومابتدخلش في الصافي (المأثّر على الحسابات داخل دايماً مع المبيعات)")
        self.drafts_check = QCheckBox("المسودات")
        self.drafts_check.setToolTip("المستندات اللي لسه مسودة تظهر معلّمة «مسودة» وتدخل في الإجمالي")
        for check in (self.noe_check, self.fake_check, self.drafts_check):
            check.setStyleSheet("font-weight:800;")
        row2.addWidget(self.find_edit, 1)
        row2.addSpacing(8)
        row2.addWidget(self.noe_check)
        row2.addWidget(self.fake_check)
        row2.addWidget(self.drafts_check)
        layout.insertLayout(1, row2)
        # الصف التالت: النوع · فئة الصنف 🔍 · المخزن · فاتورة / بيان · نقدي / آجل · أمر التوريد 🔍
        row3 = QHBoxLayout()
        row3.setSpacing(10)
        self.kind_combo = self._combo([(None, "مبيعات ومرتجعات")] + [(k, v) for k, v in DOC_KINDS.items()])
        self.category_edit = LookupEdit("كل الفئات")
        self.category_find = self._find_button("اختار فئة الصنف (الرئيسية = كل اللي تحتها)", self._find_category)
        self.warehouse_combo = self._combo([(None, "كل المخازن")])
        self.stock_combo = self._combo([(None, "الكل")] + [(k, v) for k, v in STOCK_KINDS.items()])
        self.pay_combo = self._combo([(None, "الكل")] + [(k, v) for k, v in PAY_KINDS.items()])
        self.project_edit = LookupEdit("كل أوامر التوريد")
        self.project_find = self._find_button("اختار أمر التوريد", self._find_project)
        for caption, widget, stretch, button in (
                ("النوع", self.kind_combo, 2, None), ("فئة الصنف", self.category_edit, 3, self.category_find),
                ("المخزن", self.warehouse_combo, 2, None), ("فاتورة / بيان", self.stock_combo, 1, None),
                ("نقدي / آجل", self.pay_combo, 1, None), ("أمر التوريد", self.project_edit, 3, self.project_find)):
            row3.addWidget(self._caption(caption))
            row3.addWidget(widget, stretch)
            if button is not None:
                row3.addWidget(button)
            row3.addSpacing(6)
        layout.insertLayout(2, row3)
        layout.insertWidget(3, self._build_header())
        layout.insertLayout(4, self._build_cards())
        self._mark_period_chip()
        for edit in (self.customer_edit, self.item_edit, self.category_edit, self.project_edit):
            edit.value_changed.connect(self._on_value)
        self.from_edit.dateChanged.connect(self._on_dates)
        self.to_edit.dateChanged.connect(self._on_dates)
        self.period_buttons.buttonClicked.connect(self._on_period_chip)
        for combo in (self.kind_combo, self.warehouse_combo, self.stock_combo, self.pay_combo):
            combo.currentIndexChanged.connect(lambda _i: self.run())
        self.find_edit.returnPressed.connect(self.run)
        self.find_edit.textChanged.connect(lambda text: self.run() if not text else None)
        for check in (self.noe_check, self.fake_check, self.drafts_check):
            check.toggled.connect(lambda _on: self.run())

    def _build_header(self) -> QFrame:
        card = QFrame()
        card.setObjectName("salHeader")
        card.setStyleSheet(f"QFrame#salHeader {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; "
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
            self._items = self.service.items()
            self._categories = self.service.categories()
            warehouses = self.service.warehouses()
            self._projects = self.service.projects()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل الاختيارات", exc)
            self._items, self._categories, warehouses, self._projects = [], [], [], []
        self.customer_edit.reload()
        self._fill(self.item_edit, [(int(i["id"]), i["code"], f"{i['code']} — {i['name']}"
                                     + (" (خدمة)" if i["is_service"] else "")) for i in self._items],
                   "📦 كل الأصناف")
        self._fill(self.category_edit, [(int(c["id"]), c["code"], f"{c['code']} — {c['name']}")
                                         for c in self._categories], "كل الفئات")
        self._fill(self.project_edit, [(int(p["id"]), p["code"], f"{p['code']} — {p['name']}")
                                        for p in self._projects], "كل أوامر التوريد")
        keep = self.warehouse_combo.currentData()
        self.warehouse_combo.blockSignals(True)
        self.warehouse_combo.clear()
        self.warehouse_combo.addItem("كل المخازن", None)
        for w in warehouses:
            self.warehouse_combo.addItem(w["name"] + (" (وهمي)" if w.get("is_virtual") else ""), int(w["id"]))
        self.warehouse_combo.setCurrentIndex(max(0, self.warehouse_combo.findData(keep)) if keep else 0)
        self.warehouse_combo.blockSignals(False)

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

    def _find_item(self) -> None:
        self._lookup("الأصناف", [("code", "الكود"), ("name", "الصنف"), ("unit", "الوحدة")],
                     [{"id": ALL_ID, "code": "—", "name": "📦 كل الأصناف", "unit": ""}]
                     + [{"id": int(i["id"]), "code": i["code"], "name": i["name"], "unit": i["unit_name"]}
                        for i in self._items], self.item_edit)

    def _find_category(self) -> None:
        self._lookup("فئات الأصناف", [("code", "الكود"), ("name", "الفئة")],
                     [{"id": ALL_ID, "code": "—", "name": "كل الفئات"}]
                     + [{"id": int(c["id"]), "code": c["code"], "name": c["name"]} for c in self._categories],
                     self.category_edit)

    def _find_project(self) -> None:
        self._lookup("أوامر التوريد", [("code", "الكود"), ("name", "الاسم")],
                     [{"id": ALL_ID, "code": "—", "name": "كل أوامر التوريد"}]
                     + [{"id": int(p["id"]), "code": p["code"], "name": p["name"]} for p in self._projects],
                     self.project_edit)

    def _on_value(self, value: Any) -> None:
        if value is not None:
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
        return {"date_from": _pydate(self.from_edit.date()), "date_to": _pydate(self.to_edit.date()),
                "customer_id": pick(self.customer_edit), "item_id": pick(self.item_edit),
                "category_id": pick(self.category_edit), "warehouse_id": self.warehouse_combo.currentData(),
                "project_id": pick(self.project_edit), "doc_kind": self.kind_combo.currentData(),
                "stock_kind": self.stock_combo.currentData(), "pay_kind": self.pay_combo.currentData(),
                "no_e_invoice": self.noe_check.isChecked(), "include_fake": self.fake_check.isChecked(),
                "include_drafts": self.drafts_check.isChecked(),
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
        if not self._ready or self.invalid_filters():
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
        """اختيار سطر مابيعملش حاجة (الدبل كليك هو اللي بيفتح المستند)."""

    def open_lookup(self) -> None:
        """F1 ← خانة «العميل»."""
        self.customer_edit.setFocus()
        self.customer_edit.selectAll()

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
        if key == "qty":
            return qty_text(value)
        if key == "price":
            return f"{Decimal(value):,.2f}"
        if key in MONEY_KEYS:
            return money(value)
        return "" if value is None else str(value)

    def refresh_list(self) -> None:
        self.table.clearSpans()
        self._apply_columns()
        if not super().refresh_list():
            self.result = None
        self.update_extra_buttons()
        if not self._ready:
            return
        self._paint_rows()
        self._update_header()
        self._update_cards()
        self._fit_columns()

    def _fit_columns(self) -> None:
        """عرض الأعمدة على أطول كلام في السطور — والصنف واخد الباقي."""
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        bold = QFont(self.table.font())
        bold.setBold(True)
        metrics = QFontMetrics(bold)
        black = QFont(header.font())
        black.setWeight(QFont.Black)
        title_metrics = QFontMetrics(black)
        stretch = self.column_keys().index("item")
        for c, (key, _title) in enumerate(COLUMNS_ALL):
            if key == "item" or self.table.isColumnHidden(c):
                continue
            texts = [self.table.item(r, c).text() for r, row in enumerate(self.table.rows)
                     if self.table.item(r, c) is not None and (row["kind"] == "line" or c >= MONEY_START)]
            head = title_metrics.horizontalAdvance(self.table.horizontalHeaderItem(c).text()) + 40
            width = max([metrics.horizontalAdvance(t) + 28 for t in texts] + [head])
            header.setSectionResizeMode(c, QHeaderView.Interactive)
            self.table.setColumnWidth(c, min(320, width))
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
                ret = row.get("is_return")
                fake = row.get("is_fake") and not row.get("counted")
                for key in ("customer", "item"):
                    item = self.table.item(r, col_of[key])
                    if item is not None:
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                for key in ("qty", "net", "vat", "total", "cost", "profit"):
                    item = self.table.item(r, col_of[key])
                    if item is not None and item.text():
                        if item.text().startswith("-"):
                            item.setText("‎" + item.text())          # علامة السالب على الشمال (RTL)
                        if ret:
                            item.setForeground(QBrush(QColor(RET_COLOR)))
                        elif fake:
                            item.setForeground(QBrush(QColor(FAKE_COLOR)))
                        if key == "total":
                            item.setFont(bold)
                doc = self.table.item(r, col_of["doc_no"])
                if doc is not None:
                    doc.setForeground(QBrush(QColor(RET_COLOR if ret else FAKE_COLOR if fake else IN_COLOR)))
                    doc.setFont(bold)
                    tip = [row.get("customer", "")]
                    if row.get("ref_no"):
                        tip.append(f"مرجع العميل: {row['ref_no']}")
                    if row.get("e_invoice_no"):
                        tip.append(f"الإلكتروني: {row['e_invoice_no']}")
                    if row.get("fc"):
                        tip.append(row["fc"])
                    doc.setToolTip(" · ".join(t for t in tip if t))
                bg = DRAFT_BG if row.get("is_draft") else RET_BG if ret else FAKE_BG if fake else None
                if bg:
                    for c in range(cols):
                        item = self.table.item(r, c)
                        if item is not None:
                            item.setBackground(QBrush(QColor(bg)))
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
        cust = res["customer"]
        title = "👥 كل العملاء" if cust is None else f"👤 {ltr(cust['code'])}  {cust['name']}"
        extra = [self.item_edit.text() if self.item_edit.currentData() else "",
                 self.category_edit.text() if self.category_edit.currentData() else "",
                 self.warehouse_combo.currentText() if self.warehouse_combo.currentData() else "",
                 self.project_edit.text() if self.project_edit.currentData() else "",
                 self.kind_combo.currentText() if self.kind_combo.currentData() else "",
                 self.stock_combo.currentText() if self.stock_combo.currentData() else "",
                 self.pay_combo.currentText() if self.pay_combo.currentData() else "",
                 "من غير رقم إلكتروني" if res["no_e_invoice"] else ""]
        extra = [x for x in extra if x]
        if extra:
            title += f"  · {' · '.join(extra)}"
        self.title_label.setText(title)
        state = "شامل المسودات" if res["include_drafts"] else "المرحّل بس"
        fake = " · شامل الصرف الوهمي (مش داخل في الصافي)" if res["fake"]["lines"] else ""
        self.summary_label.setText(
            f"من {ltr(res['date_from'].strftime('%d-%m-%Y'))} إلى {ltr(res['date_to'].strftime('%d-%m-%Y'))} · "
            f"{state} · المبالغ بالجنيه · المرتجع بالسالب{fake}")
        if not res["lines"]:
            self.count_label.setText("مفيش مبيعات ولا مرتجعات بالفلاتر دي.")
        else:
            docs = res["docs"] + res["fake"]["docs"]
            self.count_label.setText(f"{res['lines']:,} سطر في {docs:,} مستند · "
                                     "دبل كليك على السطر = يفتح الفاتورة / المرتجع / الإذن")
        self._update_paging()

    def _update_cards(self) -> None:
        res = self.result
        for key, (value, note) in self.cards.items():
            if res is None:
                value.setText("—")
                note.setText("")
                continue
            sale, ret, fake = res["sale"], res["return"], res["fake"]
            if key == "docs":
                value.setText(f"{res['docs']:,}")
                note.setText(f"{sale['docs']:,} بيع · {ret['docs']:,} مرتجع"
                             + (f" · {fake['docs']:,} وهمي برّه" if fake["docs"] else ""))
            elif key == "sale":
                value.setText(f"{sale['net']:,.2f}")
                note.setText(f"{sale['lines']:,} سطر")
            elif key == "return":
                value.setText(f"{-ret['net']:,.2f}")
                pct = (-ret["net"] / sale["net"] * 100) if sale["net"] else Decimal(0)
                note.setText(f"{pct:,.1f}% من المبيعات" if sale["net"] else f"{ret['lines']:,} سطر")
            elif key == "vat":
                value.setText(f"{res['vat']:,.2f}")
                note.setText("مخرجات")
            else:
                value.setText(f"{res['total']:,.2f}")
                note.setText(f"شامل الضريبة · قبلها {res['net']:,.2f}")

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
        key = DOC_SCREENS[row["doc_kind"]]
        try:
            window = self.opener(key)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر فتح المستند", exc)
            return
        if window is None or not hasattr(window, "load"):
            return
        if window.load(row["doc_id"]) and hasattr(window, "table"):
            if not window.table.select_id(row["doc_id"]):
                window.table.clearSelection()

    # ---- تصدير إكسل (التقرير كله بالأعمدة اللي ظاهرة) ----------------------------------
    def _make_print_request(self):
        request = super()._make_print_request()
        if any(key in ("cost", "profit") for key, _ in request.columns):
            return replace(request, scope_permissions=((self.service.SHOW_COST, True),))
        return request

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export") or self.result is None:
            return
        res = self.result
        name = "كل العملاء" if res["customer"] is None else res["customer"]["name"]
        title = f"{self.TITLE} {name} {res['date_from']:%d-%m-%Y} — {res['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx".replace("/", "-"),
                                              "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            full = self.service.report(page=1, page_size=None, **self.filters())
            export_rows_to_excel(Path(path), self.TITLE, self.shown_columns(), full["rows"], self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر التقرير ({full['docs']:,} مستند · {full['lines']:,} سطر).")
