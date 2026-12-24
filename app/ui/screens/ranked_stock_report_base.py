"""الفلاتر والترتيب حسب الوحدة وشريط النسبة المشترك بين تقارير المخزون."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QBoxLayout, QComboBox, QHBoxLayout, QHeaderView, QLabel, QStyledItemDelegate

from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import ltr
from app.ui.screens.stock_report_base import NAVY, StockReportBase, qty


class ShareDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        row = self.parent().rows[index.row()]
        if "item_id" not in row:
            return
        rect = option.rect
        width = rect.width() - 85
        if width > 10:
            track = QRect(rect.right() - width - 10, rect.center().y() - 4, width, 8)
            painter.fillRect(track, QColor("#DFE8EE"))
            track.setLeft(track.right() + 1 - round(width * row["share"]))
            painter.fillRect(track, QColor(GREEN))


def write_ranking(path, result, columns, title, summary, summary_row):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    details = book.active
    details.title = title
    totals = book.create_sheet("إجماليات الفترة")
    for sheet, titles in ((details, columns), (totals, summary)):
        sheet.sheet_view.rightToLeft = True
        sheet.freeze_panes = "B2"
        for j, (key, label) in enumerate(titles, 1):
            cell = sheet.cell(1, j, label)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="137A38")
            sheet.column_dimensions[get_column_letter(j)].width = 45 if key == "item" else 21

    def write(sheet, i, titles, row):
        for j, (key, _) in enumerate(titles, 1):
            cell = sheet.cell(i, j, row.get(key))
            if isinstance(cell.value, str):
                cell.data_type = "s"
            if key == "share":
                cell.number_format = "0.0%"
            if key == "value":
                cell.number_format = "#,##0.00"
            if row.get("total"):
                cell.font = Font(bold=True, color="145B34")
                cell.fill = PatternFill("solid", fgColor="E7F7EC")

    i = 2
    for n, g in enumerate(result["groups"], 2):
        for row in [*g["rows"], g["shown"]]:
            write(details, i, columns, row)
            i += 1
        write(totals, n, summary, summary_row(g))
    book.save(path)


class RankedStockReportBase(StockReportBase):
    LOCKED_COLUMNS = ("rank", "item", "quantity")
    MONEY_START = 2
    WAREHOUSE_LABEL = "كل المخازن"
    GROUP_LABEL = "إجمالي الفترة"
    SOURCE_LABEL = "الحركة"
    SOURCE_OPTIONS = {}
    CLICK_HINT = "اضغط على الصنف لمراجعة المستندات"

    def _add_warehouses(self, row):
        self.filters_layout = row
        self.primary = QHBoxLayout()
        row.addLayout(self.primary, 6)
        super()._add_warehouses(self.primary)

    def _add_item_filters(self, row):
        super()._add_item_filters(self.primary)
        extra = QHBoxLayout()
        row.addLayout(extra, 5)
        self.source_combo, self.unit_combo, self.limit_combo = QComboBox(), QComboBox(), QComboBox()
        self.source_combo.addItem("الكل", None)
        for code, name in self.SOURCE_OPTIONS.items():
            self.source_combo.addItem(name, code)
        for size, name in ((5, "أعلى ٥"), (10, "أعلى ١٠"), (None, "كل الأصناف")):
            self.limit_combo.addItem(name, size)
        self.limit_combo.setCurrentIndex(1)
        for label, combo in ((self.SOURCE_LABEL, self.source_combo), ("الوحدة", self.unit_combo),
                             ("الترتيب", self.limit_combo)):
            extra.addWidget(QLabel(label))
            extra.addWidget(combo, 1)
            combo.currentIndexChanged.connect(self.run)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "filters_layout"):
            compact = event.size().width() < 1260
            self.filters_layout.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)

    def _load_options(self, warehouses):
        units = {r["unit_id"]: r["unit"] for r in self.items}
        for combo, title, choices in (
            (self.warehouse_combo, self.WAREHOUSE_LABEL, [(w["id"], w["name"]) for w in warehouses]),
            (self.unit_combo, "كل الوحدات", sorted(units.items(), key=lambda pair: pair[1])),
        ):
            current = combo.currentData()
            combo.clear()
            combo.addItem(title, None)
            for key, name in choices:
                combo.addItem(name, key)
            combo.setCurrentIndex(max(0, combo.findData(current)))

    def _configure_table(self):
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setItemDelegateForColumn(self.column_keys().index("share"), ShareDelegate(self.table))
        self.table.cellClicked.connect(self._details)
        head = self.table.horizontalHeader()
        head.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:6px;}}")
        head.setMinimumSectionSize(76)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setStyleSheet(f"color:{NAVY};background:#EAF6EF;padding:5px;font-weight:bold;")
        layout = self.table.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.table)+1, self.note)

    def _clear_result(self):
        self.table.clearSpans()
        super()._clear_result()
        self.note.clear()
        self.export_button.setEnabled(False)

    def _page_rows(self, start, page_size):
        rows = []
        offset = 0
        for g in self.result["groups"]:
            group = g["rows"]
            first = max(0, start-offset)
            last = min(len(group), start+page_size-offset)
            offset += len(group)
            if first >= last:
                continue
            share = ltr(f"{g['shown']['share']:.1%}")
            title = (f"{g['unit']}    •    {len(group):,} من {g['count']:,}    •    {share} من كمية الوحدة"
                     f"    •    {self.GROUP_LABEL} {qty(g['quantity'])} {g['unit']}")
            rows.append(dict(group=True, rank=title))
            rows.extend(group[first:last])
            rows.append(g["shown"])
        return rows

    def _render_page(self, page_size):
        if not self._ready or not self.result:
            return
        if not self.can_view_now():
            self._clear_result()
            return
        result = self.result
        count = len(result["rows"])
        pages = max(1, (count + page_size - 1)//page_size)
        self.page = min(max(1, self.page), pages)
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.export_button.setEnabled(bool(count) and self.can("export"))
        self._apply_columns()
        self._fill_table(self._page_rows((self.page-1)*page_size, page_size))
        self.cards["count"].setText(f"{result['count']:,}")
        self.count_label.setText(f"صفحة {self.page} من {pages}   •   {count:,} صنف معروض   •   {self.CLICK_HINT}"
                                 if count else "")
        return True

    def _fill_table(self, rows):
        table = self.table
        table.clearSpans()
        table.set_rows(rows)
        head = table.horizontalHeader()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(QHeaderView.Stretch)
        head.setSectionResizeMode(0, QHeaderView.Fixed)
        head.resizeSection(0, 80)
        head.setSectionResizeMode(1, QHeaderView.Interactive)
        head.resizeSection(1, min(375, max(250, table.sizeHintForColumn(1)+14)))
        for i, row in enumerate(rows):
            if row.get("group"):
                table.setSpan(i, 0, 1, len(self.COLUMNS))
                table.item(i, 0).setBackground(QColor("#E7EFF7"))
                table.item(i, 0).setForeground(QColor(NAVY))
                continue
            for j, (key, _) in enumerate(self.COLUMNS):
                cell = table.item(i, j)
                cell.setToolTip(cell.text())
                font = cell.font()
                if row.get("total"):
                    cell.setBackground(QColor(NAVY))
                    cell.setForeground(QColor("white"))
                    font.setBold(True)
                elif key == "item":
                    font.setUnderline(True)
                    cell.setForeground(QColor(NAVY))
                elif key == "quantity":
                    cell.setBackground(QColor("#E7F7EC"))
                    cell.setForeground(QColor(GREEN))
                    font.setBold(True)
                elif key == "share":
                    cell.setTextAlignment(Qt.AlignAbsolute | Qt.AlignLeft | Qt.AlignVCenter)
                elif key == "rank" and row["rank"] == 1:
                    cell.setBackground(QColor(GREEN))
                    cell.setForeground(QColor("white"))
                    font.setBold(True)
                cell.setFont(font)
