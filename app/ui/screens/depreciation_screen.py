"""شاشة «📉 الإهلاك» — النموذج 1 من mockups/phase10b/03_depreciation.html (اختيار المستخدم 2026-12-07):
«شاشة لوحدها: الشهر + جدول الأصول + الإجماليات يمين (زي «فروق التكلفة»)» + مسودة ← ترحيل (رد المستخدم).

```
📉 الإهلاك                                                                         المستخدم · التاريخ
الشهر [نوفمبر 2026 ⏳ ▾] [⟳ تحديث][💾 حفظ مسودة][🔄 إعادة حساب][✔ ترحيل][↩ إلغاء الترحيل][🗑 حذف المسودة][⇩ تصدير][⇥ خروج]
┌ ∑ الإجماليات ─────┐ ┌ [📋 الأصول (n)] [📒 القيد] ─────────────────────────────────────────────────────────────┐
│ الشهر · الحالة ·  │ │ الكود │ الأصل │ الفئة │ الطريقة │ الشهور │ القسط │ المجمع قبل │ إهلاك الشهر │ بعد │ الدفترية │
│ رقم المستند ·      │ │ ⚠ متأخر: الشهور اللي فاتته كلها مع الشهر ده · ⤼ مش داخل: مسودة / موقوف / اتهلك / لسه       │
│ الأصول · مش داخلين │ │                                                                                        │
│ تاريخ القيد ·      │ └ n أصل · مش داخلين m ────────────────────────────────────────── إجمالي الإهلاك ────────┘
│ ■ إجمالي الإهلاك   │
│ آخر شهر اترحّل     │
└───────────────────┘
```
* شهر واحد **بالترتيب** · «💾 حفظ مسودة» = الحساب + الرقم DEP · «✔ ترحيل» = قيد واحد (مدين مصروف الفئة / دائن مجمعها) ·
  الأرقام اتغيّرت من ساعة الحفظ ← «🔄 إعادة حساب» · «↩ إلغاء الترحيل» لآخر شهر بس · من غير ☑.
* الصلاحيات: عرض · إضافة + حفظ (حفظ المسودة) · حفظ (إعادة الحساب) · حذف (المسودة) · ترحيل · إلغاء الترحيل · تصدير.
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
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.security.session import SESSION
from app.services.depreciation_service import DepreciationService, month_name
from app.services.errors import BusinessError, ConcurrentEditError
from app.ui.common import messages
from app.ui.common.base_screen import MODE_NAMES, BaseScreen, export_rows_to_excel
from app.ui.screens.purchase_invoices_screen import QSS as _PURCHASE_QSS
from app.ui.screens.purchase_invoices_screen import GREEN, button_qss, money

QSS = _PURCHASE_QSS.replace("QWidget#purchaseInvoiceScreen", "QWidget#depreciationScreen") + (
    "QTabWidget::pane { border:1px solid #E5E7EB; border-radius:0 8px 8px 8px; background:#FFFFFF; top:-1px; }"
    "QTabBar::tab { background:#EEF2F6; color:#475569; font-weight:800; font-size:12px; padding:7px 18px; "
    "border:1px solid #E5E7EB; border-bottom:none; border-top-left-radius:8px; border-top-right-radius:8px; "
    "margin-left:3px; }"
    f"QTabBar::tab:selected {{ background:#FFFFFF; color:{GREEN}; }}")
OK, BAD, WARN, MUTED, INFO = "#087443", "#B91C1C", "#92400E", "#64748B", "#1D4ED8"
ASSET_HEADERS = ["الكود", "الأصل", "الفئة", "الطريقة", "الشهور", "القسط الشهري", "المجمع قبل", "إهلاك الشهر",
                 "المجمع بعد", "القيمة الدفترية بعد"]
ENTRY_HEADERS = ["الحساب", "الاسم", "مدين", "دائن"]
ZERO = Decimal("0")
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
    table.verticalHeader().setDefaultSectionSize(28)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return table


def months_label(months: list[dt.date]) -> str:
    """«1» · المتأخر: «⚠ 4 من أغسطس» (الشهور اللي فاتته كلها مع الشهر ده)."""
    if len(months) <= 1:
        return "1"
    return f"⚠ {len(months)} من {month_name(months[0]).split()[0]}"


class DepreciationScreen(BaseScreen):
    MODULE = "acc"
    TARGET = "depreciation"
    TITLE = "الإهلاك"
    ICON = "📉"
    COLUMNS = [("code", "الكود"), ("name_ar", "الأصل"), ("amount", "الإهلاك")]

    def __init__(self, service: DepreciationService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or DepreciationService()
        self.state: dict[str, Any] | None = None
        self._loading = False
        super().__init__(parent)
        self.reload(select_next=True)

    # ---- البناء ------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setObjectName("depreciationScreen")
        self.setStyleSheet(QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 8)
        root.setSpacing(6)
        root.addWidget(self._build_title())
        root.addWidget(self._build_toolbar())
        self.message_label = QLabel("")
        self.message_label.setWordWrap(True)
        self.message_label.hide()
        root.addWidget(self.message_label)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._build_side())                 # RTL: أول عنصر = يمين
        row.addWidget(self._build_main(), 1)
        root.addLayout(row, 1)
        hidden = self._build_list_box()                   # الـ Base محتاجها — مابتبانش
        hidden.setParent(self)
        hidden.hide()

    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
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
        sub = QLabel("القيد الشهري للأصول الثابتة — شهر واحد بالترتيب · قيد واحد للشهر: مدين مصروف إهلاك الفئة / "
                     "دائن مجمع إهلاكها")
        sub.setObjectName("subtitleLabel")
        left.addWidget(sub)
        row.addLayout(left, 1)
        user = (SESSION.user or {}).get("full_name") or SESSION.username or ""
        meta = QLabel(f"المستخدم: {user}\nالتاريخ: {dt.date.today():%d-%m-%Y}")
        meta.setObjectName("metaLabel")
        meta.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        row.addWidget(meta)
        return box

    def _tb(self, text: str, kind: str, slot, tip: str = "") -> QPushButton:
        button = QPushButton(text)
        button.setFixedHeight(34)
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
        self.month_combo.setToolTip("✔ مرحّل · 📝 مسودة · ⏳ الشهر الجاي")
        self.month_combo.currentIndexChanged.connect(self._on_month)
        layout.addWidget(self.month_combo)
        layout.addSpacing(6)
        self.refresh_button = self._tb("⟳ تحديث", "blue", lambda: self.reload(), "يقرا الأصول والشهور من القاعدة تاني")
        self.draft_button = self._tb("💾 حفظ مسودة", "green", self.save_draft,
                                     "البرنامج بيحسب إهلاك الشهر ويحفظه مسودة برقم")
        self.recalc_button = self._tb("🔄 إعادة حساب", "white", self.recalculate,
                                      "يحسب المسودة من جديد (أصل اترحّل / اتوقف / اتغيّر من ساعة الحفظ)")
        self.post_button = self._tb("✔ ترحيل", "green", self.post_run, "قيد واحد للشهر بتاريخ آخر يوم فيه")
        self.unpost_button = self._tb("↩ إلغاء الترحيل", "white", self.unpost_run,
                                      "آخر شهر بس — القيد بيتمسح والشهر بيرجع مسودة")
        self.unpost_button.setStyleSheet(
            "QPushButton { background:#C2410C; color:#FFFFFF; border:1px solid #C2410C; border-radius:8px; "
            "padding:3px 9px; font-size:12px; font-weight:800; } QPushButton:hover { background:#9A3412; }"
            "QPushButton:disabled { background:#EAECEF; color:#AEB6C0; border-color:#EAECEF; }")
        self.delete_draft_button = self._tb("🗑 حذف المسودة", "red", self.delete_run,
                                            "المسودة بتتمسح ورقمها بيرجع للمسودة الجاية")
        self.export_button = self._tb("⇩ تصدير", "gray", self.export_excel, "جدول الأصول لإكسل")
        self.exit_button = self._tb("⇥ خروج", "gray", self.close)
        for button, visible in ((self.refresh_button, True), (self.draft_button, self.has_action("create")),
                                (self.recalc_button, self.has_action("save")), (self.post_button, self.has_action("post")),
                                (self.unpost_button, self.has_action("unpost")),
                                (self.delete_draft_button, self.has_action("delete")),
                                (self.export_button, self.has_action("export")), (self.exit_button, True)):
            layout.addWidget(button)
            button.setVisible(visible)
        layout.addStretch(1)
        # أزرار الـ Base اللي الشاشة دي مابتستعملهاش — مخفية.
        self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button = (
            QPushButton() for _ in range(5))
        for button in (self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button):
            button.setParent(bar)
            button.hide()
        self.mode_badge = QLabel(MODE_NAMES["view"])
        self.mode_badge.setParent(bar)
        self.mode_badge.hide()
        return bar

    def _sum_row(self, caption: str) -> tuple[QFrame, QLabel]:
        frame = QFrame()
        frame.setObjectName("summaryRow")
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 4, 10, 4)
        label = QLabel(caption)
        value = QLabel("")
        value.setObjectName("sumValue")
        value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(value)
        return frame, value

    def _build_side(self) -> QFrame:
        card, layout = self._card("∑ الإجماليات")
        card.setFixedWidth(340)
        rows = (("month", "الشهر"), ("status", "الحالة"), ("doc", "رقم المستند"), ("count", "عدد الأصول"),
                ("skipped", "مش داخلين"), ("date", "تاريخ القيد"))
        self.side: dict[str, QLabel] = {}
        for key, caption in rows[:6]:
            frame, self.side[key] = self._sum_row(caption)
            layout.addWidget(frame)
        net = QFrame()
        net.setObjectName("netBox")
        net_row = QHBoxLayout(net)
        net_row.setContentsMargins(12, 8, 12, 8)
        caption = QLabel("إجمالي الإهلاك")
        caption.setObjectName("netLabel")
        self.total_value = QLabel("")
        self.total_value.setObjectName("netValue")
        net_row.addWidget(caption)
        net_row.addStretch(1)
        net_row.addWidget(self.total_value)
        layout.addWidget(net)
        for key, caption in (("last", "آخر شهر اترحّل"), ("by", "اترحّل بواسطة")):
            frame, self.side[key] = self._sum_row(caption)
            self.side[key].setStyleSheet("font-size:12px;")
            layout.addWidget(frame)
            if key == "by":
                self.by_frame = frame
        self.ready_label = QLabel("")
        self.ready_label.setWordWrap(True)
        layout.addWidget(self.ready_label)
        layout.addStretch(1)
        return card

    def _build_main(self) -> QFrame:
        card, layout = self._card("")
        self.tabs = QTabWidget()
        assets = QWidget()
        alay = QVBoxLayout(assets)
        alay.setContentsMargins(8, 8, 8, 8)
        alay.setSpacing(6)
        self.asset_table = _table(ASSET_HEADERS, stretch=1)
        alay.addWidget(self.asset_table, 1)
        footer = QFrame()
        footer.setObjectName("tableFooter")
        frow = QHBoxLayout(footer)
        frow.setContentsMargins(12, 6, 12, 6)
        self.footer_count = QLabel("")
        self.footer_total = QLabel("")
        self.footer_total.setObjectName("sumValue")
        frow.addWidget(self.footer_count)
        frow.addStretch(1)
        frow.addWidget(self.footer_total)
        alay.addWidget(footer)
        self.tabs.addTab(assets, "📋 الأصول")
        entry = QWidget()
        elay = QVBoxLayout(entry)
        elay.setContentsMargins(8, 8, 8, 8)
        elay.setSpacing(6)
        self.entry_info = QLabel("")
        self.entry_info.setObjectName("infoLabel")
        self.entry_info.setWordWrap(True)
        elay.addWidget(self.entry_info)
        self.entry_table = _table(ENTRY_HEADERS, stretch=1)
        elay.addWidget(self.entry_table, 1)
        self.tabs.addTab(entry, "📒 القيد")
        layout.addWidget(self.tabs, 1)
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
        self.month_combo.setCurrentIndex(max(0, months.index(target)) if target in months else 0)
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
            self._load_state()

    def _load_state(self) -> None:
        period = self.period
        if period is None:
            self.state = None
        else:
            try:
                self.state = self.service.month_state(period)
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر حساب الإهلاك", exc)
                self.state = None
        self._fill()

    # ---- العرض --------------------------------------------------------------
    def _fill(self) -> None:
        s = self.state or {}
        rows, skipped = s.get("rows") or [], s.get("skipped") or []
        run = s.get("run")
        period = s.get("period")
        # جدول الأصول
        self.asset_table.clearSpans()
        self.asset_table.setRowCount(len(rows) + len(skipped))
        for i, r in enumerate(rows):
            late = len(r["months"]) > 1
            note = (f"⚠ متأخر: {len(r['months'])} شهور ({month_name(r['months'][0])} ← {month_name(r['months'][-1])})"
                    " — بتتحسب كلها مع الشهر ده (سطر لكل شهر)" if late else "")
            months = _item(months_label(r["months"]), color=WARN if late else None, bold=late)
            name = _item(r["name_ar"], right=True)
            for cell in (months, name):
                cell.setToolTip(note or r["name_ar"])
            cells = [_item(r["code"], bold=True), name, _item(r["category_name"]), _item(r["method"]), months,
                     _item(money(r["monthly"]), number=True), _item(money(r["accum_before"]), number=True),
                     _item(money(r["amount"]), number=True, bold=True, color=OK),
                     _item(money(r["accum_after"]), number=True), _item(money(r["book_after"]), number=True)]
            for c, cell in enumerate(cells):
                self.asset_table.setItem(i, c, cell)
        for j, sk in enumerate(skipped, start=len(rows)):
            a = sk["asset"]
            color = INFO if sk.get("frozen") else MUTED
            cells = [_item(a["code"], color=MUTED), _item(a["name_ar"], right=True, color=MUTED),
                     _item(a.get("category_name") or "", color=MUTED),
                     _item(f"⤼ مش داخل: {sk['reason']}", right=True, color=color)]
            for c, cell in enumerate(cells):
                cell.setBackground(QColor("#F8FAFC"))
                self.asset_table.setItem(j, c, cell)
            self.asset_table.setSpan(j, 3, 1, len(ASSET_HEADERS) - 3)
        total = s.get("total") or ZERO
        self.tabs.setTabText(0, f"📋 الأصول ({len(rows)})")
        self.footer_count.setText(f"{len(rows)} أصل داخل · ⤼ {len(skipped)} مش داخلين" if s else "")
        self.footer_total.setText(f"إجمالي الإهلاك: {money(total)}" if s else "")
        # القيد
        entry = s.get("entry") or []
        self.entry_table.setRowCount(len(entry) + (1 if entry else 0))
        debit = credit = ZERO
        for i, ln in enumerate(entry):
            d, c = Decimal(ln["debit"] or 0), Decimal(ln["credit"] or 0)
            debit, credit = debit + d, credit + c
            cells = [_item(ln["account_code"], bold=True), _item(ln["account_name"], right=True),
                     _item(money(d) if d else "", number=True), _item(money(c) if c else "", number=True)]
            for col, cell in enumerate(cells):
                self.entry_table.setItem(i, col, cell)
        if entry:
            last = len(entry)
            balanced = "متوازن ✔" if debit == credit else "مش متوازن ✖"
            for col, cell in enumerate([_item(""), _item(f"الإجمالي ({balanced})", right=True, bold=True),
                                        _item(money(debit), number=True, bold=True),
                                        _item(money(credit), number=True, bold=True)]):
                cell.setBackground(QColor("#E8F5EC"))
                self.entry_table.setItem(last, col, cell)
        if period is not None:
            no = run["doc_no"] if run else "(بيتصرف مع «حفظ مسودة»)"
            self.entry_info.setText(
                f"رقم القيد: {no} · التاريخ: {_d(s['entry_date'])} · البيان: إهلاك الأصول الثابتة عن "
                f"{month_name(period)} — {s.get('asset_count') or 0} أصل" +
                ("" if entry else "\nمفيش إهلاك في الشهر ده — مفيش قيد."))
        else:
            self.entry_info.setText("")
        # الإجماليات يمين
        status = "posted" if run and run["status"] == "posted" else "draft" if run else (
            "new" if s.get("allowed_new") else "blocked")
        text, bg, fg = BADGES[status]
        self.side["month"].setText(month_name(period) if period else "—")
        self.side["status"].setText(text)
        self.side["status"].setStyleSheet(f"background:{bg}; color:{fg}; border-radius:9px; padding:1px 10px; "
                                          "font-size:12px; font-weight:800;")
        self.side["doc"].setText(run["doc_no"] if run else "—")
        self.side["count"].setText(str(s.get("asset_count") or 0) if s else "—")
        self.side["skipped"].setText(str(len(skipped)) if s else "—")
        self.side["date"].setText(_d(s.get("entry_date")) if s else "—")
        self.total_value.setText(money(total) if s else "—")
        last = s.get("last")
        posted_last = last if last and last["status"] == "posted" else None
        if last and last["status"] == "draft":
            prev = [r for r in self.service.runs() if r["status"] == "posted"] if s else []
            posted_last = prev[-1] if prev else None
        self.side["last"].setText(f"{month_name(posted_last['period'])} — {posted_last['doc_no']}"
                                  if posted_last else "لسه مفيش")
        by = run and run["status"] == "posted"
        self.by_frame.setVisible(bool(by))
        if by:
            when = run["posted_at"].astimezone() if run.get("posted_at") else None
            self.side["by"].setText(f"{run.get('posted_by_name') or ''} — {when:%d/%m/%Y %H:%M}" if when else "")
        message = s.get("message") or ""
        if message:
            stale = run is not None
            self.message_label.setText(("✖ " if stale else "ℹ ") + message)
            self.message_label.setStyleSheet(
                ("color:#B91C1C; background:#FEE2E2; border:1px solid #FECACA;" if stale else
                 "color:#1D4ED8; background:#EFF6FF; border:1px solid #BFDBFE;") +
                "border-radius:8px; padding:6px 12px; font-weight:800;")
            self.message_label.show()
        else:
            self.message_label.hide()
        self._update_buttons()

    def _ready(self) -> tuple[str, str]:
        s = self.state
        if not s:
            return "", MUTED
        run = s.get("run")
        if run is None:
            if not s.get("allowed_new"):
                return "✖ " + (s.get("message") or "الشهر ده مش متاح."), BAD
            if not (self.can("create") and self.can("save")):
                return "✖ مالكش صلاحية «إضافة / حفظ» على شاشة الإهلاك.", BAD
            if not s.get("rows"):
                if s.get("last") is None:
                    return f"✖ مفيش أصول مستحقة إهلاك لحد {month_name(s['period'])}.", BAD
                return "ℹ مفيش إهلاك في الشهر ده — هيتحفظ ويترحّل من غير قيد عشان الترتيب يكمّل.", INFO
            return (f"✔ جاهز — «💾 حفظ مسودة» هيحسب إهلاك {month_name(s['period'])} ويحفظه برقم، وبعدين "
                    "«✔ ترحيل»."), OK
        if run["status"] == "draft":
            if s.get("message"):
                return "✖ دوس «🔄 إعادة حساب» قبل الترحيل.", BAD
            if not self.can("post"):
                return "ℹ المسودة محفوظة — الترحيل محتاج صلاحية «ترحيل».", INFO
            return (f"✔ المسودة جاهزة — «✔ ترحيل» هيعمل القيد بتاريخ {_d(run['entry_date'])}"
                    + (" (من غير قيد — مفيش إهلاك)." if not Decimal(run["total_amount"]) else "."), OK)
        last = s.get("last")
        if last and last["id"] != run["id"]:
            return "ℹ إلغاء الترحيل لآخر شهر بس.", MUTED
        return "✔ مرحّل" + (f" بالقيد {run['doc_no']}." if Decimal(run["total_amount"]) else " (من غير قيد)."), OK

    def _update_buttons(self) -> None:
        if not hasattr(self, "ready_label"):
            return
        text, color = self._ready()
        self.ready_label.setText(text)
        self.ready_label.setStyleSheet(f"color:{color}; font-weight:800;")
        s = self.state or {}
        run = s.get("run")
        draft = run is not None and run["status"] == "draft"
        posted = run is not None and run["status"] == "posted"
        last = s.get("last")
        can_new = (run is None and bool(s.get("allowed_new"))
                   and (bool(s.get("rows")) or s.get("last") is not None))
        self.draft_button.setEnabled(can_new and self.can("create") and self.can("save"))
        self.recalc_button.setEnabled(draft and self.can("save"))
        self.post_button.setEnabled(draft and not s.get("message") and self.can("post"))
        self.delete_draft_button.setEnabled(draft and self.can("delete"))
        self.unpost_button.setEnabled(posted and last is not None and last["id"] == run["id"] and self.can("unpost"))
        self.export_button.setEnabled(bool(s.get("rows")) and self.can("export"))

    # ---- العمليات ------------------------------------------------------------
    def _fail(self, title: str, exc: Exception) -> None:
        messages.show_error(self, "اتعدّل من جهاز تاني" if isinstance(exc, ConcurrentEditError) else title, exc)
        self.reload(period=self.period)

    def save_draft(self) -> None:
        period = self.period
        if period is None:
            return
        try:
            run_id = self.service.save_draft(period)
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتحفظش", exc)
            return
        self.reload(period=period)
        run = self.service.get_run(run_id) or {}
        messages.info(self, "حفظ مسودة", f"✔ اتحفظت مسودة إهلاك {month_name(period)} — {run.get('doc_no', '')} "
                                         f"بـ {money(run.get('total_amount') or 0)} ({run.get('asset_count', 0)} أصل).")

    def recalculate(self) -> None:
        run = self.run
        if not run:
            return
        try:
            self.service.recalculate(run["id"], run["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتحسبش", exc)
            return
        self.reload(period=run["period"])
        messages.info(self, "إعادة حساب", f"✔ اتحسب إهلاك {month_name(run['period'])} من جديد.")

    def post_run(self) -> None:
        run = self.run
        if not run:
            return
        total = Decimal(run["total_amount"])
        if not messages.ask_yes_no(self, "ترحيل الإهلاك",
                                   f"ترحيل إهلاك {month_name(run['period'])} ({run['doc_no']})؟\n"
                                   f"{run['asset_count']} أصل — الإجمالي {money(total)}\n"
                                   + (f"القيد بتاريخ {_d(run['entry_date'])}" if total else "من غير قيد (مفيش إهلاك)")):
            return
        try:
            doc_no = self.service.post(run["id"], run["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااترحّلش", exc)
            return
        self.reload(select_next=False, period=run["period"])
        messages.info(self, "ترحيل الإهلاك", f"✔ اترحّل إهلاك {month_name(run['period'])} — {doc_no} بـ {money(total)}.")

    def unpost_run(self) -> None:
        run = self.run
        if not run:
            return
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"إلغاء ترحيل إهلاك {month_name(run['period'])} ({run['doc_no']})؟\n"
                                   "القيد هيتمسح ومجمع الأصول يرجع زي ما كان، والشهر يرجع مسودة."):
            return
        try:
            self.service.unpost(run["id"], run["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتلغاش", exc)
            return
        self.reload(period=run["period"])
        messages.info(self, "إلغاء الترحيل", f"✔ اتلغى ترحيل إهلاك {month_name(run['period'])} — رجع مسودة.")

    def delete_run(self) -> None:
        run = self.run
        if not run:
            return
        if not messages.ask_yes_no(self, "حذف المسودة",
                                   f"حذف مسودة إهلاك {month_name(run['period'])} ({run['doc_no']})؟\n"
                                   "رقمها هيرجع للمسودة الجاية."):
            return
        try:
            self.service.delete_draft(run["id"], run["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            self._fail("مااتمسحتش", exc)
            return
        self.reload(period=run["period"])

    def export_excel(self) -> None:
        owner = self.export_owner()
        s = self.state or {}
        rows = s.get("rows") or []
        if not self.can("export") or not rows:
            return
        title = f"{self.TITLE} {month_name(s['period'])}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        columns = [("code", "الكود"), ("name_ar", "الأصل"), ("category_name", "الفئة"), ("method", "الطريقة"),
                   ("months", "الشهور"), ("monthly", "القسط الشهري"), ("accum_before", "المجمع قبل"),
                   ("amount", "إهلاك الشهر"), ("accum_after", "المجمع بعد"), ("book_after", "القيمة الدفترية بعد")]

        def fmt(key: str, value: Any, _row: dict) -> str:
            if key == "months":
                return months_label(value)
            if isinstance(value, Decimal):
                return money(value)
            return str(value or "")

        try:
            export_rows_to_excel(Path(path), title, columns, rows, fmt,
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر {len(rows)} أصل.")
