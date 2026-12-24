"""كارت «توزيع الفرق على أسعار التكلفة» — النموذج 1 من mockups/phase6/05_count_cost_split.html (اختيار المستخدم 2026-12-24).

لكل سعر خانة فيها: الدفتري · نصيبه من الفرق (بالإشارة، وممكن تختلف بين الأسعار) · بعد الجرد. الضغط على السعر بيديله المتبقي
كله، و«سعر جديد» بيزوّد خانة برصيد صفر.

* ``load(rows, shares, diff, ...)``: ``rows`` = ``[{"cost", "qty"}]`` (``qty`` = ``None`` ← النصيب بس، زي الجرد المرحّل) ·
  ``shares`` = ``{السعر: النصيب}``. نفس الأسعار مرتين ← الأرقام بتتحدّث في مكانها، والخانة اللي بتتكتب ماتتلمسش.
* ``shares()`` النصيب المكتوب من غير الأصفار · ``left`` المتبقي · ``error`` رقم غلط في خانة.
* ``changed`` المستخدم غيّر التوزيع · ``finished`` Enter والتوزيع مكتمل.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.services.errors import BusinessError
from app.services.stock_ledger_service import fmt_qty
from app.ui.common.cost_panel import cost_text
from app.ui.common.document_style import button_qss

ZERO = Decimal("0")
GOOD, BAD, PLAIN = "#087443", "#B91C1C", "#475569"
TILE_WIDTH, SUMS_WIDTH = 142, 262
QSS = """
QFrame#splitTile { background:#FFFFFF; border:1px solid #D7DEE7; border-radius:10px; }
QFrame#splitTile[used="true"] { background:#F2FAF5; border-color:#137A38; }
QPushButton#tilePrice { background:transparent; border:none; color:#111827; font-size:14px; font-weight:800; text-align:right;
    padding:0; }
QPushButton#tilePrice:enabled:hover { color:#137A38; text-decoration:underline; }
QLabel#tileText { color:#475569; font-size:12px; font-weight:700; }
QFrame#splitSum { background:#F1F5F9; border:none; border-radius:9px; }
QScrollArea, QWidget#tilesBody { background:transparent; border:none; }
"""


def signed(value: Decimal) -> str:
    return ("+" if value > 0 else "") + fmt_qty(value)


class _Tile(QFrame):
    """خانة سعر واحد."""

    def __init__(self, panel: "CostSplitPanel", cost: Decimal, caption: str) -> None:
        super().__init__()
        self.setObjectName("splitTile")
        self.panel, self.cost = panel, cost
        self.book: Decimal | None = None
        self.share = ZERO
        grid = QGridLayout(self)
        grid.setContentsMargins(9, 5, 9, 6)
        grid.setVerticalSpacing(3)
        self.price = QPushButton(caption)
        self.price.setObjectName("tilePrice")
        self.price.setCursor(Qt.PointingHandCursor)
        self.price.setFocusPolicy(Qt.NoFocus)
        self.price.setToolTip("اضغط ليأخذ هذا السعر المتبقي كله")
        self.price.clicked.connect(self.take)
        grid.addWidget(self.price, 0, 0, 1, 2)
        self.edit = QLineEdit()
        self.edit.setFixedWidth(64)
        self.edit.setLayoutDirection(Qt.LeftToRight)
        self.edit.setAlignment(Qt.AlignCenter)
        self.edit.textEdited.connect(self._typed)
        self.edit.installEventFilter(panel)
        self.book_label, self.after_label = QLabel(""), QLabel("")
        self.captions = [QLabel(text) for text in ("الدفتري", "من الفرق", "بعد الجرد")]
        for row, (label, widget) in enumerate(zip(self.captions, (self.book_label, self.edit, self.after_label)), 1):
            label.setObjectName("tileText")
            grid.addWidget(label, row, 0)
            grid.addWidget(widget, row, 1, Qt.AlignLeft | Qt.AlignAbsolute)
        self.book_label.setObjectName("tileText")

    def show_values(self, book: Decimal | None, share: Decimal, editable: bool, *, typing: bool = False) -> None:
        self.book = book
        self.share = share
        if not (typing and self.edit.hasFocus()):
            self.edit.setText(fmt_qty(share) if share else "")
        self.edit.setEnabled(editable)
        self.price.setEnabled(editable)
        self.refresh()

    def refresh(self) -> None:
        known = self.book is not None
        for widget in (self.captions[0], self.captions[2], self.book_label, self.after_label):
            widget.setVisible(known)
        after = (self.book or ZERO) + self.share
        self.book_label.setText(fmt_qty(self.book) if known else "")
        self.after_label.setText(fmt_qty(after) if known else "")
        self.after_label.setStyleSheet(f"color:{BAD if after < 0 else PLAIN}; font-size:12px; font-weight:800;")
        used = bool(self.share)
        if self.property("used") != used:
            self.setProperty("used", used)
            self.style().unpolish(self)
            self.style().polish(self)

    def _typed(self, _text: str) -> None:
        self.panel.read()

    def take(self) -> None:
        """المتبقي كله على السعر ده — والفرق اللي راح للسعر الوحيد لوحده بينتقل كله."""
        if not self.edit.isEnabled() or self.panel.error:
            return
        if self.panel.auto:
            self.panel.empty()
        share = self.share + self.panel.left
        self.edit.setText(fmt_qty(share) if share else "")
        self.panel.read()


class CostSplitPanel(QFrame):
    changed = Signal()
    finished = Signal()

    def __init__(self, parse_qty: Callable[[Any], Decimal | None], parse_cost: Callable[[Any], Decimal | None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setStyleSheet(QSS)
        self._parse_qty, self._parse_cost = parse_qty, parse_cost
        self.tiles: list[_Tile] = []
        self.diff, self.left, self.error = ZERO, ZERO, ""
        self.editable = self.auto = False
        self._key: Any = None
        self._columns = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 8)
        outer.setSpacing(5)
        title = QLabel("💰 توزيع الفرق على أسعار التكلفة")
        title.setObjectName("sectionTitle")
        head = QHBoxLayout()
        head.addWidget(title)
        head.addStretch(1)
        outer.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(12)
        body = QWidget()
        body.setObjectName("tilesBody")
        self._grid = QGridLayout(body)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        self._grid.setAlignment(Qt.AlignTop | Qt.AlignRight | Qt.AlignAbsolute)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)
        row.addWidget(self.scroll, 1)
        row.addWidget(self._build_side())
        outer.addLayout(row, 1)
        self.load([], {}, None)

    def _build_side(self) -> QWidget:
        """الفرق · الموزَّع · المتبقي، وتحتهم «سعر جديد» و«تفريغ التوزيع» والملاحظة."""
        side = QWidget()
        side.setFixedWidth(SUMS_WIDTH)
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(7)
        sums = QHBoxLayout()
        sums.setSpacing(7)
        self.sum_labels: list[tuple[QFrame, QLabel, QLabel]] = []
        for text in ("الفرق", "الموزَّع", "المتبقي"):
            box, caption, value = QFrame(), QLabel(text), QLabel("")
            box.setObjectName("splitSum")
            lay = QVBoxLayout(box)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(0)
            for label in (caption, value):
                label.setAlignment(Qt.AlignCenter)
                lay.addWidget(label)
            sums.addWidget(box, 1)
            self.sum_labels.append((box, caption, value))
        col.addLayout(sums)
        self.new_cost = QLineEdit()
        self.new_cost.setPlaceholderText("سعر جديد")
        self.new_cost.setToolTip("سعر تكلفة ليس في القائمة (للزيادة)")
        self.new_cost.returnPressed.connect(self.add_cost)
        self.add_button = QPushButton("＋")
        self.add_button.setToolTip("أضف السعر الجديد إلى القائمة")
        self.clear_button = QPushButton("تفريغ التوزيع")
        self.add_button.clicked.connect(self.add_cost)
        self.clear_button.clicked.connect(self.clear_split)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        for button in (self.add_button, self.clear_button):
            button.setStyleSheet(button_qss("white"))
            button.setFixedHeight(28)
        tools.addWidget(self.new_cost, 1)
        tools.addWidget(self.add_button)
        tools.addWidget(self.clear_button)
        col.addLayout(tools)
        self.note_label = QLabel("")
        self.note_label.setObjectName("infoLabel")
        self.note_label.setWordWrap(True)
        self.note_label.setAlignment(Qt.AlignTop | Qt.AlignRight | Qt.AlignAbsolute)
        col.addWidget(self.note_label, 1)
        return side

    # ---- التحميل ---------------------------------------------------------------------------
    def load(self, rows: list[dict[str, Any]], shares: dict[Decimal, Decimal], diff: Decimal | None, *,
             editable: bool = False, auto: bool = False, key: Any = None, texts: dict[Decimal, str] | None = None,
             note: str = "") -> None:
        """``diff`` = ``None`` ← الصنف لسه مااتعدّش (الأسعار للعرض بس) · ``auto`` = التوزيع اتعمل لوحده · ``key`` = الصنف
        (نفسه ← الخانة اللي بتتكتب ماتتلمسش) · ``texts`` = المكتوب في الخانات لو فيه رقم غلط لسه مااتصلّحش."""
        known = {row["cost"] for row in rows}
        rows = [*rows, *({"cost": cost, "qty": ZERO} for cost in shares if cost not in known)]
        self.editable, self.diff = editable, diff if diff is not None else ZERO
        self.error, self._note, self.auto = "", note, auto
        typing, self._key = key is not None and key == self._key, key
        costs = [row["cost"] for row in rows]
        if costs != [tile.cost for tile in self.tiles]:
            self._build(costs)
        for tile, row in zip(self.tiles, rows):
            tile.show_values(row["qty"], shares.get(row["cost"], ZERO), editable, typing=typing)
        if texts:
            for tile in self.tiles:
                if tile.edit.text() != texts.get(tile.cost, ""):
                    tile.edit.setText(texts.get(tile.cost, ""))
            self._parse()
        self.new_cost.setEnabled(editable)
        self.add_button.setEnabled(editable)
        for box, _caption, _value in self.sum_labels:
            box.setVisible(diff is not None)
        self._refresh()

    def _build(self, costs: list[Decimal]) -> None:
        for tile in self.tiles:
            self._grid.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        self.tiles = [_Tile(self, cost, cost_text(cost, costs)) for cost in costs]
        self._columns = 0
        self._place()

    def _place(self) -> None:
        """عدد الأعمدة على عرض الكارت."""
        columns = max(1, (self.scroll.width() - 12) // (TILE_WIDTH + 8))
        if columns == self._columns:
            return
        self._columns = columns
        for n, tile in enumerate(self.tiles):
            tile.setFixedWidth(TILE_WIDTH)
            self._grid.addWidget(tile, n // columns, n % columns)

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        self._place()

    # ---- القيم -----------------------------------------------------------------------------
    def tile(self, cost: Decimal) -> _Tile:
        return next(tile for tile in self.tiles if tile.cost == cost)

    def shares(self) -> list[dict[str, Decimal]]:
        """التوزيع اللي المستخدم اختاره (التلقائي = فاضي)."""
        return [] if self.auto else [{"cost": tile.cost, "qty": tile.share} for tile in self.tiles if tile.share]

    def texts(self) -> dict[Decimal, str]:
        return {tile.cost: tile.edit.text() for tile in self.tiles}

    def empty(self) -> None:
        for tile in self.tiles:
            tile.edit.clear()
        self._parse()

    def read(self) -> None:
        """المستخدم كتب: الخانات ← النصيب والمتبقي، و``changed``."""
        self.auto = False
        self._parse()
        self.changed.emit()

    def _parse(self) -> None:
        self.error = ""
        for tile in self.tiles:
            try:
                tile.share = self._parse_qty(tile.edit.text()) or ZERO
            except BusinessError as exc:
                self.error = str(exc)
                continue
            tile.refresh()
        self._refresh()

    def add_cost(self) -> None:
        """«سعر جديد»: خانة برصيد صفر — والسعر الموجود المؤشر بيروح لخانته."""
        if not self.editable:
            return
        try:
            cost = self._parse_cost(self.new_cost.text())
        except BusinessError as exc:
            self._say(str(exc), BAD)
            return
        if cost is None:
            return
        self.new_cost.clear()
        if all(tile.cost != cost for tile in self.tiles):
            rows = [{"cost": tile.cost, "qty": tile.book} for tile in self.tiles] + [{"cost": cost, "qty": ZERO}]
            texts = self.texts()
            self._build([row["cost"] for row in rows])
            for tile, row in zip(self.tiles, rows):
                tile.show_values(row["qty"], ZERO, True)
                tile.edit.setText(texts.get(tile.cost, ""))
            self._parse()
            self.changed.emit()                                   # سعر اتضاف من غير نصيب: التلقائي بيفضل تلقائي
        self.tile(cost).edit.setFocus()

    def clear_split(self) -> None:
        if not self.editable:
            return
        self.empty()
        self.changed.emit()

    def focus_first(self) -> None:
        """أول خانة فاضية (أو «سعر جديد» لو مفيش أسعار)."""
        edit = next((t.edit for t in self.tiles if not t.share), self.tiles[0].edit if self.tiles else self.new_cost)
        self._focus(edit)

    def _focus(self, edit: QLineEdit) -> None:
        edit.setFocus()
        edit.selectAll()
        if edit is not self.new_cost:
            self.scroll.ensureWidgetVisible(edit)

    def _refresh(self) -> None:
        shared = sum((tile.share for tile in self.tiles), ZERO)
        self.left = self.diff - shared
        done = not self.left and not self.error
        for (box, caption, value), number in zip(self.sum_labels, (self.diff, shared, self.left)):
            color = BAD if number < 0 else GOOD if number > 0 else PLAIN
            if box is self.sum_labels[2][0]:
                color = GOOD if done else BAD
                caption.setText("مكتمل ✔" if done else "المتبقي")
                box.setStyleSheet(f"QFrame#splitSum {{ background:{'#E8F5EC' if done else '#FEF2F2'}; }}")
            caption.setStyleSheet(f"color:{color if box is self.sum_labels[2][0] else PLAIN}; font-size:12px;")
            value.setText(signed(number))
            value.setStyleSheet(f"color:{color}; font-size:15px; font-weight:900;")
        self.clear_button.setEnabled(self.editable and not self.auto and any(tile.edit.text().strip() for tile in self.tiles))
        if self.error:
            self._say(self.error, BAD)
        elif self.editable and self.left:
            self._say("اكتب نصيب كل سعر من الفرق، أو اضغط على السعر ليأخذ المتبقي كله." if self.tiles else
                      "لا يوجد سعر تكلفة لهذا الصنف — اكتب سعرًا جديدًا.", PLAIN)
        else:
            self._say(self._note, PLAIN)

    def _say(self, text: str, color: str) -> None:
        self.note_label.setText(text)
        self.note_label.setStyleSheet(f"color:{color}; font-size:12px;")

    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001, N802 - Qt
        """Enter: مكتمل ← ``finished`` · غير كده الخانة اللي بعدها."""
        if event.type() != QEvent.KeyPress or event.key() not in (Qt.Key_Return, Qt.Key_Enter):
            return super().eventFilter(watched, event)
        if not self.left and not self.error:
            self.finished.emit()
            return True
        index = next((n for n, tile in enumerate(self.tiles) if tile.edit is watched), -1)
        self._focus(self.tiles[(index + 1) % len(self.tiles)].edit)
        return True


__all__ = ["CostSplitPanel", "signed"]
