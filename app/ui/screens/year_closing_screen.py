"""شاشة «إقفال السنة» — النموذج 10 من mockups/phase10/01_year_closing.html (اختيار المستخدم 2026-12-02):
«تنبيه في الواجهة الرئيسية + شاشة مختصرة».

```
🔒 إقفال السنة                                                                        المستخدم · التاريخ
[⟳ تحديث][🔒 إقفال السنة][↩ إلغاء الإقفال][📒 القيد][⇥ خروج]
┌ 📅 السنة المالية: [2026 — مفتوحة ▾]🔍 · من · إلى · الحالة · تاريخ القيد · السنة الجديدة ──────────────────────┐
🔒 (لو مقفولة) السنة 2025 مقفولة — قيد الإقفال YC-2025-00001 …
┌ ∑ الإجماليات ──────────┐ ┌ 🔎 قبل الإقفال ───────────────────────────────────────────────────────────────┐
│ الإيرادات (بالصافي)     │ │ ✔ السنة 2026 خلصت …                                                          │
│ المصروفات والتكاليف     │ │ ✖ 2 قيد يومية مسودة …                                    [↗ القيود اليومية]   │
│ ■ صافي ربح 2026         │ │ ⚠ أرصدة بعملة أجنبية …                                                        │
│ المحتجزة 33 قبل الإقفال │ │ ℹ شيكات لسه مفتوحة …                                                          │
│ ■ المحتجزة بعد الإقفال  │ └──────────────────────────────────────────────────────────────────────────────┘
│ تاريخ القيد · ✔ جاهز    │
└─────────────────────────┘
```
* «🔒 إقفال السنة» ← **تأكيد** (صافي الربح · القيد · الإجمالي) **بكلمة سر الإجراء** ← قيد الإقفال + السنة «مقفولة».
* «↩ إلغاء الإقفال» ← نافذة حمرا: **السبب إجباري** + كلمة سر الإجراء ← القيد بيتمسح والسنة بتتفتح.
* «📒 القيد» = سطور قيد الإقفال (معاينة قبل الإقفال · المرحّل بعده).
* البنود اللي بتمنع ليها زرار «↗» بيفتح الشاشة اللي تصلّحها (القيود اليومية · فروق التكلفة · السنة المالية …).
* **جهازين**: الأرقام اللي الشاشة عرضتها بتتبعت مع الإقفال — لو جهاز تاني رحّل بتاريخ السنة ← رسالة «⟳ تحديث».
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.security.session import SESSION
from app.services.errors import BusinessError, ConcurrentEditError
from app.services.year_closing_service import YearClosingService, fd
from app.ui.common import messages
from app.ui.common.base_screen import MODE_NAMES, BaseScreen
from app.ui.dialogs.lookup_dialog import LookupDialog
from app.ui.screens.cost_differences_screen import _item, _table
from app.ui.screens.purchase_invoices_screen import QSS as _PURCHASE_QSS
from app.ui.screens.purchase_invoices_screen import button_qss, money

OK, BAD, WARN, INFO, MUTED = "#087443", "#B91C1C", "#B45309", "#1D4ED8", "#64748B"
QSS = _PURCHASE_QSS.replace("QWidget#purchaseInvoiceScreen", "QWidget#yearClosingScreen") + """
QFrame#lockBanner { background:#FFF7ED; border:1px solid #FED7AA; border-right:5px solid #B45309; border-radius:10px; }
QLabel#lockText { color:#9A3412; font-size:13px; font-weight:800; }
QFrame#checkRow { background:#FFFFFF; border:1px solid #E5E7EB; border-radius:8px; }
QFrame#checkRow[kind="no"] { background:#FEF2F2; border-color:#FECACA; border-right:5px solid #DC2626; }
QFrame#checkRow[kind="ok"] { border-right:5px solid #16A34A; }
QFrame#checkRow[kind="wr"] { background:#FFFBEB; border-color:#FDE68A; border-right:5px solid #F59E0B; }
QFrame#checkRow[kind="in"] { border-right:5px solid #2563EB; }
QLabel#checkText { color:#111827; font-size:13px; font-weight:700; }
QScrollArea#checksScroll { background:transparent; border:none; }
QWidget#checksHost { background:#FFFFFF; }
QFrame#readyBox { border-radius:8px; }
QFrame#dangerBox { background:#FEF2F2; border:1px solid #FECACA; border-radius:10px; }
QLabel#kvKey { color:#475569; font-size:13px; font-weight:700; }
QLabel#kvValue { color:#111827; font-size:14px; font-weight:900; }
"""
ICONS = {"ok": ("✔", OK), "no": ("✖", BAD), "wr": ("⚠", WARN), "in": ("ℹ", INFO)}
FIX_NAMES = {"opening_balances": "الأرصدة الافتتاحية",
             "journal_entries": "القيود اليومية", "cost_differences": "فروق التكلفة",
             "fiscal_years": "السنة المالية والفترات", "default_accounts": "الحسابات الافتراضية",
             "fx_revaluation": "إعادة تقييم العملات"}
ZERO = Decimal("0")


def _ltr(text: Any) -> str:
    return f"⁦{text}⁩"                     # الأرقام اللاتيني مابتتقلبش جوه الجملة العربي


def _arrow(a: str, b: str) -> str:
    """«قبل ← بعد» من اليمين للشمال حتى لو السطر بيبدأ برقم (RLM + عزل الأرقام)."""
    return f"\u200f{_ltr(a)} ← {_ltr(b)}"


class YearClosingScreen(BaseScreen):
    MODULE = "acc"
    TARGET = "year_closing"
    TITLE = "إقفال السنة"
    ICON = "🔒"
    COLUMNS = [("year_code", "السنة"), ("status", "الحالة")]

    def __init__(self, service: YearClosingService | None = None, parent: QWidget | None = None,
                 year_id: int | None = None) -> None:
        self.service = service or YearClosingService()
        self._years: list[dict[str, Any]] = []
        self._review: dict[str, Any] | None = None
        self._wanted_year = year_id
        self._filling = False
        super().__init__(parent)
        self.reload()

    # ---- البناء ------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setObjectName("yearClosingScreen")
        self.setStyleSheet(QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 8)
        root.setSpacing(8)
        root.addWidget(self._build_title())
        root.addWidget(self._build_toolbar())
        root.addWidget(self._build_year_card())
        self.lock_banner = QFrame()
        self.lock_banner.setObjectName("lockBanner")
        banner_row = QHBoxLayout(self.lock_banner)
        banner_row.setContentsMargins(14, 8, 14, 8)
        self.lock_text = QLabel("")
        self.lock_text.setObjectName("lockText")
        self.lock_text.setWordWrap(True)
        banner_row.addWidget(self.lock_text)
        root.addWidget(self.lock_banner)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._build_side())                 # RTL: أول عنصر = يمين
        row.addWidget(self._build_checks_card(), 1)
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
        sub = QLabel("قيد إقفال الإيرادات والمصروفات في «الأرباح المحتجزة» ← الأرصدة تكمّل في السنة الجديدة ← قفل "
                     "السنة")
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
        self.refresh_button = self._tb("⟳ تحديث", "blue", self.reload, "يقرا الأرقام والمراجعة من القاعدة تاني")
        self.close_button = self._tb("🔒 إقفال السنة", "green", self.close_year,
                                     "قيد الإقفال في «الأرباح المحتجزة» + قفل السنة (بتأكيد وكلمة سر الإجراء)")
        self.reopen_button = self._tb("↩ إلغاء الإقفال", "red", self.reopen_year,
                                      "القيد بيتمسح والسنة بتتفتح (بسبب إجباري وكلمة سر الإجراء)")
        self.entry_button = self._tb("📒 القيد", "white", self.show_entry, "سطور قيد الإقفال (معاينة أو المرحّل)")
        self.exit_button = self._tb("⇥ خروج", "gray", self.close)
        for button, visible in ((self.refresh_button, True), (self.close_button, self.has_action("close")),
                                (self.reopen_button, self.has_action("reopen")), (self.entry_button, True),
                                (self.exit_button, True)):
            layout.addWidget(button)
            button.setVisible(visible)
        layout.addStretch(1)
        # أزرار الـ Base اللي الشاشة دي مابتستعملهاش — مخفية.
        (self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button,
         self.export_button) = (QPushButton() for _ in range(6))
        for button in (self.new_button, self.edit_button, self.save_button, self.delete_button, self.cancel_button,
                       self.export_button):
            button.setParent(bar)
            button.hide()
        self.mode_badge = QLabel(MODE_NAMES["view"])
        self.mode_badge.setParent(bar)
        self.mode_badge.hide()
        return bar

    def _field(self, label: str, widget: QWidget, button: QPushButton | None = None) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        lay.addWidget(caption)
        if button is None:
            lay.addWidget(widget)
        else:
            row = QHBoxLayout()
            row.setSpacing(5)
            row.addWidget(widget, 1)
            row.addWidget(button)
            lay.addLayout(row)
        return box

    def _ro(self) -> QLineEdit:
        edit = QLineEdit()
        edit.setReadOnly(True)
        edit.setFocusPolicy(Qt.NoFocus)
        return edit

    def _build_year_card(self) -> QFrame:
        card, layout = self._card("📅 السنة المالية")
        grid = QHBoxLayout()
        grid.setSpacing(18)
        self.year_combo = QComboBox()
        self.year_combo.currentIndexChanged.connect(self._on_year)
        find = QPushButton("🔍")
        find.setObjectName("lookupButton")
        find.setFixedSize(30, 30)
        find.setCursor(Qt.PointingHandCursor)
        find.setToolTip("اختار السنة")
        find.clicked.connect(self.open_lookup)
        self.from_edit, self.to_edit, self.status_edit, self.date_edit, self.next_edit = (
            self._ro() for _ in range(5))
        for label, widget, button, stretch in (("السنة", self.year_combo, find, 3), ("من", self.from_edit, None, 2),
                                               ("إلى", self.to_edit, None, 2), ("الحالة", self.status_edit, None, 2),
                                               ("تاريخ قيد الإقفال", self.date_edit, None, 2),
                                               ("السنة الجديدة", self.next_edit, None, 3)):
            grid.addWidget(self._field(label, widget, button), stretch)
        layout.addLayout(grid)
        return card

    def _sum_row(self, caption: str) -> tuple[QFrame, QLabel, QLabel]:
        frame = QFrame()
        frame.setObjectName("summaryRow")
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 5, 10, 5)
        label = QLabel(caption)
        value = QLabel("")
        value.setObjectName("sumValue")
        value.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(value)
        return frame, label, value

    def _net_box(self, caption: str, object_name: str = "netBox") -> tuple[QFrame, QLabel, QLabel]:
        frame = QFrame()
        frame.setObjectName(object_name)
        row = QHBoxLayout(frame)
        row.setContentsMargins(12, 9, 12, 9)
        label = QLabel(caption)
        label.setObjectName("netLabel")
        value = QLabel("")
        value.setObjectName("netValue")
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(value)
        return frame, label, value

    def _build_side(self) -> QFrame:
        card, layout = self._card("∑ الإجماليات")
        card.setFixedWidth(360)
        f1, _l1, self.revenue_value = self._sum_row("الإيرادات (بالصافي)")
        f2, _l2, self.expense_value = self._sum_row("المصروفات والتكاليف")
        f3, self.net_label, self.net_value = self._net_box("صافي ربح السنة")
        f4, self.before_label, self.before_value = self._sum_row("الأرباح المحتجزة قبل الإقفال")
        f5, self.after_label, self.after_value = self._net_box("المحتجزة بعد الإقفال", "egpBox")
        f6, _l6, self.entry_value = self._sum_row("تاريخ القيد")
        f7, _l7, self.lines_value = self._sum_row("سطور قيد الإقفال")
        for frame in (f1, f2, f3, f4, f5, f6, f7):
            layout.addWidget(frame)
        self.ready_box = QFrame()
        self.ready_box.setObjectName("readyBox")
        ready_row = QHBoxLayout(self.ready_box)
        ready_row.setContentsMargins(10, 8, 10, 8)
        self.ready_label = QLabel("")
        self.ready_label.setWordWrap(True)
        ready_row.addWidget(self.ready_label)
        layout.addWidget(self.ready_box)
        layout.addStretch(1)
        note = QLabel("من غير قيد افتتاحي: الدفتر واحد ومتصل، فأرصدة الميزانية بتكمّل لوحدها في السنة الجديدة — "
                      "والإيرادات والمصروفات بتبدأ من صفر.")
        note.setObjectName("infoLabel")
        note.setWordWrap(True)
        layout.addWidget(note)
        return card

    def _build_checks_card(self) -> QFrame:
        card, layout = self._card("🔎 قبل الإقفال")
        self.checks_title = card.findChild(QLabel)
        scroll = QScrollArea()
        scroll.setObjectName("checksScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("checksHost")
        self.checks_layout = QVBoxLayout(host)
        self.checks_layout.setContentsMargins(0, 0, 0, 0)
        self.checks_layout.setSpacing(6)
        self.checks_layout.addStretch(1)
        scroll.setWidget(host)
        layout.addWidget(scroll, 1)
        legend = QLabel("✖ بيمنع الإقفال · ⚠ تنبيه بس · ℹ للعلم — و«↗» بيفتح الشاشة اللي تصلّح البند")
        legend.setObjectName("infoLabel")
        layout.addWidget(legend)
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

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        self._update_buttons()

    def open_lookup(self) -> None:
        rows = [{"id": int(y["id"]), "year_code": y["year_code"],
                 "span": f"{fd(y['start_date'])} – {fd(y['end_date'])}",
                 "status": "🔒 مقفولة" if y["is_closed"] else "مفتوحة", "closing_no": y["closing_no"] or ""}
                for y in self._years]
        dialog = LookupDialog("السنين المالية", [("year_code", "السنة"), ("span", "المدة"), ("status", "الحالة"),
                                                 ("closing_no", "قيد الإقفال")], rows, self.year_combo.currentData(),
                              self)
        if dialog.exec() and dialog.selected_id is not None:
            index = self.year_combo.findData(int(dialog.selected_id))
            if index >= 0:
                self.year_combo.setCurrentIndex(index)

    # ---- القراية -----------------------------------------------------------
    def reload(self) -> None:
        if not hasattr(self, "year_combo"):
            return
        wanted = self.year_combo.currentData() if self.year_combo.count() else self._wanted_year
        try:
            self._years = self.service.years()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
            self._years = []
        self._filling = True
        self.year_combo.clear()
        for y in self._years:
            self.year_combo.addItem(y["label"], int(y["id"]))
        if wanted is None and self._years:
            wanted = self.service.default_year_id(self._years)
        index = self.year_combo.findData(wanted) if wanted is not None else -1
        self.year_combo.setCurrentIndex(max(index, 0) if self._years else -1)
        self._filling = False
        self._load_review()

    def _on_year(self) -> None:
        if not self._filling:
            self._load_review()

    def current_year_id(self) -> int | None:
        data = self.year_combo.currentData()
        return int(data) if data is not None else None

    def _load_review(self) -> None:
        year_id = self.current_year_id()
        self._review = None
        if year_id is not None:
            try:
                self._review = self.service.review(year_id)
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر تحميل البيانات", exc)
        self._fill()

    def _fill(self) -> None:
        r = self._review
        if r is None:
            for edit in (self.from_edit, self.to_edit, self.status_edit, self.date_edit, self.next_edit):
                edit.clear()
            self.lock_banner.hide()
            self._set_checks([{"kind": "in", "text": "مفيش سنين مالية — ضيفها من «السنة المالية والفترات».",
                               "fix": "fiscal_years"}])
            self._update_buttons()
            return
        y, code = r["year"], r["year"]["year_code"]
        self.from_edit.setText(fd(y["start_date"]))
        self.to_edit.setText(fd(y["end_date"]))
        self.status_edit.setText("🔒 مقفولة" if r["is_closed"] else "● مفتوحة")
        self.date_edit.setText(f"{fd(r['entry_date'])} (آخر يوم)")
        nxt = r["next"]
        self.next_edit.setText(f"{nxt['year_code']} متعرّفة ✔" if nxt else "مش موجودة ✖")
        net = r["net_profit"]
        self.revenue_value.setText(money(r["total_revenue"]))
        self.expense_value.setText(money(r["total_expense"]))
        self.net_label.setText(f"صافي {'ربح' if net >= 0 else 'خسارة'} {code}")
        self.net_value.setText(money(abs(net)))
        self.net_value.setStyleSheet(f"color:{OK if net >= 0 else BAD};")
        retained = r["retained"]
        self.before_label.setText(f"{retained['code'] if retained else '33'} المحتجزة قبل الإقفال")
        self.before_value.setText(money(r["retained_before"]))
        self.after_value.setText(money(r["retained_after"]))
        self.entry_value.setText(fd(r["entry_date"]))
        self.lines_value.setText(str(r["lines_count"]))
        self.checks_title.setText(f"🔎 قبل الإقفال — {code}" if not r["is_closed"] else f"🔎 إقفال {code}")
        if r["is_closed"]:
            c = r["closing"]
            text = (f"🔒 السنة {code} مقفولة — قيد الإقفال {_ltr(c['closing_no'])} بتاريخ {fd(c['entry_date'])} · "
                    f"صافي {'الربح' if net >= 0 else 'الخسارة'} {money(abs(net))} اتقفل في «الأرباح المحتجزة» · مفيش "
                    f"قيد ولا مستند يتسجل أو يتعدّل بتاريخ {code}." if c else
                    f"🔒 السنة {code} مقفولة من غير قيد إقفال.")
            self.lock_text.setText(text)
            self.lock_banner.show()
        else:
            self.lock_banner.hide()
        self._set_checks(r["checks"])
        self._update_buttons()

    def _set_checks(self, checks: list[dict[str, Any]]) -> None:
        while self.checks_layout.count() > 1:
            item = self.checks_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()                  # (deleteLater بيستنى الـ event loop — مايفضلش باين لحد ساعتها)
                item.widget().setParent(None)
                item.widget().deleteLater()
        self.check_rows: list[QFrame] = []
        for i, c in enumerate(checks):
            frame = QFrame()
            frame.setObjectName("checkRow")
            frame.setProperty("kind", c["kind"])
            row = QHBoxLayout(frame)
            row.setContentsMargins(10, 7, 10, 7)
            row.setSpacing(10)
            icon, color = ICONS.get(c["kind"], ("•", MUTED))
            mark = QLabel(icon)
            mark.setFixedWidth(22)
            mark.setAlignment(Qt.AlignCenter)
            mark.setStyleSheet(f"color:{color}; font-size:17px; font-weight:900;")
            text = QLabel(c["text"])
            text.setObjectName("checkText")
            text.setWordWrap(True)
            row.addWidget(mark)
            row.addWidget(text, 1)
            if c.get("fix"):
                go = QPushButton(f"↗ {FIX_NAMES.get(c['fix'], c['fix'])}")
                go.setStyleSheet(button_qss("white"))
                go.setFixedHeight(28)
                go.setCursor(Qt.PointingHandCursor)
                go.clicked.connect(lambda _c=False, key=c["fix"]: self.open_fix(key))
                row.addWidget(go)
            self.checks_layout.insertWidget(i, frame)
            self.check_rows.append(frame)

    def _ready_text(self) -> tuple[str, str]:
        r = self._review
        if r is None:
            return "", MUTED
        if r["is_closed"]:
            return (("↩ «إلغاء الإقفال» متاح (بسبب إجباري وكلمة سر الإجراء)." if r["can_reopen"]
                     else f"ℹ {r['reopen_note']}"), MUTED)
        if r["ready"]:
            return "✔ جاهز — «🔒 إقفال السنة» هيعمل القيد ويقفل السنة (بتأكيد وكلمة سر الإجراء).", OK
        return f"✖ مش جاهز: {len(r['blockers'])} حاجة بتمنع الإقفال (بالأحمر).", BAD

    def _update_buttons(self) -> None:
        if not hasattr(self, "ready_label"):
            return
        text, color = self._ready_text()
        self.ready_label.setText(text)
        self.ready_label.setStyleSheet(f"color:{color}; font-weight:800;")
        bg = {OK: "#E7F6EE", BAD: "#FEF2F2"}.get(color, "#F1F5F9")
        self.ready_box.setStyleSheet(f"QFrame#readyBox {{ background:{bg}; border-radius:8px; }}")
        r = self._review
        self.close_button.setEnabled(bool(r and r["ready"] and self.can("close")))
        self.reopen_button.setEnabled(bool(r and r["can_reopen"] and self.can("reopen")))
        self.entry_button.setEnabled(bool(r and r["lines"]))

    # ---- البنود → الشاشات ---------------------------------------------------
    @staticmethod
    def _main_window() -> QWidget | None:
        for widget in QApplication.topLevelWidgets():
            if hasattr(widget, "open_screen") and hasattr(widget, "refresh_alerts"):
                return widget
        return None

    def open_fix(self, key: str) -> None:
        main = self._main_window()
        if main is not None:
            main.open_screen(key)
            return
        messages.info(self, "إقفال السنة", f"افتح «{FIX_NAMES.get(key, key)}» من القايمة.")

    def _refresh_main_alert(self) -> None:
        main = self._main_window()
        if main is not None:
            main.refresh_alerts()

    # ---- الإقفال وإلغاؤه ----------------------------------------------------------
    def close_year(self) -> None:
        r = self._review
        if r is None or not self.can("close"):
            return
        if not r["ready"]:
            messages.warn(self, "إقفال السنة", "مينفعش تتقفل:\n• " + "\n• ".join(c["text"] for c in r["blockers"]))
            return
        dialog = CloseYearDialog(r, self.service.needs_password("close"), self)
        if not dialog.exec():
            return
        try:
            made = self.service.close_year(int(r["year"]["id"]), r["fingerprint"], dialog.password())
        except BusinessError as exc:
            messages.show_error(self, "مااتقفلتش", exc)
            self.reload()
            return
        self.reload()
        self._refresh_main_alert()
        net = made["net_profit"]
        messages.info(self, "إقفال السنة",
                      f"🔒 السنة {made['year_code']} اتقفلت — قيد الإقفال {made['closing_no']} بتاريخ "
                      f"{fd(made['entry_date'])} ({made['lines_count']} سطر)\n"
                      f"صافي {'الربح' if net >= 0 else 'الخسارة'} {money(abs(net))} في «الأرباح المحتجزة» "
                      f"(بعد الإقفال {money(made['retained_after'])}) · الأرصدة كمّلت في السنة الجديدة.")

    def reopen_year(self) -> None:
        r = self._review
        if r is None or not r["can_reopen"] or not self.can("reopen"):
            return
        dialog = ReopenYearDialog(r, self.service.needs_password("reopen"), self)
        if not dialog.exec():
            return
        try:
            no = self.service.reopen_year(int(r["year"]["id"]), dialog.reason(), dialog.password(),
                                          expected_version=r["closing"]["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            messages.show_error(self, "مااتلغاش", exc)
            self.reload()
            return
        self.reload()
        self._refresh_main_alert()
        messages.info(self, "إلغاء الإقفال", f"↩ إقفال {r['year']['year_code']} اتلغى — قيد {no} اتمسح والسنة رجعت "
                                             f"مفتوحة (السبب: {dialog.reason()}).")

    def show_entry(self) -> None:
        if self._review and self._review["lines"]:
            ClosingEntryDialog(self._review, self).exec()


# ---- النوافذ المنبثقة -----------------------------------------------------------------
def _kv(key: str, value: str) -> QWidget:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(4, 2, 4, 2)
    k = QLabel(key)
    k.setObjectName("kvKey")
    v = QLabel(value)
    v.setObjectName("kvValue")
    v.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
    row.addWidget(k)
    row.addStretch(1)
    row.addWidget(v)
    return box


class _Dialog(QDialog):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("yearClosingScreen")
        self.setStyleSheet(QSS)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowTitle(title)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(16, 12, 16, 12)
        self.root.setSpacing(8)
        head = QLabel(title)
        head.setObjectName("titleLabel")
        self.root.addWidget(head)
        self.password_edit: QLineEdit | None = None

    def _password_row(self, needed: bool, label: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        if needed:
            self.password_edit = QLineEdit()
            self.password_edit.setEchoMode(QLineEdit.Password)
            self.password_edit.setPlaceholderText("••••••")
            box = QVBoxLayout()
            caption = QLabel(f"كلمة سر «{label}»")
            caption.setObjectName("fieldLabel")
            box.addWidget(caption)
            box.addWidget(self.password_edit)
            row.addLayout(box, 1)
        else:
            row.addStretch(1)
        return row

    def password(self) -> str | None:
        return self.password_edit.text() if self.password_edit is not None else None

    def _buttons(self, row: QHBoxLayout, ok_text: str, kind: str) -> None:
        self.ok_button = QPushButton(ok_text)
        self.ok_button.setStyleSheet(button_qss(kind))
        self.ok_button.setFixedHeight(34)
        self.ok_button.setCursor(Qt.PointingHandCursor)
        self.ok_button.clicked.connect(self._accept)
        back = QPushButton("✕ رجوع")
        back.setStyleSheet(button_qss("white"))
        back.setFixedHeight(34)
        back.clicked.connect(self.reject)
        row.addWidget(self.ok_button, 0, Qt.AlignBottom)
        row.addWidget(back, 0, Qt.AlignBottom)
        self.root.addLayout(row)

    def _accept(self) -> None:
        if self.password_edit is not None and not self.password_edit.text():
            messages.warn(self, "كلمة السر", "اكتب كلمة سر الإجراء.")
            return
        self.accept()


class CloseYearDialog(_Dialog):
    """🔒 تأكيد إقفال السنة: صافي الربح · هيتقفل على · القيد · الإجمالي + كلمة سر الإجراء."""

    def __init__(self, r: dict[str, Any], needs_password: bool, parent: QWidget | None = None) -> None:
        code = r["year"]["year_code"]
        super().__init__(f"🔒 تأكيد إقفال السنة {code}", parent)
        self.resize(640, 0)
        net = r["net_profit"]
        debit = sum((l["debit"] for l in r["lines"]), ZERO)
        credit = sum((l["credit"] for l in r["lines"]), ZERO)
        retained = r["retained"] or {}
        for key, value in ((f"صافي {'ربح' if net >= 0 else 'خسارة'} {code}", money(abs(net))),
                           ("هيتقفل على", f"{retained.get('code', '33')} {retained.get('name', 'الأرباح المحتجزة')}"),
                           ("المحتجزة قبل ← بعد", _arrow(money(r["retained_before"]), money(r["retained_after"]))),
                           ("القيد", f"\u200f{_ltr(f'YC-{code}-…')} · {fd(r['entry_date'])} · {r['lines_count']} سطر"),
                           ("الإجمالي", f"\u200f{_ltr(money(debit))} = {_ltr(money(credit))}")):
            self.root.addWidget(_kv(key, value))
        warn = QLabel(f"بعد الإقفال: مفيش قيد ولا مستند يتسجل أو يتعدّل أو يتلغى ترحيله بتاريخ {code} — والرجوع بس بـ "
                      "«↩ إلغاء الإقفال» (صلاحية لوحدها وسبب إجباري).")
        warn.setObjectName("lockText")
        warn.setWordWrap(True)
        frame = QFrame()
        frame.setObjectName("lockBanner")
        fl = QHBoxLayout(frame)
        fl.setContentsMargins(12, 8, 12, 8)
        fl.addWidget(warn)
        self.root.addWidget(frame)
        self._buttons(self._password_row(needs_password, "إقفال السنة"), "🔒 اقفل السنة", "green")


class ReopenYearDialog(_Dialog):
    """↩ إلغاء الإقفال: هيتمسح القيد · السنة هترجع مفتوحة · المحتجزة بعد ← قبل + السبب (إجباري) + كلمة السر."""

    def __init__(self, r: dict[str, Any], needs_password: bool, parent: QWidget | None = None) -> None:
        code = r["year"]["year_code"]
        super().__init__(f"↩ إلغاء إقفال {code}", parent)
        self.resize(640, 0)
        danger = QFrame()
        danger.setObjectName("dangerBox")
        box = QVBoxLayout(danger)
        box.setContentsMargins(10, 8, 10, 8)
        for key, value in (("هيتمسح قيد الإقفال", r["closing"]["closing_no"]), (f"السنة {code}", "هترجع مفتوحة"),
                           ("الأرباح المحتجزة", _arrow(money(r["retained_after"]), money(r["retained_before"])))):
            box.addWidget(_kv(key, value))
        note = QLabel("⚠ بصلاحية «إلغاء الإقفال» لوحدها · وممنوع لو السنة اللي بعدها مقفولة · وبيتسجل في سجل العمليات "
                      "بالسبب.")
        note.setObjectName("infoLabel")
        note.setWordWrap(True)
        box.addWidget(note)
        self.root.addWidget(danger)
        caption = QLabel("السبب (إجباري)")
        caption.setObjectName("fieldLabel")
        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("مثلاً: فاتورة شراء ديسمبر اتنست")
        self.root.addWidget(caption)
        self.root.addWidget(self.reason_edit)
        self._buttons(self._password_row(needs_password, "إلغاء الإقفال"), "↩ إلغاء الإقفال", "red")

    def reason(self) -> str:
        return " ".join(self.reason_edit.text().split())

    def _accept(self) -> None:
        if not self.reason():
            messages.warn(self, "السبب", "اكتب سبب إلغاء الإقفال (بيتسجل في سجل العمليات).")
            return
        super()._accept()


class ClosingEntryDialog(_Dialog):
    """📒 قيد الإقفال: سطر لكل حساب إيرادات ومصروفات بيصفّره ← والفرق على «الأرباح المحتجزة»."""

    def __init__(self, r: dict[str, Any], parent: QWidget | None = None) -> None:
        code = r["year"]["year_code"]
        state = f"مرحّل {r['closing_no']}" if r["is_closed"] and r["closing_no"] else "معاينة — هيتعمل مع الإقفال"
        super().__init__(f"📒 قيد إقفال {code} ({state})", parent)
        self.resize(900, 560)
        table = _table(["#", "الحساب", "الاسم", f"رصيده في {code}", "مدين", "دائن", "البيان"], stretch=2)
        lines = r["lines"]
        table.setRowCount(len(lines))
        for i, l in enumerate(lines):
            b = l["balance"]
            shown = "—" if b is None else (f"{money(b)} م" if b > 0 else f"{money(-b)} د")
            cells = [_item(str(i + 1)), _item(l["code"]), _item(l["name"]), _item(shown, number=True),
                     _item(money(l["debit"]) if l["debit"] else "", number=True),
                     _item(money(l["credit"]) if l["credit"] else "", number=True),
                     _item(l["description"], color=MUTED)]
            for c, cell in enumerate(cells):
                table.setItem(i, c, cell)
        self.root.addWidget(table, 1)
        debit = sum((l["debit"] for l in lines), ZERO)
        credit = sum((l["credit"] for l in lines), ZERO)
        foot = QLabel(f"{len(lines)} سطر · مدين {money(debit)} · دائن {money(credit)} "
                      + ("✔ متوازن" if debit == credit else "✖"))
        foot.setObjectName("sectionTitle")
        self.root.addWidget(foot)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("✕ قفل (Esc)")
        close.setStyleSheet(button_qss("gray"))
        close.setFixedHeight(34)
        close.clicked.connect(self.accept)
        row.addWidget(close)
        self.root.addLayout(row)
