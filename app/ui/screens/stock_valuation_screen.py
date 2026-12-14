"""تقييم المخزون · تفاصيل النموذج الأول ومطابقة النموذج الخامس."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from app.services.errors import PermissionDenied
from app.services.stock_valuation_service import StockValuationService
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockBalanceBase, qty

SUMMARY = [("warehouse", "المخزن"), ("invoice", "فاتورة"), ("statement", "بيان"), ("value", "القيمة")]
CHECKS = [("value", "تقييم المخزون"), ("accounts", "رصيد حساب المخزون"), ("gap", "الفرق (التقييم − الحساب)")]


def total_row(result):
    return dict(total=True, item="إجمالي القيمة", value=result["value"])


def warehouse_rows(result):
    total = dict(warehouse="الإجمالي", total=True, **{k: result[k] for k, _ in SUMMARY[1:]})
    return result["warehouses"] + [total]


def write_excel(path, result, columns):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    date = result["scope"]["date_to"].strftime("%d-%m-%Y")

    def fill(sheet, titles, records):
        sheet.sheet_view.rightToLeft = True
        sheet.freeze_panes = "B2"
        sheet.append([title for key, title in titles])
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="137A38")
        for row_no, record in enumerate(records, 2):
            for col_no, (key, _) in enumerate(titles, 1):
                cell = sheet.cell(row_no, col_no, record.get(key))
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                elif cell.value is not None:
                    if key in ("qty", "cost") and cell.value != round(cell.value, 2):
                        cell.number_format = "#,##0.00####"
                    else:
                        cell.number_format = "#,##0.00"
                if record.get("total"):
                    cell.font = Font(bold=True, color="145B34")
                    cell.fill = PatternFill("solid", fgColor="E7F7EC")
        for i, (key, _) in enumerate(titles, 1):
            sheet.column_dimensions[get_column_letter(i)].width = 42 if key == "item" else 26 if key == "warehouse" else 20

    book.active.title = "تقييم المخزون " + date
    fill(book.active, columns, [*result["rows"], total_row(result)])
    if result["accounts"] is not None:
        sheet = book.create_sheet("المطابقة " + date)
        fill(sheet, SUMMARY, warehouse_rows(result))
        sheet.append([])
        for key, label in CHECKS:
            sheet.append([label, result[key]])
            sheet.cell(sheet.max_row, 2).number_format = "#,##0.00"
        sheet.column_dimensions["A"].width = 34
    book.save(path)


def fill_table(table, rows):
    table.set_rows(rows)
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:5px;}}")
    header.setMinimumSectionSize(90 if table.columnCount() > 4 else 85)
    table.setWordWrap(False)
    for j, (key, _) in enumerate(table.columns):
        stretch = not j or key in ("warehouse", "invoice", "statement", "value")
        header.setSectionResizeMode(j, QHeaderView.Stretch if stretch else QHeaderView.ResizeToContents)
        for i, row in enumerate(rows):
            cell = table.item(i, j)
            cell.setToolTip(cell.text())
            link = key == "item" and not row.get("total")
            if key == "value" or row.get("total") or link:
                font = cell.font()
                font.setBold(True)
                font.setUnderline(link)
                cell.setFont(font)
                cell.setForeground(QColor(NAVY if link else GREEN))
                if not link:
                    cell.setBackground(QColor("#E7F7EC"))
            if key in ("qty", "cost", "value", "invoice", "statement") and row.get(key, 0) < 0:
                cell.setForeground(QColor(RED))


class StockValuationScreen(StockBalanceBase):
    TARGET = "stock_valuation"
    TITLE = "تقييم المخزون"
    ICON = "📦"
    LIST_TITLE = "تفاصيل التقييم بالجنيه · المخازن الحقيقية فقط · الكمية × متوسط تكلفة النوع"
    SINGLE_WAREHOUSE = True
    default_warehouse_index = 0
    CARDS = (("count", "عدد الأصناف", NAVY), ("invoice", "قيمة فاتورة", NAVY),
             ("statement", "قيمة بيان", NAVY), ("value", "إجمالي التقييم بالجنيه", GREEN))
    COLUMNS = [("item", "كود الصنف / الاسم"), ("warehouse", "المخزن"), ("kind", "النوع"), ("unit", "الوحدة"),
               ("qty", "الكمية"), ("cost", "متوسط التكلفة"), ("value", "القيمة بالجنيه")]
    MONEY_START = 4
    LOCKED_COLUMNS = ("item", "value")

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or StockValuationService(), parent, prefs, today)

    def _load_options(self, warehouses):
        units = {i["unit_id"]: i["unit"] for i in self.items}
        self._load_units(sorted(units.items(), key=lambda pair: pair[1]))
        combo = self.warehouse_combo
        current = combo.currentData()
        combo.clear()
        combo.addItem("كل المخازن الحقيقية", None)
        for w in warehouses:
            combo.addItem(w["name"], w["id"])
        combo.setCurrentIndex(max(0, combo.findData(current)))

    def filters(self):
        return dict(super().filters(), warehouse_id=self.warehouse_combo.currentData())

    def _configure_table(self):
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.cellClicked.connect(self._details)
        self.table.setToolTip("اضغط على اسم الصنف لمراجعة كمياته وقيمته في النتائج المختارة.")
        layout = self.table.parentWidget().layout()
        self.match_panel = QWidget()
        panel = QHBoxLayout(self.match_panel)
        panel.setContentsMargins(0, 0, 0, 0)
        self.breakdown = DataTable(SUMMARY, formatter=self.format_cell)
        self.breakdown.verticalHeader().setDefaultSectionSize(28)
        panel.addWidget(self.breakdown, 3)
        card = QFrame()
        card.setStyleSheet("QFrame {background:#F1F5F9;border-radius:5px;}")
        box = QVBoxLayout(card)
        box.setContentsMargins(9, 4, 9, 4)
        box.setSpacing(2)
        self.match_title = QLabel()
        self.match_title.setStyleSheet(f"color:white;background:{NAVY};font-weight:bold;padding:4px;")
        self.match_title.setWordWrap(True)
        box.addWidget(self.match_title)
        self.amounts = {}
        for key, title in CHECKS:
            row = QHBoxLayout()
            row.addWidget(QLabel(title))
            label = QLabel()
            label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            row.addWidget(label)
            self.amounts[key] = label
            box.addLayout(row)
        panel.addWidget(card, 2)
        self.all_button = QPushButton("النتائج مفلترة · اعرض إجمالي الشركة للمطابقة في نفس التاريخ")
        self.all_button.setStyleSheet(CHIP_STYLE)
        self.all_button.clicked.connect(self._all)
        layout.insertWidget(layout.indexOf(self.table) + 1, self.match_panel)
        layout.insertWidget(layout.indexOf(self.table) + 2, self.all_button)

    def _all(self):
        self._ready = False
        try:
            self.warehouse_combo.setCurrentIndex(0)
            self.item_edit.set_value(0)
            self.stock_combo.setCurrentIndex(0)
            self.unit_combo.setCurrentIndex(0)
        finally:
            self._ready = True
        self.run()

    def _clear_result(self):
        super()._clear_result()
        self.breakdown.set_rows([])
        self.match_panel.hide()
        self.match_title.clear()
        for label in self.amounts.values():
            label.clear()
        self.all_button.hide()
        self.export_button.setEnabled(False)

    def run(self):
        if not self._ready:
            return
        try:
            self.result = self.service.report(**self.filters())
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض تقييم المخزون", exc)
            return
        self.page = 1
        self.refresh_list()

    @staticmethod
    def format_cell(key, value, row):
        if value is None:
            return ""
        if key == "qty" or (key == "cost" and value != round(value, 2)):
            return ltr(qty(value))
        if key in ("invoice", "statement", "cost", "value"):
            return ltr(f"{value:,.2f}")
        return str(value)

    def _allowed(self):
        try:
            self.service.require_access()
        except PermissionDenied:
            self._clear_result()
            return False
        return True

    def refresh_list(self):
        if not self._ready or not self.result or not self._allowed():
            return
        r = self.result
        count = len(r["rows"])
        pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(max(1, self.page), pages)
        start = (self.page - 1) * PAGE_SIZE
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.export_button.setEnabled(self.can("export") and bool(count or r["accounts"] is not None))
        self._apply_columns()
        rows = r["rows"][start:start + PAGE_SIZE]
        fill_table(self.table, rows + [total_row(r)] if rows else [])
        for key, label in self.cards.items():
            label.setText(f"{r[key]:,}" if key == "count" else f"{r[key]:,.2f}")
        self._reconcile(r)
        caption = f"{count:,} سطر   •   صفحة {self.page} من {pages}" if count else "مفيش أرصدة مطابقة"
        self.count_label.setText(caption + "   •   الإجماليات لكل الصفحات   •   اضغط على اسم الصنف للتفاصيل")

    def _reconcile(self, r):
        full = r["accounts"] is not None
        self.match_panel.setVisible(full)
        self.all_button.setVisible(not full)
        if not full:
            self.breakdown.set_rows([])
            self.match_title.clear()
            for label in self.amounts.values():
                label.clear()
            return
        fill_table(self.breakdown, warehouse_rows(r))
        self.breakdown.setFixedHeight(42 + 28 * min(4, self.breakdown.rowCount()))
        state = "فيه فرق" if r["gap"] else "متطابق"
        self.match_title.setText(f"مطابقة دفتر الأستاذ • {r['scope']['date_to']:%d/%m/%Y} • {state}")
        for key, label in self.amounts.items():
            color = (RED if r["gap"] else GREEN) if key == "gap" else NAVY
            label.setStyleSheet(f"color:{color};font-weight:bold;")
            label.setText(ltr(f"{r[key]:,.2f}"))

    def _details(self, index, column):
        if column != 0 or not self.result or not self._allowed():
            return
        item = self.table.rows[index]
        if item.get("total"):
            return
        rows = [r for r in self.result["rows"] if r["item_id"] == item["item_id"]]
        dialog = QDialog(self)
        dialog.setWindowTitle(item["item"])
        dialog.resize(850, 420)
        layout = QVBoxLayout(dialog)
        day = self.result["scope"]["date_to"]
        layout.addWidget(QLabel(f"تفاصيل التقييم في {day:%d/%m/%Y}   •   حسب الفلاتر المختارة"))
        detail = DataTable(self.COLUMNS[1:], formatter=self.format_cell)
        total = dict(total=True, warehouse="الإجمالي", unit=item["unit"], qty=sum(r["qty"] for r in rows),
                     value=sum(r["value"] for r in rows))
        fill_table(detail, rows + [total])
        layout.addWidget(detail, 1)
        close = QPushButton("إغلاق")
        close.setStyleSheet(CHIP_STYLE)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def export_excel(self):
        if not self.result or not self._allowed() or not self.can("export"):
            return
        day = self.result["scope"]["date_to"]
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self.TITLE} {day:%d-%m-%Y}.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        try:
            self.service.require_access(export=True)
            write_excel(Path(path), self.result, self.shown_columns())
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّرت كل الصفحات بالأعمدة الظاهرة.")
