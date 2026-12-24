"""شاشة «فروق التكلفة» — النموذج 1 من mockups/phase8/02_cost_differences.html (اختيار المستخدم 2026-11-29):
«زي فاتورة البيع: الإجماليات يمين والجدول جنبها» — و**دوسة على الصف = تفاصيل المستند في شاشة منبثقة** (طلب المستخدم).

```
⚖️ فروق التكلفة                                                                         المستخدم · التاريخ
[⟳ تحديث][📒 قيّد الفروق (3)][☑ اختار الكل][☐ شيل الاختيار][↩ إلغاء القيد][⇩ تصدير][⇥ خروج] ☐ إظهار اللي صافيه صفر
┌ 🔎 الفلاتر: عرض [مستني القيد ▾] · من · إلى · نوع المستند · الصنف 🔍 ────────────────────────────────────────┐
┌ ∑ الإجماليات (340) ─┐ ┌ ☰ المستندات اللي تكلفتها اتغيّرت ──────────────────────────────────────────────────┐
│ المختار · زادت ·    │ │ ☑ │ النوع │ الرقم │ التاريخ │ العميل / الجهة │ الأصناف │ اتقيّد │ الصح │ الفرق │ على    │
│ قلّت · ■ الصافي     │ │   (دوسة على الصف ← 📦 التفاصيل منبثقة: الأصناف · اللي اتقيّد والصح · إيه اللي غيّر التكلفة) │
│ تاريخ القيد         │ │                                                                                       │
│ 1105 · الدفتر · الفرق│ └ n مستند · المختار · صافي الفروق ──────────────────────────────────────────────────────┘
└─────────────────────┘
```
* «📒 قيّد الفروق» = **قيد لكل مستند مختار** (CV-2026-…) بتاريخ القيد — البيع ومرتجعه على «تكلفة المبيعات»، والباقي على
  «فروق تكلفة المخزون»، والطرف التاني المخزون من نوع الصنف. بعده الجدول بيفضى والمطابقة بتبقى صفر.
* عرض «قيود الفروق»: القيود اللي اتعملت (مرحّل / ملغي) و«↩ إلغاء القيد» بالصلاحية.
* الصلاحيات: عرض · تصدير · ترحيل (= قيّد الفروق) · إلغاء الترحيل (= إلغاء القيد).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.security.session import SESSION
from app.services.cost_difference_service import CostDifferenceService
from app.services.errors import BusinessError, ConcurrentEditError
from app.ui.common import messages
from app.ui.common.base_screen import MODE_NAMES, BaseScreen, export_rows_to_excel
from app.ui.common.lookup_edit import LookupEdit
from app.ui.dialogs.lookup_dialog import LookupDialog
from app.ui.screens.purchase_invoices_screen import QSS as _PURCHASE_QSS
from app.ui.screens.purchase_invoices_screen import _date_edit, _pydate, _qdate, button_qss, money

QSS = _PURCHASE_QSS.replace("QWidget#purchaseInvoiceScreen", "QWidget#costDifferencesScreen")
UP, DOWN, MUTED = "#B91C1C", "#087443", "#64748B"
PENDING, ADJUSTMENTS = "pending", "adjustments"
PENDING_HEADERS = ["☑", "نوع المستند", "الرقم", "التاريخ", "العميل / الجهة", "الأصناف", "اتقيّد", "الصح دلوقتي",
                   "الفرق", "هيتقيّد على"]
ADJ_HEADERS = ["رقم القيد", "تاريخ القيد", "المستند", "نوعه", "تاريخه", "الفرق", "على", "الحالة", "بواسطة"]
ZERO = Decimal("0")


def signed(value: Any) -> str:
    v = Decimal(str(value or 0))
    return "صفر" if v == 0 else f"⁦{'+' if v > 0 else '−'}{abs(v):,.2f}⁩"     # LRI…PDI: الإشارة مابتتقلبش في RTL


def _d(value: Any) -> str:
    return f"{value:%d/%m/%Y}" if isinstance(value, (dt.date, dt.datetime)) else str(value or "")


def _item(text: str, *, number: bool = False, color: str | None = None, bold: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment((Qt.AlignLeft if number else Qt.AlignCenter) | Qt.AlignAbsolute | Qt.AlignVCenter)
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    if color:
        item.setForeground(QColor(color))
    if bold:
        font = item.font()
        font.setBold(True)
        item.setFont(font)
    return item


def _diff_color(value: Any) -> str:
    v = Decimal(str(value or 0))
    return UP if v > 0 else DOWN if v < 0 else MUTED


def _table(headers: list[str], stretch: int | None = None) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    if stretch is None:
        table.horizontalHeader().setStretchLastSection(True)
    else:
        table.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return table


class CostDifferencesScreen(BaseScreen):
    MODULE = "inv"
    TARGET = "cost_differences"
    TITLE = "فروق التكلفة"
    ICON = "⚖️"
    COLUMNS = [("source_no", "المستند"), ("type_name", "النوع"), ("doc_date", "التاريخ"), ("party", "العميل / الجهة"),
               ("diff", "الفرق")]

    def __init__(self, service: CostDifferenceService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or CostDifferenceService()
        self._rows: list[dict[str, Any]] = []
        self._checked: set[str] = set()
        self._seen: set[str] = set()              # اللي ظهر قبل كده (الجديد بيتعلّم لوحده — اللي شلت علامته بيفضل من غير)
        self._view = PENDING
        self._summary: dict[str, Decimal] | None = None
        self._filling = False
        super().__init__(parent)
        self.reload()

    # ---- البناء ------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setObjectName("costDifferencesScreen")
        self.setStyleSheet(QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 8)
        root.setSpacing(6)
        root.addWidget(self._build_title())
        root.addWidget(self._build_toolbar())
        root.addWidget(self._build_filters())
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._build_side())                 # RTL: أول عنصر = يمين
        row.addWidget(self._build_list_card(), 1)
        root.addLayout(row, 1)
        hidden = self._build_list_box()                   # الـ Base محتاجها — مابتبانش
        hidden.setParent(self)
        hidden.hide()

    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(6)
        label = QLabel(title)
        label.setObjectName("sectionTitle")
        layout.addWidget(label)
        return card, layout

    def _build_title(self) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(4, 0, 4, 0)
        left = QVBoxLayout()
        left.setSpacing(0)
        title = QLabel(f"{self.ICON}  {self.TITLE}")
        title.setObjectName("titleLabel")
        left.addWidget(title)
        sub = QLabel("المستندات اللي تكلفة بضاعتها اتغيّرت بعد ما اتقيّدت (شراء بتاريخ قديم · إلغاء ترحيل · بيع من غير "
                     "رصيد اتصلّح) — والفرق بيتقيّد بزرار")
        sub.setObjectName("subtitleLabel")
        left.addWidget(sub)
        row.addLayout(left, 1)
        user = (SESSION.user or {}).get("full_name") or SESSION.username or ""
        meta = QLabel(f"المستخدم: {user}\nالتاريخ: {dt.date.today():%d-%m-%Y}")
        meta.setObjectName("metaLabel")
        meta.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        row.addWidget(meta)
        return box

    def _tb(self, text: str, kind: str, slot, tip: str = "") -> QPushButton:
        button = QPushButton(text)
        button.setFixedHeight(34)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(button_qss(kind))
        font = QFont(button.font())
        font.setPixelSize(12)
        font.setBold(True)
        button.setFont(font)
        button.setMinimumWidth(QFontMetrics(font).horizontalAdvance(text) + 24)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def _build_toolbar(self) -> QFrame:
        bar = QFrame()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.refresh_button = self._tb("⟳ تحديث", "blue", self.reload, "يقرا الفروق والمطابقة من القاعدة تاني")
        self.book_button = self._tb("📒 قيّد الفروق (0)", "green", self.book_selected,
                                    "قيد لكل مستند مختار بتاريخ القيد")
        self.all_button = self._tb("☑ اختار الكل", "white", lambda: self._check_all(True))
        self.none_button = self._tb("☐ شيل الاختيار", "white", lambda: self._check_all(False))
        self.cancel_adj_button = self._tb("↩ إلغاء القيد", "blue", self.cancel_selected,
                                          "من عرض «قيود الفروق»: القيد بيتلغي والفرق بيرجع يستنى")
        self.export_button = self._tb("⇩ تصدير", "gray", self.export_excel, "الجدول اللي قدامك لإكسل")
        self.exit_button = self._tb("⇥ خروج", "gray", self.close)
        for button, visible in ((self.refresh_button, True), (self.book_button, self.has_action("post")),
                                (self.all_button, True), (self.none_button, True),
                                (self.cancel_adj_button, self.has_action("unpost")),
                                (self.export_button, self.has_action("export")), (self.exit_button, True)):
            layout.addWidget(button)
            button.setVisible(visible)
        layout.addSpacing(8)
        self.zero_check = QCheckBox("إظهار اللي صافيه صفر")
        self.zero_check.setToolTip("التحويل بين مخزنين بنفس النوع: الخارج والداخل اتغيّروا بنفس القيمة — مالوش قيد")
        self.zero_check.toggled.connect(lambda _on: self.reload())
        layout.addWidget(self.zero_check)
        layout.addStretch(1)
        # أزرار الـ Base اللي الشاشة دي مابتستعملهاش (الأوضاع بتتعامل معاها) — مخفية.
        self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button = (
            QPushButton() for _ in range(5))
        for button in (self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button):
            button.setParent(bar)
            button.hide()
        self.mode_badge = QLabel(MODE_NAMES["view"])
        self.mode_badge.setParent(bar)
        self.mode_badge.hide()
        return bar

    def _field(self, label: str, widget: QWidget, button: QPushButton | None = None) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        lay.addWidget(caption)
        if button is None:
            lay.addWidget(widget)
        else:
            row = QHBoxLayout()
            row.setSpacing(5)
            row.addWidget(widget, 1)
            row.addWidget(button)
            lay.addLayout(row)
        return box

    def _build_filters(self) -> QFrame:
        card, layout = self._card("🔎 الفلاتر")
        grid = QHBoxLayout()
        grid.setSpacing(18)
        self.view_combo = QComboBox()
        self.view_combo.addItem("⏳ مستني القيد", PENDING)
        self.view_combo.addItem("📒 قيود الفروق اللي اتعملت", ADJUSTMENTS)
        self.view_combo.currentIndexChanged.connect(self._on_view)
        today = dt.date.today()
        self.from_edit, self.to_edit = _date_edit(), _date_edit()
        self.from_edit.setDate(_qdate(dt.date(today.year - 1, 1, 1)))
        self.to_edit.setDate(_qdate(dt.date(today.year, 12, 31)))
        self.type_combo = QComboBox()
        self.type_combo.addItem("الكل", None)
        try:
            for t in self.service.doc_types():
                self.type_combo.addItem(t["name_ar"], t["code"])
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
        self.item_edit = LookupEdit("كل الأصناف")
        self._items: list[dict] = []
        try:
            self._items = self.service.items()
        except Exception:  # noqa: BLE001
            self._items = []
        self.item_edit.set_items([(int(i["id"]), i["code"], f"{i['code']} · {i['name']}") for i in self._items])
        find = QPushButton("🔍")
        find.setObjectName("lookupButton")
        find.setFixedSize(30, 30)
        find.setCursor(Qt.PointingHandCursor)
        find.setToolTip("اختار صنف")
        find.clicked.connect(self._pick_item)
        for label, widget, button, stretch in (("عرض", self.view_combo, None, 2), ("من تاريخ", self.from_edit, None, 1),
                                               ("إلى", self.to_edit, None, 1), ("نوع المستند", self.type_combo, None, 2),
                                               ("الصنف", self.item_edit, find, 3)):
            grid.addWidget(self._field(label, widget, button), stretch)
        layout.addLayout(grid)
        for signal in (self.from_edit.dateChanged, self.to_edit.dateChanged, self.type_combo.currentIndexChanged,
                       self.item_edit.value_changed):
            signal.connect(lambda *_a: self.reload())
        return card

    def _sum_row(self, caption: str) -> tuple[QFrame, QLabel]:
        frame = QFrame()
        frame.setObjectName("summaryRow")
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 4, 10, 4)
        label = QLabel(caption)
        value = QLabel("")
        value.setObjectName("sumValue")
        value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(value)
        return frame, value

    def _build_side(self) -> QFrame:
        card, layout = self._card("∑ الإجماليات")
        card.setFixedWidth(340)
        f1, self.count_value = self._sum_row("المستندات المختارة")
        f2, self.up_value = self._sum_row("تكلفة زادت (التكلفة مدين)")
        f3, self.down_value = self._sum_row("تكلفة قلّت (المخزون مدين)")
        for frame in (f1, f2, f3):
            layout.addWidget(frame)
        net = QFrame()
        net.setObjectName("netBox")
        net_row = QHBoxLayout(net)
        net_row.setContentsMargins(12, 8, 12, 8)
        caption = QLabel("صافي اللي هيتقيّد")
        caption.setObjectName("netLabel")
        self.net_value = QLabel("")
        self.net_value.setObjectName("netValue")
        net_row.addWidget(caption)
        net_row.addStretch(1)
        net_row.addWidget(self.net_value)
        layout.addWidget(net)
        date_frame = QFrame()
        date_frame.setObjectName("summaryRow")
        date_row = QHBoxLayout(date_frame)
        date_row.setContentsMargins(10, 4, 10, 4)
        date_row.addWidget(QLabel("تاريخ القيد"))
        date_row.addStretch(1)
        self.date_edit = _date_edit()
        self.date_edit.setFixedWidth(130)
        self.date_edit.setToolTip("لازم في فترة مفتوحة ومش قبل تاريخ أي مستند مختار")
        date_row.addWidget(self.date_edit)
        layout.addWidget(date_frame)
        f4, self.accounts_value = self._sum_row("رصيد حسابات «المخزون»")
        f5, self.ledger_value = self._sum_row("قيمة دفتر المخزون")
        f6, self.gap_value = self._sum_row("الفرق دلوقتي ← بعد القيد")
        for frame in (f4, f5, f6):
            layout.addWidget(frame)
        self.ready_label = QLabel("")
        self.ready_label.setWordWrap(True)
        layout.addWidget(self.ready_label)
        layout.addStretch(1)
        return card

    def _build_list_card(self) -> QFrame:
        card, layout = self._card("☰ المستندات اللي تكلفتها اتغيّرت")
        self.list_title = card.findChild(QLabel)
        self.grid = _table(PENDING_HEADERS)
        self.grid.cellClicked.connect(self._on_cell)
        self.grid.itemChanged.connect(self._on_item_changed)
        self.grid.setToolTip("دوسة على الصف = تفاصيل المستند · العلامة ☑ = يتقيّد")
        layout.addWidget(self.grid, 1)
        footer = QFrame()
        footer.setObjectName("tableFooter")
        frow = QHBoxLayout(footer)
        frow.setContentsMargins(12, 6, 12, 6)
        self.footer_count = QLabel("")
        self.footer_net = QLabel("")
        self.footer_net.setObjectName("sumValue")
        frow.addWidget(self.footer_count)
        frow.addStretch(1)
        frow.addWidget(self.footer_net)
        layout.addWidget(footer)
        hint = QLabel("دوسة على أي صف ← تفاصيل المستند (الأصناف · اللي اتقيّد والصح · إيه اللي غيّر التكلفة) في شاشة "
                      "منبثقة")
        hint.setObjectName("infoLabel")
        layout.addWidget(hint)
        return card

    # ---- نقاط الـ Base (الشاشة مالهاش فورم) -----------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def fetch_rows(self, keyword: str) -> list[dict]:
        return []

    def fetch_record(self, record_id: Any) -> dict | None:
        return None

    def fill_form(self, record: dict) -> None:
        pass

    def clear_form(self) -> None:
        pass

    def open_lookup(self) -> None:
        self.from_edit.setFocus()

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        self.export_button.setEnabled(self.can("export"))
        self._update_buttons()

    # ---- القراية -----------------------------------------------------------
    def _filters(self) -> dict[str, Any]:
        return {"date_from": _pydate(self.from_edit.date()), "date_to": _pydate(self.to_edit.date()),
                "source_type": self.type_combo.currentData()}

    def reload(self) -> None:
        if not hasattr(self, "grid"):
            return
        try:
            if self._view == PENDING:
                self._rows = self.service.pending(**self._filters(), item_id=self.item_edit.currentData(),
                                                  show_zero=self.zero_check.isChecked())
                ids = {r["id"] for r in self._rows}
                self._checked = {i for i in self._checked if i in ids} | {
                    r["id"] for r in self._rows if r["diff"] != 0 and r["id"] not in self._seen}
                self._seen |= ids
            else:
                self._rows = self.service.adjustments(**self._filters())
            self._summary = self.service.summary()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
            self._rows, self._summary = [], None
        self._fill()

    def _on_view(self) -> None:
        self._view = self.view_combo.currentData() or PENDING
        self.list_title.setText("☰ المستندات اللي تكلفتها اتغيّرت" if self._view == PENDING
                                else "☰ قيود فروق التكلفة اللي اتعملت")
        self.zero_check.setEnabled(self._view == PENDING)
        self.item_edit.setEnabled(self._view == PENDING)
        self.reload()

    def _fill(self) -> None:
        self._filling = True
        headers = PENDING_HEADERS if self._view == PENDING else ADJ_HEADERS
        self.grid.clear()
        self.grid.setColumnCount(len(headers))
        self.grid.setHorizontalHeaderLabels(headers)
        self.grid.setRowCount(len(self._rows))
        for i, r in enumerate(self._rows):
            if self._view == PENDING:
                check = QTableWidgetItem("")
                check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                check.setCheckState(Qt.Checked if r["id"] in self._checked else Qt.Unchecked)
                cells = [check, _item(r["type_name"]), _item(r["source_no"]), _item(_d(r["doc_date"])),
                         _item(r["party"] or ""), _item(r["items_label"]), _item(money(r["booked"]), number=True),
                         _item(money(r["current"]), number=True),
                         _item(signed(r["diff"]), number=True, color=_diff_color(r["diff"]), bold=True),
                         _item(r["account"])]
            else:
                cells = [_item(r["adj_no"], bold=True), _item(_d(r["adj_date"])), _item(r["source_no"]),
                         _item(r["type_name"]), _item(_d(r["source_date"])),
                         _item(signed(r["amount"]), number=True, color=_diff_color(r["amount"]), bold=True),
                         _item(r["account"]),
                         _item(r["status_label"], color=DOWN if r["status"] == "posted" else MUTED),
                         _item(r["created_by_name"] or "")]
            for c, cell in enumerate(cells):
                self.grid.setItem(i, c, cell)
        self._filling = False
        self._refresh_totals()

    # ---- الإجماليات --------------------------------------------------------
    def _chosen(self) -> list[dict]:
        return [r for r in self._rows if self._view == PENDING and r["id"] in self._checked and r["diff"] != 0]

    def _refresh_totals(self) -> None:
        chosen = self._chosen()
        up = sum((r["diff"] for r in chosen if r["diff"] > 0), ZERO)
        down = sum((-r["diff"] for r in chosen if r["diff"] < 0), ZERO)
        net = up - down
        self.count_value.setText(str(len(chosen)))
        self.up_value.setText(money(up))
        self.up_value.setStyleSheet(f"color:{UP};")
        self.down_value.setText(money(down))
        self.down_value.setStyleSheet(f"color:{DOWN};")
        self.net_value.setText(signed(net))
        s = self._summary or {}
        gap = s.get("gap", ZERO)
        after = gap - net
        self.accounts_value.setText(money(s.get("accounts", ZERO)))
        self.ledger_value.setText(money(s.get("ledger", ZERO)))
        self.gap_value.setText(f"{money(gap)} ← {money(after)}")
        self.gap_value.setStyleSheet(f"color:{DOWN if after == 0 else UP};")
        if self._view == PENDING:
            total = sum((r["diff"] for r in self._rows), ZERO)
            self.footer_count.setText(f"{len(self._rows)} مستند · المختار {len(chosen)}")
            self.footer_net.setText(f"صافي الفروق: {signed(total)}")
        else:
            posted = [r for r in self._rows if r["status"] == "posted"]
            self.footer_count.setText(f"{len(self._rows)} قيد · المرحّل {len(posted)}")
            self.footer_net.setText(f"صافي المرحّل: {signed(sum((r['amount'] for r in posted), ZERO))}")
        self._update_buttons()

    def _ready(self) -> tuple[bool, str]:
        if self._view != PENDING:
            return False, "ℹ «↩ إلغاء القيد» على القيد المختار — والفرق بيرجع يستنى في «مستني القيد»."
        if not self.can("post"):
            return False, "✖ مالكش صلاحية «قيّد الفروق»."
        chosen = self._chosen()
        if not chosen:
            return False, ("✔ مفيش فروق مستنية القيد — «المخزون» مطابق لدفتر المخزون." if not self._rows
                           else "✖ علّم على المستندات اللي عايز تقيّدها.")
        entry = _pydate(self.date_edit.date())
        early = [r["source_no"] for r in chosen if r["doc_date"] > entry]
        if early:
            return False, f"✖ تاريخ القيد قبل تاريخ {'، '.join(early[:3])}."
        return True, f"✔ جاهز — «📒 قيّد الفروق» هيعمل {len(chosen)} قيد (قيد لكل مستند) بتاريخ {entry:%d/%m/%Y}."

    def _update_buttons(self) -> None:
        if not hasattr(self, "ready_label"):
            return
        ok, text = self._ready()
        self.ready_label.setText(text)
        self.ready_label.setStyleSheet(f"color:{DOWN if text.startswith('✔') else UP if text.startswith('✖') else MUTED};"
                                       "font-weight:800;")
        n = len(self._chosen())
        self.book_button.setText(f"📒 قيّد الفروق ({n})")
        self.book_button.setEnabled(ok)
        self.all_button.setEnabled(self._view == PENDING)
        self.none_button.setEnabled(self._view == PENDING)
        row = self._current()
        self.cancel_adj_button.setEnabled(self._view == ADJUSTMENTS and self.can("unpost") and row is not None
                                          and row.get("status") == "posted")

    # ---- الجدول -------------------------------------------------------------
    def _current(self) -> dict | None:
        if not hasattr(self, "grid"):
            return None
        picked = self.grid.selectionModel().selectedRows()
        i = picked[0].row() if picked else self.grid.currentRow()
        return self._rows[i] if 0 <= i < len(self._rows) else None

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or self._view != PENDING or item.column() != 0:
            return
        key = self._rows[item.row()]["id"]
        if item.checkState() == Qt.Checked:
            self._checked.add(key)
        else:
            self._checked.discard(key)
        self._refresh_totals()

    def _check_all(self, on: bool) -> None:
        if self._view != PENDING:
            return
        ids = {r["id"] for r in self._rows}
        self._checked = (self._checked | ids) if on else (self._checked - ids)
        self._fill()

    def _on_cell(self, row: int, column: int) -> None:
        self._update_buttons()
        if self._view == PENDING and column != 0:
            self.open_detail(row)

    def open_detail(self, row: int) -> None:
        r = self._rows[row] if 0 <= row < len(self._rows) else None
        if r is None:
            return
        try:
            detail = self.service.detail(r["source_type"], r["source_id"])
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل التفاصيل", exc)
            return
        CostDetailDialog(r, detail, self).exec()

    def _pick_item(self) -> None:
        rows = [{"id": int(i["id"]), "code": i["code"], "name": i["name"]} for i in self._items]
        dialog = LookupDialog("الأصناف", [("code", "الكود"), ("name", "الصنف")], rows, None, self)
        if dialog.exec() and dialog.selected_id is not None:
            self.item_edit.set_value(dialog.selected_id)

    # ---- القيد والإلغاء ----------------------------------------------------
    def book_selected(self) -> None:
        ok, text = self._ready()
        if not ok:
            messages.warn(self, "قيّد الفروق", text.lstrip("✖ "))
            return
        chosen = self._chosen()
        entry = _pydate(self.date_edit.date())
        net = sum((r["diff"] for r in chosen), ZERO)
        if not messages.ask_yes_no(self, "قيّد الفروق",
                                   f"هيتعمل {len(chosen)} قيد فروق تكلفة (قيد لكل مستند) بتاريخ {entry:%d/%m/%Y}\n"
                                   f"صافي التكلفة: {signed(net)}\nتكمل؟"):
            return
        try:
            made = self.service.book([{"source_type": r["source_type"], "source_id": r["source_id"], "diff": r["diff"]}
                                      for r in chosen], entry)
        except BusinessError as exc:
            messages.show_error(self, "مااتقيّدش", exc)
            self.reload()
            return
        self._checked -= {r["id"] for r in chosen}
        self.reload()
        lines = "\n".join(f"{m['adj_no']} ← {m['source_no']} ({signed(m['amount'])})" for m in made[:12])
        more = f"\n… و{len(made) - 12} قيد كمان" if len(made) > 12 else ""
        messages.info(self, "قيّد الفروق", f"اتعمل {len(made)} قيد فروق تكلفة:\n{lines}{more}")

    def cancel_selected(self) -> None:
        row = self._current()
        if self._view != ADJUSTMENTS or row is None or row.get("status") != "posted":
            messages.warn(self, "إلغاء القيد", "اختار قيد مرحّل من عرض «قيود الفروق اللي اتعملت».")
            return
        if not messages.ask_yes_no(self, "إلغاء القيد",
                                   f"إلغاء قيد الفروق {row['adj_no']} ({row['source_no']} — {signed(row['amount'])})؟\n"
                                   "قيد اليومية هيتمسح والفرق هيرجع يستنى القيد."):
            return
        try:
            self.service.cancel(row["id"], row["row_version"])
        except ConcurrentEditError as exc:
            messages.show_error(self, "اتعدّل من جهاز تاني", exc)
        except BusinessError as exc:
            messages.show_error(self, "مااتلغاش", exc)
        self.reload()

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export"):
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self.TITLE}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        if self._view == PENDING:
            columns = [("type_name", "نوع المستند"), ("source_no", "الرقم"), ("doc_date", "التاريخ"),
                       ("party", "العميل / الجهة"), ("items_label", "الأصناف"), ("booked", "اتقيّد"),
                       ("current", "الصح دلوقتي"), ("diff", "الفرق"), ("account", "هيتقيّد على")]
        else:
            columns = [("adj_no", "رقم القيد"), ("adj_date", "تاريخ القيد"), ("source_no", "المستند"),
                       ("type_name", "نوعه"), ("amount", "الفرق"), ("account", "على"), ("status_label", "الحالة"),
                       ("created_by_name", "بواسطة")]

        def fmt(key: str, value: Any, _row: dict) -> str:
            if key in ("booked", "current"):
                return money(value)
            if key in ("diff", "amount"):
                return signed(value)
            return _d(value) if isinstance(value, dt.date) else str(value or "")

        try:
            export_rows_to_excel(Path(path), self.TITLE, columns, self._rows, fmt,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر {len(self._rows)} سطر.")


class CostDetailDialog(QDialog):
    """📦 تفاصيل المستند (منبثقة — طلب المستخدم): الأصناف · اللي اتقيّد والصح · إيه اللي غيّر التكلفة · قيود فروقه."""

    def __init__(self, row: dict[str, Any], detail: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("costDifferencesScreen")
        self.setStyleSheet(QSS)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowTitle(f"📦 تفاصيل {row['type_name']} {row['source_no']}")
        self.resize(1100, 640)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(8)
        head = QLabel(f"📦 {row['type_name']} {row['source_no']} — {_d(row['doc_date'])}"
                      + (f" · {row['party']}" if row.get("party") else ""))
        head.setObjectName("titleLabel")
        root.addWidget(head)
        total = detail["total_diff"]
        info = QLabel(f"الفرق المستني: {signed(total)}  ·  "
                      + (f"هيتقيّد على «{detail['account']}» ↔ «المخزون»" if total else "صافيه صفر ← من غير قيد"))
        info.setObjectName("sectionTitle")
        root.addWidget(info)

        lines = _table(["الصنف", "المخزن", "النوع", "الحركة", "الكمية", "تكلفة الوحدة اللي اتقيّدت", "الصح دلوقتي",
                        "اتقيّد", "الصح", "الفرق"], stretch=0)
        lines.setRowCount(len(detail["lines"]))
        for i, l in enumerate(detail["lines"]):
            cells = [_item(f"{l['item_code']} · {l['item_name']}"), _item(l["warehouse_name"]), _item(l["kind_name"]),
                     _item(l["direction"]), _item(l["qty_label"]), _item(money(l["posted_unit"]), number=True),
                     _item(money(l["current_unit"]), number=True), _item(money(l["posted_cost"]), number=True),
                     _item(money(l["current_cost"]), number=True),
                     _item(signed(l["diff"]), number=True, color=_diff_color(l["diff"]), bold=True)]
            for c, cell in enumerate(cells):
                lines.setItem(i, c, cell)
        root.addWidget(QLabel("الأصناف (التكلفة = اللي طالع من المخزون · الداخل بالسالب)"))
        root.addWidget(lines, 2)

        cause_title = QLabel("🕒 إيه اللي ممكن يكون غيّر التكلفة — حركات نفس الأصناف اتسجّلت بعد المستند بتاريخ قبله "
                             "(أو شراء غطّى بيع «من غير رصيد»)")
        cause_title.setObjectName("sectionTitle")
        root.addWidget(cause_title)
        causes = detail["causes"]
        if causes:
            ctable = _table(["المستند", "النوع", "تاريخه", "اتسجّل في", "الصنف", "الكمية", "تكلفة الوحدة"], stretch=4)
            ctable.setRowCount(len(causes))
            for i, c in enumerate(causes):
                cells = [_item(c["source_no"]), _item(c["type_name"]), _item(_d(c["movement_date"])),
                         _item(f"{c['created_at'].astimezone():%d/%m/%Y %H:%M}"), _item(c["item_name"]),
                         _item(f"{Decimal(c['qty']).normalize():f}"), _item(money(c["unit_cost"]), number=True)]
                for col, cell in enumerate(cells):
                    ctable.setItem(i, col, cell)
            root.addWidget(ctable, 1)
        else:
            none = QLabel("مفيش حركة اتسجّلت بعده بتاريخ قبله — الفرق غالباً من إلغاء ترحيل مستند قديم، أو بيع «من غير "
                          "رصيد» اتصلّح بالشراء، أو إعادة حساب.")
            none.setObjectName("infoLabel")
            none.setWordWrap(True)
            root.addWidget(none)

        adjs = detail["adjustments"]
        if adjs:
            text = " · ".join(f"{a['adj_no']} ({_d(a['adj_date'])} — {signed(a['amount'])}"
                              f"{'' if a['status'] == 'posted' else ' — ملغي'})" for a in adjs)
            done = QLabel(f"📒 قيود فروق اتعملت للمستند ده قبل كده: {text}")
            done.setObjectName("infoLabel")
            done.setWordWrap(True)
            root.addWidget(done)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close = QPushButton("✕ قفل (Esc)")
        close.setStyleSheet(button_qss("gray"))
        close.setFixedHeight(34)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        root.addLayout(buttons)
