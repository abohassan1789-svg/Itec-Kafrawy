"""أرصدة الأصناف في كل المخازن · النموذج الخامس «توزيع الرصيد»."""
from html import escape
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHeaderView, QLabel,
    QPushButton, QScrollArea, QStyledItemDelegate, QToolTip, QVBoxLayout,
)

from app.printing.item_warehouse_balances import item_warehouse_balances_pdf
from app.services.item_warehouse_balances_service import ItemWarehouseBalancesService
from app.services.warehouse_report_service import KINDS, PAGE_SIZE, ZERO
from app.ui.common import messages
from app.ui.common.base_screen import export_rows_to_excel
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockBalanceBase, StockPrintMixin, qty

COLORS = ("#137A38", "#426CA3", "#C38629", "#8051A7", "#16868D", "#BA5167")


def warehouse_color(index):
    if index < len(COLORS):
        return COLORS[index]
    return QColor.fromHsv(round(index * 137.508) % 360, 170, 175).name()


def quantity(row, wid):
    return row["parts"].get(wid, {}).get("ending", ZERO)


class DistributionDelegate(QStyledItemDelegate):
    """رسم الشريط من اليمين بنفس ترتيب مفتاح المخازن."""
    warehouses = ()

    def segments(self, rect, row):
        right = rect.x() + rect.width()
        cumulative = ZERO
        for i, w in enumerate(self.warehouses):
            amount = quantity(row, w["id"])
            if not amount:
                continue
            cumulative += amount
            left = rect.x() + rect.width() - round(cumulative * rect.width() / row["ending"])
            yield QRect(left, rect.y(), right - left, rect.height()), warehouse_color(i), w, amount
            right = left

    @staticmethod
    def track(rect):
        return QRect(rect.x() + 12, rect.center().y() - 7, max(0, rect.width() - 24), 14)

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        row = self.parent().rows[index.row()]
        if row.get("total") or row["negative"] or row["ending"] <= 0:
            return
        rect = self.track(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(rect.toRectF(), 4, 4)
        painter.setClipPath(clip, Qt.IntersectClip)
        for segment, color, _, _ in self.segments(rect, row):
            painter.fillRect(segment, QColor(color))
        painter.restore()

    def helpEvent(self, event, view, option, index):
        row = view.rows[index.row()]
        if not row.get("total") and not row["negative"] and row["ending"] > 0:
            for segment, _, w, amount in self.segments(self.track(option.rect), row):
                if segment.contains(event.pos()):
                    text = f"{w['name']} · {qty(amount)} {row['unit']}"
                    QToolTip.showText(event.globalPos(), text, view.viewport(), segment)
                    return True
        return super().helpEvent(event, view, option, index)


class ItemWarehouseBalancesScreen(StockPrintMixin, StockBalanceBase):
    DATE_FILTERS = True
    TARGET = "item_warehouse_balances"
    TITLE = "أرصدة الأصناف في كل المخازن"
    ICON = "📊"
    LIST_TITLE = "توزيع الرصيد · الكميات بالوحدة الأساسية"
    COLUMNS = [("name", "الصنف"), ("unit", "الوحدة"), ("distribution", "توزيع الكمية"),
               ("largest", "أكبر رصيد في"), ("percent", "نسبته"), ("ending", "الإجمالي")]
    LOCKED_COLUMNS = ("name", "unit", "ending")
    MONEY_START = 2
    render_pdf = staticmethod(item_warehouse_balances_pdf)   # النموذج ٢ «جدول المخازن»

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or ItemWarehouseBalancesService(), parent, prefs, today)

    CARDS = (("count", "عدد الأصناف", NAVY), ("real", "المخازن الحقيقية", GREEN),
             ("virtual", "المخازن الوهمية", "#996018"), ("ending", "إجمالي الأرصدة", GREEN))

    def add_list_filters(self, layout):
        super().add_list_filters(layout)
        self.legend = QLabel()
        self.legend.setTextFormat(Qt.RichText)
        self.legend_scroll = QScrollArea()
        self.legend_scroll.setFrameShape(QFrame.NoFrame)
        self.legend_scroll.setWidget(self.legend)
        self.legend_scroll.setWidgetResizable(True)
        self.legend_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.legend_scroll.setFixedHeight(self.legend.fontMetrics().height() + 22)
        self.legend_scroll.setStyleSheet("background:white;")
        layout.insertWidget(2, self.legend_scroll)

    def _load_options(self, units):
        self._load_units(units)

    def _configure_table(self):
        self.bars = DistributionDelegate(self.table)
        self.table.setItemDelegateForColumn(2, self.bars)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setMinimumSectionSize(76)
        self.table.cellClicked.connect(self._click)
        self.table.setToolTip("اضغط على الصنف لمراجعة أرصدته حسب المخزن والنوع")
        self.check = QLabel()
        self.check.setTextFormat(Qt.PlainText)
        self.check.setWordWrap(True)
        layout = self.table.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.table) + 1, self.check)

    def _clear_result(self):
        super()._clear_result()
        self.legend.clear()
        self.check.clear()
        self.export_button.setEnabled(False)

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
            messages.show_error(self, "تعذّر عرض الأرصدة", exc)
            return
        self.page = 1
        self.update_extra_buttons()
        self.bars.warehouses = self.result["warehouses"]
        colors = [f'<span style="color:{warehouse_color(i)}">■</span> {escape(w["name"])}'
                  for i, w in enumerate(self.bars.warehouses)]
        self.legend.setText("<b>نصيب كل مخزن من رصيد الصنف</b>   " + "   ".join(colors))
        self.legend.setMinimumWidth(self.legend.sizeHint().width())
        self.refresh_list()

    @staticmethod
    def format_cell(key, value, row):
        if key == "name":
            return f"{row['code']}   {value}" if "code" in row else value
        if key == "unit":
            return value
        if key in ("ending", "invoice", "statement"):
            return qty(value)
        if row.get("total"):
            return ""
        if key == "distribution":
            if row["negative"]:
                return "فيه رصيد سالب · راجع التفاصيل"
            return "" if row["ending"] else "—"
        if key == "percent":
            return f"{value:.1f}%" if value is not None else "—"
        return value or "—"

    def refresh_list(self):
        if not self._ready or not self.result or not self._stock_access():
            return
        res = self.result
        count = len(res["rows"])
        pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(max(1, self.page), pages)
        start = (self.page - 1) * PAGE_SIZE
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.export_button.setEnabled(bool(count) and self.can("export"))
        self._apply_columns()
        show_bars = "distribution" in self.shown_keys()
        self.legend_scroll.setVisible(bool(count) and show_bars)
        table = self.table
        table.set_rows(res["rows"][start:start + PAGE_SIZE] + res["totals"])
        head = table.horizontalHeader()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.Interactive if show_bars else QHeaderView.Stretch)
        head.setSectionResizeMode(2, QHeaderView.Stretch)
        for j, minimum, maximum in ((0, 260, 360), (1, 85, 140), (3, 165, 260), (4, 90, 120), (5, 130, 220)):
            table.setColumnWidth(j, min(maximum, max(minimum, table.sizeHintForColumn(j) + 20)))
        self._style_rows(table)
        for key, label in self.cards.items():
            if key == "count":
                label.setText(f"{count:,}")
                continue
            parts = [f"{ltr(qty(t[key]))} {t['unit']}" for t in res["totals"]]
            text = "  ·  ".join(parts) or "—"
            label.setToolTip("\n".join(parts))
            label.setText(text if len(text) < 28 else f"الإجماليات حسب الوحدة ({len(parts)})")
        self.check.setVisible(bool(count))
        status = "✓ الأرصدة مطابقة لحركة الأصناف" if res["balanced"] else "فرق في الأرصدة"
        equations = [t["unit"] + "  " + ltr(f"{qty(t['real'])} + {qty(t['virtual'])} = {qty(t['ending'])}")
                     for t in res["totals"]]
        self.check.setToolTip("\n".join(equations))
        self.check.setText(status + ("   " + "   ".join(equations) if len(equations) <= 4 else ""))
        self.check.setStyleSheet(f"color:{GREEN if res['balanced'] else RED};font-weight:bold;padding:5px;")
        note = f"{count:,} صنف   •   صفحة {self.page} من {pages}   •   الإجماليات لكل الصفحات"
        if count:
            note += "   •   اضغط على الصنف لتفاصيل المخازن"
        elif res["scope"]["item"] and res["scope"]["unit"]:
            note = "وحدة الصنف مختلفة عن الوحدة المختارة. اختار كل الوحدات أو غيّر الصنف."
        else:
            note = "مفيش أصناف مطابقة للفلاتر"
        self.count_label.setText(note)

    @staticmethod
    def _style_rows(table):
        for i, row in enumerate(table.rows):
            for j, (key, _) in enumerate(table.columns):
                cell = table.item(i, j)
                cell.setToolTip(cell.text())
                if j == 0:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                if row.get("total"):
                    cell.setBackground(QColor("#142947"))
                    cell.setForeground(QColor("white"))
                elif key == "name":
                    cell.setBackground(QColor("white"))
                    cell.setForeground(QColor("#1559A2" if "code" in row else NAVY))
                elif key == "ending":
                    cell.setBackground(QColor("#E5F6EB"))
                    cell.setForeground(QColor(GREEN))
                negative = key in ("ending", "invoice", "statement") and row[key] < 0
                if not row.get("total") and (negative or (key == "distribution" and row["negative"])):
                    cell.setForeground(QColor(RED))
                if row.get("total") or key == "ending":
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)

    def _click(self, i, column):
        if not self._stock_access():
            return
        row = self.table.rows[i]
        if row.get("total"):
            return
        try:
            rows = self.service.details(self.result, row)
        except Exception as exc:
            messages.show_error(self, "تعذّر عرض التفاصيل", exc)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{row['code']} · {row['name']} · {row['unit']}")
        dialog.resize(760, 400)
        layout = QVBoxLayout(dialog)
        title = QLabel(f"{row['code']}   ·   {row['name']}")
        title.setTextFormat(Qt.PlainText)
        title.setWordWrap(True)
        title.setStyleSheet(f"color:{NAVY};font-weight:bold;font-size:18px;")
        layout.addWidget(title)
        scope = self.result["scope"]
        layout.addWidget(QLabel(f"الأرصدة في {scope['end']:%d/%m/%Y}   •   "
                                f"{KINDS.get(scope['kind'], 'فاتورة وبيان')}   •   {row['unit']}"))
        table = DataTable([("name", "المخزن"), *KINDS.items(), ("ending", "الإجمالي")],
                          formatter=self.format_cell)
        table.set_rows(rows)
        table.horizontalHeader().setStretchLastSection(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setDefaultSectionSize(36)
        self._style_rows(table)
        layout.addWidget(table)
        close = QPushButton("إغلاق")
        close.setStyleSheet(CHIP_STYLE)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def export_excel(self):
        owner = self.export_owner()
        if not self.can("export") or not self.result or not self.result["rows"]:
            return
        title = f"{self.TITLE} {self.result['scope']['end']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        columns = []
        for key, caption in self.shown_columns():
            if key == "distribution":
                columns.extend((w["id"], w["name"]) for w in self.result["warehouses"])
            else:
                columns.append((key, caption))

        def excel_value(key, value, row):
            if isinstance(key, int):
                return quantity(row, key)
            if key == "ending":
                return value
            return self.format_cell(key, value, row)

        try:
            rows = self.result["rows"] + self.result["totals"]
            export_rows_to_excel(Path(path), self.TITLE, columns, rows, excel_value,
                                 before_save=self.export_guard(owner))
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّر التقرير بكل الصفحات والأعمدة الظاهرة.")
