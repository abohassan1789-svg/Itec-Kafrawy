"""شاشة «مهندسين المبيعات» (المرحلة 12ب) — بعرض الشاشة كلها زي «الموظفين» وبالكروت (طلب المستخدم 2026-12-23).

```
┌ [مهندس جديد][🔍 بحث (F1)][تعديل][حفظ][حذف][إلغاء][تحديث][إيقاف / تفعيل][تصدير إكسل][خروج]     (عرض) ┐
│ [👷 عدد المهندسين]   [💰 إجمالي المستحق لهم]   [💵 المدفوع لهم]   [⏳ المتبقي لهم]                     │
├──────────────────────────────────────────┬───────────────────────────────────────────────────────┤
│ ┌ بيانات المهندس ┐ الكود · الاسم* · …     │ ┌ البحث والتسجيل ┐ 🔍 الكود أو الاسم أو الهاتف            │
│ ┌ رصيد أول المدة ┐ المبلغ [له][عليه] · …  │   [الكل][نشط][موقوف][ليه فلوس]                          │
│ ┌ أوامر التوريد على المهندس ┐ بنسبة كل أمر │   الكود│المهندس│الهاتف│الأوامر│المستحق│المدفوع│المتبقي│الحالة │
└──────────────────────────────────────────┴───────────────────────────────────────────────────────┘
```
* الكروت على كل المهندسين (الفلتر والبحث مابيغيّروهاش) · الأرقام من القيود المترحّلة.
* «بحث» أو F1 ← نافذة بالكود والاسم والهاتف، والاختيار بيفتح بيانات المهندس.
* القيد بيترحّل لوحده مع الحفظ (``SalesEngineerService``) — السطر اللي تحت الرصيد بيقول هيبقى إيه.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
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
from app.services.project_service import COMMISSION_BASES, STATUS_NAMES
from app.services.sales_engineer_service import SIDES, SalesEngineerService
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen, align_form_right
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import BORDER_CARD, BORDER_INPUT, GREEN, RED_DARK, ROW_ALT, TEXT, TEXT_MUTED
from app.ui.screens.projects_screen import CHIP_STYLE, STATUS_COLORS

LABEL_WIDTH = 100
SIDE_COLORS = {"cr": GREEN, "dr": RED_DARK}
ORANGE = "#B45309"
STATUS_CHIPS = (("all", "الكل"), ("active", "نشط"), ("stopped", "موقوف"), ("owed", "ليه فلوس"))
# (المفتاح في الإجماليات، الأيقونة، العنوان، السطر الصغير، اللون)
CARDS = (("count", "👷", "عدد المهندسين", "", "#0E7490"),
         ("due", "💰", "إجمالي المستحق لهم", "رصيد أول المدة + النسب المصروفة", GREEN),
         ("paid", "💵", "المدفوع لهم", "من الخزن والبنوك", "#2563EB"),
         ("left", "⏳", "المتبقي لهم", "المستحق ناقص المدفوع", ORANGE))
OPENING, PAYABLE = "أرصدة افتتاحية", "مستحقات مهندسين المبيعات"


def _side_style(color: str) -> str:
    return (f"QPushButton {{ background:#FFFFFF; color:{TEXT}; border:1px solid {BORDER_INPUT}; border-radius:7px; "
            "padding:6px 18px; min-height:26px; font-weight:800; }"
            f"QPushButton:checked {{ background:{color}; color:#FFFFFF; border-color:{color}; }}"
            f"QPushButton:disabled:!checked {{ background:{ROW_ALT}; color:{TEXT_MUTED}; }}")


def _money(value: Any) -> str:
    return f"{value:,.2f}"


class SummaryCard(QFrame):
    """كارت ملخص: شريط لون على اليمين · العنوان · الرقم · سطر صغير."""

    def __init__(self, icon: str, title: str, note: str, color: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self.setStyleSheet(f"QFrame#card {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; border-radius:9px; }}")
        strip = QFrame()
        strip.setFixedWidth(5)
        strip.setStyleSheet(f"background:{color}; border-radius:2px;")
        self.number, self.note = QLabel(""), QLabel(note)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        for label, style in ((QLabel(f"{icon}  {title}"), f"color:{TEXT}; font-weight:800; font-size:14px;"),
                             (self.number, f"color:{color}; font-weight:900; font-size:25px;"),
                             (self.note, f"color:{TEXT_MUTED}; font-weight:700; font-size:12px;")):
            label.setStyleSheet(style + "background:transparent; border:none;")
            label.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
            texts.addWidget(label)
        row = QHBoxLayout(self)
        row.setContentsMargins(7, 8, 12, 8)
        row.setSpacing(10)
        row.addWidget(strip)
        row.addLayout(texts, 1)


class SalesEngineersScreen(BaseScreen):
    MODULE = "sales"
    TARGET = "sales_engineers"
    TITLE = "مهندسين المبيعات"
    ICON = "👷"
    FORM_TITLE = "بيانات المهندس"
    NEW_TEXT = "مهندس جديد"
    SEARCH_PLACEHOLDER = "🔍 الكود أو الاسم أو رقم الهاتف… (F1)"
    COLUMNS = [("code", "الكود"), ("name_ar", "المهندس"), ("phone", "الهاتف"), ("orders", "الأوامر"),
               ("due", "المستحق له"), ("paid", "المدفوع له"), ("left", "المتبقي له"), ("is_active", "الحالة")]
    EXPORT_COLUMNS = [*COLUMNS[:3], ("address", "العنوان"), ("opening_balance", "رصيد أول المدة"),
                      ("opening_date", "تاريخ الرصيد"), *COLUMNS[3:]]
    ORDER_COLUMNS = [("code", "رقم الأمر"), ("name", "المشروع"), ("commission_percent", "النسبة"),
                     ("commission_basis", "محسوبة على"), ("status", "الحالة")]
    LOOKUP_COLUMNS = [("code", "الكود"), ("lookup_name", "اسم المهندس"), ("phone", "رقم الهاتف")]
    FORM_STRETCH, LIST_STRETCH = 10, 12
    EXIT_LAST = True

    def __init__(self, engineers: SalesEngineerService | None = None, parent: QWidget | None = None) -> None:
        self.engineers = engineers or SalesEngineerService()
        self.status = "all"
        super().__init__(parent)
        self.mode_badge.setMinimumWidth(76)
        if self.table.rows:
            self.table.select_index(0)

    # ---- البناء ------------------------------------------------------------
    def _build_ui(self) -> None:
        super()._build_ui()
        row = QHBoxLayout()
        row.setSpacing(10)
        self.cards: dict[str, SummaryCard] = {}
        for key, icon, title, note, color in CARDS:
            self.cards[key] = SummaryCard(icon, title, note, color)
            row.addWidget(self.cards[key], 1)
        self.layout().insertLayout(1, row)                # تحت شريط الأزرار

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
        self.opening_date = DateEdit()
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

    def _build_orders(self) -> QGroupBox:
        box = QGroupBox("أوامر التوريد على المهندس")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(10, 16, 10, 8)
        self.orders_table = DataTable(self.ORDER_COLUMNS, formatter=self._format_order)
        self.orders_table.setMinimumHeight(170)
        layout.addWidget(self.orders_table)
        return box

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        opening = self._build_opening()
        align_form_right(opening)
        holder = QWidget()
        right = QVBoxLayout(holder)
        right.setContentsMargins(0, 0, 4, 0)
        right.setSpacing(8)
        right.addWidget(form_box)
        right.addWidget(opening)
        right.addWidget(self._build_orders(), 1)          # بيملا الباقي ← مفيش فراغ
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(holder)
        content.addWidget(scroll, self.FORM_STRETCH)      # RTL: أول عنصر = يمين
        content.addWidget(list_box, self.LIST_STRETCH)

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        row = QHBoxLayout()
        row.setSpacing(6)
        self.status_buttons = QButtonGroup(self)
        self.status_buttons.setExclusive(True)
        for key, text in STATUS_CHIPS:
            chip = QPushButton(text)
            chip.setCheckable(True)
            chip.setChecked(key == "all")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setStyleSheet(CHIP_STYLE)
            chip.setProperty("status", key)
            self.status_buttons.addButton(chip)
            row.addWidget(chip)
        self.status_buttons.buttonClicked.connect(self._on_status)
        row.addStretch(1)
        layout.addLayout(row)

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
        for chip in self.status_buttons.buttons():
            chip.setEnabled(self.mode not in EDITING)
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

    # ---- القايمة والكروت -----------------------------------------------------
    def _on_status(self, chip: QPushButton) -> None:
        self.status = chip.property("status")
        self.refresh_list()
        if self.current_id is not None and not self.table.select_id(self.current_id):
            self.show_empty()                             # المعروض اتخفى بالفلتر

    def fetch_rows(self, keyword: str) -> list[dict]:
        result = self.engineers.overview(keyword, self.status)
        self._show_cards(result["totals"])
        return result["rows"]

    def _show_cards(self, totals: dict) -> None:
        self.cards["count"].number.setText(str(totals["count"]))
        self.cards["count"].note.setText(f"{totals['active']} نشط · {totals['stopped']} موقوف")
        for key in ("due", "paid", "left"):
            self.cards[key].number.setText(_money(totals[key]))

    def refresh_list(self) -> None:
        super().refresh_list()
        rows = self.table.rows
        active = sum(1 for r in rows if r["is_active"])
        self.count_label.setText(f"عدد المهندسين: {len(rows)} · نشط {active} · موقوف {len(rows) - active}")
        for r, row in enumerate(rows):
            left = ORANGE if row["left"] > 0 else RED_DARK if row["left"] < 0 else TEXT_MUTED
            self._tint(self.table, r, "left", left)
            self._tint(self.table, r, "is_active", STATUS_COLORS["open"] if row["is_active"] else RED_DARK)
        self.table.resizeColumnToContents([k for k, _t in self.COLUMNS].index("left"))       # البولد مايتقصّش

    @staticmethod
    def _tint(table: DataTable, row: int, key: str, color: str) -> None:
        item = table.item(row, [k for k, _t in table.columns].index(key))
        item.setForeground(QColor(color))
        font = item.font()
        font.setBold(True)
        item.setFont(font)

    def lookup_rows(self) -> list[dict]:
        return [{**r, "lookup_name": r["name_ar"] if r["is_active"] else f"{r['name_ar']} (موقوف)"}
                for r in self.engineers.list_engineers()]

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if key == "opening_balance":
            return f"{abs(value):,.2f} {SIDES['cr' if value > 0 else 'dr']}" if value else ""
        if key == "opening_date":
            return f"{value:%d/%m/%Y}" if value and row.get("opening_balance") else ""
        if key == "is_active":
            return "نشط" if value else "موقوف"
        if key in ("due", "paid", "left"):
            return f"⁦{_money(value)}⁩"
        if key == "orders":
            return str(value)
        return value or ""

    # ---- أوامر المهندس -------------------------------------------------------
    @staticmethod
    def _format_order(key: str, value: Any, _row: dict) -> str:
        if key == "commission_percent":
            return f"⁦{value} %⁩" if value else "لسه"
        if key == "commission_basis":
            return COMMISSION_BASES[value]
        if key == "status":
            return STATUS_NAMES[value]
        return value or ""

    def _show_orders(self, engineer_id: int) -> None:
        rows = self.engineers.engineer_orders(engineer_id)
        self.orders_table.set_rows(rows)
        for r, row in enumerate(rows):
            self._tint(self.orders_table, r, "status", STATUS_COLORS[row["status"]])

    # ---- البيانات ----------------------------------------------------------
    def fetch_record(self, record_id: Any) -> dict | None:
        record = self.engineers.get_engineer(int(record_id))
        if record is not None:
            self._show_orders(record["id"])
        return record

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
        self.orders_table.set_rows([])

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
        self.refresh_screen()
        messages.info(self, "تم", "تم تفعيل المهندس." if active else
                      "تم إيقاف المهندس (مش هيتختار في أي حركة جديدة).")
