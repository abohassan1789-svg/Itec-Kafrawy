"""الأصناف الراكدة · ترتيب عمر الرصيد ومراجعة مستندات الصنف."""
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QSpinBox, QVBoxLayout,
)

from app.printing.stagnant_items import stagnant_items_pdf
from app.services.stagnant_items_service import STATES, StagnantItemsService
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.cost_panel import cost_text
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.ranked_stock_report_base import RankedStockReportBase, write_ranking
from app.ui.screens.stock_report_base import NAVY, RED, StockPrintMixin, qty


class StagnantItemsScreen(StockPrintMixin, RankedStockReportBase):
    DATE_FILTERS = True
    render_pdf = staticmethod(stagnant_items_pdf)
    TARGET = "stagnant_items"
    TITLE = "الأصناف الراكدة"
    ICON = "📦"
    LIST_TITLE = "الأطول ركوداً لكل وحدة أساسية · من آخر بيع أو صرف وهمي أو بداية الرصيد الحالي، أيهما أحدث"
    WAREHOUSE_LABEL = "كل المخازن الحقيقية"
    GROUP_LABEL = "الكمية الراكدة"
    SOURCE_LABEL = "الحالة"
    SOURCE_OPTIONS = STATES
    COLUMNS = [("rank", "الترتيب"), ("item", "كود الصنف / الاسم"), ("last_issue", "آخر صرف"),
               ("since", "بداية الركود"), ("days", "أيام الركود"), ("quantity", "الرصيد"),
               ("value", "القيمة بالجنيه"), ("share", "نسبة الكمية")]
    DEFAULT_COLUMNS = ("rank", "item", "last_issue", "days", "quantity", "value", "share")
    REPORT_CARDS = (("count", "الأصناف الراكدة", NAVY), ("never", "لم تُصرف من قبل", NAVY),
                    ("quantity", "الكمية الراكدة", NAVY), ("value", "قيمة الراكد بالجنيه", GREEN))

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or StagnantItemsService(), parent, prefs, today)

    def add_list_filters(self, layout):
        dates = QHBoxLayout()
        dates.addWidget(QLabel("الرصيد في"))
        self.to_edit = DateEdit(_qdate(self.today))
        self.to_edit.setCalendarPopup(True)
        self.to_edit.setDisplayFormat("dd/MM/yyyy")
        self.to_edit.setLayoutDirection(Qt.LeftToRight)
        self.to_edit.dateChanged.connect(self.run)
        dates.addWidget(self.to_edit, 1)
        dates.addWidget(QLabel("بدون صرف لمدة"))
        self.days_edit = QSpinBox()
        self.days_edit.setRange(1, 36500)
        self.days_edit.setValue(90)
        self.days_edit.setKeyboardTracking(False)
        self.days_edit.valueChanged.connect(self.run)
        dates.addWidget(self.days_edit)
        dates.addWidget(QLabel("يوم أو أكتر"))
        self.shortcuts = {}
        for days in (30, 60, 90, 180):
            button = QPushButton(f"{days} يوم")
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda checked=False, d=days: self.days_edit.setValue(d))
            dates.addWidget(button)
            self.shortcuts[days] = button
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        dates.addWidget(reset)
        layout.insertLayout(0, dates)
        filters = QHBoxLayout()
        self._add_warehouses(filters)
        self._add_item_filters(filters)
        layout.insertLayout(1, filters)
        layout.insertLayout(2, self._cards_row(self.REPORT_CARDS))

    def reset(self):
        self._ready = False
        try:
            self.to_edit.setDate(_qdate(self.today))
            self.days_edit.setValue(90)
            self.item_edit.set_value(0)
            for combo in (self.warehouse_combo, self.stock_combo, self.source_combo, self.unit_combo):
                combo.setCurrentIndex(0)
            self.limit_combo.setCurrentIndex(1)
        finally:
            self._ready = True
        self.run()

    def print_scope(self):
        state = self.source_combo.currentText() if self.source_combo.currentData() else "كل الحالات"
        limit = self.limit_combo.currentText() if self.limit_combo.currentData() else "كل المراتب"
        return *super().print_scope(), state, self.unit_combo.currentText(), limit

    def _make_print_request(self):
        request = super()._make_print_request()
        return replace(request, scope_permissions=((self.service.SHOW_COST, self.service.can_show_cost()),))

    def filters(self):
        return dict(date_to=_pydate(self.to_edit.date()), days=self.days_edit.value(),
                    warehouse_id=self.warehouse_combo.currentData(), stock_kind=self.stock_combo.currentData(),
                    item_id=self.item_edit.currentData() or None, unit_id=self.unit_combo.currentData(),
                    state=self.source_combo.currentData(), limit=self.limit_combo.currentData())

    def auto_hidden_columns(self):
        return set() if self.result and self.result["show_cost"] and self.service.can_show_cost() else {"value"}

    def _clear_result(self):
        super()._clear_result()
        self.cards["value"].parentWidget().hide()
        self._apply_columns()

    @staticmethod
    def format_cell(key, value, row):
        if value is None:
            return "لم يُصرف" if key == "last_issue" and "item_id" in row else ""
        if key in ("last_issue", "since", "movement_date"):
            return value.strftime("%d/%m/%Y")
        if key in ("quantity", "qty", "received", "issued", "after_qty"):
            return ltr(qty(value)) if value or key == "after_qty" else "—"
        if key == "value":
            return ltr(f"{value:,.2f}")
        if key == "share":
            return ltr(f"{value:.1%}")
        return str(value)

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
            messages.show_error(self, "تعذّر عرض الأصناف الراكدة", exc)
            return
        self.page = 1
        self.refresh_list()

    def _access(self):
        if not self.result:
            return False
        if not self.can_view_now():
            self._clear_result()
            return False
        if self.result["show_cost"] and not self.service.can_show_cost():
            self.run()
        return self.result is not None

    def refresh_list(self):
        if not self._ready or not self._access():
            return
        show_cost = self.result["show_cost"]
        self.CLICK_HINT = "اضغط على الصنف لمراجعة " + ("الأسعار والمستندات" if show_cost else "المستندات")
        if not self._render_page(PAGE_SIZE):
            return
        self.update_extra_buttons()
        result = self.result
        self.cards["never"].setText(f"{result['never']:,}")
        values = [f"{qty(g['quantity'])} {g['unit']}" for g in result["groups"]]
        text = "  ·  ".join(values)
        if len(text) > 25:
            text = "\n".join(values) if len(values) <= 3 else f"حسب الوحدة ({len(values)})"
        self.cards["quantity"].setText(text or "—")
        self.cards["quantity"].setToolTip("\n".join(values))
        self.cards["value"].parentWidget().setVisible(show_cost)
        self.cards["value"].setText(self.format_cell("value", result["value"], {}) if show_cost else "")
        if not result["count"]:
            self.note.setText("مفيش أصناف راكدة بالشروط دي. جرّب مدة أقل أو غيّر الفلاتر.")
        else:
            self.note.setText("البطاقات والنسب لكل الأرصدة الراكدة قبل تحديد العدد  •  الترتيب بالأيام داخل كل وحدة"
                              + ("  •  القيمة = الكمية × سعر التكلفة" if show_cost else ""))
        for i, row in enumerate(self.table.rows):
            if "item_id" in row:
                self.table.item(i, 4).setToolTip(f"بداية الركود {row['since']:%d/%m/%Y}  •  "
                                                 f"بداية الرصيد الحالي {row['started']:%d/%m/%Y}")

    def _price_table(self, row):
        """سطر لكل سعر تكلفة على الصنف (كل المخازن في نطاق التقرير) وإجماليهم = سطر الصنف في الشاشة."""
        costs = {p["cost"] for p in row["prices"]}
        table = DataTable([("kind", "النوع"), ("cost", "سعر التكلفة"), ("qty", "الكمية"), ("value", "القيمة بالجنيه")],
                          formatter=lambda key, value, r: cost_text(value, costs) if key == "cost" and value is not None
                          else self.format_cell(key, value, r))
        table.set_rows([*row["prices"], dict(kind="الإجمالي", total=True, qty=row["quantity"], value=row["value"])])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for i, price in enumerate(table.rows):
            for j in range(table.columnCount()):
                if price.get("total"):
                    table.item(i, j).setBackground(QColor(NAVY))
                    table.item(i, j).setForeground(QColor("white"))
                elif j > 1 and price["qty"] < 0:
                    table.item(i, j).setForeground(QColor(RED))
        shown = min(len(table.rows), 6)                 # الباقي بالتمرير عشان المستندات تفضل ظاهرة
        table.setFixedHeight(table.horizontalHeader().sizeHint().height() + sum(map(table.rowHeight, range(shown))) + 4)
        return table

    def _details(self, index, column):
        item_id = self.table.rows[index].get("item_id") if column == 1 else None
        if item_id is None or not self._access():
            return
        # ``_access`` ممكن تعيد التقرير من أول صفحة: نفس الصنف مش نفس رقم السطر.
        row = next((r for r in self.result["rows"] if r["item_id"] == item_id), None)
        if row is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(row["item"])
        dialog.resize(970, 490)
        layout = QVBoxLayout(dialog)
        last = row["last_issue"]
        last_text = last.strftime("%d/%m/%Y") if last else "لم يُصرف"
        title = QLabel(f"آخر صرف  {last_text}    •    بداية الرصيد الحالي  {row['started']:%d/%m/%Y}"
                       f"    •    بداية الركود  {row['since']:%d/%m/%Y}    •    {row['days']:,} يوم")
        title.setWordWrap(True)
        title.setStyleSheet(f"background:{NAVY};color:white;font-weight:bold;padding:9px;")
        layout.addWidget(title)
        prices = [QLabel("أسعار التكلفة"), self._price_table(row), QLabel("المستندات")] if "prices" in row else []
        for widget in prices:
            layout.addWidget(widget)
        if prices:
            dialog.resize(970, min(650, 490 + 40 + prices[1].height()))
        columns = [("movement_date", "التاريخ"), ("source_no", "المستند"), ("activity", "الحركة"),
                   ("warehouse", "المخزن"), ("kind", "النوع"), ("received", "وارد"),
                   ("issued", "منصرف"), ("after_qty", "الرصيد")]
        table = DataTable(columns, formatter=self.format_cell)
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
            except Exception as exc:
                dialog.reject()
                messages.show_error(self, "تعذّر عرض المستندات", exc)
                return False
            page = n
            allowed = self.service.can_show_cost()      # بعد ``details`` لأنها بتراجع الصلاحيات من القاعدة
            for widget in prices:
                widget.setVisible(allowed)
            table.set_rows(result["rows"])
            for i in range(table.rowCount()):
                for j in range(table.columnCount()):
                    table.item(i, j).setToolTip(table.item(i, j).text())
            day = self.result["scope"]["date_to"]
            info.setText(f"الرصيد في {day:%d/%m/%Y}   {qty(result['balance'])} {row['unit']}"
                         f"    •    صفحة {n} من {result['pages']}")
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
        if not self._access() or not self.can("export") or not self.result["rows"]:
            return
        scope = self.result["scope"]
        title = f"{self.TITLE} {scope['date_to']:%d-%m-%Y} - {scope['days']} يوم"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", title + ".xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self._access() or not self.can("export") or not self.result["rows"]:
            return
        columns = self.shown_columns()
        columns.insert(2, ("unit", "الوحدة"))
        summary = [("unit", "الوحدة"), ("count", "عدد الأصناف"), ("quantity", "الكمية الراكدة"),
                   ("shown_count", "عدد المعروض"), ("shown_qty", "الرصيد المعروض"), ("share", "نسبة المعروض"),
                   ("date_to", "الرصيد في"), ("days", "الحد بالأيام")]
        if "value" in self.shown_keys():
            summary.append(("value", "القيمة بالجنيه"))

        def summary_row(g):
            return dict(g, shown_count=len(g["rows"]), shown_qty=g["shown"]["quantity"],
                        share=g["shown"]["share"], date_to=scope["date_to"], days=scope["days"])

        try:
            with self.export_file(path, owner, needs_cost=self.result["show_cost"]) as staged:
                write_ranking(str(staged), self.result, columns, self.TITLE, summary, summary_row)
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّرت كل الصفحات وإجماليات كل وحدة.")
