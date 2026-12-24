"""المرحلة ١٢ · أعلى الأصناف صرفاً · النموذج الأول «ترتيب الكميات»."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QVBoxLayout

from app.printing.top_issued_items import top_issued_items_pdf
from app.services.errors import BusinessError
from app.services.top_issued_items_service import AMOUNTS, SOURCES, TopIssuedItemsService
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, ltr
from app.ui.screens.ranked_stock_report_base import RankedStockReportBase, write_ranking
from app.ui.screens.stock_report_base import NAVY, StockPrintMixin, qty


def write_excel(path, result, columns):
    summary = [("unit", "الوحدة"), ("count", "عدد الأصناف"), ("sale", "بيع"), ("issue", "صرف وهمي"),
               ("quantity", "إجمالي المنصرف"), ("shown_count", "عدد المعروض"), ("shown_qty", "المنصرف المعروض"),
               ("share", "نسبة المعروض"), ("start", "من"), ("end", "إلى")]

    def summary_row(g):
        return dict(g, shown_count=len(g["rows"]), shown_qty=g["shown"]["quantity"],
                    share=g["shown"]["share"], start=result["scope"]["date_from"], end=result["scope"]["date_to"])

    write_ranking(path, result, columns, "أعلى الأصناف صرفاً", summary, summary_row)


class TopIssuedItemsScreen(StockPrintMixin, RankedStockReportBase):
    DATE_FILTERS = True
    render_pdf = staticmethod(top_issued_items_pdf)
    TARGET = "top_issued_items"
    TITLE = "أعلى الأصناف صرفاً"
    ICON = "📦"
    LIST_TITLE = "ترتيب الكميات لكل وحدة أساسية · بيع وصرف وهمي قبل المرتجعات"
    COLUMNS = [("rank", "الترتيب"), ("item", "كود الصنف / الاسم"), ("sale", "بيع"),
               ("issue", "صرف وهمي"), ("quantity", "إجمالي المنصرف"), ("share", "نسبة الصرف")]
    SOURCE_OPTIONS = SOURCES
    REPORT_CARDS = (("count", "عدد الأصناف", NAVY), ("sale", "كمية البيع", NAVY),
                    ("issue", "الصرف الوهمي", NAVY), ("ending", "إجمالي المنصرف", GREEN))

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or TopIssuedItemsService(), parent, prefs, today)

    def reset(self):
        self._ready = False
        self.source_combo.setCurrentIndex(0)
        self.unit_combo.setCurrentIndex(0)
        self.limit_combo.setCurrentIndex(1)
        super().reset()

    def print_scope(self):
        source = self.source_combo.currentText() if self.source_combo.currentData() else "بيع وصرف وهمي"
        limit = self.limit_combo.currentText() if self.limit_combo.currentData() else "كل المراتب"
        return *super().print_scope(), source, self.unit_combo.currentText(), limit

    def filters(self):
        return dict(date_from=_pydate(self.from_edit.date()), date_to=_pydate(self.to_edit.date()),
                    warehouse_id=self.warehouse_combo.currentData(), stock_kind=self.stock_combo.currentData(),
                    item_id=self.item_edit.currentData() or None, unit_id=self.unit_combo.currentData(),
                    source=self.source_combo.currentData(), limit=self.limit_combo.currentData())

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

    def run(self):
        if not self.prepare_report_dates():
            self._clear_result()
            return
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

    def refresh_list(self):
        if not self._render_page(PAGE_SIZE):
            return
        self.update_extra_buttons()
        result = self.result
        count = len(result["rows"])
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

    def _details(self, index, column):
        if column != 1 or not self.result:
            return
        if not self.can_view_now():
            self._clear_result()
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
        owner = self.export_owner()
        if not self.result or not self.result["rows"] or not self.can("view") or not self.can("export"):
            return
        scope = self.result["scope"]
        title = f"{self.TITLE} {scope['date_from']:%d-%m-%Y} — {scope['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", title + ".xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("view") or not self.can("export"):
            return
        try:
            columns = self.shown_columns()
            columns.insert(2, ("unit", "الوحدة"))
            with self.export_file(path, owner) as staged:
                write_excel(str(staged), self.result, columns)
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّرت كل الصفحات وإجماليات الفترة لكل وحدة.")
