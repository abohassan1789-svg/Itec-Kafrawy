"""المرحلة ١٢ · أعلى الأصناف صرفاً · النموذج الأول «ترتيب الكميات»."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QStyledItemDelegate, QVBoxLayout,
)

from app.services.errors import BusinessError
from app.services.top_issued_items_service import AMOUNTS, SOURCES, TopIssuedItemsService
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, ltr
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


def write_excel(path, result, columns):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    details = book.active
    details.title = "أعلى الأصناف صرفاً"
    totals = book.create_sheet("إجماليات الفترة")
    summary = [("unit", "الوحدة"), ("count", "عدد الأصناف"), ("sale", "بيع"), ("issue", "صرف وهمي"),
               ("quantity", "إجمالي المنصرف"), ("shown_count", "عدد المعروض"), ("shown_qty", "المنصرف المعروض"),
               ("share", "نسبة المعروض"), ("start", "من"), ("end", "إلى")]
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
            if row.get("total"):
                cell.font = Font(bold=True, color="145B34")
                cell.fill = PatternFill("solid", fgColor="E7F7EC")

    i = 2
    for n, g in enumerate(result["groups"], 2):
        for row in [*g["rows"], g["shown"]]:
            write(details, i, columns, row)
            i += 1
        write(totals, n, summary, dict(g, shown_count=len(g["rows"]), shown_qty=g["shown"]["quantity"],
                                       share=g["shown"]["share"], start=result["scope"]["date_from"],
                                       end=result["scope"]["date_to"]))
    book.save(path)


class TopIssuedItemsScreen(StockReportBase):
    TARGET = "top_issued_items"
    TITLE = "أعلى الأصناف صرفاً"
    ICON = "📦"
    LIST_TITLE = "ترتيب الكميات لكل وحدة أساسية · بيع وصرف وهمي قبل المرتجعات"
    COLUMNS = [("rank", "الترتيب"), ("item", "كود الصنف / الاسم"), ("sale", "بيع"),
               ("issue", "صرف وهمي"), ("quantity", "إجمالي المنصرف"), ("share", "نسبة الصرف")]
    LOCKED_COLUMNS = ("rank", "item", "quantity")
    MONEY_START = 2
    REPORT_CARDS = (("count", "عدد الأصناف", NAVY), ("sale", "كمية البيع", NAVY),
                    ("issue", "الصرف الوهمي", NAVY), ("ending", "إجمالي المنصرف", GREEN))

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or TopIssuedItemsService(), parent, prefs, today)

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
        for code, name in SOURCES.items():
            self.source_combo.addItem(name, code)
        for size, name in ((5, "أعلى ٥"), (10, "أعلى ١٠"), (None, "كل الأصناف")):
            self.limit_combo.addItem(name, size)
        self.limit_combo.setCurrentIndex(1)
        for label, combo in (("الحركة", self.source_combo), ("الوحدة", self.unit_combo),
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
            (self.warehouse_combo, "كل المخازن", [(w["id"], w["name"]) for w in warehouses]),
            (self.unit_combo, "كل الوحدات", sorted(units.items(), key=lambda pair: pair[1])),
        ):
            current = combo.currentData()
            combo.clear()
            combo.addItem(title, None)
            for key, name in choices:
                combo.addItem(name, key)
            combo.setCurrentIndex(max(0, combo.findData(current)))

    def reset(self):
        self._ready = False
        self.source_combo.setCurrentIndex(0)
        self.unit_combo.setCurrentIndex(0)
        self.limit_combo.setCurrentIndex(1)
        super().reset()

    def filters(self):
        return dict(date_from=_pydate(self.from_edit.date()), date_to=_pydate(self.to_edit.date()),
                    warehouse_id=self.warehouse_combo.currentData(), stock_kind=self.stock_combo.currentData(),
                    item_id=self.item_edit.currentData() or None, unit_id=self.unit_combo.currentData(),
                    source=self.source_combo.currentData(), limit=self.limit_combo.currentData())

    def _configure_table(self):
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setItemDelegateForColumn(5, ShareDelegate(self.table))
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

    @staticmethod
    def format_cell(key, value, row):
        if value is None:
            return ""
        if key in AMOUNTS:
            return ltr(qty(value)) if value or row.get("total") else "—"
        if key == "share":
            return ltr(f"{value:.1%}")
        if key == "movement_date":
            return value.strftime("%d/%m/%Y")
        return str(value)

    def _clear_result(self):
        self.table.clearSpans()
        super()._clear_result()
        self.note.clear()
        self.export_button.setEnabled(False)

    def run(self):
        if not self._ready:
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
            messages.show_error(self, "تعذّر عرض التقرير", exc)
            return
        self.page = 1
        self.refresh_list()

    def _page_rows(self, start):
        rows = []
        offset = 0
        for g in self.result["groups"]:
            group = g["rows"]
            first = max(0, start-offset)
            last = min(len(group), start+PAGE_SIZE-offset)
            offset += len(group)
            if first >= last:
                continue
            share = ltr(f"{g['shown']['share']:.1%}")
            title = (f"{g['unit']}    •    {len(group):,} من {g['count']:,}    •    {share} من كمية الوحدة"
                     f"    •    إجمالي الفترة {qty(g['quantity'])} {g['unit']}")
            rows.append(dict(group=True, rank=title))
            rows.extend(group[first:last])
            rows.append(g["shown"])
        return rows

    def refresh_list(self):
        if not self._ready or not self.result:
            return
        if not self.can("view"):
            self._clear_result()
            return
        result = self.result
        count = len(result["rows"])
        pages = max(1, (count + PAGE_SIZE - 1)//PAGE_SIZE)
        self.page = min(max(1, self.page), pages)
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.export_button.setEnabled(bool(count) and self.can("export"))
        self._apply_columns()
        self._fill_table(self._page_rows((self.page-1)*PAGE_SIZE))
        self.cards["count"].setText(f"{result['count']:,}")
        for key in AMOUNTS:
            label = self.cards["ending" if key == "quantity" else key]
            values = [f"{qty(g[key])} {g['unit']}" for g in result["groups"]]
            text = "  ·  ".join(values)
            label.setToolTip("\n".join(values))
            if len(text) > 25 and len(values) <= 3:
                text = "\n".join(values)
            label.setText((text or "—") if len(values) <= 3 else f"حسب الوحدة ({len(values)})")
        if not count:
            self.note.setText("مفيش صرف مطابق. غيّر الفلاتر أو اضغط إعادة ضبط.")
        elif len(result["groups"]) > 3:
            self.note.setText("مرّر على كل بطاقة لعرض إجمالي الفترة لكل وحدة  •  النسب من كل النتائج المطابقة")
        else:
            self.note.setText("البطاقات والنسب لكل النتائج قبل تحديد أعلى الأصناف  •  الإجماليات تشمل كل الصفحات")
        self.count_label.setText(f"صفحة {self.page} من {pages}   •   {count:,} صنف معروض   •   اضغط على الصنف لمراجعة المستندات"
                                 if count else "")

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

    def _details(self, index, column):
        if column != 1 or not self.result or not self.can("view"):
            return
        row = self.table.rows[index]
        if "item_id" not in row:
            return
        dialog = QDialog(self)
        dialog.resize(890, 495)
        dialog.setWindowTitle(row["item"])
        layout = QVBoxLayout(dialog)
        scope = self.result["scope"]
        layout.addWidget(QLabel(f"مستندات الصرف    •    {scope['date_from']:%d/%m/%Y} — {scope['date_to']:%d/%m/%Y}"))
        table = DataTable([("movement_date", "التاريخ"), ("source_no", "المستند"), ("warehouse", "المخزن"),
                           ("kind", "النوع"), ("activity", "الحركة"), ("quantity", "الكمية")], formatter=self.format_cell)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(table, 1)
        footer = QHBoxLayout()
        layout.addLayout(footer)
        info = QLabel()
        info.setTextFormat(Qt.PlainText)
        footer.addWidget(info, 1)
        previous, following, close = QPushButton("السابق"), QPushButton("التالي"), QPushButton("إغلاق")
        for button in (previous, following, close):
            button.setStyleSheet(CHIP_STYLE)
            footer.addWidget(button)
        page = 1

        def show_page(n):
            nonlocal page
            try:
                result = self.service.details(self.result, row["item_id"], n, PAGE_SIZE)
                if result["total"] != row["quantity"]:
                    raise BusinessError("حركات الصنف اتغيّرت. حدّث التقرير.")
            except Exception as exc:
                dialog.reject()
                messages.show_error(self, "تعذّر عرض المستندات", exc)
                return False
            page = n
            table.set_rows(result["rows"])
            info.setText(f"الإجمالي {qty(result['total'])} {row['unit']}   •   صفحة {n} من {result['pages']}")
            previous.setEnabled(n > 1)
            following.setEnabled(n < result["pages"])
            return True

        previous.clicked.connect(lambda: show_page(page-1))
        following.clicked.connect(lambda: show_page(page+1))
        close.clicked.connect(dialog.accept)
        if show_page(1):
            dialog.exec()
        dialog.deleteLater()

    def export_excel(self):
        if not self.result or not self.result["rows"] or not self.can("view") or not self.can("export"):
            return
        scope = self.result["scope"]
        title = f"{self.TITLE} {scope['date_from']:%d-%m-%Y} — {scope['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", title + ".xlsx", "Excel (*.xlsx)")
        if not path or not self.can("view") or not self.can("export"):
            return
        try:
            columns = self.shown_columns()
            columns.insert(2, ("unit", "الوحدة"))
            write_excel(path, self.result, columns)
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّرت كل الصفحات وإجماليات الفترة لكل وحدة.")
