"""تقييم المخزون · تفاصيل النموذج الأول ومطابقة النموذج الخامس."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QLabel, QPushButton, QVBoxLayout,
)

from app.printing.stock_valuation import stock_valuation_pdf
from app.services.stock_valuation_service import MATCH_STATES, StockValuationService, gap_state
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockPrintMixin, qty
from app.ui.screens.valuation_report_base import ValuationReportBase, fill_sheet, fill_table

SUMMARY = [("warehouse", "المخزن"), ("invoice", "فاتورة"), ("statement", "بيان"), ("value", "القيمة")]
CHECKS = [("value", "تقييم المخزون"), ("accounts", "رصيد حساب المخزون"), ("gap", "الفرق (التقييم − الحساب)")]


def total_row(result):
    return dict(total=True, item="إجمالي القيمة", value=result["value"])


def warehouse_rows(result):
    total = dict(warehouse="الإجمالي", total=True, **{k: result[k] for k, _ in SUMMARY[1:]})
    return result["warehouses"] + [total]


def write_excel(path, result, columns):
    from openpyxl import Workbook

    book = Workbook()
    scope = result["scope"]
    date = scope["date_to"].strftime("%d-%m-%Y")

    book.active.title = ("السالب فقط " if scope["negative_only"] else "تقييم المخزون ") + date
    fill_sheet(book.active, columns, [*result["rows"], total_row(result)])
    if result["accounts"] is not None:
        sheet = book.create_sheet("المطابقة " + date)
        fill_sheet(sheet, SUMMARY, warehouse_rows(result))
        sheet.append([])
        for key, label in CHECKS:
            sheet.append([label, result[key]])
            sheet.cell(sheet.max_row, 2).number_format = "#,##0.00"
        sheet.column_dimensions["A"].width = 34
    book.save(path)


class StockValuationScreen(StockPrintMixin, ValuationReportBase):
    DATE_FILTERS = True
    render_pdf = staticmethod(stock_valuation_pdf)
    SUMMARY = SUMMARY
    CHECKS = CHECKS
    DETAIL_HINT = "اضغط على اسم الصنف لمراجعة كمياته وقيمته في النتائج المختارة."
    ALL_TEXT = "النتائج مفلترة · اعرض إجمالي الشركة للمطابقة في نفس التاريخ"
    FOOT_HINT = "اضغط على اسم الصنف للتفاصيل"
    TARGET = "stock_valuation"
    STOCK_PERMISSIONS = (StockValuationService.SHOW_COST,)
    TITLE = "تقييم المخزون"
    ICON = "📦"
    LIST_TITLE = "تفاصيل التقييم بالجنيه · المخازن الحقيقية فقط · الكمية × سعر التكلفة"
    SINGLE_WAREHOUSE = True
    default_warehouse_index = 0
    CARDS = (("count", "عدد الأصناف", NAVY), ("invoice", "قيمة فاتورة", NAVY),
             ("statement", "قيمة بيان", NAVY), ("value", "إجمالي التقييم بالجنيه", GREEN))
    COLUMNS = [("item", "كود الصنف / الاسم"), ("warehouse", "المخزن"), ("kind", "النوع"), ("unit", "الوحدة"),
               ("qty", "الكمية"), ("cost", "سعر التكلفة"), ("value", "القيمة بالجنيه")]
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

    def add_toolbar_buttons(self, layout):
        super().add_toolbar_buttons(layout)
        self.negative_check = QCheckBox("السالب فقط")        # سطر الفلاتر مليان على 1366
        self.negative_check.setToolTip("أسعار التكلفة التي رصيدها بالسالب في المخزن · تُقفل من شاشة الجرد")
        self.negative_check.toggled.connect(self.run)
        layout.addWidget(self.negative_check)

    def _show_all_costs(self):
        with QSignalBlocker(self.negative_check):
            self.negative_check.setChecked(False)

    def filters(self):
        return dict(super().filters(), warehouse_id=self.warehouse_combo.currentData(),
                    negative_only=self.negative_check.isChecked())

    def print_scope(self):
        extra = (self.negative_check.text(),) if self.negative_check.isChecked() else ()
        return *super().print_scope(), *extra

    def reset(self):
        self._show_all_costs()
        super().reset()

    def _all(self):
        self._ready = False
        try:
            self.warehouse_combo.setCurrentIndex(0)
            self.item_edit.set_value(0)
            self.stock_combo.setCurrentIndex(0)
            self.unit_combo.setCurrentIndex(0)
            self._show_all_costs()
        finally:
            self._ready = True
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

    def refresh_list(self):
        self._render(PAGE_SIZE, total_row, export_empty=bool(self.result and self.result["accounts"] is not None))
        self.update_extra_buttons()

    def update_extra_buttons(self):
        super().update_extra_buttons()
        if self.print_button.isEnabled() and not self._allowed():
            self.print_button.setEnabled(False)

    def _make_print_request(self):
        request = super()._make_print_request()
        return replace(request, scope_permissions=((self.service.SHOW_COST, True),))

    def _reconcile(self, r):
        full = r["accounts"] is not None
        self._show_match(full)
        if not full:
            return
        fill_table(self.breakdown, warehouse_rows(r))
        self.breakdown.setFixedHeight(42 + 28 * min(4, self.breakdown.rowCount()))
        state = gap_state(r["gap"])
        self.match_title.setText(f"مطابقة دفتر الأستاذ • {r['scope']['date_to']:%d/%m/%Y} • {MATCH_STATES[state]}")
        for key, label in self.amounts.items():
            color = {"gap": RED, "ok": GREEN}.get(state, NAVY) if key == "gap" else NAVY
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
        owner = self.export_owner()
        if not self.result or not self._allowed() or not self.can("export"):
            return
        day = self.result["scope"]["date_to"]
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self.TITLE} {day:%d-%m-%Y}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            self.service.require_access(export=True)
            with self.export_file(Path(path), owner, needs_cost=True) as staged:
                write_excel(str(staged), self.result, self.shown_columns())
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّرت كل الصفحات بالأعمدة الظاهرة.")
