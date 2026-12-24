"""تكلفة وربحية أمر التوريد · النموذج الأول، مع سطور القيود وراء كل مبلغ."""
import csv
from decimal import Decimal

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QVBoxLayout,
)

from app.printing.project_profitability import profitability_pdf
from app.printing.statement_job import StatementRequest
from app.services.project_profitability_service import (
    BUCKETS, NO_ENGINEER, OUTCOMES, SORTS, ProjectProfitabilityService, details,
)
from app.services.errors import BusinessError
from app.services.project_service import STATUS_NAMES
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit
from app.ui.common.party_edit import PartyEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockReportBase
from app.ui.screens.trade_report_print import ReportPrintMixin
from app.ui.screens.valuation_report_base import fill_sheet, fill_table

ALL_CUSTOMERS, NO_CUSTOMER = -1, 0
ALL_ENGINEERS = -1
NO_ENGINEER_TEXT = "بدون مهندس مبيعات"
AMOUNTS = {**BUCKETS, "cost": "إجمالي التكلفة", "profit": "ربح الفترة", "margin": "الهامش"}
LINES = [("code", "أمر التوريد"), ("entry_no", "القيد"), ("entry_date", "التاريخ"),
         ("source_no", "المستند"), ("category", "البند"), ("account", "الحساب"),
         ("description", "البيان"), ("debit", "مدين"), ("credit", "دائن"), ("effect", "أثر الربح")]


def total_row(result):
    return dict(item="الإجمالي", total=True, **{key: result[key] for key in AMOUNTS})


def line_rows(lines):
    return [*lines, dict(total=True, code="الإجمالي",
                         **{k: sum(l[k] for l in lines) for k in ("debit", "credit", "effect")})]


def write_excel(path, result, columns):
    from openpyxl import Workbook

    book = Workbook()
    summary = book.active
    summary.title = "ربحية الأوامر"
    fill_sheet(summary, columns, [*result["rows"], total_row(result)])
    if ("margin", AMOUNTS["margin"]) in columns:
        col = columns.index(("margin", AMOUNTS["margin"])) + 1
        for row in range(2, summary.max_row + 1):
            summary.cell(row, col).number_format = "0.00%"
    journal = book.create_sheet("سطور القيود")
    fill_sheet(journal, LINES, line_rows(result["lines"]))
    for sheet in (summary, journal):
        sheet.append([])
        sheet.append(["من", result["date_from"]])
        sheet.append(["لحد", result["date_to"]])
        sheet.append(["بالجنيه المصري", "القيود المرحّلة بدون الإقفال"])
        sheet.append(["الحالة", STATUS_NAMES.get(result["status"], "الكل")])
        sheet.append(["النتيجة", OUTCOMES.get(result["outcome"], "الكل")])
        if result["customer_id"] is not None:
            sheet.append(["العميل", result["rows"][0]["customer"]])
            sheet.cell(sheet.max_row, 2).data_type = "s"
        if result["engineer"] is not None:
            sheet.append(["مهندس المبيعات", result["engineer_name"] or NO_ENGINEER_TEXT])
            sheet.cell(sheet.max_row, 2).data_type = "s"
        if result["keyword"]:
            sheet.append(["البحث", result["keyword"]])
            sheet.cell(sheet.max_row, 2).data_type = "s"
    book.save(path)


def write_csv(path, result, columns):
    def safe(key, value):
        if key == "margin":
            return f"{value:.2%}" if value is not None else ""
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    with open(path, "w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["من", "لحد", *[title for _, title in columns]])
        for row in result["rows"]:
            writer.writerow([result["date_from"], result["date_to"], *[safe(k, row[k]) for k, _ in columns]])


class ProjectProfitabilityScreen(ReportPrintMixin, StockReportBase):
    DATE_FILTERS = True
    TARGET = "project_profitability"
    TITLE = "تكلفة وربحية أمر التوريد"
    ICON = "📈"
    LIST_TITLE = "ربحية الأوامر بالجنيه  •  سطور قائمة الدخل المرحّلة حسب تاريخ القيد، بدون الإقفال"
    COLUMNS = [("item", "أمر التوريد"), ("customer", "العميل"), ("state", "الحالة"), *AMOUNTS.items()]
    LOCKED_COLUMNS = ("item", "profit")
    NEW_COLUMNS = ("commission",)
    MONEY_START = 3
    CARDS = (("revenue", "صافي الإيراد", NAVY), ("cost", "إجمالي التكلفة", "#19569A"),
             ("profit", "ربح الفترة", GREEN), ("margin", "هامش الربح", GREEN))

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or ProjectProfitabilityService(), parent, prefs, today)

    def _make_print_request(self):
        if self.customer_edit.currentData() is None:
            raise BusinessError("راجع اختيار العميل قبل الطباعة. اختار عميل من البحث أو اختار الكل.")
        if self.engineer_edit.currentData() is None:
            raise BusinessError("راجع اختيار مهندس المبيعات قبل الطباعة. اختار اسم من البحث أو اختار الكل.")
        service = type(self.service)
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report,
            filters=self.filters(), columns=tuple(self.shown_columns()), render=profitability_pdf,
            options=dict(customer=self.customer_edit.text(), sort=self.sort_combo.currentText(),
                         cards=self.CARDS),
        )

    def add_list_filters(self, layout):
        dates = QHBoxLayout()
        self.from_edit = DateEdit(_qdate(self.today.replace(month=1, day=1)))
        self.to_edit = DateEdit(_qdate(self.today))
        for label, edit in (("من", self.from_edit), ("لحد", self.to_edit)):
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setKeyboardTracking(False)
            edit.dateChanged.connect(self.run)
            dates.addWidget(QLabel(label))
            dates.addWidget(edit, 1)
        for text, period in (("الشهر الحالي", "month"), ("الربع الحالي", "quarter"), ("من أول السنة", "year")):
            button = QPushButton(text)
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda checked=False, p=period: self._set_period(p))
            dates.addWidget(button)
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        dates.addWidget(reset)
        layout.insertLayout(0, dates)

        filters = QHBoxLayout()
        self.customer_edit = PartyEdit("اكتب كود العميل أو اسمه…", self.service.customers,
                                       extras=[(ALL_CUSTOMERS, "كل العملاء"), (NO_CUSTOMER, "بدون عميل")],
                                       include_inactive=True)
        self.customer_edit.setAccessibleName("العميل")
        self.customer_edit.value_changed.connect(self._on_choice)
        self.engineer_edit = PartyEdit("اكتب اسم مهندس المبيعات…", self.service.engineers, "مهندسين المبيعات",
                                       columns=[("orders", "عدد الأوامر"), ("name", "مهندس المبيعات")],
                                       extras=[(ALL_ENGINEERS, "كل المهندسين"), (NO_ENGINEER, NO_ENGINEER_TEXT)],
                                       include_inactive=True, label=lambda r: r["name"])
        self.engineer_edit.setAccessibleName("مهندس المبيعات")
        self.engineer_edit.value_changed.connect(self._on_choice)
        self.engineer_find = self.engineer_edit.search_button()
        self.status_combo, self.outcome_combo, self.sort_combo = QComboBox(), QComboBox(), QComboBox()
        self.status_combo.addItem("كل الحالات", None)
        self.outcome_combo.addItem("كل النتائج", None)
        for combo, options in ((self.status_combo, STATUS_NAMES), (self.outcome_combo, OUTCOMES),
                               (self.sort_combo, SORTS)):
            for code, label in options.items():
                combo.addItem(label, code)
        self.query = QLineEdit()
        self.query.setPlaceholderText("رقم الأمر أو اسمه أو العميل…")
        self.query.setClearButtonEnabled(True)
        self.timer = QTimer(self, interval=260, singleShot=True)
        self.timer.timeout.connect(self.run)
        self.query.textChanged.connect(self._search)
        self.query.returnPressed.connect(self.run)
        filters.addWidget(self.query, 3)
        filters.addWidget(self.customer_edit, 2)
        filters.addWidget(self.customer_edit.search_button())
        filters.addWidget(self.engineer_edit, 2)
        filters.addWidget(self.engineer_find)
        for combo, label in ((self.status_combo, "الحالة"), (self.outcome_combo, "النتيجة"),
                             (self.sort_combo, "الترتيب")):
            combo.setAccessibleName(label)
            combo.currentIndexChanged.connect(self.run)
            filters.addWidget(combo)
        layout.insertLayout(1, filters)
        layout.insertLayout(2, self._cards_row(self.CARDS))

    def _configure_table(self):
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.cellClicked.connect(self._details)
        self.export_button.setToolTip("إكسل للملخص والقيود أو CSV للملخص • كل الصفحات")
        self.check = QLabel()
        self.check.setAlignment(Qt.AlignCenter)
        self.check.setStyleSheet(f"background:#E7F7EC;color:{GREEN};padding:6px;font-weight:bold;")
        layout = self.table.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.table) + 1, self.check)
        self.card_titles["margin"].setToolTip("إجمالي الربح ÷ صافي الإيراد الموجب، وإلا يظهر —")
        self.table.setToolTip("اضغط على المبلغ لعرض سطور القيود المؤثرة فيه")
        for key, tip in (("buy", "خدمات الشراء بعد المرتجعات، من غير بضاعة المخزون"),
                         ("shared", "نصيب الأمر فقط من المصروف الموزّع على أوامر متعددة"),
                         ("commission", "نسبة المهندس المرحّلة على الأمر، وأي قيد على حساب «عمولات بيع»، حسب تاريخ القيد")):
            self.table.horizontalHeaderItem(self.column_keys().index(key)).setToolTip(tip)

    def column_note(self, key):
        if key in ("customer", "state"):
            return "  (تحت اسم الأمر)"
        return super().column_note(key)

    def open_lookup(self):
        self.query.setFocus()
        self.query.selectAll()

    def _clear_result(self):
        super()._clear_result()
        self.check.clear()
        self.check.hide()
        self.export_button.setEnabled(False)

    def _search(self):
        if self._ready:
            self._clear_result()
            self.timer.start()

    def _on_choice(self, value):
        if value is not None:
            self.run()

    def refresh_screen(self):
        if not self.same_viewer():
            self._clear_result()
            return
        self.customer_edit.reload()
        self.engineer_edit.reload()
        self.run()

    def reset(self):
        self._ready = False
        self.query.clear()
        self.customer_edit.set_party(ALL_CUSTOMERS)
        self.engineer_edit.set_party(ALL_ENGINEERS)
        for combo in (self.status_combo, self.outcome_combo, self.sort_combo):
            combo.setCurrentIndex(0)
        self._ready = True
        self._set_period("year")

    def filters(self):
        customer, engineer = self.customer_edit.currentData(), self.engineer_edit.currentData()
        return dict(date_from=_pydate(self.from_edit.date()), date_to=_pydate(self.to_edit.date()),
                    customer_id=None if customer == ALL_CUSTOMERS else customer, status=self.status_combo.currentData(),
                    engineer=None if engineer == ALL_ENGINEERS else engineer, keyword=self.query.text(), outcome=self.outcome_combo.currentData(),
                    sort=self.sort_combo.currentData())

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
        scope = self.filters()
        if scope["date_from"] > scope["date_to"]:
            self._clear_result()
            self.count_label.setText("تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.")
            return
        try:
            self.result = self.service.report(**scope)
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض ربحية الأوامر", exc)
            return
        self.page = 1
        self.refresh_list()

    @staticmethod
    def format_cell(key, value, row):
        if key == "margin":
            return ltr(f"{value:.2%}") if value is not None else "—"
        if value is None:
            return ""
        if key == "entry_date":
            return value.strftime("%d/%m/%Y")
        if key in BUCKETS and not value and not details(row, key):
            return "—"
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
        self.export_button.setEnabled(bool(count) and self.can("export"))
        self.update_extra_buttons()
        self._apply_columns()
        # العميل والحالة في سطر تاني زي النموذج، وبيفضلوا عمودين مستقلين في التصدير.
        for col in (1, 2):
            self.table.setColumnHidden(col, True)
        fill_table(self.table, [*rows, dict(total_row(r), lines=r["lines"])] if rows else [])
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(68)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for i, row in enumerate(self.table.rows):
            self.table.setRowHeight(i, 32 if row.get("total") else 42)
            if not row.get("total"):
                subtitle = "  •  ".join(row[k] for k in ("customer", "state") if k in self.visible_keys)
                item = self.table.item(i, 0)
                item.setText(row["item"] + ("\n" + subtitle if subtitle else ""))
                item.setToolTip(item.text())
                font = item.font()
                font.setUnderline(False)
                item.setFont(font)
                item.setForeground(QColor("#19569A"))
            for j, (key, _) in enumerate(self.COLUMNS):
                cell = self.table.item(i, j)
                if row.get("total"):
                    cell.setBackground(QColor(NAVY))
                    cell.setForeground(QColor("white"))
                elif key in ("profit", "margin") and row[key] is not None:
                    loss = row[key] < 0
                    cell.setBackground(QColor("#FFF0F1" if loss else "#E7F7EC"))
                    cell.setForeground(QColor(RED if loss else GREEN))
                elif key in AMOUNTS:
                    cell.setForeground(QColor("#19569A"))
        for key, label in self.cards.items():
            label.setText(self.format_cell(key, r[key], r))
            if key in ("profit", "margin"):
                color = RED if r["profit"] < 0 else GREEN
                label.setStyleSheet(f"color:{color};font-size:17px;font-weight:bold;")
        counts = r["counts"]
        self.check.setVisible(bool(count))
        self.check.setText(f"رابح {counts[1]}   •   خاسر {counts[-1]}   •   تعادل {counts[0]}      |      "
                           f"صافي الإيراد {r['revenue']:,.2f} − التكلفة {r['cost']:,.2f} = الربح "
                           f"{ltr(format(r['profit'], ',.2f'))} ج.م")
        self.count_label.setText(f"{count} أمر  •  صفحة {self.page} من {pages}  •  الإجماليات لكل الصفحات"
                                 "  •  اضغط على المبلغ لمراجعة القيود" if count else "مفيش أوامر عليها حركة مطابقة.")

    def _details(self, index, column):
        if not self._allowed():
            return
        row = self.table.rows[index]
        key = self.COLUMNS[column][0]
        lines = details(row, key)
        if not lines:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{row['item']}  •  {AMOUNTS.get(key, 'كل البنود')}")
        dialog.resize(min(1320, self.width()), min(560, self.height()))
        layout = QVBoxLayout(dialog)
        r = self.result
        layout.addWidget(QLabel(f"من {r['date_from']:%d/%m/%Y} لحد {r['date_to']:%d/%m/%Y}  •  "
                                "سطور المبلغ المختار فقط  •  أثر الربح بالجنيه = دائن − مدين"))
        table = DataTable(LINES, formatter=self.format_cell)
        records = line_rows(lines)
        fill_table(table, records)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.Stretch)
        header.setMinimumSectionSize(85)
        for i, record in enumerate(records):
            table.item(i, len(LINES)-1).setForeground(QColor(RED if record["effect"] < 0 else GREEN))
        layout.addWidget(table)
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
        r = self.result
        name = f"{self.TITLE} {r['date_from']} - {r['date_to']}"
        path, selected = QFileDialog.getSaveFileName(self, "تصدير ربحية الأوامر", name,
                                                    "Excel (*.xlsx);;CSV (*.csv)")
        if not path or owner != self.export_owner() or not self.can("export") or self.result is not r or not self._allowed():
            return
        try:
            self.service.require_access(export=True)
            as_csv = path.lower().endswith(".csv") or (selected.startswith("CSV") and not path.lower().endswith(".xlsx"))
            ext = ".csv" if as_csv else ".xlsx"
            writer = write_csv if as_csv else write_excel
            with self.export_file(path if path.lower().endswith(ext) else path + ext, owner) as staged:
                writer(str(staged), r, self.shown_columns())
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "ربحية الأوامر", "اتصدّرت كل الصفحات حسب الفلاتر.")
