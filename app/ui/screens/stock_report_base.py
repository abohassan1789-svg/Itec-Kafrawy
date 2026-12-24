"""الفترة واختيار المخزن والصنف والبحث وبطاقات الأرصدة لتقارير المخزون."""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QFrame, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QVBoxLayout, QWidget,
)

from app.printing.statement_job import StatementRequest
from app.services.warehouse_report_service import KINDS
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.date_edit import DateEdit
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import BORDER_CARD, GREEN
from app.ui.dialogs.lookup_dialog import LookupDialog
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate
from app.ui.screens.trade_report_print import ReportPrintMixin

NAVY, RED = "#203D5C", "#91363F"
CARDS = (("opening", "رصيد أول المدة", NAVY), ("received", "إجمالي الوارد", GREEN),
         ("issued", "إجمالي المنصرف", RED), ("ending", "رصيد آخر المدة", GREEN))


def qty(value):
    return f"{value:,.6f}".rstrip("0").rstrip(".")


class StockReportBase(ColumnChooserMixin, BaseScreen):
    MODULE = "rep"
    EXIT_LAST = True
    REPORT_CARDS = CARDS

    def __init__(self, service, parent=None, prefs=None, today=None):
        self.service = service
        self.today = today or dt.date.today()
        self.items = []
        self._from, self._to = self.today.replace(day=1), self.today
        self._ready = False
        self.result = None
        self.page = 1
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        self._configure_table()
        self._footer()
        self._ready = not self.SKIP_FIRST_LOAD
        self.refresh_screen()
        self._ready = True

    def _configure_table(self):
        raise NotImplementedError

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
        self.from_edit, self.to_edit = DateEdit(), DateEdit()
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
        self._add_warehouses(filters)
        self._add_item_filters(filters)
        layout.insertLayout(1, filters)
        layout.insertLayout(2, self._cards_row(self.REPORT_CARDS))

    def _add_warehouses(self, filters):
        self.warehouse_combo = QComboBox()
        self.warehouse_combo.currentIndexChanged.connect(self.run)
        filters.addWidget(QLabel("المخزن"))
        filters.addWidget(self.warehouse_combo, 2)


    def _add_item_filters(self, filters):
        self.stock_combo = QComboBox()
        self.stock_combo.addItem("فاتورة وبيان", None)
        for key, title in KINDS.items():
            self.stock_combo.addItem(title, key)
        self._add_item_lookup(filters)
        self.stock_combo.currentIndexChanged.connect(self.run)
        filters.addWidget(QLabel("النوع"))
        filters.addWidget(self.stock_combo, 2)

    def _add_item_lookup(self, filters):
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
        filters.addWidget(QLabel("الصنف"))
        filters.addWidget(self.item_edit, 4)
        filters.addWidget(self.item_find)

    def _cards_row(self, cards):
        row = QHBoxLayout()
        self.cards = {}
        self.card_titles = {}
        for key, title, color in cards:
            card = QFrame()
            card.setObjectName(key)
            bg = "#E7F7EC" if key in ("ending", "value") else "white"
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
            self.card_titles[key] = caption
            row.addWidget(card, 1)
        return row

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

    STOCK_PERMISSIONS = ()

    def _stock_access(self):
        if self.can_view_now(*self.STOCK_PERMISSIONS):
            return True
        self._clear_result()
        self.items = []
        return False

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
        if not self.same_viewer():
            self._clear_result()
            return
        ready, self._ready = self._ready, False
        try:
            self.items, options = self.service.choices()
            current = self.item_edit.currentData()
            choices = [(i["id"], i["code"], f"{i['code']} — {i['name']}") for i in self.items]
            choices.insert(0, (0, "", "كل الأصناف"))
            self.item_edit.set_items(choices, current if current in {c[0] for c in choices} else 0)
            self._load_options(options)
        except Exception as exc:
            self.items = []
            self._clear_result()
            messages.show_error(self, "تعذّر تحميل الفلاتر", exc)
            return
        finally:
            self._ready = ready
        self.run()

    def _load_options(self, warehouses):
        warehouse = self.warehouse_combo.currentData()
        self.warehouse_combo.clear()
        self.warehouse_combo.addItem("كل المخازن", None)
        self.warehouse_combo.addItem("المخازن الحقيقية", "real")
        for w in warehouses:
            self.warehouse_combo.addItem(w["name"], w["id"])
        self.warehouse_combo.setCurrentIndex(max(0, self.warehouse_combo.findData(warehouse)))

    def open_lookup(self):
        if not self._stock_access():
            return
        rows = list(self.items)
        rows.insert(0, {"id": 0, "code": "—", "name": "كل الأصناف", "unit": ""})
        dialog = LookupDialog("الأصناف", [("code", "الكود"), ("name", "الصنف"), ("unit", "الوحدة")],
                              rows, parent=self, check_access=self._stock_access)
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
        self.update_extra_buttons()
        self.table.set_rows([])
        self.count_label.clear()
        self.previous.setEnabled(False)
        self.next_button.setEnabled(False)
        for label in self.cards.values():
            label.setText("—")
            label.setToolTip("")

    def item_scope(self):
        """النوع والصنف زي ما هما ظاهرين في الفلاتر، لسطر الاختيارات في الطباعة."""
        return self.stock_combo.currentText(), self.item_edit.text() if self.item_edit.currentData() else "كل الأصناف"

    def print_scope(self):
        return self.warehouse_combo.currentText(), *self.item_scope()

    def filters(self):
        wh = self.warehouse_combo.currentData()
        return dict(date_from=_pydate(self.from_edit.date()), date_to=_pydate(self.to_edit.date()),
                    item_id=self.item_edit.currentData() or None, warehouse_id=None if wh == "real" else wh,
                    real_only=wh == "real", stock_kind=self.stock_combo.currentData())


class StockPrintMixin(ReportPrintMixin):
    """«طباعة / PDF» لتقارير المخزون. الفلاتر والأعمدة بتتثبت وقت الضغط، والقراءة في الخلفية باتصال مستقل."""
    PRINT_FILTERS = {}

    def _make_print_request(self):
        service, filters = type(self.service), dict(self.filters(), **self.PRINT_FILTERS)
        scope = "  •  ".join(self.print_scope())
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report, filters=filters,
            columns=tuple(self.shown_columns()), render=self.render_pdf, options=dict(scope=scope),
        )


class StockBalanceBase(StockReportBase):
    """فلاتر الرصيد في تاريخ للوحدة ونوع المخزون."""
    SINGLE_WAREHOUSE = False
    CARDS = ()

    def add_list_filters(self, layout):
        filters = QHBoxLayout()
        self.balance_filters = filters
        if self.SINGLE_WAREHOUSE:
            self.warehouse_combo = QComboBox()
            self.warehouse_combo.currentIndexChanged.connect(self.run)
            location = QHBoxLayout()
            location.addWidget(QLabel("المخزن"))
            location.addWidget(self.warehouse_combo, 1)
            filters.addLayout(location, 4)
        else:
            location = filters
        self.to_edit = DateEdit(_qdate(self.today))
        self.to_edit.setCalendarPopup(True)
        self.to_edit.setLayoutDirection(Qt.LeftToRight)
        self.to_edit.setDisplayFormat("dd/MM/yyyy")
        self.to_edit.dateChanged.connect(self.run)
        location.addWidget(QLabel("الرصيد في"))
        location.addWidget(self.to_edit)
        if self.SINGLE_WAREHOUSE:
            filters = QHBoxLayout()
            self.balance_filters.addLayout(filters, 8)
        self._add_item_filters(filters)
        self.unit_combo = QComboBox()
        self.unit_combo.currentIndexChanged.connect(self.run)
        filters.addWidget(QLabel("الوحدة"))
        filters.addWidget(self.unit_combo, 2)
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        filters.addWidget(reset)
        layout.insertLayout(0, self.balance_filters)
        layout.insertLayout(1, self._cards_row(self.CARDS))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.SINGLE_WAREHOUSE and hasattr(self, "balance_filters"):
            compact = event.size().width() < 1190
            self.balance_filters.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)

    def _load_units(self, units):
        selected = self.unit_combo.currentData()
        self.unit_combo.clear()
        self.unit_combo.addItem("كل الوحدات", None)
        for uid, name in units:
            self.unit_combo.addItem(name, uid)
        self.unit_combo.setCurrentIndex(max(0, self.unit_combo.findData(selected)))

    def print_scope(self):
        where = (self.warehouse_combo.currentText(),) if self.SINGLE_WAREHOUSE else ()
        return *where, *self.item_scope(), self.unit_combo.currentText()

    def filters(self):
        return dict(date_to=_pydate(self.to_edit.date()), item_id=self.item_edit.currentData() or None,
                    stock_kind=self.stock_combo.currentData(), unit_id=self.unit_combo.currentData())

    def reset(self):
        self._ready = False
        if self.SINGLE_WAREHOUSE:
            self.warehouse_combo.setCurrentIndex(self.default_warehouse_index)
        self.to_edit.setDate(_qdate(self.today))
        self.stock_combo.setCurrentIndex(0)
        self.unit_combo.setCurrentIndex(0)
        self.item_edit.set_value(0)
        self._ready = True
        self.run()
