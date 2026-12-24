"""أرصدة مخزن · النموذج الثاني «فاتورة وبيان»."""
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QDialog, QFileDialog, QHeaderView, QLabel, QPushButton, QVBoxLayout

from dataclasses import replace
from app.printing.warehouse_balances import warehouse_balances_pdf
from app.services.warehouse_balances_service import WarehouseBalancesService
from app.services.warehouse_report_service import KINDS, PAGE_SIZE, ZERO
from app.ui.common import messages
from app.ui.common.base_screen import export_rows_to_excel
from app.ui.common.data_table import DataTable
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockBalanceBase, StockPrintMixin, qty

LABELS = {"": "الكمية", "_cost": "سعر التكلفة", "_value": "القيمة"}
GROUPS = {"invoice": ("#2C527C", "#E7EFF8"), "statement": ("#916222", "#FFF2DB")}
COST_KEYS = {"invoice_cost", "invoice_value", "statement_cost", "statement_value", "value"}


class BalanceHeader(QHeaderView):
    """عنوانين متحركين حسب النوع والأعمدة المسموحة والظاهرة."""
    def __init__(self, columns, parent):
        super().__init__(Qt.Horizontal, parent)
        self.columns = columns
        self.setMinimumHeight(2 * self.fontMetrics().height() + 24)
        self.setMinimumSectionSize(72)
        self.setSectionResizeMode(QHeaderView.Stretch)

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setFont(self.font())
        height = self.height()
        half = height // 2
        groups = {}

        def paint(rect, title, bg, fg="white"):
            painter.fillRect(rect.adjusted(0, 0, -1, 0), QColor(bg))
            painter.setPen(QColor(fg))
            painter.drawText(rect, Qt.AlignCenter, title)

        for i, (key, title) in enumerate(self.columns):
            if self.isSectionHidden(i):
                continue
            x, width = self.sectionViewportPosition(i), self.sectionSize(i)
            kind = key.split("_")[0]
            if kind in GROUPS:
                top = QRect(x, 0, width, half)
                groups[kind] = groups.get(kind, QRect()).united(top)
                fg, bg = GROUPS[kind]
                label = LABELS[key[len(kind):]]
                if painter.fontMetrics().horizontalAdvance(label) > width - 5:
                    label = "السعر" if key.endswith("_cost") else label
                paint(QRect(x, half, width, height - half), label, bg, fg)
            else:
                if key == "value" and width < painter.fontMetrics().horizontalAdvance(title) + 6:
                    title = "إجمالي\nالقيمة"
                paint(QRect(x, 0, width, height), title, NAVY if key in ("value", "ending") else GREEN)
        for kind, rect in groups.items():
            paint(rect, KINDS[kind], GROUPS[kind][0])
        painter.end()


class WarehouseBalancesScreen(StockPrintMixin, StockBalanceBase):
    DATE_FILTERS = True
    TARGET = "warehouse_balances"
    TITLE = "أرصدة مخزن"
    ICON = "🏬"
    LIST_TITLE = "تفصيل الرصيد حسب النوع · الكميات بالوحدة الأساسية"
    SINGLE_WAREHOUSE = True
    CARDS = (("count", "عدد الأصناف", NAVY), ("invoice", "رصيد فاتورة", GREEN),
             ("statement", "رصيد بيان", NAVY), ("ending", "إجمالي الكمية", GREEN),
             ("value", "إجمالي القيمة بالجنيه", GREEN))
    COLUMNS = [("name", "كود الصنف / الاسم"), ("unit", "الوحدة"),
               *((kind + suffix, f"{label} {name}") for kind, name in KINDS.items()
                 for suffix, label in LABELS.items()),
               ("ending", "الرصيد"), ("value", "إجمالي القيمة")]
    LOCKED_COLUMNS = ("name", "unit", "invoice", "statement", "ending")
    MONEY_START = 2
    render_pdf = staticmethod(warehouse_balances_pdf)   # نفس تصميم «جدول المخازن»

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        self.default_warehouse_index = 0
        super().__init__(service or WarehouseBalancesService(), parent, prefs, today)

    def _configure_table(self):
        self.table.setHorizontalHeader(BalanceHeader(self.COLUMNS, self.table))
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Interactive)
        head.setSectionResizeMode(1, QHeaderView.Fixed)
        head.resizeSection(1, 78)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.cellClicked.connect(self._click)
        self.table.setToolTip("اضغط على الصنف لتفصيل الرصيد وحركة الكمية من أول السنة")
        self.check = QLabel()
        self.check.setTextFormat(Qt.PlainText)
        self.check.setWordWrap(True)
        layout = self.table.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.table) + 1, self.check)

    def _load_options(self, warehouses):
        units = {item["unit_id"]: item["unit"] for item in self.items}
        self._load_units(sorted(units.items(), key=lambda pair: pair[1]))
        combo = self.warehouse_combo
        selected = combo.currentData()
        combo.clear()
        self.default_warehouse_index = 0
        for i, w in enumerate(warehouses):
            combo.addItem(w["name"], w["id"])
            if w["is_default"]:
                self.default_warehouse_index = i
        index = combo.findData(selected)
        combo.setCurrentIndex(self.default_warehouse_index if index < 0 else index)

    def filters(self):
        return dict(super().filters(), warehouse_id=self.warehouse_combo.currentData())

    def _clear_result(self):
        super()._clear_result()
        self.check.clear()
        self.export_button.setEnabled(False)
        self.cards["value"].parentWidget().hide()
        self._apply_columns()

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
            messages.show_error(self, "تعذّر عرض أرصدة المخزن", exc)
            return
        self.page = 1
        self.update_extra_buttons()
        self.refresh_list()

    def auto_hidden_columns(self):
        hidden = set()
        if not self.result or not self.result["show_cost"] or not self.service.can_show_cost():
            hidden.update(COST_KEYS)
        if self.result and len(self.result["kinds"]) == 1:
            hidden.update(("ending", "value"))
            for kind in KINDS:
                if kind not in self.result["kinds"]:
                    hidden.update(kind + suffix for suffix in LABELS)
        return hidden

    def _apply_columns(self):
        super()._apply_columns()
        hidden = self.auto_hidden_columns()
        for key, action in self.column_actions.items():
            action.setVisible(key not in hidden)

    @staticmethod
    def format_cell(key, value, row):
        if value is None:
            return "—" if key + "s" in row else ""       # صنف من غير رصيد على أي سعر · والإجمالي مالوش سعر
        if isinstance(value, str) and key.endswith("cost"):   # «3 أسعار»
            return value
        if key == "name":
            return f"{row['code']}   {value}" if "code" in row else value
        if key == "unit":
            return value
        if key.endswith("value"):
            return f"{value:,.2f}"
        if key.endswith("cost"):
            return f"{value:,.2f}" if value == round(value, 2) else qty(value)
        return qty(value)

    def refresh_list(self):
        if not self._ready or not self.result:
            return
        if not self.can_view_now():
            self._clear_result()
            return
        if self.result["show_cost"] and not self.service.can_show_cost():
            self.run()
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
        table = self.table
        table.set_rows(res["rows"][start:start + PAGE_SIZE] + res["totals"])
        head = table.horizontalHeader()
        head.setStretchLastSection(False)
        table.setColumnWidth(0, min(300, max(222, table.sizeHintForColumn(0) + 16)))
        table.setColumnWidth(1, 78)
        head.viewport().update()
        self._style_rows(table)
        self._show_totals(count, pages)

    @staticmethod
    def _style_rows(table):
        for i, row in enumerate(table.rows):
            for j, (key, _) in enumerate(table.columns):
                cell = table.item(i, j)
                cell.setToolTip(cell.text())
                if j == 0:
                    cell.setTextAlignment(Qt.AlignAbsolute | Qt.AlignRight | Qt.AlignVCenter)
                if row.get("total"):
                    cell.setBackground(QColor("#142947"))
                    cell.setForeground(QColor("white"))
                    if key not in ("name", "unit") and (row.get(key) or ZERO) < 0:
                        cell.setText(ltr(cell.text()))
                elif key == "name":
                    cell.setBackground(QColor("white"))
                    cell.setForeground(QColor("#1559A2" if "code" in row else NAVY))
                else:
                    if key in ("ending", "value"):
                        cell.setBackground(QColor("#E5F6EB"))
                        cell.setForeground(QColor(GREEN))
                    layers = row.get(key + "s") or ()
                    if len(layers) > 1:                  # «3 أسعار»: بشكل رابط لأن الضغط بيفتحهم
                        font = cell.font()
                        font.setUnderline(True)
                        cell.setFont(font)
                        cell.setForeground(QColor(RED if any(c["qty"] < 0 for c in layers) else "#1559A2"))
                    elif key != "unit" and (row.get(key) or ZERO) < 0:
                        cell.setForeground(QColor(RED))
                        cell.setText(ltr(cell.text()))
                if row.get("total") or key in ("ending", "value"):
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)

    def _show_totals(self, count, pages):
        res = self.result
        totals = res["totals"]
        self.cards["count"].setText(f"{count:,}")
        single = len(res["kinds"]) == 1
        for key, title, _ in self.CARDS[1:4]:
            field = key
            if single and key == "invoice":
                field, title = "received", "الوارد من أول السنة"
            elif single and key == "statement":
                field, title = "issued", "المنصرف من أول السنة"
            self.card_titles[key].setText(title)
            parts = [f"{ltr(qty(t[field]))} {t['unit']}" for t in totals]
            text = "  ·  ".join(parts) or "—"
            self.cards[key].setText(text if len(text) < 28 else f"الإجماليات حسب الوحدة ({len(parts)})")
            self.cards[key].setToolTip("\n".join(parts))
        value = self.cards["value"]
        value.parentWidget().setVisible(res["show_cost"])
        total = sum(t["value"] for t in totals) if res["show_cost"] and count else None
        text = "—" if total is None else f"{total:,.2f}"
        value.setText(ltr(text) if text.startswith("-") else text)
        status = "✓ الأرصدة مطابقة لحركة المخزن" if res["balanced"] else "فرق في الأرصدة"
        equations = [t["unit"] + "  " + ltr(f"{qty(t['opening'])} + {qty(t['received'])} − "
                                           f"{qty(t['issued'])} = {qty(t['ending'])}") for t in totals]
        self.check.setVisible(bool(count))
        self.check.setText(status + ("   " + "   ".join(equations) if len(equations) <= 4 else ""))
        self.check.setToolTip("\n".join(equations))
        self.check.setStyleSheet(f"color:{GREEN if res['balanced'] else RED};font-weight:bold;padding:5px;")
        note = f"{count:,} صنف   •   صفحة {self.page} من {pages}   •   الإجماليات لكل الصفحات"
        if not count:
            note = ("وحدة الصنف مختلفة عن الوحدة المختارة. اختار كل الوحدات أو غيّر الصنف."
                    if res["scope"]["item"] and res["scope"]["unit"] else "مفيش أصناف مطابقة للفلاتر")
        elif res["warehouse"]["is_virtual"]:
            note += "   •   المخزن الوهمي كميات بس"
        elif res["show_cost"]:
            note += "   •   القيمة = الكمية × سعر التكلفة   •   اضغط على الصنف لعرض أسعاره"
        self.count_label.setText(note)

    def _click(self, i, column):
        row = self.table.rows[i]
        if row.get("total") or not self.can_view_now():
            return
        res = self.result
        dialog = QDialog(self)
        dialog.setWindowTitle("تفصيل رصيد الصنف")
        layout = QVBoxLayout(dialog)
        title = QLabel(f"{row['code']}   ·   {row['name']}   ·   {row['unit']}")
        title.setTextFormat(Qt.PlainText)
        title.setWordWrap(True)
        title.setStyleSheet(f"color:{NAVY};font-weight:bold;font-size:18px;")
        layout.addWidget(title)
        layout.addWidget(QLabel(f"{res['warehouse']['name_ar']}   •   الرصيد في {res['scope']['end']:%d/%m/%Y}"))
        cols = [("name", "النوع"), ("qty", "الكمية")]
        show_cost = res["show_cost"] and self.service.can_show_cost()
        if show_cost:
            cols[1:] = [("cost", "سعر التكلفة"), ("qty", "الكمية"), ("value", "القيمة بالجنيه")]
        # سطر لكل سعر، والنوع اللي مالوش رصيد على أي سعر سطر واحد.
        rows = [dict(layer, name=KINDS[k]) for k in res["kinds"]
                for layer in (show_cost and row[k + "_costs"]) or [dict(qty=row[k], value=row.get(k + "_value"))]]
        rows.append(dict(name="الإجمالي", total=True, qty=row["ending"], value=row.get("value")))
        dialog.resize(750, min(640, 430 + 30 * max(0, len(rows) - 5)))    # سطر الإجمالي يبان مع الأسعار الكتير
        detail = DataTable(cols, formatter=self.format_cell)
        detail.set_rows(rows)
        detail.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._style_rows(detail)
        layout.addWidget(detail, 1)
        layout.addWidget(QLabel("حركة الكمية من أول السنة"))
        activity = DataTable([("opening", "أول السنة"), ("received", "الوارد"),
                              ("issued", "المنصرف"), ("ending", "الرصيد")], formatter=self.format_cell)
        activity.set_rows([row])
        activity.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        activity.setFixedHeight(activity.horizontalHeader().height() + activity.rowHeight(0) + 8)
        layout.addWidget(activity)
        close = QPushButton("إغلاق")
        close.setStyleSheet(CHIP_STYLE)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def _make_print_request(self):
        request = super()._make_print_request()
        if any(key in COST_KEYS for key, _ in request.columns):
            return replace(request, scope_permissions=((self.service.SHOW_COST, True),))
        return request

    def export_excel(self):
        owner = self.export_owner()
        if not self.can("view") or not self.can("export") or not self.result or not self.result["rows"]:
            return
        res = self.result
        title = f"{self.TITLE} {res['warehouse']['code']} {res['scope']['end']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        columns = [(key, label) for key, label in self.shown_columns()
                   if key not in COST_KEYS or self.service.can_show_cost()]

        def excel_value(key, value, row):
            return self.format_cell(key, value, row) if key == "name" else value

        try:
            export_rows_to_excel(Path(path), self.TITLE, columns, res["rows"] + res["totals"], excel_value,
                                 before_save=self.export_guard(owner))
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", "اتصدّر التقرير بكل الصفحات والأعمدة الظاهرة.")
