"""لوحة المؤشرات ← أوامر التوريد والمهندسون (النموذج 5): الفلاتر والحساب والتفاصيل في ``KpiScreen``.

* كارت الأرباح أول كارت وبعرض كارتين، وتحت الكروت: ربح كل مهندس وحلقة الإيراد، وجنبهم جدول الأوامر بالربح.
* الضغط على مهندس أو أمر بيملا خانته في الفلاتر (وتاني مرة بيفضّيها) ← كل الكروت بتتحسب عليه من نفس مكان الفلتر.
* الأرقام التلاتة جاية مع كارت الأرباح نفسه (``KpiOrdersService``)، والصفحات من السطور اللي معانا من غير القاعدة.
* اختيار أمر مابيغيّرش سطور الجدول ← بيفضل ظاهر على صفحته لحد ما الرقم الجديد يوصل (``KeptPanel``).
* الشاشة الضيقة: المهندسين والحلقة فوق الجدول، وبيانات الأمر كلها في خانة واحدة بدل ما الجدول يتزحلق بالعرض.
* الخسارة: شريطها شمال الخط ورقمها بعلامته، والمختار عليه ✓ ← مش باللون لوحده.
"""
from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QStyledItemDelegate, QTableWidgetItem, QVBoxLayout, QWidget

from app.services.kpi_dashboard_service import WHY_BLOCKED, KpiFilters, KpiOrdersService
from app.ui.common.kpi_charts import AXIS, LOSS, WAITING, BarList, ChartPanel, SplitPanel, quoted
from app.ui.common.theme import GREEN, TEXT_MUTED
from app.ui.dialogs.kpi_detail_dialog import DetailTable
from app.ui.screens.account_statement_screen import CHIP_STYLE
from app.ui.screens.daily_summary_screen import button, label, money
from app.ui.screens.kpi_dashboard_screen import columns_for
from app.ui.screens.kpi_screen_base import LOOK, NO_ENGINEER, WITHOUT_ENGINEER, KpiScreen, rearrange

CARD_WIDTH = 195                                # أضيق من شاشة المؤشرات: الجدول يبان من غير سكرول كتير
SIDE, PAIR = 1200, 760                          # الجدول جنب الباقي · المهندسين جنب الحلقة
ENGINEERS, ORDERS = 8, 12                       # سطور الصفحة
WIDE = [("order", "أمر التوريد"), ("party", "العميل"), ("engineer", "المهندس"), ("revenue", "الإيراد"),
        ("cost", "التكلفة"), ("profit", "الربح"), ("bar", "مقارنة الربح"), ("margin", "الهامش")]
NARROW = [column for column in WIDE if column[0] not in ("party", "engineer", "bar")]
SPACE = 6                                       # هامش الكلام المكسور: مسافة آخر السطر بتزحزحه شمال
MARK, CHOSEN = "✓ ", "#CDEBD6"
NOTHING = "لا توجد حركة على أوامر التوريد في هذه الفترة."


class Pager(QWidget):
    """العدد و«السابق» و«التالي» — الأزرار بتظهر لو فيه أكتر من صفحة."""

    def __init__(self, size: int, turned: Callable[[], None]) -> None:
        super().__init__()
        self.size, self.count, self.page, self.turned = size, 0, 1, turned
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 0)
        row.setSpacing(6)
        self.total = label("", TEXT_MUTED, 13)
        self.total.setWordWrap(True)
        row.addWidget(self.total, 1)
        self.previous = button("السابق", lambda: self.go(self.page - 1), CHIP_STYLE)
        self.where = label("", TEXT_MUTED, 13)
        self.next = button("التالي", lambda: self.go(self.page + 1), CHIP_STYLE)
        for widget in (self.previous, self.where, self.next):
            row.addWidget(widget)

    @property
    def pages(self) -> int:
        return max(1, -(-self.count // self.size))

    def set_count(self, count: int, text: str) -> None:
        self.count, self.page = count, min(self.page, max(1, -(-count // self.size)))
        self.total.setText(text)

    def show_index(self, index: int) -> None:
        self.page = index // self.size + 1

    def rows(self, rows: list) -> list:
        """سطور الصفحة الحالية، والأزرار على حالتها."""
        self.where.setText(f"صفحة {self.page:,} من {self.pages:,}")
        self.previous.setEnabled(self.page > 1)
        self.next.setEnabled(self.page < self.pages)
        for widget in (self.previous, self.where, self.next):
            widget.setVisible(self.pages > 1)
        return rows[(self.page - 1) * self.size:self.page * self.size]

    def go(self, page: int) -> None:
        if 1 <= page <= self.pages:
            self.page = page
            self.turned()


class KeptPanel(ChartPanel):
    """لوحة بصفحات وسطر مختار. لو الحساب الجديد على نفس سطورها (``basis``) بتفضل ظاهرة لحد ما يوصل."""

    SIZE = 1
    NOTE = ""
    picked = Signal(object)                      # السطر اللي اتضغط عليه

    def __init__(self, title: str) -> None:
        self.basis = self.shown = None           # الفلاتر اللي بتغيّر السطور: الجاية، واللي ظاهرة
        self.chosen = self.marked = None         # المختار في الفلاتر، وآخر مختار اتعرضت صفحته
        self.rows: list[dict] = []
        super().__init__(title)
        self.hint.setContentsMargins(SPACE, 0, 0, 0)

    def _content(self) -> QWidget:
        host = QWidget()
        self.lines = QVBoxLayout(host)
        self.lines.setContentsMargins(0, 0, 0, 0)
        self.lines.setSpacing(6)
        self.lines.addWidget(self._list())
        self.pager = Pager(self.SIZE, self.draw)
        self.lines.addWidget(self.pager)
        return host

    def _list(self) -> QWidget:
        raise NotImplementedError

    def _load(self, card: dict) -> tuple[list[dict], str]:
        """السطور كلها، وكلام العدد."""
        raise NotImplementedError

    def draw(self) -> None:
        """الصفحة الحالية."""
        raise NotImplementedError

    def key(self, row: dict):  # noqa: ANN201 - قيمة السطر في خانة الفلتر
        raise NotImplementedError

    def wait(self, text: str = WAITING) -> None:
        if text == WAITING and self.shown is not None and self.shown == self.basis:
            self.pending = True
            self.draw()                          # علامة المختار بتتحرك فورًا
            return
        self.shown = None
        super().wait(text)

    def show_result(self, card: dict, _f: KpiFilters) -> None:
        if not card["applies"]:
            self.shown = None
            self.set_hint("")
            why = " ".join(WHY_BLOCKED[card["key"]][name] for name in card["blocked"])
            self.say(f"لا ينطبق {quoted(card['blocked'])} على هذه الأرباح. {why}")
            return
        moved, self.shown = self.shown != self.basis, self.basis
        self.rows, count = self._load(card)
        self.pager.set_count(len(self.rows), count)
        if not self.rows:
            self.shown = None
            self.set_hint("")
            self.say(NOTHING)
            return
        index = next((i for i, row in enumerate(self.rows) if self.key(row) == self.chosen), None)
        if index is not None and (moved or self.marked != self.chosen):
            self.pager.show_index(index)
        elif moved:
            self.pager.page = 1
        self.marked = self.chosen
        self.set_hint(self.NOTE + (self._missing() if self.chosen is not None and index is None else ""))
        self.draw()
        self.show_content()

    def _missing(self) -> str:
        return ""


class EngineerBars(BarList):
    """أسماء بتتضغط: السطر كله بالماوس، والاسم بـ Tab وEnter أو مسافة."""

    picked = Signal(int)

    def show_names(self, rows, most, chosen: int | None) -> None:  # noqa: ANN001 - ``chosen`` = مكانه في السطور
        focused = next((i for i, row in enumerate(self.rows) if row[0].hasFocus()), None)
        self.set_rows([((MARK if i == chosen else "") + name, value) for i, (name, value) in enumerate(rows)],
                      GREEN, most)
        for i, (row, (name, value)) in enumerate(zip(self.rows, rows)):
            for widget in row:
                widget.setCursor(Qt.PointingHandCursor)
                widget.setProperty("line", i)
                widget.installEventFilter(self)
            title = row[0]
            title.setFocusPolicy(Qt.StrongFocus)
            title.setAccessibleName(f"{name} {money(value)}" + (" (مختار)" if i == chosen else ""))
            title.setStyleSheet(f"QLabel {{color:#182334;font-size:13px;font-weight:{800 if i == chosen else 600};"
                                f"background:{CHOSEN if i == chosen else 'transparent'};border:1px solid transparent;"
                                f"border-radius:5px;padding:1px 3px;}} QLabel:focus {{border-color:{GREEN};}}")
        if focused is not None and focused < len(self.rows):
            self.rows[focused][0].setFocus()

    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001, N802 - Qt
        kind = event.type()
        if (kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton
                and watched.rect().contains(event.position().toPoint())
                or kind == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)
                and not event.isAutoRepeat()):
            self.picked.emit(watched.property("line"))
            return True
        return super().eventFilter(watched, event)


class EngineersPanel(KeptPanel):
    SIZE = ENGINEERS
    NOTE = "اضغط على الاسم لعرض مؤشراته، واضغط عليه مرة أخرى للعودة إلى الكل."

    def _list(self) -> QWidget:
        self.bars = EngineerBars()
        self.bars.picked.connect(lambda line: self.picked.emit(self.page_rows[line]))
        return self.bars

    def _load(self, card: dict) -> tuple[list[dict], str]:
        return card["engineers"], f"عدد المهندسين: {sum(e['id'] is not None for e in card['engineers']):,}"

    def key(self, row: dict) -> int:
        return NO_ENGINEER if row["id"] is None else row["id"]

    def _missing(self) -> str:
        return " لا توجد حركة للمهندس المختار في هذه الفترة."

    def draw(self) -> None:
        rows = self.page_rows = self.pager.rows(self.rows)
        self.bars.show_names([(row["name"] or WITHOUT_ENGINEER, row["profit"]) for row in rows],
                             max(abs(row["profit"]) for row in self.rows),
                             next((i for i, row in enumerate(rows) if self.key(row) == self.chosen), None))


class BalanceBar(QStyledItemDelegate):
    """شريط الربح من خط النص: الربح يمينه والخسارة شماله. ``UserRole`` = النسبة من أكبر ربح أو خسارة."""

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: ANN001
        super().paint(painter, option, index)
        share = index.data(Qt.UserRole)
        if share is None:
            return
        room = QRectF(option.rect).adjusted(8, 0, -8, 0)
        middle, half = room.center().x(), room.width() / 2
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(AXIS), 1))
        painter.drawLine(QPointF(middle, room.top() + 5), QPointF(middle, room.bottom() - 5))
        if share:
            size = max(2.0, abs(share) * half)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(GREEN if share > 0 else LOSS))
            painter.drawRoundedRect(QRectF(middle if share > 0 else middle - size, room.center().y() - 6, size, 12), 2, 2)
        painter.restore()


class OrdersTable(DetailTable):
    """جدول التفاصيل بطول سطوره كلها (السكرول سكرول الشاشة)، وفيه شريط الربح والأمر المختار."""

    LEAST = {"order": 105, "party": 115, "engineer": 85}
    picked = Signal(int)                         # رقم السطر في الصفحة

    def __init__(self) -> None:
        super().__init__(WIDE)
        self._page: tuple | None = None          # آخر صفحة اتعرضت، عشان تتعرض تاني لو العرض اتغيّر
        self.body.setItemDelegateForColumn(WIDE.index(("bar", "مقارنة الربح")), BalanceBar(self.body))
        self.body.setSelectionMode(self.body.SelectionMode.SingleSelection)
        self.body.setCursor(Qt.PointingHandCursor)
        self.body.setAccessibleName("أوامر التوريد حسب الربح")
        for table in (self.body, self.foot):
            table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.cellClicked.connect(lambda row, _column: self.picked.emit(row))
        self.body.installEventFilter(self)
        self.body.viewport().installEventFilter(self)
        self._room = 0                           # عرض الجدول وقت آخر ``fit``

    def show_orders(self, rows: list[dict], totals: dict, most: Decimal, chosen: int | None) -> None:
        """بكل الأعمدة، ولو هتحتاج سكرول بالعرض: بيانات الأمر كلها في خانة واحدة."""
        self._page = rows, totals, most, chosen
        for columns in (WIDE, NARROW):
            self._show(columns, *self._page)
            if not self._scrolls():
                break

    def _show(self, columns, rows, totals, most, chosen) -> None:  # noqa: ANN001
        wide = columns is WIDE
        if columns is not self.columns:
            self.columns = columns
            for table in (self.body, self.foot):
                table.setColumnCount(len(columns))
            self.body.setHorizontalHeaderLabels([title for _key, title in columns])
        self.show_page([row | dict(bar=float(row["profit"] / most) if most else 0.0, order=self._order(row, wide))
                        for row in rows], totals)
        if chosen is not None:
            for c in range(len(columns)):
                self.body.item(chosen, c).setBackground(QColor(CHOSEN))
            first = self.body.item(chosen, 0)
            first.setText(MARK + first.text())
            self.body.resizeRowToContents(chosen)
            self._fit_height()
        self.body.clearSelection()

    @staticmethod
    def _order(row: dict, wide: bool) -> str:
        if wide:
            return row["order"]
        return f"{row['order']}\n{row['party'] or '—'} · {row['engineer'] or WITHOUT_ENGINEER}"

    @staticmethod
    def _item(key: str, value) -> QTableWidgetItem:  # noqa: ANN001
        if key != "bar":
            return DetailTable._item(key, value)
        item = QTableWidgetItem()
        item.setData(Qt.UserRole, value)
        item.setData(Qt.AccessibleTextRole, "" if value is None else "ربح" if value > 0 else "خسارة" if value < 0 else "تعادل")
        item.setToolTip("" if value is None else "الشريط إلى اليمين ربح، وإلى اليسار خسارة.")
        return item

    def _width(self, column: int) -> int:
        return max(super()._width(column), 110 if self.columns[column][0] == "bar" else 0)

    def fit(self) -> None:
        super().fit()
        self._room = self.body.viewport().width()
        left = self._room - sum(self.body.columnWidth(c) for c in range(len(self.columns)))
        if 0 < left <= len(self.columns):                    # بواقي التقريب ← من غير فراغ جنب الجدول
            for table in (self.body, self.foot):
                table.setColumnWidth(0, table.columnWidth(0) + left)
        self._fit_height()

    def _scrolls(self) -> bool:
        return sum(self.body.columnWidth(c) for c in range(self.body.columnCount())) > self.body.viewport().width()

    def _fit_height(self) -> None:
        body, bar = self.body, self.body.horizontalScrollBar()
        body.setFixedHeight(body.horizontalHeader().sizeHint().height() + 2 * body.frameWidth()
                            + sum(body.rowHeight(r) for r in range(body.rowCount())) + (bar.sizeHint().height() if self._scrolls() else 0))

    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001, N802 - Qt
        if watched is not self.body:
            if event.type() == QEvent.Resize and event.size().width() != self._room and self._page:
                self.show_orders(*self._page)    # ``resizeEvent`` بييجي قبل ما الجدول نفسه ياخد عرضه الجديد
        elif (event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)
                and not event.isAutoRepeat() and self.body.currentRow() >= 0):
            self.picked.emit(self.body.currentRow())
            return True
        return super().eventFilter(watched, event)


class OrdersPanel(KeptPanel):
    SIZE = ORDERS
    HEIGHT = 300
    NOTE = "المبالغ قبل الضريبة. اضغط على أمر لعرض مؤشراته، واضغط عليه مرة أخرى للعودة إلى الكل."

    def _list(self) -> QWidget:
        self.table = OrdersTable()
        self.table.picked.connect(lambda line: self.picked.emit(self.page_rows[line]))
        return self.table

    def _load(self, card: dict) -> tuple[list[dict], str]:
        self.totals = card["orders"]["totals"]
        rows = card["orders"]["rows"]
        return rows, f"عدد الأوامر: {len(rows):,}" + (" · الإجمالي لكل الصفحات" if len(rows) > self.SIZE else "")

    def key(self, row: dict) -> int:
        return row["project_id"]

    def _missing(self) -> str:
        return " أمر التوريد المختار غير موجود في الجدول بالفلاتر الحالية."

    def draw(self) -> None:
        rows = self.page_rows = self.pager.rows(self.rows)
        self.table.show_orders(rows, self.totals, max(abs(row["profit"]) for row in self.rows),
                               next((i for i, row in enumerate(rows) if self.key(row) == self.chosen), None))


class KpiOrdersScreen(KpiScreen):
    TARGET = "kpi_orders"
    TITLE = "لوحة المؤشرات  •  أوامر التوريد والمهندسون"
    SERVICE = KpiOrdersService
    KEYS = ("profits", *(key for key in LOOK if key != "profits"))
    POOL = "orders"

    def _build_content(self) -> None:
        self.panels = {"engineers": EngineersPanel("ربح أوامر كل مهندس مبيعات"),
                       "profits": SplitPanel("توزيع إيراد أوامر التوريد"),
                       "orders": OrdersPanel("أوامر التوريد حسب الربح")}
        self.panels["engineers"].picked.connect(self._pick_engineer)
        self.panels["orders"].picked.connect(self._pick_order)
        self.side, self.main = QBoxLayout(QBoxLayout.TopToBottom), QBoxLayout(QBoxLayout.LeftToRight)
        for line in (self.side, self.main):
            line.setSpacing(12)
        self.side.addWidget(self.panels["engineers"], 1)
        self.side.addWidget(self.panels["profits"], 1)
        self.main.addLayout(self.side, 3)
        self.main.addWidget(self.panels["orders"], 7)
        self.body.addLayout(self.main)

    def _build_cards(self, keys: tuple[str, ...]) -> None:
        super()._build_cards(keys)
        for card in self.cards.values():         # من غيره أول رقم في السطر ممكن يتقص
            card.detail.setContentsMargins(SPACE, 0, 0, 0)

    def _sync_panels(self, keys: tuple[str, ...]) -> None:
        for panel in self.panels.values():
            panel.setVisible("profits" in keys)

    # ---- المقاس ----------------------------------------------------------------
    def _plan(self, width: int, need: int) -> tuple:
        columns = min(columns_for(width, max(CARD_WIDTH, need)), max(1, len(self.cards) + ("profits" in self.cards)))
        return columns, width >= SIDE, width >= PAIR

    def _place_cards(self, plan: tuple) -> None:
        columns, side, pair = plan
        rearrange(self.grid, list(self.cards.values()), columns, fill=True, lead=2 if "profits" in self.cards else 1)
        self.main.setDirection(QBoxLayout.LeftToRight if side else QBoxLayout.TopToBottom)
        self.side.setDirection(QBoxLayout.LeftToRight if pair and not side else QBoxLayout.TopToBottom)

    # ---- الاختيار ----------------------------------------------------------------
    def _waiting(self) -> None:
        f = self.current_filters()
        engineers, orders = self.panels["engineers"], self.panels["orders"]
        engineers.basis = f.date_from, f.date_to, f.customer_id, f.supplier_id
        orders.basis = *engineers.basis, f.engineer
        engineers.chosen, orders.chosen = (self.edits[name].currentData() for name in ("engineer", "project_id"))
        super()._waiting()

    def _show_card(self, result: dict) -> None:
        if result["key"] == "profits":
            for name in ("engineers", "orders"):
                self.panels[name].show_result(result, self.filters)
        super()._show_card(result)

    def _pick_engineer(self, row: dict) -> None:
        """الأمر المختار بيتفضّى: أمر مهندس واحد بس، ومع غيره كل الأرقام صفر."""
        value = self.panels["engineers"].key(row)
        self._toggle("engineer", value, dict(id=value, code="", name=row["name"]))
        self.edits["project_id"].set_party(None)
        self._changed()

    def _pick_order(self, row: dict) -> None:
        self._toggle("project_id", row["project_id"], dict(id=row["project_id"], code=row["code"], name=row["name"]))
        self._changed()

    def _toggle(self, name: str, value: int, row: dict) -> None:
        edit = self.edits[name]
        edit.set_party(None if edit.currentData() == value else value, row)
