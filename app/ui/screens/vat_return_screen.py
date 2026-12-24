"""إقرار ضريبة القيمة المضافة الشهري · ملخص الإقرار في جدولين جنب بعض."""
import csv
from decimal import Decimal

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTabWidget, QVBoxLayout,
)

from app.printing.statement_job import StatementRequest
from app.printing.vat_return import vat_pdf
from app.services.errors import PermissionDenied
from app.services.vat_return_service import SCOPES, SIDES, VatReturnService
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.control_reconciliation_screen import DetailPage, detail_guard, format_cell
from app.ui.screens.stock_report_base import NAVY, RED, StockReportBase
from app.ui.screens.trade_report_print import ReportPrintMixin
from app.ui.screens.valuation_report_base import fill_sheet, fill_table

BASES = [("taxable", "خاضع"), ("zero", "صفري"), ("exempt", "معفى"), ("base", "قبل الضريبة")]
REFERENCE = [("entry_date", "التاريخ"), ("ref", "المرجع"), ("description", "البيان")]
LEDGER = [("accounts", "حساب الضريبة"), ("debit", "مدين ضريبة"), ("credit", "دائن ضريبة"),
          ("effect", "أثر الصافي")]
DOCS = [*REFERENCE, ("source", "المصدر"), ("codes", "الأكواد"), *BASES,
        ("vat", "ض.ق.م"), *LEDGER]
REVIEW = [*REFERENCE, ("note", "سبب المراجعة"), ("uncoded", "بدون كود"),
          ("expected", "ضريبة المستند"), *LEDGER]
METHOD = (
    "كل شهر مستقل حسب تاريخ القيد المرحّل بالجنيه، من غير أرصدة سابقة أو سداد.\n"
    "المخرجات دائن ناقص مدين، والمدخلات مدين ناقص دائن. المرتجعات بإشارة عكسية في شهرها.\n"
    "الوعاء بعد الخصم من المستند. الصفري والمعفى حسب كود الضريبة. السطور بدون كود خارج الوعاء.\n"
    "كل المستندات بتشمل كمان الصرف الوهمي المؤثر في الحسابات وبيع الأصول والمصروفات وشراء الأصول "
    "بكامل ضريبتها المسجلة. البيانات والمسودات وخصم المنبع خارج الحساب.\n"
    "المراجعة بتقارن الصافي بحركة حسابات الضريبة بالكامل، بما فيها القيود اليدوية خارج الإقرار. "
    "راجع أي اختلاف بين المستند والقيد أو تغيير في ربط حسابات الضريبة قبل الاعتماد."
)


def write_excel(path, result, columns):
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "إقرار الشهر"
    rows = [dict(row, side=SIDES[side]) for side, panel in result["panels"].items() for row in panel]
    fill_sheet(sheet, [("side", "الجانب"), *columns], rows)
    sheet.append([])
    sheet.append(["الشهر", result["month"].strftime("%Y-%m"), SCOPES[result["scope"]]])
    sheet.append(["صافي الشهر بالجنيه", result["net"], result["state"]])
    sheet.append(["صافي حركة الدفتر", result["ledger"]])
    sheet.append(["الدفتر − الإقرار", result["gap"]])
    fill_sheet(book.create_sheet("المستندات"), DOCS, result["docs"])
    if result["review"]:
        tab = book.create_sheet("المراجعة")
        fill_sheet(tab, REVIEW, result["review"])
        tab.column_dimensions["D"].width = 52
    book.save(path)


def write_csv(path, result):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    with open(path, "w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([title for _, title in DOCS])
        for row in result["docs"]:
            writer.writerow([safe(row[key]) for key, _ in DOCS])


class VatReturnScreen(ReportPrintMixin, StockReportBase):
    DATE_FILTERS = True
    TARGET = "vat_return"
    TITLE = "إقرار ضريبة القيمة المضافة"
    ICON = "🧾"
    LIST_TITLE = "إقرار الشهر بالجنيه  •  ضريبة المخرجات − ضريبة المدخلات  •  القيود المرحّلة فقط"
    COLUMNS = [("item", "المصدر"), ("count", "العدد"), *BASES, ("vat", "ض.ق.م")]
    LOCKED_COLUMNS = ("item", "vat")
    MONEY_START = 2
    CARDS = (("count", "مستندات الشهر", NAVY), ("output", "ضريبة المخرجات", GREEN),
             ("input", "ضريبة المدخلات", "#19569A"), ("net", "صافي الشهر", NAVY))
    format_cell = staticmethod(format_cell)

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or VatReturnService(), parent, prefs, today)

    def add_list_filters(self, layout):
        bar = QHBoxLayout()
        self.month_edit = DateEdit(_qdate(self._from))
        self.month_edit.setDisplayFormat("MM/yyyy")
        self.month_edit.setLayoutDirection(Qt.LeftToRight)
        self.month_edit.setKeyboardTracking(False)
        self.month_edit.dateChanged.connect(self.run)
        bar.addWidget(QLabel("الشهر"))
        bar.addWidget(self.month_edit, 1)
        self.previous = QPushButton("السابق")
        self.next_button = QPushButton("التالي")
        for button, step in ((self.previous, -1), (self.next_button, 1)):
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda checked=False, n=step: self.month_edit.setDate(
                self.month_edit.date().addMonths(n)))
            bar.addWidget(button)
        self.scope_combo = QComboBox()
        for key, name in SCOPES.items():
            self.scope_combo.addItem(name, key)
        self.scope_combo.currentIndexChanged.connect(self.run)
        bar.addWidget(QLabel("المصادر"))
        bar.addWidget(self.scope_combo, 3)
        for title, slot in (("طريقة الحساب", self._method), ("إعادة ضبط", self.reset)):
            button = QPushButton(title)
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(slot)
            bar.addWidget(button)
        layout.insertLayout(0, bar)
        layout.insertLayout(1, self._cards_row(self.CARDS))

    def _method(self):
        messages.info(self, "طريقة حساب الإقرار", METHOD)

    def open_lookup(self):
        self.month_edit.setFocus()
        self.month_edit.selectAll()

    def _configure_table(self):
        layout = self.table.parentWidget().layout()
        layout.removeWidget(self.table)
        self.tables = {"output": self.table, "input": DataTable(self.COLUMNS, formatter=format_cell)}
        self.headings = {}
        self.panels = QHBoxLayout()
        for side, table in self.tables.items():
            column = QVBoxLayout()
            label = QLabel()
            color = GREEN if side == "output" else NAVY
            label.setStyleSheet(f"color:{color};font-weight:bold;")
            self.headings[side] = label
            column.addWidget(label)
            column.addWidget(table, 1)
            self.panels.addLayout(column, 1)
            table.verticalHeader().setDefaultSectionSize(32)
            table.cellClicked.connect(lambda i, j, s=side: self._details(s, i))
        layout.insertLayout(layout.indexOf(self.count_label), self.panels, 1)
        self.export_button.setToolTip("إكسل للملخص والمستندات والمراجعة • CSV للمستندات المشمولة")

    def _footer(self):
        layout = self.count_label.parentWidget().layout()
        self.equation = QLabel()
        self.equation.setAlignment(Qt.AlignCenter)
        layout.insertWidget(layout.indexOf(self.count_label), self.equation)
        layout.removeWidget(self.count_label)
        bar = QHBoxLayout()
        bar.addWidget(self.count_label, 1)
        self.review_button = QPushButton()
        self.review_button.setStyleSheet(CHIP_STYLE)
        self.review_button.clicked.connect(self._review)
        bar.addWidget(self.review_button)
        layout.addLayout(bar)

    def reset(self):
        with QSignalBlocker(self.month_edit), QSignalBlocker(self.scope_combo):
            self.month_edit.setDate(_qdate(self._from))
            self.scope_combo.setCurrentIndex(0)
        self.run()

    def filters(self):
        return dict(month=_pydate(self.month_edit.date()), scope=self.scope_combo.currentData())

    def _make_print_request(self):
        service = type(self.service)
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report,
            filters=self.filters(), columns=tuple(self.shown_columns()), render=vat_pdf, options={},
        )

    def refresh_screen(self):
        self.run()

    def run(self):
        if not self.prepare_report_dates():
            self._clear_result()
            return
        if not self.same_viewer():
            self._clear_result()
            return
        if not self._ready:
            return
        try:
            self.result = self.service.report(**self.filters())
            self.refresh_list()
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض الإقرار", exc)

    def _clear_result(self):
        self.result = None
        self.update_extra_buttons()
        for table in self.tables.values():
            table.set_rows([])
        for label in [*self.headings.values(), self.count_label, self.equation]:
            label.clear()
        for label in self.cards.values():
            label.setText("—")
        self.card_titles["net"].setText("صافي الشهر")
        self.card_titles["count"].setText("مستندات الشهر")
        self.review_button.hide()
        self.review_button.setText("")
        self.export_button.setEnabled(False)

    def _allowed(self, export=False):
        if not self.result:
            return False
        if not self.same_viewer():
            self._clear_result()
            return False
        try:
            self.service.require_access(export=export)
        except PermissionDenied:
            self._clear_result()
            return False
        return True

    def refresh_list(self):
        if not self._ready or not self._allowed():
            return
        self.update_extra_buttons()
        r = self.result
        self.export_button.setEnabled(bool(r["count"] or r["review"]) and self.can("export"))
        self.card_titles["count"].setText(f"مستندات {r['month']:%m/%Y}")
        title = "صافي جزئي" if r["scope"] == "trade" else "صافي الشهر"
        self.card_titles["net"].setText(f"{title}  •  {r['state']}")
        for key, label in self.cards.items():
            label.setText(str(r[key]) if key == "count" else ltr(f"{r[key]:,.2f}"))
        for side, table in self.tables.items():
            rows = r["panels"][side]
            codes = sorted({d["accounts"] for d in rows[-1]["records"] if d["accounts"]})
            heading = "ضريبة " + SIDES[side]
            self.headings[side].setText(heading + ("   •   " + codes[0] if len(codes) == 1 else ""))
            self._fill(table, rows, side)
        self._fit_columns()
        color, bg = ("#804500", "#FFF6DD") if r["mismatches"] else (GREEN, "#E7F7EC")
        self.equation.setStyleSheet(f"color:{color};background:{bg};font-weight:bold;padding:7px;")
        equation = ltr(f"{r['output']:,.2f} − {r['input']:,.2f} = {r['net']:,.2f}")
        self.equation.setText(f"{title}   •   {r['month']:%m/%Y}        {equation} ج.م       {r['state']}")
        self.review_button.setVisible(bool(r["review"]))
        review_text = f"مراجعة ({len(r['review'])})"
        if r["gap"]:
            review_text += f"  •  فرق الدفتر {ltr(format(r['gap'], ',.2f'))}"
        self.review_button.setText(review_text)
        self.count_label.setText("اضغط على المصدر أو الصافي لعرض المستندات  •  كل شهر مستقل من غير رصيد سابق"
                                 if r["count"] else "مفيش مستندات ضريبية مطابقة للشهر والمصادر المختارة.")

    def _fill(self, table, rows, side):
        visible = set(self.shown_keys())
        fill_table(table, rows)
        header = table.horizontalHeader()
        color = GREEN if side == "output" else NAVY
        header.setStyleSheet(f"QHeaderView::section {{background:{color};color:white;font-weight:bold;padding:4px;}}")
        header.setMinimumSectionSize(38)
        rates = self.result["rates"]
        for j, (key, title) in enumerate(self.COLUMNS):
            table.setColumnHidden(j, key not in visible)
            if key == "taxable":
                if len(rates) == 1:
                    title += " " + ltr(format(rates[0].normalize(), "f") + "%")
                table.horizontalHeaderItem(j).setText(title)
            for i, row in enumerate(rows):
                cell = table.item(i, j)
                if row["total"]:
                    cell.setBackground(QColor(NAVY))
                    cell.setForeground(QColor("white"))
                elif row["level"] == "subtotal":
                    cell.setBackground(QColor("#E7F7EC" if side == "output" else "#EFF5FC"))
                    cell.setForeground(QColor(color))
                elif isinstance(row[key], Decimal) and row[key] < 0:
                    cell.setForeground(QColor(RED))
                elif not row["count"]:
                    cell.setForeground(QColor("#64748B"))
                font = cell.font()
                font.setBold(key == "vat" or row["level"] != "source")
                font.setUnderline(key == "item" and bool(row["count"]))
                cell.setFont(font)
        header.setSectionResizeMode(QHeaderView.Fixed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._ready and self.result:
            self._fit_columns()

    def _fit_columns(self):
        # نفس عرض العمود في الناحيتين، مع مساحة كافية للرقم كامل حتى مع السالب.
        font = self.table.font()
        font.setBold(True)
        metrics = QFontMetrics(font)
        widths = {}
        for j, (key, _) in enumerate(self.COLUMNS):
            if self.table.isColumnHidden(j):
                continue
            values = [self.table.horizontalHeaderItem(j).text()]
            for table in self.tables.values():
                values.extend(table.item(i, j).text() for i in range(table.rowCount()))
            widths[j] = max(38, max(map(metrics.horizontalAdvance, values)) + 12)
        room = min(t.viewport().width() for t in self.tables.values()) - sum(widths.values())
        extra = max(0, room) // (len(widths) + 1)
        for table in self.tables.values():
            spare = max(0, table.viewport().width() - sum(widths.values()) - extra * len(widths))
            for j, width in widths.items():
                table.setColumnWidth(j, width + extra + (spare if j == 0 else 0))

    def _details(self, side, index):
        if not self._allowed():
            return
        row = self.tables[side].rows[index]
        if row["records"]:
            self._dialog(f"{SIDES[side]}  •  {row['item']}", row["records"], False)

    def _review(self):
        if self._allowed() and self.result["review"]:
            self._dialog("مراجعة حركة الضريبة", self.result["review"], True)

    def _dialog(self, title, records, review):
        r = self.result
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{title}  •  {r['month']:%m/%Y}")
        dialog.resize(min(1250, self.width()), min(560, self.height()))
        layout = QVBoxLayout(dialog)
        if review:
            text = (f"حركة الدفتر {ltr(format(r['ledger'], ',.2f'))}   −   صافي الإقرار "
                    f"{ltr(format(r['net'], ',.2f'))}   =   الفرق {ltr(format(r['gap'], ',.2f'))} ج.م")
        else:
            text = (f"قبل الضريبة {ltr(format(sum(d['base'] for d in records), ',.2f'))}   •   "
                    f"ض.ق.م {ltr(format(sum(d['vat'] for d in records), ',.2f'))}   •   "
                    f"الأثر على الصافي {ltr(format(sum(d['effect'] for d in records), ',.2f'))} ج.م")
        summary = QLabel(text)
        summary.setStyleSheet(f"color:{NAVY};background:#EFF5FC;padding:8px;font-weight:bold;")
        layout.addWidget(summary)
        tabs = QTabWidget()
        check_access = detail_guard(self, tabs, dialog, summary)
        if review:
            tabs.addTab(DetailPage(REVIEW[:6], records, check_access), "أسباب المراجعة")
        else:
            tabs.addTab(DetailPage([*REFERENCE, ("codes", "الأكواد"), *BASES, ("vat", "ض.ق.م")], records, check_access),
                        "المستندات")
        tabs.addTab(DetailPage([*REFERENCE, *LEDGER], records, check_access), "حركة حسابات الضريبة")
        tabs.currentChanged.connect(lambda _index: check_access())
        layout.addWidget(tabs, 1)
        close = QPushButton("إغلاق")
        close.setStyleSheet(CHIP_STYLE)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def export_excel(self):
        owner = self.export_owner()
        if not self._allowed() or not self.can("export"):
            return
        r = self.result
        formats = "Excel (*.xlsx);;CSV (*.csv)" if r["count"] else "Excel (*.xlsx)"
        path, selected = QFileDialog.getSaveFileName(
            self, "تصدير الإقرار", f"{self.TITLE} {r['month']:%Y-%m}", formats)
        if not path or owner != self.export_owner() or self.result is not r or not self._allowed(export=True):
            return
        try:
            if path.lower().endswith(".csv") or (selected.startswith("CSV") and not path.lower().endswith(".xlsx")):
                with self.export_file(path if path.lower().endswith('.csv') else path + '.csv', owner) as staged:
                    write_csv(str(staged), r)
            else:
                with self.export_file(path if path.lower().endswith('.xlsx') else path + '.xlsx', owner) as staged:
                    write_excel(str(staged), r, self.shown_columns())
        except Exception as exc:
            messages.show_error(self, "تعذّر تصدير الإقرار", exc)
            return
        messages.info(self, self.TITLE, "اتصدّرت البيانات حسب الشهر والمصادر المختارة.")
