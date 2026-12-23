"""تقرير «صرف نسب مهندسين المبيعات» · النموذج 1 بتعديل المستخدم (mockups/phase12/29_engineer_commissions_report.html).

الكروت: الإيرادات · التكاليف · الربح (قبل النسب) · قيمة النسب. الجدول سطر لكل مهندس في الحركة وتحته إجمالي ثابت، والضغط
على السطر بيوري حسابه ومنه للحركة نفسها. «الباقي» مش هنا (طلب المستخدم) — مكانه كشف حساب المهندس.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from app.printing.engineer_commissions_report import commissions_pdf
from app.printing.statement_job import StatementRequest
from app.services.engineer_commission_report_service import MONEY, EngineerCommissionReportService, cell_text, value_note
from app.services.errors import BusinessError
from app.services.general_ledger_service import last_two_months
from app.services.project_service import COMMISSION_BASES
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.date_edit import DateEdit
from app.ui.common.party_edit import PartyEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, Opener, _main_window_opener, _pydate, _qdate, ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockReportBase
from app.ui.screens.trade_report_print import ReportPrintMixin
from app.ui.screens.valuation_report_base import fill_sheet

ALL = -1
UNDER = {"commission_date": "تحت رقم الحركة", "customer": "تحت أمر التوريد"}       # بيبانوا سطر تاني في خانة اللي قبلهم
PERIODS = (("two", "آخر شهرين"), ("month", "الشهر الحالي"), ("quarter", "الربع الحالي"), ("year", "من أول السنة"))
# عمودين الشاشة المركّبين ← أعمدة إكسل منفصلة (تواريخ وأرقام)
EXCEL_COLUMNS = {"period": [("date_from", "من"), ("date_to", "لـ")], "rate": [("percent", "النسبة %"), ("basis_name", "أساس النسبة")]}


def money(value: Decimal) -> str:
    return ltr(f"{value:,.2f}")


def write_excel(path: str, result: dict[str, Any], columns: list[tuple[str, str]]) -> None:
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "صرف نسب المهندسين"
    titles = [new for key, title in columns for new in EXCEL_COLUMNS.get(key, [(key, title)])] + [("note", "ملاحظات")]
    rows = [{**r, "order": f"{r['order_code']} — {r['order_name']}", "basis_name": COMMISSION_BASES.get(r["basis"]),
             "note": value_note(r) or None} for r in result["rows"]]
    fill_sheet(sheet, titles, [*rows, {"number": "الإجمالي", "total": True, **{k: result[k] for k in MONEY}}])
    sheet.append([])
    for label, value in (("تاريخ الصرف من", result["date_from"]), ("لحد", result["date_to"]),
                         ("المهندس", result["engineer"] or "كل المهندسين"), ("أمر التوريد", result["order"] or "كل أوامر التوريد"),
                         ("بالجنيه المصري", "الحركات المترحّلة بس")):
        sheet.append([label, value])
        if isinstance(value, str):
            sheet.cell(sheet.max_row, 2).data_type = "s"
        else:
            sheet.cell(sheet.max_row, 2).number_format = "dd/mm/yyyy"
    book.save(path)


class DetailDialog(QDialog):
    """السطر اتحسب إزاي، وزرار يفتح الحركة."""

    def __init__(self, parent: Any, row: dict[str, Any], lines: list[str], open_row) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{row['number']}  •  {row['engineer']}  •  {row['order_code']}")
        self.setLayoutDirection(Qt.RightToLeft)
        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        self.lines = []
        for text in lines:
            label = QLabel(text)
            label.setWordWrap(True)
            label.setFixedWidth(620)
            label.setMinimumHeight(label.heightForWidth(620))
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setStyleSheet("background:#F8FAFC;border:1px solid #E2E8F0;border-radius:6px;padding:8px 11px;")
            layout.addWidget(label)
            self.lines.append(label)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        self.open_button, close = QPushButton("افتح الحركة"), QPushButton("إغلاق")
        self.open_button.clicked.connect(self.accept)
        self.open_button.clicked.connect(lambda: open_row(row))
        close.clicked.connect(self.reject)
        for button in (self.open_button, close):
            button.setStyleSheet(CHIP_STYLE)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)


class EngineerCommissionsReportScreen(ReportPrintMixin, StockReportBase):
    TARGET = "engineer_commissions_report"
    TITLE = "تقرير صرف نسب مهندسين المبيعات"
    ICON = "💼"
    LIST_TITLE = "نسب المهندسين بالجنيه  •  حسب تاريخ الصرف"
    COLUMNS = [("number", "الحركة"), ("commission_date", "تاريخ الصرف"), ("engineer", "المهندس"), ("order", "أمر التوريد"),
               ("customer", "العميل"), ("period", "عن فترة"), ("revenue", "إيراد المبيعات"), ("cost", "التكلفة"),
               ("profit", "ربح الفترة"), ("rate", "النسبة"), ("value", "القيمة"), ("settled", "المسدد")]
    LOCKED_COLUMNS = ("number", "value")
    MONEY_START = 6
    CARDS = (("revenue", "إجمالي الإيرادات", NAVY), ("cost", "إجمالي التكاليف", "#19569A"), ("profit", "إجمالي الربح", "#0E7490"),
             ("value", "إجمالي قيمة النسب", GREEN))

    def __init__(self, service: EngineerCommissionReportService | None = None, opener: Opener | None = None, parent=None, prefs=None,
                 today: dt.date | None = None) -> None:
        self.opener = opener or _main_window_opener
        super().__init__(service or EngineerCommissionReportService(), parent, prefs, today)

    # ---- الفلاتر ---------------------------------------------------------------------------------
    def add_list_filters(self, layout: QVBoxLayout) -> None:
        row, parties = QHBoxLayout(), QHBoxLayout()
        start, end = last_two_months(self.today)
        self.from_edit, self.to_edit = DateEdit(_qdate(start)), DateEdit(_qdate(end))
        for label, edit in (("تاريخ الصرف من", self.from_edit), ("لحد", self.to_edit)):
            edit.setLayoutDirection(Qt.LeftToRight)              # قبل التنسيق، وإلا Qt بيعكس اليوم والسنة
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setCalendarPopup(True)
            edit.setKeyboardTracking(False)
            edit.dateChanged.connect(self.run)
            row.addWidget(QLabel(label))
            row.addWidget(edit)
        self.period_buttons = QButtonGroup(self)
        for key, text in PERIODS:
            button = QPushButton(text)
            button.setCheckable(True)                            # الفترة المختارة بتنوّر أخضر زي تقرير المشتريات
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(CHIP_STYLE)
            button.setProperty("value", key)
            self.period_buttons.addButton(button)
            button.clicked.connect(lambda _checked=False, k=key: self._set_period(k))
            row.addWidget(button)
        self.engineer_edit = PartyEdit("اكتب كود المهندس أو اسمه…", self.service.engineers, "مهندسين المبيعات",
                                       extras=[(ALL, "كل المهندسين")], include_inactive=True, label=lambda r: r["name"])
        self.order_edit = PartyEdit("اكتب رقم الأمر أو اسمه…", self.service.orders, "أوامر التوريد",
                                    columns=[("code", "الأمر"), ("name", "الاسم"), ("customer", "العميل")],
                                    extras=[(ALL, "كل أوامر التوريد")])
        self.engineer_find, self.order_find = self.engineer_edit.search_button(), self.order_edit.search_button()
        for name, edit, find in (("المهندس", self.engineer_edit, self.engineer_find), ("أمر التوريد", self.order_edit, self.order_find)):
            edit.setAccessibleName(name)
            edit.value_changed.connect(self._on_choice)
            parties.addWidget(edit, 1)
            parties.addWidget(find)
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        parties.addWidget(reset)
        self.filter_box = QBoxLayout(QBoxLayout.LeftToRight)
        self.filter_box.addLayout(row)
        self.filter_box.addLayout(parties, 1)
        layout.insertLayout(0, self.filter_box)
        layout.insertLayout(1, self._cards_row(self.CARDS))
        self.notes = {}
        for key, value in self.cards.items():
            note = self.notes[key] = QLabel()
            note.setAlignment(Qt.AlignCenter)
            note.setStyleSheet("color:#5B6B80;font-size:12px;")
            value.parentWidget().layout().addWidget(note)
        self.notes["profit"].setText("قبل قيمة النسب")

    def _configure_table(self) -> None:
        self.table.cellClicked.connect(self._details)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:5px;}}")
        self.table.setToolTip("اضغط على السطر تشوف نسبته اتحسبت إزاي")
        # الإجمالي ثابت تحت الجدول (زي النموذج) بنفس عرض الأعمدة، وجنبه فراغ بعرض شريط التمرير عشان يفضلوا على خط واحد.
        self.totals = QTableWidget(1, len(self.COLUMNS))
        self.totals.horizontalHeader().hide()
        self.totals.verticalHeader().hide()
        self.totals.setEditTriggers(QTableWidget.NoEditTriggers)
        self.totals.setSelectionMode(QTableWidget.NoSelection)
        self.totals.setFocusPolicy(Qt.NoFocus)
        self.totals.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.totals.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.totals.setShowGrid(False)
        self.totals.setFixedHeight(34)
        self.totals.setRowHeight(0, 32)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.totals.horizontalHeader().setMinimumSectionSize(1)
        self.table.horizontalHeader().sectionResized.connect(lambda i, _old, width: width and self.totals.setColumnWidth(i, width))
        self.table.horizontalScrollBar().valueChanged.connect(self.totals.horizontalScrollBar().setValue)
        self.check = QLabel()
        self.check.setAlignment(Qt.AlignCenter)
        self.check.setWordWrap(True)
        layout = self.table.parentWidget().layout()
        bottom = QHBoxLayout()
        bottom.setSpacing(0)
        bottom.addWidget(self.totals)
        bottom.addSpacing(self.table.verticalScrollBar().sizeHint().width())
        layout.insertLayout(layout.indexOf(self.table) + 1, bottom)
        layout.insertWidget(layout.indexOf(self.table) + 2, self.check)
        self.table.horizontalHeaderItem(self.column_keys().index("settled")).setToolTip(
            "بالدفعات والخصومات لحد النهارده، موزّعة على الأقدم الأول (الدفعة على حساب المهندس كله)")

    def column_note(self, key: str) -> str:
        return f"  ({UNDER[key]})" if key in UNDER else super().column_note(key)

    def open_lookup(self) -> None:
        self.engineer_edit.open_search()

    def _on_choice(self, value: Any) -> None:
        if value is not None:
            self.run()

    def _period(self, key: str) -> tuple[dt.date, dt.date]:
        start, end = last_two_months(self.today)
        if key != "two":
            month = {"month": self.today.month, "quarter": (self.today.month - 1) // 3 * 3 + 1, "year": 1}[key]
            start = self.today.replace(month=month, day=1)
        return start, end

    def _mark_period(self) -> None:
        """زرار الفترة اللي على التاريخين. لو أكتر من زرار بنفس الفترة (يناير) ← اللي اتداس."""
        dates = _pydate(self.from_edit.date()), _pydate(self.to_edit.date())
        buttons = self.period_buttons.buttons()
        same = [b for b in buttons if self._period(b.property("value")) == dates]
        chosen = next((b for b in same if b.isChecked()), same[0] if same else None)
        self.period_buttons.setExclusive(False)                  # من غيرها مايطفوش كلهم
        for button in buttons:
            button.setChecked(button is chosen)
        self.period_buttons.setExclusive(True)

    def _set_period(self, key: str) -> None:
        start, end = self._period(key)
        with QSignalBlocker(self.from_edit), QSignalBlocker(self.to_edit):
            self.from_edit.setDate(_qdate(start))
            self.to_edit.setDate(_qdate(end))
        self.run()

    def reset(self) -> None:
        self.engineer_edit.set_party(ALL)
        self.order_edit.set_party(ALL)
        self._set_period("two")

    def refresh_screen(self) -> None:
        self.engineer_edit.reload()
        self.order_edit.reload()
        self.run()

    def filters(self) -> dict[str, Any]:
        pick = lambda edit: None if edit.currentData() == ALL else edit.currentData()  # noqa: E731
        return dict(date_from=_pydate(self.from_edit.date()), date_to=_pydate(self.to_edit.date()), engineer_id=pick(self.engineer_edit),
                    project_id=pick(self.order_edit))

    # ---- العرض -----------------------------------------------------------------------------------
    def run(self) -> None:
        if not self._ready:
            return
        self._mark_period()
        scope = self.filters()
        if scope["date_from"] > scope["date_to"]:
            self._clear_result()
            self.count_label.setText("تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.")
            return
        try:
            self.result = self.service.report(**scope)
        except Exception as exc:  # noqa: BLE001
            self._clear_result()
            messages.show_error(self, "تعذّر عرض التقرير", exc)
            return
        self.page = 1
        self.refresh_list()

    def _clear_result(self) -> None:
        super()._clear_result()
        self.notes["value"].clear()
        self.totals.hide()
        self.check.hide()
        self.export_button.setEnabled(False)

    def _allowed(self) -> bool:
        if self.result and not self.can("view"):
            self._clear_result()
        return self.result is not None

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        return cell_text(key, row, self.visible_keys, ltr)

    def refresh_list(self) -> None:
        if not self._ready or not self._allowed():
            return
        r = self.result
        count = len(r["rows"])
        pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(pages, max(1, self.page))
        start = (self.page - 1) * PAGE_SIZE
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.export_button.setEnabled(bool(count) and self.can("export"))
        self.update_extra_buttons()
        self._apply_columns()
        keys = self.column_keys()
        for key in UNDER:
            self.table.setColumnHidden(keys.index(key), True)
        self.table.set_rows(r["rows"][start:start + PAGE_SIZE])
        self.table.horizontalHeader().setStretchLastSection(False)
        for i, row in enumerate(self.table.rows):
            self.table.setRowHeight(i, 38)
            value = self.table.item(i, keys.index("value"))
            value.setForeground(QColor(RED if row["value"] < 0 else GREEN if row["value"] else "#64748B"))
            if row["profit"] is not None and row["profit"] < 0:
                self.table.item(i, keys.index("profit")).setForeground(QColor(RED))
            settled = self.table.item(i, keys.index("settled"))
            settled.setForeground(QColor("#9A3412" if row["value"] < 0 else GREEN if row["full"] else "#111827"))
        for key, label in self.cards.items():
            label.setText(f"{r[key]:,.2f}")
        self.notes["value"].setText(f"بعد خصم {money(r['deducted'])}" if r["deducted"] else "")
        self._show_totals(count)
        self._show_check()
        self.count_label.setText(
            f"{r['commissions']} حركة  •  {r['engineers']} مهندس  •  {r['orders']} أمر توريد  •  صفحة {self.page} من {pages}  •  "
            "الحركات المترحّلة بس  •  اضغط على السطر تشوف حسابه" if count else "مفيش نسب اتصرفت بالفلاتر دي.")

    def _show_totals(self, count: int) -> None:
        self.totals.setVisible(bool(count))
        self.totals.clearContents()
        self.totals.clearSpans()
        texts = {"number": f"الإجمالي ({count} سطر)", **{k: money(self.result[k]) for k in MONEY}}
        for i, key in enumerate(self.column_keys()):
            self.totals.setColumnHidden(i, self.table.isColumnHidden(i))
            item = QTableWidgetItem(texts.get(key, ""))
            item.setTextAlignment(Qt.AlignCenter)
            item.setBackground(QColor(NAVY))
            item.setForeground(QColor("white"))
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            if key in texts:
                self.totals.setItem(0, i, item)
        self.totals.setSpan(0, 0, 1, self.MONEY_START)
        for i, key in enumerate(self.column_keys()):
            if self.totals.item(0, i) is None and i >= self.MONEY_START:
                blank = QTableWidgetItem()
                blank.setBackground(QColor(NAVY))
                self.totals.setItem(0, i, blank)
        self._fit_columns()

    def _fit_columns(self) -> None:
        """كل عمود بعرض أطول كلام فيه (والإجمالي معاه)، والفاضي بيتوزّع عليهم كلهم. الشاشة ضيقة ← «أمر التوريد» بيتقص."""
        if not self.table.rows:
            return
        header, order = self.table.horizontalHeader(), self.column_keys().index("order")
        widths = {i: max(self.table.sizeHintForColumn(i), header.sectionSizeHint(i),
                         self.totals.sizeHintForColumn(i) if i >= self.MONEY_START else 0) + 6
                  for i in range(len(self.COLUMNS)) if not self.table.isColumnHidden(i)}
        room = self.table.viewport().width() - sum(widths.values())
        if room < 0:
            if order in widths:
                widths[order] = max(150, widths[order] + room)
        else:
            total = sum(widths.values())
            widths = {i: w + room * w // total for i, w in widths.items()}
            widths[max(widths, key=widths.get)] += self.table.viewport().width() - sum(widths.values())
        for i, width in widths.items():
            self.table.setColumnWidth(i, width)
            self.totals.setColumnWidth(i, width)

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        if self._ready:
            narrow = event.size().width() < 1340                # الفلاتر ماتتقصش ← سطرين
            self.filter_box.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
            QTimer.singleShot(0, self, self._fit_columns)         # بعد ما الجدول ياخد مقاسه الجديد

    def _show_check(self) -> None:
        r = self.result
        self.check.setVisible(r["profit_item"] is not None and bool(r["rows"]))
        if r["profit_item"] is None:
            return
        same = r["value"] + r["manual"] == r["profit_item"]
        extra = f" + قيود يدوي على الحساب {money(r['manual'])}" if r["manual"] else ""
        self.check.setText(f"قيمة النسب {money(r['value'])}{extra} {'=' if same else '≠'} بند «نسبة مهندس المبيعات» في تقرير الربحية "
                           f"لنفس الفترة {money(r['profit_item'])} {'✔' if same else '⚠'}")
        colors = ("#E7F7EC", GREEN) if same else ("#FEF2F2", RED)
        self.check.setStyleSheet(f"background:{colors[0]};color:{colors[1]};padding:6px;font-weight:bold;")

    # ---- التوضيح وفتح الحركة ------------------------------------------------------------------------
    def make_detail(self, row: dict[str, Any]) -> DetailDialog:
        return DetailDialog(self, row, self.service.detail(row), self.open_row)

    def _details(self, index: int, _column: int) -> None:
        if not self._allowed():
            return
        try:
            dialog = self.make_detail(self.table.rows[index])
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر عرض التوضيح", exc)
            return
        dialog.exec()
        dialog.deleteLater()

    def open_row(self, row: dict[str, Any]) -> None:
        try:
            window = self.opener("engineer_commissions")
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر فتح الحركة", exc)
            return
        if window is not None:
            window.load(row["commission_id"])

    # ---- الطباعة ----------------------------------------------------------------------------------
    def _make_print_request(self) -> StatementRequest:
        for edit in (self.engineer_edit, self.order_edit):
            edit.resolve()                                       # كلام مكتوب والخانة لسه ماتسابتش
            if edit.currentData() is None:
                raise BusinessError(f"راجع اختيار {edit.accessibleName()} قبل الطباعة. اختار من البحث أو اختار الكل.")
        service = type(self.service)
        return StatementRequest(settings=self.service.db.settings, service_type=service, load=service.report, filters=self.filters(),
                                columns=tuple(self.shown_columns()), render=commissions_pdf, options=dict(cards=self.CARDS))

    # ---- الإكسل -----------------------------------------------------------------------------------
    def export_excel(self) -> None:
        if not self._allowed() or not self.can("export") or not self.result["rows"]:
            return
        r = self.result
        name = f"{self.TITLE} {r['date_from']:%d-%m-%Y} — {r['date_to']:%d-%m-%Y}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", name, "Excel (*.xlsx)")
        if not path:
            return
        try:
            self.service.require_access(export=True)
            write_excel(path if path.lower().endswith(".xlsx") else path + ".xlsx", r, self.shown_columns())
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, self.TITLE, "اتصدّرت كل الصفحات حسب الفلاتر.")
