"""النموذج الأول · جدول الأعمار وفتح الفواتير وراء كل مبلغ."""
import csv
from decimal import Decimal

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

from app.printing.debt_aging import debt_aging_pdf
from app.services.debt_aging_service import BANDS, BASES, PARTIES, DebtAgingService, summarize
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.printable_report import PrintableReport
from app.ui.screens.stock_report_base import NAVY, RED
from app.ui.screens.valuation_report_base import fill_sheet, fill_table


def detail_columns(result):
    paid = "المحصّل" if result["party"] == "customer" else "المسدّد"
    return [("name", "الطرف"), ("invoice_no", "الفاتورة"), ("invoice_date", "الإصدار"),
            ("due_date", "الاستحقاق"), ("age", "العمر بالأيام"), ("band_title", "الشريحة"),
            ("gross", "الإجمالي"), ("returned", "المرتجع"), ("paid", paid), ("value", "المتبقي")]


def total_row(result):
    return dict(result, total=True, item="الإجمالي", name="الإجمالي")


def write_csv(path, result):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    columns = detail_columns(result)
    with open(path, "w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["نوع الطرف", "في تاريخ", "العملة", "العمر من", *[title for _, title in columns]])
        for bill in result["invoices"]:
            writer.writerow([PARTIES[result["party"]], result["as_of"], result["currency"], BASES[result["basis"]],
                             *[safe(bill[k]) for k, _ in columns]])


def write_excel(path, result, columns):
    from openpyxl import Workbook

    book = Workbook()
    book.active.title = "أعمار " + PARTIES[result["party"]]
    details = book.create_sheet("الفواتير")
    for sheet, headers, records in ((book.active, columns, result["rows"]),
                                    (details, detail_columns(result), result["invoices"])):
        fill_sheet(sheet, headers, [*records, total_row(result)])
        for n, (key, _) in enumerate(headers, 1):
            if key in ("count", "age", "invoice_date", "due_date"):
                for row in range(2, sheet.max_row + 1):
                    sheet.cell(row, n).number_format = "0" if key in ("count", "age") else "dd/mm/yyyy"
        sheet.append([])
        sheet.append(["في تاريخ", result["as_of"]])
        sheet.append(["العملة", result["currency"]])
        sheet.append(["العمر من", BASES[result["basis"]]])
        sheet.append(["الشريحة", BANDS.get(result["band"], "الكل")])
        if result["keyword"]:
            sheet.append(["البحث", result["keyword"]])
            sheet.cell(sheet.max_row, 2).data_type = "s"
    details.column_dimensions["A"].width = 36
    book.save(path)


class DebtAgingScreen(PrintableReport):
    DATE_FILTERS = True
    render_pdf = staticmethod(debt_aging_pdf)
    TARGET = "debt_aging"
    TITLE = "أعمار الديون"
    ICON = "⏱"
    LIST_TITLE = "الفواتير الآجلة المرحّلة فقط  •  الدفعات غير الموزّعة والأرصدة الافتتاحية خارج الحساب"
    COLUMNS = [("item", "الطرف"), ("code", "الكود"), ("count", "الفواتير"), *BANDS.items(), ("value", "المتبقي")]
    DEFAULT_COLUMNS = ("item", "count", *BANDS, "value")
    LOCKED_COLUMNS = ("item", "value")
    MONEY_START = 3
    CARDS = (("due", "مستحق حتى تاريخ التقرير", NAVY), ("not_due", "لم يستحق", "#19569A"),
             ("older", "عمر أكتر من ٩٠ يوم", RED), ("value", "إجمالي المتبقي", GREEN))

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or DebtAgingService(), parent, prefs, today)

    def add_list_filters(self, layout):
        filters = QHBoxLayout()
        self.party_combo, self.basis_combo, self.currency_combo = QComboBox(), QComboBox(), QComboBox()
        for combo, items in ((self.party_combo, PARTIES), (self.basis_combo, BASES)):
            for key, title in items.items():
                combo.addItem(title, key)
        self.date_edit = DateEdit(_qdate(self.today))
        self.date_edit.setDisplayFormat("dd/MM/yyyy")
        self.date_edit.setLayoutDirection(Qt.LeftToRight)
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setKeyboardTracking(False)
        self.date_edit.dateChanged.connect(self.run)
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText("اسم أو كود أو رقم فاتورة…")
        self.timer = QTimer(self, interval=260, singleShot=True)
        self.timer.timeout.connect(self.run)
        self.query.textChanged.connect(self._search)
        self.query.returnPressed.connect(self.run)
        for label, widget in (("الطرف", self.party_combo), ("في تاريخ", self.date_edit),
                              ("العمر من", self.basis_combo), ("العملة", self.currency_combo)):
            filters.addWidget(QLabel(label))
            filters.addWidget(widget)
        filters.addWidget(self.query, 1)
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        filters.addWidget(reset)
        layout.insertLayout(0, filters)

        chips = QHBoxLayout()
        chips.addWidget(QLabel("العمر بالأيام"))
        self.group = QButtonGroup(self)
        self.buttons = {}
        for key, title in [(None, "الكل"), *BANDS.items()]:
            button = QPushButton(title)
            button.setCheckable(True)
            button.setStyleSheet(CHIP_STYLE)
            self.group.addButton(button)
            self.buttons[key] = button
            chips.addWidget(button)
        self.buttons[None].setChecked(True)
        self.group.buttonClicked.connect(self.run)
        chips.addStretch()
        layout.insertLayout(1, chips)
        layout.insertLayout(2, self._cards_row(self.CARDS))
        for combo in (self.party_combo, self.basis_combo, self.currency_combo):
            combo.currentIndexChanged.connect(self.run)

    def _configure_table(self):
        self.table.verticalHeader().setDefaultSectionSize(35)
        self.table.cellClicked.connect(self._details)
        self.export_button.setToolTip("إكسل للجدول والفواتير أو CSV للفواتير فقط • كل الصفحات")
        self.check = QLabel()
        self.check.setAlignment(Qt.AlignCenter)
        self.check.setStyleSheet(f"background:#E7F7EC;color:{GREEN};padding:6px;font-weight:bold;")
        layout = self.table.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.table) + 1, self.check)

    def open_lookup(self):
        self.query.setFocus()
        self.query.selectAll()

    def _search(self):
        if self._ready:
            self._clear_result()
            self.timer.start()

    def _clear_result(self):
        super()._clear_result()
        self.check.hide()
        self.check.clear()

    def refresh_screen(self):
        if not self.same_viewer():
            self._clear_result()
            return
        self._ready = False
        try:
            currency = self.currency_combo.currentText()
            codes = self.service.choices()
            self.currency_combo.clear()
            self.currency_combo.addItems(codes)
            self.currency_combo.setCurrentText(currency)
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر تحميل العملات", exc)
            return
        finally:
            self._ready = True
        self.run()

    def reset(self):
        self._ready = False
        for combo in (self.party_combo, self.basis_combo, self.currency_combo):
            combo.setCurrentIndex(0)
        self.date_edit.setDate(_qdate(self.today))
        self.query.clear()
        self.buttons[None].setChecked(True)
        self._ready = True
        self.run()

    def auto_hidden_columns(self):
        return {"future"} if self.basis_combo.currentData() == "invoice_date" else set()

    def filters(self):
        return dict(as_of=_pydate(self.date_edit.date()), party=self.party_combo.currentData(),
                    currency=self.currency_combo.currentText(), basis=self.basis_combo.currentData(),
                    keyword=self.query.text(), band=next(k for k, b in self.buttons.items() if b.isChecked()))

    def run(self):
        if not self.prepare_report_dates():
            self._clear_result()
            return
        if not self._ready:
            return
        self.timer.stop()
        if not self.same_viewer():
            self._clear_result()
            return
        issued = self.basis_combo.currentData() == "invoice_date"
        self.buttons["future"].setHidden(issued)
        if issued and self.buttons["future"].isChecked():
            self.buttons[None].setChecked(True)
        try:
            self.result = self.service.report(**self.filters())
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض أعمار الديون", exc)
            return
        self.page = 1
        self.refresh_list()

    @staticmethod
    def format_cell(key, value, row):
        if value is None:
            return ""
        if key in BANDS and not value:
            return "—"
        if key in ("invoice_date", "due_date", "day"):
            return value.strftime("%d/%m/%Y")
        if key == "age" and value < 0:
            return f"باقي {-value} يوم"
        return ltr(f"{value:,.2f}") if isinstance(value, Decimal) else str(value)

    def _allowed(self):
        if not self.result:
            return False
        if not self.can_view_now():
            self._clear_result()
            return False
        return True

    def refresh_list(self):
        if not self._ready or not self._allowed():
            return
        r = self.result
        count = len(r["rows"])
        pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(pages, max(1, self.page))
        start = (self.page - 1) * PAGE_SIZE
        rows = r["rows"][start:start + PAGE_SIZE]
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self._enable_output(count)
        self._apply_columns()
        self.table.horizontalHeaderItem(0).setText("العميل" if r["party"] == "customer" else "المورد")
        fill_table(self.table, [*rows, total_row(r)] if rows else [])
        for i, row in enumerate(self.table.rows):
            for j, (key, _) in enumerate(self.COLUMNS):
                cell = self.table.item(i, j)
                if row.get("total"):
                    cell.setBackground(QColor(NAVY))
                    cell.setForeground(QColor("white"))
                elif key in BANDS and row[key]:
                    cell.setForeground(QColor(RED if key == "older" else "#19569A"))
        for key, label in self.cards.items():
            label.setText(f"{r[key]:,.2f}")
        self.card_titles["value"].setText("إجمالي المتبقي  •  " + r["currency"])
        self.card_titles["not_due"].setText("لم يستحق" if r["basis"] == "due_date" else "لم يستحق (ضمن الشرائح)")
        paid = "المحصّل" if r["party"] == "customer" else "المسدّد"
        self.check.setText(f"إجمالي الفواتير {r['gross']:,.2f}  −  المرتجع {r['returned']:,.2f}  −  "
                           f"{paid} {r['paid']:,.2f}  =  المتبقي {r['value']:,.2f} {r['currency']}")
        self.check.setVisible(bool(count))
        self.count_label.setText(f"{count} طرف  •  {r['count']} فاتورة  •  صفحة {self.page} من {pages}"
                                 "  •  الإجمالي لكل الصفحات  •  اضغط على المبلغ للتفاصيل"
                                 if count else "مفيش فواتير آجلة مفتوحة مطابقة للفلاتر.")

    def _details(self, index, column):
        if not self._allowed():
            return
        row = self.table.rows[index]
        key = self.COLUMNS[column][0]
        bills = row["invoices"]
        if key in BANDS:
            bills = [bill for bill in bills if bill["band"] == key]
        if not bills:
            return
        r = self.result
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{row['item']}  •  {BANDS.get(key, 'كل الشرائح المطابقة')}  •  {r['currency']}")
        dialog.resize(min(1250, self.width()), min(550, self.height()))
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"في {r['as_of']:%d/%m/%Y}  •  العمر من {BASES[r['basis']]}  •  {len(bills)} فاتورة"))
        table = DataTable(detail_columns(r), formatter=self.format_cell)
        fill_table(table, [*bills, total_row(summarize(bills))])
        table.horizontalHeader().setSectionResizeMode(9, QHeaderView.ResizeToContents)
        layout.addWidget(table, 2)
        if any(b["movements"] for b in bills):
            caption = QLabel()
            movements = DataTable([("title", "الحركة"), ("doc_no", "المستند"), ("day", "التاريخ"),
                                   ("amount", "المبلغ المخصوم")], formatter=self.format_cell)
            layout.addWidget(caption)
            layout.addWidget(movements, 1)

            def show_movements():
                bill = table.current_row_data()
                selected = bill and not bill.get("total")
                caption.setVisible(bool(selected))
                movements.setVisible(bool(selected and bill["movements"]))
                if selected:
                    hint = "الحركات المربوطة" if bill["movements"] else "مفيش حركات مربوطة"
                    caption.setText(f"{hint}  •  {bill['invoice_no']}  •  اختار فاتورة من الجدول")
                    fill_table(movements, bill["movements"])

            table.itemSelectionChanged.connect(show_movements)
            table.select_index(0)
        close = QPushButton("إغلاق")
        close.setStyleSheet(CHIP_STYLE)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def export_excel(self):
        owner = self.export_owner()
        if not self._allowed() or not self.can("export") or not self.result["rows"]:
            return
        result = self.result
        name = f"{self.TITLE} {PARTIES[result['party']]} {result['currency']} {result['as_of']}"
        path, selected = QFileDialog.getSaveFileName(self, "تصدير أعمار الديون", name, "Excel (*.xlsx);;CSV (*.csv)")
        if not path or owner != self.export_owner() or not self.can("export") or self.result is not result or not self._allowed():
            return
        try:
            self.service.require_access(export=True)
            if path.lower().endswith(".csv") or (selected.startswith("CSV") and not path.lower().endswith(".xlsx")):
                with self.export_file(path if path.lower().endswith('.csv') else path + '.csv', owner) as staged:
                    write_csv(str(staged), result)
            else:
                with self.export_file(path if path.lower().endswith('.xlsx') else path + '.xlsx', owner) as staged:
                    write_excel(str(staged), result, self.shown_columns())
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "أعمار الديون", "اتصدّرت كل الصفحات حسب الفلاتر.")
