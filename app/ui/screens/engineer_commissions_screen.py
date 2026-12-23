"""شاشة «صرف نسب مهندسين المبيعات» (المرحلة 12ب، البند 7) — النموذج 4 «زي شاشة المصروفات» (اختيار المستخدم 2026-12-23).

```
┌ [🔍 بحث][حركة جديدة][تعديل][حفظ مسودة][ترحيل ✔][إلغاء الترحيل][حذف][تراجع][تحديث][تصدير إكسل][خروج]  (عرض) ┐
│ ┌ الحركة ─────────────────────────────────────────────────────────────────────────────┐ │
│ │ رقم الحركة (الحالة)               │ الفترة من … لـ …                                    │ │
│ │ المهندس 🔍                        │ [من بعد آخر فترة][الشهر اللي فات][الربع اللي فات][السنة كلها] │ │
│ │ أمر التوريد 🔍                    │ تاريخ الحركة · ملاحظات                               │ │
│ │ النسبة من أمر التوريد: 10% من صافي الربح                                               │ │
│ └───────────────────────────────────────────────────────────────────────────────────┘ │
│ [💰 الإيراد] [📦 التكلفة] [📈 ربح الفترة (ومن أول الأمر للعلم)] [％ النسبة] [✅ القيمة]            │
│ [💡 التوضيح والفروق][📒 القيد][🗓 حركات الأمر]                                              │
└──────────────────────────────────────────────────────────────────────────────────────┘
```
* المهندس الأول، وبعده أمر من أوامره (المقفول باين والملغي لأ)، والفترة بتتملى من بعد آخر حركة وتتعدّل.
* الأرقام كلها من ``EngineerCommissionService`` وبتتحسب مع كل تغيير · التوضيح (فروق وخصم) زي ما الـ Service بيكتبه.
* الترحيل: لو الأرقام مابقتش زي اللي على الشاشة ← نافذة بالقديم والجديد ومفيش حاجة بتترحّل (``ask_changes``).
* المسودة اللي خدت رقم زرار «حذف» عندها بيبقى «إلغاء الحركة» (الفترة بتفضى والرقم بيفضل).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.engineer_commission_service import EngineerCommissionService, FiguresChanged, label, rate
from app.services.errors import BusinessError, ConcurrentEditError
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen, export_rows_to_excel
from app.ui.common.data_table import DataTable, default_format
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import GREEN
from app.ui.screens.expenses_screen import ExpenseSearchDialog
from app.ui.screens.journal_entries_screen import BADGE, CHIP_STYLE, STATUS_BADGES, ltr, money
from app.ui.screens.sales_engineers_screen import SummaryCard
from app.ui.screens.vouchers_screen import (
    BAD,
    BLUE,
    DRAFT_COLOR,
    GREEN_BUTTON,
    LOOKUP_STYLE,
    MUTED,
    OK_COLOR,
    ROW_GAP,
    ROW_HEIGHT,
    WHITE_BUTTON,
    _ColumnLayout,
    _num_item,
    _pydate,
    _qdate,
    _text_item,
)

STATUS_NAMES = {"draft": "مسودة", "posted": "مرحّلة", "cancelled": "ملغية"}
STATUS_COLORS = {"draft": DRAFT_COLOR, "posted": OK_COLOR, "cancelled": MUTED}
BADGES = {**STATUS_BADGES, "posted": ("مرحّلة ✔", *STATUS_BADGES["posted"][1:]),
          "cancelled": ("ملغية", "#F1F5F9", "#64748B", "#CBD5E1")}
# (المفتاح، الأيقونة، العنوان، السطر الصغير، اللون)
CARDS = (("revenue", "💰", "الإيراد", "قبل الضريبة وبعد المرتجعات", "#2563EB"),
         ("cost", "📦", "التكلفة", "تكلفة البضاعة والمصروفات", "#B45309"),
         ("profit", "📈", "ربح الفترة", "", "#0E7490"),
         ("percent", "％", "النسبة", "", "#7C3AED"),
         ("total", "✅", "القيمة", "", GREEN))
MIN_TABS, DIFFERENCE_ROWS = 230, 4                      # أقل طول للتبويبات · أقصى فروق باينة من غير سكرول
PERIODS = (("next", "من بعد آخر فترة"), ("month", "الشهر اللي فات"), ("quarter", "الربع اللي فات"), ("year", "السنة كلها"))
NOTE = "color:{fg}; background:{bg}; border:1px {line} {bd}; border-radius:7px; padding:7px 12px; font-weight:700;"
PLAIN = NOTE.format(fg="#475569", bg="#F8FAFC", bd="#E2E8F0", line="solid")
INFO = NOTE.format(fg="#475569", bg="#FFFFFF", bd="#94A3B8", line="dashed")
ORANGE = NOTE.format(fg="#7C2D12", bg="#FFF7ED", bd="#FED7AA", line="solid")
RED = NOTE.format(fg="#991B1B", bg="#FEF2F2", bd="#FECACA", line="solid")
DIFFERENCES = ["حركة سابقة", "من", "لـ", "على المهندس", "كانت", "بقت", "الفرق"]
ENTRY = ["الحساب", "المهندس", "مدين", "دائن"]


def signed(value: Any) -> str:
    """المبلغ بعلامته الصح جوه الكلام العربي (السالب «-900.00» مش «900.00-»)."""
    return ltr(money(value))


def day(value: dt.date) -> str:
    return ltr(f"{value:%d/%m/%Y}")


def balance_text(value: Decimal) -> str:
    return f"{ltr(money(abs(value)))} {'له' if value > 0 else 'عليه' if value < 0 else ''}".strip()


def table(headers: list[str], stretch: int = 0) -> QTableWidget:
    """جدول عرض بس (من غير اختيار ولا كتابة)."""
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(28)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionMode(QAbstractItemView.NoSelection)
    t.setFocusPolicy(Qt.NoFocus)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    t.horizontalHeader().setMinimumSectionSize(90)
    return t


def ask_changes(parent: QWidget | None, exc: FiguresChanged, button: str) -> bool:
    """«الأرقام اتغيّرت — مااترحّلتش»: القديم والجديد والفرق ← True لو داس ``button``."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("الأرقام اتغيّرت — مااترحّلتش")
    dialog.setLayoutDirection(Qt.RightToLeft)
    dialog.resize(640, 380)
    layout = QVBoxLayout(dialog)
    layout.setSpacing(10)
    text = QLabel("فيه حاجة اتغيّرت على أمر التوريد بعد ما الحركة اتحسبت. راجع الأرقام الجديدة قبل الترحيل.")
    text.setWordWrap(True)
    text.setStyleSheet(ORANGE)
    layout.addWidget(text)
    rows = table(["البند", "كانت", "دلوقتي", "الفرق"])
    rows.setRowCount(len(exc.changes))
    for r, c in enumerate(exc.changes):
        rows.setItem(r, 0, _text_item(c["label"], bold=True))
        for col, key in ((1, "before"), (2, "after")):
            value = c[key]
            rows.setItem(r, col, _text_item(value) if isinstance(value, str) else _num_item(signed(value)))
        if not isinstance(c["after"], str):
            diff = c["after"] - c["before"]
            rows.setItem(r, 3, _num_item(signed(diff), bold=True, color=BAD if diff < 0 else OK_COLOR))
    layout.addWidget(rows, 1)
    bottom = QHBoxLayout()
    yes, no = QPushButton(button), QPushButton("إلغاء")
    yes.setStyleSheet(GREEN_BUTTON)
    no.setStyleSheet(WHITE_BUTTON)
    for b, slot in ((yes, dialog.accept), (no, dialog.reject)):
        b.setMinimumHeight(34)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(slot)
        bottom.addWidget(b)
    bottom.addStretch(1)
    layout.addLayout(bottom)
    no.setDefault(True)
    return bool(dialog.exec())


class EngineerCommissionsScreen(BaseScreen):
    MODULE = "sales"
    TARGET = "engineer_commissions"
    TITLE = "صرف نسب مهندسين المبيعات"
    ICON = "💼"
    FORM_TITLE = "الحركة"
    NEW_TEXT = "حركة جديدة"
    # أعمدة نافذة «🔍 بحث» وتصدير الإكسل (القايمة نفسها مستخبية — الـ Base محتاجها بس).
    COLUMNS = [("label", "رقم الحركة"), ("commission_date", "التاريخ"), ("engineer_name", "المهندس"),
               ("project_code", "أمر التوريد"), ("project_name", "المشروع"), ("date_from", "من"), ("date_to", "لـ"),
               ("revenue", "الإيراد"), ("profit", "الربح"), ("percent", "النسبة"), ("adjustment_amount", "الفروق"),
               ("total_amount", "القيمة"), ("status", "الحالة")]
    EXPORT_COLUMNS = [*COLUMNS[:8], ("cost", "التكلفة"), *COLUMNS[8:10], ("period_amount", "نسبة الفترة"), *COLUMNS[10:],
                      ("notes", "ملاحظات")]
    HISTORY_COLUMNS = [c for c in COLUMNS if not c[0].startswith("project")]
    EXIT_LAST = True

    def __init__(self, commissions: EngineerCommissionService | None = None, parent: QWidget | None = None) -> None:
        self.service = commissions or EngineerCommissionService()
        self._engineers: list[dict[str, Any]] = []
        self._orders: list[dict[str, Any]] = []
        self._result: dict[str, Any] | None = None               # الأرقام اللي على الشاشة (بتتبعت مع الترحيل للمقارنة)
        self._error = ""
        self._filling = False
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_side)
        super().__init__(parent)
        for button, text in ((self.save_button, "حفظ مسودة"), (self.cancel_button, "تراجع"), (self.delete_button, "إلغاء الحركة")):
            button.setText(text)
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(text) + 30)
        try:                                                     # الشاشة بتفتح على آخر حركة
            latest = self.service.list_commissions(None, None, page_size=1)
        except Exception:  # noqa: BLE001 - الشاشة بتفتح فاضية
            latest = []
        if latest:
            self.load(latest[0]["id"])
        else:
            self.show_empty()

    @staticmethod
    def today() -> dt.date:
        return dt.date.today()

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        both = QHBoxLayout()
        both.setSpacing(34)
        halves = []
        for _side in range(2):
            form = QFormLayout()
            form.setHorizontalSpacing(12)
            form.setVerticalSpacing(ROW_GAP)
            both.addLayout(form, 1)
            halves.append(form)
        right, left = halves

        self.number_edit = QLineEdit()
        self.number_edit.setReadOnly(True)
        self.number_edit.setToolTip("الرقم الرسمي (EC-2026-00001) بيتاخد مع أول ترحيل — والمسودة ليها رقم مؤقت")
        self.status_label = QLabel("")
        self.engineer = LookupEdit("اكتب اسم المهندس أو كوده… *")
        self.engineer.value_changed.connect(self._on_engineer)
        self.engineer_find = self._lookup_button(self._find_engineer, "اختار المهندس من القايمة")
        self.order = LookupEdit("اختار المهندس الأول")
        self.order.value_changed.connect(self._on_order)
        self.order_find = self._lookup_button(self._find_order, "اختار أمر من أوامر المهندس")
        self.date_from, self.date_to, self.date_edit = QDateEdit(), QDateEdit(), QDateEdit()
        for edit in (self.date_from, self.date_to, self.date_edit):
            edit.setLayoutDirection(Qt.LeftToRight)              # قبل الشكل: من غيرها Qt بيعكسه لسنة/شهر/يوم
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.dateChanged.connect(self._changed)
        self.date_edit.setToolTip("تاريخ القيد (غير الفترة)")
        self.note_edit = QLineEdit()
        self.note_edit.setMaxLength(500)
        self.note_edit.setPlaceholderText("اختياري")
        self.quick_buttons: dict[str, QPushButton] = {}
        for key, text in PERIODS:
            button = QPushButton(text)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda _c=False, k=key: self._quick_period(k))
            self.quick_buttons[key] = button
        for widget in (self.number_edit, self.engineer, self.order, self.date_from, self.date_to, self.date_edit, self.note_edit):
            widget.setMinimumHeight(ROW_HEIGHT)

        def row(*items: Any) -> QHBoxLayout:
            lay = QHBoxLayout()
            lay.setSpacing(8)
            for item in items:
                widget, stretch = item if isinstance(item, tuple) else (item, 0)
                lay.addWidget(QLabel(widget) if isinstance(widget, str) else widget, stretch)
            return lay

        right.addRow("رقم الحركة", row((self.number_edit, 1), self.status_label))
        right.addRow("المهندس *", row((self.engineer, 1), self.engineer_find))
        right.addRow("أمر التوريد *", row((self.order, 1), self.order_find))
        left.addRow("الفترة *", row("من", (self.date_from, 1), "لـ", (self.date_to, 1)))
        chips = row(*self.quick_buttons.values())
        chips.addStretch(1)
        left.addRow("", chips)
        left.addRow("تاريخ الحركة", row((self.date_edit, 2), "ملاحظات", (self.note_edit, 3)))
        self.rate_label = QLabel("")
        self.rate_label.setStyleSheet(PLAIN)
        self.state_label = QLabel("")
        self.state_label.setStyleSheet(f"color:{MUTED}; font-weight:800;")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(14, 20, 14, 12)
        layout.setSpacing(ROW_GAP)
        layout.addLayout(both)
        layout.addLayout(row((self.rate_label, 1), self.state_label))

    def _lookup_button(self, slot, tip: str) -> QPushButton:
        button = QPushButton("🔍")
        button.setFixedSize(34, ROW_HEIGHT)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(LOOKUP_STYLE)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def _build_cards(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        self.cards: dict[str, SummaryCard] = {}
        for key, icon, title, note, color in CARDS:
            self.cards[key] = SummaryCard(icon, title, note, color)
            row.addWidget(self.cards[key], 1)
        return row

    def _build_tabs(self) -> QTabWidget:
        def page(*widgets: Any) -> QWidget:
            box = QWidget()
            col = QVBoxLayout(box)
            col.setContentsMargins(10, 10, 10, 8)
            col.setSpacing(8)
            for widget, stretch in widgets:
                col.addWidget(widget, stretch)
            return box

        self.why_label, self.balance_label, self.order_note, self.entry_label = (QLabel("") for _n in range(4))
        for lbl, style in ((self.why_label, PLAIN), (self.balance_label, INFO), (self.order_note, INFO), (self.entry_label, PLAIN)):
            lbl.setWordWrap(True)
            lbl.setStyleSheet(style)
        self.difference_table = table(DIFFERENCES, DIFFERENCES.index("على المهندس"))
        self.entry_table = table(ENTRY)
        self.history = DataTable(self.HISTORY_COLUMNS, formatter=self.format_cell)
        self.history.setToolTip("كل الحركات على أمر التوريد ده — دبل كليك يفتح الحركة")
        self.history.doubleClicked.connect(lambda _i: self._open_from_history())
        self.history.horizontalHeader().setSectionResizeMode([k for k, _t in self.HISTORY_COLUMNS].index("engineer_name"),
                                                             QHeaderView.Stretch)
        self.tabs = QTabWidget()
        self.tabs.addTab(page((self.why_label, 0), (self.difference_table, 0), (self.balance_label, 0), (self.order_note, 0),
                              (QWidget(), 1)), "💡 التوضيح والفروق")
        self.tabs.addTab(page((self.entry_table, 1), (self.entry_label, 0)), "📒 القيد")
        self.tabs.addTab(page((self.history, 1)), "🗓 حركات الأمر")
        self.tabs.currentChanged.connect(lambda _i: self._refresh_history())
        self.tabs.setMinimumHeight(MIN_TABS)
        return self.tabs

    def _fit_tabs(self) -> None:
        """التوضيح الطويل مايتقصش على الشاشة الصغيرة: التبويبات بتطول والشاشة بتعمل سكرول."""
        page = self.tabs.widget(0)
        needed = page.layout().totalHeightForWidth(max(page.width(), 300)) + self.tabs.tabBar().sizeHint().height() + 6
        self.tabs.setMinimumHeight(max(MIN_TABS, needed))

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self._fit_tabs)               # بعد ما العرض الجديد يتوزّع

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        """الحركة بعرض الشاشة ← الكروت ← التبويبات. القايمة مستخبية (البحث بزرار)."""
        list_box.setParent(self)                                 # الـ Base محتاجها — مابتبانش
        list_box.hide()
        holder = QWidget()
        holder.setObjectName("commissionHolder")
        holder.setStyleSheet("QWidget#commissionHolder { background:transparent; }")
        column = _ColumnLayout(holder)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(10)
        column.addWidget(form_box)
        column.addLayout(self._build_cards())
        column.addWidget(self._build_tabs(), 1)
        scroll = QScrollArea()                                   # الشاشة الصغيرة: سكرول بدل ما البنود تتلزّق
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background:transparent; }")
        scroll.setWidget(holder)
        scroll.viewport().setAutoFillBackground(False)
        content.addWidget(scroll, 1)

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.find_button = self._button("🔍 بحث", "new", self.open_lookup)
        self.find_button.setToolTip("كل الحركات في نافذة — اختار صف ودوس «اختيار» عشان ينزل في الشاشة (F1)")
        layout.insertWidget(0, self.find_button)
        self.post_button = self._button("ترحيل ✔", "primary", self.post_commission)
        self.post_button.setToolTip("النسبة بتنزل على حساب المهندس بقيد وبتاخد الرقم الرسمي — وانت بتعدّل = حفظ + ترحيل")
        self.unpost_button = self._button("إلغاء الترحيل", "lock", self.unpost_commission)
        self.unpost_button.setToolTip("القيد بيتمسح والحركة بترجع مسودة برقمها، والفترة بتفضل محجوزة")
        index = layout.indexOf(self.save_button)
        layout.insertWidget(index + 1, self.post_button)
        layout.insertWidget(index + 2, self.unpost_button)

    # ---- الاختيارات -----------------------------------------------------------
    def _load_engineers(self) -> None:
        self._engineers = self.service.engineers()

    @staticmethod
    def _engineer_text(row: dict[str, Any]) -> str:
        return f"{row['code']} — {row['name_ar']}" + ("" if row["is_active"] else " (موقوف)")

    def _order_rows(self) -> list[tuple[int, str, str]]:
        return [(o["id"], o["code"], f"{o['code']} — {o['name']}" + (" (مقفول)" if o["status"] == "closed" else ""))
                for o in self._orders]

    def _set_orders(self, engineer_id: int | None, value: int | None = None, record: dict | None = None) -> None:
        self._orders = self.service.orders(engineer_id) if engineer_id is not None else []
        if record and all(o["id"] != record["project_id"] for o in self._orders):      # اتلغى أو اتنقل لمهندس تاني
            self._orders.append({"id": record["project_id"], "code": record["project_code"], "name": record["project_name"],
                                 "status": record["project_status"], "percent": record["percent"], "basis": record["basis"],
                                 "paid_to": None})
        hint = "اختار المهندس الأول" if engineer_id is None else \
            "اكتب رقم الأمر أو المشروع… *" if self._orders else "مفيش أوامر توريد على المهندس ده"
        self.order.set_items(self._order_rows(), value, placeholder=hint)

    def _read(self, action, *args: Any) -> Any:
        """قراية من اختيار المستخدم: الغلط (قطع اتصال…) بيطلع رسالة ← ``None``."""
        try:
            return action(*args)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التحميل", exc)
            return None

    def _on_engineer(self, engineer_id: Any) -> None:
        if self._filling:
            return
        self._read(self._set_orders, engineer_id)
        self._sync_order()
        self._changed()

    def _on_order(self, project_id: Any) -> None:
        if self._filling:
            return
        if project_id is not None:
            self._quick_period("next")
        self._changed()

    def _sync_order(self) -> None:
        on = self.mode in EDITING and self.engineer.currentData() is not None
        self.order.setEnabled(on)
        self.order_find.setEnabled(on)
        for key, button in self.quick_buttons.items():
            button.setEnabled(self.mode in EDITING and (key != "next" or self.order.currentData() is not None))

    def _pick(self, title: str, columns: list[tuple[str, str]], rows: list[dict]) -> Any:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog(title, columns, rows, parent=self)
        return dialog.selected_id if dialog.exec() else None

    def _find_engineer(self) -> None:
        picked = self._pick("مهندسين المبيعات", [("code", "الكود"), ("name_ar", "المهندس"), ("orders", "الأوامر"), ("state", "الحالة")],
                            [{**e, "state": "نشط" if e["is_active"] else "موقوف"} for e in self._engineers])
        if picked is not None:
            self.engineer.set_value(picked)

    def _find_order(self) -> None:
        rows = [{**o, "rate": rate(o) if o["percent"] else "النسبة ناقصة", "paid": day(o["paid_to"]) if o["paid_to"] else "لسه",
                 "state": {"open": "جاري", "closed": "مقفول"}.get(o["status"], "ملغي")} for o in self._orders]
        picked = self._pick("أوامر المهندس", [("code", "رقم الأمر"), ("name", "المشروع"), ("rate", "النسبة"),
                                              ("paid", "محسوب لحد"), ("state", "الحالة")], rows)
        if picked is not None:
            self.order.set_value(picked)

    # ---- الفترة -----------------------------------------------------------------
    def period(self) -> tuple[dt.date, dt.date]:
        return _pydate(self.date_from.date()), _pydate(self.date_to.date())

    def set_period(self, start: dt.date, end: dt.date) -> None:
        self.date_from.setDate(_qdate(start))
        self.date_to.setDate(_qdate(end))

    def _quick_period(self, key: str) -> None:
        today = self.today()
        month = today.replace(day=1)
        if key == "next":
            period = self._read(self.service.next_period, self.order.currentData(), today)
            if period is None:
                return
        elif key == "year":
            period = (dt.date(today.year, 1, 1), dt.date(today.year, 12, 31))
        else:
            first = month if key == "month" else dt.date(today.year, (today.month - 1) // 3 * 3 + 1, 1)     # أول الفترة الحالية
            end = first - dt.timedelta(days=1)
            start = end.replace(day=1) if key == "month" else dt.date(end.year, end.month - 2, 1)
            period = (start, end)
        self.set_period(*period)

    # ---- الأرقام -------------------------------------------------------------------
    def _changed(self, *_args: Any) -> None:
        if not self._filling:
            self._sync_order()
            self._timer.start()

    def _calculate(self) -> tuple[dict[str, Any] | None, str]:
        """(النتيجة، السبب لو مفيش)."""
        if self.mode not in EDITING:
            record = self.current_record
            if not record:
                return None, "اختار حركة من «🔍 بحث» أو دوس «حركة جديدة»."
            return {**record, **self.service.order_figures(record["project_id"], record["date_to"])}, ""
        if self.engineer.currentData() is None:
            return None, "اختار المهندس الأول."
        if self.order.currentData() is None:
            return None, "اختار أمر من أوامر المهندس."
        try:
            return self.service.calculate(self.order.currentData(), *self.period(), engineer_id=self.engineer.currentData(),
                                          commission_id=self.current_id), ""
        except BusinessError as exc:
            return None, f"⚠️ {exc}"

    def _refresh_side(self) -> None:
        """الكروت والتوضيح والقيد والرصيد من نفس النتيجة."""
        self._timer.stop()
        balances, entry = {}, ([], "")
        try:
            result, self._error = self._calculate()
            if result is not None and result.get("status") != "cancelled":
                balances = self.service.balances([s["engineer_id"] for s in result["shares"]])
                entry = self._entry(result)
        except Exception as exc:  # noqa: BLE001 - قطع الاتصال مثلاً: يتقال بدل ما الأرقام القديمة تفضل
            result, self._error = None, f"⚠️ {messages.error_text(exc)}"
        self._result = result
        self._show_rate(result)
        self._show_cards(result)
        self._show_why(result, balances)
        self._show_entry(result, *entry)
        self._refresh_history()
        self._fit_tabs()

    def _show_rate(self, r: dict[str, Any] | None) -> None:
        source = r or next((o for o in self._orders if o["id"] == self.order.currentData()), None)
        text = "بتظهر بعد اختيار أمر التوريد" if source is None else rate(source) if source["percent"] else "لسه ماتحددتش"
        self.rate_label.setText(f"النسبة من أمر التوريد: <b>{text}</b>")

    def _show_cards(self, r: dict[str, Any] | None) -> None:
        colors = {key: color for key, _i, _t, _n, color in CARDS}
        for key, card in self.cards.items():
            card.number.setText("—" if r is None else f"{Decimal(r['percent']).normalize():f}%" if key == "percent"
                                else signed(r["total_amount" if key == "total" else key]))
        notes = {"profit": "", "percent": "", "total": ""}
        if r is not None:
            for key, value in (("profit", r["profit"]), ("total", r["total_amount"])):
                if value < 0:
                    colors[key] = BAD
            notes = {"profit": f"للعلم، من أول الأمر: {signed(r['order_profit'])}", "percent": rate(r).split("% ", 1)[1],
                     "total": self._total_note(r)}
        for key, note in notes.items():
            self.cards[key].note.setText(note)
        for key in ("profit", "total"):
            self.cards[key].number.setStyleSheet(f"color:{colors[key]}; font-weight:900; font-size:25px;"
                                                 "background:transparent; border:none;")

    @staticmethod
    def _total_note(r: dict[str, Any]) -> str:
        if r["total_amount"] < 0:
            return "بالسالب: هتتخصم من الرصيد" if r.get("status") != "posted" else "بالسالب: اتخصمت من الرصيد"
        if r["adjustments"]:
            return f"نسبة الفترة {signed(r['period_amount'])} والفروق {signed(r['adjustment_amount'])}"
        return "على حساب المهندس" if r["total_amount"] else "من غير قيد"

    def _show_why(self, r: dict[str, Any] | None, now: dict[int, Decimal]) -> None:
        differences = r["adjustments"] if r else []
        self.difference_table.setVisible(bool(differences))
        self.difference_table.setRowCount(len(differences))
        self.difference_table.setFixedHeight(self.difference_table.horizontalHeader().sizeHint().height() + 6
                                             + 28 * min(len(differences), DIFFERENCE_ROWS))
        for n, a in enumerate(differences):
            for c, text in enumerate((ltr(a["source_no"]), day(a["date_from"]), day(a["date_to"]), a["engineer_name"])):
                self.difference_table.setItem(n, c, _text_item(text))
            for c, key in ((4, "previous_amount"), (5, "current_amount"), (6, "amount")):
                color = (BAD if a["amount"] < 0 else OK_COLOR) if key == "amount" else None
                self.difference_table.setItem(n, c, _num_item(signed(a[key]), bold=key == "amount", color=color))
        if r is None:
            self.why_label.setText(self._error)
            self.why_label.setStyleSheet(RED if self._error.startswith("⚠️") else PLAIN)
            self.balance_label.hide()
            self.order_note.hide()
            return
        self.why_label.setText("\n".join(r["explanation"]) or "مفيش فروق من فترات سابقة على الأمر ده.")
        self.why_label.setStyleSheet(PLAIN if not r["explanation"] else RED if any(s["amount"] < 0 for s in r["shares"]) else ORANGE)
        self.order_note.setText(f"للعلم بس: ربح الأمر من أوله لحد {day(r['date_to'])} = {signed(r['order_profit'])} "
                                f"(إيراد {signed(r['order_revenue'])} · تكلفة {signed(r['order_cost'])})")
        self.order_note.show()
        posted = r.get("status") == "posted"
        self.balance_label.setVisible(bool(now))                 # الملغية مالهاش أثر
        self.balance_label.setText("\n".join(
            f"رصيد «{s['name']}» دلوقتي {balance_text(now[s['engineer_id']])}"
            + ("" if posted else f" ← بعد الترحيل {balance_text(now[s['engineer_id']] + s['amount'])}")
            for s in r["shares"] if s["engineer_id"] in now))

    def _entry(self, r: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
        """(سطور القيد، السبب لو مش هيتعمل — حساب افتراضي ناقص مثلاً)."""
        try:
            return (self.service.entry_lines(r["id"]) if r.get("status") == "posted" else self.service.preview(r)), ""
        except BusinessError as exc:
            return [], f"⚠️ {exc}"

    def _show_entry(self, r: dict[str, Any] | None, lines: list[dict[str, Any]], error: str) -> None:
        status = (r or {}).get("status")
        self.entry_table.setRowCount(len(lines))
        for n, line in enumerate(lines):
            self.entry_table.setItem(n, 0, _text_item(f"{ltr(line['account_code'])} {line['account_name']}"))
            self.entry_table.setItem(n, 1, _text_item(line["engineer_name"] or ""))
            for c, key in ((2, "debit"), (3, "credit")):
                self.entry_table.setItem(n, c, _num_item(money(line[key]) if line[key] else ""))
        if error or r is None:
            text = error or "القيد بيظهر بعد الحساب."
        elif status == "cancelled":
            text = "الحركة ملغية ومالهاش قيد، وفترتها فضيت."
        elif not lines:
            text = "القيمة صفر: الحركة من غير قيد، وبتحجز الفترة."
        else:
            text = "القيد المترحّل" if status == "posted" else "القيد اللي هيتعمل لما يترحّل"
            text += f" · متوازن {ltr(money(sum(x['debit'] for x in lines)))}"
        self.entry_label.setText(text)
        self.entry_label.setStyleSheet(RED if error else PLAIN)

    def _refresh_history(self) -> None:
        if self.tabs.currentIndex() != 2:                        # بتتحمّل لما التبويب يتفتح
            return
        project_id = self.order.currentData()
        try:
            rows = self.service.list_commissions(None, None, project_id=project_id) if project_id is not None else []
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل حركات الأمر", exc)
            rows = []
        self.history.set_rows(rows)
        self._tint(self.history, rows)

    def _tint(self, grid: DataTable, rows: list[dict]) -> None:
        keys = [k for k, _t in grid.columns]
        for r, row in enumerate(rows):
            for key, color in CommissionSearchDialog.colors(row).items():
                grid.item(r, keys.index(key)).setForeground(QColor(color))

    def _open_from_history(self) -> None:
        picked = self.history.current_id()
        if self.mode not in EDITING and picked is not None and picked != self.current_id:
            self.load(picked)

    # ---- الأوضاع ----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.engineer, self.engineer_find, self.date_from, self.date_to, self.date_edit, self.note_edit]

    def _open_draft(self) -> bool:
        rec = self.current_record or {}
        return rec.get("status") == "draft" and rec.get("year_status") != "closed"

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        if mode not in EDITING:
            for button in (self.edit_button, self.delete_button):
                button.setEnabled(button.isEnabled() and self._open_draft())
        self.delete_button.setText("إلغاء الحركة" if (self.current_record or {}).get("commission_no") else "حذف")
        self.find_button.setEnabled(mode not in EDITING)
        self._sync_order()

    def update_extra_buttons(self) -> None:
        rec, editing = self.current_record or {}, self.mode in EDITING
        self.post_button.setEnabled(self.can("post") and ((editing and self.can("save")) or (not editing and self._open_draft())))
        self.unpost_button.setEnabled(self.can("unpost") and not editing and rec.get("status") == "posted"
                                      and rec.get("year_status") != "closed")

    def new_record(self) -> None:
        super().new_record()
        if self.mode != "new":
            return
        self.number_edit.setText("بيتاخد مع الترحيل")
        self._badge("جديدة", "#EFF6FF", "#1D4ED8", "#BFDBFE")
        self._refresh_side()
        self.engineer.setFocus()

    def edit_record(self) -> None:
        super().edit_record()                                    # بيجيب الحركة من جديد
        if self.mode != "edit":
            return
        if not self._open_draft():                               # جهاز تاني رحّلها في الوقت ده
            self.load(self.current_id)
            messages.warn(self, "تعديل", "الحركة دي مابقتش مسودة — الشاشة اتحدّثت بآخر حالة.")
            return
        self._refresh_side()

    # ---- الترحيل / إلغاء الترحيل / الإلغاء ------------------------------------------------
    def _post_question(self, r: dict[str, Any]) -> str:
        lines = [f"«{s['name']}»: {ltr(money(abs(s['amount'])))} {'تنزل له' if s['amount'] > 0 else 'تتخصم من رصيده'}"
                 for s in r["shares"] if s["amount"]] or ["القيمة صفر: من غير قيد، والفترة هتتحجز."]
        return "\n".join(["ترحيل نسبة " + ltr(r["project_code"]) + f" من {day(r['date_from'])} لـ {day(r['date_to'])}:", *lines,
                          "", "تكمّل؟"])

    def post_commission(self) -> None:
        if not self.post_button.isEnabled():
            return
        editing = self.mode in EDITING
        if editing:
            payload = self.collect()
        elif self._timer.isActive():
            self._refresh_side()
        if self._result is None:
            messages.warn(self, "تعذّر الترحيل", self._error.removeprefix("⚠️ "))
            return
        if not messages.ask_yes_no(self, "ترحيل", self._post_question(self._result)):
            return
        try:
            if editing:
                self.current_id = self.service.save_draft(self.current_id, payload, expected_version=self.current_version, post=True)
                self.mode = "view"
            else:
                self.service.post(int(self.current_id), expected_version=self.current_version)
        except FiguresChanged as exc:
            self._on_changes(exc)
            return
        except ConcurrentEditError as exc:
            if editing:
                self.on_conflict(exc)
            else:
                self.report_error("تعذّر الترحيل", exc)
            return
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر الترحيل", exc)
            return
        self._after_action()
        messages.info(self, "تم الترحيل", f"اترحّلت الحركة برقم {ltr((self.current_record or {}).get('commission_no'))}.")

    def _on_changes(self, exc: FiguresChanged) -> None:
        """الأرقام اتغيّرت: وانت بتكتب ← الشاشة بتتحسب من جديد · المسودة المحفوظة ← «حدّث المسودة» وتراجعها."""
        if self.mode in EDITING:
            ask_changes(self, exc, "تمام، وريني الجديد")
            self._refresh_side()
            return
        if not (self.can("edit") and self.can("save")):
            messages.warn(self, "الأرقام اتغيّرت", f"{exc}\nمالكش صلاحية تعديل المسودة.")
            return
        if not ask_changes(self, exc, "حدّث المسودة بالأرقام الجديدة"):
            return
        try:
            self.service.refresh_draft(int(self.current_id), self.current_version)
        except Exception as error:  # noqa: BLE001
            self.report_error("تعذّر التحديث", error)
            return
        self._after_action()
        messages.info(self, "المسودة اتحدّثت", "راجع الأرقام الجديدة ودوس «ترحيل».")

    def _ask_and_do(self, title: str, question: str, action, failed: str) -> bool:
        if not messages.ask_yes_no(self, title, question):
            return False
        try:
            action(int(self.current_id), self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error(failed, exc)
            return False
        return True

    def unpost_commission(self) -> None:
        if not self.unpost_button.isEnabled():
            return
        name = ltr(label(self.current_record))
        if self._ask_and_do("إلغاء الترحيل", f"قيد الحركة {name} هيتشال من حساب المهندس، والحركة هترجع مسودة برقمها وتفضل حاجزة "
                                             "الفترة. تكمّل؟", self.service.unpost, "تعذّر إلغاء الترحيل"):
            self._after_action()
            messages.info(self, "تم", f"الحركة {name} رجعت مسودة.")

    def delete(self) -> None:
        if not self.delete_button.isEnabled():
            return
        name = ltr(label(self.current_record))
        if self.current_record["commission_no"]:
            if self._ask_and_do("إلغاء الحركة", f"الحركة {name} هتبقى «ملغية» ورقمها هيفضل، والفترة هتفضى. مفيش رجوع بعدها. تكمّل؟",
                                self.service.cancel_commission, "تعذّر الإلغاء"):
                self._after_action()
        elif self._ask_and_do("حذف المسودة", f"تمسح «{name}»؟ الفترة هتفضى.", self.service.delete_commission, "تعذّر الحذف"):
            self.show_empty()

    def _after_action(self) -> None:
        if not self.load(self.current_id):
            self.show_empty()
        self.record_saved.emit(self.current_id)

    # ---- البحث (نافذة منبثقة) والتصدير ---------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        """القايمة اللي ورا مستخبية (البحث بزرار «🔍 بحث») — مفيش استعلام على الفاضي."""
        return []

    def open_lookup(self) -> None:
        if self.mode in EDITING:
            return
        try:
            dialog = CommissionSearchDialog(self.service, self.format_cell, self)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر البحث", exc)
            return
        if dialog.exec() and dialog.selected_id is not None:
            self.load(dialog.selected_id)

    def export_excel(self) -> None:
        """كل الحركات (من غير فلتر) لإكسل."""
        if not self.can("export"):
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self.TITLE}.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        try:
            rows = self.service.list_commissions(None, None, page_size=None)
            export_rows_to_excel(Path(path), self.TITLE, self.EXPORT_COLUMNS, rows,
                                 lambda k, v, row: self.format_cell(k, v, row).strip("⁦⁩"))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر {len(rows):,} حركة.")

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if key == "percent":
            return rate(row)
        if key == "adjustment_amount":
            return signed(value) if value else ""
        if key in ("revenue", "cost", "profit", "period_amount", "total_amount"):
            return signed(value)
        if key == "status":
            return STATUS_NAMES[value]
        return default_format(key, value, row)

    # ---- البيانات ----------------------------------------------------------
    def _badge(self, text: str, bg: str, fg: str, bd: str) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(BADGE.format(bg=bg, fg=fg, bd=bd))

    def _show_state(self, rec: dict) -> None:
        self._badge(*BADGES[rec["status"]])
        text = ""
        if rec["year_status"] == "closed":
            text = f"🔒 السنة المالية {ltr(rec['year_code'])} مقفولة — الحركة دي ماتتغيّرش."
        elif rec["status"] == "posted" and rec["posted_by_name"]:
            text = f"✔ اترحّلت بواسطة {ltr(rec['posted_by_name'])} — {ltr(rec['posted_at'].astimezone().strftime('%d/%m/%Y %H:%M'))}"
        self.state_label.setText(text)

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_commission(int(record_id))

    def _fill(self, rec: dict | None) -> None:
        """الخانات من حركة محفوظة أو فاضية (من غير حساب مع كل خانة)."""
        self._filling = True
        try:
            self._load_engineers()
            engineer_id = rec["engineer_id"] if rec else None
            self.engineer.set_items([(e["id"], e["code"], self._engineer_text(e)) for e in self._engineers], engineer_id)
            self._set_orders(engineer_id, rec["project_id"] if rec else None, rec)
            today = self.today()
            self.set_period(*((rec["date_from"], rec["date_to"]) if rec else (today.replace(month=1, day=1), today)))
            self.date_edit.setDate(_qdate(rec["commission_date"] if rec else today))
            self.note_edit.setText((rec or {}).get("notes") or "")
            self.number_edit.setText(ltr(rec["commission_no"]).strip("⁦⁩") if rec and rec["commission_no"] else
                                     f"{label(rec)} — الرقم الرسمي بيتاخد مع الترحيل" if rec else "")
        finally:
            self._filling = False

    def fill_form(self, record: dict) -> None:
        self._fill(record)
        self._show_state(record)

    def clear_form(self) -> None:
        self._fill(None)
        self.status_label.setText("")
        self.status_label.setStyleSheet("")
        self.state_label.setText("")

    def load(self, record_id: Any) -> bool:
        loaded = super().load(record_id)
        if loaded:
            self._refresh_side()
        return loaded

    def show_empty(self) -> None:
        super().show_empty()
        self._refresh_side()

    def collect(self) -> dict:
        if self._timer.isActive():                               # اللي بيتبعت = اللي على الشاشة
            self._refresh_side()
        start, end = self.period()
        return {"project_id": self.order.currentData(), "engineer_id": self.engineer.currentData(), "date_from": start,
                "date_to": end, "commission_date": _pydate(self.date_edit.date()), "notes": self.note_edit.text(),
                "seen": self._result}

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.service.save_draft(record_id, payload, expected_version=self.current_version)


class CommissionSearchDialog(ExpenseSearchDialog):
    """«🔍 بحث» في حركات صرف النسب — نفس نافذة المصروفات بأعمدتها هي."""

    TITLE = EngineerCommissionsScreen.TITLE
    COLUMNS = EngineerCommissionsScreen.COLUMNS
    STRETCH = "project_name"
    STATUSES = (("الكل", "all"), ("مسودة", "draft"), ("مرحّلة", "posted"), ("ملغية", "cancelled"))
    PLACEHOLDER = "🔍 رقم الحركة أو المهندس أو أمر التوريد أو المشروع…"
    CHOOSE_TIP = "ينزّل الحركة المحددة في الشاشة"
    SIZE = (1280, 600)

    def counts(self, *args: Any) -> dict[str, Any]:
        return self.service.count_commissions(*args)

    def rows(self, *args: Any) -> list[dict]:
        return self.service.list_commissions(*args, page=self.page)

    def summary(self, c: dict[str, Any]) -> str:
        return (f"{c['total']:,} حركة · مسودة {c['draft']:,} · مرحّلة {c['posted']:,} "
                f"({signed(c['posted_amount'])} جنيه) · ملغية {c['cancelled']:,}")

    @staticmethod
    def colors(row: dict) -> dict[str, str]:
        out = {"status": STATUS_COLORS[row["status"]], "total_amount": BAD if row["total_amount"] < 0 else BLUE}
        return dict.fromkeys(out, MUTED) if row["status"] == "cancelled" else out
