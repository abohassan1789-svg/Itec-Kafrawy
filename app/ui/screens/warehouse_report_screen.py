"""تقرير المخزن · النموذج الأول · إجماليات الحركة بالوحدة الأساسية."""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRect, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QDialog, QFileDialog, QFrame, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QVBoxLayout, QWidget,
)

from app.services.warehouse_report_service import INCOMING, KINDS, LABELS, OUTGOING, WarehouseReportService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.data_table import DataTable
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import BORDER_CARD, GREEN
from app.ui.dialogs.lookup_dialog import LookupDialog
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr

NAVY, RED = "#203D5C", "#91363F"
PAGE_SIZE = 100
CARDS = (("opening", "رصيد أول المدة", NAVY), ("received", "إجمالي الوارد", GREEN),
         ("issued", "إجمالي المنصرف", RED), ("ending", "رصيد آخر المدة", GREEN))


def qty(value):
    return f"{value:,.6f}".rstrip("0").rstrip(".")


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


class WarehouseReportScreen(ColumnChooserMixin, BaseScreen):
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
        self.service = service or WarehouseReportService()
        self.today = today or dt.date.today()
        self._from, self._to = self.today.replace(day=1), self.today
        self._ready = False
        self.result = None
        self.page = 1
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        self.table.setHorizontalHeader(MovementHeader(self.COLUMNS, self.table))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.table.setToolTip("اضغط على اسم الصنف لعرض مستندات الحركة")
        self.table.cellClicked.connect(self._click)
        self.table.cellDoubleClicked.connect(self._double_click)
        self._footer()
        self._ready = True
        self.refresh_screen()


    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.run_button = self._button("عرض ▶", "primary", self.run)
        self.run_button.setToolTip("يعرض التقرير بالفلاتر اللي فوق")
        layout.addWidget(self.run_button)
        layout.addWidget(self.make_columns_button())

    def _order_toolbar(self) -> None:
        """عرض ▶ · تصدير إكسل · ⚙ الأعمدة · تحديث · خروج."""
        layout = self.run_button.parentWidget().layout()
        buttons = (self.run_button, self.export_button, self.columns_button, self.refresh_button, self.exit_button)
        for button in buttons:
            layout.removeWidget(button)
        for i, button in enumerate(buttons):
            layout.insertWidget(i, button)

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        dates = QHBoxLayout()
        self.from_edit, self.to_edit = QDateEdit(), QDateEdit()
        for label, edit, value in (("من", self.from_edit, self._from), ("إلى", self.to_edit, self._to)):
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
            edit.dateChanged.connect(self.run)
            dates.addWidget(QLabel(label))
            dates.addWidget(edit, 1)
        for title, key in (("الشهر الحالي", "month"), ("الربع الحالي", "quarter"),
                           ("من أول السنة", "year")):
            button = QPushButton(title)
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda _checked=False, k=key: self._set_period(k))
            dates.addWidget(button)
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        dates.addWidget(reset)
        layout.insertLayout(0, dates)

        filters = QHBoxLayout()
        self.warehouse_combo = QComboBox()
        self.stock_combo = QComboBox()
        self.stock_combo.addItem("فاتورة وبيان", None)
        for key, title in KINDS.items():
            self.stock_combo.addItem(title, key)
        self.item_edit = LookupEdit("اكتب كود الصنف أو اسمه…")
        self.item_find = QPushButton("🔍")
        self.item_find.setAccessibleName("بحث الأصناف")
        self.item_find.setToolTip("بحث الأصناف بالكود أو الاسم (F1)")
        self.item_find.setFixedSize(38, 34)
        self.item_find.setCursor(Qt.PointingHandCursor)
        self.item_find.setStyleSheet("QPushButton {background:#137A38;color:white;border-radius:6px;}"
                                     "QPushButton:hover {background:#0F6330;}")
        self.item_find.clicked.connect(self.open_lookup)
        self.item_edit.value_changed.connect(self.run)
        self.warehouse_combo.currentIndexChanged.connect(self.run)
        self.stock_combo.currentIndexChanged.connect(self.run)
        filters.addWidget(QLabel("المخزن"))
        filters.addWidget(self.warehouse_combo, 2)
        filters.addWidget(QLabel("الصنف"))
        filters.addWidget(self.item_edit, 4)
        filters.addWidget(self.item_find)
        filters.addWidget(QLabel("النوع"))
        filters.addWidget(self.stock_combo, 2)
        layout.insertLayout(1, filters)

        row = QHBoxLayout()
        self.cards = {}
        for key, title, color in CARDS:
            card = QFrame()
            card.setObjectName(key)
            bg = "#E7F7EC" if key == "ending" else "white"
            card.setStyleSheet(f"QFrame#{key} {{background:{bg};border:1px solid {BORDER_CARD};"
                               f"border-top:4px solid {color};border-radius:9px;}}")
            box = QVBoxLayout(card)
            box.setContentsMargins(6, 5, 6, 6)
            box.setSpacing(2)
            caption = QLabel(title)
            caption.setAlignment(Qt.AlignCenter)
            value = QLabel("—")
            value.setAlignment(Qt.AlignCenter)
            value.setStyleSheet(f"color:{color};font-size:17px;font-weight:bold;")
            box.addWidget(caption)
            box.addWidget(value)
            self.cards[key] = value
            row.addWidget(card, 1)
        layout.insertLayout(2, row)

    def _footer(self):
        layout = self.count_label.parentWidget().layout()
        layout.removeWidget(self.count_label)
        row = QHBoxLayout()
        row.addWidget(self.count_label, 1)
        self.previous = QPushButton("السابق")
        self.next_button = QPushButton("التالي")
        self.previous.clicked.connect(lambda: self._page(-1))
        self.next_button.clicked.connect(lambda: self._page(1))
        self.previous.setStyleSheet(CHIP_STYLE)
        self.next_button.setStyleSheet(CHIP_STYLE)
        row.addWidget(self.previous)
        row.addWidget(self.next_button)
        layout.addLayout(row)

    def _page(self, delta):
        self.page += delta
        self.refresh_list()

    def _set_period(self, key):
        month = {"month": self.today.month, "quarter": (self.today.month - 1) // 3 * 3 + 1, "year": 1}[key]
        with QSignalBlocker(self.from_edit), QSignalBlocker(self.to_edit):
            self.from_edit.setDate(_qdate(self.today.replace(month=month, day=1)))
            self.to_edit.setDate(_qdate(self.today))
        self.run()

    def reset(self):
        self._ready = False
        self.item_edit.set_value(0)
        self.warehouse_combo.setCurrentIndex(0)
        self.stock_combo.setCurrentIndex(0)
        self._ready = True
        self._set_period("month")

    def refresh_screen(self):
        self._ready = False
        try:
            self.items, warehouses = self.service.choices()
            current = self.item_edit.currentData()
            choices = [(0, "", "كل الأصناف")] + [(i["id"], i["code"], f"{i['code']} — {i['name']}") for i in self.items]
            self.item_edit.set_items(choices, current if current in {c[0] for c in choices} else 0)
            warehouse = self.warehouse_combo.currentData()
            self.warehouse_combo.clear()
            self.warehouse_combo.addItem("كل المخازن", None)
            self.warehouse_combo.addItem("المخازن الحقيقية", "real")
            for w in warehouses:
                self.warehouse_combo.addItem(w["name"], w["id"])
            self.warehouse_combo.setCurrentIndex(max(0, self.warehouse_combo.findData(warehouse)))
        except Exception as exc:
            self.items = []
            self._clear_result()
            messages.show_error(self, "تعذّر تحميل الفلاتر", exc)
            return
        finally:
            self._ready = True
        self.run()

    def open_lookup(self):
        rows = [{"id": 0, "code": "—", "name": "كل الأصناف", "unit": ""}, *self.items]
        dialog = LookupDialog("الأصناف", [("code", "الكود"), ("name", "الصنف"), ("unit", "الوحدة")],
                              rows, parent=self)
        dialog.search.setPlaceholderText("ابحث بكود الصنف أو اسمه…")
        def fit_results():
            header = dialog.table.horizontalHeader()
            header.setStretchLastSection(False)
            header.setSectionResizeMode(1, QHeaderView.Stretch)
            header.setSectionResizeMode(2, QHeaderView.Fixed)
            header.resizeSection(2, 120)
            header.resizeSection(0, 145)

        dialog.search.textChanged.connect(fit_results)
        fit_results()
        if dialog.exec() and dialog.selected_id is not None:
            self.item_edit.set_value(dialog.selected_id)
        dialog.deleteLater()

    def _on_selection(self):
        pass

    def _clear_result(self):
        self.result = None
        self.table.set_rows([])
        self.count_label.clear()
        self.previous.setEnabled(False)
        self.next_button.setEnabled(False)
        for label in self.cards.values():
            label.setText("—")
            label.setToolTip("")

    def run(self):
        if not self._ready:
            return
        wh = self.warehouse_combo.currentData()
        try:
            self.result = self.service.report(_pydate(self.from_edit.date()), _pydate(self.to_edit.date()),
                                              item_id=self.item_edit.currentData() or None,
                                              warehouse_id=None if wh == "real" else wh, real_only=wh == "real",
                                              stock_kind=self.stock_combo.currentData())
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض التقرير", exc)
            return
        self.page = 1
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
