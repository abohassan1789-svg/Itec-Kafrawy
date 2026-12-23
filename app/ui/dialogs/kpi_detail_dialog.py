"""تفاصيل كارت لوحة المؤشرات: الإجمالي ومصدره، وسطوره بصفحات، وإجمالي كل الصفحات تحت الجدول.

* الحساب في الخلفية بطابور لوحده (``KpiFeed`` ← ``details``) ← مابيستناش الكروت، وقفل النافذة بيوقف الاستعلام.
* الكارت اللي الفلتر مالوش علاقة بيه: السبب، وزرار بيشيل الفلتر ده من الشاشة ويعرض الرقم.
* الرسم الشهري بيتحسب بعد ما السطور تظهر وفي طابور لوحده (``charts``) ← مابيأخّرهاش ولا بيوقف الصفحات. النافذة القصيرة
  بتعرض الجدول أو الرسم بزرار، والمخزون من غير رسم (12 شهر = 20 ث).
* «فتح التقرير الكامل» بيظهر لما التقرير يقدر يعرض نفس الرقم بس، وغير كده بيتكتب السبب.
* النصوص كلها بالعربية الفصحى (طلب المستخدم 2026-12-23).
"""
from __future__ import annotations

import logging
from decimal import Decimal

import psycopg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from app.services.errors import BusinessError
from app.services.kpi_dashboard_service import (
    BALANCES, FILTERS, MONTHLY, PAGE_SIZE, TRADE, WHY_BLOCKED, KpiDashboardService, KpiFilters,
)
from app.ui.common import kpi_report
from app.ui.common.kpi_charts import LOSS, MonthsPanel, quoted
from app.ui.common.kpi_feed import KpiFeed
from app.ui.common.theme import BORDER_CARD, GREEN, TEXT_MUTED, WARNING_BG, WARNING_TEXT, toolbar_button_style
from app.ui.screens import account_statement_screen as opening
from app.ui.screens.account_statement_screen import CHIP_STYLE, ltr
from app.ui.screens.daily_summary_screen import button, label, money
from app.ui.screens.stock_report_base import NAVY, qty

logger = logging.getLogger(__name__)

VIA_ORDER_TIP = "يُحسب هذا الرقم من المستندات المرتبطة بأوامر التوريد فقط، ولا تدخل فيه المستندات التي بلا أمر."
AMOUNTS = [("net", "قبل الضريبة"), ("vat", "ض.ق.م"), ("total", "الإجمالي")]
STATEMENT = [("opening", "رصيد أول المدة"), ("debit", "مدين"), ("credit", "دائن"), ("balance", "الرصيد")]


def _document(party: str) -> list[tuple[str, str]]:
    return [("date", "التاريخ"), ("doc", "المستند"), ("party", party), ("order", "أمر التوريد"), *AMOUNTS]


def _voucher(party: str) -> list[tuple[str, str]]:
    return [("date", "التاريخ"), ("doc", "السند"), ("party", party), ("place", "الخزنة أو البنك"),
            ("order", "أمر التوريد"), ("total", "المبلغ")]


COLUMNS = {
    "sales": _document("العميل"), "sales_returns": _document("العميل"),
    "purchases": _document("المورد"), "purchase_returns": _document("المورد"), "expenses": _document("النوع"),
    "receipts": _voucher("العميل"), "payments": _voucher("المورد"),
    "customers": [("party", "العميل"), *STATEMENT], "suppliers": [("party", "المورد"), *STATEMENT],
    "profits": [("order", "أمر التوريد"), ("party", "العميل"), ("engineer", "المهندس"), ("revenue", "الإيراد"),
                ("cost", "التكلفة"), ("profit", "الربح"), ("margin", "الهامش")],
    "stock": [("item", "الصنف"), ("warehouse", "المخزن"), ("kind", "النوع"), ("unit", "الوحدة"), ("qty", "الكمية"),
              ("cost", "متوسط التكلفة"), ("value", "القيمة")],
}
# الأعمدة اللي كلامها بيتكسر على سطرين لما العرض يضيق، والباقي بعرض محتواه.
WRAPS = {"party": 150, "place": 120, "order": 105, "engineer": 110, "item": 170, "warehouse": 110}
WORDS = {*WRAPS, "date", "doc", "kind", "unit"}
ROWS = {"receipts": "عدد السندات", "payments": "عدد السندات", "expenses": "عدد المصروفات", "customers": "عدد العملاء",
        "suppliers": "عدد الموردين", "profits": "عدد الأوامر", "stock": "عدد السطور"}
_TAXED = "المبالغ شاملة الضريبة."
_BALANCE = "الرصيد من دفتر الأستاذ حتى تاريخ النهاية، والرقم الموجب مستحق {}. تشمل الحركة التحويل بين {}."
NOTES = {
    "sales": _TAXED + " تدخل فيها فواتير البيع وأذون الصرف المؤثرة على الحسابات.",
    "sales_returns": _TAXED, "purchases": _TAXED, "purchase_returns": _TAXED,
    "receipts": "السندات فقط، بلا شيكات العملاء ولا متحصلات البيع النقدي.",
    "payments": "السندات فقط، بلا شيكات الموردين ولا مدفوعات الشراء النقدي.",
    "expenses": _TAXED + " يظهر المصروف الموزّع على عدة أوامر بمبلغه الكامل، كما في التقرير.",
    "customers": _BALANCE.format("على العميل", "العملاء"), "suppliers": _BALANCE.format("للمورد", "الموردين"),
    "profits": "الإيراد والتكلفة قبل الضريبة.",
    "stock": "الكميات بمتوسط التكلفة، ولا تُجمع لاختلاف وحداتها. لا يتضمن رسمًا شهريًا، لأن حساب رصيد المخزون في نهاية "
             "كل شهر يستغرق وقتًا طويلًا.",
}
MONTH_TITLES = {"customers": "أرصدة العملاء في نهاية كل شهر", "suppliers": "أرصدة الموردين في نهاية كل شهر",
                "profits": "ربح أوامر التوريد في كل شهر"}
CHART_HEIGHT, ROOMY = 150, 600                   # أقصر من ``ROOMY``: الجدول أو الرسم، مش الاتنين


def error_text(exc: BaseException) -> str:
    if isinstance(exc, BusinessError):
        return str(exc)
    logger.error("لوحة المؤشرات", exc_info=exc)
    if isinstance(exc, psycopg.errors.QueryCanceled):
        return "استغرق الحساب وقتًا أطول من المسموح. اختر فترة أقصر أو أعد المحاولة."
    if isinstance(exc, psycopg.OperationalError):
        return "تعذّر الاتصال بقاعدة البيانات. تحقّق من اتصال الجهاز بالشبكة ثم اضغط «تحديث»."
    return "حدث خطأ غير متوقّع. اضغط «تحديث» لإعادة المحاولة، وإن تكرّر الخطأ فأبلغ مسؤول النظام."


def cell_text(key: str, value) -> str:  # noqa: ANN001
    if value is None or value == "":
        return "" if key == "place" else "—"
    if key == "date":
        return ltr(f"{value:%d/%m/%Y}")
    if key == "margin":
        return ltr(f"{value:.1%}")
    if key == "qty" or (key == "cost" and value != round(value, 2)):
        return ltr(qty(value))
    return money(value) if isinstance(value, Decimal) else ltr(value) if key == "doc" else str(value)


class DetailTable(QWidget):
    """جدول الصفحة وتحته صف الإجمالي ثابت: نفس الأعمدة بنفس عرضها، وبيتحرك معاه بالعرض."""

    LEAST = WRAPS                                # أقل عرض لأعمدة الكلام

    def __init__(self, columns: list[tuple[str, str]]) -> None:
        super().__init__()
        self.columns = columns
        self.body, self.foot = QTableWidget(0, len(columns)), QTableWidget(1, len(columns))
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        for table in (self.body, self.foot):
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.verticalHeader().hide()
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
            table.horizontalHeader().setMinimumSectionSize(40)
            table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
            table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)       # نفس العرض المتاح في الاتنين
            box.addWidget(table, int(table is self.body))
        self.body.setHorizontalHeaderLabels([title for _key, title in columns])
        self.body.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        self.body.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.body.setAlternatingRowColors(True)
        self.body.setTabKeyNavigation(False)
        self.foot.horizontalHeader().hide()
        self.foot.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.foot.setSelectionMode(QAbstractItemView.NoSelection)
        self.foot.setFocusPolicy(Qt.NoFocus)
        self.foot.setFixedHeight(38)
        self.foot.verticalHeader().setDefaultSectionSize(36)
        self.foot.setStyleSheet("QScrollBar:vertical {background:transparent;} QScrollBar::handle:vertical, "
                                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {background:transparent;"
                                "border:none;}")
        self.body.horizontalScrollBar().valueChanged.connect(self.foot.horizontalScrollBar().setValue)
        self._natural: list[int] = []

    def show_page(self, rows: list[dict], totals: dict) -> None:
        self.body.setUpdatesEnabled(False)
        self.body.clearContents()
        self.body.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, (key, _title) in enumerate(self.columns):
                item = self._item(key, row.get(key))
                if key == "order" and row.get("order_name"):
                    item.setToolTip(f"{row['order']} — {row['order_name']}")
                self.body.setItem(r, c, item)
        for c, (key, _title) in enumerate(self.columns):
            item = self._item(key, totals.get(key))
            if c == 0:
                item.setText("الإجمالي")
            elif key not in totals:
                item.setText("—" if key == "qty" else "")
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            item.setBackground(QColor("#E7F7EC"))
            if item.foreground().color() != QColor(LOSS):
                item.setForeground(QColor(GREEN))
            self.foot.setItem(0, c, item)
        self._natural = [self._width(c) for c in range(len(self.columns))]
        self.fit()
        self.body.scrollToTop()
        self.body.setUpdatesEnabled(True)

    @staticmethod
    def _item(key: str, value) -> QTableWidgetItem:  # noqa: ANN001
        item = QTableWidgetItem(cell_text(key, value))
        item.setTextAlignment(Qt.AlignVCenter | Qt.AlignAbsolute | Qt.AlignRight if key in WRAPS or key not in WORDS
                              else Qt.AlignCenter)
        item.setToolTip(item.text())
        if isinstance(value, Decimal) and value < 0:
            item.setForeground(QColor(LOSS))
        return item

    def _width(self, column: int) -> int:
        """أطول كلام في العمود (العنوان والسطور والإجمالي)."""
        metrics, header = self.body.fontMetrics(), self.body.horizontalHeader()
        header.ensurePolished()
        bold = self.foot.item(0, column)
        cells = [self.body.item(r, column).text() for r in range(self.body.rowCount())]
        widest = max((metrics.horizontalAdvance(text) for text in set(cells)), default=0)
        foot = self.foot.fontMetrics().horizontalAdvance(bold.text()) * 1.12          # خط عريض
        return int(max(widest, foot, 0)) + 22 if widest or foot else header.sectionSizeHint(column)

    def fit(self) -> None:
        """العرض الزيادة على أعمدة الكلام، ولو ضاق كلامها بيتكسر على سطور، وبعد كده بس سكرول بالعرض."""
        if not self._natural:
            return
        header = self.body.horizontalHeader()
        widths = [max(width, header.sectionSizeHint(c)) for c, width in enumerate(self._natural)]
        room = self.body.viewport().width()
        wraps = [c for c, (key, _title) in enumerate(self.columns) if key in WRAPS]
        spare = room - sum(widths)
        if spare >= 0:
            words = sum(widths[c] for c in wraps)
            for c in wraps:
                widths[c] += spare * widths[c] // words
            widths[wraps[0]] += room - sum(widths)
        else:
            give = {c: max(0, widths[c] - self.LEAST[self.columns[c][0]]) for c in wraps}
            need, can = -spare, sum(give.values())
            for c, most in give.items():
                widths[c] -= most if need >= can else -(-need * most // can)
        for table in (self.body, self.foot):
            for c, width in enumerate(widths):
                table.setColumnWidth(c, width)
        self.body.resizeRowsToContents()

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        self.fit()


class KpiDetailDialog(QDialog):
    drop = Signal(tuple)                         # الفلاتر اللي المستخدم عايز يشيلها عشان الرقم يظهر

    def __init__(self, service: KpiDashboardService, card, filters: KpiFilters, names: dict[str, str],  # noqa: ANN001
                 parent: QWidget) -> None:
        super().__init__(parent)
        self.service, self.key, self.title, self.tone = service, card.key, card.title, card.tone
        self.data: dict | None = None
        self.page = self._asked = 1
        self.setWindowTitle(f"تفاصيل {card.title}")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumSize(560, 400)
        self.resize(max(560, min(1240, parent.width() * 94 // 100)), max(400, min(820, parent.height() * 92 // 100)))
        self.feed = KpiFeed(service, self, pool="details")
        self.feed.result.connect(lambda result: setattr(self, "_result", result))
        self.feed.done.connect(lambda: self._show(self._result))
        self.feed.failed.connect(self._fail)
        self.months = KpiFeed(service, self, pool="charts")
        self.months.result.connect(lambda result: self.chart.show_result(result, self.filters))
        self.months.failed.connect(lambda exc: self.chart.say(f"تعذّر حساب الرسم. {error_text(exc)}"))
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(9)
        root.addLayout(self._header(card.icon))
        self.source = self._note(TEXT_MUTED)
        self.no_report = self._note("#475569")
        self.notice = self._note(WARNING_TEXT, f"background:{WARNING_BG};border:1px solid #FED7AA;border-radius:7px;"
                                               "padding:7px 12px;")
        self.empty = self._note(TEXT_MUTED)
        self.empty.setAlignment(Qt.AlignCenter)
        for note in (self.source, self.no_report, self.notice):
            root.addWidget(note)
        self.chart = MonthsPanel(MONTH_TITLES.get(self.key, f"{self.title} في كل شهر"), {self.key: self.tone},
                                 CHART_HEIGHT, framed=False)
        root.addWidget(self.chart)
        self.table = DetailTable(COLUMNS[self.key])
        root.addWidget(self.table, 1)
        root.addWidget(self.empty, 1)
        self.drop_button = button("", self._drop, toolbar_button_style("primary"))
        self.drop_line = QWidget()
        line = QVBoxLayout(self.drop_line)
        line.setContentsMargins(0, 6, 0, 0)
        line.addWidget(self.drop_button, 0, Qt.AlignHCenter)
        line.addStretch(1)
        root.addWidget(self.drop_line, 1)
        root.addWidget(self._pager())
        QShortcut(QKeySequence("F5"), self).activated.connect(self.refresh)
        for each in self.findChildren(QPushButton):
            each.setAutoDefault(False)
        self.load(filters, names, card.value)

    # ---- البناء ----------------------------------------------------------------
    def _header(self, icon: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.heading = label(f"{icon} {self.title}", NAVY, 18)
        self.heading.setWordWrap(True)
        self.number = label("", self.tone, 22)
        self.number.setTextFormat(Qt.RichText)
        self.number.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
        titles.addWidget(self.heading)
        titles.addWidget(self.number)
        row.addLayout(titles, 1)
        self.report_button = button("فتح التقرير الكامل", self.open_report, toolbar_button_style("primary"))
        self.refresh_button = button("تحديث", self.refresh, toolbar_button_style("refresh"))
        self.refresh_button.setToolTip("إعادة حساب التفاصيل (F5)")
        self.close_button = button("إغلاق", self.close, toolbar_button_style("exit"))
        for each in (self.report_button, self.refresh_button, self.close_button):
            row.addWidget(each, 0, Qt.AlignTop)
        return row

    @staticmethod
    def _note(color: str, style: str = "") -> QLabel:
        note = label("", color, 13, False)
        note.setWordWrap(True)
        note.setStyleSheet(note.styleSheet() + style)
        return note

    def _pager(self) -> QFrame:
        self.pager = QFrame()
        row = QHBoxLayout(self.pager)
        row.setContentsMargins(0, 0, 0, 0)
        self.counts = label("", TEXT_MUTED, 13)
        self.counts.setWordWrap(True)
        row.addWidget(self.counts, 1)
        self.chart_button = button("الرسم الشهري", self._place, CHIP_STYLE)
        self.chart_button.setCheckable(True)
        self.chart_button.setToolTip("عرض الرسم الشهري مكان الجدول")
        row.addWidget(self.chart_button)
        self.previous = button("السابق", lambda: self.go(self.page - 1), CHIP_STYLE)
        self.next = button("التالي", lambda: self.go(self.page + 1), CHIP_STYLE)
        self.page_label = label("", TEXT_MUTED, 13)
        for each in (self.previous, self.page_label, self.next):
            row.addWidget(each)
        return self.pager

    # ---- التحميل ----------------------------------------------------------------
    @property
    def pages(self) -> int:
        return max(1, -(-self.data["count"] // PAGE_SIZE)) if self.data else 1

    def load(self, filters: KpiFilters, names: dict[str, str], shown=None) -> None:  # noqa: ANN001
        """``names`` = أسماء الاختيارات زي ما هي في الخانات · ``shown`` = الرقم اللي على الكارت دلوقتي."""
        self.filters, self.shown = filters, shown
        self.blocked = self.service.blocked(self.key, filters)
        source = kpi_report.report_title(self.key)
        period = (f"حتى {filters.date_to:%d/%m/%Y}" if self.key == "stock" else
                  f"من {filters.date_from:%d/%m/%Y} إلى {filters.date_to:%d/%m/%Y}")
        chosen = [f"{FILTERS[name]}: {names[name]}" for name in filters.active if name in names]
        note = NOTES[self.key] + (" " + VIA_ORDER_TIP if filters.engineer is not None and self.key != "profits" else "")
        self.source.setText(" · ".join([f"المصدر: {source}", period, *chosen]) + ("" if self.blocked else f"\n{note}"))
        if self.blocked:
            self._show_blocked()
        else:
            self.refresh()

    def refresh(self) -> None:
        if self.blocked:
            return
        self.data, self.page = None, 1
        self.months.stop()
        self.chart.wait()
        self._ask(1, lambda service, key=self.key, f=self.filters: [service.detail(key, f)])

    def go(self, page: int) -> None:
        if self.data is None or self.feed.running or not 1 <= page <= self.pages:
            return
        if self.data["rows"] is not None:                    # السطور كلها معانا ← من غير القاعدة
            self._asked = page
            try:
                self._show(self.service.detail_page(self.data, page))
            except BusinessError as exc:
                self._fail(exc)
            return
        self._ask(page, lambda service, data=self.data: [service.detail_page(data, page)])

    def _ask(self, page: int, job) -> None:  # noqa: ANN001
        self._asked = page
        self.feed.start(job)
        self._refresh_state("جارٍ تحميل التفاصيل…" if self.data is None else "")

    def _show(self, result) -> None:  # noqa: ANN001
        if self.data is None:
            self.data, rows = result, result["first"]
            if self.key in MONTHLY:
                self.months.start(lambda service, key=self.key, f=self.filters, known=result["months"]:
                                  [service.monthly(key, f, known)])
        else:
            rows = result
        self.page = self._asked
        self.table.show_page(rows, self.data["totals"])
        moved = self.shown is not None and self.shown != self.data["value"]
        self._refresh_state("" if self.data["count"] else "لا توجد بيانات بالفلاتر المختارة.", (
            f"سُجّلت حركة جديدة بعد حساب اللوحة، وكان الرقم {money(self.shown)}. اضغط «تحديث» في اللوحة لإعادة حسابها."
            if moved else ""))

    def _fail(self, exc: BaseException) -> None:
        self._refresh_state("", error_text(exc))

    # ---- العرض -------------------------------------------------------------------
    def _refresh_state(self, empty: str, notice: str = "") -> None:
        data, busy = self.data, self.feed.running
        value = data["value"] if data else None
        self.number.setText("—" if value is None else money(value))
        self.number.setVisible(not self.blocked)
        color = "#A9B5C2" if value is None else LOSS if value < 0 else self.tone
        self.number.setStyleSheet(f"color:{color};font-size:22px;font-weight:800;background:transparent;")
        self._place()
        self._put(self.empty, empty)
        self._put(self.notice, notice)
        self.drop_line.setVisible(bool(self.blocked))
        self.refresh_button.setVisible(not self.blocked)
        gaps = self.service.report_gaps(self.key, self.filters)
        self.report_button.setVisible(not gaps and bool(data and data["count"]))
        self._put(self.no_report, f"لا يتضمن «{kpi_report.report_title(self.key)}» فلتر {quoted(gaps)}، "
                                  "لذلك تُعرض التفاصيل هنا فقط." if gaps and not self.blocked else "")
        self.pager.setVisible(bool(data and data["count"]))
        if data:
            name = ROWS.get(self.key, "عدد المستندات")
            self.counts.setText("جارٍ تحميل الصفحة…" if busy else f"{name}: {data['count']:,} · الإجمالي لكل الصفحات")
            self.page_label.setText(f"صفحة {self.page:,} من {self.pages:,}")
        self.previous.setEnabled(not busy and self.page > 1)
        self.next.setEnabled(not busy and self.page < self.pages)

    def _place(self) -> None:
        """الجدول والرسم مع بعض لو الطول يكفّي، وإلا واحد منهم على حسب الزرار."""
        table, chart = bool(self.data and self.data["count"]), bool(self.data) and self.key in MONTHLY
        choose = table and chart and self.height() < ROOMY
        alone = choose and self.chart_button.isChecked()     # الرسم مكان الجدول ← من غير تنقّل بين صفحاته
        self.chart_button.setVisible(choose)
        self.chart.setVisible(chart and (alone or not choose))
        self.table.setVisible(table and not alone)
        for each in (self.previous, self.page_label, self.next):
            each.setVisible(not alone)

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        if hasattr(self, "pager"):                           # أول مقاس بييجي قبل بناء العناصر
            self._place()

    @staticmethod
    def _put(note: QLabel, text: str) -> None:
        note.setText(text)
        note.setVisible(bool(text))

    def _show_blocked(self) -> None:
        self.feed.stop()
        self.months.stop()
        self.data = None
        why = " ".join(WHY_BLOCKED[self.key][name] for name in self.blocked)
        self._refresh_state("", f"لا ينطبق {quoted(self.blocked)} على هذا المؤشر. {why}")
        word = "فلتر" if len(self.blocked) == 1 else "الفلاتر"
        self.drop_button.setText(f"إزالة {word} {quoted(self.blocked)} وعرض الرقم")
        self.drop_button.setFocus()

    def _drop(self) -> None:
        self.drop.emit(self.blocked)

    def open_report(self) -> None:
        try:
            kpi_report.open_report(self.key, self.filters, opening._main_window_opener)
        except Exception as exc:  # noqa: BLE001 - بيتعرض هنا بالفصحى
            self._put(self.notice, error_text(exc))

    def done(self, result: int) -> None:
        self.months.stop()
        self.feed.stop()                                     # Esc و«إغلاق» وعلامة القفل كلهم بيعدّوا من هنا
        super().done(result)
