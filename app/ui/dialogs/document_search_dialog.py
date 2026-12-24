"""نافذة البحث عن مستند (F1 أو «🔍 بحث»): فترة + حالة + كلمة + صفحات 50 — والدبل كليك أو «فتح» بيختار."""

from __future__ import annotations

import datetime as dt
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from app.services.purchase_invoice_service import invoice_label
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import valid_input_dates
from app.ui.common.document_style import _date_edit, _pydate, _qdate, button_qss, money

PAGE_SIZE = 50


class DocumentSearchDialog(QDialog):
    """``counts`` و``rows`` = دالتين الخدمة ``(من، إلى، الحالة، الكلمة)`` و``rows`` بـ ``page`` · ``words`` = (الاسم، جمع
    المرحّل) في سطر العدد · ``period`` = الفترة اللي بيفتح عليها (من أول السنة لحد النهارده)."""

    def __init__(self, title: str, columns: list[tuple[str, str]], counts: Callable[..., dict[str, int]],
                 rows: Callable[..., list[dict]], formatter: Callable[[str, Any, dict], str], *, placeholder: str,
                 words: tuple[str, str], period: tuple[dt.date, dt.date] | None = None, width: int = 900,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._counts, self._rows, self._words = counts, rows, words
        self.selected_id: Any = None
        self.page = 1
        self.setWindowTitle(title)
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(width, 560)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        today = dt.date.today()
        self.date_from, self.date_to = _date_edit(), _date_edit()
        for edit, day in zip((self.date_from, self.date_to), period or (today.replace(month=1, day=1), today)):
            edit.setDate(_qdate(day))
        self.status = QComboBox()
        for text, value in (("الكل", "all"), ("مسودات", "draft"), (words[1], "posted")):
            self.status.addItem(text, value)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText(placeholder)
        for w, label in ((self.date_from, "من"), (self.date_to, "إلى"), (self.status, "الحالة")):
            top.addWidget(QLabel(label))
            top.addWidget(w)
        top.addWidget(self.keyword, 1)
        layout.addLayout(top)
        self.table = DataTable(columns, formatter=formatter)
        layout.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        self.count = QLabel("")
        bottom.addWidget(self.count, 1)
        self.prev_button = QPushButton("→ السابق")
        self.next_button = QPushButton("التالي ←")
        choose = QPushButton("فتح")
        choose.setStyleSheet(button_qss("green"))
        close = QPushButton("إغلاق")
        close.setStyleSheet(button_qss("gray"))
        for b in (self.prev_button, self.next_button, choose, close):
            b.setAutoDefault(b is choose)                # Enter = «فتح»
            bottom.addWidget(b)
        choose.setDefault(True)
        layout.addLayout(bottom)
        self.prev_button.clicked.connect(lambda: self._go(self.page - 1))
        self.next_button.clicked.connect(lambda: self._go(self.page + 1))
        choose.clicked.connect(self._choose)
        close.clicked.connect(self.reject)
        self.table.doubleClicked.connect(lambda _i: self._choose())
        self.keyword.textChanged.connect(lambda _t: self._go(1))
        for w in (self.date_from, self.date_to):
            w.dateChanged.connect(lambda _d: self._go(1))
        self.status.currentIndexChanged.connect(lambda _i: self._go(1))
        self._go(1)
        self.keyword.setFocus()

    def _args(self) -> tuple:
        self.date_from.require_valid()
        self.date_to.require_valid()
        return (_pydate(self.date_from.date()), _pydate(self.date_to.date()), self.status.currentData(),
                self.keyword.text().strip())

    def _go(self, page: int) -> None:
        try:
            counts = self._counts(*self._args())
            pages = max(1, -(-counts["total"] // PAGE_SIZE))
            self.page = min(max(1, page), pages)
            rows = self._rows(*self._args(), page=self.page, page_size=PAGE_SIZE)
        except Exception as exc:  # noqa: BLE001
            self.table.set_rows([])
            self.count.clear()
            messages.show_error(self, "تعذّر البحث", exc)
            return
        self.table.set_rows(rows)
        if rows:
            self.table.select_index(0)
        self.count.setText(f"{counts['total']} {self._words[0]} (مسودات {counts['drafts']} · {self._words[1]} "
                           f"{counts['posted']}) · صفحة {self.page} من {pages}")
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)

    def _choose(self) -> None:
        if not valid_input_dates(self):
            return
        record_id = self.table.current_id()
        if record_id is None:
            return
        self.selected_id = record_id
        self.accept()


def format_invoice(key: str, value: Any, row: dict) -> str:
    """خلية في نافذة البحث عن الفواتير (بيع وشراء)."""
    if key == "invoice_no":
        return invoice_label(row)
    if key == "invoice_date":
        return value.strftime("%d-%m-%Y") if value else ""
    if key == "total":
        return f"{money(row['total_amount'])} {row['currency_code'] if row['currency_mode'] == 'single' else 'ج'}"
    if key == "status":
        return "مرحّلة ✔" if value == "posted" else "مسودة"
    return "" if value is None else str(value)


__all__ = ["DocumentSearchDialog", "format_invoice"]
