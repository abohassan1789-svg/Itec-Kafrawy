"""تقرير حركة التحويلات · النموذج الأول «تفاصيل الحركة»."""
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QVBoxLayout,
)

from app.printing.stock_transfer_report import stock_transfer_report_pdf
from app.services.stock_transfer_report_service import ROUTES, StockTransferReportService
from app.ui.common import messages
from app.ui.common.base_screen import export_rows_to_excel
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate
from app.ui.screens.stock_report_base import NAVY, StockPrintMixin, StockReportBase, qty

PAGE_SIZE = 100


def format_line(key, value, row):
    if value is None:
        return ""
    if key == "transfer_date":
        return value.strftime("%d/%m/%Y")
    if key in ("base_qty", "qty", "factor"):
        return qty(value)
    return str(value)


def fill_table(table, rows):
    table.set_rows(rows)
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setMinimumSectionSize(70)
    header.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:6px;}}")
    table.verticalHeader().setDefaultSectionSize(35)
    for c, (key, _) in enumerate(table.columns):
        header.setSectionResizeMode(c, QHeaderView.Stretch if key == "item" else QHeaderView.ResizeToContents)
        for i, row in enumerate(rows):
            cell = table.item(i, c)
            if row.get("total") or key in ("base_qty", "transfer_no"):
                font = cell.font()
                font.setBold(True)
                font.setUnderline(key == "transfer_no" and not row.get("total"))
                cell.setFont(font)
                cell.setForeground(QColor(NAVY if key == "transfer_no" else GREEN))
            if row.get("total") or key == "base_qty":
                cell.setBackground(QColor("#E7F7EC"))
            if key == "item":
                cell.setToolTip(cell.text())


class StockTransferReportScreen(StockPrintMixin, StockReportBase):
    DATE_FILTERS = True
    TARGET = "stock_transfer_report"
    TITLE = "حركة التحويلات بين المخازن"
    ICON = "⇄"
    LIST_TITLE = "تفاصيل الأصناف المحوّلة  ·  التحويلات المرحّلة من الأحدث للأقدم"
    COLUMNS = [("transfer_date", "التاريخ"), ("transfer_no", "رقم التحويل"),
               ("from_name", "من مخزن"), ("from_kind", "نوع المرسل"),
               ("to_name", "إلى مخزن"), ("to_kind", "نوع المستلم"),
               ("item", "كود الصنف / الاسم"), ("unit", "الوحدة"), ("base_qty", "الكمية")]
    LOCKED_COLUMNS = ("transfer_no", "item", "unit", "base_qty")
    MONEY_START = 8
    REPORT_CARDS = (("documents", "عدد التحويلات", NAVY), ("items", "عدد الأصناف", GREEN),
                    ("count", "سطور التحويل", "#A66316"), ("ending", "إجمالي الكمية المحوّلة", GREEN))
    PRINT_FILTERS = dict(page=1, page_size=None)   # الطباعة بكل السطور مش صفحة الشاشة
    render_pdf = staticmethod(stock_transfer_report_pdf)   # النموذج ١ «تفاصيل الحركة»

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or StockTransferReportService(), parent, prefs, today)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "filter_row"):
            compact = event.size().width() < 1190
            self.filter_row.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)

    def _add_warehouses(self, row):
        self.filter_row = row
        filters = QHBoxLayout()
        row.addLayout(filters, 5)
        self.warehouse_combo, self.target_combo = QComboBox(), QComboBox()
        self.swap = QPushButton("⇄")
        self.swap.setToolTip("تبديل المخزنين")
        self.swap.setStyleSheet(CHIP_STYLE)
        self.swap.clicked.connect(self._swap)
        for label, combo in (("من مخزن", self.warehouse_combo), ("إلى مخزن", self.target_combo)):
            if combo is self.target_combo:
                filters.addWidget(self.swap)
            combo.currentIndexChanged.connect(self.run)
            filters.addWidget(QLabel(label))
            filters.addWidget(combo, 3)

    def _add_item_filters(self, row):
        filters = QHBoxLayout()
        row.addLayout(filters, 6)
        self._add_item_lookup(filters)
        self.stock_combo = QComboBox()
        self.stock_combo.addItem("كل التحويلات", None)
        for key, label in ROUTES.items():
            self.stock_combo.addItem(label, key)
        self.stock_combo.currentIndexChanged.connect(self.run)
        filters.addWidget(QLabel("نوع التحويل"))
        filters.addWidget(self.stock_combo, 3)

    def _load_options(self, warehouses):
        for combo in (self.warehouse_combo, self.target_combo):
            current = combo.currentData()
            combo.clear()
            combo.addItem("كل المخازن", None)
            for w in warehouses:
                combo.addItem(w["name"], w["id"])
            combo.setCurrentIndex(max(0, combo.findData(current)))

    def _swap(self):
        a, b = self.warehouse_combo, self.target_combo
        with QSignalBlocker(a), QSignalBlocker(b):
            i = a.currentIndex()
            a.setCurrentIndex(b.currentIndex())
            b.setCurrentIndex(i)
        self.run()

    def reset(self):
        with QSignalBlocker(self.target_combo):
            self.target_combo.setCurrentIndex(0)
        super().reset()

    def print_scope(self):
        return (f"من: {self.warehouse_combo.currentText()}", f"إلى: {self.target_combo.currentText()}",
                *self.item_scope())

    def filters(self):
        return dict(date_from=_pydate(self.from_edit.date()), date_to=_pydate(self.to_edit.date()),
                    source=self.warehouse_combo.currentData(), target=self.target_combo.currentData(),
                    route=self.stock_combo.currentData(), item_id=self.item_edit.currentData() or None)

    def _configure_table(self):
        self.table.formatter = format_line
        self.table.cellClicked.connect(self._document)
        self.review = QLabel()
        self.review.setAlignment(Qt.AlignCenter)
        self.review.setWordWrap(True)
        self.review.setStyleSheet(f"background:#EFF6F3;color:{NAVY};padding:7px;font-weight:bold;")
        layout = self.table.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.table)+1, self.review)

    def _clear_result(self):
        super()._clear_result()
        self.review.clear()
        self.export_button.setEnabled(False)

    def run(self):
        if not self.prepare_report_dates():
            self._clear_result()
            return
        if self._ready:
            self._load(1)

    def _page(self, delta):
        self._load(self.page + delta)

    def _load(self, page):
        if not self._stock_access():
            return
        filters = self.filters()
        if filters["date_from"] > filters["date_to"]:
            self._clear_result()
            self.count_label.setText("تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.")
            return
        try:
            self.result = self.service.report(**filters, page=page, page_size=PAGE_SIZE)
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض التحويلات", exc)
            return
        self.page = self.result["page"]
        self.update_extra_buttons()
        self.refresh_list()

    def refresh_list(self):
        if not self._ready or not self.result or not self._stock_access():
            return
        r = self.result
        self._apply_columns()
        fill_table(self.table, r["rows"] + r["totals"])
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < r["pages"])
        self.export_button.setEnabled(bool(r["rows"]) and self.can("view") and self.can("export"))
        for key in ("documents", "items", "count"):
            self.cards[key].setText(f"{r[key]:,}")
        amounts = "  ·  ".join(f"{qty(t['base_qty'])} {t['unit']}" for t in r["totals"])
        self.cards["ending"].setText((amounts or "—") if len(amounts) < 28 else "حسب الوحدة ↓")
        self.cards["ending"].setToolTip(amounts)
        routes = "    •    ".join(f"{name}  {r['routes'][key]:,}" for key, name in ROUTES.items())
        self.review.setText(f"كل كمية محسوبة مرة واحدة بالوحدة الأساسية    |    {routes}")
        self.count_label.setText(
            f"صفحة {self.page} من {r['pages']}   •   الإجماليات لكل الصفحات   •   اضغط على رقم التحويل لعرض المستند بالكامل."
            if r["rows"] else "مفيش تحويلات مطابقة. غيّر الفلاتر أو اضغط إعادة ضبط.")

    def _document(self, index, column):
        if not self.result or not self._stock_access():
            return
        row = self.table.rows[index]
        if self.COLUMNS[column][0] != "transfer_no" or row.get("total"):
            return
        try:
            d = self.service.document(row["id"])
        except Exception as exc:
            messages.show_error(self, "تعذّر فتح المستند", exc)
            return
        dialog = QDialog(self)
        dialog.resize(850, 460)
        dialog.setWindowTitle(f"مستند التحويل بالكامل  ·  {d['transfer_no']}")
        layout = QVBoxLayout(dialog)
        caption = QLabel(f"{d['transfer_no']}    •    {d['transfer_date']:%d/%m/%Y}    •    {d['route']}    •    مرحّل")
        caption.setStyleSheet(f"background:{NAVY};color:white;font-weight:bold;padding:10px;")
        layout.addWidget(caption)
        sides = QLabel(f"من  {d['from_name']} ({d['from_kind']})     ←     إلى  {d['to_name']} ({d['to_kind']})")
        sides.setTextFormat(Qt.PlainText)
        sides.setWordWrap(True)
        layout.addWidget(sides)
        table = DataTable([("item", "كود الصنف / الاسم"), ("qty", "الكمية الأصلية"), ("unit_name", "الوحدة الأصلية"),
                           ("factor", "المعامل"), ("unit", "الوحدة الأساسية"), ("base_qty", "الكمية الأساسية")],
                          formatter=format_line)
        fill_table(table, d["lines"] + d["totals"])
        layout.addWidget(table, 1)
        note = QLabel("البيان   " + (d["description"] or "—"))
        note.setTextFormat(Qt.PlainText)
        note.setWordWrap(True)
        layout.addWidget(note)
        close = QPushButton("إغلاق")
        close.clicked.connect(dialog.accept)
        close.setStyleSheet(CHIP_STYLE)
        layout.addWidget(close, 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def export_excel(self):
        owner = self.export_owner()
        if not self.can("view") or not self.can("export") or not self.result or not self.result["rows"]:
            return
        scope = self.result["scope"]
        title = f"{self.TITLE} {scope['date_from']:%d-%m-%Y} — {scope['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", title + ".xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            full = self.service.report(**scope, page_size=None)
            export_rows_to_excel(Path(path), self.TITLE, self.shown_columns(), full["rows"] + full["totals"],
                                 lambda key, value, row: value,
                                 before_save=self.export_guard(owner))
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّر التقرير بكل الصفحات والأعمدة الظاهرة.")
