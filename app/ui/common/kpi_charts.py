"""عناصر رسوم لوحة المؤشرات، مشتركة لشاشاتها الثلاثة، ومرسومة بـ ``QPainter`` من غير مكتبة رسوم.

* ``MonthColumns`` أعمدة الشهور (سلسلة أو أكتر) · ``Ring`` حلقة التقسيم · ``BarList`` أشرطة بالاسم والقيمة، وكل واحد
  جوه ``ChartPanel``: عنوان وسطر توضيح ومفتاح ألوان ورسالة مكان الرسم لو مفيش حاجة تترسم.
* الزمن ماشي من اليمين للشمال زي الكلام: الأقدم على اليمين.
* القيمة بتظهر بالماوس أو بالأسهم والرسم محدّد، وكل القيم مكتوبة في وصف الرسم لقارئ الشاشة.
* المعنى مابيعتمدش على اللون لوحده: السلسلة التانية بخطوط مايلة والتالتة بخطوط بالعرض · السالب تحت الصفر
  وبعلامته · أجزاء الحلقة بنسبها · شهور الفترة المختارة مظللة وخطها عريض.
* النصوص كلها بالعربية الفصحى.
"""
from __future__ import annotations

from datetime import date
from html import escape
from math import atan2, ceil, cos, degrees, floor, hypot, log10, radians, sin

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QToolTip, QVBoxLayout, QWidget,
)

from app.services.company_service import MONTHS_AR
from app.services.kpi_dashboard_service import CARDS, CHART_MONTHS, FILTERS, WHY_BLOCKED, KpiFilters, month_end
from app.ui.common.theme import BORDER_CARD, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import ltr
from app.ui.screens.daily_summary_screen import BLUE, label, money
from app.ui.screens.stock_report_base import NAVY

LOSS = "#AD1928"
COST = "#D97706"                                 # برتقالي المصروفات أفتح من الكارت: الغامق بيتلخبط مع الأخضر في عمى الألوان
GRID, AXIS, TRACK, INK = "#E6EBF1", "#94A3B8", "#EEF2F6", "#526276"
MARKED = QColor(19, 122, 56, 20)
UNITS = ((10 ** 12, "تريليون"), (10 ** 9, "مليار"), (10 ** 6, "مليون"), (10 ** 3, "ألف"))
WAITING, NOT_COUNTED = "جارٍ الحساب…", "لم يُحسب"
MAX_BAR, BAR_GAP = 22, 2
PATTERNS = (None, Qt.BDiagPattern, Qt.HorPattern)      # نقشة كل سلسلة بترتيبها في الرسم والمفتاح


def quoted(names) -> str:  # noqa: ANN001
    return " و".join(f"«{FILTERS[name]}»" for name in names)


def blocked_text(key: str, names) -> str:  # noqa: ANN001
    return f"لا ينطبق {quoted(names)} على هذا الرسم. {' '.join(WHY_BLOCKED[key][name] for name in names)}"


def month_name(month: date) -> str:
    return f"{MONTHS_AR[month.month - 1]} {month.year}"


def short(value: float) -> str:
    """رقم المحور مختصر: ``2.5 مليون``."""
    size, unit = next(((size, unit) for size, unit in UNITS if abs(value) >= size), (1, ""))
    number = f"{value / size:,.2f}".rstrip("0").rstrip(".")
    return f"{ltr(number)} {unit}".strip()


def ticks(values) -> list[float]:  # noqa: ANN001
    """خطوط المحور من تحت لفوق، وفيها الصفر دايمًا: أرقام مدوّرة ومن 2 لـ 6 خطوط."""
    low, high = min([0.0, *values]), max([0.0, *values])
    span = (high - low) or 1.0
    power = 10.0 ** floor(log10(span))
    step = next((n * power for n in (0.25, 0.5, 1, 2, 2.5, 5, 10) if span / (n * power) <= 4), 10 * power)
    step = max(step, .01)                        # أصغر من القرش مالوش معنى
    return [n * step for n in range(floor(low / step), max(1, ceil(high / step)) + 1)]


def _font(widget: QWidget, size: int = 12, weight=QFont.DemiBold) -> QFont:  # noqa: ANN001
    font = QFont(widget.font())
    font.setPixelSize(size)
    font.setWeight(weight)
    return font


def _fill(painter: QPainter, shape: QPainterPath, color: str, series: int = 0) -> None:
    painter.fillPath(shape, QColor(color))
    if PATTERNS[series] is not None:
        painter.fillPath(shape, QBrush(QColor(255, 255, 255, 150), PATTERNS[series]))


def _bar(rect: QRectF, end: str) -> QPainterPath:
    """مستطيل نهايته (``top`` · ``bottom`` · ``left``) مدوّرة وناحية الصفر مربّعة."""
    radius = min(4.0, rect.width() / 2, rect.height() / 2)
    size, left, top = 2 * radius, rect.left(), rect.top()
    right, bottom = rect.right() - size, rect.bottom() - size                # مكان الركن اللي على الناحية التانية
    corners = {"top": ((left, top, 180), (right, top, 90)), "bottom": ((right, bottom, 0), (left, bottom, 270)),
               "left": ((left, top, 90), (left, bottom, 180))}[end]
    path = QPainterPath({"top": rect.bottomLeft(), "bottom": rect.topRight(), "left": rect.topRight()}[end])
    for x, y, angle in corners:                  # خط واحد مقفول من غير دمج أشكال: الدمج كان بيفضّي العمود الرفيع
        path.arcTo(QRectF(x, y, size, size), angle, 90 if end == "left" else -90)
    path.lineTo({"top": rect.bottomRight(), "bottom": rect.topLeft(), "left": rect.bottomRight()}[end])
    path.closeSubpath()
    return path


class Swatch(QWidget):
    """مربّع مفتاح الألوان بنفس شكل السلسلة في الرسم."""

    def __init__(self, color: str, series: int = 0) -> None:
        super().__init__()
        self.color, self.series = color, series
        self.setFixedSize(13, 13)

    def paintEvent(self, _event) -> None:  # noqa: ANN001, N802 - Qt
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 3, 3)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        _fill(painter, path, self.color, self.series)


class Chart(QWidget):
    """أساس الرسوم اللي ليها قيم بالماوس والأسهم. الوارث بيملا ``tips`` ويحدد ``hit`` و``spot``."""

    def __init__(self) -> None:
        super().__init__()
        self.tips: list[str] = []                # نص كل قيمة (rich text)
        self.current: int | None = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def hit(self, pos: QPointF) -> int | None:
        raise NotImplementedError

    def spot(self, index: int) -> QPoint:
        raise NotImplementedError

    def _set(self, tips: list[str], description: str) -> None:
        self.tips, self.current = tips, None
        self.setAccessibleDescription(description)
        self.update()

    def point(self, index: int | None, at: QPoint | None = None) -> None:
        if index != self.current:
            self.current = index
            self.update()
        if index is None:
            QToolTip.hideText()
        else:
            QToolTip.showText(self.mapToGlobal(at or self.spot(index)), f"<div dir='rtl'>{self.tips[index]}</div>", self)

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        self.point(self.hit(event.position()) if self.tips else None, event.position().toPoint())

    def leaveEvent(self, _event) -> None:  # noqa: ANN001, N802 - Qt
        self.point(None)

    def focusOutEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        self.point(None)
        super().focusOutEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        step = {Qt.Key_Left: 1, Qt.Key_Right: -1}.get(event.key())           # الأحدث ناحية الشمال
        if step is None or not self.tips:
            super().keyPressEvent(event)
            return
        start = self.current if self.current is not None else (-1 if step == 1 else len(self.tips))
        self.point(max(0, min(len(self.tips) - 1, start + step)))

    def _focus_frame(self, painter: QPainter) -> None:
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(GREEN), 1))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 5, 5)


class MonthColumns(Chart):
    """عمود لكل شهر في كل سلسلة. ``series`` = ‏``(العنوان، اللون، القيم)`` بترتيب ``months``."""

    TOP, BOTTOM, AXIS_GAP = 10, 24, 7

    def __init__(self, height: int = 215) -> None:
        super().__init__()
        self.months: tuple[date, ...] = ()
        self.series: list[tuple[str, str, list]] = []
        self.marked: list[bool] = []
        self.yearly = False
        self.lines: list[float] = [0.0, 1.0]
        self.setFixedHeight(height)
        self.setMinimumWidth(260)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, months, series, date_from: date, date_to: date, yearly: bool = False) -> None:  # noqa: ANN001
        """``yearly`` = كل عمود سنة (``months`` أول يوم فيها). التظليل لحد 12 شهر بس: الأطول هو الفترة نفسها."""
        self.months, self.series, self.yearly = tuple(months), list(series), yearly
        whole = yearly or len(self.months) > CHART_MONTHS
        self.marked = [not whole and m <= date_to and month_end(m) >= date_from for m in self.months]
        self.lines = ticks([float(v) for _t, _c, values in self.series for v in values])
        tips, texts = [], []
        for i, month in enumerate(self.months):
            amounts = [(title, money(values[i])) for title, _color, values in self.series]
            name = f"سنة {month.year}" if yearly else month_name(month)
            tips.append(f"<b>{name}</b>" + "".join(
                f"<br>{escape(title)}: <b>{amount}</b>" for title, amount in amounts))
            texts.append(f"{name}: " + "، ".join(f"{title} {amount}" for title, amount in amounts))
        self.setAccessibleName(" و".join(title for title, _color, _values in self.series) + (" بالسنة" if yearly else " بالشهر"))
        self._set(tips, "\n".join(texts))

    # ---- الأماكن ----------------------------------------------------------------
    def _metrics(self) -> QFontMetrics:
        return QFontMetrics(_font(self))

    def _axis_width(self) -> int:
        return max(self._metrics().horizontalAdvance(short(v)) for v in self.lines) + self.AXIS_GAP + 2

    def _plot(self) -> QRectF:
        return QRectF(2, self.TOP, self.width() - self._axis_width() - 2, self.height() - self.TOP - self.BOTTOM)

    def _y(self, value: float) -> float:
        plot, low, high = self._plot(), self.lines[0], self.lines[-1]
        return plot.top() + (high - value) / (high - low) * plot.height()

    def slot(self, index: int) -> QRectF:
        plot = self._plot()
        width = plot.width() / max(1, len(self.months))
        return QRectF(plot.right() - width * (index + 1), 0, width, self.height())

    def bar(self, series: int, index: int) -> QRectF:
        """مكان العمود: ارتفاعه بكسل على الأقل لو القيمة مش صفر."""
        slot, count = self.slot(index), len(self.series)
        width = max(2.0, min(MAX_BAR, (slot.width() * .72 - BAR_GAP * (count - 1)) / count))
        whole = width * count + BAR_GAP * (count - 1)
        left = slot.center().x() + whole / 2 - width * (series + 1) - BAR_GAP * series
        value, zero = float(self.series[series][2][index]), self._y(0)
        size = max(abs(self._y(value) - zero), 1.0 if value else 0.0)
        return QRectF(left, zero - size if value >= 0 else zero, width, size)

    def month_labels(self) -> list[str]:
        """أسماء الشهور لو العرض يكفّيها، وإلا ‎«07/26»، وإلا شهر آه وشهر لأ — من غير قصّ أي كلمة.

        أكتر من 12 شهر: «07/26» على طول، لأن اسم الشهر بيتكرر. السنين بأرقامها."""
        if not self.months:
            return []
        room, bold = self.slot(0).width() - 4, QFontMetrics(_font(self, weight=QFont.ExtraBold))
        names, short_names = [MONTHS_AR[m.month - 1] for m in self.months], [ltr(f"{m:%m/%y}") for m in self.months]
        for texts in ([[str(m.year) for m in self.months]] if self.yearly else
                      [short_names] if len(self.months) > CHART_MONTHS else [names, short_names]):
            widest = max(bold.horizontalAdvance(text) for text in texts)
            if widest <= room:
                return texts
        every = ceil(widest / max(1.0, room))
        last = len(texts) - 1
        return [text if (last - i) % every == 0 else "" for i, text in enumerate(texts)]

    def label_box(self, index: int, text: int) -> QRectF:
        """مكان اسم الشهر تحت عموده، ولو أعرض منه عند الطرف بيدخل لجوه بدل ما يتقص."""
        wide = text + 2.0
        left = max(0.0, min(self.slot(index).center().x() - wide / 2, self.width() - wide))
        return QRectF(left, self.height() - self.BOTTOM + 3, wide, self.BOTTOM - 3)

    def hit(self, pos: QPointF) -> int | None:
        return next((i for i in range(len(self.months)) if self.slot(i).contains(pos)), None)

    def spot(self, index: int) -> QPoint:
        return QPoint(int(self.slot(index).center().x()), int(self._plot().center().y()))

    # ---- الرسم ------------------------------------------------------------------
    def paintEvent(self, _event) -> None:  # noqa: ANN001, N802 - Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        plot = self._plot()
        for i, marked in enumerate(self.marked):
            slot = self.slot(i)
            if marked:
                painter.fillRect(slot, MARKED)
            if i == self.current:
                painter.fillRect(slot, QColor(19, 39, 71, 18))
        painter.setFont(_font(self))
        for value in self.lines:
            y = round(self._y(value)) + .5
            painter.setPen(QPen(QColor(GRID if value else AXIS), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(INK))
            painter.drawText(QRectF(plot.right() + self.AXIS_GAP, y - 10, self.width() - plot.right() - self.AXIS_GAP, 20),
                             Qt.AlignVCenter | Qt.AlignLeft | Qt.AlignAbsolute, short(value))
        for s, (_title, color, values) in enumerate(self.series):
            for i, value in enumerate(values):
                if value:
                    tone = LOSS if value < 0 and len(self.series) == 1 else color
                    _fill(painter, _bar(self.bar(s, i), "top" if value > 0 else "bottom"), tone, s)
        for i, text in enumerate(self.month_labels()):
            slot = self.slot(i)
            painter.setFont(_font(self, weight=QFont.ExtraBold if self.marked[i] else QFont.DemiBold))
            painter.setPen(QColor(NAVY if self.marked[i] else INK))
            painter.drawText(self.label_box(i, painter.fontMetrics().horizontalAdvance(text)),
                             Qt.AlignHCenter | Qt.AlignTop, text)
        self._focus_frame(painter)


class Ring(Chart):
    """حلقة أجزاء موجبة مجموعها الكل. ``parts`` = ‏``(العنوان، اللون، القيمة)``، وفي النص عنوان ورقم."""

    SIZE, HOLE, GAP = 156, .57, 2                # ‏``HOLE`` = نصف قطر الفتحة من نصف قطر الحلقة
    RADIUS = SIZE / 2 - 2

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[tuple[str, str, float]] = []
        self.caption = self.center = ""
        self.setFixedSize(self.SIZE, self.SIZE)

    def set_data(self, parts, caption: str, center: str) -> None:  # noqa: ANN001
        self.caption, self.center = caption, center
        whole = sum(value for _title, _color, value in parts)
        self.parts = [(title, color, float(value / whole)) for title, color, value in parts if value > 0]
        shown = [(title, value, value / whole) for title, _color, value in parts if value > 0]
        self.setAccessibleName(f"{caption} {center}")
        self._set([f"<b>{escape(t)}</b><br>{money(v)}<br>{ltr(f'{share:.1%}')}" for t, v, share in shown],
                  "\n".join(f"{t} {money(v)} {share:.1%}" for t, v, share in shown))

    def angles(self) -> list[tuple[float, float]]:
        """(البداية، الطول) بالدرجات من فوق ومع عقارب الساعة."""
        out, start = [], 0.0
        for _title, _color, share in self.parts:
            out.append((start, share * 360))
            start += share * 360
        return out

    def hit(self, pos: QPointF) -> int | None:
        x, y = pos.x() - self.SIZE / 2, pos.y() - self.SIZE / 2
        if not self.RADIUS * self.HOLE - 4 <= hypot(x, y) <= self.RADIUS + 2:
            return None
        angle = degrees(atan2(x, -y)) % 360
        return next((i for i, (start, size) in enumerate(self.angles()) if start <= angle < start + size), None)

    def _middle(self, index: int) -> QPointF:
        start, size = self.angles()[index]
        turn, radius = radians(start + size / 2), self.RADIUS * (1 + self.HOLE) / 2
        return QPointF(self.SIZE / 2 + radius * sin(turn), self.SIZE / 2 - radius * cos(turn))

    def spot(self, index: int) -> QPoint:
        return self._middle(index).toPoint()

    def paintEvent(self, _event) -> None:  # noqa: ANN001, N802 - Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(2, 2, self.SIZE - 4, self.SIZE - 4)
        cut = self.RADIUS * (1 - self.HOLE)
        hole = box.adjusted(cut, cut, -cut, -cut)
        font = _font(self, 11, QFont.ExtraBold)
        for i, ((_title, color, share), (start, size)) in enumerate(zip(self.parts, self.angles())):
            path = QPainterPath()
            path.arcMoveTo(box, 90 - start)
            path.arcTo(box, 90 - start, -size)
            path.arcTo(hole, 90 - start - size, size)
            path.closeSubpath()
            painter.fillPath(path, QColor(color).darker(115) if i == self.current else QColor(color))
            if len(self.parts) > 1:
                painter.setPen(QPen(QColor("white"), self.GAP))
                painter.drawPath(path)
            text = ltr(f"{share:.0%}")
            if QFontMetrics(font).horizontalAdvance(text) + 10 <= radians(size) * (self.RADIUS - cut / 2):
                painter.setFont(font)
                painter.setPen(QColor("white"))
                middle = self._middle(i)
                painter.drawText(QRectF(middle.x() - 30, middle.y() - 10, 60, 20), Qt.AlignCenter, text)
        half = hole.center().y()
        painter.setFont(_font(self, 12))
        painter.setPen(QColor(INK))
        painter.drawText(QRectF(hole.left(), half - 21, hole.width(), 18), Qt.AlignCenter, self.caption)
        painter.setFont(_font(self, 18, QFont.ExtraBold))
        painter.setPen(QColor(NAVY))
        painter.drawText(QRectF(hole.left(), half - 4, hole.width(), 25), Qt.AlignCenter, self.center)
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(GREEN), 1))
            painter.drawEllipse(box.adjusted(-1.5, -1.5, 1.5, 1.5))


class Bar(QWidget):
    """شريط من اليمين بطول نسبته، وتحته مجرى فاتح بالطول كله."""

    def __init__(self, share: float, color: str) -> None:
        super().__init__()
        self.share, self.color = share, color
        self.setFixedHeight(14)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def length(self) -> float:
        return max(2.0, self.share * self.width())

    def paintEvent(self, _event) -> None:  # noqa: ANN001, N802 - Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(TRACK))
        size = self.length()
        _fill(painter, _bar(QRectF(self.width() - size, 0, size, self.height()), "left"), self.color)


class BarList(QWidget):
    """سطر لكل اسم: الاسم (بيتكسر لو طويل) والشريط والقيمة كاملة. الطول من القيمة من غير إشارتها."""

    def __init__(self) -> None:
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(7)
        self.grid.setColumnStretch(0, 5)
        self.grid.setColumnStretch(1, 6)
        self.rows: list[tuple[QLabel, Bar, QLabel]] = []

    def set_rows(self, rows, color: str, most=None) -> None:  # noqa: ANN001 - (الاسم، القيمة)
        """``most`` = القيمة اللي بتملا الشريط لو السطور دي صفحة من أكتر."""
        for widget in (w for row in self.rows for w in row):
            self.grid.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self.rows = []
        most = most or max((abs(value) for _name, value in rows), default=0) or 1
        for i, (name, value) in enumerate(rows):
            title = label(name, "#182334", 13, False)
            title.setWordWrap(True)
            title.setMinimumWidth(90)
            bar = Bar(float(abs(value) / most), LOSS if value < 0 else color)
            amount = label(money(value), LOSS if value < 0 else "#182334", 13)
            amount.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
            for column, widget in enumerate((title, bar, amount)):
                widget.setToolTip(f"{name}\n{money(value)}")
                self.grid.addWidget(widget, i, column)
            self.rows.append((title, bar, amount))


class ChartPanel(QFrame):
    """إطار الرسم. ``wait`` و``say`` بيحطّوا كلام مكان الرسم بنفس ارتفاعه ← الشاشة مابتتنططش."""

    HEIGHT = 120                                  # أقل ارتفاع لمحتوى اللوحة

    def __init__(self, title: str, framed: bool = True) -> None:
        super().__init__()
        self.pending = True
        self.setObjectName("chart")
        if framed:
            self.setStyleSheet(f"QFrame#chart {{background:white;border:1px solid {BORDER_CARD};border-radius:9px;}}")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(*((13, 9, 13, 11) if framed else (0, 0, 0, 0)))
        self.box.setSpacing(5)
        self.heading = label(title, NAVY, 15 if framed else 14)
        self.heading.setWordWrap(True)
        self.hint = label("", TEXT_MUTED, 12, False)
        self.hint.setWordWrap(True)
        self.legend = QWidget()
        self.keys = QHBoxLayout(self.legend)
        self.keys.setContentsMargins(0, 0, 0, 0)
        self.keys.setSpacing(6)
        self.keys.addStretch(1)
        self.message = label("", TEXT_MUTED, 13, False)
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignCenter)
        self.content = self._content()
        for widget in (self.heading, self.hint, self.legend, self.content):
            self.box.addWidget(widget)
        self.box.addWidget(self.message)
        self.box.addStretch(1)
        self.legend.hide()
        self.wait()

    def _content(self) -> QWidget:
        raise NotImplementedError

    def wait(self, text: str = WAITING) -> None:
        self.set_hint("")                        # كانت بتقول شهور الفلتر القديم
        self._say(text)
        self.pending = True

    def say(self, text: str) -> None:
        self._say(text)
        self.pending = False

    def _say(self, text: str) -> None:
        self.content.hide()
        self.legend.hide()
        self.message.setText(text)
        self.message.setMinimumHeight(self.HEIGHT)
        self.message.show()

    def show_content(self) -> None:
        self.pending = False
        self.message.hide()
        self.content.show()

    def set_hint(self, text: str) -> None:
        self.hint.setText(text)
        self.hint.setVisible(bool(text))

    def set_legend(self, keys) -> None:  # noqa: ANN001 - (العنوان، اللون) بترتيب السلاسل في الرسم
        while self.keys.count() > 1:
            widget = self.keys.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for i, (title, color) in enumerate(keys):
            self.keys.insertWidget(2 * i, Swatch(color, i))
            self.keys.insertWidget(2 * i + 1, label(title, "#182334", 13, False))
        self.legend.setVisible(bool(keys))


class MonthsPanel(ChartPanel):
    """أعمدة شهور الفترة (12 على الأقل، والطويلة بالسنة) لكارت أو أكتر (``KpiDashboardService._chart``). ``colors`` = لون كل كارت ·
    ``note`` = توضيح من الشاشة بعد سطر الشهور."""

    def __init__(self, title: str, colors: dict[str, str], height: int = 215, framed: bool = True) -> None:
        self.colors, self.HEIGHT, self.note = colors, height, ""
        super().__init__(title, framed)

    def _content(self) -> QWidget:
        self.chart = MonthColumns(self.HEIGHT)
        return self.chart

    def show_result(self, result: dict, f: KpiFilters) -> None:
        series, months, yearly = result["series"], result["months"], result.get("yearly", False)
        month, year = (("بالشهر", "كل شهر"), ("بالسنة", "كل سنة"))
        title = self.heading.text()
        for old, new in zip(*((month, year) if yearly else (year, month))):
            title = title.replace(old, new)
        self.heading.setText(title)
        span = f"من {month_name(result.get('since', months[0]))} إلى {month_name(f.date_to)}"
        if f.date_to != month_end(f.date_to):
            span += f" (حتى {f.date_to:%d/%m/%Y})"
        note = "".join(f"\nلا تظهر «{CARDS[key].title}»: {' '.join(WHY_BLOCKED[key][name] for name in names)}"
                       for key, names in result["blocked"].items()) if series else ""
        columns = ("وكل عمود سنة" if yearly else "وكل عمود شهر" if len(months) > CHART_MONTHS else
                   "وشهور الفترة المختارة مظللة")
        self.set_hint(f"{span}، {columns}.{self.note}{note}")
        if not series:
            self.set_hint("")
            self.say("\n".join(dict.fromkeys(blocked_text(key, names) for key, names in result["blocked"].items())))
        elif not any(value for one in series for value in one["values"]):
            self.say("لا توجد حركة في هذه الفترة بالفلاتر المختارة.")
        else:
            self.chart.set_data(months, [(one["title"], self.colors[one["key"]], one["values"]) for one in series],
                                f.date_from, f.date_to, yearly)
            self.show_content()
            self.set_legend([(one["title"], self.colors[one["key"]]) for one in series] if len(series) > 1 else [])


SPLIT = (("goods", "تكلفة البضاعة", BLUE), ("expenses", "المصروفات", COST), ("profit", "الربح", GREEN))


class SplitPanel(ChartPanel):
    """إيراد أوامر التوريد مقسوم على التكلفة والمصروفات والربح — من كارت الأرباح نفسه."""

    HEIGHT = Ring.SIZE

    def _content(self) -> QWidget:
        host = QWidget()
        self.line = QBoxLayout(QBoxLayout.LeftToRight, host)
        self.line.setContentsMargins(0, 0, 0, 0)
        self.line.setSpacing(14)
        self.ring = Ring()
        self.line.addWidget(self.ring, 0, Qt.AlignCenter)
        table = QWidget()
        self.grid = QGridLayout(table)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(7)
        self.grid.setVerticalSpacing(1)
        self.grid.setColumnStretch(1, 1)
        self.amounts: dict[str, QLabel] = {}
        self.marks: dict[str, Swatch] = {}
        for i, (key, title, color) in enumerate((("revenue", "الإيراد", ""), *SPLIT)):
            if color:
                self.marks[key] = Swatch(color)
                self.grid.addWidget(self.marks[key], 2 * i, 0)
            self.grid.addWidget(label(title, INK, 13, False), 2 * i, 1)
            amount = self.amounts[key] = label("", NAVY, 14)
            amount.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
            self.grid.addWidget(amount, 2 * i + 1, 1)
        self.line.addWidget(table, 1)
        self.why = label("", TEXT_MUTED, 13, False)
        self.why.setWordWrap(True)
        self.why.setAlignment(Qt.AlignCenter)
        outer = QWidget()
        rows = QVBoxLayout(outer)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.addWidget(self.why)
        rows.addWidget(host)
        return outer

    def show_result(self, card: dict, _f: KpiFilters) -> None:
        self.set_hint("المبالغ قبل الضريبة")
        if not card["applies"]:
            self.set_hint("")
            self.say(blocked_text(card["key"], card["blocked"]))
            return
        parts, revenue = card["parts"], card["net"]
        if not revenue and not any(parts.values()):
            self.say("لا توجد حركة على أوامر التوريد في هذه الفترة.")
            return
        why = ("لا يوجد إيراد يُقسَّم في هذه الفترة." if revenue <= 0 else
               "لا يوجد ربح في هذه الفترة، فالتكلفة والمصروفات تستنفد الإيراد كله أو تزيد عليه." if parts["profit"] <= 0 else
               "أحد البنود بالسالب، فلا يمكن رسم الحلقة." if min(parts.values()) < 0 else "")
        for key, amount in self.amounts.items():
            value = revenue if key == "revenue" else parts[key]
            share = "" if why or key == "revenue" else f" ({ltr(f'{value / revenue:.1%}')})"
            amount.setText(money(value) + share)
            amount.setStyleSheet(f"color:{LOSS if value < 0 else NAVY};font-size:14px;font-weight:800;"
                                 "background:transparent;")
        self.why.setText(why)
        self.why.setVisible(bool(why))
        self.ring.setVisible(not why)
        if not why:
            self.ring.set_data([(title, color, parts[key]) for key, title, color in SPLIT], "هامش الربح",
                               ltr(f"{card['margin']:.1%}"))
        self.show_content()

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        table = self.grid.parentWidget().minimumSizeHint().width()
        room = self.width() - 26
        beside = Ring.SIZE + self.line.spacing() + table <= room
        self.line.setDirection(QBoxLayout.LeftToRight if beside else QBoxLayout.TopToBottom)


class TopPanel(ChartPanel):
    """أكبر أرصدة كارت العملاء أو الموردين (``top``)."""

    def __init__(self, title: str, color: str) -> None:
        self.color = color
        super().__init__(title)

    def _content(self) -> QWidget:
        self.bars = BarList()
        return self.bars

    def show_result(self, card: dict, f: KpiFilters) -> None:
        self.set_hint(f"حتى تاريخ {f.date_to:%d/%m/%Y}")
        if not card["applies"]:
            self.set_hint("")
            self.say(blocked_text(card["key"], card["blocked"]))
        elif not card["top"]:
            self.say("لا توجد أرصدة بالفلاتر المختارة.")
        else:
            self.bars.set_rows(card["top"], self.color)
            self.show_content()
