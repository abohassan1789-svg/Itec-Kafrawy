"""شاشة «مهندسين المبيعات» (المرحلة 12ب) — النموذج 1 **من غير القايمة** (اختيار المستخدم 2026-12-23).

```
┌ [مهندس جديد][🔍 بحث (F1)][تعديل][حفظ][حذف][إلغاء][تحديث][إيقاف / تفعيل][تصدير إكسل][خروج]     (عرض) ┐
│              ┌ بيانات المهندس ┐   الكود ENG-001 (لوحده) · الاسم* · رقم الهاتف · العنوان              │
│              ┌ رصيد أول المدة ┐   المبلغ [له][عليه] · التاريخ · القيد اللي هيتسجل                     │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```
* «بحث» أو F1 ← نافذة بالكود والاسم والهاتف، والاختيار بيفتح بيانات المهندس.
* القيد بيترحّل لوحده مع الحفظ (``SalesEngineerService``) — السطر اللي تحت الرصيد بيقول هيبقى إيه.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDateEdit,
    QFormLayout,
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

from app.services.journal_service import parse_money
from app.services.sales_engineer_service import SIDES, SalesEngineerService
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen, align_form_right
from app.ui.common.theme import BORDER_CARD, BORDER_INPUT, GREEN, RED_DARK, ROW_ALT, TEXT, TEXT_MUTED

FORM_WIDTH = 860                     # الخانات ماتتمدّش بعرض الشاشة الكبيرة كله
LABEL_WIDTH = 100
SIDE_COLORS = {"cr": GREEN, "dr": RED_DARK}
OPENING, PAYABLE = "أرصدة افتتاحية", "مستحقات مهندسين المبيعات"


def _side_style(color: str) -> str:
    return (f"QPushButton {{ background:#FFFFFF; color:{TEXT}; border:1px solid {BORDER_INPUT}; border-radius:7px; "
            "padding:6px 18px; min-height:26px; font-weight:800; }"
            f"QPushButton:checked {{ background:{color}; color:#FFFFFF; border-color:{color}; }}"
            f"QPushButton:disabled:!checked {{ background:{ROW_ALT}; color:{TEXT_MUTED}; }}")


class SalesEngineersScreen(BaseScreen):
    MODULE = "sales"
    TARGET = "sales_engineers"
    TITLE = "مهندسين المبيعات"
    ICON = "👷"
    FORM_TITLE = "بيانات المهندس"
    NEW_TEXT = "مهندس جديد"
    COLUMNS = [("code", "الكود"), ("name_ar", "اسم المهندس"), ("phone", "رقم الهاتف"), ("address", "العنوان"),
               ("opening_balance", "رصيد أول المدة"), ("opening_date", "تاريخ الرصيد"), ("is_active", "الحالة")]
    LOOKUP_COLUMNS = [("code", "الكود"), ("lookup_name", "اسم المهندس"), ("phone", "رقم الهاتف")]
    EXIT_LAST = True

    def __init__(self, engineers: SalesEngineerService | None = None, parent: QWidget | None = None) -> None:
        self.engineers = engineers or SalesEngineerService()
        super().__init__(parent)
        self.mode_badge.setMinimumWidth(76)

    # ---- البناء ------------------------------------------------------------
    @staticmethod
    def _form(box: QGroupBox) -> QFormLayout:
        form = QFormLayout(box)
        form.setVerticalSpacing(10)
        form.setHorizontalSpacing(14)
        form.setContentsMargins(16, 20, 16, 14)
        form.setRowWrapPolicy(QFormLayout.DontWrapRows)
        return form

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setMinimumWidth(LABEL_WIDTH)               # الخانات في المجموعتين تبدأ من نفس الخط
        return label

    def build_form(self, box: QGroupBox) -> None:
        form = self._form(box)
        self.code_edit = QLineEdit()
        self.code_edit.setEnabled(False)
        self.code_edit.setLayoutDirection(Qt.LeftToRight)
        self.code_edit.setPlaceholderText("بيتولّد لوحده")
        self.stopped_badge = QLabel("موقوف")
        self.stopped_badge.setStyleSheet(
            f"background:#FEF2F2; color:{RED_DARK}; border:1px solid #FECACA; border-radius:7px; "
            "padding:5px 14px; font-weight:900;")
        self.stopped_badge.hide()
        code_row = QHBoxLayout()
        code_row.setSpacing(8)
        code_row.addWidget(self.code_edit, 1)
        code_row.addWidget(self.stopped_badge)
        self.name_ar = QLineEdit()
        self.name_ar.setMaxLength(200)
        self.phone = QLineEdit()
        self.phone.setMaxLength(30)
        self.phone.setLayoutDirection(Qt.LeftToRight)
        self.address = QLineEdit()
        self.address.setMaxLength(300)
        form.addRow(self._label("كود المهندس"), code_row)
        form.addRow("الاسم *", self.name_ar)
        form.addRow("رقم الهاتف", self.phone)
        form.addRow("العنوان", self.address)

    def _build_opening(self) -> QGroupBox:
        box = QGroupBox("رصيد أول المدة")
        form = self._form(box)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("0.00")
        self.amount.setMaxLength(30)
        self.amount.setLayoutDirection(Qt.LeftToRight)
        self.side_group = QButtonGroup(self)
        self.side_group.setExclusive(True)
        self.side_buttons: dict[str, QPushButton] = {}
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.amount, 1)
        for key, text in SIDES.items():
            button = QPushButton(text)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(_side_style(SIDE_COLORS[key]))
            self.side_buttons[key] = button
            self.side_group.addButton(button)
            row.addWidget(button)
        self.side_buttons["cr"].setChecked(True)
        self.opening_date = QDateEdit()
        self.opening_date.setLayoutDirection(Qt.LeftToRight)     # قبل الشكل: من غيرها Qt بيعكسه لسنة/شهر/يوم
        self.opening_date.setCalendarPopup(True)
        self.opening_date.setDisplayFormat("dd/MM/yyyy")
        self._set_date(None)
        self.entry_note = QLabel("")
        self.entry_note.setWordWrap(True)
        self.entry_note.setStyleSheet(f"background:{ROW_ALT}; color:{TEXT_MUTED}; border:1px solid {BORDER_CARD}; "
                                      "border-radius:7px; padding:8px 12px; font-weight:700;")
        form.addRow(self._label("المبلغ"), row)
        form.addRow("التاريخ", self.opening_date)
        form.addRow(self.entry_note)
        self.amount.textChanged.connect(self._show_entry)
        self.side_group.buttonToggled.connect(self._show_entry)
        return box

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        """الخانات بس في نص الشاشة. القايمة بتاعة الـ Base مخفية: البحث كله من النافذة."""
        list_box.setParent(self)
        list_box.hide()
        opening = self._build_opening()
        align_form_right(opening)
        column = QWidget()
        column.setMaximumWidth(FORM_WIDTH)
        boxes = QVBoxLayout(column)
        boxes.setContentsMargins(0, 0, 0, 0)
        boxes.setSpacing(10)
        boxes.addWidget(form_box)
        boxes.addWidget(opening)
        boxes.addStretch(1)
        holder = QWidget()
        center = QHBoxLayout(holder)
        center.setContentsMargins(0, 0, 0, 0)
        center.addStretch(1)
        center.addWidget(column, 100)
        center.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(holder)
        content.addWidget(scroll, 1)

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.lookup_button = self._button("🔍 بحث (F1)", "refresh", self.open_lookup)
        layout.insertWidget(1, self.lookup_button)
        layout.setSpacing(3)                             # الأزرار كلها تبان على عرض 1000 (أقل عرض للشاشة)
        self.toggle_button = self._button("إيقاف / تفعيل", "toggle", self.toggle_active)
        self.toggle_button.setVisible(self.has_action("edit"))
        layout.addWidget(self.toggle_button)

    def editable_widgets(self) -> list[QWidget]:
        return [self.name_ar, self.phone, self.address, self.amount, self.opening_date, *self.side_buttons.values()]

    def update_extra_buttons(self) -> None:
        self.lookup_button.setEnabled(self.mode not in EDITING)
        self.toggle_button.setEnabled(self.mode == "view" and self.current_id is not None
                                      and self.can("edit") and self.can("save"))
        self._show_entry()

    # ---- القيد -------------------------------------------------------------
    def side(self) -> str:
        return "dr" if self.side_buttons["dr"].isChecked() else "cr"

    def _show_entry(self, *_args: Any) -> None:
        """السطر اللي بيقول القيد إيه (بيتغيّر مع الكتابة)."""
        editing = self.mode in EDITING
        if not editing and self.current_id is None:
            self.entry_note.setText("دوس «بحث» أو F1 واختار مهندس، أو «مهندس جديد».")
            return
        try:
            amount = parse_money(self.amount.text(), "رصيد أول المدة")
        except Exception:  # noqa: BLE001 - لسه بيكتب، والرسالة بتطلع مع الحفظ
            self.entry_note.setText("المبلغ لازم يبقى رقم من غير سالب، والجنب من «له» أو «عليه».")
            return
        if not amount:
            self.entry_note.setText("الرصيد صفر: مفيش قيد هيتسجل." if editing else "الرصيد صفر: مفيش قيد.")
            return
        debit, credit = (OPENING, PAYABLE) if self.side() == "cr" else (PAYABLE, OPENING)
        start = "مع الحفظ القيد بيبقى" if editing else "القيد المسجل"
        self.entry_note.setText(f"{start}: مدين «{debit}»، ودائن «{credit}».")

    # ---- البيانات ----------------------------------------------------------
    def refresh_list(self) -> None:
        """مفيش قايمة في الشاشة (النافذة والإكسل بيجيبوا بياناتهم وقتها)."""

    def fetch_rows(self, keyword: str) -> list[dict]:
        return self.engineers.list_engineers()

    def lookup_rows(self) -> list[dict]:
        return [{**r, "lookup_name": r["name_ar"] if r["is_active"] else f"{r['name_ar']} (موقوف)"}
                for r in self.fetch_rows("")]

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if key == "opening_balance":
            return f"{abs(value):,.2f} {SIDES['cr' if value > 0 else 'dr']}" if value else ""
        if key == "opening_date":
            return f"{value:%d/%m/%Y}" if value and row.get("opening_balance") else ""
        if key == "is_active":
            return "نشط" if value else "موقوف"
        return value or ""

    def export_excel(self) -> None:
        try:
            self.table.set_rows(self.fetch_rows(""))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        super().export_excel()

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.engineers.get_engineer(int(record_id))

    def _set_date(self, value: date | None) -> None:
        value = value or date(date.today().year, 1, 1)
        self.opening_date.setDate(QDate(value.year, value.month, value.day))

    def fill_form(self, record: dict) -> None:
        self.code_edit.setText(record["code"])
        for key in ("name_ar", "phone", "address"):
            getattr(self, key).setText(record.get(key) or "")
        balance = record["opening_balance"]
        self.amount.setText(f"{abs(balance):,.2f}")
        self.side_buttons["dr" if balance < 0 else "cr"].setChecked(True)
        self._set_date(record.get("opening_date"))
        self.stopped_badge.setVisible(not record["is_active"])

    def clear_form(self) -> None:
        for edit in (self.code_edit, self.name_ar, self.phone, self.address, self.amount):
            edit.clear()
        self.side_buttons["cr"].setChecked(True)
        self._set_date(None)
        self.stopped_badge.hide()

    def new_record(self) -> None:
        super().new_record()
        if self.mode != "new":
            return
        try:
            defaults = self.engineers.new_defaults()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تجهيز مهندس جديد", exc)
            self.cancel()
            return
        self.code_edit.setText(f"{defaults['code']} (مقترح)")
        self._set_date(defaults["opening_date"])
        self.name_ar.setFocus()

    def collect(self) -> dict:
        return {"name_ar": self.name_ar.text(), "phone": self.phone.text(), "address": self.address.text(),
                "opening_amount": self.amount.text(), "opening_side": self.side(),
                "opening_date": self.opening_date.date().toPython()}

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.engineers.save_engineer(None if record_id is None else int(record_id), payload,
                                            expected_version=self.current_version)

    def delete_record(self, record_id: Any) -> None:
        self.engineers.delete_engineer(int(record_id), expected_version=self.current_version)

    def toggle_active(self) -> None:
        if self.current_id is None or not self.current_record:
            return
        active = not self.current_record["is_active"]
        if not messages.ask_yes_no(self, "إيقاف / تفعيل", f"عايز {'تفعيل' if active else 'إيقاف'} المهندس "
                                                          f"«{self.current_record['name_ar']}»؟"):
            return
        try:
            self.engineers.set_active(int(self.current_id), active, expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر التنفيذ", exc)
            return
        self.load(self.current_id)
        messages.info(self, "تم", "تم تفعيل المهندس." if active else
                      "تم إيقاف المهندس (مش هيتختار في أي حركة جديدة).")
