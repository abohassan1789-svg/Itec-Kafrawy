"""الأساس المشترك لتقارير مهندسين المبيعات (صرف النسب · كشف الحساب): التاريخين وأزرار الفترة، والكروت بسطر توضيح، والإجمالي
الثابت تحت الجدول بنفس عرض الأعمدة، وشريط المطابقة، ونافذة توضيح السطر ومنها للمستند، والإكسل.

الشاشة اللي بتورث بتحدد الكلام (``TEXT``) والفترات والأعمدة، و``document`` (أنهي شاشة تفتح السطر)، و``write_excel``.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from PySide6.QtCore import QEvent, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from app.services.general_ledger_service import last_two_months
from app.ui.common import messages
from app.ui.common.date_edit import DateEdit
from app.ui.common.party_edit import PartyEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, Opener, _main_window_opener, _pydate, _qdate, ltr
from app.ui.screens.stock_report_base import NAVY, RED, StockReportBase

ALL = -1


def money(value: Decimal) -> str:
    return ltr(f"{value:,.2f}")


def write_scope(sheet, pairs) -> None:         # noqa: ANN001
    """الفلاتر تحت جدول الإكسل."""
    sheet.append([])
    for label, value in pairs:
        sheet.append([label, value])
        cell = sheet.cell(sheet.max_row, 2)
        if isinstance(value, str):
            cell.data_type = "s"
        else:
            cell.number_format = "dd/mm/yyyy"


class DetailDialog(QDialog):
    """توضيح السطر، وزرار يفتح مستنده."""

    def __init__(self, parent: Any, title: str, lines: list[str], open_text: str, open_document) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setLayoutDirection(Qt.RightToLeft)
        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        self.lines = []
        for text in lines:
            label = QLabel(text)
            label.setWordWrap(True)
            label.setFixedWidth(620)
            label.setMinimumHeight(label.heightForWidth(620))
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setStyleSheet("background:#F8FAFC;border:1px solid #E2E8F0;border-radius:6px;padding:8px 11px;")
            layout.addWidget(label)
            self.lines.append(label)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        self.open_button, close = QPushButton(open_text), QPushButton("إغلاق")
        self.open_button.clicked.connect(self.accept)
        self.open_button.clicked.connect(lambda: open_document())
        close.clicked.connect(self.reject)
        for button in (self.open_button, close):
            button.setStyleSheet(CHIP_STYLE)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)


class EngineerReportBase(StockReportBase):
    PERIODS: tuple[tuple[str, str], ...] = ()
    TEXT: dict[str, str] = {}
    FLEX = ""                                  # العمود اللي بيتقص لو الشاشة ضيقة
    ONE_ROW_WIDTH = 1340                       # أضيق من كده ← الفلاتر سطرين

    def __init__(self, service, opener: Opener | None = None, parent=None, prefs=None, today: dt.date | None = None) -> None:  # noqa: ANN001
        self.opener = opener or _main_window_opener
        super().__init__(service, parent, prefs, today)

    # ---- الفلاتر ---------------------------------------------------------------------------------
    def _add_dates(self, row: QHBoxLayout) -> None:
        start, end = last_two_months(self.today)
        self.from_edit, self.to_edit = DateEdit(_qdate(start)), DateEdit(_qdate(end))
        for label, edit in ((self.TEXT["from"], self.from_edit), (self.TEXT["to"], self.to_edit)):
            edit.setLayoutDirection(Qt.LeftToRight)              # قبل التنسيق، وإلا Qt بيعكس اليوم والسنة
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setCalendarPopup(True)
            edit.setKeyboardTracking(False)
            edit.dateChanged.connect(self.run)
            edit.rejectedDate.connect(self._invalid_date)
            row.addWidget(QLabel(label))
            row.addWidget(edit)
        self.period_buttons = QButtonGroup(self)
        for key, text in self.PERIODS:
            button = QPushButton(text)
            button.setCheckable(True)                            # الفترة المختارة بتنوّر أخضر زي تقرير المشتريات
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(CHIP_STYLE)
            button.setProperty("value", key)
            self.period_buttons.addButton(button)
            button.clicked.connect(lambda _checked=False, k=key: self._set_period(k))
            row.addWidget(button)

    def _add_party(self, row: QHBoxLayout, name: str, edit: PartyEdit) -> QPushButton:
        find = edit.search_button()
        edit.setAccessibleName(name)
        edit.value_changed.connect(self._on_choice)
        row.addWidget(edit, 1)
        row.addWidget(find)
        return find

    def _add_reset(self, row: QHBoxLayout) -> None:
        reset = QPushButton(self.TEXT["reset"])
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        row.addWidget(reset)

    def _place_filters(self, layout: QVBoxLayout, first: QHBoxLayout, second: QHBoxLayout, stretch: tuple[int, int]) -> None:
        self.filter_box = QBoxLayout(QBoxLayout.LeftToRight)
        self.filter_box.addLayout(first, stretch[0])
        self.filter_box.addLayout(second, stretch[1])
        layout.insertLayout(0, self.filter_box)

    def _noted_cards(self, cards) -> QHBoxLayout:                # noqa: ANN001
        """الكروت وتحت كل رقم سطر توضيح."""
        row = self._cards_row(cards)
        self.notes = {}
        for key, value in self.cards.items():
            note = self.notes[key] = QLabel()
            note.setAlignment(Qt.AlignCenter)
            note.setStyleSheet("color:#5B6B80;font-size:12px;")
            value.parentWidget().layout().addWidget(note)
        return row

    def open_lookup(self) -> None:
        self.engineer_edit.open_search()

    def _on_choice(self, value: Any) -> None:
        if value is not None:
            self.run()

    @staticmethod
    def _picked(edit: PartyEdit) -> int | None:
        return None if edit.currentData() == ALL else edit.currentData()

    # ---- الفترة ----------------------------------------------------------------------------------
    def _period(self, key: str) -> tuple[dt.date, dt.date]:
        start, end = last_two_months(self.today)
        if key == "two":
            return start, end
        if key == "three":
            return last_two_months(start)[0], end
        if key == "full":
            return dt.date(self.today.year, 1, 1), dt.date(self.today.year, 12, 31)
        month = {"month": self.today.month, "quarter": (self.today.month - 1) // 3 * 3 + 1, "year": 1}[key]
        return self.today.replace(month=month, day=1), end

    def _mark_period(self) -> None:
        """زرار الفترة اللي على التاريخين. لو أكتر من زرار بنفس الفترة (يناير) ← اللي اتداس."""
        dates = _pydate(self.from_edit.date()), _pydate(self.to_edit.date())
        buttons = self.period_buttons.buttons()
        same = [b for b in buttons if self._period(b.property("value")) == dates]
        chosen = next((b for b in same if b.isChecked()), same[0] if same else None)
        self.period_buttons.setExclusive(False)                  # من غيرها مايطفوش كلهم
        for button in buttons:
            button.setChecked(button is chosen)
        self.period_buttons.setExclusive(True)

    def _set_period(self, key: str) -> None:
        start, end = self._period(key)
        with QSignalBlocker(self.from_edit), QSignalBlocker(self.to_edit):
            self.from_edit.setDate(_qdate(start))
            self.to_edit.setDate(_qdate(end))
        self.run()

    # ---- الجدول والإجمالي الثابت -------------------------------------------------------------------
    def _configure_table(self) -> None:
        self.table.cellClicked.connect(self._details)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:5px;}}")
        self.table.setToolTip(self.TEXT["hint"])
        # الإجمالي ثابت تحت الجدول (زي النموذج) بنفس عرض الأعمدة، وجنبه فراغ بعرض شريط التمرير عشان يفضلوا على خط واحد.
        self.totals = QTableWidget(1, len(self.COLUMNS))
        self.totals.horizontalHeader().hide()
        self.totals.verticalHeader().hide()
        self.totals.setEditTriggers(QTableWidget.NoEditTriggers)
        self.totals.setSelectionMode(QTableWidget.NoSelection)
        self.totals.setFocusPolicy(Qt.NoFocus)
        self.totals.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.totals.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.totals.setShowGrid(False)
        self.totals.setFixedHeight(34)
        self.totals.setRowHeight(0, 32)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.totals.horizontalHeader().setMinimumSectionSize(1)
        self.table.horizontalHeader().sectionResized.connect(lambda i, _old, width: width and self.totals.setColumnWidth(i, width))
        self.table.horizontalScrollBar().valueChanged.connect(self.totals.horizontalScrollBar().setValue)
        self.check = QLabel()
        self.check.setAlignment(Qt.AlignCenter)
        self.check.setWordWrap(True)
        layout = self.table.parentWidget().layout()
        bottom = QHBoxLayout()
        bottom.setSpacing(0)
        bottom.addWidget(self.totals)
        bottom.addSpacing(self.table.verticalScrollBar().sizeHint().width())
        place = layout.indexOf(self.table)
        layout.removeWidget(self.table)
        column = QVBoxLayout()
        column.addWidget(self.table, 1)
        column.addLayout(bottom)
        self.table_row = QHBoxLayout()                           # الشاشة تقدر تحط لوحة جنب الجدول
        self.table_row.addLayout(column, 1)
        layout.insertLayout(place, self.table_row, 1)
        layout.insertWidget(place + 1, self.check)
        self.table.viewport().installEventFilter(self)

    def _turn_page(self, count: int, page_size: int) -> tuple[int, int]:
        """(أول سطر في الصفحة، عدد الصفحات) — وبيظبط أزرار الصفحات والأعمدة."""
        pages = max(1, (count + page_size - 1) // page_size)
        self.page = min(pages, max(1, self.page))
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.update_extra_buttons()
        self._apply_columns()
        return (self.page - 1) * page_size, pages

    def _show_totals(self, texts: dict[str, str]) -> None:
        self.totals.setVisible(bool(texts))
        self.totals.clearContents()
        self.totals.clearSpans()
        for i, key in enumerate(self.column_keys()):
            self.totals.setColumnHidden(i, self.table.isColumnHidden(i))
            item = QTableWidgetItem(texts.get(key, ""))
            item.setTextAlignment(Qt.AlignCenter)
            item.setBackground(QColor(NAVY))
            item.setForeground(QColor("white"))
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            if key in texts or i >= self.MONEY_START:
                self.totals.setItem(0, i, item)
        self.totals.setSpan(0, 0, 1, self.MONEY_START)
        self._fit_columns()

    def _fit_columns(self) -> None:
        """كل عمود بعرض أطول كلام فيه (والإجمالي معاه)، والفاضي بيتوزّع عليهم كلهم. الشاشة ضيقة ← ``FLEX`` بيتقص."""
        if not self.table.rows:
            return
        header, flex = self.table.horizontalHeader(), self.column_keys().index(self.FLEX)
        widths = {i: max(self.table.sizeHintForColumn(i), header.sectionSizeHint(i),
                         self.totals.sizeHintForColumn(i) if i >= self.MONEY_START else 0) + 6
                  for i in range(len(self.COLUMNS)) if not self.table.isColumnHidden(i)}
        room = self.table.viewport().width() - sum(widths.values())
        if room < 0:
            if flex in widths:
                widths[flex] = max(150, widths[flex] + room)
        else:
            total = sum(widths.values())
            widths = {i: w + room * w // total for i, w in widths.items()}
            widths[max(widths, key=widths.get)] += self.table.viewport().width() - sum(widths.values())
        for i, width in widths.items():
            self.table.setColumnWidth(i, width)
            self.totals.setColumnWidth(i, width)

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        if self._ready:
            narrow = event.size().width() < self.ONE_ROW_WIDTH    # الفلاتر ماتتقصش ← سطرين
            self.filter_box.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)

    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001, N802 - Qt
        """الجدول نفسه أخد مقاس جديد (الشاشة أو اللوحة اللي جنبه) ← الأعمدة تتوزّع عليه."""
        if self._ready and event.type() == QEvent.Resize and watched is self.table.viewport() and event.size().width() != event.oldSize().width():
            QTimer.singleShot(0, self, self._fit_columns)
        return super().eventFilter(watched, event)

    def _show_verdict(self, text: str, same: bool) -> None:
        self.check.setText(text)
        back, color = ("#E7F7EC", GREEN) if same else ("#FEF2F2", RED)
        self.check.setStyleSheet(f"background:{back};color:{color};padding:6px;font-weight:bold;")

    # ---- العرض -----------------------------------------------------------------------------------
    def _invalid_date(self, message):
        self._clear_result()
        self.count_label.setText(message)

    def run(self) -> None:
        if not self._ready:
            return
        for edit in (self.from_edit, self.to_edit):
            if edit.date_error:
                self._invalid_date(edit.date_error)
                return
        self._mark_period()
        scope = self.filters()
        if scope["date_from"] > scope["date_to"]:
            self._clear_result()
            self.count_label.setText(self.TEXT["bad_period"])
            return
        try:
            self.result = self.service.report(**scope)
        except Exception as exc:  # noqa: BLE001
            self._clear_result()
            messages.show_error(self, self.TEXT["run_error"], exc)
            return
        self.page = 1
        self.refresh_list()

    def _clear_result(self) -> None:
        super()._clear_result()
        self.totals.hide()
        self.check.hide()
        self.export_button.setEnabled(False)

    def _allowed(self) -> bool:
        if self.result and not self.can_view_now():
            self._clear_result()
        return self.result is not None

    # ---- التوضيح وفتح المستند ------------------------------------------------------------------------
    def detail_title(self, row: dict[str, Any]) -> str:
        raise NotImplementedError

    def document(self, row: dict[str, Any]) -> tuple[str, int]:
        """(الشاشة، رقم السجل) اللي السطر بيفتحهم."""
        raise NotImplementedError

    def make_detail(self, row: dict[str, Any]) -> DetailDialog:
        return DetailDialog(self, self.detail_title(row), self.service.detail(row), self.TEXT["open"], lambda: self.open_row(row))

    def _details(self, index: int, _column: int) -> None:
        if not self._allowed():
            return
        try:
            dialog = self.make_detail(self.table.rows[index])
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, self.TEXT["detail_error"], exc)
            return
        dialog.exec()
        dialog.deleteLater()

    def open_row(self, row: dict[str, Any]) -> None:
        screen, record_id = self.document(row)
        try:
            window = self.opener(screen)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, self.TEXT["open_error"], exc)
            return
        if window is not None:
            window.load(record_id)

    # ---- الإكسل -----------------------------------------------------------------------------------
    def write_excel(self, path: str) -> None:
        raise NotImplementedError

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self._allowed() or not self.export_button.isEnabled() or not self.can("export"):
            return
        r = self.result
        name = f"{self.TITLE} {r['date_from']:%d-%m-%Y} — {r['date_to']:%d-%m-%Y}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, self.TEXT["export"], name, "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or self.result is not r or not self.can("export"):
            return
        try:
            self.service.require_access(export=True)
            with self.export_file(path if path.lower().endswith('.xlsx') else path + '.xlsx', owner) as staged:
                self.write_excel(str(staged))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, self.TEXT["export_error"], exc)
            return
        messages.info(self, self.TITLE, self.TEXT["exported"])
