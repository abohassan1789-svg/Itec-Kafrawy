"""شاشة «سداد مهندسين المبيعات» (المرحلة 12ب، البند 9) — النموذج 1 «زي شاشة صرف النسب» (اختيار المستخدم 2026-12-23).

```
┌ [🔍 بحث][سداد جديد][تعديل][حفظ مسودة][ترحيل ✔][إلغاء الترحيل][حذف][تراجع][تحديث][تصدير إكسل][خروج]  (عرض) ┐
│ ┌ السداد ─────────────────────────────────────────────────────────────────────────────┐ │
│ │ رقم السداد (الحالة)               │ مبلغ الدفعة · [كل المتبقي][نص المتبقي]                │ │
│ │ المهندس 🔍                        │ التاريخ · المرجع (رقم الإيصال أو التحويل)             │ │
│ │ من [خزنة|بنك] 🔍                  │ البيان                                                │ │
│ └───────────────────────────────────────────────────────────────────────────────────┘ │
│ [💰 المستحق له] [✔ اتسدد قبل كده] [⏳ المتبقي له] [💵 الدفعة] [📌 الباقي بعد الدفعة]                │
│ ⚠️ التنبيه (أكبر من المتبقي · الخزنة مش مكفية · مسودة تانية لنفس المهندس)                      │
│ [💡 حساب المهندس][📒 القيد][🗓 سداده قبل كده]                                               │
└──────────────────────────────────────────────────────────────────────────────────────┘
```
* الأرقام والتنبيهات كلها من ``EngineerPaymentService.figures`` وبتتحسب مع كل تغيير.
* الترحيل بسؤال فيه كام ولمين ومنين ومعاه التنبيهات، والأرقام اللي وافق عليها بتتبعت مع الترحيل: لو جهاز تاني دفع له في
  الوقت ده ← سؤال تاني بالرقم الجديد (``PaymentWarnings``) قبل ما أي فلوس تتسجل.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QGroupBox, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget

from app.services.engineer_payment_service import EngineerPaymentService, PaymentWarnings, label, warnings
from app.services.errors import BusinessError, ConcurrentEditError
from app.ui.common import messages
from app.ui.common.base_screen import EDITING
from app.ui.common.data_table import default_format
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import GREEN
from app.ui.screens.engineer_document_screen import (
    ENTRY,
    OK_NOTE,
    ORANGE,
    PLAIN,
    RED,
    STATUS_COLORS,
    EngineerDocumentScreen,
    badges,
    balance_text,
    cards_row,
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
from app.ui.screens.sales_engineers_screen import _side_style
from app.ui.screens.vouchers_screen import BAD, BLUE, MUTED, OK_COLOR, ROW_GAP, ROW_HEIGHT, _num_item, _text_item

STATUS_NAMES = {"draft": "مسودة", "posted": "مرحّل", "cancelled": "ملغي"}
KINDS = (("treasury", "خزنة"), ("bank", "بنك"))
QUICK = (("all", "كل المتبقي"), ("half", "نص المتبقي"))
CASH_CARDS = (("before", "🗄", "رصيد الخزنة / البنك", "", "#0E7490"), ("after", "📌", "الرصيد بعد الدفعة", "", GREEN))
MOVEMENTS = ["الحركة", "التاريخ", "أمر التوريد", "المستحق", "اتسدد منها", "من الدفعة دي", "الباقي"]


class EngineerPaymentsScreen(EngineerDocumentScreen):
    TARGET = "engineer_payments"
    TITLE = "سداد مهندسين المبيعات"
    ICON = "💵"
    FORM_TITLE = "السداد"
    NEW_TEXT = "سداد جديد"
    COLUMNS = [("label", "رقم السداد"), ("payment_date", "التاريخ"), ("engineer_name", "المهندس"), ("source_name", "من"),
               ("reference_no", "المرجع"), ("description", "البيان"), ("amount", "المبلغ"), ("status", "الحالة")]
    EXPORT_COLUMNS = COLUMNS
    HISTORY_COLUMNS = [c for c in COLUMNS if c[0] != "engineer_name"]
    HISTORY_STRETCH = "description"
    NUMBER = "payment_no"
    NUMBER_TIP = "الرقم الرسمي (EP-2026-00001) بيتاخد مع أول ترحيل — والمسودة ليها رقم مؤقت"
    CARDS = (("due", "💰", "المستحق له", "أول المدة والنسب المصروفة", "#2563EB"),
             ("paid", "✔", "اتسدد قبل كده", "", "#0E7490"),
             ("left", "⏳", "المتبقي له", "", "#B45309"),
             ("amount", "💵", "الدفعة", "", GREEN),
             ("after", "📌", "الباقي بعد الدفعة", "", "#7C3AED"))
    BADGES = badges("مرحّل", "ملغي")
    NEW_BADGE = "جديد"
    CANCEL_TEXT = "إلغاء السداد"
    TEXTS = {
        "find_tip": "كل السداد في نافذة — اختار صف ودوس «اختيار» عشان ينزل في الشاشة (F1)",
        "post_tip": "الدفعة بتخرج من الخزنة أو البنك وبتنزل على حساب المهندس بقيد، وبتاخد الرقم الرسمي — وانت بتعدّل = حفظ + ترحيل",
        "unpost_tip": "القيد بيتمسح والفلوس بترجع لرصيد الخزنة وللمتبقي، والسداد بيرجع مسودة برقمه",
        "not_draft": "السداد ده مابقاش مسودة — الشاشة اتحدّثت بآخر حالة.",
        "unpost_ask": "قيد السداد {name} هيتشال: المبلغ هيرجع لرصيد الخزنة أو البنك وللمتبقي للمهندس، والسداد هيرجع مسودة برقمه. تكمّل؟",
        "unposted": "السداد {name} رجع مسودة.",
        "cancel_ask": "السداد {name} هيبقى «ملغي» ورقمه هيفضل. مفيش رجوع بعدها. تكمّل؟",
        "delete_ask": "تمسح «{name}»؟",
        "closed": "🔒 السنة المالية {year} مقفولة — السداد ده مايتغيّرش.",
        "posted_by": "✔ اترحّل بواسطة {user} — {at}",
        "exported": "اتصدّر {n:,} سداد.",
        "history_error": "تعذّر تحميل سداد المهندس",
    }

    def __init__(self, payments: EngineerPaymentService | None = None, parent: QWidget | None = None) -> None:
        self._sources: dict[str, list[dict[str, Any]]] = {"treasury": [], "bank": []}
        self._figures: dict[str, Any] | None = None              # اللي على الشاشة (بتتبعت مع الترحيل = اللي وافق عليه)
        self._error = ""                                         # السبب اللي مانع الترحيل
        super().__init__(payments or EngineerPaymentService(), parent)

    def document_label(self, row: dict[str, Any]) -> str:
        return label(row)

    def documents(self, **filters: Any) -> list[dict[str, Any]]:
        return self.service.list_payments(None, None, **filters)

    def history_filter(self) -> dict[str, Any] | None:
        engineer_id = self.engineer.currentData()
        return None if engineer_id is None else {"engineer_id": engineer_id}

    def search_dialog(self) -> type[ExpenseSearchDialog]:
        return PaymentSearchDialog

    def cancel_document(self, record_id: int, version: int | None) -> None:
        self.service.cancel_payment(record_id, version)

    def delete_document(self, record_id: int, version: int | None) -> None:
        self.service.delete_payment(record_id, version)

    # ---- البناء ------------------------------------------------------------
    def build_form(self, box: QGroupBox) -> None:
        both, right, left = self._halves()
        self._common_fields()
        self.engineer.value_changed.connect(self._changed)
        self.kind_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        for key, text in KINDS:
            self.kind_buttons[key] = button = QPushButton(text)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(_side_style(GREEN))
            button.clicked.connect(lambda _c=False, k=key: self._on_kind(k))
            group.addButton(button)
        self.source = LookupEdit("اختار الخزنة… *")
        self.source.value_changed.connect(self._changed)
        self.source_find = self._lookup_button(self._find_source, "كل الخزن والبنوك في قايمة واحدة")
        self.amount_edit = QLineEdit()
        self.amount_edit.setLayoutDirection(Qt.LeftToRight)
        self.amount_edit.setPlaceholderText("0.00")
        self.amount_edit.setStyleSheet("QLineEdit { font-size:17px; font-weight:800; }")
        self.amount_edit.textChanged.connect(self._changed)
        self.quick_buttons = self._chips(QUICK, self._quick_amount)
        self.date_edit = self._date_field()
        self.reference_edit, self.description_edit = QLineEdit(), QLineEdit()
        self.reference_edit.setMaxLength(40)
        self.description_edit.setMaxLength(500)
        self.description_edit.setPlaceholderText("اختياري")
        for widget in (self.number_edit, self.engineer, self.source, self.amount_edit, self.date_edit, self.reference_edit,
                       self.description_edit, *self.kind_buttons.values()):
            widget.setMinimumHeight(ROW_HEIGHT)
        right.addRow("رقم السداد", row_of((self.number_edit, 1), self.status_label))
        right.addRow("المهندس *", row_of((self.engineer, 1), self.engineer_find))
        right.addRow("من *", row_of(*self.kind_buttons.values(), (self.source, 1), self.source_find))
        amounts = row_of((self.amount_edit, 1), *self.quick_buttons.values())
        amounts.addStretch(1)
        left.addRow("مبلغ الدفعة *", amounts)
        left.addRow("التاريخ *", row_of((self.date_edit, 2), "المرجع", (self.reference_edit, 3)))
        left.addRow("البيان", self.description_edit)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(14, 20, 14, 12)
        layout.setSpacing(ROW_GAP)
        layout.addLayout(both)
        layout.addWidget(self.state_label)

    def _under_cards(self) -> list[QWidget]:
        self.warn_label = note_label()
        return [self.warn_label]

    def _build_tabs(self) -> QTabWidget:
        self.movement_table = table(MOVEMENTS, MOVEMENTS.index("أمر التوريد"))
        self.movement_note = note_label()
        self.entry_table, self.entry_label = table(ENTRY), note_label()
        self.entry_table.setFixedHeight(self.entry_table.horizontalHeader().sizeHint().height() + 2 * 28 + 8)       # سطرين دايماً
        cash, self.cash_cards = cards_row(CASH_CARDS)
        history = self._history_table("كل سداد المهندس ده — دبل كليك يفتح السداد")
        return self._tab_widget(
            (tab_page((self.movement_table, 1), (self.movement_note, 0)), "💡 حساب المهندس"),
            (tab_page((self.entry_table, 0), (self.entry_label, 0), (cash, 0), (QWidget(), 1)), "📒 القيد"),
            (tab_page((history, 1)), "🗓 سداده قبل كده"))

    # ---- الاختيارات -----------------------------------------------------------
    def _kind(self) -> str:
        return "bank" if self.kind_buttons["bank"].isChecked() else "treasury"

    def _source_text(self, row: dict[str, Any]) -> str:
        return f"{row['name_ar']} — {row['code']}"

    def _set_source(self, kind: str, value: int | None, record: dict | None = None) -> None:
        self.kind_buttons[kind].setChecked(True)
        missing = f"{record['source_name']} — {record['source_code']}" if record else None     # اتوقفت بعد السداد
        self.source.set_items([(r["id"], r["code"], self._source_text(r)) for r in self._sources[kind]], value, missing,
                              placeholder="اختار الخزنة… *" if kind == "treasury" else "اختار البنك… *")
        self.reference_edit.setPlaceholderText("رقم الإيصال (اختياري)" if kind == "treasury" else "رقم التحويل (اختياري)")

    def _first_source(self, kind: str) -> int | None:
        return next((r["id"] for r in self._sources[kind]), None)

    def _on_kind(self, kind: str) -> None:
        self._set_source(kind, self._first_source(kind))
        self._changed()

    def _sync_inputs(self) -> None:
        on = self.mode in EDITING and bool(self._figures) and (self._figures["left"] or 0) > 0
        for button in self.quick_buttons.values():
            button.setEnabled(on)

    def _find_engineer(self) -> None:
        rows = [{**e, "state": "نشط" if e["is_active"] else "موقوف", "due": money(e["due"]), "paid": money(e["paid"]),
                 "left": balance_text(e["left"])} for e in self._engineers]
        picked = self._pick("مهندسين المبيعات", [("code", "الكود"), ("name_ar", "المهندس"), ("due", "المستحق"), ("paid", "اتسدد"),
                                                 ("left", "المتبقي"), ("state", "الحالة")], rows)
        if picked is not None:
            self.engineer.set_value(picked)

    def _find_source(self) -> None:
        rows = [{**r, "id": f"{kind}:{r['id']}", "kind": name} for kind, name in KINDS for r in self._sources[kind]]
        picked = self._pick("الخزن والبنوك", [("kind", "النوع"), ("code", "الكود"), ("name_ar", "الاسم")], rows)
        if picked is not None:
            kind, _sep, source_id = str(picked).partition(":")
            self._set_source(kind, int(source_id))
            self._changed()

    def _quick_amount(self, key: str) -> None:
        self._timer.stop()
        self._refresh_side()                                     # المتبقي بتاع المهندس اللي قدامه دلوقتي
        left = (self._figures or {}).get("left") or Decimal(0)
        if left > 0:
            value = left if key == "all" else (left / 2).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            self.amount_edit.setText(money(value))

    # ---- الأرقام -------------------------------------------------------------------
    def _update_side(self) -> None:
        """الكروت والتنبيه وحساب المهندس والقيد من نفس الأرقام."""
        self._timer.stop()
        record = self.current_record if self.mode not in EDITING else None
        status = (record or {}).get("status") or ("draft" if self.mode in EDITING else None)
        figures, moves, entry, self._error, broken = None, [], [], "", ""
        try:
            data = self._values() if self.mode in EDITING else record
            if data:
                figures = self.service.figures(data, self.current_id)
                if figures["due"] is not None:
                    moves = self.service.movements(data["engineer_id"], figures["amount"] if status != "cancelled" else Decimal(0),
                                                   self.current_id)
                if status != "cancelled":
                    entry = self._entry(data, status)
        except Exception as exc:  # noqa: BLE001 - قطع الاتصال مثلاً: يتقال بدل ما الأرقام القديمة تفضل
            figures, moves, entry, broken = None, [], [], messages.error_text(exc)
        self._figures = figures
        self._error = broken or self._error
        self._show_cards(figures, status)
        self._show_warning(figures, status, bool(broken))
        self._show_movements(moves, figures)
        self._set_entry(entry, "القيد المترحّل" if status == "posted" else "القيد اللي هيتعمل لما يترحّل" if entry else
                        "السداد ملغي ومالوش قيد." if status == "cancelled" else "القيد بيظهر بعد ما تكمّل البيانات.")
        self._sync_inputs()
        self._refresh_history()

    def _entry(self, data: dict[str, Any], status: str | None) -> list[dict[str, Any]]:
        """سطور القيد، ولو البيانات ناقصة أو غلط ← السبب في ``_error``."""
        if status == "posted":
            return self.service.entry_lines(self.current_id)
        engineer = next((e for e in self._engineers if e["id"] == data["engineer_id"]), None)
        if engineer and not engineer["is_active"]:
            self._error = f"المهندس «{engineer['name_ar']}» موقوف — فعّله الأول من شاشة «مهندسين المبيعات»."
            return []
        try:
            return self.service.preview(data)
        except BusinessError as exc:
            self._error = str(exc)
            return []

    def _show_cards(self, f: dict[str, Any] | None, status: str | None) -> None:
        known = bool(f) and f["due"] is not None
        paying = bool(f) and f["amount"] > 0
        effect = known and paying and status != "cancelled"
        values = {"due": f["due"] if known else None, "paid": f["paid"] if known else None, "left": f["left"] if known else None,
                  "amount": f["amount"] if paying else None, "after": f["after"] if effect else None}
        count = f["payments"] if known else 0
        notes = {"paid": "" if not known else ("مفيش دفعات" if not count else "دفعة واحدة" if count == 1 else "دفعتين" if count == 2
                                                    else f"{count} دفعات" if count < 11 else f"{count:,} دفعة")
                 + (" غير الدفعة دي" if status == "posted" and count else ""),
                 "left": self._side(values["left"], "واخد حقه كله"), "amount": f"من {f['source_name']}" if paying and f["source_name"] else "",
                 "after": self._side(values["after"], "واخد حقه كله", "زيادة، هتبقى عليه" if status != "posted" else "زيادة عليه")}
        colors = {key: color for key, _i, _t, _n, color in self.CARDS}
        for key, value in values.items():
            self.cards[key].number.setText("—" if value is None else signed(value))
            tint_card(self.cards[key], BAD if value is not None and value < 0 else colors[key])
        for key, text in notes.items():
            self.cards[key].note.setText(text)
        cash = {"before": f["source_balance"] if f else None,
                "after": f["source_after"] if f and status != "cancelled" else None}
        for key, value in cash.items():
            self.cash_cards[key].number.setText("—" if value is None else signed(value))
            self.cash_cards[key].note.setText((f or {}).get("source_name") or "")
            tint_card(self.cash_cards[key], BAD if value is not None and value < 0 else CASH_CARDS[key == "after"][4])

    @staticmethod
    def _side(value: Decimal | None, zero: str, minus: str = "عليه") -> str:
        return "" if value is None else "له" if value > 0 else minus if value < 0 else zero

    def _show_warning(self, f: dict[str, Any] | None, status: str | None, broken: bool) -> None:
        if self._error or f is None:
            missing = broken is False and (f is None or any(not x for x in (f["engineer_name"], f["source_name"]))
                                           or self.mode in EDITING and not self.amount_edit.text().strip())
            text = self._error or "اختار سداد من «🔍 بحث» أو دوس «سداد جديد»."
            self.warn_label.setText(text if missing else f"⚠️ {text}")
            self.warn_label.setStyleSheet(PLAIN if missing else RED)
            return
        if status == "cancelled":
            self.warn_label.setText("السداد ده ملغي، ومالوش أثر على أي حساب.")
            self.warn_label.setStyleSheet(PLAIN)
            return
        if status == "posted":
            self.warn_label.setText("✔ اترحّل ونزل على حساب المهندس وخرج من «" + f["source_name"] + "»."
                                    + (f" الزيادة ({signed(f['over'])}) بتتخصم من النسبة الجاية." if f["over"] else ""))
            self.warn_label.setStyleSheet(OK_NOTE)
            return
        lines = warnings(f)
        if f["drafts"]:
            total = sum(d["amount"] for d in f["drafts"])
            lines.append(f"فيه مسودة تانية لنفس المهندس بـ {signed(total)} لسه مااترحّلتش ("
                         + "، ".join(ltr(d["label"]) for d in f["drafts"]) + ").")
        self.warn_label.setText("\n".join(f"⚠️ {x}" for x in lines) or "✔ المبلغ في حدود المتبقي، والرصيد مكفي.")
        self.warn_label.setStyleSheet(RED if f["over"] else ORANGE if lines else OK_NOTE)

    def _show_movements(self, rows: list[dict[str, Any]], f: dict[str, Any] | None) -> None:
        self.movement_table.setRowCount(len(rows))
        for n, r in enumerate(rows):
            for c, text in enumerate(("رصيد أول المدة" if r["opening"] else ltr(r["number"]), day(r["entry_date"]),
                                      f"{ltr(r['order_code'])} — {r['order_name']}" if r["order_code"] else "")):
                self.movement_table.setItem(n, c, _text_item(text))
            self.movement_table.setItem(n, 3, _num_item(signed(r["amount"]), color=BAD if r["amount"] < 0 else None))
            if r["amount"] < 0:
                self.movement_table.setItem(n, 4, _text_item("اتخصمت من الأقدم"))
                for c in (5, 6):
                    self.movement_table.setItem(n, c, _num_item(""))
                continue
            self.movement_table.setItem(n, 4, _num_item(money(r["settled"])))
            self.movement_table.setItem(n, 5, _num_item(money(r["now"]) if r["now"] else "", bold=True, color=BLUE))
            self.movement_table.setItem(n, 6, _num_item(money(r["rest"]) if r["rest"] else "خلصت ✔", bold=True,
                                                        color=None if r["rest"] else OK_COLOR))
        self.movement_note.setText("التوزيع على الأقدم للعرض بس، والدفعة بتنزل على حساب المهندس كله." if rows else
                                   "مفيش حاجة مستحقة على حسابه لسه." if f and f["due"] is not None else "اختار المهندس يظهر حسابه.")

    # ---- الأوضاع ----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.engineer, self.engineer_find, *self.kind_buttons.values(), self.source, self.source_find, self.amount_edit,
                self.date_edit, self.reference_edit, self.description_edit]

    # ---- الترحيل ---------------------------------------------------------------------------
    @staticmethod
    def _post_question(f: dict[str, Any], again: bool = False) -> str:
        head = "الأرصدة اتغيّرت من جهاز تاني دلوقتي.\n" if again else ""
        return (f"{head}ترحيل دفعة {signed(f['amount'])} لـ «{f['engineer_name']}» من «{f['source_name']}»."
                + "".join(f"\n⚠️ {x}" for x in warnings(f)) + "\n\nتكمّل؟")

    def post_document(self) -> None:
        if not self.valid_document_dates():
            return
        if not self.post_button.isEnabled():
            return
        editing = self.mode in EDITING
        payload = self.collect()
        if self._error or self._figures is None:
            messages.warn(self, "تعذّر الترحيل", self._error or "اختار سداد الأول.")
            return
        accepted, again = self._figures, False
        while True:
            if not messages.ask_yes_no(self, "ترحيل", self._post_question(accepted, again)):
                self._refresh_side()
                return
            try:
                if editing:
                    self.current_id = self.service.save_payment(self.current_id, payload, expected_version=self.current_version,
                                                                post=True, accepted=accepted)
                    self.mode = "view"
                else:
                    self.service.post(int(self.current_id), expected_version=self.current_version, accepted=accepted)
            except PaymentWarnings as exc:                       # جهاز تاني دفع له أو سحب من الخزنة ← يوافق على الجديد
                accepted, again = exc.figures, True
                continue
            except ConcurrentEditError as exc:
                if editing:
                    self.on_conflict(exc)
                else:
                    self.report_error("تعذّر الترحيل", exc)
                return
            except Exception as exc:  # noqa: BLE001
                self.report_error("تعذّر الترحيل", exc)
                return
            break
        self._after_action()
        messages.info(self, "تم الترحيل", f"اترحّل السداد برقم {ltr((self.current_record or {}).get('payment_no'))}.")

    # ---- البيانات ----------------------------------------------------------
    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if key == "amount":
            return money(value)
        if key == "status":
            return STATUS_NAMES[value]
        return default_format(key, value, row)

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_payment(int(record_id))

    def _fill(self, rec: dict | None) -> None:
        self._filling = True
        try:
            choices = self.service.choices()
            self._engineers = choices["engineers"]
            self._sources = {kind: choices[kind] for kind, _name in KINDS}
            self._set_engineers(rec["engineer_id"] if rec else None)
            kind = rec["source_kind"] if rec else "treasury"
            self._set_source(kind, rec["source_id"] if rec else self._first_source(kind), rec)
            self.amount_edit.setText(money(rec["amount"]) if rec else "")
            self._set_date(self.date_edit, rec["payment_date"] if rec else None)
            self.reference_edit.setText((rec or {}).get("reference_no") or "")
            self.description_edit.setText((rec or {}).get("description") or "")
            self._set_number(rec)
        finally:
            self._filling = False

    def _values(self) -> dict[str, Any]:
        return {"payment_date": self._date_of(self.date_edit), "engineer_id": self.engineer.currentData(), "source_kind": self._kind(),
                "source_id": self.source.currentData(), "amount": self.amount_edit.text(), "reference_no": self.reference_edit.text(),
                "description": self.description_edit.text()}

    def collect(self) -> dict:
        if self._timer.isActive():                               # اللي بيتوافق عليه = اللي على الشاشة
            self._refresh_side()
        return self._values()

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.service.save_payment(record_id, payload, expected_version=self.current_version)


class PaymentSearchDialog(ExpenseSearchDialog):
    """«🔍 بحث» في سداد المهندسين — نفس نافذة المصروفات بأعمدتها هي."""

    TITLE = EngineerPaymentsScreen.TITLE
    COLUMNS = EngineerPaymentsScreen.COLUMNS
    STRETCH = "description"
    STATUSES = (("الكل", "all"), ("مسودة", "draft"), ("مرحّل", "posted"), ("ملغي", "cancelled"))
    PLACEHOLDER = "🔍 رقم السداد أو المهندس أو الخزنة أو البنك أو المرجع أو البيان…"
    CHOOSE_TIP = "ينزّل السداد المحدد في الشاشة"

    def counts(self, *args: Any) -> dict[str, Any]:
        return self.service.count_payments(*args)

    def rows(self, *args: Any) -> list[dict]:
        return self.service.list_payments(*args, page=self.page)

    def summary(self, c: dict[str, Any]) -> str:
        return (f"{c['total']:,} سداد · مسودة {c['draft']:,} · مرحّل {c['posted']:,} "
                f"({money(c['posted_amount'])} جنيه) · ملغي {c['cancelled']:,}")

    @staticmethod
    def colors(row: dict) -> dict[str, str]:
        out = {"status": STATUS_COLORS[row["status"]], "amount": BLUE}
        return dict.fromkeys(out, MUTED) if row["status"] == "cancelled" else out
