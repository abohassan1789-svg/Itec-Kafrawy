"""أساس شاشات لوحة المؤشرات: الفلاتر والكروت والحساب في الخلفية والتفاصيل. كل شاشة بتحط ترتيب كروتها ورسومها بس.

* الكروت بتتحسب في الخلفية (``KpiFeed``) وبتظهر كارت كارت، وأي تغيير في الفلاتر بيلغي الحساب اللي قبله.
* الفلاتر صفّين (طلب المستخدم 2026-12-23): التاريخين والفترات السريعة، وتحتهم خانات البحث الأربعة بعرض الشاشة.
  الاسم الأطول من خانته بينتهي بـ «…» وبيتكتب كامل في سطر الفلاتر.
* الرسوم (``kpi_charts``) بتيجي بعد الكروت في نفس الطلب ونفس اللقطة ← مابتأخّرهاش، ومابتتحسبش لو الفلتر اتغيّر.
* كل النصوص اللي بتظهر هنا بالعربية الفصحى (طلب المستخدم 2026-12-23) ← الأخطاء بتتعرض في سطر جوه الشاشة بنصها هنا،
  مش بالرسائل المشتركة اللي بالعامية.
* الوارث بيحدد: ``TARGET`` و``TITLE`` و``SERVICE`` و``KEYS`` (ترتيب الكروت) و``POOL``، ودوال ``_build_content``
  و``_sync_panels`` و``_plan`` و``_place_cards``.
"""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtGui import QPainter, QShortcut
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QStyle,
    QStyleOptionFrame, QVBoxLayout, QWidget,
)

from app.security.session import SESSION
from app.services.permission_service import PermissionService
from app.services.kpi_dashboard_service import CARDS, FILTERS, TRADE, KpiDashboardService, KpiFilters
from app.services.project_profitability_service import NO_ENGINEER
from app.ui.common.date_edit import DateEdit
from app.ui.common.kpi_charts import NOT_COUNTED, WAITING, ChartPanel
from app.ui.common.kpi_feed import KpiFeed
from app.ui.common.party_edit import PartyEdit
from app.ui.common.theme import (
    BG_CONTENT, BORDER_CARD, GREEN, TEXT_MUTED, WARNING_BG, WARNING_TEXT, toolbar_button_style,
)
from app.ui.dialogs.kpi_detail_dialog import LOSS, VIA_ORDER_TIP, KpiDetailDialog, error_text
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.daily_summary_screen import BLUE, button, label, money
from app.ui.screens.stock_report_base import NAVY

ORANGE, OFF = "#B45309", "#64748B"
# بترتيب العرض في النموذج (ترتيب الحساب في الـ service: الأسرع الأول).
LOOK = {"sales": ("🛒", GREEN), "sales_returns": ("↩️", GREEN), "purchases": ("📦", BLUE),
        "purchase_returns": ("↩️", BLUE), "receipts": ("📥", GREEN), "payments": ("📤", BLUE),
        "customers": ("👥", GREEN), "suppliers": ("🚚", BLUE), "expenses": ("💸", ORANGE), "stock": ("🏬", NAVY),
        "profits": ("📋", GREEN)}
GAP, MARGIN = 10, 16
SPACE = 6                                       # هامش الكلام المكسور: مسافة آخر السطر بتزحزحه شمال
NARROW = 760                                    # أضيق من كده: خانات البحث عمودين بدل 4
DATES = ("من تاريخ", "إلى تاريخ")
UNITS_SHOWN = 4
WITHOUT_ENGINEER = "بلا مهندس مبيعات"
VIA_ORDER = "عن طريق أمر التوريد"
PLURALS = {"customer_id": "العملاء", "supplier_id": "الموردون", "engineer": "مهندسو المبيعات",
           "project_id": "أوامر التوريد"}


def periods(today: dt.date) -> dict[str, tuple[dt.date, dt.date]]:
    """الفترات السريعة — كلها لحد آخر الشهر زي الافتراضي."""
    two, end = KpiDashboardService.default_period(today)
    three, _ = KpiDashboardService.default_period(two)
    return {"الشهر الحالي": (today.replace(day=1), end), "آخر شهرين": (two, end), "آخر 3 أشهر": (three, end),
            "السنة الحالية": (dt.date(today.year, 1, 1), dt.date(today.year, 12, 31)),
            "السنة الماضية": (dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31))}


def quantity(value) -> str:  # noqa: ANN001 - Decimal
    return ltr(f"{value:,.3f}".rstrip("0").rstrip("."))


def detail(card: dict, filters: KpiFilters) -> tuple[str, str]:
    """سطر التفاصيل تحت الرقم، والتلميح لو فيه حاجة اختُصرت."""
    if not card["applies"]:
        return card["note"], ""
    key, tip = card["key"], ""
    until = f"حتى تاريخ {filters.date_to:%d/%m/%Y}"
    if key in TRADE or key == "expenses":
        parts = ["شامل الضريبة", f"قبل الضريبة {money(card['net'])}", f"العدد {card['count']:,}"]
    elif key in ("receipts", "payments"):
        parts = [f"العدد {card['count']:,}", "لا يشمل الشيكات"]
    elif key == "profits":
        margin = "—" if card["margin"] is None else ltr(f"{card['margin']:.1%}")
        parts = ["قبل الضريبة", f"الهامش {margin}", f"عدد الأوامر {card['count']:,}"]
    elif key == "stock":
        units = [f"{quantity(u['qty'])} {u['unit']}" for u in card["units"]]
        parts = [until, "بأسعار التكلفة", *units[:UNITS_SHOWN]]
        if len(units) > UNITS_SHOWN:
            parts.append(f"وحدات أخرى: {len(units) - UNITS_SHOWN}")
            tip = "\n".join(units)
    else:
        parts = [until]
        if filters.project_id is not None or filters.engineer is not None:
            parts.append("حركات أوامر التوريد فقط")
    return " · ".join(p.replace(" ", "\u00a0") for p in parts), tip      # السطر بيتكسر بين البيانات مش في نصها


class FilterEdit(PartyEdit):
    """خانة فلتر: فاضية = «الكل»، ورسائلها بالفصحى وبتظهر في الشاشة (``failed``) من غير نافذة."""

    failed = Signal(object)
    rejected = Signal()

    def __init__(self, name: str, service: KpiDashboardService) -> None:
        self.bad = False                         # مكتوب فيها كلام مالوش مطابق واحد
        engineer = name == "engineer"
        super().__init__("الكل", lambda row_id: service.options(name, row_id), PLURALS[name], include_inactive=True,
                         columns=(("orders", "عدد الأوامر"), ("name", FILTERS[name])) if engineer else
                                 (("code", "الكود"), ("name", FILTERS[name])),
                         extras=[(NO_ENGINEER, WITHOUT_ENGINEER)] if engineer else (),
                         label=(lambda r: r["name"]) if engineer else None)
        self.set_party(None)
        self.setAccessibleName(FILTERS[name])

    def _shown_text(self) -> str:
        """النص بعد ما ينتهي بـ «…» لو أطول من الخانة (وهي مش بتتكتب)."""
        margins = self.textMargins()
        clear = 30 if self.text() else 0         # مكان علامة المسح
        room = self.width() - 26 - clear - margins.left() - margins.right()
        return self.fontMetrics().elidedText(self.text(), Qt.ElideRight, max(20, room))

    def is_cut(self) -> bool:
        return bool(self.text()) and self._shown_text() != self.text()

    def paintEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        if self.hasFocus() or not self.is_cut():
            super().paintEvent(event)
            return
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        painter = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_PanelLineEdit, option, painter, self)
        painter.setPen(self.palette().text().color())
        painter.drawText(self.rect().adjusted(12, 0, -12, 0), Qt.AlignVCenter | Qt.AlignRight | Qt.AlignAbsolute,
                         self._shown_text())

    def renew(self) -> None:
        """«تحديث»: اسم المختار من جديد — ولو مارجعش (القاعدة ماردتش أو اتمسح) الاختيار بيفضل زي ما هو."""
        rows = self._load(self.currentData()) if self.row() is not None else None
        if rows:
            self.set_party(self.currentData(), rows[0])

    def search_button(self, width: int = 38, height: int = 40) -> QPushButton:
        find = super().search_button(width, height)
        find.setToolTip("البحث والاختيار من القائمة")
        find.setAccessibleName(f"البحث في {self._title}")
        return find

    def _load(self, party_id):  # noqa: ANN001, ANN202
        try:
            return self._fetch(party_id)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(exc)
            return None

    def _put(self, value, row, emit, text=None) -> None:  # noqa: ANN001
        self.bad = False
        super()._put(value, row, emit, text)
        if self._value is not None:
            self.setStyleSheet("QLineEdit { background:#E5F7EB; border:1px solid #8BC5A2; }")
            self.setToolTip(self._text)

    def _on_edited(self, text: str) -> None:
        super()._on_edited(text)
        if self.bad and not text.strip():
            self.bad = False
            self.value_changed.emit(None)

    def _reject(self, hits: int) -> None:
        self.bad = True
        super()._reject(hits)
        self.setToolTip(f"يوجد {hits} من النتائج المطابقة. أكمل الكتابة أو اختر من نافذة البحث." if hits else
                        "لا توجد نتيجة مطابقة. اكتب الكود أو اختر من نافذة البحث.")
        self.rejected.emit()


class KpiCard(QFrame):
    clicked = Signal(str)                        # مفتاح الكارت: ضغطة ماوس أو Enter أو مسافة

    def __init__(self, key: str, title: str) -> None:
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip("عرض التفاصيل")
        self.key, self.title = key, title
        self.setObjectName("kpi")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.icon, self.tone = LOOK[key]
        box = QVBoxLayout(self)
        box.setContentsMargins(13, 8, 13, 10)
        box.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(7)
        head.addWidget(label(self.icon, NAVY, 15))
        self.heading = label(title, NAVY, 15)
        self.heading.setWordWrap(True)
        head.addWidget(self.heading, 1)
        box.addLayout(head)
        self.number = QLabel()
        self.number.setTextFormat(Qt.RichText)
        self.number.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
        box.addWidget(self.number)
        self.via = label(VIA_ORDER, "#19569A", 12)
        self.via.setStyleSheet(self.via.styleSheet() + "background:#EAF1F8;border-radius:5px;padding:1px 6px;")
        self.via.setToolTip(VIA_ORDER_TIP)
        box.addWidget(self.via, 0, Qt.AlignRight | Qt.AlignAbsolute)
        self.detail = label("", TEXT_MUTED, 13, False)
        self.detail.setWordWrap(True)
        self.detail.setAlignment(Qt.AlignLeading | Qt.AlignTop)
        self.detail.setContentsMargins(SPACE, 0, 0, 0)       # من غيره أول رقم في السطر ممكن يتقص
        box.addWidget(self.detail, 1)
        self.show_empty("")

    def _paint(self, number: str, color: str, detail_text: str, tip: str = "", *, off: bool = False,
               via: bool = False) -> None:
        self.off = off
        self.setStyleSheet(f"QFrame#kpi {{background:{'#EBEFF4' if off else 'white'};border:1px solid {BORDER_CARD};"
                           f"border-top:4px solid {'#A9B5C2' if off else self.tone};border-radius:9px;}}"
                           f"QFrame#kpi:hover, QFrame#kpi:focus {{border-color:{OFF if off else self.tone};}}")
        self.number.setText(number)
        self.number.setStyleSheet(f"color:{color};font-size:22px;font-weight:800;background:transparent;")
        self.via.setVisible(via)
        self.detail.setText(detail_text)
        self.detail.setToolTip(tip)
        self.setAccessibleName(self.title)
        self.setAccessibleDescription(f"{detail_text}. اضغط Enter لعرض التفاصيل.")

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.key)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and not event.isAutoRepeat():
            self.clicked.emit(self.key)
        else:
            super().keyPressEvent(event)

    def show_empty(self, text: str) -> None:
        """من غير رقم: لسه بيتحسب، أو الحساب مااكتملش."""
        self.pending, self.value = True, None
        self._paint("—", "#A9B5C2", text)

    def show_card(self, card: dict, filters: KpiFilters) -> None:
        self.pending, self.value = False, card["value"]
        text, tip = detail(card, filters)
        if not card["applies"]:
            self._paint("—", OFF, text, off=True)
            return
        whole, fraction = f"{card['value']:,.2f}".split(".")
        number = ltr(f"{whole}<span style='font-size:15px'>.{fraction}</span>")
        self._paint(number, LOSS if card["value"] < 0 else self.tone, text, tip, via=card["via_order"])
        self.setAccessibleName(f"{self.title} {card['value']:,.2f}")


def rearrange(grid: QGridLayout, widgets: list[QWidget], columns: int, fixed: tuple[int, ...] = (),
              fill: bool = False, lead: int = 1) -> None:
    """نفس العناصر على عدد أعمدة تاني. ``fixed`` = أعمدة بعرض محتواها · ``fill`` = الأخير بيكمّل صفّه ·
    ``lead`` = عرض أول عنصر بالأعمدة."""
    for widget in widgets:
        grid.removeWidget(widget)
    for i in range(max(columns, grid.columnCount())):
        grid.setColumnStretch(i, int(i < columns and i not in fixed))
    at = 0
    for i, widget in enumerate(widgets):
        row, column = divmod(at, columns)
        last = fill and i == len(widgets) - 1
        span = columns - column if last else min(lead, columns) if i == 0 else 1
        grid.addWidget(widget, row, column, 1, span)
        at += span


class KpiScreen(QWidget):
    MODULE = "dashboard"
    TARGET = TITLE = ""
    SERVICE = KpiDashboardService                # صلاحية الشاشة ورسمها الشهري
    KEYS = tuple(LOOK)                           # ترتيب الكروت (وترتيب Tab)
    POOL = "cards"                               # طابور الحساب: شاشتين مفتوحين مايستنوش بعض

    def __init__(self, service: KpiDashboardService | None = None, parent: QWidget | None = None,
                 today: dt.date | None = None) -> None:
        super().__init__(parent)
        self._view_owner = SESSION.identity
        self.service = service or self.SERVICE()
        self.today = today or dt.date.today()
        self.cards: dict[str, KpiCard] = {}
        self.panels: dict[str, ChartPanel] = {}      # الرسوم بمفاتيح نتايجها: كارت، أو رسم آخر الطلب
        self.edits: dict[str, FilterEdit] = {}
        self.filters: KpiFilters | None = None       # فلاتر الأرقام المعروضة أو اللي بتتحسب
        self.dialog: KpiDetailDialog | None = None   # نافذة التفاصيل المفتوحة
        self._keys: set[str] | None = None           # الكروت المسموحة وقت البناء
        self._layout_key = None
        self._ready = False
        self.setWindowTitle(self.TITLE)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumSize(640, 480)
        self.setObjectName("kpiDashboard")
        self.setStyleSheet(f"QWidget#kpiDashboard, QWidget#kpiBody {{background:{BG_CONTENT};}}")
        self.feed = KpiFeed(self.service, self, pool=self.POOL)
        self.feed.result.connect(self._show_card)
        self.feed.done.connect(self._finish)
        self.feed.failed.connect(self._fail)
        self.timer = QTimer(self, interval=250, singleShot=True)
        self.timer.timeout.connect(self._start)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 12, 0, 0)
        root.setSpacing(8)
        root.addLayout(self._header())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea {background:transparent;}")
        body = QWidget()
        body.setObjectName("kpiBody")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(MARGIN, 2, MARGIN, 14)
        self.body.setSpacing(12)
        self.body.addWidget(self._filter_panel())
        self.notice = label("", WARNING_TEXT, 14)
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet(self.notice.styleSheet() + f"background:{WARNING_BG};border:1px solid #FED7AA;"
                                                             "border-radius:7px;padding:7px 12px;")
        self.body.addWidget(self.notice)
        self.grid = QGridLayout()
        self.grid.setSpacing(GAP)
        self.body.addLayout(self.grid)
        self._build_content()
        self.body.addStretch(1)
        self.scroll.setWidget(body)
        self.scroll.viewport().installEventFilter(self)
        root.addWidget(self.scroll, 1)
        QShortcut("F5", self).activated.connect(self.refresh_screen)
        self._sync_cards()
        self.reset()
        self.timer.start(0)                          # أول فتح من غير انتظار

    # ---- الشاشة الوارثة -----------------------------------------------------------
    def _build_content(self) -> None:
        """اللي تحت ``grid`` الكروت: بيملا ``panels`` ويحطها في ``body``."""
        raise NotImplementedError

    def _sync_panels(self, keys: tuple[str, ...]) -> None:
        """الرسوم اللي ليها كارت مسموح بس."""
        raise NotImplementedError

    def _plan(self, width: int, need: int) -> tuple:
        """شكل الترتيب لعرض ``width``، و``need`` = أقل عرض لأعرض كارت (فيه رقم أطول من المعتاد)."""
        raise NotImplementedError

    def _place_cards(self, plan: tuple) -> None:
        raise NotImplementedError

    # ---- البناء ----------------------------------------------------------------
    def _header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(MARGIN, 0, MARGIN, 0)
        row.setSpacing(10)
        row.addWidget(label(self.TITLE, NAVY, 21))
        self.status = label("", TEXT_MUTED, 13)
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        refresh = button("تحديث", self.refresh_screen, toolbar_button_style("primary"))
        refresh.setToolTip("إعادة حساب المؤشرات (F5)")
        row.addWidget(refresh)
        row.addWidget(button("خروج", self.close, toolbar_button_style("exit")))
        return row

    @staticmethod
    def _field(title: str, *widgets: QWidget) -> QWidget:
        host = QWidget()
        box = QVBoxLayout(host)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)
        box.addWidget(label(title, TEXT_MUTED, 13))
        row = QHBoxLayout()
        row.setSpacing(5)
        for i, widget in enumerate(widgets):
            widget.setFixedHeight(40)
            row.addWidget(widget, int(i == 0))
        box.addLayout(row)
        return host

    def _date_row(self, dates: list[QWidget]) -> QVBoxLayout:
        """الصف الأول: التاريخين والفترات السريعة و«مسح الفلاتر» — والفترات بتنزل تحتهم لو العرض مايكفّيش."""
        rows = QVBoxLayout()
        rows.setSpacing(9)
        self.date_line = QHBoxLayout()
        self.date_line.setSpacing(12)
        for field in dates:
            self.date_line.addWidget(field)
        self.chip_box = QWidget()
        self.chip_grid = QGridLayout(self.chip_box)
        self.chip_grid.setContentsMargins(0, 0, 0, 0)
        self.chip_grid.setSpacing(7)
        self.chips = {}
        for text, period in periods(self.today).items():
            chip = self.chips[text] = button(text, lambda _=False, p=period: self._set_period(*p), CHIP_STYLE)
            chip.setCheckable(True)
            chip.setFixedHeight(34)
        self.clear_button = button("مسح الفلاتر", self.reset, toolbar_button_style("refresh"))
        self.clear_button.setToolTip("العودة إلى آخر شهرين وكل الأطراف")
        self.clear_button.setFixedHeight(40)
        self.date_line.addStretch(1)
        self.date_line.addWidget(self.clear_button, 0, Qt.AlignBottom)
        self.date_rows = rows
        rows.addLayout(self.date_line)
        return rows

    def _place_chips(self, width: int) -> None:
        """``width`` = المتاح جوه لوحة الفلاتر. لو ضاق: خانات التاريخ والأزرار بمقاس أصغر الأول، عشان تفضل صف واحد."""
        chips = list(self.chips.values())
        for date_width, style in ((142, CHIP_STYLE), (128, CHIP_STYLE.replace("3px 12px", "3px 7px"))):
            for edit in (self.from_edit, self.to_edit):
                edit.setMinimumWidth(date_width)
            for chip in chips:
                chip.setStyleSheet(style)
            hint = sum(chip.sizeHint().width() for chip in chips) + 7 * (len(chips) - 1)
            fixed = 2 * date_width + self.clear_button.sizeHint().width()
            beside = fixed + hint + 12 * 3 <= width
            if beside:
                break
        self.date_line.removeWidget(self.chip_box)
        self.date_rows.removeWidget(self.chip_box)
        rearrange(self.chip_grid, chips, len(chips) if hint <= width else 3, tuple(range(len(chips))) if beside else ())
        if beside:
            self.date_line.insertWidget(len(DATES), self.chip_box, 0, Qt.AlignBottom)
            self.chip_grid.setContentsMargins(0, 0, 0, 3)            # في نص ارتفاع خانة التاريخ
        else:
            self.date_rows.addWidget(self.chip_box)
            self.chip_grid.setContentsMargins(0, 0, 0, 0)

    def _filter_panel(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("filters")
        frame.setStyleSheet(f"QFrame#filters {{background:white;border:1px solid {BORDER_CARD};border-radius:9px;}}")
        outer = QVBoxLayout(frame)
        outer.setContentsMargins(14, 10, 14, 11)
        outer.setSpacing(10)
        self.from_edit, self.to_edit = DateEdit(), DateEdit()
        self.fields: dict[str, QWidget] = {}
        for title, edit in zip(DATES, (self.from_edit, self.to_edit)):
            edit.setLayoutDirection(Qt.LeftToRight)      # قبل الصيغة: Qt بيعكس اليوم والسنة لو الخانة لسه من اليمين
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setCalendarPopup(True)
            edit.setKeyboardTracking(False)
            edit.setAccessibleName(title)
            edit.dateChanged.connect(self._changed)
            self.fields[title] = self._field(title, edit)
        for name in FILTERS:
            edit = self.edits[name] = FilterEdit(name, self.service)
            edit.value_changed.connect(self._changed)
            edit.rejected.connect(self._changed)
            edit.failed.connect(self._options_failed)
            self.fields[name] = self._field(FILTERS[name], edit, edit.search_button())
        self.shown_fields = [self.fields[name] for name in FILTERS]
        outer.addLayout(self._date_row([self.fields[name] for name in DATES]))
        self.filter_grid = QGridLayout()
        self.filter_grid.setHorizontalSpacing(12)
        self.filter_grid.setVerticalSpacing(9)
        outer.addLayout(self.filter_grid)
        self.scope = label("", TEXT_MUTED, 13, False)
        self.scope.setWordWrap(True)
        outer.addWidget(self.scope)
        return frame

    def _sync_cards(self) -> None:
        allowed = PermissionService.can_current(self.service.PERM + ".view", owner=self._view_owner)
        keys = self.service.allowed() if allowed else ()
        if set(keys) != self._keys:
            self._keys = set(keys)
            self._build_cards(keys)

    def _build_cards(self, keys: tuple[str, ...]) -> None:
        """الكروت المسموحة بترتيب الشاشة، والفلاتر اللي ليها علاقة بيها بس."""
        for card in self.cards.values():
            self.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.cards = {key: KpiCard(key, CARDS[key].title) for key in self.KEYS if key in keys}
        for card in self.cards.values():
            card.clicked.connect(self.open_detail)
        self._sync_panels(keys)
        names = self.service.filter_names() if keys else ()
        self.shown_fields = [self.fields[name] for name in FILTERS if name in names]
        for name, edit in self.edits.items():
            self.fields[name].setVisible(name in names)
            if name not in names:
                edit.set_party(None)
        self._layout_key = None
        self._arrange()

    # ---- المقاس ----------------------------------------------------------------
    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001, N802 - Qt
        if event.type() == QEvent.Resize:
            self._arrange()
        return super().eventFilter(watched, event)

    def _arrange(self) -> None:
        width = self.scroll.viewport().width()
        need = max((card.minimumSizeHint().width() for card in self.cards.values()), default=0)
        plan = self._plan(width, need)
        across = min(4 if width >= NARROW else 2, max(1, len(self.shown_fields)))
        inside = width - 2 * MARGIN - 30                                 # عرض لوحة الفلاتر من جوه
        if self._layout_key != (plan, across, inside):
            if (self._layout_key or ())[:2] != (plan, across):
                self._place_cards(plan)
                rearrange(self.filter_grid, self.shown_fields, across)
            self._layout_key = plan, across, inside
            self._place_chips(inside)
        self._show_scope()

    # ---- الفلاتر ----------------------------------------------------------------
    def _set_period(self, start: dt.date, end: dt.date) -> None:
        self._ready = False
        self.from_edit.setDate(_qdate(start))
        self.to_edit.setDate(_qdate(end))
        self._ready = True
        self._changed()

    def reset(self) -> None:
        for edit in self.edits.values():
            edit.set_party(None)
        self._set_period(*self.service.default_period(self.today))

    def current_filters(self) -> KpiFilters:
        return KpiFilters(_pydate(self.from_edit.date()), _pydate(self.to_edit.date()),
                          **{name: edit.currentData() for name, edit in self.edits.items()})

    def _changed(self, _value=None) -> None:  # noqa: ANN001
        """أي تغيير: الحساب القديم بيتلغي فوراً والأرقام القديمة بتختفي، والجديد بعد لحظة."""
        if not self._ready:
            return
        self.feed.stop()
        self.timer.stop()
        f = self.current_filters()
        for text, period in periods(self.today).items():
            self.chips[text].setChecked(period == (f.date_from, f.date_to))
        self._show_scope()
        self._waiting()
        bad = [FILTERS[name] for name, edit in self.edits.items() if edit.bad]
        if bad:
            names = " و".join(f"«{name}»" for name in bad)
            self._stop_with(f"القيمة المكتوبة في {names} غير محدّدة. اختر من نافذة البحث أو امسح الخانة.")
            return
        self.timer.start()

    def _show_scope(self) -> None:
        """سطر تحت الفلاتر: الأرقام دي على إيه، والأسماء اللي أطول من خاناتها كاملة."""
        if not self._ready:
            return
        f = self.current_filters()
        text = f"الحركات بين التاريخين · الأرصدة والمخزون حتى {f.date_to:%d/%m/%Y}"
        if f.engineer is not None:
            text += " · تدخل المستندات المرتبطة بأوامر المهندس المختار فقط"
        cut = [f"{FILTERS[name]}: {edit.text()}" for name, edit in self.edits.items()
               if edit.currentData() is not None and edit.is_cut()]
        self.scope.setText(text + ("\n" + " · ".join(cut) if cut else ""))

    def _options_failed(self, exc: BaseException) -> None:
        self._say(f"تعذّر تحميل قائمة الاختيارات. {error_text(exc)}")

    # ---- الحساب ----------------------------------------------------------------
    def refresh_screen(self) -> None:
        for edit in self.edits.values():
            edit.resolve()                           # كلام مكتوب ولسه مااتختارش
        self.edits["engineer"].renew()               # الاسم ممكن يكون اتغيّر، وبيظهر جديد في الجدول والرسم
        self._changed()
        if self.timer.isActive():
            self.timer.start(0)

    def _start(self) -> None:
        self._sync_cards()                           # الصلاحيات ممكن تكون اتغيّرت من آخر مرة
        if not self.cards:
            self._stop_with("لا توجد مؤشرات متاحة بصلاحيات العرض الحالية.")
            return
        self.filters = self.current_filters()
        self._waiting()
        self.feed.start(lambda service, f=self.filters: service.overview(f))

    def _waiting(self) -> None:
        self._say("")
        for card in self.cards.values():
            card.show_empty(WAITING)
        for panel in self.panels.values():
            panel.wait()
        self.status.setText("جارٍ حساب المؤشرات…")

    def _show_card(self, result: dict) -> None:
        """كارت، أو رسم الشاشة بعد آخر كارت."""
        panel, card = self.panels.get(result["key"]), self.cards.get(result["key"])
        if panel is not None:
            panel.show_result(result, self.filters)
        if card is not None:
            card.show_card(result, self.filters)
            self._arrange()
        done = sum(not c.pending for c in self.cards.values())
        self.status.setText("جارٍ حساب الرسوم…" if done == len(self.cards) else
                            f"جارٍ حساب المؤشرات… {done} من {len(self.cards)}")

    def _finish(self) -> None:
        self.status.setText(f"المبالغ بالجنيه المصري  •  آخر تحديث {dt.datetime.now():%H:%M:%S}")

    def _fail(self, exc: BaseException) -> None:
        self._stop_with(error_text(exc))

    def _stop_with(self, text: str) -> None:
        for card in self.cards.values():
            if card.pending:
                card.show_empty(NOT_COUNTED)
        for panel in self.panels.values():
            if panel.pending:
                panel.wait(NOT_COUNTED)
        self.status.clear()
        self._say(text)

    def _say(self, text: str) -> None:
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    # ---- تفاصيل الكارت --------------------------------------------------------------
    def open_detail(self, key: str) -> None:
        """بنفس فلاتر الرقم المعروض، ومن غير ما تستنى باقي الكروت."""
        if self.dialog is not None or any(edit.bad for edit in self.edits.values()):
            return
        self._sync_cards()
        if key not in self.cards:
            return
        # الفلتر لسه متغيّر من لحظة ← الكروت كلها فاضية وهتتحسب بالجديد
        filters = self.current_filters() if self.timer.isActive() or self.filters is None else self.filters
        self.dialog = dialog = KpiDetailDialog(self.service, self.cards[key], filters, self._filter_names(), self)
        dialog.drop.connect(self._drop_filters)
        dialog.finished.connect(self._detail_closed)
        dialog.open()

    def _filter_names(self) -> dict[str, str]:
        return {name: edit.text() for name, edit in self.edits.items() if edit.currentData() is not None}

    def _drop_filters(self, names: tuple[str, ...]) -> None:
        """زرار الكارت اللي ماينطبقش: يشيل الفلاتر اللي وقّفته من الشاشة نفسها ويعرض رقمه."""
        for name in names:
            self.edits[name].set_party(None)
        self._changed()
        self.dialog.load(self.current_filters(), self._filter_names())

    def _detail_closed(self) -> None:
        dialog, self.dialog = self.dialog, None
        card = self.cards.get(dialog.key)
        dialog.deleteLater()
        if card is not None:
            card.setFocus()

    def closeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        if self.dialog is not None:
            self.dialog.close()
        self.timer.stop()
        self.feed.stop()
        super().closeEvent(event)
