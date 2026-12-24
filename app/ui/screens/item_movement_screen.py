"""حركة الصنف · النموذج الخامس «مراجعة المستند» · الطباعة بالنموذج ١ «كارت الصنف»."""
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

from app.printing.item_movement import item_movement_pdf
from app.services.item_movement_service import ItemMovementService
from app.ui.common import messages
from app.ui.common.base_screen import export_rows_to_excel
from app.ui.common.theme import GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import CHIP_STYLE, ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockPrintMixin, StockReportBase, qty

PAGE_SIZE = 100


def format_movement(key, value, row):
    if value is None:
        return ""
    if key == "movement_date":
        return value.strftime("%d/%m/%Y")
    if key in ("received", "issued"):
        return qty(value) if value else "—"
    if key in ("before", "balance"):
        return qty(value)
    return str(value)

class ItemMovementScreen(StockPrintMixin, StockReportBase):
    DATE_FILTERS = True
    TARGET = "item_movement"
    TITLE = "حركة الصنف"
    ICON = "📋"
    LIST_TITLE = "كارت الصنف · مراجعة المستند"
    COLUMNS = [("item", "الصنف / الوحدة"), ("movement_date", "التاريخ"), ("source_no", "المستند"), ("activity", "الحركة"),
               ("warehouse", "المخزن"), ("kind", "النوع"), ("before", "الرصيد السابق"),
               ("received", "وارد"), ("issued", "منصرف"), ("balance", "الرصيد التراكمي")]
    DEFAULT_COLUMNS = ("item", "movement_date", "source_no", "activity", "warehouse", "received", "issued", "balance")
    MONEY_START = 6
    LOCKED_COLUMNS = ("item", "source_no", "balance")
    PRINT_FILTERS = dict(page_size=None)   # الطباعة بكل الحركات مش صفحة الشاشة
    render_pdf = staticmethod(item_movement_pdf)

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        self.position = 0
        self.popup = None
        super().__init__(service or ItemMovementService(), parent, prefs, today)

    def _configure_table(self):
        self.table.setToolTip("اختار سطر لمراجعة الحركة. اضغط على رقم المستند للتفاصيل في نافذة مستقلة.")
        self.table.cellClicked.connect(self._document)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.verticalHeader().setDefaultSectionSize(34)
        head = self.table.horizontalHeader()
        head.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:6px;}}")
        head.setMinimumSectionSize(68)
        layout = self.table.parentWidget().layout()
        index = layout.indexOf(self.table)
        layout.removeWidget(self.table)
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self.table)
        self.review = MovementPanel(self._step)
        split.addWidget(self.review)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([900, 310])
        layout.insertWidget(index, split, 1)

    def _document(self, i, column):
        if not self.result or not self._stock_access():
            return
        if self.COLUMNS[column][0] != "source_no" or self.table.rows[i].get("summary") or self.table.rows[i].get("idle"):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("مراجعة المستند · حركة الصنف")
        dialog.resize(520, 480)
        layout = QVBoxLayout(dialog)
        self.popup = MovementPanel(self._step)
        layout.addWidget(self.popup)
        self._on_selection()
        try:
            dialog.exec()
        finally:
            self.popup = None
            dialog.deleteLater()

    def _clear_result(self):
        super()._clear_result()
        self.review.clear()
        if self.popup is not None:
            self.popup.clear()

    def run(self):
        if not self.prepare_report_dates():
            self._clear_result()
            return
        if self._ready:
            self._load(1, 0)

    def _load(self, page, position):
        if not self.same_viewer():
            self._clear_result()
            return
        filters = self.filters()
        try:
            self.result = self.service.report(**filters, page=page, page_size=PAGE_SIZE)
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض حركة الصنف", exc)
            return
        self.page = self.result["page"]
        self.position = min(position, max(0, len(self.result["rows"]) - 1))
        self.update_extra_buttons()
        self.refresh_list()

    def _page(self, delta):
        self._load(self.page + delta, 0)

    def _step(self, delta):
        if not self.result:
            return
        n = self.position + delta
        if n < 0:
            self._load(self.page - 1, PAGE_SIZE - 1)
        elif n >= len(self.result["rows"]):
            self._load(self.page + 1, 0)
        else:
            self.table.setCurrentCell(self.line_indices[n], self.anchor_col())

    def _on_selection(self):
        if not self._ready or not self.result or not self._stock_access():
            return
        row = self.table.current_row_data()
        if not row or row.get("summary"):
            self.review.clear()
            return
        self.position = self.line_indices.index(self.table.selected_index())
        n = (self.page - 1) * PAGE_SIZE + self.position + 1
        self.review.show_line(row, self.result, n)
        if self.popup is not None:
            self.popup.show_line(row, self.result, n)

    format_cell = staticmethod(format_movement)

    def auto_hidden_columns(self):
        return {"item"} if self.result and self.result["scope"]["item"] else set()

    @staticmethod
    def _rows(res):
        def opening(item, name=""):
            return dict(summary="opening", item=name, source_no="أول المدة", balance=item["opening"])

        def closing(item, name=""):
            return dict(summary="closing", item=name, source_no="آخر المدة", received=item["received"],
                        issued=item["issued"], balance=item["ending"])

        if res["scope"]["item"]:
            return [opening(res), *res["rows"], closing(res)]
        rows = []
        for line in res["rows"]:
            totals = line["item_totals"]
            if not line["idle"] and line["seq"] == 1:
                rows.append(opening(totals, line["item"]))
            rows.append(line)
            if line["seq"] == totals["count"]:
                rows.append(closing(totals, line["item"]))
        return rows

    def refresh_list(self):
        if not self._ready or not self.result or not self._stock_access():
            return
        res = self.result
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < res["pages"])
        self._apply_columns()
        t = self.table
        with QSignalBlocker(t):
            t.set_rows(self._rows(res))
            self.line_indices = [i for i, row in enumerate(t.rows) if not row.get("summary")]
            header = t.horizontalHeader()
            header.setStretchLastSection(False)
            for j, (key, _) in enumerate(self.COLUMNS):
                if t.isColumnHidden(j):
                    continue
                header.setSectionResizeMode(j, QHeaderView.Stretch if key == "warehouse" else QHeaderView.Interactive)
                preferred = min(245 if key == "item" else 175, t.sizeHintForColumn(j) + 12)
                t.setColumnWidth(j, max(80, preferred, header.sectionSizeHint(j)))
            for i, row in enumerate(t.rows):
                for j, (key, _) in enumerate(self.COLUMNS):
                    cell = t.item(i, j)
                    bg, fg = "white", NAVY
                    if row.get("summary"):
                        cell.setFlags(Qt.ItemIsEnabled)
                        bg, fg = ("#E0E8F1", NAVY) if row["summary"] == "opening" else (NAVY, "white")
                    elif key == "source_no":
                        fg = "#1559A2"
                    elif key in ("received", "issued"):
                        fg = (GREEN if key == "received" else RED) if row[key] else "#97A3B0"
                    elif key == "balance":
                        bg = "#EEF5FC"
                    cell.setBackground(QColor(bg))
                    cell.setForeground(QColor(fg))
                    cell.setToolTip(cell.text())
                    if key == "balance" or row.get("summary"):
                        font = cell.font()
                        font.setBold(True)
                        cell.setFont(font)
            if res["rows"]:
                t.setCurrentCell(self.line_indices[self.position], self.anchor_col())
        if res["rows"]:
            self._on_selection()
        else:
            self.review.clear()
            if self.popup is not None:
                self.popup.clear()
        for key, label in self.cards.items():
            values = [f"{ltr(qty(t[key]))} {t['unit']}" for t in res["totals"]]
            label.setToolTip("\n".join(values))
            text = "  ·  ".join(values) or "—"
            label.setText(text if len(text) < 28 else f"حسب الوحدة ({len(values)})")
        count = f"{res['count']:,} حركة" if res["count"] else "مفيش حركة في الفترة دي"
        if not res["scope"]["item"]:
            count = f"{res['item_count']:,} صنف    •    {count}"
        self.count_label.setText(f"{count}    •    صفحة {self.page} من {res['pages']}    •    الأرصدة والإجماليات للفترة كلها")
        self.count_label.setStyleSheet(f"color:{GREEN};font-weight:bold;padding:5px;")

    def export_excel(self):
        owner = self.export_owner()
        if not self.can("export") or not self.result:
            return
        res = self.result
        scope = res["scope"]
        title = f"حركة الصنف {res['code']} {scope['start']:%d-%m-%Y} — {scope['end']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", title + ".xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            full = self.service.report(scope["start"], scope["end"], item_id=scope["item"],
                                       warehouse_id=scope["wh"], stock_kind=scope["kind"],
                                       real_only=scope["real"], page_size=None)
            export_rows_to_excel(Path(path), self.TITLE, self.shown_columns(), self._rows(full), self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّرت كل الحركات بالأعمدة الظاهرة.")


class MovementPanel(QFrame):
    def __init__(self, step_handler):
        super().__init__()
        panel = self
        panel.setMinimumWidth(270)
        panel.setObjectName("review")
        panel.setStyleSheet("QFrame#review {background:white;border:1px solid #D9E1E9;border-radius:8px;}")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(1, 1, 1, 5)
        layout.setSpacing(3)
        self.headline = QLabel()
        self.headline.setTextFormat(Qt.PlainText)
        self.headline.setAlignment(Qt.AlignCenter)
        self.headline.setWordWrap(True)
        self.headline.setStyleSheet(f"background:{NAVY};color:white;font-weight:800;padding:9px;")
        layout.addWidget(self.headline)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setStyleSheet("background:white;")
        grid = QGridLayout(body)
        grid.setContentsMargins(10, 5, 10, 5)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        self.detail = {}
        self.captions = {}
        for i, (key, title) in enumerate((("name", "الصنف"), ("movement_date", "التاريخ"),
                                          ("warehouse", "المخزن"), ("other", "الطرف المقابل"),
                                          ("kind", "النوع"), ("before", "الرصيد السابق"),
                                          ("quantity", "الكمية"), ("balance", "الرصيد بعد الحركة"))):
            caption, value = QLabel(title), QLabel()
            caption.setStyleSheet(f"color:{TEXT_MUTED};padding:1px 0;")
            value.setTextFormat(Qt.PlainText)
            value.setWordWrap(True)
            value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
            value.setStyleSheet(f"color:{NAVY};font-weight:700;")
            self.captions[key], self.detail[key] = caption, value
            grid.addWidget(caption, i, 0)
            grid.addWidget(value, i, 1)
        grid.setColumnStretch(1, 1)
        area.setWidget(body)
        layout.addWidget(area, 1)
        self.equation = QLabel()
        self.equation.setAlignment(Qt.AlignCenter)
        self.equation.setWordWrap(True)
        self.equation.setStyleSheet(f"background:#E5F6EA;color:{GREEN};font-size:16px;font-weight:800;padding:7px;")
        layout.addWidget(self.equation)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(6, 0, 6, 0)
        self.prev_line, self.next_line = QPushButton("السابق"), QPushButton("التالي")
        self.counter = QLabel()
        self.counter.setAlignment(Qt.AlignCenter)
        for button, step in ((self.prev_line, -1), (self.next_line, 1)):
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda checked=False, delta=step: step_handler(delta))
        buttons.addWidget(self.prev_line)
        buttons.addWidget(self.counter, 1)
        buttons.addWidget(self.next_line)
        layout.addLayout(buttons)

    def clear(self):
        self.headline.setText("مراجعة المستند")
        for label in self.detail.values():
            label.setText("—")
        self.captions["quantity"].setText("الكمية")
        self.detail["other"].hide()
        self.captions["other"].hide()
        self.equation.setText("مفيش حركة معروضة")
        self.counter.setText("—")
        self.prev_line.setEnabled(False)
        self.next_line.setEnabled(False)

    def show_line(self, row, result, n):
        count = result["line_count"]
        self.counter.setText(f"{n:,} من {count:,}")
        self.prev_line.setEnabled(n > 1)
        self.next_line.setEnabled(n < count)
        self.detail["name"].setText(row["name"])
        if row["idle"]:
            self.headline.setText("بدون حركة")
            self.detail["other"].hide()
            self.captions["other"].hide()
            self.captions["quantity"].setText("الكمية")
            for key in ("movement_date", "warehouse", "kind", "quantity"):
                self.detail[key].setText("—")
            for key in ("before", "balance"):
                self.detail[key].setText(qty(row[key]))
            self.equation.setText(f"الرصيد ثابت · {qty(row['balance'])} {row['unit']}")
            return
        self.headline.setText(f"{row['activity']}   ·   {ltr(row['source_no'])}")
        incoming = row["qty"] > 0
        sign, color = ("+", GREEN) if incoming else ("−", RED)
        self.captions["quantity"].setText("وارد" if incoming else "منصرف")
        self.detail["quantity"].setStyleSheet(f"color:{color};font-weight:800;")
        other = row["other_warehouse"]
        self.captions["other"].setVisible(bool(other))
        self.detail["other"].setVisible(bool(other))
        self.captions["other"].setText("من مخزن" if incoming else "إلى مخزن")
        if other:
            self.detail["other"].setText(f"{other} · {row['other_kind']}")
        for key in ("movement_date", "warehouse", "kind", "before", "balance"):
            self.detail[key].setText(format_movement(key, row[key], row))
        amount = qty(abs(row["qty"]))
        self.detail["quantity"].setText(f"{amount} {row['unit']}")
        self.equation.setText(ltr(f"{qty(row['before'])} {sign} {amount} = {qty(row['balance'])}"))
