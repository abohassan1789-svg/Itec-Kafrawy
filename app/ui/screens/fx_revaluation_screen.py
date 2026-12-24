"""شاشة «💱 إعادة تقييم العملات الأجنبية» — النموذج 9 «لوحة مختصرة (الرقم الكبير + زرار واحد)» من
mockups/phase10b/05_fx_revaluation.html (اختيار المستخدم 2026-12-10).

```
💱 إعادة تقييم العملات الأجنبية                                   [مسودة REV-…] تاريخ التقييم · القيد العكسي
الشهر [نوفمبر 2026 ▾][➕ جديد][💾 حفظ مسودة][✔ ترحيل][🔄 إعادة حساب][🗑 مسح المسودة][↩ إلغاء الترحيل][⇩ تصدير][⇥ خروج]
┌ أرباح غير محققة ┐ ┌ خسائر غير محققة ┐ ┌ ■ صافي مكسب / خسارة ┐ ┌ الأرصدة الأجنبية ┐
┌ 💲 أسعار الإقفال ──────────────────────────────────────┐ ┌──────────────────────────────┐
│ العملة │ سعر آخر تقييم قبله │ سعر الإقفال [✎] │ التغيّر │ ملاحظة │ │ [👁 التفاصيل (الأرصدة والقيد)] │
│                                                        │ │ [✔ ترحيل التقييم + العكسي]     │
└────────────────────────────────────────────────────────┘ │ ✔ جاهز / ✖ السبب              │
                                                            └──────────────────────────────┘
«👁 التفاصيل» = نافذة منبثقة فيها تبويبات: 💱 الأرصدة · 📒 القيد · 🔁 العكسي.
```
* **أي آخر شهر** — الشهر مرة واحدة ومش قبل آخر مترحّل · «💾 حفظ مسودة» = الحساب + الرقم REV (ولو المسودة موجودة:
  بيحفظ سعر الإقفال اللي اتعدّل) · «✔ ترحيل» = قيد التقييم آخر الشهر + القيد العكسي أول اللي بعده · سند جديد أو سعر
  اتغيّر بعد الحفظ ← «🔄 إعادة حساب» · «↩ إلغاء الترحيل» لآخر شهر بس (بيلغي القيدين) · من غير ☑.
* **سعر الإقفال** من «أسعار الصرف» ويتعدّل هنا (في المستند بس) — أقدم من آخر الشهر ← ⚠ · مفيش ← لازم يتكتب.
* الصلاحيات: عرض · إضافة + حفظ (المسودة) · حفظ (السعر / إعادة الحساب) · حذف (المسودة) · ترحيل · إلغاء الترحيل · تصدير.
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
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.depreciation_service import month_name
from app.services.errors import BusinessError, ConcurrentEditError
from app.services.fx_revaluation_service import KIND_LABELS, FxRevaluationService, parse_rate, rate_text
from app.ui.common import messages
from app.ui.common.base_screen import MODE_NAMES, BaseScreen, export_rows_to_excel
from app.ui.screens.purchase_invoices_screen import QSS as _PURCHASE_QSS
from app.ui.screens.purchase_invoices_screen import GREEN, button_qss, money

QSS = _PURCHASE_QSS.replace("QWidget#purchaseInvoiceScreen", "QWidget#fxRevaluationScreen") + (
    "QTabWidget::pane { border:1px solid #E5E7EB; border-radius:0 8px 8px 8px; background:#FFFFFF; top:-1px; }"
    "QTabBar::tab { background:#EEF2F6; color:#475569; font-weight:800; font-size:12px; padding:7px 18px; "
    "border:1px solid #E5E7EB; border-bottom:none; border-top-left-radius:8px; border-top-right-radius:8px; "
    "margin-left:3px; }"
    f"QTabBar::tab:selected {{ background:#FFFFFF; color:{GREEN}; }}"
    "QFrame#heroCard { background:#FFFFFF; border:1px solid #E5E7EB; border-radius:12px; }"
    "QFrame#heroNet { background:#E8F5EC; border:1px solid #BFE6CF; border-radius:12px; }"
    "QFrame#heroNetLoss { background:#FEE2E2; border:1px solid #FECACA; border-radius:12px; }"
    "QLabel#heroCaption { color:#64748B; font-size:12px; font-weight:800; }"
    "QLabel#rateWarn { color:#B45309; font-size:11px; font-weight:800; }")
OK, BAD, WARN, MUTED, INFO = "#087443", "#B91C1C", "#92400E", "#64748B", "#1D4ED8"
UP, DOWN = "#087443", "#B91C1C"
ZERO = Decimal("0")
RATE_HEADERS = ["العملة", "سعر آخر تقييم قبله", "سعر الإقفال", "التغيّر", "ملاحظة"]
BAL_HEADERS = ["النوع", "الكود", "الاسم", "الحساب", "العملة", "الرصيد بالعملة", "الدفتري بالجنيه", "متوسط السعر",
               "سعر الإقفال", "بعد التقييم", "الفرق (مكسب + / خسارة −)"]
ENTRY_HEADERS = ["الحساب", "الاسم", "العميل / المورد", "البيان", "مدين", "دائن"]
BADGES = {"posted": ("مرحّل ✔", "#E7F6EE", OK), "draft": ("مسودة", "#FEF3C7", WARN),
          "new": ("جديد — لسه مااتحفظش", "#EFF6FF", INFO), "blocked": ("مش متاح دلوقتي", "#F1F5F9", MUTED)}


def _d(value: Any) -> str:
    return f"{value:%d/%m/%Y}" if isinstance(value, (dt.date, dt.datetime)) else str(value or "")


def _item(text: str, *, number: bool = False, color: str | None = None, bold: bool = False,
          right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    align = Qt.AlignLeft | Qt.AlignAbsolute if number else (Qt.AlignRight if right else Qt.AlignCenter)
    item.setTextAlignment(align | Qt.AlignVCenter)
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    if color:
        item.setForeground(QColor(color))
    if bold:
        font = item.font()
        font.setBold(True)
        item.setFont(font)
    return item


def _table(headers: list[str], stretch: int) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(30)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return table


def signed(value: Any) -> str:
    v = Decimal(value or 0)
    return ("+" if v >= 0 else "−") + money(abs(v))


def balance_text(row: dict[str, Any]) -> str:
    fc = Decimal(row["balance_fc"])
    return f"{money(abs(fc))} {'مدين' if fc > 0 else 'دائن'}"


def avg_rate(row: dict[str, Any]) -> str:
    fc = Decimal(row["balance_fc"])
    return rate_text(Decimal(row["book_amount"]) / fc) if fc else ""


class FxDetailsDialog(QDialog):
    """«👁 التفاصيل»: تبويبات الأرصدة · القيد · العكسي (قراية بس)."""

    def __init__(self, state: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        period = state["period"]
        self.setWindowTitle(f"💱 تفاصيل تقييم {month_name(period)}")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setStyleSheet(QSS)
        self.resize(1180, 560)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        rows = state.get("rows") or []
        # الأرصدة
        page = QWidget()
        lay = QVBoxLayout(page)
        self.balance_table = _table(BAL_HEADERS, stretch=2)
        self.balance_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            diff = r.get("diff")
            cells = [_item(KIND_LABELS.get(r["kind"], r["kind"])), _item(r["ref_code"] or "", bold=True),
                     _item(r["ref_name"] or "", right=True), _item(r["account_code"]), _item(r["currency_code"]),
                     _item(balance_text(r), number=True), _item(money(abs(Decimal(r["book_amount"]))), number=True),
                     _item(avg_rate(r), number=True),
                     _item(rate_text(r["rate"]) if r.get("rate") is not None else "—", number=True),
                     _item(money(abs(Decimal(r["new_amount"]))) if r.get("new_amount") is not None else "—",
                           number=True),
                     _item(signed(diff) if diff is not None else "—", number=True, bold=True,
                           color=(UP if Decimal(diff) >= 0 else DOWN) if diff is not None else MUTED)]
            for c, cell in enumerate(cells):
                self.balance_table.setItem(i, c, cell)
        lay.addWidget(self.balance_table, 1)
        lay.addWidget(self._footer(f"{len(rows)} رصيد أجنبي · أرباح {money(state['gain'])} · خسائر "
                                   f"{money(state['loss'])}", f"الصافي {signed(state['net'])}"))
        self.tabs.addTab(page, f"💱 الأرصدة ({len(rows)})")
        # القيد والعكسي
        run = state.get("run")
        no = run["doc_no"] if run else "(بيتصرف مع «حفظ مسودة»)"
        self.entry_table = self._entry_page(
            state.get("entry") or [], f"رقم المستند: {no} · التاريخ: {_d(state['entry_date'])} · البيان: إعادة تقييم "
                                      f"الأرصدة بالعملات الأجنبية عن {month_name(period)}", "📒 القيد", state)
        self.reverse_table = self._entry_page(
            state.get("reverse") or [], f"القيد العكسي (أوتوماتيك) · التاريخ: {_d(state['reverse_date'])} · البيان: "
                                        f"عكس إعادة تقييم {month_name(period)}", "🔁 العكسي", state)
        layout.addWidget(self.tabs, 1)
        close = QPushButton("إغلاق")
        close.setStyleSheet(button_qss("gray"))
        close.setFixedHeight(32)
        close.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)

    @staticmethod
    def _footer(left: str, right: str) -> QFrame:
        footer = QFrame()
        footer.setObjectName("tableFooter")
        frow = QHBoxLayout(footer)
        frow.setContentsMargins(12, 6, 12, 6)
        a, b = QLabel(left), QLabel(right)
        b.setObjectName("sumValue")
        frow.addWidget(a)
        frow.addStretch(1)
        frow.addWidget(b)
        return footer

    def _entry_page(self, lines: list[dict[str, Any]], info: str, title: str, state: dict[str, Any]) -> QTableWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        label = QLabel(info + ("" if lines else "\nمفيش فروق — مفيش قيد." if not state.get("entry_error")
                               else f"\n✖ {state['entry_error']}"))
        label.setObjectName("infoLabel")
        label.setWordWrap(True)
        lay.addWidget(label)
        table = _table(ENTRY_HEADERS, stretch=3)
        table.setRowCount(len(lines))
        debit = credit = ZERO
        for i, ln in enumerate(lines):
            d, c = Decimal(ln["debit"] or 0), Decimal(ln["credit"] or 0)
            debit, credit = debit + d, credit + c
            cells = [_item(ln["account_code"], bold=True), _item(ln["account_name"], right=True),
                     _item(ln.get("party_name") or "—", right=True), _item(ln.get("description") or "", right=True),
                     _item(money(d) if d else "", number=True), _item(money(c) if c else "", number=True)]
            for col, cell in enumerate(cells):
                table.setItem(i, col, cell)
        lay.addWidget(table, 1)
        balanced = "متوازن ✔" if debit == credit else "مش متوازن ✖"
        lay.addWidget(self._footer(f"الإجمالي — {balanced} (الرصيد بالعملة مابيتغيّرش — الجنيه بس)",
                                   f"{money(debit)} = {money(credit)}"))
        self.tabs.addTab(page, title)
        return table


class FxRevaluationScreen(BaseScreen):
    MODULE = "acc"
    TARGET = "fx_revaluation"
    TITLE = "إعادة تقييم العملات الأجنبية"
    ICON = "💱"
    COLUMNS = [("ref_code", "الكود"), ("ref_name", "الاسم"), ("diff", "الفرق")]

    def __init__(self, service: FxRevaluationService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or FxRevaluationService()
        self.state: dict[str, Any] | None = None
        self.rate_edits: dict[str, str] = {}
        self.rate_inputs: dict[str, QLineEdit] = {}
        self.details: FxDetailsDialog | None = None
        self._loading = False
        super().__init__(parent)
        self.reload(select_next=True)

    # ---- البناء ------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setObjectName("fxRevaluationScreen")
        self.setStyleSheet(QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 8)
        root.setSpacing(8)
        root.addWidget(self._build_title())
        root.addWidget(self._build_toolbar())
        self.message_label = QLabel("")
        self.message_label.setWordWrap(True)
        self.message_label.hide()
        root.addWidget(self.message_label)
        root.addLayout(self._build_hero())
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._build_rates(), 1)               # RTL: أول عنصر = يمين
        row.addWidget(self._build_action())
        root.addLayout(row, 1)
        hidden = self._build_list_box()                   # الـ Base محتاجها — مابتبانش
        hidden.setParent(self)
        hidden.hide()

    def _card(self, title: str, name: str = "card") -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName(name)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(6)
        if title:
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
        sub = QLabel("فروق عملة غير محققة آخر الشهر — بتتعكس لوحدها أول الشهر اللي بعده (السندات والرصيد بالعملة "
                     "مابيتغيّروش)")
        sub.setObjectName("subtitleLabel")
        left.addWidget(sub)
        row.addLayout(left, 1)
        meta = QVBoxLayout()
        meta.setSpacing(2)
        self.status_badge = QLabel("")
        self.status_badge.setAlignment(Qt.AlignCenter)
        self.dates_label = QLabel("")
        self.dates_label.setObjectName("metaLabel")
        meta.addWidget(self.status_badge, 0, Qt.AlignLeft | Qt.AlignAbsolute)
        meta.addWidget(self.dates_label)
        row.addLayout(meta)
        return box

    def _tb(self, text: str, kind: str, slot, tip: str = "", height: int = 34) -> QPushButton:
        button = QPushButton(text)
        button.setFixedHeight(height)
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
        caption = QLabel("الشهر")
        caption.setObjectName("fieldLabel")
        layout.addWidget(caption)
        self.month_combo = QComboBox()
        self.month_combo.setMinimumWidth(190)
        self.month_combo.setToolTip("✔ اتقيّم ومترحّل · 📝 مسودة · ⏳ المقترح (آخر شهر خلص ولسه مااتقيّمش)")
        self.month_combo.currentIndexChanged.connect(self._on_month)
        layout.addWidget(self.month_combo)
        layout.addSpacing(6)
        self.new_doc_button = self._tb("➕ جديد", "white", self.new_doc,
                                       "الشهر المقترح: آخر شهر خلص ولسه مااتقيّمش — والأسعار من «أسعار الصرف»")
        self.draft_button = self._tb("💾 حفظ مسودة", "green", self.save_draft,
                                     "البرنامج بيحسب التقييم ويحفظه مسودة برقم (ولو المسودة موجودة: بيحفظ السعر اللي اتعدّل)")
        self.post_button = self._tb("✔ ترحيل", "green", self.post_run,
                                    "قيد التقييم آخر الشهر + القيد العكسي أول الشهر اللي بعده")
        self.recalc_button = self._tb("🔄 إعادة حساب", "white", self.recalculate,
                                      "يحسب المسودة من جديد (سند جديد بعملة · سعر اتغيّر في «أسعار الصرف»)")
        self.delete_draft_button = self._tb("🗑 مسح المسودة", "red", self.delete_run,
                                            "المسودة بتتمسح ورقمها بيرجع للمسودة الجاية")
        self.unpost_button = self._tb("↩ إلغاء الترحيل", "white", self.unpost_run,
                                      "آخر شهر بس — القيدين بيتمسحوا والشهر بيرجع مسودة")
        self.unpost_button.setStyleSheet(
            "QPushButton { background:#C2410C; color:#FFFFFF; border:1px solid #C2410C; border-radius:8px; "
            "padding:3px 9px; font-size:12px; font-weight:800; } QPushButton:hover { background:#9A3412; }"
            "QPushButton:disabled { background:#EAECEF; color:#AEB6C0; border-color:#EAECEF; }")
        self.export_button = self._tb("⇩ تصدير إكسل", "blue", self.export_excel, "الأرصدة والفرق لإكسل")
        self.exit_button = self._tb("⇥ خروج", "gray", self.close)
        for button, visible in ((self.new_doc_button, True), (self.draft_button, self.has_action("create")
                                                               or self.has_action("save")),
                                (self.post_button, self.has_action("post")),
                                (self.recalc_button, self.has_action("save")),
                                (self.delete_draft_button, self.has_action("delete")),
                                (self.unpost_button, self.has_action("unpost")),
                                (self.export_button, self.has_action("export")), (self.exit_button, True)):
            layout.addWidget(button)
            button.setVisible(visible)
        layout.addStretch(1)
        # أزرار الـ Base اللي الشاشة دي مابتستعملهاش — مخفية.
        (self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button,
         self.refresh_button) = (QPushButton() for _ in range(6))
        for button in (self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button,
                       self.refresh_button):
            button.setParent(bar)
            button.hide()
        self.mode_badge = QLabel(MODE_NAMES["view"])
        self.mode_badge.setParent(bar)
        self.mode_badge.hide()
        return bar

    def _hero_card(self, caption: str, name: str = "heroCard") -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName(name)
        card.setMinimumHeight(84)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(2)
        cap = QLabel(caption)
        cap.setObjectName("heroCaption")
        value = QLabel("")
        value.setStyleSheet("font-size:22px; font-weight:900;")
        lay.addWidget(cap)
        lay.addWidget(value)
        return card, cap, value

    def _build_hero(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        gain, _c, self.gain_value = self._hero_card("أرباح غير محققة (4304)")
        loss, _c, self.loss_value = self._hero_card("خسائر غير محققة (5404)")
        self.net_card, self.net_caption, self.net_value = self._hero_card("صافي مكسب", "heroNet")
        count, _c, self.count_value = self._hero_card("الأرصدة الأجنبية")
        self.gain_value.setStyleSheet(f"font-size:22px; font-weight:900; color:{UP};")
        self.loss_value.setStyleSheet(f"font-size:22px; font-weight:900; color:{DOWN};")
        for card in (gain, loss, self.net_card, count):
            row.addWidget(card, 1)
        return row

    def _build_rates(self) -> QFrame:
        card, layout = self._card("💲 أسعار الإقفال")
        self.rates_info = QLabel("")
        self.rates_info.setObjectName("infoLabel")
        self.rates_info.setWordWrap(True)
        layout.addWidget(self.rates_info)
        self.rate_table = _table(RATE_HEADERS, stretch=4)
        self.rate_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.rate_table.verticalHeader().setDefaultSectionSize(36)
        layout.addWidget(self.rate_table, 1)
        return card

    def _build_action(self) -> QFrame:
        card, layout = self._card("")
        card.setFixedWidth(340)
        layout.setSpacing(10)
        layout.addStretch(1)
        self.details_button = self._tb("👁 التفاصيل (الأرصدة والقيد)", "blue", self.open_details,
                                       "نافذة فيها الأرصدة بالتفصيل والقيد والقيد العكسي", height=38)
        self.big_post_button = self._tb("✔ ترحيل التقييم + العكسي", "green", self.post_run,
                                        "قيد التقييم آخر الشهر + القيد العكسي أول الشهر اللي بعده", height=46)
        font = self.big_post_button.font()
        font.setPixelSize(14)
        self.big_post_button.setFont(font)
        self.big_post_button.setVisible(self.has_action("post"))
        layout.addWidget(self.details_button)
        layout.addWidget(self.big_post_button)
        self.ready_label = QLabel("")
        self.ready_label.setWordWrap(True)
        self.ready_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.ready_label)
        layout.addStretch(1)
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
        self.month_combo.setFocus()
        self.month_combo.showPopup()

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        self._update_buttons()

    # ---- القراية -----------------------------------------------------------
    @property
    def period(self) -> dt.date | None:
        return self.month_combo.currentData() if hasattr(self, "month_combo") else None

    @property
    def run(self) -> dict[str, Any] | None:
        return (self.state or {}).get("run")

    def reload(self, select_next: bool = False, period: dt.date | None = None) -> None:
        """الشهور من جديد (✔ / 📝 / ⏳) + حالة الشهر المختار."""
        if not hasattr(self, "month_combo"):
            return
        keep = period or (None if select_next else self.period)
        try:
            months = self.service.months()
            runs = {r["period"]: r for r in self.service.runs()}
            nxt = self.service.next_period()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
            return
        if nxt not in months:
            months = sorted({*months, nxt})
        self._loading = True
        self.month_combo.clear()
        for m in months:
            r = runs.get(m)
            mark = (" ✔" if r["status"] == "posted" else " 📝 مسودة") if r else (" ⏳" if m == nxt else "")
            self.month_combo.addItem(f"{month_name(m)}{mark}", m)
        target = keep if keep in months else nxt
        self.month_combo.setCurrentIndex(self.month_index(target) if target in months else 0)
        self._loading = False
        self._load_state()

    def month_index(self, period: dt.date) -> int:
        """رقم الشهر في القايمة (``findData`` مابيقارنش التواريخ) — ``-1`` لو مش موجود."""
        return next((i for i in range(self.month_combo.count()) if self.month_combo.itemData(i) == period), -1)

    def select_month(self, period: dt.date) -> None:
        i = self.month_index(period)
        if i >= 0:
            self.month_combo.setCurrentIndex(i)

    def _on_month(self) -> None:
        if not self._loading:
            self.rate_edits = {}
            self._load_state()

    def _load_state(self) -> None:
        period = self.period
        if period is None:
            self.state = None
        else:
            try:
                self.state = self.service.month_state(period, self.rate_edits or None)
            except BusinessError as exc:                       # سعر مكتوب غلط ← نرجع للمحفوظ
                messages.show_error(self, "سعر الإقفال", exc)
                self.rate_edits = {}
                self.state = self.service.month_state(period)
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر حساب التقييم", exc)
                self.state = None
        self._fill()

    # ---- العرض --------------------------------------------------------------
    def _fill(self) -> None:
        s = self.state or {}
        run = s.get("run")
        period = s.get("period")
        status = "posted" if run and run["status"] == "posted" else "draft" if run else (
            "new" if s.get("allowed_new") else "blocked")
        text, bg, fg = BADGES[status]
        if run:
            text = f"{text} {run['doc_no']}"
        self.status_badge.setText(text)
        self.status_badge.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:9px; padding:2px 12px; "
                                        "font-size:12px; font-weight:800;")
        self.dates_label.setText(f"تاريخ التقييم: {_d(s.get('entry_date'))} · القيد العكسي: "
                                 f"{_d(s.get('reverse_date'))}" if s else "")
        # الأرقام الكبيرة
        net = Decimal(s.get("net") or 0)
        self.gain_value.setText(money(s.get("gain") or 0) if s else "—")
        self.loss_value.setText(money(s.get("loss") or 0) if s else "—")
        self.net_caption.setText("صافي مكسب" if net >= 0 else "صافي خسارة")
        self.net_card.setObjectName("heroNet" if net >= 0 else "heroNetLoss")
        self.net_card.style().unpolish(self.net_card)               # يطبّق اللون الجديد (أخضر / أحمر)
        self.net_card.style().polish(self.net_card)
        self.net_value.setStyleSheet(f"font-size:22px; font-weight:900; color:{UP if net >= 0 else DOWN};")
        self.net_value.setText(money(abs(net)) if s else "—")
        self.count_value.setText(str(s.get("count") or 0) if s else "—")
        self._fill_rates(s)
        # الرسالة
        message = s.get("message") or ""
        if message:
            if s.get("stale"):
                style, mark = "color:#B91C1C; background:#FEE2E2; border:1px solid #FECACA;", "✖ "
            elif s.get("dirty"):
                style, mark = "color:#92400E; background:#FEF3C7; border:1px solid #FDE68A;", "⚠ "
            else:
                style, mark = "color:#1D4ED8; background:#EFF6FF; border:1px solid #BFDBFE;", "ℹ "
            self.message_label.setText(mark + message)
            self.message_label.setStyleSheet(style + "border-radius:8px; padding:6px 12px; font-weight:800;")
            self.message_label.show()
        else:
            self.message_label.hide()
        if self.details is not None and self.details.isVisible() and period is not None:
            self.open_details()                                   # التفاصيل المفتوحة تتحدّث
        self._update_buttons()

    def _fill_rates(self, s: dict[str, Any]) -> None:
        rates = s.get("rates") or []
        run = s.get("run")
        editable = (run is None and bool(s.get("allowed_new")) and self.can("create") and self.can("save")) or (
            run is not None and run["status"] == "draft" and self.can("save"))
        prev = next((r["prev_period"] for r in rates if r.get("prev_period")), None)
        eom = _d(s.get("entry_date"))
        self.rate_table.setHorizontalHeaderLabels(
            ["العملة", f"سعر آخر تقييم قبله ({month_name(prev)})" if prev else "سعر آخر تقييم قبله",
             f"سعر الإقفال {eom}", "التغيّر", "ملاحظة"])
        self.rate_inputs = {}
        self.rate_table.setRowCount(len(rates))
        missing = set(s.get("missing") or [])
        for i, r in enumerate(rates):
            code = r["currency_code"]
            self.rate_table.setItem(i, 0, _item(f"{code} — {r['currency_name']}", bold=True, right=True))
            self.rate_table.setItem(i, 1, _item(rate_text(r["prev_rate"]) if r.get("prev_rate") else "—",
                                                number=True, color=MUTED))
            value = rate_text(r["rate"]) if r.get("rate") is not None else ""
            if editable:
                edit = QLineEdit(value)
                edit.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
                edit.setPlaceholderText("اكتب السعر")
                bad = code in missing
                edit.setStyleSheet("font-weight:800;" + ("border:1px solid #DC2626; background:#FEF2F2;" if bad else
                                                         "border:1px solid #F59E0B;" if r.get("is_manual") else ""))
                edit.editingFinished.connect(lambda c=code, e=edit: self._rate_changed(c, e))
                self.rate_inputs[code] = edit
                self.rate_table.setItem(i, 2, _item(""))
                self.rate_table.setCellWidget(i, 2, edit)
            else:
                self.rate_table.removeCellWidget(i, 2)
                self.rate_table.setItem(i, 2, _item(value or "—", number=True, bold=True))
            ch = r.get("change")
            self.rate_table.setItem(i, 3, _item(f"{'▲' if ch >= 0 else '▼'} {abs(ch):.2f}%" if ch is not None else "—",
                                                color=(UP if ch >= 0 else DOWN) if ch is not None else MUTED))
            if code in missing:
                note, color = f"✖ مفيش سعر يوم {eom} ولا قبله في «أسعار الصرف» — اكتبه", BAD
            elif r.get("is_manual"):
                auto = rate_text(r["auto_rate"]) if r.get("auto_rate") is not None else "مفيش"
                note, color = f"✎ اتعدّل في المستند (أسعار الصرف: {auto})", WARN
            elif r.get("old"):
                note, color = f"⚠ مفيش سعر يوم {eom} — اتاخد سعر {_d(r['auto_rate_date'])}", WARN
            else:
                note, color = f"من «أسعار الصرف» ({_d(r.get('auto_rate_date'))})", MUTED
            self.rate_table.setItem(i, 4, _item(note, right=True, color=color))
        if not rates:
            self.rates_info.setText(f"مفيش أرصدة بعملة أجنبية لحد {eom} — مفيش حاجة تتقيّم." if s else "")
        elif editable:
            self.rates_info.setText("السعر جاي من «العملات وأسعار الصرف» (آخر سعر يوم آخر الشهر أو قبله) — "
                                    "لو عدّلته هنا التعديل بيتحفظ في المستند بس.")
        else:
            self.rates_info.setText("أسعار المستند (قراية بس).")

    def _rate_changed(self, code: str, edit: QLineEdit) -> None:
        text = edit.text().strip()
        current = next((r for r in (self.state or {}).get("rates") or [] if r["currency_code"] == code), None)
        old = rate_text(current["rate"]) if current and current.get("rate") is not None else ""
        if text == old or (not text and not old):
            return
        try:
            parse_rate(text, code)
        except BusinessError as exc:
            messages.show_error(self, "سعر الإقفال", exc)
            edit.setText(old)
            return
        self.rate_edits[code] = text
        self._load_state()

    def _ready(self) -> tuple[str, str]:
        s = self.state
        if not s:
            return "", MUTED
        run = s.get("run")
        block = s.get("post_block") or ""
        if run is None:
            if not s.get("allowed_new"):
                return "✖ " + (s.get("blocked") or "الشهر ده مش متاح."), BAD
            if not (self.can("create") and self.can("save")):
                return "✖ مالكش صلاحية «إضافة / حفظ» على شاشة إعادة التقييم.", BAD
            if not s.get("rows"):
                return f"✖ مفيش أرصدة بعملة أجنبية لحد {_d(s['entry_date'])}.", BAD
            if s.get("missing"):
                return f"✖ مفيش سعر لـ {'، '.join(s['missing'])} — اكتبه في «سعر الإقفال».", BAD
            if s.get("entry_error"):
                return f"✖ {s['entry_error']}", BAD
            return ("✔ جاهز — «💾 حفظ مسودة» وبعدين «✔ ترحيل»" + (f"\nℹ {block}" if block else ".")), OK
        if run["status"] == "draft":
            if s.get("dirty"):
                return "⚠ السعر اتعدّل — «💾 حفظ مسودة» الأول وبعدين الترحيل.", WARN
            if s.get("stale"):
                return "✖ الأرقام اتغيّرت — «🔄 إعادة حساب».", BAD
            if block:
                return f"✖ {block}", BAD
            if s.get("entry_error"):
                return f"✖ {s['entry_error']}", BAD
            if not self.can("post"):
                return "ℹ المسودة محفوظة — الترحيل محتاج صلاحية «ترحيل».", INFO
            total = Decimal(run["total_gain"]) + Decimal(run["total_loss"])
            return (f"✔ جاهز للترحيل — قيد {_d(run['entry_date'])} + عكسي {_d(run['reverse_date'])}"
                    if total else "✔ جاهز — مفيش فروق (هيترحّل من غير قيود)."), OK
        return f"✔ مترحّل — {run['doc_no']}", OK

    def _update_buttons(self) -> None:
        if not hasattr(self, "ready_label"):
            return
        text, color = self._ready()
        self.ready_label.setText(text)
        self.ready_label.setStyleSheet(f"color:{color}; font-weight:800; font-size:13px;")
        s = self.state or {}
        run = s.get("run")
        draft = run is not None and run["status"] == "draft"
        posted = run is not None and run["status"] == "posted"
        can_new = (run is None and bool(s.get("allowed_new")) and bool(s.get("rows")) and not s.get("missing")
                   and self.can("create") and self.can("save"))
        self.draft_button.setEnabled(can_new or (draft and bool(s.get("dirty")) and self.can("save")))
        can_post = (draft and not s.get("dirty") and not s.get("stale") and not s.get("post_block")
                    and not s.get("entry_error") and self.can("post"))
        self.post_button.setEnabled(can_post)
        self.big_post_button.setEnabled(can_post)
        self.recalc_button.setEnabled(draft and self.can("save"))
        self.delete_draft_button.setEnabled(draft and self.can("delete"))
        self.unpost_button.setEnabled(posted and s.get("later") is None and self.can("unpost"))
        self.export_button.setEnabled(bool(s.get("rows")) and self.can("export"))
        self.details_button.setEnabled(bool(s))

    # ---- العمليات ------------------------------------------------------------
    def _fail(self, title: str, exc: Exception) -> None:
        messages.show_error(self, "اتعدّل من جهاز تاني" if isinstance(exc, ConcurrentEditError) else title, exc)
        self.reload(period=self.period)

    def new_doc(self) -> None:
        """«➕ جديد»: الشهر المقترح والأسعار من «أسعار الصرف» من جديد."""
        self.rate_edits = {}
        self.reload(select_next=True)

    def open_details(self) -> None:
        if not self.state:
            return
        if self.details is not None:
            self.details.close()
            self.details.deleteLater()
        self.details = FxDetailsDialog(self.state, self)
        self.details.show()

    def save_draft(self) -> None:
        period = self.period
        if period is None:
            return
        run = self.run
        try:
            if run is not None:
                self.service.save_draft(period, self.rate_edits or None, run_id=run["id"],
                                        expected_version=run["row_version"])
                run_id = run["id"]
            else:
                run_id = self.service.save_draft(period, self.rate_edits or None)
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتحفظش", exc)
            return
        self.rate_edits = {}
        self.reload(period=period)
        saved = self.service.get_run(run_id) or {}
        net = Decimal(saved.get("total_gain") or 0) - Decimal(saved.get("total_loss") or 0)
        messages.info(self, "حفظ مسودة", f"✔ اتحفظت مسودة تقييم {month_name(period)} — {saved.get('doc_no', '')} "
                                         f"({saved.get('line_count', 0)} رصيد · الصافي {signed(net)}). راجع ودوس "
                                         "«✔ ترحيل».")

    def recalculate(self) -> None:
        run = self.run
        if not run:
            return
        try:
            self.service.recalculate(run["id"], run["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتحسبش", exc)
            return
        self.rate_edits = {}
        self.reload(period=run["period"])
        messages.info(self, "إعادة حساب", f"🔄 اتحسب تقييم {month_name(run['period'])} تاني بالأرصدة والأسعار "
                                          "الحالية — راجع ودوس «✔ ترحيل».")

    def post_run(self) -> None:
        run = self.run
        if not run:
            return
        gain, loss = Decimal(run["total_gain"]), Decimal(run["total_loss"])
        if not messages.ask_yes_no(self, "ترحيل التقييم",
                                   f"ترحيل تقييم {month_name(run['period'])} ({run['doc_no']})؟\n"
                                   f"{run['line_count']} رصيد — أرباح {money(gain)} · خسائر {money(loss)}\n"
                                   + (f"قيد التقييم بتاريخ {_d(run['entry_date'])} + القيد العكسي بتاريخ "
                                      f"{_d(run['reverse_date'])}" if gain + loss else "من غير قيود (مفيش فروق)")):
            return
        try:
            doc_no = self.service.post(run["id"], run["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااترحّلش", exc)
            return
        self.reload(period=run["period"])
        messages.info(self, "ترحيل التقييم",
                      f"✔ اترحّل تقييم {month_name(run['period'])} — {doc_no}: قيد بتاريخ {_d(run['entry_date'])} "
                      f"(أرباح {money(gain)} · خسائر {money(loss)}) + القيد العكسي بتاريخ {_d(run['reverse_date'])}.")

    def unpost_run(self) -> None:
        run = self.run
        if not run:
            return
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"إلغاء ترحيل تقييم {month_name(run['period'])} ({run['doc_no']})؟\n"
                                   "قيد التقييم والقيد العكسي هيتمسحوا، والشهر يرجع مسودة."):
            return
        try:
            self.service.unpost(run["id"], run["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتلغاش", exc)
            return
        self.reload(period=run["period"])
        messages.info(self, "إلغاء الترحيل", f"✔ اتلغى ترحيل {run['doc_no']} (القيدين) — رجع مسودة.")

    def delete_run(self) -> None:
        run = self.run
        if not run:
            return
        if not messages.ask_yes_no(self, "مسح المسودة",
                                   f"مسح مسودة تقييم {month_name(run['period'])} ({run['doc_no']})؟\n"
                                   "رقمها هيرجع للمسودة الجاية."):
            return
        try:
            self.service.delete_draft(run["id"], run["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتمسحتش", exc)
            return
        self.rate_edits = {}
        self.reload(period=run["period"])

    def export_excel(self) -> None:
        owner = self.export_owner()
        s = self.state or {}
        rows = s.get("rows") or []
        if not self.can("export") or not rows:
            return
        title = f"إعادة تقييم العملات {month_name(s['period'])}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        columns = [("kind", "النوع"), ("ref_code", "الكود"), ("ref_name", "الاسم"), ("account_code", "الحساب"),
                   ("currency_code", "العملة"), ("balance_fc", "الرصيد بالعملة"), ("book_amount", "الدفتري بالجنيه"),
                   ("avg", "متوسط السعر"), ("rate", "سعر الإقفال"), ("new_amount", "بعد التقييم"), ("diff", "الفرق")]

        def fmt(key: str, value: Any, row: dict) -> str:
            if key == "kind":
                return KIND_LABELS.get(value, value)
            if key == "balance_fc":
                return balance_text(row)
            if key == "avg":
                return avg_rate(row)
            if key == "rate":
                return rate_text(value) if value is not None else ""
            if key == "diff":
                return signed(value) if value is not None else ""
            if isinstance(value, Decimal):
                return money(abs(value))
            return str(value or "")

        try:
            export_rows_to_excel(Path(path), title, columns, rows, fmt,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر {len(rows)} رصيد.")
