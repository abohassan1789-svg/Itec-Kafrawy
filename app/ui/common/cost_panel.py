"""«لوحة أسعار التكلفة» — النموذج 2 من mockups/phase8/03_sales_chosen_cost.html (اختيار المستخدم 2026-12-24).

كل سعر عليه رصيد ظاهر برصيده من غير فتح قايمة، والاختيار بضغطة أو بكتابة أول أرقام السعر. مكوّن مشترك: شاشة البيع
(المرحلة 7) والمرتجعات والتحويلات والجرد (المرحلة 8).

* ``load(layers, unit_name)``: ``layers`` = ``[{"cost", "qty"}]`` زي ما الخدمة بترجّعها. السعر الوحيد بيتختار لوحده.
* ``cost()`` السعر المختار أو ``None`` · ``available()`` رصيده.
* ``picked(cost)`` المستخدم اختار (التلقائي مابيطلّعش إشارة) · ``accepted`` اختار بضغطة أو Enter ← الشاشة تنقل للخانة
  اللي بعدها.
* الخانتين ``cost_edit`` (الكتابة) و``balance_edit`` (الرصيد) اللوحة بتديرهم، والشاشة بتحطهم مكان ما هي عايزة.

القايمة مرسومة بـ delegate مش زرار لكل سعر، فالصنف اللي عليه 100 سعر بيتحمّل زي اللي عليه 3.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from app.services.stock_ledger_service import fmt_qty, price_count
from app.ui.common.data_table import DataTable

GREEN = "#137A38"
ZERO = Decimal("0")
COST, BALANCE, SHORT = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2
CELL_HEIGHT, GAP, MIN_CELL = 46, 6, 112
QSS = f"""
QFrame#card[need="true"] {{ border:2px solid #FB923C; }}
QListWidget {{ border:none; background:transparent; outline:0; }}
QScrollBar:vertical {{ background:#F1F5F9; width:10px; margin:0; border-radius:5px; }}
QScrollBar::handle:vertical {{ background:#94A3B8; min-height:24px; border-radius:5px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
QLabel#noteLabel {{ color:#64748B; font-size:12px; font-weight:700; padding:10px 4px; }}
"""
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")


def _plain(cost: Decimal) -> str:
    return f"{Decimal(cost).normalize():f}"


def cost_text(cost: Decimal, costs: Any = ()) -> str:
    """رقمين عشريين، وكل الكسور لو سعر تاني في ``costs`` بيبان زيه."""
    short = f"{cost:,.2f}"
    return _plain(cost) if any(c != cost and f"{c:,.2f}" == short for c in costs) else short


def price_table(prices: Any) -> DataTable:
    """سطر لكل سعر تكلفة ``{"kind", "cost", "qty", "value"}`` وبعدهم الإجمالي — لنافذة الصنف في التقارير وكارت الصنف."""
    costs = {p["cost"] for p in prices}

    def text(key: str, value: Any, _row: dict) -> str:
        if value is None or key == "kind":
            return value or ""
        return cost_text(value, costs) if key == "cost" else \
            f"\u2066{fmt_qty(value) if key == 'qty' else f'{value:,.2f}'}\u2069"

    table = DataTable([("kind", "النوع"), ("cost", "سعر التكلفة"), ("qty", "الكمية"), ("value", "القيمة بالجنيه")],
                      formatter=text)
    table.set_rows([*prices, {"kind": "الإجمالي", "qty": sum(p["qty"] for p in prices),
                              "value": sum(p["value"] for p in prices)}])
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    last = len(prices)
    for i, row in enumerate(table.rows):
        for j in range(table.columnCount()):
            if i == last:
                table.item(i, j).setBackground(QColor("#203D5C"))
                table.item(i, j).setForeground(QColor("white"))
            elif j > 1 and row["qty"] < 0:
                table.item(i, j).setForeground(QColor("#91363F"))
    shown = min(len(table.rows), 6)                     # الباقي بالتمرير عشان اللي تحت الجدول يفضل ظاهر
    table.setFixedHeight(table.horizontalHeader().sizeHint().height() + sum(map(table.rowHeight, range(shown))) + 4)
    return table


class _PriceDelegate(QStyledItemDelegate):
    """السعر بخط كبير ورصيده تحته."""

    def __init__(self, panel: "CostPanel") -> None:
        super().__init__(panel)
        self.panel = panel

    @staticmethod
    def fonts(base: QFont) -> tuple[QFont, QFont]:
        price, balance = QFont(base), QFont(base)
        price.setPixelSize(14)
        price.setWeight(QFont.ExtraBold)
        balance.setPixelSize(11)
        balance.setWeight(QFont.Bold)
        return price, balance

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: ANN001 - Qt
        chosen = index.data(COST) == self.panel.cost()
        marked = index.row() == self.panel.marked or (self.panel.editable and option.state & QStyle.State_MouseOver)
        box = option.rect.adjusted(GAP // 2, GAP // 2, -GAP // 2, -GAP // 2)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(GREEN if chosen or marked else "#D7DEE7"), 1))
        painter.setBrush(QColor(GREEN if chosen else "#F0FDF4" if marked else "#FFFFFF"))
        painter.drawRoundedRect(box, 8, 8)
        price, balance = self.fonts(option.font)
        text = box.adjusted(8, 3, -8, -3)
        half = text.height() * 11 // 20
        right = Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter
        painter.setFont(price)
        painter.setPen(QColor("#FFFFFF" if chosen else "#111827"))
        painter.setLayoutDirection(Qt.LeftToRight)
        painter.drawText(QRect(text.x(), text.y(), text.width(), half), right, index.data(Qt.DisplayRole).split(" — ")[0])
        painter.setFont(balance)
        painter.setPen(QColor("#FFFFFF" if chosen else "#B91C1C" if index.data(SHORT) else "#475569"))
        painter.setLayoutDirection(Qt.RightToLeft)
        painter.drawText(QRect(text.x(), text.y() + half, text.width(), text.height() - half), right, index.data(BALANCE))
        painter.restore()

    def sizeHint(self, _option, _index) -> QSize:  # noqa: ANN001, N802 - Qt
        return QSize(MIN_CELL, CELL_HEIGHT)


class _PriceList(QListWidget):
    """أعمدة بعرض متساوي على قد أطول رصيد مكتوب، فمفيش حاجة بتتقص."""

    cell = MIN_CELL

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        self.fit()

    def fit(self) -> None:
        # من عرض القايمة نفسها ومكان شريط التمرير محجوز: لو من عرض الـ viewport، ظهور الشريط بيغيّر الأعمدة والعكس بلا نهاية
        width = self.width() - self.verticalScrollBar().sizeHint().width() - 2 * self.frameWidth()
        size = QSize(width // max(1, width // self.cell), CELL_HEIGHT)
        if size != self.gridSize() and size.width() > 0:
            self.setGridSize(size)


class Caption(QLabel):
    """اسم الصنف الطويل بيتقصّر بـ «…» وكامل في التلميح، ومابيزوّدش عرض الشاشة."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("infoLabel")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.full = ""

    def set_full(self, text: str) -> None:
        self.full = text
        self.setToolTip(text)
        self._elide()

    def _elide(self) -> None:
        self.setText(self.fontMetrics().elidedText(self.full, Qt.ElideRight, max(0, self.width() - 4)))

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        self._elide()


class CostPanel(QFrame):
    picked = Signal(object)
    accepted = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setStyleSheet(QSS)
        self._rows: list[dict[str, Any]] = []
        self._shown: list[dict[str, Any]] = []
        self._unit = ""
        self._cost: Decimal | None = None
        self._typing = False
        self.editable = True
        self.marked = -1                                 # السعر اللي عليه المؤشر من الكيبورد
        self.cost_edit = QLineEdit()
        self.cost_edit.setToolTip("اضغط على السعر في اللوحة، أو اكتب أول أرقامه ثم Enter")
        self.cost_edit.textEdited.connect(self._on_typed)
        self.cost_edit.editingFinished.connect(self._on_left)
        self.cost_edit.installEventFilter(self)
        self.balance_edit = QLineEdit()
        self.balance_edit.setReadOnly(True)
        self.balance_edit.setFocusPolicy(Qt.NoFocus)
        self.balance_edit.setToolTip("المتبقي من سعر التكلفة المختار بعد خصم سطور هذا المستند")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("💰 أسعار التكلفة")
        title.setObjectName("sectionTitle")
        head.addWidget(title)
        self.caption_label = Caption()
        head.addWidget(self.caption_label, 1)
        self.count_label = QLabel("")
        self.count_label.setObjectName("infoLabel")
        head.addWidget(self.count_label)
        layout.addLayout(head)
        self.note_label = QLabel("")
        self.note_label.setObjectName("noteLabel")
        self.note_label.setWordWrap(True)
        self.note_label.setAlignment(Qt.AlignTop | Qt.AlignLeading)
        layout.addWidget(self.note_label, 1)
        self.list = _PriceList()
        self.list.setFlow(QListWidget.LeftToRight)
        self.list.setWrapping(True)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setUniformItemSizes(True)
        self.list.setMovement(QListWidget.Static)
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setItemDelegate(_PriceDelegate(self))
        self.list.setMinimumHeight(CELL_HEIGHT)
        self.list.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)      # بياخد ارتفاع الكارت اللي جنبه
        self.list.itemClicked.connect(self._on_clicked)
        layout.addWidget(self.list, 1)
        self.load([])

    # ---- اللي الشاشة بتستعمله -------------------------------------------------------
    def load(self, layers: list[dict[str, Any]], unit_name: str = "", *, cost: Decimal | None = None,
             caption: str = "", note: str = "") -> None:
        """``cost`` = السعر المختار من قبل (سطر بيتعدّل) · ``note`` = الكلام اللي بيظهر لو مفيش أسعار."""
        self._rows = [{"cost": Decimal(r["cost"]), "qty": Decimal(r["qty"])} for r in layers]
        self._unit = unit_name
        self._note = note or "لا يوجد سعر تكلفة عليه رصيد."
        self._cost = Decimal(cost) if cost is not None else (self._rows[0]["cost"] if len(self._rows) == 1 else None)
        self.caption_label.set_full(caption)
        self.count_label.setText(price_count(len(self._rows)) if self._rows else "")
        self._reset()

    def cost(self) -> Decimal | None:
        return self._cost

    def available(self) -> Decimal:
        return next((r["qty"] for r in self._rows if r["cost"] == self._cost), ZERO)

    def rows(self) -> list[dict[str, Any]]:
        return self._rows

    def has(self, cost: Decimal) -> bool:
        return any(r["cost"] == cost for r in self._rows)

    def set_cost(self, cost: Decimal | None) -> None:
        """اختيار من الشاشة نفسها (من غير إشارة)."""
        self._cost = cost
        self._reset()

    def needs_choice(self) -> bool:
        return bool(self._rows) and self._cost is None

    def set_editable(self, editable: bool) -> None:
        self.editable = editable
        self._reset()

    # ---- العرض ------------------------------------------------------------------
    def _balance(self, qty: Decimal) -> str:
        if not qty:
            return "بلا رصيد"
        number = fmt_qty(qty) if qty > 0 else f"\u200e{fmt_qty(qty)}"      # علامة السالب تفضل على شمال الرقم
        return f"{number} {self._unit}".strip()

    def _reset(self) -> None:
        """بعد أي تحميل أو اختيار: القايمة كلها والخانتين على السعر المختار."""
        self._typing, self.marked = False, -1
        costs = [r["cost"] for r in self._rows]
        self.cost_edit.setText("" if self._cost is None else cost_text(self._cost, costs))
        self.cost_edit.setEnabled(self.editable and bool(self._rows))
        self.cost_edit.setPlaceholderText("اختر من اللوحة" if self._rows else "")
        left = self.available()
        self.balance_edit.setText("" if self._cost is None else self._balance(left))
        self.balance_edit.setStyleSheet("color:#B91C1C;" if self._cost is not None and left <= 0 else "")
        self._fill(self._rows, self._note)
        need = self.editable and self.needs_choice()
        if self.property("need") != need:
            self.setProperty("need", need)
            self.style().unpolish(self)
            self.style().polish(self)

    def _fill(self, rows: list[dict[str, Any]], note: str) -> None:
        self._shown = rows
        costs = [r["cost"] for r in self._rows]
        self.list.clear()
        widest = 0
        price_font, balance_font = _PriceDelegate.fonts(self.list.font())
        price_width, balance_width = QFontMetrics(price_font), QFontMetrics(balance_font)
        for r in rows:
            price = cost_text(r["cost"], costs)
            balance = f"الرصيد {self._balance(r['qty'])}" if r["qty"] else self._balance(r["qty"])
            item = QListWidgetItem(f"{price} — {balance}")
            item.setData(COST, r["cost"])
            item.setData(BALANCE, balance)
            item.setData(SHORT, r["qty"] <= 0)
            item.setToolTip(f"{_plain(r['cost'])} — {balance}")
            self.list.addItem(item)
            widest = max(widest, price_width.horizontalAdvance(price), balance_width.horizontalAdvance(balance))
        self.list.cell = max(MIN_CELL, widest + 18 + GAP)
        self.list.fit()
        self.list.setVisible(bool(rows))
        self.note_label.setVisible(not rows)
        self.note_label.setText("" if rows else note)
        at = next((i for i, r in enumerate(rows) if r["cost"] == self._cost), -1)
        if at >= 0:
            self.list.scrollToItem(self.list.item(at))

    # ---- الاختيار --------------------------------------------------------------------
    def _choose(self, cost: Decimal, *, accept: bool) -> None:
        self._cost = cost
        self._reset()
        self.picked.emit(cost)
        if accept:
            self.accepted.emit()

    def _on_clicked(self, item: QListWidgetItem) -> None:
        if self.editable:
            self._choose(item.data(COST), accept=True)

    def _matches(self, text: str) -> list[dict[str, Any]]:
        text = text.translate(_DIGITS).replace(",", "").strip()
        return [r for r in self._rows if _plain(r["cost"]).startswith(text) or f"{r['cost']:.2f}".startswith(text)]

    def _on_typed(self, text: str) -> None:
        self._typing = True
        rows = self._matches(text)
        typed = text.translate(_DIGITS).replace(",", "").strip()
        exact = next((i for i, r in enumerate(rows) if typed in (_plain(r["cost"]), f"{r['cost']:.2f}")), 0)
        self.marked = exact if rows and typed else -1
        self._fill(rows, f"لا يوجد سعر يبدأ بـ \u200e{text.strip()}\u200e")

    def _on_left(self) -> None:
        """ساب الخانة وهو بيكتب: السعر المكتوب كامل أو المطابق الوحيد بيتختار، وغير كده يرجع اللي كان."""
        if not self._typing:
            return
        text, rows = self.cost_edit.text().strip(), []
        if text:
            rows = self._matches(text)
            try:
                typed = Decimal(text.translate(_DIGITS).replace(",", ""))
            except InvalidOperation:
                typed = None
            rows = [r for r in rows if r["cost"] == typed] or rows
        if len(rows) == 1:
            self._choose(rows[0]["cost"], accept=False)
        else:
            self._reset()

    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001, N802 - Qt
        if watched is not getattr(self, "cost_edit", None) or event.type() != QEvent.KeyPress:
            return super().eventFilter(watched, event)
        key = event.key()
        if key in (Qt.Key_Down, Qt.Key_Up) and self._shown:
            self.marked = max(0, self.marked + 1) % len(self._shown) if key == Qt.Key_Down else (
                (self.marked if self.marked > 0 else len(self._shown)) - 1)
            self.list.scrollToItem(self.list.item(self.marked))
            self.list.viewport().update()
            return True
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if 0 <= self.marked < len(self._shown):
                self._choose(self._shown[self.marked]["cost"], accept=True)
            elif self._cost is not None and not self._typing:
                self.accepted.emit()
            return True
        if key == Qt.Key_Escape and self._typing:
            self._reset()
            return True
        return super().eventFilter(watched, event)


__all__ = ["Caption", "CostPanel", "cost_text"]
