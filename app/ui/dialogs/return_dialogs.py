"""نوافذ شاشتي المرتجعات (المبيعات والمشتريات): اختيار الأصناف من الفواتير المرحّلة · أسباب المرتجع · البحث عن مرتجع.

``ReturnParty`` = الطرف اللي المرتجع بتاعه (عميل أو مورد): أسماء حقوله ونصوصه — كل حاجة بتختلف بين الاتنين في النوافذ دي.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.services.purchase_return_service import PAGE_SIZE, return_label
from app.services.stock_ledger_service import fmt_qty
from app.ui.common import messages
from app.ui.common.cost_entry import cost_qss
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import valid_input_dates
from app.ui.common.party_edit import PartyEdit
from app.ui.screens.purchase_invoices_screen import (
    QSS as INVOICE_QSS,
    SUPPLIER_COLUMNS,
    _cell,
    _date_edit,
    _dec,
    _pydate,
    _qdate,
    button_qss,
    money,
    num,
)

QSS = cost_qss(INVOICE_QSS.replace("purchaseInvoiceScreen", "returnScreen"))


@dataclass(frozen=True)
class ReturnParty:
    key: str                          # customer / supplier: أسماء الحقول ودوال الخدمة
    one: str                          # عميل
    name: str                         # العميل
    plural: str                       # العملاء
    note_key: str                     # رقم المستند عند الطرف، على المرتجع
    note_label: str
    invoice_ref_key: str              # رقم المستند عند الطرف، على الفاتورة
    invoice_ref_label: str
    invoices: str                     # فواتير المبيعات
    returns: str                      # مرتجعات المبيعات
    moved: str                        # بيع / شراء

    @property
    def id_key(self) -> str:
        return f"{self.key}_id"

    @property
    def name_key(self) -> str:
        return f"{self.key}_name"

    @property
    def columns(self) -> list[tuple[str, str]]:
        """أعمدة قايمة المرتجعات."""
        return [("return_no", "رقم المرتجع"), ("return_date", "التاريخ"), (self.name_key, self.name),
                (self.note_key, self.note_label), ("total", "الإجمالي"), ("status", "الحالة")]

    def search_field(self, placeholder: str, service: Any) -> PartyEdit:
        """خانة الطرف (``service.customers`` / ``suppliers``)."""
        return PartyEdit(placeholder, getattr(service, f"{self.key}s"), self.plural, columns=SUPPLIER_COLUMNS)

    def open_invoices(self, service: Any) -> Callable[..., list[dict]]:
        """فواتير الطرف اللي لسه فيها حاجة ترجع (``service.customer_invoices`` / ``supplier_invoices``)."""
        return getattr(service, f"{self.key}_invoices")


class InvoicePickerDialog(QDialog):
    """«📋 فواتير المبيعات / المشتريات» (طلب المستخدم 2026-11-28): فوق صفوف الفواتير المرحّلة اللي لسه فيها حاجة ترجع (الطرف ·
    فترة · بحث · صفحات) — والضغط على فاتورة بيعرض تفاصيلها تحت: ✔ لكل صنف + «المرتجع» (الفاضي = الفاضل كله).
    الاختيار بيفضل محفوظ وانت بتتنقّل بين الفواتير، و«إضافة المختار» بيرجّع كل الأصناف المختارة للمرتجع."""

    (L_CHECK, L_CODE, L_NAME, L_WH, L_UNIT, L_BOUGHT, L_BEFORE, L_LEFT, L_QTY, L_PRICE) = range(10)

    def __init__(self, service: Any, party: ReturnParty, parent: QWidget | None = None, *,
                 party_id: int | None, lock_party: bool, stock_kind: str,
                 currency_code: str | None, exclude_return_id: int | None, used: dict[int, Decimal]) -> None:
        super().__init__(parent)
        self.service = service
        self.party = party
        self.kind = stock_kind
        self.currency = currency_code                  # None = لسه مفيش طرف ← أي عملة (وكل المختار عملة واحدة)
        self.exclude_id = exclude_return_id
        self.used = used                               # اللي في المرتجع المفتوح من كل سطر فاتورة (بالأساسية)
        self.page = 1
        self.picks: dict[int, tuple[dict, Decimal]] = {}   # سطر الفاتورة ← (السطر، الكمية بوحدته)
        self.result: list[tuple[dict, Decimal]] = []
        self.result_party: int | None = None
        self.result_currency: str | None = None
        self._lines: list[dict] = []
        self._loading = False
        self.setWindowTitle(f"📋 {party.invoices} — اختر الأصناف المرتجعة")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setStyleSheet(QSS)
        self.resize(1100, 680)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.party_edit = party.search_field(f"كل {party.plural}", service)
        self.party_edit.set_party(party_id)
        party_find = self.party_edit.search_button()
        for w in (self.party_edit, party_find):
            w.setEnabled(not lock_party)
        if lock_party:
            self.party_edit.setToolTip(f"في المرتجع أصناف من فواتير هذا {party.name} — لا يمكن تغييره")
        today = dt.date.today()
        self.date_from, self.date_to = _date_edit(), _date_edit()
        self.date_from.setDate(_qdate(today.replace(month=1, day=1)))
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText(f"🔍 رقم الفاتورة أو {party.invoice_ref_label} أو الصنف…")
        for w, label in ((self.party_edit, party.name), (self.date_from, "من"), (self.date_to, "إلى")):
            top.addWidget(QLabel(label))
            top.addWidget(w, 2 if w is self.party_edit else 0)
            if w is self.party_edit:
                top.addWidget(party_find)
        top.addWidget(self.keyword, 2)
        layout.addLayout(top)

        split = QSplitter(Qt.Vertical)
        upper = QWidget()
        ul = QVBoxLayout(upper)
        ul.setContentsMargins(0, 0, 0, 0)
        cap = QLabel("🧾 الفواتير المرحّلة التي لها متبقٍ للإرجاع — اضغط على فاتورة لعرض تفاصيلها بالأسفل")
        cap.setObjectName("sectionTitle")
        ul.addWidget(cap)
        headers = ["رقم الفاتورة", "التاريخ", party.name, party.invoice_ref_label, "النوع", "العملة", "الإجمالي",
                   "أصناف متبقية"]
        self.invoices = QTableWidget(0, len(headers))
        self.invoices.setHorizontalHeaderLabels(headers)
        self._table_look(self.invoices, stretch=2)
        self.invoices.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._show_invoice(r))
        ul.addWidget(self.invoices, 1)
        pager = QHBoxLayout()
        self.count = QLabel("")
        self.count.setObjectName("infoLabel")
        pager.addWidget(self.count, 1)
        self.prev_button = QPushButton("→ السابق")
        self.next_button = QPushButton("التالي ←")
        for b in (self.prev_button, self.next_button):
            b.setStyleSheet(button_qss("white"))
            pager.addWidget(b)
        ul.addLayout(pager)
        split.addWidget(upper)
        lower = QWidget()
        ll = QVBoxLayout(lower)
        ll.setContentsMargins(0, 0, 0, 0)
        self.detail_title = QLabel("☰ تفاصيل الفاتورة")
        self.detail_title.setObjectName("sectionTitle")
        ll.addWidget(self.detail_title)
        headers = ["✔", "رقم الصنف", "اسم الصنف", "المخزن", "الوحدة", party.moved, "أُرجع سابقًا", "المتبقي",
                   "↩ المرتجع", "السعر"]
        self.lines = QTableWidget(0, len(headers))
        self.lines.setHorizontalHeaderLabels(headers)
        self._table_look(self.lines, stretch=self.L_NAME)
        self.lines.setEditTriggers(QAbstractItemView.AllEditTriggers)
        self.lines.itemChanged.connect(self._on_line_item)
        ll.addWidget(self.lines, 1)
        self.hint = QLabel("✔ = إرجاع المتبقي كله · أو اكتب في «المرتجع» كمية أقل (بوحدة الفاتورة) — يبقى الاختيار "
                           "محفوظًا عند الانتقال إلى فاتورة أخرى")
        self.hint.setObjectName("infoLabel")
        self.hint.setWordWrap(True)
        ll.addWidget(self.hint)
        split.addWidget(lower)
        split.setSizes([300, 320])
        layout.addWidget(split, 1)

        bottom = QHBoxLayout()
        self.picked_label = QLabel("")
        self.picked_label.setStyleSheet("font-weight:800; color:#137A38;")
        bottom.addWidget(self.picked_label, 1)
        self.all_button = QPushButton("☑ كل أصناف الفاتورة")
        self.all_button.setStyleSheet(button_qss("white"))
        self.add_button = QPushButton("＋ إضافة المختار إلى المرتجع")
        self.add_button.setStyleSheet(button_qss("green"))
        close = QPushButton("إغلاق")
        close.setStyleSheet(button_qss("gray"))
        for b in (self.all_button, self.add_button, close):
            b.setFixedHeight(34)
            bottom.addWidget(b)
        layout.addLayout(bottom)
        self.prev_button.clicked.connect(lambda: self._go(self.page - 1))
        self.next_button.clicked.connect(lambda: self._go(self.page + 1))
        self.all_button.clicked.connect(self.pick_all)
        self.add_button.clicked.connect(self.apply)
        close.clicked.connect(self.reject)
        self.keyword.textChanged.connect(lambda _t: self._go(1))
        for w in (self.date_from, self.date_to):
            w.dateChanged.connect(lambda _d: self._go(1))
        self.party_edit.value_changed.connect(lambda _v: self._go(1))
        self._rows: list[dict] = []
        self._go(1)
        self._update_picked()

    @staticmethod
    def _table_look(table: QTableWidget, stretch: int) -> None:
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(30)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(stretch, QHeaderView.Stretch)

    # ---- الفواتير ---------------------------------------------------------------
    def _args(self) -> dict[str, Any]:
        self.date_from.require_valid()
        self.date_to.require_valid()
        return {self.party.id_key: self.party_edit.currentData(), "stock_kind": self.kind,
                "currency_code": self.currency, "date_from": _pydate(self.date_from.date()),
                "date_to": _pydate(self.date_to.date()), "keyword": self.keyword.text().strip(),
                "exclude_return_id": self.exclude_id}

    def _go(self, page: int) -> None:
        try:
            total = self.service.count_returnable_invoices(**self._args())
            pages = max(1, -(-total // PAGE_SIZE))
            self.page = min(max(1, page), pages)
            self._rows = self.service.returnable_invoices(**self._args(), page=self.page)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل الفواتير", exc)
            total, pages, self._rows = 0, 1, []
        t = self.invoices
        t.blockSignals(True)
        t.setRowCount(len(self._rows))
        for r, row in enumerate(self._rows):
            cur = row["currency_code"] if row["currency_mode"] == "single" else "متعدد"
            values = [row["invoice_no"], f"{row['invoice_date']:%d-%m-%Y}", row[self.party.name_key],
                      row[self.party.invoice_ref_key] or "—", "فاتورة" if row["stock_kind"] == "invoice" else "بيان", cur,
                      money(row["total_amount"]), f"{row['remaining_lines']} من {row['line_count']}"]
            for c, value in enumerate(values):
                t.setItem(r, c, _cell(str(value), number=c == 6, bold=c == 0))
        t.setCurrentCell(0 if self._rows else -1, 0)       # selectRow مابيغيّرش الصف الحالي
        t.blockSignals(False)
        self.count.setText(f"{total} فاتورة · صفحة {self.page} من {pages}")
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self._show_invoice(t.currentRow())

    def _show_invoice(self, row: int) -> None:
        if not 0 <= row < len(self._rows):
            self._lines = []
            self.detail_title.setText("☰ تفاصيل الفاتورة — لا توجد فواتير بهذه الشروط")
            self.lines.setRowCount(0)
            return
        inv = self._rows[row]
        try:
            self._lines = self.service.invoice_lines(int(inv["id"]), self.exclude_id)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل التفاصيل", exc)
            self._lines = []
        self.detail_title.setText(f"☰ تفاصيل الفاتورة {inv['invoice_no']} — {inv[self.party.name_key]} · "
                                  f"{inv['invoice_date']:%d-%m-%Y}")
        self._loading = True
        t = self.lines
        t.setRowCount(len(self._lines))
        for r, ln in enumerate(self._lines):
            factor = Decimal(ln["factor"])
            left = self._left(ln)
            ok = left > 0 and (self.currency is None or ln["currency_code"] == self.currency)
            pick = self.picks.get(int(ln["id"]))
            check = QTableWidgetItem("")
            check.setFlags((Qt.ItemIsUserCheckable | Qt.ItemIsEnabled) if ok else Qt.ItemIsUserCheckable)
            check.setCheckState(Qt.Checked if pick else Qt.Unchecked)
            t.setItem(r, self.L_CHECK, check)
            cells = [(self.L_CODE, ln["item_code"]), (self.L_NAME, ln["item_name"] + (" (خدمي)" if ln["is_service"] else "")),
                     (self.L_WH, ln["warehouse_name"] or "—"), (self.L_UNIT, ln["unit_name"]),
                     (self.L_BOUGHT, fmt_qty(Decimal(ln["qty"]))),
                     (self.L_BEFORE, fmt_qty(Decimal(ln["returned_qty"] or 0) / factor)),
                     (self.L_LEFT, fmt_qty(left / factor)),
                     (self.L_PRICE, f"{money(ln['source_price'])} {ln['currency_code']}")]
            for c, text in cells:
                t.setItem(r, c, _cell(str(text), number=c in (self.L_BOUGHT, self.L_BEFORE, self.L_LEFT, self.L_PRICE),
                                      bold=c == self.L_LEFT, color=None if ok else "#94A3B8"))
            qty = QTableWidgetItem(num(pick[1]) if pick else "")
            qty.setTextAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
            qty.setFlags((Qt.ItemIsEditable | Qt.ItemIsEnabled | Qt.ItemIsSelectable) if ok else Qt.ItemIsSelectable)
            qty.setBackground(QColor("#FFF7ED"))
            qty.setToolTip("الكمية بوحدة الفاتورة — الخانة الفارغة مع ✔ = المتبقي كله")
            t.setItem(r, self.L_QTY, qty)
            if not ok:
                t.item(r, self.L_NAME).setToolTip("لا توجد كمية متبقية للإرجاع" if left <= 0 else
                                                  f"عملة السطر {ln['currency_code']} تختلف عن عملة المرتجع {self.currency}")
        self._loading = False

    def _left(self, ln: dict) -> Decimal:
        return max(Decimal("0"), Decimal(ln["remaining_base"]) - self.used.get(int(ln["id"]), Decimal("0")))

    # ---- الاختيار --------------------------------------------------------------
    def _set_pick(self, ln: dict, qty: Decimal | None) -> str | None:
        """بيرجّع الغلط (لو فيه) — ``qty`` None = الفاضل كله · 0 = شيل الاختيار."""
        lid = int(ln["id"])
        factor = Decimal(ln["factor"])
        left = self._left(ln) / factor
        if qty is None:
            qty = left
        if qty <= 0:
            self.picks.pop(lid, None)
            return None
        if qty > left:
            return f"{ln['item_code']}: المتبقي {fmt_qty(left)} {ln['unit_name']} فقط."
        others = {p[0][self.party.id_key] for p in self.picks.values() if int(p[0]["id"]) != lid}
        if others and ln[self.party.id_key] not in others:
            return (f"المرتجع الواحد ل{self.party.one} واحد — الأصناف المختارة من {self.party.one} آخر "
                    "(أزلها أولًا).")
        currencies = {p[0]["currency_code"] for p in self.picks.values() if int(p[0]["id"]) != lid}
        if currencies and ln["currency_code"] not in currencies:
            return "المرتجع الواحد بعملة واحدة — الأصناف المختارة بعملة أخرى."
        self.picks[lid] = (ln, qty)
        return None

    def _on_line_item(self, item: QTableWidgetItem) -> None:
        if self._loading or not 0 <= item.row() < len(self._lines):
            return
        ln = self._lines[item.row()]
        error = None
        if item.column() == self.L_CHECK:
            error = self._set_pick(ln, None if item.checkState() == Qt.Checked else Decimal("0"))
        elif item.column() == self.L_QTY:
            text = item.text().strip()
            error = self._set_pick(ln, None if not text and self.lines.item(item.row(), self.L_CHECK).checkState()
                                   == Qt.Checked else _dec(text))
        if error:
            messages.warn(self, "اختيار الأصناف", error)
        # بعد ما الإشارة تخلص: الكمية والعلامة زي ما اتحفظوا
        QTimer.singleShot(0, lambda: (self._show_invoice(self.invoices.currentRow()), self._update_picked()))

    def pick_all(self) -> None:
        """«☑ كل أصناف الفاتورة»: كل اللي فاضل من الفاتورة المعروضة."""
        errors = [e for ln in self._lines if self._left(ln) > 0 and (self.currency is None or ln["currency_code"]
                                                                   == self.currency)
                  for e in [self._set_pick(ln, None)] if e]
        if errors:
            messages.warn(self, "اختيار الأصناف", errors[0])
        self._show_invoice(self.invoices.currentRow())
        self._update_picked()

    def _update_picked(self) -> None:
        invoices = sorted({p[0]["invoice_no"] for p in self.picks.values()})
        self.picked_label.setText(f"المختار: {len(self.picks)} صنف" + (f" من {'، '.join(invoices)}" if invoices else "")
                                  if self.picks else "لم تُختر أصناف بعد")
        self.add_button.setText(f"＋ إضافة المختار إلى المرتجع ({len(self.picks)})" if self.picks
                                else "＋ إضافة المختار إلى المرتجع")
        self.add_button.setEnabled(bool(self.picks))

    def apply(self) -> None:
        if not valid_input_dates(self):
            return
        if not self.picks:
            return
        self.result = list(self.picks.values())
        first = self.result[0][0]
        self.result_party = int(first[self.party.id_key])
        self.result_currency = first["currency_code"]
        self.accept()


class ReasonsDialog(QDialog):
    """«⚙ أسباب المرتجع»: إضافة · تعديل الاسم · إيقاف / تشغيل · مسح (اللي اتستعمل بيتوقف بس)."""

    def __init__(self, service: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.selected_id: int | None = None
        self.setWindowTitle("أسباب المرتجع")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(420, 420)
        layout = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._on_pick)
        layout.addWidget(self.list, 1)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("اسم السبب")
        layout.addWidget(self.name_edit)
        self.active_box = QCheckBox("نشط")
        self.active_box.setChecked(True)
        layout.addWidget(self.active_box)
        row = QHBoxLayout()
        self.add_button = QPushButton("＋ إضافة")
        self.add_button.setStyleSheet(button_qss("green"))
        self.save_button = QPushButton("💾 حفظ التعديل")
        self.save_button.setStyleSheet(button_qss("blue"))
        self.delete_button = QPushButton("🗑 مسح")
        self.delete_button.setStyleSheet(button_qss("red"))
        close = QPushButton("إغلاق")
        close.setStyleSheet(button_qss("gray"))
        for b in (self.add_button, self.save_button, self.delete_button, close):
            row.addWidget(b)
        layout.addLayout(row)
        self.add_button.clicked.connect(self.add_reason)
        self.save_button.clicked.connect(self.save_reason)
        self.delete_button.clicked.connect(self.delete_reason)
        close.clicked.connect(self.accept)
        self._reload()

    def _reload(self, select: int | None = None) -> None:
        self.list.clear()
        for r in self.service.reasons():
            item = QListWidgetItem(r["name_ar"] + ("" if r["is_active"] else "  (موقوف)"))
            item.setData(Qt.UserRole, r)
            self.list.addItem(item)
            if r["id"] == select:
                self.list.setCurrentItem(item)

    def _current(self) -> dict | None:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _on_pick(self, *_args: Any) -> None:
        row = self._current()
        if row:
            self.name_edit.setText(row["name_ar"])
            self.active_box.setChecked(bool(row["is_active"]))

    def add_reason(self) -> None:
        try:
            self.selected_id = self.service.save_reason(None, self.name_edit.text())
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر الإضافة", exc)
            return
        self._reload(self.selected_id)

    def save_reason(self) -> None:
        row = self._current()
        if row is None:
            return
        try:
            self.service.save_reason(int(row["id"]), self.name_edit.text(), self.active_box.isChecked())
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر الحفظ", exc)
            return
        self._reload(int(row["id"]))

    def delete_reason(self) -> None:
        row = self._current()
        if row is None or not messages.ask_yes_no(self, "مسح السبب", f"مسح «{row['name_ar']}»؟"):
            return
        try:
            self.service.delete_reason(int(row["id"]))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر المسح", exc)
            return
        self._reload()


class ReturnSearchDialog(QDialog):
    """البحث عن مرتجع (F1): فترة + حالة + كلمة (رقم / طرف / إشعار / صنف / فاتورة) + صفحات 50."""

    def __init__(self, service: Any, party: ReturnParty, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.selected_id: Any = None
        self.page = 1
        self.setWindowTitle(f"بحث — {party.returns}")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(900, 560)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        today = dt.date.today()
        self.date_from, self.date_to = _date_edit(), _date_edit()
        self.date_from.setDate(_qdate(today.replace(month=1, day=1)))
        self.status = QComboBox()
        for text, value in (("الكل", "all"), ("مسودات", "draft"), ("مرحّلة", "posted")):
            self.status.addItem(text, value)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText(f"🔍 رقم المرتجع أو {party.name} أو رقم الإشعار أو الصنف أو رقم الفاتورة…")
        for w, label in ((self.date_from, "من"), (self.date_to, "إلى"), (self.status, "الحالة")):
            top.addWidget(QLabel(label))
            top.addWidget(w)
        top.addWidget(self.keyword, 1)
        layout.addLayout(top)
        self.table = DataTable(party.columns, formatter=self._format)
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
            bottom.addWidget(b)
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

    @staticmethod
    def _format(key: str, value: Any, row: dict) -> str:
        if key == "return_no":
            return return_label(row)
        if key == "return_date":
            return value.strftime("%d-%m-%Y") if value else ""
        if key == "total":
            return f"{money(row['total_amount'])} {row['currency_code']}"
        if key == "status":
            return "مرحّل ✔" if value == "posted" else "مسودة"
        return "" if value is None else str(value)

    def _args(self) -> tuple:
        self.date_from.require_valid()
        self.date_to.require_valid()
        return (_pydate(self.date_from.date()), _pydate(self.date_to.date()), self.status.currentData(),
                self.keyword.text().strip())

    def _go(self, page: int) -> None:
        try:
            counts = self.service.count_returns(*self._args())
            pages = max(1, -(-counts["total"] // PAGE_SIZE))
            self.page = min(max(1, page), pages)
            rows = self.service.list_returns(*self._args(), page=self.page)
        except Exception as exc:  # noqa: BLE001
            self.table.set_rows([])
            self.count.clear()
            messages.show_error(self, "تعذّر البحث", exc)
            return
        self.table.set_rows(rows)
        if rows:
            self.table.select_index(0)
        self.count.setText(f"{counts['total']} مرتجع (مسودات {counts['drafts']} · مرحّلة {counts['posted']}) · "
                           f"صفحة {self.page} من {pages}")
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


__all__ = ["InvoicePickerDialog", "QSS", "ReasonsDialog", "ReturnParty", "ReturnSearchDialog"]
