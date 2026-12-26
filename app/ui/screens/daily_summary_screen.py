"""لوحة المؤشرات ← ملخص اليوم. القراءة عند الفتح والتحديث فقط."""
from decimal import Decimal

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QShortcut
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from app.printing.daily_summary import daily_summary_pdf, sides_text
from app.printing.statement_job import StatementRequest
from app.security.session import SESSION
from app.services.daily_summary_service import DailySummaryPrintService, DailySummaryService, SOURCES, TITLES
from app.services.errors import PermissionDenied
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.theme import BG_CONTENT, BORDER_CARD, GREEN, TEXT_MUTED, WARNING_TEXT, toolbar_button_style
from app.ui.screens.account_statement_screen import CHIP_STYLE, ltr
from app.ui.screens.stock_report_base import NAVY, RED
from app.ui.screens.trade_report_print import ReportPrintMixin
from app.ui.screens.valuation_report_base import fill_table

BLUE = "#19569A"
COLORS = {"treasury": GREEN, "bank": NAVY, "customer": BLUE, "supplier": RED}
ACCOUNT_COLUMNS = [("holder", "الحساب"), ("code", "الكود"), ("opening", "أول اليوم"),
                   ("received", "مدين اليوم"), ("paid", "دائن اليوم"), ("balance", "الرصيد")]
CHEQUE_COLUMNS = [("party_name", "الطرف"), ("direction_name", "النوع"), ("due_date", "الاستحقاق"),
                  ("due_text", "الموعد"), ("amount", "المبلغ")]
PAGE_SIZE = 50


def money(value):
    return ltr(f"{value:,.2f}")


def format_cell(key, value, _row):
    if key == "due_date":
        return value.strftime("%d/%m/%Y")
    if isinstance(value, Decimal):
        return money(value)
    return str(value) if value is not None else ""


def label(text, color=NAVY, size=15, bold=True):
    widget = QLabel()
    widget.setTextFormat(Qt.PlainText)
    widget.setText(text)
    weight = 800 if bold else 600
    widget.setStyleSheet(f"color:{color};font-size:{size}px;font-weight:{weight};background:transparent;")
    return widget


def button(text, slot, style=CHIP_STYLE):
    widget = QPushButton(text)
    widget.setCursor(Qt.PointingHandCursor)
    widget.setStyleSheet(style)
    widget.clicked.connect(slot)
    return widget


def panel():
    frame = QFrame()
    frame.setObjectName("panel")
    frame.setStyleSheet(f"QFrame#panel {{background:white;border:1px solid {BORDER_CARD};border-radius:9px;}}")
    box = QVBoxLayout(frame)
    box.setContentsMargins(1, 1, 1, 1)
    box.setSpacing(0)
    return frame, box


def footer():
    text = label("", "white")
    text.setAlignment(Qt.AlignCenter)
    text.setStyleSheet(f"background:{NAVY};color:white;font-weight:bold;padding:9px;"
                       "border-bottom-left-radius:8px;border-bottom-right-radius:8px;")
    return text


class PagedTable(QWidget):
    """``link`` = العمود الأزرق العريض (الافتراضي الأول) · ``double`` = الفتح بالدبل كليك بدل الضغطة ·
    ``roomy`` = خط أكبر وأعمدة وصفوف أوسع (للنافذة الكبيرة)."""

    def __init__(self, columns, records, open_row, check_access, unit="مستند", link=None, double=False,
                 roomy=False):
        super().__init__()
        self.unit = unit
        self.link = link or columns[0][0]
        self.min_section = 170 if roomy else 64
        self.check_access = check_access
        self.records = records
        self.page = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.table = DataTable(columns, formatter=format_cell)
        self.table.verticalHeader().setDefaultSectionSize(42 if roomy else 36)
        if roomy:
            self.table.setStyleSheet("QTableWidget {font-size:17px;}")
        self.table.setCursor(Qt.PointingHandCursor)
        opening = self.table.cellDoubleClicked if double else self.table.cellClicked
        opening.connect(lambda i, _: open_row(self.table.rows[i]))
        if not double:                                     # الدبل كليك بيطلّع cellActivated كمان ← كان هيفتح مرتين
            self.table.cellActivated.connect(lambda i, _: open_row(self.table.rows[i]))
        layout.addWidget(self.table, 1)
        self.bar = QWidget()
        nav = QHBoxLayout(self.bar)
        nav.setContentsMargins(10, 2, 10, 5)
        self.count = label("", TEXT_MUTED, 14)
        nav.addWidget(self.count, 1)
        self.prev = button("السابق", lambda: self.show_page(self.page-1))
        self.next = button("التالي", lambda: self.show_page(self.page+1))
        nav.addWidget(self.prev)
        nav.addWidget(self.next)
        layout.addWidget(self.bar)
        self.show_page(0)

    def show_page(self, page):
        if not self.check_access():
            return
        pages = max(1, (len(self.records)+PAGE_SIZE-1)//PAGE_SIZE)
        self.page = min(max(page, 0), pages-1)
        start = self.page*PAGE_SIZE
        fill_table(self.table, self.records[start:start+PAGE_SIZE])
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(self.min_section)
        for j, (key, _) in enumerate(self.table.columns):
            header.setSectionResizeMode(j, QHeaderView.Stretch if key == self.link else QHeaderView.ResizeToContents)
            for i, row in enumerate(self.table.rows):
                cell = self.table.item(i, j)
                if key == self.link:
                    cell.setForeground(QColor(BLUE))
                    font = cell.font()
                    font.setUnderline(True)
                    cell.setFont(font)
                elif key == "direction_name":
                    cell.setForeground(QColor(GREEN if row["direction"] == "in" else WARNING_TEXT))
                elif key == "due_text":
                    cell.setForeground(QColor({"overdue": RED, "today": WARNING_TEXT}.get(row["bucket"], BLUE)))
                elif key in ("balance", "amount") and row[key] < 0:
                    cell.setForeground(QColor(RED))
        self.table.scrollToTop()
        self.prev.setEnabled(self.page > 0)
        self.next.setEnabled(self.page+1 < pages)
        self.count.setText(f"صفحة {self.page+1} من {pages}  •  {len(self.records)} {self.unit}")
        self.bar.setVisible(pages > 1)


class DailySummaryScreen(ReportPrintMixin, QWidget):
    MODULE = "dashboard"
    TARGET = "daily_summary"
    TITLE = "لوحة المؤشرات  •  ملخص اليوم"

    def __init__(self, service=None, parent=None):
        super().__init__(parent)
        self.service = service or DailySummaryService()
        self.result = None
        self.direction = "all"
        self.cards = {}
        self.filters = {}
        self.setWindowTitle(self.TITLE)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumSize(1000, 600)
        self.setObjectName("dailySummary")
        self.setStyleSheet(f"QWidget#dailySummary {{background:{BG_CONTENT};}}")
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label(self.TITLE, NAVY, 22))
        self.timestamp = label("", TEXT_MUTED, 14)
        top.addWidget(self.timestamp, 1)
        self.print_button = button("طباعة / PDF", self.preview_report, toolbar_button_style("primary"))
        self.print_button.setToolTip("طباعة كل الصفحات حسب صلاحيات العرض وفلتر الشيكات")
        top.addWidget(self.print_button)
        self.refresh_button = button("تحديث", self.refresh_screen, toolbar_button_style("primary"))
        self.refresh_button.setToolTip("تحديث البيانات من الدفتر (F5)")
        top.addWidget(self.refresh_button)
        top.addWidget(button("مصادر الأرقام", self._about, toolbar_button_style("refresh")))
        top.addWidget(button("خروج", self.close, toolbar_button_style("exit")))
        root.addLayout(top)
        self.shortcut = QShortcut("F5", self)
        self.shortcut.activated.connect(self.refresh_screen)
        self.body = QWidget()
        root.addWidget(self.body, 1)
        self.notice = label("", TEXT_MUTED, 14)
        self.notice.setWordWrap(True)
        root.addWidget(self.notice)
        self.refresh_screen()

    def _about(self):
        messages.info(self, self.TITLE,
                      "أرصدة الخزن والبنوك بالجنيه من القيود المرحّلة حتى اليوم. صافي الحركة = مدين اليوم − دائن اليوم.\n"
                      "رصيد العملاء ورصيد الموردين بالجنيه من القيود المرحّلة حتى اليوم، ويطابقان كشف حساب كل العملاء "
                      "وكشف حساب كل الموردين. الرقم الكبير هو الصافي بعد خصم الأرصدة العكسية، وتحته إجمالي كل اتجاه.\n"
                      "الشيكات المفتوحة المتأخرة وحتى ٣ أيام قادمة غير داخلة في السيولة، "
                      "وتُخصم من رصيد الطرف عند ترحيلها.\n"
                      "يظهر كل جزء حسب صلاحية عرض الكشف أو شاشة الشيكات الخاصة به.")

    def _clear(self):
        self.result = None
        self.print_button.setEnabled(False)
        self.timestamp.clear()
        self.notice.clear()
        self.cards.clear()
        self.filters.clear()
        self.cheques = None
        self.check_total = None
        self.cash_total = None
        old = self.body
        self.body = QWidget()
        self.layout().replaceWidget(old, self.body)
        old.hide()
        old.deleteLater()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow() and self.result:
            self.update_extra_buttons()

    def update_extra_buttons(self):
        self.print_button.setEnabled(bool(self._allowed() and self.result["allowed"]
                                          and SESSION.can(DailySummaryPrintService.PERM + ".export")))

    def _make_print_request(self):
        if not self._allowed():
            raise PermissionDenied()
        service = DailySummaryPrintService
        allowed = self.result["allowed"]
        permissions = tuple(dict.fromkeys((code, key in allowed) for key, code in SOURCES.items()))
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report,
            filters=dict(today=self.result["day"], direction=self.direction if self.filters else "all"),
            columns=(tuple(ACCOUNT_COLUMNS), tuple(CHEQUE_COLUMNS)),
            render=daily_summary_pdf, options={}, scope_permissions=permissions,
        )

    def _allowed(self):
        if self.result is None:
            return False
        try:
            if self.service.allowed() == self.result["allowed"]:
                return True
        except PermissionDenied:
            pass
        self._clear()
        self.notice.setText("صلاحيات العرض اتغيّرت. اضغط تحديث.")
        return False

    def refresh_screen(self):
        self._clear()
        try:
            self.result = self.service.summary()
        except PermissionDenied:
            self.notice.setText("ليس لديك صلاحية عرض لوحة المؤشرات.")
            return
        except Exception as exc:
            self.notice.setText("تعذّر تحميل الأرصدة. اضغط تحديث للمحاولة تاني.")
            messages.show_error(self, "تعذّر تحديث ملخص اليوم", exc)
            return
        r = self.result
        self.timestamp.setText(f"  {r['day']:%d/%m/%Y}   •   آخر تحديث {r['updated']:%H:%M:%S}")
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        if not r["allowed"]:
            layout.addWidget(label("مفيش مؤشرات متاحة بصلاحيات العرض الحالية.", TEXT_MUTED, 17),
                             1, Qt.AlignCenter)
            return
        cards = QHBoxLayout()
        for kind in COLORS:
            if kind in r["totals"]:
                self.cards[kind] = self._card(kind)
                cards.addWidget(self.cards[kind], 1)
        if self.cards:
            layout.addLayout(cards)
        panels = QHBoxLayout()
        panels.setSpacing(12)
        if r["allowed"] & {"treasury", "bank"}:
            panels.addWidget(self._accounts_panel(), 4)
        if r["allowed"] & {"in", "out"}:
            panels.addWidget(self._cheques_panel(), 6)
        if panels.count():
            layout.addLayout(panels, 1)
        else:
            layout.addStretch(1)
        self.notice.setText("المبالغ بالجنيه المصري  •  اضغط على البطاقة أو الحساب أو الشيك للتفاصيل"
                            "  •  الأرقام المعروضة حسب صلاحياتك")
        self.update_extra_buttons()

    def _card(self, kind):
        value = self.result["totals"][kind]
        color = COLORS[kind]
        if kind in ("treasury", "bank"):
            captions = [f"عدد الحسابات {len(self.result['rows'][kind])}"]
        else:
            captions = sides_text(self.result["sides"][kind], money)
        card = button("", lambda: self._details(kind),
                      f"QPushButton {{background:white;border:1px solid {BORDER_CARD};border-radius:9px;"
                      f"border-top:4px solid {color};}} QPushButton:hover {{background:#F0FAF4;}}"
                      f"QPushButton:focus {{border-color:{color};}}")
        card.setAccessibleName(f"{TITLES[kind]} {value:,.2f}")
        card.setMinimumHeight(124 if self.result["sides"] else 104)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        box = QVBoxLayout(card)
        box.setSpacing(2)
        for text in (label(TITLES[kind]), label(money(value), color, 23),
                     *(label(caption, TEXT_MUTED, 13, False) for caption in captions)):
            text.setAttribute(Qt.WA_TransparentForMouseEvents)
            box.addWidget(text, 0, Qt.AlignCenter)
        return card

    def _accounts_panel(self):
        r = self.result
        frame, layout = panel()
        title = "الخزن والبنوك" if {"treasury", "bank"} <= r["allowed"] else (
            "الخزن" if "treasury" in r["allowed"] else "البنوك")
        head = label(title, NAVY, 17)
        head.setContentsMargins(14, 12, 14, 12)
        layout.addWidget(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea, QWidget#accounts {background:white;}")
        host = QWidget()
        host.setObjectName("accounts")
        lines = QVBoxLayout(host)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(0)
        maximum = max((abs(a["balance"]) for a in r["accounts"]), default=0)
        for account in r["accounts"]:
            amount = account["balance"]
            color = RED if amount < 0 else COLORS[account["kind"]]
            line = button("", lambda checked=False, a=account: self._record(a, ACCOUNT_COLUMNS),
                          "QPushButton {border:none;border-top:1px solid #E2E8F0;background:white;}"
                          "QPushButton:hover,QPushButton:focus {background:#F0FAF4;}")
            line.setAccessibleName(f"{account['holder']} {amount:,.2f}")
            line.setToolTip(f"{account['code']}  •  {account['holder']}  •  الرصيد بالجنيه")
            line.setMinimumHeight(66)
            line.setMaximumHeight(88)
            line.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            box = QVBoxLayout(line)
            box.setContentsMargins(14, 7, 14, 9)
            numbers = QHBoxLayout()
            name = label(account["holder"], NAVY, 14)
            name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            value = label(money(amount), color, 16)
            numbers.addWidget(name, 1)
            numbers.addWidget(value)
            box.addLayout(numbers)
            bar = QProgressBar()
            bar.setFixedHeight(7)
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setValue(round(abs(amount)*1000/maximum) if maximum else 0)
            bar.setStyleSheet("QProgressBar {border:0;background:#E9EEF3;border-radius:3px;}"
                              f"QProgressBar::chunk {{background:{color};border-radius:3px;}}")
            box.addWidget(bar)
            for child in (name, value, bar):
                child.setAttribute(Qt.WA_TransparentForMouseEvents)
            lines.addWidget(line)
        if not r["accounts"]:
            lines.addWidget(label("مفيش حسابات متاحة.", TEXT_MUTED), 0, Qt.AlignCenter)
        lines.addStretch()
        scroll.setWidget(host)
        layout.addWidget(scroll, 1)
        movement = label(f"صافي حركة اليوم     {money(r['change'])}", NAVY, 15)
        movement.setAlignment(Qt.AlignCenter)
        movement.setContentsMargins(5, 9, 5, 9)
        layout.addWidget(movement)
        self.cash_total = footer()
        self.cash_total.setText(f"إجمالي {title}     {money(r['liquidity'])}")
        layout.addWidget(self.cash_total)
        return frame

    def _cheques_panel(self):
        frame, layout = panel()
        header = QHBoxLayout()
        header.setContentsMargins(10, 7, 10, 7)
        header.addWidget(label(f"الشيكات المفتوحة حتى {self.result['until']:%d/%m/%Y}", NAVY, 16), 1)
        directions = [k for k in ("in", "out") if k in self.result["allowed"]]
        if len(directions) == 2:
            directions.insert(0, "all")
        if self.direction not in directions:
            self.direction = directions[0]
        for key in directions:
            option = button(TITLES.get(key, "الكل"), lambda checked=False, k=key: self._filter(k))
            option.setCheckable(True)
            header.addWidget(option)
            self.filters[key] = option
        layout.addLayout(header)
        self.cheques = PagedTable(CHEQUE_COLUMNS, [], self._cheque, self._allowed)
        layout.addWidget(self.cheques, 1)
        self.empty = label("مفيش شيكات مفتوحة في الفترة دي.", TEXT_MUTED)
        layout.addWidget(self.empty, 1, Qt.AlignCenter)
        self.check_total = footer()
        layout.addWidget(self.check_total)
        self._filter(self.direction)
        return frame

    def _filter(self, direction):
        if not self._allowed() or direction not in self.filters:
            return
        self.direction = direction
        for key, option in self.filters.items():
            option.setChecked(key == direction)
        rows = [r for r in self.result["cheques"] if direction in ("all", r["direction"])]
        self.cheques.records = rows
        self.cheques.show_page(0)
        self.cheques.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        parts = []
        for k in ("in", "out"):
            if k in self.filters and direction in ("all", k):
                parts.append(f"{TITLES[k]} ({len(self.result['rows'][k])})   {money(self.result['totals'][k])}")
        self.check_total.setText("      |      ".join(parts))

    def _cheque(self, record):
        self._record(record, [("cheque_ref", "المستند"), ("cheque_no", "رقم الشيك"),
                              ("party_name", "الطرف"), ("direction_name", "النوع"),
                              ("bank_label", "البنك"), ("due_date", "الاستحقاق"),
                              ("state", "الحالة"), ("amount", "المبلغ")])

    def _record(self, record, columns):
        if not self._allowed():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("تفاصيل " + (record.get("cheque_ref") or record["code"]))
        dialog.resize(495, 320)
        layout = QVBoxLayout(dialog)
        if record.get("kind") == "bank":
            columns = [("bank_name", "البنك"), *columns]
        for key, title in columns:
            line = QHBoxLayout()
            line.addWidget(label(title, TEXT_MUTED), 1)
            value = label(format_cell(key, record.get(key), record))
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            value.setWordWrap(True)
            line.addWidget(value, 2)
            layout.addLayout(line)
        layout.addWidget(button("إغلاق", dialog.accept), 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def _details(self, kind):
        if not self._allowed() or kind not in self.cards:
            return
        value, rows = self.result["totals"][kind], self.result["rows"][kind]
        sides = self.result["sides"].get(kind)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{TITLES[kind]}  •  {self.result['day']:%d/%m/%Y}")
        dialog.resize(min(self.width(), 1120), min(self.height(), 560))
        layout = QVBoxLayout(dialog)
        if rows:
            listing = PagedTable(ACCOUNT_COLUMNS, rows, lambda r: self._record(r, ACCOUNT_COLUMNS), self._allowed,
                                 "طرف" if sides else "حساب")
            if sides:
                layout.addLayout(self._side_filters(listing, rows, sides))
            layout.addWidget(listing, 1)
        else:
            layout.addWidget(label("لا توجد بيانات للعرض.", TEXT_MUTED), 1, Qt.AlignCenter)
        total = footer()
        total.setText("      |      ".join((*sides_text(sides, money), f"الصافي   {money(value)} ج.م")) if sides
                      else f"{TITLES[kind]}  •  كل الصفحات     {money(value)} ج.م")
        layout.addWidget(total)
        layout.addWidget(button("إغلاق", dialog.accept), 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    @staticmethod
    def _side_filters(listing, rows, sides):
        """الكل · الرصيد الطبيعي · الرصيد العكسي."""
        line = QHBoxLayout()
        chips = []

        def show(chosen, records):
            for chip in chips:
                chip.setChecked(chip is chosen)
            listing.records = records
            listing.show_page(0)

        for title, records in (("الكل", rows),
                               *((s["title"], [r for r in rows if r["balance"]*s["side"] > 0]) for s in sides)):
            chip = button(title, lambda checked=False, i=len(chips), r=records: show(chips[i], r))
            chip.setCheckable(True)
            chip.setChecked(not chips)
            chip.setEnabled(bool(records))
            chips.append(chip)
            line.addWidget(chip)
        line.addStretch(1)
        return line
