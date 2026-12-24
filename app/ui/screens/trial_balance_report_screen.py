"""ميزان المراجعة في التقارير · النموذج الثاني · شجرة الحسابات."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QButtonGroup, QLineEdit, QCheckBox, QDialog, QPushButton, QVBoxLayout, QWidget,
)


from app.printing.statement_job import StatementRequest
from app.printing.trial_balance import trial_balance_pdf
from app.ui.common.data_table import DataTable
from app.services.errors import BusinessError
from app.services.trial_balance_report_service import TrialBalanceReportService, display
from app.services.trial_balance_service import TYPES
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import BORDER_CARD, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.trade_report_print import ReportPrintMixin

CARDS = (("debit", "حركة مدينة", "#1E3A5F", "#1E3A5F", "#FFFFFF"),
         ("credit", "حركة دائنة", "#1E3A5F", "#1E3A5F", "#FFFFFF"),
         ("ed", "رصيد مدين آخر المدة", GREEN, GREEN, "#E8F5EC"),
         ("ec", "رصيد دائن آخر المدة", GREEN, GREEN, "#E8F5EC"))


class TrialBalanceReportScreen(ReportPrintMixin, ColumnChooserMixin, BaseScreen):
    DATE_FILTERS = True
    MODULE = "rep"
    TARGET = "trial_balance_report"
    TITLE = "ميزان المراجعة (تقرير)"
    ICON = "⚖️"
    LIST_TITLE = "شجرة الحسابات · القيم بالجنيه"
    EXIT_LAST = True
    COLUMNS = [("name", "كود الحساب  /  اسم الحساب"), ("pd", "أول المدة\nمدين"), ("pc", "أول المدة\nدائن"),
               ("debit", "حركة الفترة\nمدين"), ("credit", "حركة الفترة\nدائن"),
               ("td", "المجاميع\nمدين"), ("tc", "المجاميع\nدائن"),
               ("ed", "آخر المدة\nمدين"), ("ec", "آخر المدة\nدائن")]
    LOCKED_COLUMNS = ("name",)
    DEFAULT_COLUMNS = ("name", "pd", "pc", "debit", "credit", "ed", "ec")
    MONEY_START = 1

    def __init__(self, service: TrialBalanceReportService | None = None,
                 parent: QWidget | None = None, prefs: UserPrefsService | None = None,
                 today: dt.date | None = None) -> None:
        self.service = service or TrialBalanceReportService()
        self.result: dict[str, Any] | None = None
        self.level = 2
        self.expanded = set()
        self.collapsed = set()
        self._ready = False
        self.today = today or dt.date.today()
        self._from, self._to = self.service.default_period(self.today)
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setToolTip("اضغط على السهم لفتح الفرع، أو اسم العميل لفتح كشفه. إجمالي العملاء هو صافي أرصدتهم.")
        self.table.cellClicked.connect(self._click)
        self.table.cellDoubleClicked.connect(self._double_click)
        self._ready = True
        self.run()
        if self.result:
            self.expanded.update(self.result["customer_path"])
            self.refresh_list()

    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def _make_print_request(self) -> StatementRequest:
        """المستوى والفروع والفلاتر والأعمدة بتتثبت وقت الضغط، والقراءة في الخلفية باتصال مستقل."""
        if self.invalid_filters() or not self.result:
            raise BusinessError("راجع فترة الميزان قبل الطباعة.")
        service = type(self.service)
        res = self.result
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report,
            filters=dict(date_from=res["date_from"], date_to=res["date_to"], include_closing=res["include_closing"]),
            columns=tuple(self.shown_columns()), render=trial_balance_pdf,
            options=dict(level=self.level, expanded=frozenset(self.expanded), collapsed=frozenset(self.collapsed),
                         account_type=self.types.currentData(), keyword=self.find_edit.text(),
                         show_zero=self.zero.isChecked()),
        )

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        dates = QHBoxLayout()
        self.from_edit, self.to_edit = DateEdit(), DateEdit()
        for label, edit, value in (("من", self.from_edit, self._from), ("إلى", self.to_edit, self._to)):
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
            edit.dateChanged.connect(self.run)
            dates.addWidget(QLabel(label))
            dates.addWidget(edit, 1)
        for title, key in (("الشهر الحالي", "month"), ("الربع الحالي", "quarter"),
                           ("من أول السنة", "year"), ("السنة كاملة", "full")):
            button = QPushButton(title)
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda _checked=False, k=key: self._set_period(k))
            dates.addWidget(button)
        self.closed = QCheckBox("بعد الإقفال")
        self.closed.toggled.connect(self.run)
        dates.addWidget(self.closed)
        layout.insertLayout(0, dates)
        filters = QHBoxLayout()
        self.types = QComboBox()
        self.types.addItem("كل الحسابات", None)
        for key, (title, _) in TYPES.items():
            self.types.addItem(title, key)
        self.types.currentIndexChanged.connect(self.refresh_list)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("بحث بكود أو اسم الحساب أو العميل")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.textChanged.connect(self._search_changed)
        self.zero = QCheckBox("إظهار الحسابات الصفرية")
        self.zero.toggled.connect(self.refresh_list)
        filters.addWidget(QLabel("نوع الحساب"))
        filters.addWidget(self.types, 1)
        filters.addWidget(self.find_edit, 2)
        filters.addWidget(self.zero)
        layout.insertLayout(1, filters)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("المستوى من الدليل"))
        self.levels = QButtonGroup(self)
        for n, title in enumerate(("١ الرئيسي", "٢ الثاني", "٣ الثالث", "٤ الرابع"), 1):
            button = QPushButton(title)
            button.setCheckable(True)
            button.setStyleSheet(CHIP_STYLE + " QPushButton:checked {background:#137A38;color:white;}")
            self.levels.addButton(button, n)
            button.setChecked(n == self.level)
            controls.addWidget(button)
        self.levels.idClicked.connect(self.set_level)
        self.customers_button = QPushButton("تفاصيل العملاء")
        self.customers_button.setStyleSheet(CHIP_STYLE)
        self.customers_button.clicked.connect(self.show_customers)
        controls.addWidget(self.customers_button)
        controls.addStretch()
        for title, action in (("فتح الكل", self.expand_all), ("رجوع للمستوى", self.collapse_all)):
            button = QPushButton(title)
            button.clicked.connect(action)
            button.setStyleSheet(CHIP_STYLE)
            controls.addWidget(button)
        layout.insertLayout(2, controls)
        layout.insertLayout(3, self._build_cards())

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

    def _set_period(self, key: str) -> None:
        start, end = self.service.default_period(self.today)
        if key == "month":
            start = self.today.replace(day=1)
        elif key == "quarter":
            month = (self.today.month - 1) // 3 * 3 + 1
            start = self.today.replace(month=month, day=1)
            end = (start.replace(month=month + 3) - dt.timedelta(days=1) if month < 10
                   else start.replace(month=12, day=31))
        elif key == "full":
            end = self.service.year_end(self.today)
        with QSignalBlocker(self.from_edit), QSignalBlocker(self.to_edit):
            self.from_edit.setDate(_qdate(start))
            self.to_edit.setDate(_qdate(end))
        self.run()


    def _on_selection(self):
        pass

    def open_lookup(self):
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def _clear_result(self):
        self.view = {}
        self.result = None
        self.update_extra_buttons()
        self.table.set_rows([])
        self.count_label.clear()
        for value, note in self.cards.values():
            value.setText("—")
            note.clear()

    def run(self):
        if not self.prepare_report_dates():
            self._clear_result()
            return
        if not self._ready:
            return
        try:
            self.result = self.service.report(_pydate(self.from_edit.date()), _pydate(self.to_edit.date()),
                                              include_closing=self.closed.isChecked())
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض الميزان", exc)
            return
        self.update_extra_buttons()
        self.refresh_list()

    def refresh_screen(self):
        self.run()

    def _search_changed(self):
        self.collapsed.clear()
        self.refresh_list()

    def set_level(self, level):
        self.level = level
        self.levels.button(level).setChecked(True)
        self.collapse_all()

    def collapse_all(self):
        self.expanded.clear()
        self.collapsed.clear()
        with QSignalBlocker(self.find_edit):
            self.find_edit.clear()
        self.refresh_list()

    def expand_all(self):
        if self.result:
            self.collapsed.clear()
            self.expanded.update(self.view["branches"])
            self.refresh_list()

    def show_customers(self):
        if not self.result:
            return
        with QSignalBlocker(self.find_edit), QSignalBlocker(self.types):
            self.find_edit.clear()
            if self.types.currentData() not in (None, "asset"):
                self.types.setCurrentIndex(0)
        path = self.result["customer_path"]
        self.collapsed.difference_update(path)
        self.expanded.update(path)
        self.refresh_list()
        for i, row in enumerate(self.table.rows):
            if row.get("count"):
                self.table.scrollToItem(self.table.item(i, 0), DataTable.PositionAtTop)
                return
        messages.info(self, "تفاصيل العملاء", "مفيش عملاء ظاهرين للفترة دي. جرّب إظهار الحسابات الصفرية.")

    def _click(self, i, column):
        if column or i >= len(self.table.rows):
            return
        row = self.table.rows[i]
        if row["kind"] == "group":
            aid = row["account_id"]
            if row["opened"]:
                self.expanded.discard(aid)
                self.collapsed.add(aid)
            else:
                self.collapsed.discard(aid)
                self.expanded.add(aid)
            self.refresh_list()
        elif row["kind"] != "total":
            self.open_statement(row)

    def _double_click(self, i, column):
        if column and i < len(self.table.rows) and self.table.rows[i]["kind"] in ("account", "customer"):
            self.open_statement(self.table.rows[i])

    @staticmethod
    def format_cell(key, value, row):
        if key == "name":
            indent = "    " * row.get("depth", 0)
            arrow = ("▼  " if row["opened"] else "◀  ") if row["kind"] == "group" else ""
            code = str(row["code"]) + "   " if "code" in row else ""
            count = f" ({row['count']})" if row.get("count") else ""
            return f"{indent}{arrow}{code}{value}{count}"
        return f"{value:,.2f}" if value else "—"

    def refresh_list(self):
        if not self._ready or not self.result:
            return
        self.view = display(self.result, self.level, self.expanded, self.types.currentData(),
                            self.find_edit.text(), self.zero.isChecked(), self.collapsed)
        rows = self.view["rows"]
        t = self.table
        self._apply_columns()
        t.set_rows(rows)
        header = t.horizontalHeader()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(112)
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:5px;}}")
        for i, row in enumerate(rows):
            kind = row["kind"]
            bg, fg = "#FFFFFF", "#172B49"
            if kind == "total":
                bg, fg = "#193653", "white"
            elif kind == "group":
                bg = "#D8F0E2" if row["count"] else "#ECF3FA" if row["depth"] else "#DEE8F2"
            elif kind == "customer":
                bg = "#F1FBF5"
            for j in range(t.columnCount()):
                cell = t.item(i, j)
                cell.setBackground(QColor(bg))
                cell.setForeground(QColor("#1559A2" if not j and kind in ("account", "customer") else fg))
                if not j:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                    cell.setToolTip("فتح أو طيّ الفرع" if kind == "group" else "فتح كشف الحساب" if kind != "total" else "")
                if kind in ("total", "group"):
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)
        totals = self.view["totals"]
        for key, (label, note) in self.cards.items():
            label.setText(ltr(f"{totals[key]:,.2f}"))
            note.hide()
        grand = self.result["grand"]
        diff = grand["ed"] - grand["ec"]
        ok = self.result["balanced"]
        status = "✓ ميزان الشركة متوازن" if ok else "فرق في ميزان الشركة"
        count = self.view["count"]
        shown = f"الحسابات الفرعية المعروضة {count}" if count else "مفيش حسابات مطابقة"
        self.count_label.setText(f"{status}    •    فرق آخر المدة للشركة {abs(diff):,.2f}    •    {shown}")
        fg, bg = ("#087443", "#E8F5EC") if ok else ("#B91C1C", "#FFF1EF")
        self.count_label.setStyleSheet(f"color:{fg};background:{bg};padding:8px;font-weight:bold;")

    def open_statement(self, row):
        result = self.result
        dlg = QDialog(self)
        dlg.setWindowTitle(f"كشف حساب · {row['code']}  {row['name']}")
        dlg.resize(960, 500)
        layout = QVBoxLayout(dlg)
        state = "بعد الإقفال" if result["include_closing"] else "قبل الإقفال"
        layout.addWidget(QLabel(f"{row['name']}   {result['date_from']:%d/%m/%Y} — {result['date_to']:%d/%m/%Y}   {state}"))

        def fmt(key, value, _row):
            if value is None:
                return ""
            if key == "balance":
                side = "مدين" if value > 0 else "دائن" if value < 0 else ""
                return f"{abs(value):,.2f} {side}"
            if key in ("debit", "credit"):
                return f"{value:,.2f}" if value else "—"
            return value.strftime("%d/%m/%Y") if key == "entry_date" else str(value)

        table = DataTable([("entry_date", "التاريخ"), ("entry_no", "القيد"), ("description", "البيان"),
                           ("debit", "مدين"), ("credit", "دائن"), ("balance", "الرصيد")], formatter=fmt)
        layout.addWidget(table)
        bar = QHBoxLayout()
        previous, next_button, counter = QPushButton("السابق"), QPushButton("التالي"), QLabel()
        for widget in (previous, counter, next_button):
            bar.addWidget(widget)
        layout.addLayout(bar)
        page = 1

        def load(number):
            nonlocal page
            try:
                lines, more = self.service.statement(result, row, number)
            except Exception as exc:
                messages.show_error(self, "تعذّر فتح الكشف", exc)
                return False
            page = number
            if page == 1:
                lines.insert(0, dict(description="رصيد أول المدة", balance=row["prev"]))
            if not more:
                lines.append(dict(description="آخر المدة", debit=row["debit"], credit=row["credit"], balance=row["end"]))
            table.set_rows(lines)
            table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
            previous.setEnabled(page > 1)
            next_button.setEnabled(more)
            counter.setText(f"صفحة {page}")
            return True

        previous.clicked.connect(lambda: load(page - 1))
        next_button.clicked.connect(lambda: load(page + 1))
        if load(1):
            dlg.exec()
        dlg.deleteLater()

    def export_excel(self):
        owner = self.export_owner()
        if not self.can("export") or not self.result:
            return
        res = self.result
        title = f"ميزان المراجعة مستوى {self.level} {res['date_from']:%d-%m-%Y} — {res['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or self.result is not res or owner != self.export_owner() or not self.can("export"):
            return
        try:
            columns = [(k, label.replace("\n", " · ")) for k, label in self.shown_columns()]
            export_rows_to_excel(Path(path), "ميزان المراجعة", columns, self.table.rows, self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّر الميزان بالمستوى والفروع والأعمدة الظاهرة.")
