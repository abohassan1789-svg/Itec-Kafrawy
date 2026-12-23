"""لوحة المؤشرات ← خريطة البضاعة والنقدية (النموذج 4): الفلاتر والحساب والتفاصيل في ``KpiScreen``.

* عمود للمورد وعمود عندنا وعمود للعميل، والبضاعة ماشية من اليمين للشمال والنقدية راجعة عكسها.
* الشاشة الضيقة: الأعمدة بتبقى تحت بعض، والبضاعة نازلة والنقدية طالعة.
* معنى السهم مكتوب جنبه، وسهم النقدية متقطّع وسهم البضاعة متصل ← مش باللون لوحده.
* الكارت اللي من غير صلاحية مكانه بيفضل فاضي وأسهمه بتختفي، والعمود اللي مالوش كروت بيختفي كله.
* تفاصيل الكارت في النافذة المشتركة مش مكان الرسم زي النموذج: فيها الصفحات والرسم الشهري وفتح التقرير جاهزين،
  والرسم اللي تحت الخريطة بيفضل ظاهر.
"""
from __future__ import annotations

from typing import NamedTuple

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QSizePolicy, QWidget

from app.services.kpi_dashboard_service import VOUCHERS, KpiMapService
from app.ui.common.kpi_charts import COST, INK, MonthsPanel
from app.ui.common.theme import GREEN
from app.ui.screens.daily_summary_screen import BLUE, label
from app.ui.screens.kpi_screen_base import GAP, LOOK, MARGIN, KpiScreen
from app.ui.screens.stock_report_base import NAVY

SIDE = 48                                        # عرض عمود الأسهم بين كل عمودين
LANE, HALF = 235, 185                            # أقل عرض لعمود الخريطة، وللكارت لما اتنين يبقوا جنب بعض
LEFT, RIGHT, DOWN, UP = "left", "right", "down", "up"


class Lane(NamedTuple):
    title: str
    tone: str
    steps: tuple[tuple[str, ...], ...]           # كروت كل خطوة من فوق لتحت


LANES = {
    "supplier": Lane("المورد", BLUE, (("purchases", "purchase_returns"), ("suppliers",), ("payments",))),
    "own": Lane("عندنا", NAVY, (("stock",), ("profits",), ("expenses",))),
    "customer": Lane("العميل", GREEN, (("sales", "sales_returns"), ("customers",), ("receipts",))),
}
ORDER = tuple(LANES)


class Flow(NamedTuple):
    text: str
    tip: str
    start: tuple[str, ...]                       # السهم بيظهر لو فيه كارت من كل طرف
    end: tuple[str, ...]
    lanes: tuple[str, ...]                       # عمود واحد = سهم جواه، واتنين = سهم بينهم
    step: int                                    # الخطوة اللي جنبها، أو اللي بعدها السهم اللي جوه العمود
    side: str                                    # اتجاهه والأعمدة جنب بعض
    stacked: str                                 # اتجاهه والأعمدة تحت بعض
    cash: bool = False


FLOWS = {
    "goods_in": Flow("بضاعة واردة", "البضاعة من المورد إلى المخزون", LANES["supplier"].steps[0], ("stock",),
                     ("supplier", "own"), 0, LEFT, DOWN),
    "goods_out": Flow("بضاعة صادرة", "البضاعة من المخزون إلى العميل", ("stock",), LANES["customer"].steps[0],
                      ("own", "customer"), 0, LEFT, DOWN),
    "cash_in": Flow("نقدية واردة", "النقدية من العميل إلى الشركة", ("receipts",), ("expenses",),
                    ("own", "customer"), 2, RIGHT, UP, True),
    "cash_out": Flow("نقدية صادرة", "النقدية من الشركة إلى المورد", ("expenses",), ("payments",),
                     ("supplier", "own"), 2, RIGHT, UP, True),
    "supplier_due": Flow("تُسجَّل في رصيد المورد", "المشتريات ومرتجعاتها تُسجَّل في رصيد المورد",
                         LANES["supplier"].steps[0], ("suppliers",), ("supplier",), 0, DOWN, DOWN),
    "supplier_paid": Flow("يُسدَّد بسندات الصرف", "رصيد المورد يُسدَّد بسندات الصرف", ("suppliers",), ("payments",),
                          ("supplier",), 1, DOWN, DOWN),
    "customer_due": Flow("تُسجَّل في رصيد العميل", "المبيعات ومرتجعاتها تُسجَّل في رصيد العميل",
                         LANES["customer"].steps[0], ("customers",), ("customer",), 0, DOWN, DOWN),
    "customer_paid": Flow("يُحصَّل بسندات القبض", "رصيد العميل يُحصَّل بسندات القبض", ("customers",), ("receipts",),
                          ("customer",), 1, DOWN, DOWN),
}


class Arrow(QWidget):
    """السهم نفسه: خط متصل للبضاعة والأرصدة، ومتقطّع للنقدية."""

    LONG, WIDE = 30, 16

    def __init__(self, color: str, dashed: bool) -> None:
        super().__init__()
        self.color, self.dashed, self.direction = color, dashed, LEFT

    def turn(self, direction: str) -> None:
        self.direction = direction
        flat = direction in (LEFT, RIGHT)
        self.setFixedSize(*((self.LONG, self.WIDE) if flat else (self.WIDE, self.LONG - 6)))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: ANN001, N802 - Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate({RIGHT: 0, DOWN: 90, LEFT: 180, UP: 270}[self.direction])
        tip = max(self.width(), self.height()) / 2 - 1
        pen = QPen(QColor(self.color), 2.4)
        pen.setCapStyle(Qt.FlatCap)
        if self.dashed:
            pen.setDashPattern([1.9, 1.3])
        painter.setPen(pen)
        painter.drawLine(QPointF(-tip, 0), QPointF(tip - 8, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.color))
        painter.drawPolygon(QPolygonF([QPointF(tip, 0), QPointF(tip - 9, -6), QPointF(tip - 9, 6)]))


class FlowMark(QWidget):
    """سهم ومعناه: الكلام تحت السهم اللي بالعرض، وجنب السهم اللي بالطول."""

    def __init__(self, flow: Flow) -> None:
        super().__init__()
        self.flow = flow
        self.arrow = Arrow(GREEN if flow.cash else NAVY if len(flow.lanes) > 1 else INK, flow.cash)
        self.text = label(flow.text, INK, 12)
        self.line = QBoxLayout(QBoxLayout.LeftToRight, self)
        self.line.setContentsMargins(0, 0, 0, 0)
        self.line.setSpacing(4)
        self.line.addStretch(1)
        self.line.addWidget(self.arrow, 0, Qt.AlignCenter)
        self.line.addWidget(self.text, 1)
        self.line.addStretch(0)
        self.setToolTip(flow.tip)
        self.setAccessibleName(flow.tip)

    def turn(self, direction: str) -> None:
        flat = direction in (LEFT, RIGHT)
        self.arrow.turn(direction)
        self.line.setDirection(QBoxLayout.TopToBottom if flat else QBoxLayout.LeftToRight)
        self.line.setStretch(2, int(not flat))               # السهم اللي بالطول في نص العمود بالظبط، والكلام بعده
        self.line.setStretch(3, int(flat))
        self.text.setText(self.flow.text.replace(" ", "\n") if flat else self.flow.text)
        self.text.setAlignment(Qt.AlignCenter if flat else Qt.AlignLeading | Qt.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred if flat else QSizePolicy.Fixed)
        self.setMinimumWidth(SIDE if flat else 0)
        self.setMaximumWidth(SIDE if flat else 16777215)


class KpiMapScreen(KpiScreen):
    TARGET = "kpi_map"
    TITLE = "لوحة المؤشرات  •  خريطة البضاعة والنقدية"
    SERVICE = KpiMapService
    KEYS = tuple(key for lane in LANES.values() for step in lane.steps for key in step)
    POOL = "map"

    def _build_content(self) -> None:
        self.heads = {}
        for name, lane in LANES.items():
            head = self.heads[name] = label(lane.title, "white", 15)
            head.setAlignment(Qt.AlignCenter)
            head.setFixedHeight(32)
            head.setStyleSheet(head.styleSheet() + f"background:{lane.tone};border-radius:8px;")
            head.hide()
        self.marks = {name: FlowMark(flow) for name, flow in FLOWS.items()}
        for mark in self.marks.values():
            mark.hide()
        colors = {key: LOOK[key][1] for key in VOUCHERS} | {"expenses": COST}
        self.panels = {"cash": MonthsPanel("", colors)}
        self.body.addWidget(self.panels["cash"])

    def _sync_panels(self, keys: tuple[str, ...]) -> None:
        sides = [word for word, own in (("الداخلة", "receipts" in keys), ("الخارجة", {"payments", "expenses"} & set(keys)))
                 if own]
        panel = self.panels["cash"]
        panel.heading.setText(f"النقدية {' و'.join(sides)} بالشهر")
        panel.note = (" السندات بلا شيكات." if {"receipts", "payments"} & set(keys) else "") + (
            " المصروفات شاملة الضريبة." if "expenses" in keys else "")
        panel.setVisible(bool(sides))

    # ---- الخريطة ----------------------------------------------------------------
    def flows(self) -> list[str]:
        return [name for name, flow in FLOWS.items() if any(key in self.cards for key in flow.start)
                and any(key in self.cards for key in flow.end)]

    def lanes(self) -> list[str]:
        return [name for name, lane in LANES.items() if any(key in self.cards for step in lane.steps for key in step)]

    def _plan(self, width: int, need: int) -> tuple:
        """(الأعمدة جنب بعض؟، الفاتورة ومرتجعها جنب بعض؟)."""
        lanes, room = max(1, len(self.lanes())), width - 2 * MARGIN
        between = len({FLOWS[name].lanes for name in self.flows() if len(FLOWS[name].lanes) == 2})
        lane = (room - between * SIDE - (lanes - 1 + between) * GAP) // lanes
        side = lane >= max(LANE, need)
        return side, ((lane if side else room) - GAP) // 2 >= max(HALF, need)

    def _place_cards(self, plan: tuple) -> None:
        side, pairs = plan
        flows, lanes = self.flows(), self.lanes()
        # ``removeWidget`` مش ``takeAt``: العنصر القديم بيفضل ماسك الكارت ← ارتفاعه مابيتحدّثش لما كلامه يطول
        for widget in (*self.cards.values(), *self.heads.values(), *self.marks.values()):
            self.grid.removeWidget(widget)
        for i in range(self.grid.columnCount()):
            self.grid.setColumnStretch(i, 0)
        for name, head in self.heads.items():
            head.setVisible(name in lanes)
        for name, mark in self.marks.items():
            mark.turn(FLOWS[name].side if side else FLOWS[name].stacked)
            mark.setVisible(name in flows)
        row = 0
        for name in lanes:
            column = 3 * ORDER.index(name) if side else 0        # كل عمود = خانتين، وبعدهم خانة الأسهم
            self.grid.setColumnStretch(column, 1)
            self.grid.setColumnStretch(column + 1, 1)
            end = self._place_lane(name, flows, 0 if side else row, column, plan)
            if not side:
                row = self._place_between(name, flows, end)
        if side:
            for name in flows:
                flow = FLOWS[name]
                if len(flow.lanes) == 2:
                    top, rows = self._step_rows(flow.step, plan)
                    self.grid.addWidget(self.marks[name], top, 3 * ORDER.index(flow.lanes[0]) + 2, rows, 1)

    @staticmethod
    def _step_rows(step: int, plan: tuple) -> tuple[int, int]:
        """(أول صف، عدد الصفوف): العنوان صف 0، وكل خطوة ليها صفّين (الفاتورة ومرتجعها) وبعدهم صف السهم.

        الكارت بيمتد على الصفّين لو جنبه فاتورة تحتها مرتجعها بس."""
        side, pairs = plan
        return 1 + 3 * step, 2 if step == 0 and side and not pairs else 1

    def _place_lane(self, name, flows, row, column, plan) -> int:  # noqa: ANN001
        """عمود كامل من عند ``row``، وبيرجّع أول صف فاضي بعده."""
        self.grid.addWidget(self.heads[name], row, column, 1, 2)
        for step, keys in enumerate(LANES[name].steps):
            top, rows = self._step_rows(step, plan)
            cards = [self.cards[key] for key in keys if key in self.cards]
            beside = plan[1] and len(cards) == 2
            for i, card in enumerate(cards):
                if beside:
                    self.grid.addWidget(card, row + top, column + i, rows, 1)
                elif len(cards) == 2:
                    self.grid.addWidget(card, row + top + i, column, 1, 2)
                else:
                    self.grid.addWidget(card, row + top, column, rows, 2)
            for flow in flows:
                if FLOWS[flow].lanes == (name,) and FLOWS[flow].step == step:
                    self.grid.addWidget(self.marks[flow], row + top + 2, column, 1, 2)
        return row + 3 * len(LANES[name].steps)

    def _place_between(self, name, flows, row) -> int:  # noqa: ANN001
        """الأعمدة تحت بعض: أسهم البضاعة النازلة والنقدية الطالعة جنب بعض تحت عمود ``name``."""
        between = [flow for flow in flows if len(FLOWS[flow].lanes) == 2 and FLOWS[flow].lanes[0] == name]
        for i, flow in enumerate(between):
            self.grid.addWidget(self.marks[flow], row, i, 1, 2 if len(between) == 1 else 1)
        return row + 1
