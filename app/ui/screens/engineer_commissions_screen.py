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
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.engineer_commission_service import EngineerCommissionService, FiguresChanged, label, rate
from app.services.errors import BusinessError, ConcurrentEditError
from app.ui.common import messages
from app.ui.common.base_screen import EDITING
from app.ui.common.data_table import default_format
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import GREEN
from app.ui.screens.engineer_document_screen import (
    ENTRY,
    INFO,
    ORANGE,
    PLAIN,
    RED,
    STATUS_COLORS,
    EngineerDocumentScreen,
    badges,
    balance_text,
    day,
    note_label,
    row_of,
    signed,
    tab_page,
    table,
    tint_card,
)
from app.ui.screens.expenses_screen import ExpenseSearchDialog
from app.ui.screens.journal_entries_screen import ltr, money
from app.ui.screens.vouchers_screen import (
    BAD,
    BLUE,
    GREEN_BUTTON,
    MUTED,
    OK_COLOR,
    ROW_GAP,
    ROW_HEIGHT,
    WHITE_BUTTON,
    _num_item,
    _text_item,
)

STATUS_NAMES = {"draft": "مسودة", "posted": "مرحّلة", "cancelled": "ملغية"}
DIFFERENCE_ROWS = 4                                      # أقصى فروق باينة من غير سكرول
PERIODS = (("next", "من بعد آخر فترة"), ("month", "الشهر اللي فات"), ("quarter", "الربع اللي فات"), ("year", "السنة كلها"))
DIFFERENCES = ["حركة سابقة", "من", "لـ", "على المهندس", "كانت", "بقت", "الفرق"]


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


class EngineerCommissionsScreen(EngineerDocumentScreen):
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
    HISTORY_STRETCH = "engineer_name"
    NUMBER = "commission_no"
    NUMBER_TIP = "الرقم الرسمي (EC-2026-00001) بيتاخد مع أول ترحيل — والمسودة ليها رقم مؤقت"
    CARDS = (("revenue", "💰", "الإيراد", "قبل الضريبة وبعد المرتجعات", "#2563EB"),
             ("cost", "📦", "التكلفة", "تكلفة البضاعة والمصروفات", "#B45309"),
             ("profit", "📈", "ربح الفترة", "", "#0E7490"),
             ("percent", "％", "النسبة", "", "#7C3AED"),
             ("total", "✅", "القيمة", "", GREEN))
    BADGES = badges("مرحّلة", "ملغية")
    NEW_BADGE = "جديدة"
    CANCEL_TEXT = "إلغاء الحركة"
    TEXTS = {
        "find_tip": "كل الحركات في نافذة — اختار صف ودوس «اختيار» عشان ينزل في الشاشة (F1)",
        "post_tip": "النسبة بتنزل على حساب المهندس بقيد وبتاخد الرقم الرسمي — وانت بتعدّل = حفظ + ترحيل",
        "unpost_tip": "القيد بيتمسح والحركة بترجع مسودة برقمها، والفترة بتفضل محجوزة",
        "not_draft": "الحركة دي مابقتش مسودة — الشاشة اتحدّثت بآخر حالة.",
        "unpost_ask": "قيد الحركة {name} هيتشال من حساب المهندس، والحركة هترجع مسودة برقمها وتفضل حاجزة الفترة. تكمّل؟",
        "unposted": "الحركة {name} رجعت مسودة.",
        "cancel_ask": "الحركة {name} هتبقى «ملغية» ورقمها هيفضل، والفترة هتفضى. مفيش رجوع بعدها. تكمّل؟",
        "delete_ask": "تمسح «{name}»؟ الفترة هتفضى.",
        "closed": "🔒 السنة المالية {year} مقفولة — الحركة دي ماتتغيّرش.",
        "posted_by": "✔ اترحّلت بواسطة {user} — {at}",
        "exported": "اتصدّر {n:,} حركة.",
        "history_error": "تعذّر تحميل حركات الأمر",
    }

    def __init__(self, commissions: EngineerCommissionService | None = None, parent: QWidget | None = None) -> None:
        self._orders: list[dict[str, Any]] = []
        self._result: dict[str, Any] | None = None               # الأرقام اللي على الشاشة (بتتبعت مع الترحيل للمقارنة)
        self._error = ""
        super().__init__(commissions or EngineerCommissionService(), parent)

    def document_label(self, row: dict[str, Any]) -> str:
        return label(row)

    def documents(self, **filters: Any) -> list[dict[str, Any]]:
        return self.service.list_commissions(None, None, **filters)

    def history_filter(self) -> dict[str, Any] | None:
        project_id = self.order.currentData()
        return None if project_id is None else {"project_id": project_id}

    def search_dialog(self) -> type[ExpenseSearchDialog]:
        return CommissionSearchDialog

    def cancel_document(self, record_id: int, version: int | None) -> None:
        self.service.cancel_commission(record_id, version)

    def delete_document(self, record_id: int, version: int | None) -> None:
        self.service.delete_commission(record_id, version)

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        both, right, left = self._halves()
        self._common_fields()
        self.engineer.value_changed.connect(self._on_engineer)
        self.order = LookupEdit("اختار المهندس الأول")
        self.order.value_changed.connect(self._on_order)
        self.order_find = self._lookup_button(self._find_order, "اختار أمر من أوامر المهندس")
        self.date_from, self.date_to, self.date_edit = (self._date_field() for _n in range(3))
        self.date_edit.setToolTip("تاريخ القيد (غير الفترة)")
        self.note_edit = QLineEdit()
        self.note_edit.setMaxLength(500)
        self.note_edit.setPlaceholderText("اختياري")
        self.quick_buttons = self._chips(PERIODS, self._quick_period)
        for widget in (self.number_edit, self.engineer, self.order, self.date_from, self.date_to, self.date_edit, self.note_edit):
            widget.setMinimumHeight(ROW_HEIGHT)

        right.addRow("رقم الحركة", row_of((self.number_edit, 1), self.status_label))
        right.addRow("المهندس *", row_of((self.engineer, 1), self.engineer_find))
        right.addRow("أمر التوريد *", row_of((self.order, 1), self.order_find))
        left.addRow("الفترة *", row_of("من", (self.date_from, 1), "لـ", (self.date_to, 1)))
        chips = row_of(*self.quick_buttons.values())
        chips.addStretch(1)
        left.addRow("", chips)
        left.addRow("تاريخ الحركة", row_of((self.date_edit, 2), "ملاحظات", (self.note_edit, 3)))
        self.rate_label = QLabel("")
        self.rate_label.setStyleSheet(PLAIN)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(14, 20, 14, 12)
        layout.setSpacing(ROW_GAP)
        layout.addLayout(both)
        layout.addLayout(row_of((self.rate_label, 1), self.state_label))

    def _build_tabs(self) -> QTabWidget:
        self.why_label, self.balance_label, self.order_note, self.entry_label = (
            note_label(style) for style in (PLAIN, INFO, INFO, PLAIN))
        self.difference_table = table(DIFFERENCES, DIFFERENCES.index("على المهندس"))
        self.entry_table = table(ENTRY)
        history = self._history_table("كل الحركات على أمر التوريد ده — دبل كليك يفتح الحركة")
        return self._tab_widget(
            (tab_page((self.why_label, 0), (self.difference_table, 0), (self.balance_label, 0), (self.order_note, 0), (QWidget(), 1)),
             "💡 التوضيح والفروق"),
            (tab_page((self.entry_table, 1), (self.entry_label, 0)), "📒 القيد"), (tab_page((history, 1)), "🗓 حركات الأمر"))

    # ---- الاختيارات -----------------------------------------------------------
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

    def _on_engineer(self, engineer_id: Any) -> None:
        if self._filling:
            return
        self._read(self._set_orders, engineer_id)
        self._sync_inputs()
        self._changed()

    def _on_order(self, project_id: Any) -> None:
        if self._filling:
            return
        if project_id is not None:
            self._quick_period("next")
        self._changed()

    def _sync_inputs(self) -> None:
        on = self.mode in EDITING and self.engineer.currentData() is not None
        self.order.setEnabled(on)
        self.order_find.setEnabled(on)
        for key, button in self.quick_buttons.items():
            button.setEnabled(self.mode in EDITING and (key != "next" or self.order.currentData() is not None))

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
        return self._date_of(self.date_from), self._date_of(self.date_to)

    def set_period(self, start: dt.date, end: dt.date) -> None:
        self._set_date(self.date_from, start)
        self._set_date(self.date_to, end)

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

    def _update_side(self) -> None:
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
        colors = {key: color for key, _i, _t, _n, color in self.CARDS}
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
            tint_card(self.cards[key], colors[key])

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
        if error or r is None:
            text = "القيد بيظهر بعد الحساب."
        elif status == "cancelled":
            text = "الحركة ملغية ومالهاش قيد، وفترتها فضيت."
        elif not lines:
            text = "القيمة صفر: الحركة من غير قيد، وبتحجز الفترة."
        else:
            text = "القيد المترحّل" if status == "posted" else "القيد اللي هيتعمل لما يترحّل"
        self._set_entry(lines, text, error)

    # ---- الأوضاع ----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.engineer, self.engineer_find, self.date_from, self.date_to, self.date_edit, self.note_edit]

    # ---- الترحيل / إلغاء الترحيل / الإلغاء ------------------------------------------------
    def _post_question(self, r: dict[str, Any]) -> str:
        lines = [f"«{s['name']}»: {ltr(money(abs(s['amount'])))} {'تنزل له' if s['amount'] > 0 else 'تتخصم من رصيده'}"
                 for s in r["shares"] if s["amount"]] or ["القيمة صفر: من غير قيد، والفترة هتتحجز."]
        return "\n".join(["ترحيل نسبة " + ltr(r["project_code"]) + f" من {day(r['date_from'])} لـ {day(r['date_to'])}:", *lines,
                          "", "تكمّل؟"])

    def post_document(self) -> None:
        if not self.valid_document_dates():
            return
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

    # ---- العرض ---------------------------------------------------------------------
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
    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_commission(int(record_id))

    def _fill(self, rec: dict | None) -> None:
        """الخانات من حركة محفوظة أو فاضية (من غير حساب مع كل خانة)."""
        self._filling = True
        try:
            self._engineers = self.service.engineers()
            engineer_id = rec["engineer_id"] if rec else None
            self._set_engineers(engineer_id)
            self._set_orders(engineer_id, rec["project_id"] if rec else None, rec)
            today = self.today()
            self.set_period(*((rec["date_from"], rec["date_to"]) if rec else (today.replace(month=1, day=1), today)))
            self._set_date(self.date_edit, rec["commission_date"] if rec else None)
            self.note_edit.setText((rec or {}).get("notes") or "")
            self._set_number(rec)
        finally:
            self._filling = False

    def collect(self) -> dict:
        if self._timer.isActive():                               # اللي بيتبعت = اللي على الشاشة
            self._refresh_side()
        start, end = self.period()
        return {"project_id": self.order.currentData(), "engineer_id": self.engineer.currentData(), "date_from": start,
                "date_to": end, "commission_date": self._date_of(self.date_edit), "notes": self.note_edit.text(),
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
