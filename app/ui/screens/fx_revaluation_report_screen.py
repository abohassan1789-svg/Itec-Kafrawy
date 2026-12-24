"""كشف إعادة تقييم العملات على نفس قالب تقييم المخزون."""
from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
    QTabWidget, QVBoxLayout,
)

from app.printing.fx_revaluation_report import fx_revaluation_pdf
from app.printing.statement_job import StatementRequest
from app.services.depreciation_service import month_name
from app.ui.screens.trade_report_print import ReportPrintMixin
from app.services.fx_revaluation_report_service import FxRevaluationReportService
from app.services.fx_revaluation_service import DOC_TYPE, KIND_LABELS
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.dialogs.lookup_dialog import LookupDialog
from app.ui.screens.account_statement_screen import CHIP_STYLE, ltr
from app.ui.screens.stock_report_base import NAVY, RED
from app.ui.screens.valuation_report_base import ValuationReportBase, fill_sheet, fill_table

SUMMARY = [("currency", "العملة"), ("gain", "أرباح"), ("loss", "خسائر"), ("value", "الصافي بالجنيه")]
CHECKS = [("expected", "الأرباح + الخسائر"), ("closing", "إجمالي مدين التقييم"), ("reverse", "إجمالي مدين العكسي")]
ENTRY = [("account", "الحساب"), ("party_name", "الطرف"), ("description", "البيان"),
         ("debit", "مدين"), ("credit", "دائن")]


def total_row(r):
    return dict(total=True, item="إجمالي الأرصدة بالجنيه", book_amount=r["book_amount"],
                new_amount=r["new_amount"], value=r["value"])


def summary_rows(r):
    return [*r["summary"], dict(total=True, currency="الإجمالي", gain=r["gain"], loss=r["loss"], value=r["value"])]


def entry_rows(entry):
    return [*entry["lines"], dict(total=True, account="الإجمالي", debit=entry["debit"], credit=entry["credit"])]


def entry_title(entry):
    return "قيد التقييم" if entry["source_type"] == DOC_TYPE else "القيد العكسي"


def match_state(r):
    if not r["matched"]:
        return "فيه فرق"
    return "متطابق" if r["expected"] else "من غير فروق أو قيود"


def write_excel(path, result, columns):
    from openpyxl import Workbook

    book = Workbook()
    run = result["run"]
    book.active.title = f"تقييم العملات {run['period']:%m-%Y}"
    fill_sheet(book.active, columns, [*result["rows"], total_row(result)])
    summary = book.create_sheet("ملخص العملات")
    fill_sheet(summary, SUMMARY, summary_rows(result))
    summary.append([])
    summary.append(["مستند التقييم", run["doc_no"]])
    summary.append(["تاريخ التقييم", run["entry_date"]])
    summary.column_dimensions["A"].width = 32
    if result["filtered"]:
        summary.append(["النتائج حسب الفلاتر فقط"])
    else:
        summary.append(["مطابقة القيدين", match_state(result)])
        for key, text in CHECKS:
            summary.append([text, result[key]])
            summary.cell(summary.max_row, 2).number_format = "#,##0.00"
        for entry in result["entries"]:
            sheet = book.create_sheet(entry_title(entry))
            fill_sheet(sheet, ENTRY, entry_rows(entry))
            sheet.append([entry["source_no"], entry["entry_date"]])
    book.save(path)


class FxRevaluationReportScreen(ReportPrintMixin, ValuationReportBase):
    TARGET = "fx_revaluation_report"
    TITLE = "كشف إعادة تقييم العملات"
    ICON = "💱"
    LIST_TITLE = "التقييمات المرحّلة فقط · الرصيد الدائن بالسالب · المبالغ والفروق بالجنيه"
    SINGLE_WAREHOUSE = True  # نفس ترتيب مجموعتي الفلاتر في تقييم المخزون عند تصغير الشاشة
    SUMMARY = SUMMARY
    CHECKS = CHECKS
    DETAIL_HINT = "اضغط على الحساب لمراجعة الرصيد والسعر والقيدين."
    FOOT_HINT = "اضغط على الحساب للتفاصيل"
    ALL_TEXT = "النتائج مفلترة · اعرض تقييم الشهر كله لمطابقة القيدين"
    CARDS = (("count", "عدد الأرصدة", NAVY), ("gain", "أرباح غير محققة", NAVY),
             ("loss", "خسائر غير محققة", NAVY), ("value", "صافي فرق التقييم بالجنيه", GREEN))
    COLUMNS = [("item", "الحساب / الطرف"), ("account_code", "كود الحساب"), ("kind_label", "النوع"),
               ("currency", "العملة"), ("balance_fc", "الرصيد بالعملة"), ("book_amount", "الدفتري بالجنيه"),
               ("rate", "سعر الإقفال"), ("source", "مصدر السعر"), ("rate_date", "تاريخ السعر"),
               ("new_amount", "بعد التقييم"), ("value", "الفرق بالجنيه")]
    DEFAULT_COLUMNS = ("item", "kind_label", "currency", "balance_fc", "book_amount", "rate", "new_amount", "value")
    MONEY_START = 4
    LOCKED_COLUMNS = ("item", "currency", "value")

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or FxRevaluationReportService(), parent, prefs, today)

    def add_list_filters(self, layout):
        self.balance_filters = QHBoxLayout()
        left, right = QHBoxLayout(), QHBoxLayout()
        self.balance_filters.addLayout(right, 5)
        self.balance_filters.addLayout(left, 7)
        layout.insertLayout(0, self.balance_filters)
        self.month_combo = QComboBox()
        self.month_combo.setMinimumWidth(275)
        self.month_combo.currentIndexChanged.connect(self._change_month)
        right.addWidget(QLabel("التقييم"))
        right.addWidget(self.month_combo, 3)
        self.currency_combo = QComboBox()
        self.currency_combo.addItem("كل العملات", None)
        self.currency_combo.currentIndexChanged.connect(self.run)
        right.addWidget(QLabel("العملة"))
        right.addWidget(self.currency_combo, 2)
        self.item_edit = QLineEdit()
        self.item_edit.setPlaceholderText("كود الحساب أو اسم الطرف…")
        self.item_edit.setClearButtonEnabled(True)
        self.timer = QTimer(self, interval=240, singleShot=True)
        self.timer.timeout.connect(self.run)
        self.item_edit.textChanged.connect(self._search)
        self.item_edit.returnPressed.connect(self.run)
        self.item_find = QPushButton("🔍")
        self.item_find.setFixedSize(38, 34)
        self.item_find.setAccessibleName("بحث الحسابات والأطراف")
        self.item_find.setToolTip("بحث الحسابات والأطراف (F1)")
        self.item_find.setStyleSheet(f"background:{GREEN};color:white;border-radius:6px;")
        self.item_find.clicked.connect(self.open_lookup)
        left.addWidget(QLabel("الحساب"))
        left.addWidget(self.item_edit, 3)
        left.addWidget(self.item_find)
        self.kind_combo = QComboBox()
        self.kind_combo.addItem("كل الأنواع", None)
        for code, text in KIND_LABELS.items():
            self.kind_combo.addItem(text, code)
        self.kind_combo.currentIndexChanged.connect(self.run)
        left.addWidget(QLabel("النوع"))
        left.addWidget(self.kind_combo, 2)
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        left.addWidget(reset)
        layout.insertLayout(1, self._cards_row(self.CARDS))

    def _configure_table(self):
        super()._configure_table()
        self.entries_button = QPushButton("عرض القيدين")
        self.entries_button.setStyleSheet(CHIP_STYLE)
        self.entries_button.clicked.connect(self._entries)
        self.entries_button.setEnabled(False)
        self.match_title.parentWidget().layout().addWidget(self.entries_button)

    def refresh_screen(self):
        if not self.same_viewer():
            self._clear_result()
            return
        current = self.month_combo.currentData()
        self.timer.stop()
        self._clear_result()
        with QSignalBlocker(self.month_combo):
            self.month_combo.clear()
            try:
                runs = self.service.choices()
            except Exception as exc:
                messages.show_error(self, "تعذّر تحميل التقييمات", exc)
                return
            for run in runs:
                self.month_combo.addItem(f"{month_name(run['period'])}  ·  {ltr(run['doc_no'])}", run["id"])
            self.month_combo.setCurrentIndex(max(0, self.month_combo.findData(current)))
        if current != self.month_combo.currentData():
            self._change_month()
        else:
            self.run()

    def _search(self):
        self._clear_result()
        self.timer.start()

    def _clear_result(self):
        super()._clear_result()
        self.entries_button.setEnabled(False)

    def _change_month(self):
        with QSignalBlocker(self.currency_combo):
            self.currency_combo.clear()
            self.currency_combo.addItem("كل العملات", None)
        self._all()

    def _all(self):
        with QSignalBlocker(self.currency_combo), QSignalBlocker(self.kind_combo), QSignalBlocker(self.item_edit):
            self.currency_combo.setCurrentIndex(0)
            self.kind_combo.setCurrentIndex(0)
            self.item_edit.clear()
        self.run()

    def reset(self):
        with QSignalBlocker(self.month_combo):
            self.month_combo.setCurrentIndex(0)
        self._change_month()

    def filters(self):
        return dict(run_id=self.month_combo.currentData(), currency=self.currency_combo.currentData(),
                    kind=self.kind_combo.currentData(), keyword=self.item_edit.text())

    def run(self):
        if not self._ready:
            return
        self.timer.stop()
        if not self.same_viewer():
            self._clear_result()
            return
        scope = self.filters()
        if scope["run_id"] is None:
            self._clear_result()
            self.count_label.setText("مفيش تقييمات مرحّلة. اضغط تحديث بعد ترحيل أول شهر.")
            return
        try:
            self.result = self.service.report(**scope)
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض كشف إعادة تقييم العملات", exc)
            return
        with QSignalBlocker(self.currency_combo):
            self.currency_combo.clear()
            self.currency_combo.addItem("كل العملات", None)
            for code in self.result["currencies"]:
                self.currency_combo.addItem(code, code)
            self.currency_combo.setCurrentIndex(max(0, self.currency_combo.findData(scope["currency"])))
        self.page = 1
        self.refresh_list()

    def open_lookup(self):
        if self.timer.isActive():
            self.run()
        if not self.result or not self._allowed():
            return
        choices = [dict(r, id=i) for i, r in enumerate(self.result["choices"])]
        dialog = LookupDialog("الحسابات والأطراف", self.COLUMNS[:4], choices, parent=self)
        dialog.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        if dialog.exec() and dialog.selected_id is not None:
            line = choices[dialog.selected_id]
            with QSignalBlocker(self.item_edit), QSignalBlocker(self.currency_combo), QSignalBlocker(self.kind_combo):
                self.item_edit.setText(line["lookup"])
                self.kind_combo.setCurrentIndex(self.kind_combo.findData(line["kind"]))
                self.currency_combo.setCurrentIndex(self.currency_combo.findData(line["currency"]))
            self.run()
        dialog.deleteLater()

    @staticmethod
    def format_cell(key, value, row):
        if value is None:
            return ""
        if key == "rate":
            return ltr(f"{value:,.6f}" if value != round(value, 4) else f"{value:,.4f}")
        if key == "rate_date":
            return value.strftime("%d/%m/%Y")
        if key in ("gain", "loss", "value", "balance_fc", "book_amount", "new_amount", "debit", "credit"):
            return ltr(f"{value:,.2f}")
        return str(value)

    def refresh_list(self):
        self._render(PAGE_SIZE, total_row)
        self.update_extra_buttons()

    def _make_print_request(self):
        service = type(self.service)
        filters = self.filters()
        scope = [self.currency_combo.currentText(), self.kind_combo.currentText()]
        if filters["keyword"].strip():
            scope.append("بحث: " + filters["keyword"].strip())
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.print_report,
            filters=dict(filters, version=self.result["run"]["row_version"]),
            columns=tuple(self.shown_columns()), render=fx_revaluation_pdf,
            options=dict(scope="  •  ".join(scope)),
        )

    def _reconcile(self, r):
        color = RED if r["value"] < 0 else GREEN
        self.cards["value"].setStyleSheet(f"color:{color};font-size:17px;font-weight:bold;")
        self._show_match(not r["filtered"])
        self.entries_button.setEnabled(bool(r["entries"]))
        if r["filtered"]:
            return
        fill_table(self.breakdown, summary_rows(r))
        self.breakdown.setFixedHeight(42 + 28 * min(4, self.breakdown.rowCount()))
        self.match_title.setText(f"مطابقة القيدين  •  {r['run']['entry_date']:%d/%m/%Y}  •  {match_state(r)}")
        for key, label in self.amounts.items():
            color = NAVY if key == "expected" else GREEN if r["matched"] else RED
            label.setStyleSheet(f"color:{color};font-weight:bold;")
            label.setText(ltr(f"{r[key]:,.2f}"))

    def _entries(self):
        if not self.result or not self._allowed():
            return
        self._show_details(None)

    def _details(self, index, column):
        if column or not self.result or not self._allowed() or not 0 <= index < len(self.table.rows):
            return
        row = self.table.rows[index]
        if not row.get("total"):
            self._show_details(row)

    def _show_details(self, row):
        result = self.result
        try:
            self.service.check_current(result)
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض تفاصيل التقييم", exc)
            return
        run = result["run"]
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{run['doc_no']}  •  {row['item'] if row else self.TITLE}")
        available = self.screen().availableGeometry()
        dialog.resize(min(1060, self.width()-32, available.width()-40),
                      min(580, self.height()-64, available.height()-80))
        layout = QVBoxLayout(dialog)
        if row:
            source = row["source"]
            if row["rate_date"]:
                source += f"  {row['rate_date']:%d/%m/%Y}"
            title = QLabel(f"{row['account_code']} — {row['account_name']}    •    {row['item']}    •    {source}")
            title.setTextFormat(Qt.PlainText)
            title.setWordWrap(True)
            title.setStyleSheet(f"background:{NAVY};color:white;font-weight:bold;padding:8px;")
            layout.addWidget(title)
            columns = [c for c in self.COLUMNS if c[0] in ("currency", "balance_fc", "book_amount", "rate",
                                                           "new_amount", "value")]
            detail = DataTable(columns, formatter=self.format_cell)
            fill_table(detail, [row])
            detail.setFixedHeight(83)
            layout.addWidget(detail)
        if result["entries"]:
            layout.addWidget(QLabel("القيدين لكل أرصدة الشهر بالجنيه. السعر في بيان القيد مقرب لـ٤ منازل، "
                                    "والكشف بيعرض السعر المحفوظ كامل.", wordWrap=True))
            tabs = QTabWidget()
            layout.addWidget(tabs, 1)
            for entry in result["entries"]:
                table = DataTable(ENTRY, formatter=self.format_cell)
                fill_table(table, entry_rows(entry))
                header = table.horizontalHeader()
                header.setSectionResizeMode(2, QHeaderView.Stretch)
                header.setSectionResizeMode(1, QHeaderView.Interactive)
                header.resizeSection(1, 170)
                tabs.addTab(table, f"{entry_title(entry)}  •  {entry['source_no']}  •  {entry['entry_date']:%d/%m/%Y}")
        else:
            layout.addWidget(QLabel("مفيش فروق تقييم، فمفيش قيود للشهر ده." if result["matched"]
                                    else "القيدين مش موجودين. راجع مطابقة الشهر."), 1)
        close = QPushButton("إغلاق")
        close.setStyleSheet(CHIP_STYLE)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def export_excel(self):
        owner = self.export_owner()
        if not self.result or not self._allowed() or not self.can("export") or not self.result["rows"]:
            return
        result = self.result
        name = f"{self.TITLE} {result['run']['period']:%m-%Y}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", name, "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export") or self.result is not result or not self._allowed():
            return
        try:
            self.service.check_current(result, export=True)
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر التحقق من التقييم", exc)
            return
        try:
            with self.export_file(path, owner) as staged:
                write_excel(str(staged), result, self.shown_columns())
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّرت كل الصفحات والملخص حسب الفلاتر." if result["filtered"] else
                      "اتصدّرت كل الصفحات وملخص العملات والقيود المتاحة.")
