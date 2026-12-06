"""نافذة «📂 الفئات» جوه «سجل الأصول الثابتة» (المرحلة 10ب «د» — 2026-12-06، بالاقتراح زي ما اتكتب في ردود المستخدم).

```
┌ [➕ فئة جديدة][✏️ تعديل][💾 حفظ][⏸ إيقاف][🗑 حذف][إلغاء]            الحالة [الكل ▾]          [إغلاق] ┐
│ ┌ الفئات ─────────────────────────────────────────┐ ┌ الفئة ───────────────────────────────┐ │
│ │ الكود · الاسم · حساب الأصل · المجمع · المصروف ·  │ │ الكود FAC-05 · اسم الفئة *                 │ │
│ │ العمر · الطريقة · عدد الأصول · الحالة            │ │ حساب الأصل *: (•) جديد تحت [12 ▾]           │ │
│ │                                                  │ │               ( ) موجود [……] 🔍             │ │
│ │                                                  │ │ مجمع الإهلاك *: (•) جديد تحت [1209 ▾] / موجود │ │
│ │                                                  │ │ مصروف الإهلاك * [5211] 🔍                    │ │
│ │                                                  │ │ العمر (سنين) * · الطريقة · ☑ نشطة             │ │
│ └──────────────────────────────────────────────────┘ └──────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```
* زي «أنواع المصروفات»: الحساب **حساب موجود** أو **يتعمل جديد** باسم الفئة (والمجمع «مجمع إهلاك <الفئة>»).
* حساب الأصل والمجمع بيتحددوا مع الإضافة وبس (ثابتين بعدها) · مصروف الإهلاك بيتغيّر.
* الفئة اللي عليها أصول ماتتمسحش (توقف بس) · بعد أي حفظ الإشارة ``changed`` ← الشاشة بتحدّث قايمة الفئات.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from app.services.asset_category_service import METHODS, AssetCategoryService, accum_name
from app.services.errors import BusinessError, ConcurrentEditError
from app.ui.common import messages
from app.ui.common.data_table import DataTable, default_format
from app.ui.common.lookup_edit import LookupEdit
from app.ui.common.theme import toolbar_button_style
from app.ui.screens.vouchers_screen import LOOKUP_STYLE, MUTED, OK_COLOR, ROW_GAP, ROW_HEIGHT, WARN_STYLE, WHITE_BUTTON

TITLE = "📂 فئات الأصول الثابتة"
COLUMNS = [("code", "الكود"), ("name_ar", "الفئة"), ("asset", "حساب الأصل"), ("accum", "مجمع الإهلاك"),
           ("expense", "مصروف الإهلاك"), ("life", "العمر"), ("method", "الطريقة"), ("asset_count", "أصول"),
           ("status", "الحالة")]
STATUS_FILTERS = (("الكل", "all"), ("نشطة", "active"), ("موقوفة", "inactive"))
VIEW, NEW, EDIT = "view", "new", "edit"
# عرض الأعمدة (آخر عمود «الحالة» بيتمد لو فيه مكان) — الجدول كله يبان من غير سكرول على 1366.
COLUMN_WIDTHS = (62, 100, 124, 124, 106, 46, 58, 46, 56)


def _plain(value: Any) -> str:
    if value in (None, ""):
        return ""
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _acc_text(code: Any, name: Any) -> str:
    return f"{code} — {name}" if code else ""


class _AccountChooser(QWidget):
    """«يتعمل حساب جديد تحت [الأب]» أو «أختار حساب موجود [……] 🔍» — وبعد الإضافة خانة للعرض بس."""

    def __init__(self, title: str, new_text: str, owner: "AssetCategoriesDialog") -> None:
        super().__init__()
        self.title = title
        self.owner = owner
        self.rows: list[dict] = []
        # صفحة 0: الاختيار (فئة جديدة)
        self.chooser = QWidget()
        grid = QVBoxLayout(self.chooser)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.auto = QRadioButton(new_text)
        self.pick = QRadioButton("حساب موجود")
        group = QButtonGroup(self)
        group.addButton(self.auto)
        group.addButton(self.pick)
        self.parent_combo = QComboBox()
        self.parent_combo.setMinimumHeight(ROW_HEIGHT)
        line1 = QHBoxLayout()
        line1.setSpacing(8)
        line1.addWidget(self.auto)
        line1.addWidget(self.parent_combo, 1)
        self.suggest = QLabel("")
        self.suggest.setStyleSheet(f"color:{OK_COLOR}; font-weight:800;")
        self.account_edit = LookupEdit("اكتب كود الحساب أو اسمه…")
        self.account_edit.setMinimumHeight(ROW_HEIGHT)
        self.find = QPushButton("🔍")
        self.find.setFixedSize(34, ROW_HEIGHT)
        self.find.setCursor(Qt.PointingHandCursor)
        self.find.setStyleSheet(LOOKUP_STYLE)
        self.find.setToolTip(f"اختار {title} من الدليل")
        line2 = QHBoxLayout()
        line2.setSpacing(8)
        line2.addWidget(self.pick)
        line2.addWidget(self.account_edit, 1)
        line2.addWidget(self.find)
        grid.addLayout(line1)
        grid.addWidget(self.suggest)
        grid.addLayout(line2)
        # صفحة 1: للعرض (بعد الإضافة)
        self.shown = QLineEdit()
        self.shown.setReadOnly(True)
        self.shown.setMinimumHeight(ROW_HEIGHT)
        layout = QVBoxLayout(self)                                 # المستخبي مابياخدش مساحة
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.chooser)
        layout.addWidget(self.shown)
        self.auto.toggled.connect(self._sync)
        self.find.clicked.connect(self._find)
        self.parent_combo.currentIndexChanged.connect(lambda _i: owner._update_suggestions())

    def set_choices(self, parents: list[dict], accounts: list[dict]) -> None:
        self.rows = accounts
        self.parent_combo.blockSignals(True)
        self.parent_combo.clear()
        for p in parents:
            self.parent_combo.addItem(f"{p['code']} — {p['name_ar']}", p["id"])
        self.parent_combo.blockSignals(False)
        self.account_edit.set_items([(a["id"], a["code"], _acc_text(a["code"], a["name_ar"])) for a in accounts])

    def start_new(self, parent_id: Any) -> None:
        self.shown.hide()
        self.chooser.show()
        self.parent_combo.setCurrentIndex(max(0, self.parent_combo.findData(parent_id)))
        self.account_edit.set_value(None)
        self.auto.setChecked(True)
        self._sync()

    def show_account(self, text: str) -> None:
        self.chooser.hide()
        self.shown.show()
        self.shown.setText(text)

    def page(self) -> int:
        """0 = الاختيار (فئة جديدة) · 1 = للعرض بس."""
        return 1 if self.chooser.isHidden() else 0

    def mode(self) -> str:
        return "auto" if self.auto.isChecked() else "pick"

    def _sync(self, *_args: Any) -> None:
        auto = self.auto.isChecked()
        self.parent_combo.setEnabled(auto)
        self.suggest.setVisible(auto)
        self.account_edit.setEnabled(not auto)
        self.find.setEnabled(not auto)

    def _find(self) -> None:
        picked = self.owner.pick_account(self.title, self.rows)
        if picked is not None:
            self.pick.setChecked(True)
            self.account_edit.set_value(picked)


class AssetCategoriesDialog(QDialog):
    changed = Signal()

    def __init__(self, service: AssetCategoryService | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service or AssetCategoryService()
        self.mode = VIEW
        self.current: dict[str, Any] | None = None
        self._choices: dict[str, Any] = {"asset_accounts": [], "accum_accounts": [], "expense_accounts": [],
                                         "asset_parents": [], "accum_parents": []}
        self.setWindowTitle(TITLE)
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(1340, 680)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)
        root.addLayout(self._build_toolbar())
        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self._build_table(), 3)                    # RTL: أول عنصر = يمين
        body.addWidget(self._build_form(), 2)
        root.addLayout(body, 1)
        self.reload()

    # ---- البناء ------------------------------------------------------------
    def _button(self, text: str, kind: str, slot, tip: str = "") -> QPushButton:
        button = QPushButton(text)
        button.setFixedHeight(36)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(toolbar_button_style(kind))
        bold = button.font()
        bold.setBold(True)
        button.setFont(bold)
        button.setMinimumWidth(button.fontMetrics().horizontalAdvance(text) + 28)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def _build_toolbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.new_button = self._button("➕ فئة جديدة", "new", self.new_category,
                                       "فئة جديدة بحسابها ومجمعها (موجودين أو يتعملوا جداد)")
        self.edit_button = self._button("✏️ تعديل", "edit", self.edit_category,
                                        "الاسم · مصروف الإهلاك · العمر والطريقة الافتراضيين")
        self.save_button = self._button("💾 حفظ", "save", self.save)
        self.toggle_button = self._button("⏸ إيقاف", "toggle", self.toggle_active,
                                          "الموقوفة مابتظهرش في اختيار الأصل الجديد")
        self.delete_button = self._button("🗑 حذف", "delete", self.delete_category,
                                          "الفئة اللي مفيش عليها أصول بس (والحسابات اللي اتعملت معاها)")
        self.cancel_button = self._button("إلغاء", "cancel", self.cancel)
        for b in (self.new_button, self.edit_button, self.save_button, self.toggle_button, self.delete_button,
                  self.cancel_button):
            bar.addWidget(b)
        self.new_button.setVisible(self.service.can("create"))
        self.edit_button.setVisible(self.service.can("edit"))
        self.save_button.setVisible(self.service.can("create") or self.service.can("edit"))
        self.toggle_button.setVisible(self.service.can("edit"))
        self.delete_button.setVisible(self.service.can("delete"))
        bar.addStretch(1)
        bar.addWidget(QLabel("الحالة"))
        self.status_combo = QComboBox()
        self.status_combo.setMinimumHeight(34)
        for text, value in STATUS_FILTERS:
            self.status_combo.addItem(text, value)
        self.status_combo.currentIndexChanged.connect(lambda _i: self.reload())
        bar.addWidget(self.status_combo)
        bar.addSpacing(12)
        close = QPushButton("إغلاق")
        close.setFixedHeight(36)
        close.setMinimumWidth(100)
        close.setCursor(Qt.PointingHandCursor)
        close.setStyleSheet(WHITE_BUTTON)
        close.clicked.connect(self.reject)
        bar.addWidget(close)
        return bar

    def _build_table(self) -> QGroupBox:
        box = QGroupBox("الفئات")
        lay = QVBoxLayout(box)
        self.table = DataTable(COLUMNS, formatter=self._format)
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.doubleClicked.connect(lambda _i: self.edit_category())
        lay.addWidget(self.table, 1)
        self.count_label = QLabel("")
        self.count_label.setStyleSheet(f"color:{MUTED}; font-weight:800;")
        lay.addWidget(self.count_label)
        return box

    def _build_form(self) -> QGroupBox:
        box = QGroupBox("الفئة")
        box.setMinimumWidth(480)
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(ROW_GAP + 2)
        self.code_edit = QLineEdit()
        self.code_edit.setReadOnly(True)
        self.code_edit.setLayoutDirection(Qt.LeftToRight)
        self.code_edit.setMaximumWidth(140)
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(120)
        self.name_edit.setPlaceholderText("زي «معدات مطبخ» أو «سيارات نقل»")
        self.name_edit.textChanged.connect(lambda _t: self._update_suggestions())
        self.asset_chooser = _AccountChooser("حساب الأصل", "حساب جديد تحت", self)
        self.accum_chooser = _AccountChooser("مجمع الإهلاك", "مجمع جديد تحت", self)
        self.expense_edit = LookupEdit("اكتب كود الحساب أو اسمه…")
        self.expense_find = QPushButton("🔍")
        self.expense_find.setFixedSize(34, ROW_HEIGHT)
        self.expense_find.setCursor(Qt.PointingHandCursor)
        self.expense_find.setStyleSheet(LOOKUP_STYLE)
        self.expense_find.setToolTip("اختار حساب مصروف الإهلاك من الدليل")
        self.expense_find.clicked.connect(self._find_expense)
        expense_row = QHBoxLayout()
        expense_row.setSpacing(8)
        expense_row.addWidget(self.expense_edit, 1)
        expense_row.addWidget(self.expense_find)
        self.life_edit = QLineEdit()
        self.life_edit.setLayoutDirection(Qt.LeftToRight)
        self.life_edit.setPlaceholderText("5")
        self.life_edit.setMaximumWidth(90)
        self.method_combo = QComboBox()
        for key, text in METHODS.items():
            self.method_combo.addItem(text, key)
        life_row = QHBoxLayout()
        life_row.setSpacing(10)
        life_row.addWidget(self.life_edit)
        life_row.addWidget(QLabel("سنين   ·   الطريقة"))
        life_row.addWidget(self.method_combo, 1)
        self.active_check = QCheckBox("نشطة")
        for w in (self.code_edit, self.name_edit, self.expense_edit, self.life_edit, self.method_combo):
            w.setMinimumHeight(ROW_HEIGHT)
        form.addRow("الكود", self.code_edit)
        form.addRow("اسم الفئة *", self.name_edit)
        form.addRow("حساب الأصل *", self.asset_chooser)
        form.addRow("مجمع الإهلاك *", self.accum_chooser)
        form.addRow("مصروف الإهلاك *", expense_row)
        form.addRow("العمر الافتراضي *", life_row)
        form.addRow("", self.active_check)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(WARN_STYLE)
        self.note.hide()
        form.addRow(self.note)
        return box

    # ---- البيانات ----------------------------------------------------------
    def _format(self, key: str, value: Any, row: dict) -> str:
        if key == "asset":
            return _acc_text(row["asset_account_code"], row["asset_account_name"])
        if key == "accum":
            return _acc_text(row["accum_account_code"], row["accum_account_name"])
        if key == "expense":
            return _acc_text(row["expense_account_code"], row["expense_account_name"])
        if key == "life":
            return _plain(row["default_life_years"])
        if key == "method":
            return {"straight": "ثابت", "declining": "متناقص"}.get(row["default_method"], row["default_method"])
        if key == "status":
            return "نشطة" if row["is_active"] else "موقوفة"
        return default_format(key, value, row)

    def _load_choices(self) -> None:
        self._choices = self.service.choices()
        self.asset_chooser.set_choices(self._choices["asset_parents"], self._choices["asset_accounts"])
        self.accum_chooser.set_choices(self._choices["accum_parents"], self._choices["accum_accounts"])

    def _expense_rows(self, keep: Any = None, keep_text: str = "") -> None:
        rows = [(a["id"], a["code"], _acc_text(a["code"], a["name_ar"])) for a in self._choices["expense_accounts"]]
        self.expense_edit.set_items(rows, keep, keep_text)

    def reload(self, select_id: Any = None) -> None:
        if select_id is None and self.current is not None:
            select_id = self.current["id"]
        try:
            self._load_choices()
            rows = self.service.list_categories(self.status_combo.currentData() or "all")
        except Exception as exc:  # noqa: BLE001 - الرسالة للمستخدم
            messages.show_error(self, TITLE, exc)
            rows = []
        self.table.blockSignals(True)
        self.table.set_rows(rows)
        for col, width in enumerate(COLUMN_WIDTHS):                # عرض ثابت والنص كامل في التلميح
            self.table.setColumnWidth(col, width)
            for r in range(self.table.rowCount()):
                cell = self.table.item(r, col)
                if cell is not None:
                    cell.setToolTip(cell.text())
        for r, row in enumerate(rows):
            item = self.table.item(r, len(COLUMNS) - 1)
            if item is not None:
                item.setForeground(QColor(OK_COLOR if row["is_active"] else "#B91C1C"))
        self.table.blockSignals(False)
        active = sum(1 for r in rows if r["is_active"])
        self.count_label.setText(f"{len(rows)} فئة · نشطة {active} · موقوفة {len(rows) - active}")
        self.mode = VIEW
        if not (select_id is not None and self.table.select_id(select_id)) and rows:
            self.table.select_index(0)
        self._on_select()

    def _on_select(self) -> None:
        if self.mode != VIEW:
            return
        row = self.table.current_row_data()
        self.current = self.service.get_category(row["id"]) if row else None
        self._fill(self.current)
        self._set_mode(VIEW)

    def _fill(self, rec: dict | None) -> None:
        rec = rec or {}
        self.code_edit.setText(rec.get("code", ""))
        self.name_edit.setText(rec.get("name_ar", ""))
        self.asset_chooser.show_account(_acc_text(rec.get("asset_account_code"), rec.get("asset_account_name")))
        self.accum_chooser.show_account(_acc_text(rec.get("accum_account_code"), rec.get("accum_account_name")))
        self._expense_rows(rec.get("expense_account_id"),
                           _acc_text(rec.get("expense_account_code"), rec.get("expense_account_name")))
        self.life_edit.setText(_plain(rec.get("default_life_years")))
        self.method_combo.setCurrentIndex(max(0, self.method_combo.findData(rec.get("default_method") or "straight")))
        self.active_check.setChecked(bool(rec.get("is_active", True)))
        count = int(rec.get("asset_count") or 0)
        if rec and count:
            self.note.setText(f"الفئة دي عليها {count} أصل — حساب الأصل والمجمع ثابتين، ومينفعش تتمسح (توقف بس).")
        elif rec:
            self.note.setText("حساب الأصل والمجمع بيتحددوا مع الإضافة وبس — مصروف الإهلاك والعمر والطريقة بيتعدّلوا.")
        self.note.setVisible(bool(rec))

    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        editing = mode in (NEW, EDIT)
        for w in (self.name_edit, self.expense_edit, self.expense_find, self.life_edit, self.method_combo,
                  self.active_check):
            w.setEnabled(editing)
        self.table.setEnabled(not editing)
        self.status_combo.setEnabled(not editing)
        has = self.current is not None
        self.new_button.setEnabled(not editing)
        self.edit_button.setEnabled(not editing and has)
        self.save_button.setEnabled(editing)
        self.cancel_button.setEnabled(editing)
        self.toggle_button.setEnabled(not editing and has)
        self.toggle_button.setText("▶ تفعيل" if has and not self.current["is_active"] else "⏸ إيقاف")
        self.delete_button.setEnabled(not editing and has and not int(self.current.get("asset_count") or 0))

    # ---- الأزرار -----------------------------------------------------------
    def new_category(self) -> None:
        try:
            self._load_choices()
            d = self.service.new_defaults(self._choices)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, TITLE, exc)
            return
        self.table.clearSelection()
        self.current = None
        self._fill(None)
        self.code_edit.setText(d["code"])
        self.asset_chooser.start_new(d["asset_parent_id"])
        self.accum_chooser.start_new(d["accum_parent_id"])
        self._expense_rows(d["expense_account_id"])
        self.life_edit.setText(_plain(d["default_life_years"]))
        self.method_combo.setCurrentIndex(max(0, self.method_combo.findData(d["default_method"])))
        self.active_check.setChecked(True)
        self.note.setText("حساب الأصل والمجمع: يتعملوا جداد باسم الفئة (افتراضي) أو تختار حسابات موجودة — "
                          "وبعد الحفظ بيبقوا ثابتين.")
        self.note.show()
        self._set_mode(NEW)
        self._update_suggestions()
        self.name_edit.setFocus()

    def edit_category(self) -> None:
        if self.current is None or self.mode != VIEW or not self.service.can("edit"):
            return
        self._set_mode(EDIT)
        self.name_edit.setFocus()

    def cancel(self) -> None:
        self.mode = VIEW
        self.reload()

    def collect(self) -> dict[str, Any]:
        return {"name_ar": self.name_edit.text(), "default_life_years": self.life_edit.text(),
                "default_method": self.method_combo.currentData(),
                "expense_account_id": self.expense_edit.currentData(),
                "is_active": self.active_check.isChecked(),
                "asset_mode": self.asset_chooser.mode(), "asset_parent_id": self.asset_chooser.parent_combo.currentData(),
                "asset_account_id": self.asset_chooser.account_edit.currentData(),
                "accum_mode": self.accum_chooser.mode(), "accum_parent_id": self.accum_chooser.parent_combo.currentData(),
                "accum_account_id": self.accum_chooser.account_edit.currentData()}

    def save(self) -> None:
        if self.mode not in (NEW, EDIT):
            return
        record_id = None if self.mode == NEW else self.current["id"]
        version = None if self.mode == NEW else self.current["row_version"]
        try:
            saved = self.service.save_category(record_id, self.collect(), expected_version=version)
        except ConcurrentEditError as exc:
            if messages.ask_conflict(self, exc):
                self.mode = VIEW
                self.reload(record_id)
            return
        except BusinessError as exc:
            messages.show_error(self, TITLE, exc)
            return
        self.mode = VIEW
        self.current = None
        self.reload(saved)
        self.changed.emit()
        messages.show_saved(self)

    def toggle_active(self) -> None:
        if self.current is None or self.mode != VIEW:
            return
        rec = self.current
        active = not rec["is_active"]
        if not active and not messages.ask_yes_no(self, TITLE, f"إيقاف الفئة «{rec['name_ar']}»؟ مش هتظهر في اختيار "
                                                              "الأصل الجديد (والأصول اللي عليها زي ما هي)."):
            return
        try:
            self.service.set_active(rec["id"], active, expected_version=rec["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            messages.show_error(self, TITLE, exc)
            self.reload(rec["id"])
            return
        self.reload(rec["id"])
        self.changed.emit()

    def delete_category(self) -> None:
        if self.current is None or self.mode != VIEW:
            return
        rec = self.current
        if not messages.ask_yes_no(self, TITLE, f"مسح الفئة «{rec['code']} {rec['name_ar']}»؟ "
                                                "(والحسابات اللي اتعملت معاها لو مفيش عليها قيود)"):
            return
        try:
            self.service.delete_category(rec["id"], expected_version=rec["row_version"])
        except (BusinessError, ConcurrentEditError) as exc:
            messages.show_error(self, TITLE, exc)
            self.reload(rec["id"])
            return
        self.current = None
        self.reload()
        self.changed.emit()

    # ---- مساعدات -------------------------------------------------------------
    def _update_suggestions(self) -> None:
        if self.mode != NEW:
            return
        name = " ".join(self.name_edit.text().split()) or "<اسم الفئة>"
        for chooser, account_name in ((self.asset_chooser, name), (self.accum_chooser, accum_name(name))):
            try:
                s = self.service.suggested_account(chooser.parent_combo.currentData())
            except Exception:  # noqa: BLE001 - عرض بس
                s = None
            chooser.suggest.setText(f"هيتعمل: ⁦{s['code']}⁩ «{account_name}»" if s and s["code"]
                                    else "مفيش كود فاضي تحت الحساب ده" if s else "")

    def pick_account(self, title: str, accounts: list[dict]) -> Any:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog(title, [("code", "الكود"), ("name_ar", "الحساب")],
                              [{"id": a["id"], "code": a["code"], "name_ar": a["name_ar"]} for a in accounts],
                              parent=self)
        if not dialog.exec():
            return None
        return dialog.selected_id

    def _find_expense(self) -> None:
        if self.mode not in (NEW, EDIT):
            return
        picked = self.pick_account("مصروف الإهلاك", self._choices["expense_accounts"])
        if picked is not None:
            self.expense_edit.set_value(picked)
