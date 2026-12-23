"""لوحة المؤشرات ← المؤشرات الإجمالية (النموذج 1): الفلاتر وكروت الأرقام.

* الكروت بتتحسب في الخلفية (``KpiFeed``) وبتظهر كارت كارت، وأي تغيير في الفلاتر بيلغي الحساب اللي قبله.
* عدد الأعمدة من عرض الشاشة نفسها (6 · 4 · 3 · 2) من غير سكرول أفقي.
* كل النصوص اللي بتظهر هنا بالعربية الفصحى (طلب المستخدم 2026-12-23) ← الأخطاء بتتعرض في سطر جوه الشاشة بنصها هنا،
  مش بالرسائل المشتركة اللي بالعامية.
"""
from __future__ import annotations

import datetime as dt
import logging

import psycopg
from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import (
    QDateEdit, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from app.security.session import SESSION
from app.services.errors import BusinessError
from app.services.kpi_dashboard_service import CARDS, FILTERS, TRADE, KpiDashboardService, KpiFilters
from app.ui.common.kpi_feed import KpiFeed
from app.ui.common.party_edit import PartyEdit
from app.ui.common.theme import (
    BG_CONTENT, BORDER_CARD, GREEN, TEXT_MUTED, WARNING_BG, WARNING_TEXT, toolbar_button_style,
)
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.daily_summary_screen import BLUE, button, label, money
from app.ui.screens.stock_report_base import NAVY

logger = logging.getLogger(__name__)

LOSS, ORANGE, OFF = "#AD1928", "#B45309", "#64748B"
# بترتيب العرض في النموذج (ترتيب الحساب في الـ service: الأسرع الأول).
LOOK = {"sales": ("🛒", GREEN), "sales_returns": ("↩️", GREEN), "purchases": ("📦", BLUE),
        "purchase_returns": ("↩️", BLUE), "receipts": ("📥", GREEN), "payments": ("📤", BLUE),
        "customers": ("👥", GREEN), "suppliers": ("🚚", BLUE), "expenses": ("💸", ORANGE), "stock": ("🏬", NAVY),
        "profits": ("📋", GREEN)}
COLUMNS = (6, 4, 3, 2, 1)
CARD_WIDTH, GAP, MARGIN = 255, 10, 16
WIDE, NARROW = 1180, 760                        # الفلاتر: سطر واحد · 4 أعمدة · عمودين
UNITS_SHOWN = 4
NO_ENGINEER = 0
VIA_ORDER = "عن طريق أمر التوريد"
VIA_ORDER_TIP = "يُحسب هذا الرقم من المستندات المرتبطة بأوامر التوريد فقط، ولا تدخل فيه المستندات التي بلا أمر."
PLURALS = {"customer_id": "العملاء", "supplier_id": "الموردون", "engineer": "مهندسو المبيعات",
           "project_id": "أوامر التوريد"}


def columns_for(width: int, card: int = CARD_WIDTH) -> int:
    """أكبر عدد أعمدة بيكفّي عرض الكارت (``card`` بيزيد لو فيه رقم أطول من المعتاد ← أعمدة أقل بدل ما يتقصّ)."""
    return next((n for n in COLUMNS if (width - 2 * MARGIN - (n - 1) * GAP) // n >= card), COLUMNS[-1])


def periods(today: dt.date) -> dict[str, tuple[dt.date, dt.date]]:
    """الفترات السريعة — كلها لحد آخر الشهر زي الافتراضي."""
    two, end = KpiDashboardService.default_period(today)
    three, _ = KpiDashboardService.default_period(two)
    return {"الشهر الحالي": (today.replace(day=1), end), "آخر شهرين": (two, end), "آخر 3 أشهر": (three, end),
            "السنة الحالية": (dt.date(today.year, 1, 1), dt.date(today.year, 12, 31)),
            "السنة الماضية": (dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31))}


def error_text(exc: BaseException) -> str:
    if isinstance(exc, BusinessError):
        return str(exc)
    logger.error("لوحة المؤشرات", exc_info=exc)
    if isinstance(exc, psycopg.errors.QueryCanceled):
        return "استغرق الحساب وقتًا أطول من المسموح. اختر فترة أقصر أو أعد المحاولة."
    if isinstance(exc, psycopg.OperationalError):
        return "تعذّر الاتصال بقاعدة البيانات. تحقّق من اتصال الجهاز بالشبكة ثم اضغط «تحديث»."
    return "حدث خطأ غير متوقّع. اضغط «تحديث» لإعادة المحاولة، وإن تكرّر الخطأ فأبلغ مسؤول النظام."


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
        parts = [until, "بمتوسط التكلفة", *units[:UNITS_SHOWN]]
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
                         extras=[(NO_ENGINEER, "بلا مهندس مبيعات")] if engineer else (),
                         label=(lambda r: r["name"]) if engineer else None)
        self.set_party(None)
        self.setAccessibleName(FILTERS[name])

    def choice(self):  # noqa: ANN201 - رقم · اسم المهندس (فاضي = بلا مهندس) · None = الكل
        value = self.currentData()
        if not self._extras or value is None:
            return value
        return "" if value == NO_ENGINEER else self.row()["name"]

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
    def __init__(self, key: str, title: str) -> None:
        super().__init__()
        self.key, self.title = key, title
        self.setObjectName("kpi")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        icon, self.tone = LOOK[key]
        box = QVBoxLayout(self)
        box.setContentsMargins(13, 8, 13, 10)
        box.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(7)
        head.addWidget(label(icon, NAVY, 15))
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
        box.addWidget(self.detail, 1)
        self.show_empty("")

    def _paint(self, number: str, color: str, detail_text: str, tip: str = "", *, off: bool = False,
               via: bool = False) -> None:
        self.off = off
        self.setStyleSheet(f"QFrame#kpi {{background:{'#EBEFF4' if off else 'white'};border:1px solid {BORDER_CARD};"
                           f"border-top:4px solid {'#A9B5C2' if off else self.tone};border-radius:9px;}}")
        self.number.setText(number)
        self.number.setStyleSheet(f"color:{color};font-size:22px;font-weight:800;background:transparent;")
        self.via.setVisible(via)
        self.detail.setText(detail_text)
        self.detail.setToolTip(tip)
        self.setAccessibleName(self.title)
        self.setAccessibleDescription(detail_text)

    def show_empty(self, text: str) -> None:
        """من غير رقم: لسه بيتحسب، أو الحساب مااكتملش."""
        self.pending = True
        self._paint("—", "#A9B5C2", text)

    def show_card(self, card: dict, filters: KpiFilters) -> None:
        self.pending = False
        text, tip = detail(card, filters)
        if not card["applies"]:
            self._paint("—", OFF, text, off=True)
            return
        whole, fraction = f"{card['value']:,.2f}".split(".")
        number = ltr(f"{whole}<span style='font-size:15px'>.{fraction}</span>")
        self._paint(number, LOSS if card["value"] < 0 else self.tone, text, tip, via=card["via_order"])
        self.setAccessibleName(f"{self.title} {card['value']:,.2f}")


def rearrange(grid: QGridLayout, widgets: list[QWidget], columns: int, fixed: tuple[int, ...] = (),
              fill: bool = False) -> None:
    """نفس العناصر على عدد أعمدة تاني. ``fixed`` = أعمدة بعرض محتواها · ``fill`` = الأخير بيكمّل صفّه."""
    for widget in widgets:
        grid.removeWidget(widget)
    for i in range(max(columns, grid.columnCount())):
        grid.setColumnStretch(i, int(i < columns and i not in fixed))
    for i, widget in enumerate(widgets):
        last = fill and i == len(widgets) - 1
        grid.addWidget(widget, i // columns, i % columns, 1, columns - i % columns if last else 1)


class KpiDashboardScreen(QWidget):
    MODULE = "dashboard"
    TARGET = "kpi_dashboard"
    TITLE = "لوحة المؤشرات  •  المؤشرات الإجمالية"

    def __init__(self, service: KpiDashboardService | None = None, parent: QWidget | None = None,
                 today: dt.date | None = None) -> None:
        super().__init__(parent)
        self.service = service or KpiDashboardService()
        self.today = today or dt.date.today()
        self.cards: dict[str, KpiCard] = {}
        self.edits: dict[str, FilterEdit] = {}
        self.filters: KpiFilters | None = None       # فلاتر الأرقام المعروضة أو اللي بتتحسب
        self._keys: set[str] | None = None           # الكروت المسموحة وقت البناء
        self._layout_key = None
        self._ready = False
        self.setWindowTitle(self.TITLE)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumSize(640, 480)
        self.setObjectName("kpiDashboard")
        self.setStyleSheet(f"QWidget#kpiDashboard, QWidget#kpiBody {{background:{BG_CONTENT};}}")
        self.feed = KpiFeed(self.service.db.settings, self)
        self.feed.card.connect(self._show_card)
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
        self.body.addStretch(1)
        self.scroll.setWidget(body)
        self.scroll.viewport().installEventFilter(self)
        root.addWidget(self.scroll, 1)
        QShortcut("F5", self).activated.connect(self.refresh_screen)
        self._sync_cards()
        self.reset()
        self.timer.start(0)                          # أول فتح من غير انتظار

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

    def _filter_panel(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("filters")
        frame.setStyleSheet(f"QFrame#filters {{background:white;border:1px solid {BORDER_CARD};border-radius:9px;}}")
        outer = QVBoxLayout(frame)
        outer.setContentsMargins(14, 10, 14, 11)
        outer.setSpacing(10)
        self.from_edit, self.to_edit = QDateEdit(), QDateEdit()
        self.fields: dict[str, QWidget] = {}
        for title, edit in (("من تاريخ", self.from_edit), ("إلى تاريخ", self.to_edit)):
            edit.setLayoutDirection(Qt.LeftToRight)      # قبل الصيغة: Qt بيعكس اليوم والسنة لو الخانة لسه من اليمين
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setCalendarPopup(True)
            edit.setKeyboardTracking(False)
            edit.setMinimumWidth(142)
            edit.setAccessibleName(title)
            edit.dateChanged.connect(self._changed)
            self.fields[title] = self._field(title, edit)
        for name in FILTERS:
            edit = self.edits[name] = FilterEdit(name, self.service)
            edit.value_changed.connect(self._changed)
            edit.rejected.connect(self._changed)
            edit.failed.connect(self._options_failed)
            self.fields[name] = self._field(FILTERS[name], edit, edit.search_button())
        clear = button("مسح الفلاتر", self.reset, toolbar_button_style("refresh"))
        clear.setToolTip("العودة إلى آخر شهرين وكل الأطراف")
        self.fields["clear"] = self._field(" ", clear)
        self.shown_fields = list(self.fields.values())
        self.filter_grid = QGridLayout()
        self.filter_grid.setHorizontalSpacing(12)
        self.filter_grid.setVerticalSpacing(9)
        outer.addLayout(self.filter_grid)
        chips = QHBoxLayout()
        chips.setSpacing(7)
        self.chips = {}
        for text, period in periods(self.today).items():
            chip = self.chips[text] = button(text, lambda _=False, p=period: self._set_period(*p), CHIP_STYLE)
            chip.setCheckable(True)
            chips.addWidget(chip)
        chips.addStretch(1)
        outer.addLayout(chips)
        self.scope = label("", TEXT_MUTED, 13, False)
        self.scope.setWordWrap(True)
        outer.addWidget(self.scope)
        return frame

    def _sync_cards(self) -> None:
        keys = self.service.allowed() if SESSION.can(self.service.PERM + ".view") else ()
        if set(keys) != self._keys:
            self._keys = set(keys)
            self._build_cards(keys)

    def _build_cards(self, keys: tuple[str, ...]) -> None:
        """الكروت المسموحة بترتيب النموذج، والفلاتر اللي ليها علاقة بيها بس."""
        for card in self.cards.values():
            self.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.cards = {key: KpiCard(key, CARDS[key].title) for key in LOOK if key in keys}
        names = self.service.filter_names() if keys else ()
        self.shown_fields = [f for name, f in self.fields.items() if name not in FILTERS or name in names]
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
        columns = min(columns_for(width, max(CARD_WIDTH, need)), max(1, len(self.cards)))
        shown = self.shown_fields
        across = len(shown) if width >= WIDE else 4 if width >= NARROW else 2
        if self._layout_key == (columns, across, width >= WIDE):
            return
        self._layout_key = columns, across, width >= WIDE
        rearrange(self.grid, list(self.cards.values()), columns, fill=True)
        rearrange(self.filter_grid, shown, across, (0, 1, across - 1) if width >= WIDE else ())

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
                          **{name: edit.choice() for name, edit in self.edits.items()})

    def _changed(self, _value=None) -> None:  # noqa: ANN001
        """أي تغيير: الحساب القديم بيتلغي فوراً والأرقام القديمة بتختفي، والجديد بعد لحظة."""
        if not self._ready:
            return
        self.feed.stop()
        self.timer.stop()
        f = self.current_filters()
        for text, period in periods(self.today).items():
            self.chips[text].setChecked(period == (f.date_from, f.date_to))
        self.scope.setText(f"الحركات بين التاريخين · الأرصدة والمخزون حتى {f.date_to:%d/%m/%Y}" + (
            " · تدخل المستندات المرتبطة بأوامر المهندس المختار فقط" if f.engineer is not None else ""))
        self._waiting()
        bad = [FILTERS[name] for name, edit in self.edits.items() if edit.bad]
        if bad:
            names = " و".join(f"«{name}»" for name in bad)
            self._stop_with(f"القيمة المكتوبة في {names} غير محدّدة. اختر من نافذة البحث أو امسح الخانة.")
            return
        self.timer.start()

    def _options_failed(self, exc: BaseException) -> None:
        self._say(f"تعذّر تحميل قائمة الاختيارات. {error_text(exc)}")

    # ---- الحساب ----------------------------------------------------------------
    def refresh_screen(self) -> None:
        for edit in self.edits.values():
            edit.resolve()                           # كلام مكتوب ولسه مااتختارش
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
        self.feed.start(self.filters)

    def _waiting(self) -> None:
        self._say("")
        for card in self.cards.values():
            card.show_empty("جارٍ الحساب…")
        self.status.setText("جارٍ حساب المؤشرات…")

    def _show_card(self, result: dict) -> None:
        card = self.cards.get(result["key"])
        if card is not None:
            card.show_card(result, self.filters)
            self._arrange()
        done = sum(not c.pending for c in self.cards.values())
        self.status.setText(f"جارٍ حساب المؤشرات… {done} من {len(self.cards)}")

    def _finish(self) -> None:
        self.status.setText(f"المبالغ بالجنيه المصري  •  آخر تحديث {dt.datetime.now():%H:%M:%S}")

    def _fail(self, exc: BaseException) -> None:
        self._stop_with(error_text(exc))

    def _stop_with(self, text: str) -> None:
        for card in self.cards.values():
            if card.pending:
                card.show_empty("لم يُحسب")
        self.status.clear()
        self._say(text)

    def _say(self, text: str) -> None:
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def closeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        self.timer.stop()
        self.feed.stop()
        super().closeEvent(event)
