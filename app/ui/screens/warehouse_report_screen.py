"""تقرير المخزن · النموذج الأول · إجماليات الحركة بالوحدة الأساسية."""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QVBoxLayout
from pathlib import Path

from app.printing.statement_job import StatementRequest
from app.printing.warehouse_report import warehouse_report_pdf
from app.services.warehouse_report_service import INCOMING, LABELS, WarehouseReportService
from app.ui.common import messages
from app.ui.common.base_screen import export_rows_to_excel
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockReportBase, qty
from app.ui.screens.trade_report_print import ReportPrintMixin

PAGE_SIZE = 100


class MovementHeader(QHeaderView):
    """عنوان مشترك للوارد والمنصرف بيتبع الأعمدة الظاهرة."""
    def __init__(self, columns, parent):
        super().__init__(Qt.Horizontal, parent)
        self.columns = columns
        self.setMinimumHeight(max(66, self.fontMetrics().height() * 3 + 12))
        self.setMinimumSectionSize(78)
        self.setSectionResizeMode(QHeaderView.Stretch)

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setFont(self.font())
        height = self.height()
        band = height // 3 + 2
        groups = {}
        for i, (key, title) in enumerate(self.columns):
            if self.isSectionHidden(i):
                continue
            x, width = self.sectionViewportPosition(i), self.sectionSize(i)
            rect = QRect(x, 0, width, height)
            if key in LABELS:
                incoming = key in INCOMING
                groups[incoming] = groups.get(incoming, QRect()).united(QRect(x, 0, width, band))
                rect.adjust(0, band, 0, 0)
                bg, fg = ("#E3F4EA", GREEN) if incoming else ("#FBECEC", RED)
                title = "افتتاحي\nداخل الفترة" if key == "opening_stock" else title.replace(" ", "\n", 1)
            else:
                bg, fg = (NAVY if key in ("opening", "ending") else GREEN), "white"
            painter.fillRect(rect.adjusted(0, 0, -1, 0), QColor(bg))
            painter.setPen(QColor(fg))
            painter.drawText(rect, Qt.AlignCenter, title)
        for incoming, rect in groups.items():
            painter.fillRect(rect, QColor(GREEN if incoming else RED))
            painter.setPen(QColor("white"))
            painter.drawText(rect, Qt.AlignCenter, "الوارد" if incoming else "المنصرف")
        painter.end()


class WarehouseReportScreen(ReportPrintMixin, StockReportBase):
    MODULE = "rep"
    TARGET = "warehouse_report"
    TITLE = "تقرير المخزن"
    ICON = "📦"
    LIST_TITLE = "إجماليات الحركة · الكميات بالوحدة الأساسية"
    EXIT_LAST = True
    COLUMNS = [("name", "كود الصنف / الاسم"), ("unit", "الوحدة"), ("opening", "أول المدة"),
               *LABELS.items(), ("ending", "آخر المدة")]
    LOCKED_COLUMNS = ("name", "unit", "ending")
    MONEY_START = 2

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or WarehouseReportService(), parent, prefs, today)

    def _make_print_request(self):
        """الفلاتر والأعمدة بتتثبت وقت الضغط، والقراءة في الخلفية باتصال مستقل."""
        service, filters = type(self.service), self.filters()
        item = self.item_edit.text() if filters["item_id"] else "كل الأصناف"
        scope = "  •  ".join((self.warehouse_combo.currentText(), self.stock_combo.currentText(), item))
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report, filters=filters,
            columns=tuple(self.shown_columns()), render=warehouse_report_pdf, options=dict(scope=scope),
        )

    def _configure_table(self):
        self.table.setHorizontalHeader(MovementHeader(self.COLUMNS, self.table))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.table.setToolTip("اضغط على اسم الصنف لعرض مستندات الحركة")
        self.table.cellClicked.connect(self._click)
        self.table.cellDoubleClicked.connect(self._double_click)

    def run(self):
        if not self._ready:
            return
        try:
            self.result = self.service.report(**self.filters())
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض التقرير", exc)
            return
        self.page = 1
        self.update_extra_buttons()
        self.refresh_list()

    def auto_hidden_columns(self):
        if self.result and any(t["opening_stock"] for t in self.result["totals"]):
            return set()
        return {"opening_stock"}

    @staticmethod
    def format_cell(key, value, row):
        if key == "name":
            return value if row.get("total") else f"{row['code']}   {value}"
        if key == "unit":
            return value
        return qty(value) if value else "—"

    def refresh_list(self):
        if not self._ready or not self.result:
            return
        res = self.result
        count = len(res["rows"])
        pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(max(self.page, 1), pages)
        start = (self.page - 1) * PAGE_SIZE
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self._apply_columns()
        table = self.table
        table.set_rows(res["rows"][start:start + PAGE_SIZE] + res["totals"])
        table.horizontalHeader().setStretchLastSection(False)
        table.setColumnWidth(0, min(340, max(210, table.sizeHintForColumn(0) + 12)))
        table.horizontalHeader().viewport().update()
        for i, row in enumerate(table.rows):
            for j, (key, _) in enumerate(self.COLUMNS):
                cell = table.item(i, j)
                bg, fg = "white", NAVY
                if row.get("total"):
                    bg, fg = "#142947", "white"
                elif key == "name":
                    fg = "#1559A2"
                elif key == "opening":
                    bg = "#F1F5FA"
                elif key == "ending":
                    bg, fg = "#E5F6EB", GREEN
                elif key in LABELS:
                    fg = "#8795A4" if not row[key] else GREEN if key in INCOMING else RED
                if not j:
                    cell.setToolTip(cell.text())
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                cell.setBackground(QColor(bg))
                cell.setForeground(QColor(fg))
                if row.get("total") or key in ("opening", "ending"):
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)
        for key, label in self.cards.items():
            parts = [f"{ltr(qty(t[key]))} {t['unit']}" for t in res["totals"]]
            text = "  ·  ".join(parts) or "—"
            label.setToolTip("\n".join(parts))
            label.setText(text if len(text) < 28 else f"الإجماليات حسب الوحدة ({len(parts)})")
        status = "✓ الأرصدة متطابقة" if res["balanced"] else "فرق في الأرصدة"
        note = f"{count:,} صنف    •    صفحة {self.page} من {pages}    •    الإجماليات لكل الصفحات"
        if not count:
            status, note = "مفيش أرصدة أو حركات", "راجع الفترة والمخزن والصنف"
        self.count_label.setText(f"{status}    •    {note}")
        self.count_label.setStyleSheet(f"color:{GREEN if res['balanced'] else RED};font-weight:bold;padding:6px;")

    def _click(self, i, j):
        if j == 0 and not self.table.rows[i].get("total"):
            self.open_details(self.table.rows[i])

    def _double_click(self, i, j):
        if j:
            self._click(i, 0)

    def open_details(self, row):
        dlg = QDialog(self)
        dlg.resize(990, 530)
        dlg.setWindowTitle(f"مستندات الحركة · {row['code']} — {row['name']} · {row['unit']}")
        layout = QVBoxLayout(dlg)
        scope = self.result["scope"]
        layout.addWidget(QLabel(f"{scope['start']:%d/%m/%Y} — {scope['end']:%d/%m/%Y}    •    "
                                f"أول المدة {qty(row['opening'])}    +    وارد {qty(row['received'])}    −    "
                                f"منصرف {qty(row['issued'])}    =    آخر المدة {qty(row['ending'])}"))

        def fmt(key, value, _row):
            if key == "movement_date":
                return value.strftime("%d/%m/%Y")
            if key in ("received", "issued"):
                return qty(value) if value else "—"
            return str(value or "")

        table = DataTable([("movement_date", "التاريخ"), ("source_no", "المستند"), ("warehouse", "المخزن"),
                           ("kind", "النوع"), ("activity", "الحركة"), ("received", "وارد"), ("issued", "منصرف")],
                          formatter=fmt)
        layout.addWidget(table)
        bar = QHBoxLayout()
        prev, label, nxt = QPushButton("السابق"), QLabel(), QPushButton("التالي")
        bar.addWidget(prev)
        bar.addWidget(label, 1)
        bar.addWidget(nxt)
        layout.addLayout(bar)
        page = 1

        def show_page(n):
            nonlocal page
            try:
                lines, more = self.service.details(self.result, row["id"], n)
            except Exception as exc:
                messages.show_error(self, "تعذّر عرض المستندات", exc)
                return False
            page = n
            table.set_rows(lines)
            label.setText(f"صفحة {page}" if lines else "مفيش حركة في الفترة دي")
            prev.setEnabled(n > 1)
            nxt.setEnabled(more)
            return True

        prev.clicked.connect(lambda: show_page(page - 1))
        nxt.clicked.connect(lambda: show_page(page + 1))
        if show_page(1):
            dlg.exec()
        dlg.deleteLater()

    def export_excel(self):
        if not self.can("export") or not self.result:
            return
        scope = self.result["scope"]
        title = f"{self.TITLE} {scope['start']:%d-%m-%Y} — {scope['end']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        try:
            rows = self.result["rows"] + self.result["totals"]
            export_rows_to_excel(Path(path), self.TITLE, self.shown_columns(), rows, self.format_cell)
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّر التقرير بكل الصفحات والأعمدة الظاهرة.")
