"""القالب المشترك لتقييم المخزون وإعادة تقييم العملات · الجدول والملخص والمطابقة والتصدير."""
from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget, QHeaderView

from app.services.errors import PermissionDenied
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE
from app.ui.screens.stock_report_base import NAVY, RED, StockBalanceBase


def fill_sheet(sheet, titles, records):
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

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
                if isinstance(cell.value, date):
                    cell.number_format = "dd/mm/yyyy"
                elif key == "rate":
                    cell.number_format = "0.0000##"
                elif key in ("qty", "cost") and cell.value != round(cell.value, 2):
                    cell.number_format = "#,##0.00####"
                else:
                    cell.number_format = "#,##0.00"
            if record.get("total"):
                cell.font = Font(bold=True, color="145B34")
                cell.fill = PatternFill("solid", fgColor="E7F7EC")
    for i, (key, _) in enumerate(titles, 1):
        width = 42 if key in ("item", "account", "description") else 26 if key == "warehouse" else 20
        sheet.column_dimensions[get_column_letter(i)].width = width


def fill_table(table, rows):
    table.set_rows(rows)
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:5px;}}")
    header.setMinimumSectionSize(90 if table.columnCount() > 4 else 85)
    table.setWordWrap(False)
    for j, (key, _) in enumerate(table.columns):
        stretch = not j or key in ("warehouse", "invoice", "statement", "value", "gain", "loss")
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
            if key in ("qty", "cost", "value", "invoice", "statement", "balance_fc",
                       "book_amount", "new_amount") and row.get(key, 0) < 0:
                cell.setForeground(QColor(RED))


class ValuationReportBase(StockBalanceBase):
    def _configure_table(self):
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.cellClicked.connect(self._details)
        self.table.setToolTip(self.DETAIL_HINT)
        layout = self.table.parentWidget().layout()
        self.match_panel = QWidget()
        panel = QHBoxLayout(self.match_panel)
        panel.setContentsMargins(0, 0, 0, 0)
        self.breakdown = DataTable(self.SUMMARY, formatter=self.format_cell)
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
        for key, title in self.CHECKS:
            row = QHBoxLayout()
            row.addWidget(QLabel(title))
            label = QLabel()
            label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            row.addWidget(label)
            self.amounts[key] = label
            box.addLayout(row)
        panel.addWidget(card, 2)
        self.all_button = QPushButton(self.ALL_TEXT)
        self.all_button.setStyleSheet(CHIP_STYLE)
        self.all_button.clicked.connect(self._all)
        layout.insertWidget(layout.indexOf(self.table) + 1, self.match_panel)
        layout.insertWidget(layout.indexOf(self.table) + 2, self.all_button)

    def _clear_result(self):
        super()._clear_result()
        self.breakdown.set_rows([])
        self.match_panel.hide()
        self.match_title.clear()
        for label in self.amounts.values():
            label.clear()
        self.all_button.hide()
        self.export_button.setEnabled(False)

    def _allowed(self):
        if not self.same_viewer():
            self._clear_result()
            return False
        try:
            self.service.require_access()
        except PermissionDenied:
            self._clear_result()
            return False
        return True

    def _render(self, page_size, total_row, *, export_empty=False):
        if not self._ready or not self.result or not self._allowed():
            return
        r = self.result
        count = len(r["rows"])
        pages = max(1, (count + page_size - 1) // page_size)
        self.page = min(max(1, self.page), pages)
        start = (self.page - 1) * page_size
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.export_button.setEnabled(self.can("export") and bool(count or export_empty))
        self._apply_columns()
        rows = r["rows"][start:start + page_size]
        fill_table(self.table, rows + [total_row(r)] if rows else [])
        for key, label in self.cards.items():
            label.setText(f"{r[key]:,}" if key == "count" else f"{r[key]:,.2f}")
        self._reconcile(r)
        caption = f"{count:,} سطر   •   صفحة {self.page} من {pages}" if count else "مفيش أرصدة مطابقة"
        self.count_label.setText(caption + "   •   الإجماليات لكل الصفحات   •   " + self.FOOT_HINT)

    def _show_match(self, full):
        self.match_panel.setVisible(full)
        self.all_button.setVisible(not full)
        if not full:
            self.breakdown.set_rows([])
            self.match_title.clear()
            for label in self.amounts.values():
                label.clear()
