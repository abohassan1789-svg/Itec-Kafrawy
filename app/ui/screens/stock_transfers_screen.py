"""شاشة «التحويل بين المخازن» — لوحة المراجعة قبل الترحيل (النموذج 8، 2026-11-27) بترتيب «كارت على الشمال» وكارت
«إضافة صنف» بلوحة أسعار التكلفة (اختيار المستخدم 2026-12-24 — mockups/phase6/04_transfer_layout_costs.html رقم 2).

```
[تحويل جديد][تعديل][حفظ مسودة][ترحيل ✔][إلغاء الترحيل][حذف][إلغاء][🔍 بحث][تحديث][تصدير إكسل][خروج]        (عرض)
┌ رقم التحويل · التاريخ · من مخزن · النوع ⇄ إلى مخزن · النوع · ملاحظات                      [بين مخزنين] ┐
└────────────────────────────────────────────────────────────────────────────────────────────────┘
┌ ☰ أصناف التحويل ──────────────────────────────────────────────────────┐ ┌ ✖ المراجعة ──────────┐
│ الصنف │ الوحدة │ الكمية │ سعر التكلفة │ القيمة │ «من» قبل ← بعد │ «إلى» قبل ← بعد │ │ الشروط ✔ / ✖ / ⚠     │
│                                                                                │ │ 📒 القيد عند الترحيل  │
│                                                                                │ │ إجمالي القيمة  0.00   │
└────────────────────────────────────────────────────────────────────────┘ └──────────────────────┘
┌ 🏷 إضافة صنف: الصنف 🔍 · الوحدة · سعر التكلفة · الرصيد · الكمية ┐ ┌ 💰 أسعار التكلفة ───────────────────┐
└──────────────────────────────────────────────────────────────┘ └───────────────────────────────────┘
```
* **سعر التكلفة** (``CostEntryMixin``): من مخزن حقيقي = الأسعار اللي عليها رصيد في «من» يوم التحويل · من وهمي لحقيقي = البضاعة
  داخلة، فكل أسعار الصنف ورصيدها في «إلى» · بين وهميين = كميات بس. تغيير المخزن أو النوع بيراجع أسعار السطور كلها.
* المراجعة بتتحسب مع كل تغيير: الشروط · رصيد السعر في «من» و«إلى» قبل وبعد · القيد لو الوهمي داخل. وفي العرض = التحويل
  زي ما هو محفوظ.
* «حفظ مسودة» · «ترحيل» (وانت بتعدّل = حفظ + ترحيل) · «إلغاء الترحيل» بالصلاحية — زي حركات الخزائن.
* «🔍 بحث» (F1) = كل التحويلات · «تصدير إكسل» = أصناف التحويل المفتوح · الطباعة مع مرحلة الطباعة.
"""

from __future__ import annotations

import datetime as dt
from html import escape
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.services.errors import BusinessError, ConcurrentEditError
from app.services.stock_ledger_service import KINDS, fmt_qty
from app.services.stock_transfer_service import ROUTE_TYPES, StockTransferService, route_type, transfer_label
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen
from app.ui.common.cost_entry import CostEntryMixin, cost_qss
from app.ui.common.data_table import default_format
from app.ui.common.document_style import QSS as INVOICE_QSS
from app.ui.common.document_style import _cell, _date_edit, _dec, _pydate, _qdate, money, num
from app.ui.common.lookup_edit import LookupEdit
from app.ui.dialogs.document_search_dialog import DocumentSearchDialog
from app.ui.screens.journal_entries_screen import BADGE, STATUS_BADGES, ltr
from app.ui.screens.vouchers_screen import BAD, MUTED, OK_COLOR

QSS = cost_qss(INVOICE_QSS.replace("purchaseInvoiceScreen", "transferScreen"))
# أعمدة جدول الأصناف
C_CODE, C_ITEM, C_UNIT, C_QTY, C_COST, C_VALUE, C_FROM, C_TO = range(8)
LINE_HEADERS = ["رقم الصنف", "الصنف", "الوحدة", "الكمية", "سعر التكلفة", "القيمة", "رصيد «من»", "رصيد «إلى»"]
SIDE_WIDTH = 320
# علامات لوحة المراجعة بترتيب ظهورها: (الرمز، اللون)
MARKS = {"no": ("✖", BAD), "warn": ("⚠", "#B45309"), "ok": ("✔", OK_COLOR), "info": ("ℹ", "#2563EB")}


class StockTransfersScreen(CostEntryMixin, BaseScreen):
    MODULE = "inv"
    TARGET = "stock_transfers"
    TITLE = "التحويل بين المخازن"
    ICON = "⇄"
    FORM_TITLE = "تحويل"
    NEW_TEXT = "تحويل جديد"
    EXIT_LAST = True

    NAME_COLUMN, COST_COLUMN = C_ITEM, C_COST
    EXPORT_ALWAYS = (C_CODE,)
    MERGE_KEYS = ("item_id", "unit_id", "layer_cost")
    PICK_COST_TEXT = "اختر سعر التكلفة الذي تنتقل به البضاعة"
    OVER_HINT = "التحويل بأكثر من الرصيد يحتاج إلى صلاحية «من غير رصيد»."
    COSTLESS_NOTE = "بين مخزنين وهميين: تنتقل الكميات فقط بدون سعر تكلفة."

    def __init__(self, service: StockTransferService | None = None, parent: QWidget | None = None) -> None:
        self.service = service or StockTransferService()
        self._choices: dict[str, Any] = {"warehouses": [], "items": [], "units": {}}
        self._items: dict[int, dict[str, Any]] = {}
        self._whs: dict[int, dict[str, Any]] = {}
        self._lines: list[dict[str, Any]] = []
        self._sel = -1
        self._priced_at: tuple | None = None                # ``_pricing`` اللي أسعار السطور اتراجعت عليه
        self._filling = False
        self._review: dict[str, Any] | None = None
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_review)
        self._init_costs()
        super().__init__(parent)
        self.save_button.setText("حفظ مسودة")
        self.save_button.setMinimumWidth(self.save_button.fontMetrics().horizontalAdvance("حفظ مسودة") + 30)

    # ---- البناء ------------------------------------------------------------
    def _side_fields(self, side: str, label: str) -> list[tuple[QWidget, int]]:
        """المخزن ونوع البضاعة لجنب «من» أو «إلى»."""
        wh, kind = QComboBox(), QComboBox()
        wh.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)      # الاسم الطويل مايوسّعش الشاشة
        for value, text in KINDS.items():
            kind.addItem(text, value)
        wh.setMinimumWidth(130)
        wh.currentTextChanged.connect(wh.setToolTip)
        kind.setToolTip("نوع البضاعة: فاتورة أو بيان")
        kind.setFixedWidth(84)
        for combo in (wh, kind):
            combo.currentIndexChanged.connect(self._on_route)
        setattr(self, f"{side}_wh", wh)
        setattr(self, f"{side}_kind", kind)
        return [(self._field(label, wh), 4), (self._field("النوع", kind), 0)]

    def build_form(self, box: QGroupBox) -> None:
        box.setTitle("")
        box.setStyleSheet("QGroupBox { border:none; margin:0; padding:0; background:transparent; }")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 6, 12, 8)
        layout.setSpacing(4)
        self.number_edit = QLineEdit()
        self.number_edit.setReadOnly(True)
        self.number_edit.setFixedWidth(132)
        self.number_edit.setToolTip("الرقم الرسمي (TR-2026-00001) يصدر مع أول ترحيل — وللمسودة رقم مؤقت")
        self.date_edit = _date_edit()
        self.date_edit.setFixedWidth(112)
        self.date_edit.dateChanged.connect(self._on_date)
        self.swap_button = self._small_button("⇄", self._swap, "بدّل «من» و«إلى»")
        self.description = QLineEdit()
        self.description.setMaxLength(500)
        self.description.setPlaceholderText("اختياري")
        self.status_label, self.type_label = QLabel(""), QLabel("")
        row = self._entry_row([(self._field("رقم التحويل", self.number_edit), 0), (self._field("التاريخ *", self.date_edit), 0),
                               *self._side_fields("from", "من مخزن *"), (self.swap_button, 0),
                               *self._side_fields("to", "إلى مخزن *"), (self._field("ملاحظات", self.description), 4),
                               (self.type_label, 0), (self.status_label, 0)])
        for widget in (self.swap_button, self.type_label, self.status_label):
            row.setAlignment(widget, Qt.AlignBottom)
        layout.addLayout(row)
        self.year_note = QLabel("")
        self.year_note.setWordWrap(True)
        self.year_note.hide()
        layout.addWidget(self.year_note)
        outer.addWidget(card)

    def _build_lines(self) -> QFrame:
        card, layout, head = self._card("☰ أصناف التحويل")
        self.lines_hint = QLabel("")
        self.lines_hint.setObjectName("infoLabel")
        head.addWidget(self.lines_hint)
        layout.addWidget(self._make_lines_table(LINE_HEADERS), 1)
        self.lines_table.setColumnHidden(C_CODE, True)
        return card

    def _build_review(self) -> QFrame:
        """الشمال: الشروط والقيد (بيتسحبوا لو طوال) وإجمالي القيمة."""
        card, layout, _head = self._card("المراجعة")
        card.setFixedWidth(SIDE_WIDTH)
        self.review_title = card.findChild(QLabel, "sectionTitle")
        self.checks_label, self.entry_label = QLabel(""), QLabel("")
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        self.entry_title = QLabel("")
        self.entry_title.setObjectName("sectionTitle")
        for label in (self.checks_label, self.entry_label):
            label.setTextFormat(Qt.RichText)
            label.setWordWrap(True)
            label.setStyleSheet("font-size:12px;")
        for label in (self.checks_label, self.entry_title, self.entry_label):
            column.addWidget(label)
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background:transparent; }")
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.value_box = QFrame()
        self.value_box.setObjectName("netBox")
        total = QHBoxLayout(self.value_box)
        total.setContentsMargins(12, 6, 12, 6)
        caption = QLabel("إجمالي القيمة")
        caption.setObjectName("netLabel")
        self.total_label = QLabel("")
        self.total_label.setObjectName("netValue")
        total.addWidget(caption, 1)
        total.addWidget(self.total_label)
        layout.addWidget(self.value_box)
        return card

    def _build_add_card(self) -> QFrame:
        card, layout, _head = self._card("🏷 إضافة صنف")
        self.add_title = card.findChild(QLabel, "sectionTitle")
        self.item_edit = LookupEdit("اكتب كود الصنف أو اسمه…")
        self.item_edit.value_changed.connect(self._on_item)
        self.item_edit.returnPressed.connect(self._after_item)
        self.item_button = self._small_button("🔍", self._find_item, "بحث عن صنف")
        self.add_unit = QComboBox()
        self.add_unit.currentIndexChanged.connect(self._update_info)
        self._make_cost_fields()
        self.add_qty = QLineEdit("1")
        self.add_qty.setFixedWidth(95)
        self.add_qty.returnPressed.connect(self.add_line)
        self.add_qty.textChanged.connect(self._update_info)
        layout.addLayout(self._entry_row([(self._field("الصنف", self.item_edit, self.item_button), 5),
                                          (self._field("الوحدة", self.add_unit), 1)]))
        fields = self._entry_row([*((box, 0) for box in self._cost_boxes), (self._field("الكمية", self.add_qty), 0)])
        fields.addStretch(1)
        for button in self._make_entry_buttons():
            fields.addWidget(button, 0, Qt.AlignBottom)
        layout.addLayout(fields)
        self.info_label = QLabel("")
        self.info_label.setObjectName("infoLabel")
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)
        return card

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        """الرأس فوق · الأصناف والمراجعة · «إضافة صنف» وأسعار التكلفة تحت. قايمة الـ Base مخفية (البحث بنافذة لوحده)."""
        self.setObjectName("transferScreen")
        self.setStyleSheet(QSS)
        self._make_cost_panel()
        work = QVBoxLayout()
        work.setSpacing(8)
        work.addWidget(form_box)
        work.addLayout(self._entry_row([(self._build_lines(), 1), (self._build_review(), 0)], 10), 1)
        work.addLayout(self._entry_row([(self._build_add_card(), 146), (self.cost_panel, 100)], 10))
        content.addLayout(work)
        list_box.setParent(self)
        list_box.hide()
        self._apply_cost_access()
        self._reload_choices()

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.post_button = self._button("ترحيل ✔", "primary", self.post_transfer)
        self.post_button.setToolTip("يحرّك الأصناف في دفتر المخزون ويصدر الرقم الرسمي — وأثناء التعديل: حفظ ثم ترحيل")
        self.unpost_button = self._button("إلغاء الترحيل", "lock", self.unpost_transfer)
        self.find_button = self._button("🔍 بحث", "primary", self.open_lookup)
        self.find_button.setToolTip("كل التحويلات (F1)")
        self.unpost_button.setToolTip("تُحذف الحركات (والقيد) ويعود التحويل مسودة برقمه (يشترط أن تكون السنة مفتوحة)")
        self.post_button.setVisible(self.has_action("post"))
        self.unpost_button.setVisible(self.has_action("unpost"))
        index = layout.indexOf(self.save_button)
        layout.insertWidget(index + 1, self.post_button)
        layout.insertWidget(index + 2, self.unpost_button)
        layout.insertWidget(layout.indexOf(self.refresh_button), self.find_button)

    # ---- الاختيارات -----------------------------------------------------------
    def _load_choices(self) -> bool:
        """بتتحمّل من جديد مع «تحويل جديد» و«تعديل» و«تحديث» (عشان اللي اتضاف من جهاز تاني يظهر). ``False`` = فشل التحميل،
        واللي متحمّل من قبل بيفضل."""
        try:
            self._choices = self.service.choices()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل البيانات", exc)
            return False
        self._items = {int(i["id"]): i for i in self._choices["items"]}
        self._whs = {int(w["id"]): w for w in self._choices["warehouses"]}
        return True

    def _fill_add_choices(self) -> None:
        self.item_edit.set_items([(int(i["id"]), i["code"], f"{i['code']} — {i['name']}")
                                  for i in self._choices["items"] if i["is_active"]])

    def _fill_header_choices(self, record: dict | None = None) -> None:
        """المخازن (الموقوف بيظهر على التحويل اللي هو عليه بس) — ومخزن التحويل المفتوح ونوعه لو ``record``."""
        rec = record or {}
        was, self._filling = self._filling, True
        try:
            for side in ("from", "to"):
                combo: QComboBox = getattr(self, f"{side}_wh")
                current = rec.get(f"{side}_warehouse_id", combo.currentData())
                if rec:                                    # اتسجّل على جهاز تاني بعد فتح الشاشة
                    self._whs.setdefault(int(current), {
                        "id": int(current), "code": rec[f"{side}_code"], "name_ar": rec[f"{side}_name"],
                        "is_virtual": rec[f"{side}_virtual"], "is_active": True})
                combo.clear()
                for w in self._whs.values():
                    if w["is_active"] or w["id"] == current:
                        combo.addItem(("👻 " if w["is_virtual"] else "") + w["name_ar"] + (
                            "" if w["is_active"] else " (موقوف)"), w["id"])
                combo.setCurrentIndex(combo.findData(current))
                kind = getattr(self, f"{side}_kind")
                kind.setCurrentIndex(max(0, kind.findData(rec.get(f"{side}_kind") or kind.currentData() or "invoice")))
        finally:
            self._filling = was

    def _default_warehouses(self) -> None:
        """«من» = المخزن الافتراضي (أو أول نشط) · «إلى» = أول مخزن تاني حقيقي."""
        active = [w for w in self._choices["warehouses"] if w["is_active"]]
        first = next((w for w in active if w["is_default"]), active[0] if active else None)
        other = next((w for w in active if first and w["id"] != first["id"] and not w["is_virtual"]),
                     next((w for w in active if first and w["id"] != first["id"]), None))
        was, self._filling = self._filling, True
        try:
            for side, w in (("from", first), ("to", other)):
                combo = getattr(self, f"{side}_wh")
                combo.setCurrentIndex(combo.findData(w["id"]) if w else -1)
                getattr(self, f"{side}_kind").setCurrentIndex(0)
            self._priced_at = self._pricing()
        finally:
            self._filling = was
        self._update_type()

    def _swap(self) -> None:
        if self.mode not in EDITING:
            return
        fw, tw = self.from_wh.currentData(), self.to_wh.currentData()
        fk, tk = self.from_kind.currentData(), self.to_kind.currentData()
        self._filling = True
        try:
            self.from_wh.setCurrentIndex(self.from_wh.findData(tw))
            self.to_wh.setCurrentIndex(self.to_wh.findData(fw))
            self.from_kind.setCurrentIndex(self.from_kind.findData(tk))
            self.to_kind.setCurrentIndex(self.to_kind.findData(fk))
        finally:
            self._filling = False
        self._on_route()

    def _on_route(self, *_args: Any) -> None:
        """«من» أو «إلى» أو النوع اتغيّر: لو مكان رصيد الأسعار اتغيّر معاه، السطور كلها واللوحة بيتراجعوا."""
        if not self._editing() or self._pricing() == self._priced_at:
            self._changed()
            return
        changed = self._recheck_costs(range(len(self._lines)))
        self._priced_at = self._pricing()
        self._load_costs(cost=self._open_cost())
        self._refresh_review()
        self._tell_changed_costs("المخزن ونوع البضاعة", changed)

    def _on_date(self, *_args: Any) -> None:
        if self._editing():
            self._reload_costs()
        self._changed()

    # ---- سعر التكلفة ---------------------------------------------------------
    def _is_virtual(self, side: str) -> bool:
        return bool((self._whs.get(getattr(self, f"{side}_wh").currentData() or 0) or {}).get("is_virtual"))

    @property
    def GOODS_IN(self) -> bool:  # noqa: N802 - اسم المشترك
        """من وهمي لحقيقي: البضاعة راجعة، فكل أسعارها ومن غير منع برصيد السعر."""
        return self._is_virtual("from") and not self._is_virtual("to")

    def _pricing(self) -> tuple:
        """مكان رصيد الأسعار واتجاه البضاعة: لو اتغيّروا الأسعار بتتراجع (العكس حوالين نفس المخزن بيقلب الاتجاه بس)."""
        return self._side(), self.GOODS_IN

    def _costless(self) -> bool:
        return self._is_virtual("from") and self._is_virtual("to")

    def _side(self) -> tuple[int, str] | None:
        """(المخزن، النوع) اللي أسعار السطور عليه: «من»، ولو وهمي «إلى» — ``None`` = لسه مااتحددش أو بين وهميين."""
        side = "to" if self._is_virtual("from") else "from"
        warehouse = getattr(self, f"{side}_wh").currentData()
        return None if warehouse is None or self._costless() else (int(warehouse),
                                                                   getattr(self, f"{side}_kind").currentData())

    @property
    def PICK_ITEM_NOTE(self) -> str:  # noqa: N802
        return self.COSTLESS_NOTE if self._costless() else "اختر المخزنين ثم الصنف لتظهر أسعار تكلفته."

    @property
    def NO_COSTS_NOTE(self) -> str:  # noqa: N802
        return ("لا يوجد سعر تكلفة سابق لهذا الصنف — سجّل شراءه أو رصيده الافتتاحي أولًا." if self.GOODS_IN else
                "لا يوجد رصيد لهذا الصنف في المخزن «من» ونوعه يوم التحويل.")

    @property
    def NO_COSTS_HINT(self) -> str:  # noqa: N802
        return "" if self.GOODS_IN else "\nالتحويل بدون رصيد يحتاج إلى صلاحية «من غير رصيد»."

    def _route(self) -> dict[str, Any]:
        return {"transfer_date": _pydate(self.date_edit.date()), "from_warehouse_id": self.from_wh.currentData(),
                "to_warehouse_id": self.to_wh.currentData(), "from_kind": self.from_kind.currentData(),
                "to_kind": self.to_kind.currentData()}

    def _cost_rows(self, place: tuple[int, int, str]) -> list[dict[str, Any]]:
        return self._cost_rows_many([place])[place]

    def _cost_rows_many(self, places: list[tuple[int, int, str]]) -> dict[tuple, list[dict[str, Any]]]:
        found = self.service.cost_choices_many([place[0] for place in places], **self._route())
        return {place: found[place[0]] for place in places}

    def _place(self, ln: dict[str, Any]) -> tuple[int, int, str]:
        return (int(ln["item_id"]), *self._side())

    def _has_stock(self, ln: dict[str, Any]) -> bool:
        return self._side() is not None

    def _entry_place(self) -> tuple[int, int, str] | None:
        item_id = self._entry_item_id()
        return self._place({"item_id": item_id}) if item_id and self._side() else None

    def _panel_caption(self, item: dict[str, Any]) -> str:
        warehouse, kind = self._side()
        return f"{item['name']} · {self._whs[warehouse]['name_ar']} · {KINDS[kind]}"

    def _after_item(self) -> None:
        if self._entry_item_id():
            self._after_kind()

    def _after_cost(self) -> None:
        self._focus(self.add_qty)

    def _info_text(self, item: dict[str, Any]) -> tuple[str, str]:
        parts = self._factor_text(item)
        return (" · ".join([self.COSTLESS_NOTE, *parts]), "") if self._costless() else self._cost_info(item, parts)

    # ---- «إضافة صنف» ---------------------------------------------------------
    def _on_item(self, item_id: Any) -> None:
        self._fill_units(item_id)
        self._load_costs()
        if item_id and self.item_edit.hasFocus():
            self._after_item()

    def _entry_values(self) -> dict[str, Any]:
        item_id, qty = self._entry_item_id(), _dec(self.add_qty.text())
        if not item_id:
            raise BusinessError("اختر الصنف.")
        if qty <= 0:
            raise BusinessError("اكتب كمية أكبر من صفر.")
        return {"item_id": int(item_id), "unit_id": self.add_unit.currentData(), "qty": qty, "layer_cost": None}

    def _entry_unchanged(self) -> bool:
        try:
            entry = self._entry_values()
        except BusinessError:
            return False
        return all(entry[k] == self._lines[self._sel][k] for k in ("item_id", "unit_id", "qty"))

    def _entry(self) -> dict[str, Any]:
        line = self._entry_values()
        if self._can_pick and self._has_stock(line):
            line["layer_cost"] = self._entry_cost(line)
        return line

    def clear_entry(self) -> None:
        self._sel = -1
        self._filled_missing = False
        self.lines_table.clearSelection()
        self._loading_entry = True
        try:
            self.item_edit.set_value(None)
            self.add_qty.setText("1")
        finally:
            self._loading_entry = False
        self._entry_buttons()
        self._load_costs()

    def _select_row(self, row: int) -> None:
        """السطر في «إضافة صنف» (للتعديل) وأسعار صنفه في اللوحة."""
        self._sel = row
        self._filled_missing = False
        ln, item = self._lines[row], self._items[self._lines[row]["item_id"]]
        self._loading_entry = True
        try:
            self.item_edit.add_missing(ln["item_id"], f"{item['code']} — {item['name']}")     # الموقوف يفضل على سطره
            self.item_edit.set_value(ln["item_id"])
            self._fill_units(ln["item_id"], ln["unit_id"])
            self.add_qty.setText(num(ln["qty"]))
        finally:
            self._loading_entry = False
        self._tint_rows()
        self._entry_buttons()
        self._load_costs(cost=ln["layer_cost"])

    def _show_lines(self) -> None:
        review, posted = self._review or {}, self._record_status() == "posted"
        stock = {n: row for row in review.get("stock") or [] for n in row["rows"]}
        marks, costs, table = review.get("lines") or {}, self._line_costs(), self.lines_table
        for column, side in ((C_FROM, "من"), (C_TO, "إلى")):
            table.horizontalHeaderItem(column).setText(f"رصيد «{side}» الآن" if posted else f"رصيد «{side}» قبل ← بعد")
        self._fit_columns(False)
        try:
            table.setRowCount(len(self._lines))
            for r, ln in enumerate(self._lines):
                item, row, mark = self._items[ln["item_id"]], stock.get(r + 1) or {}, marks.get(r + 1)
                name = _cell(item["name"] + (f"\n{MARKS[mark[0]][0]} {mark[1]}" if mark else ""),
                             color=MARKS[mark[0]][1] if mark else None)
                name.setToolTip(f"{item['code']} — {item['name']}" + (f"\n{mark[1]}" if mark else ""))
                unit = next((n for u, n, _f in self._units(ln["item_id"]) if u == ln["unit_id"]), "")
                value = row.get("value") if self._has_stock(ln) and ln["layer_cost"] is not None else None
                if len(row.get("rows", ())) > 1 and value is not None:      # نفس السعر بوحدتين: قيمة السطر ده لوحده
                    value = self._base_qty(ln) * ln["layer_cost"]
                for column, cell in (
                        (C_CODE, _cell(item["code"])), (C_ITEM, name), (C_UNIT, _cell(unit)),
                        (C_QTY, _cell(fmt_qty(ln["qty"]), number=True, bold=True)),
                        (C_COST, self._cost_cell(ln, costs.get(ln["item_id"], ()), self._has_stock(ln), posted)),
                        (C_VALUE, _cell("—" if value is None else money(value), number=True)),
                        (C_FROM, self._balance_cell(row, "from", posted)), (C_TO, self._balance_cell(row, "to", posted))):
                    table.setItem(r, column, cell)
                table.setRowHeight(r, 44 if mark else 30)
            self._tint_rows()
        finally:
            self._fit_columns(True)
        for n in marks:                                    # الاسم الطويل مايغطّيش سبب التنبيه
            table.resizeRowToContents(n - 1)
        self._show_hint()

    @staticmethod
    def _balance_cell(row: dict[str, Any], side: str, posted: bool) -> QTableWidgetItem:
        """رصيد سعر التكلفة «قبل ← بعد» (المرحّل: الآن) — «—» لسطر لسه من غير سعر."""
        before, after = row.get(f"{side}_before"), row.get(f"{side}_after")
        if before is None:
            return _cell("—", number=True)
        return _cell(fmt_qty(before) if posted else f"{fmt_qty(before)} ← {fmt_qty(after)}", number=True,
                     color=BAD if after < 0 else None if posted or side == "from" else OK_COLOR)

    # ---- لوحة المراجعة ----------------------------------------------------------
    def _changed(self, *_args: Any) -> None:
        if not self._filling:
            self._timer.start()

    def _data(self) -> dict[str, Any]:
        return {**self._route(), "description": self.description.text(), "lines": [dict(ln) for ln in self._lines]}

    def _update_type(self) -> None:
        fw, tw = self.from_wh.currentData(), self.to_wh.currentData()
        if fw is None or tw is None:
            self.type_label.setText("")
            self.type_label.setStyleSheet("")
            return
        name, color = ROUTE_TYPES[route_type(fw, tw, self._is_virtual("from"), self._is_virtual("to"))]
        self.type_label.setText(name)
        self.type_label.setStyleSheet(BADGE.format(bg=color, fg="#FFFFFF", bd=color))

    def _refresh_review(self) -> None:
        if not self.same_viewer():
            return
        self._timer.stop()
        self._update_type()
        if self.mode not in EDITING and not self.current_record:
            self._clear_review()
            return
        try:
            review = self.service.review(self._data()) if self.mode in EDITING else self.service.review_saved(self.current_id)
        except Exception as exc:  # noqa: BLE001 - اللوحة للعرض بس
            review = {"checks": [("no", messages.error_text(exc))], "ready": False}
        self._review = review
        self._sync_cost_visibility()                       # بعد المراجعة: هي اللي بتجيب الصلاحيات الحالية
        self._show_lines()
        self._show_review(review, self._record_status() == "posted")

    def _sync_cost_visibility(self) -> None:
        super()._sync_cost_visibility()
        self.lines_table.setColumnHidden(C_VALUE, not self._see_cost)
        self.value_box.setVisible(self._see_cost)

    def _clear_review(self) -> None:
        self._review = None
        self.review_title.setText("المراجعة")
        for label in (self.checks_label, self.entry_title, self.entry_label, self.total_label):
            label.clear()
        self._show_lines()

    def _show_review(self, review: dict[str, Any], posted: bool) -> None:
        title, color = ("✔ مرحّل", OK_COLOR) if posted else ("✔ جاهز للترحيل", OK_COLOR) if review["ready"] \
            else ("✖ المراجعة — توجد مشاكل", BAD)
        self.review_title.setText(title)
        self.review_title.setStyleSheet(f"color:{color};")
        self.checks_label.setText("".join(self._mark_html(state, text) for state, text in sorted(review["checks"], key=lambda c: tuple(MARKS).index(c[0]))))
        value = review.get("value")
        self.total_label.setText("" if value is None else money(value))
        self.entry_title.setText("📒 القيد المرحّل" if posted else "📒 القيد عند الترحيل")
        state, note = review.get("entry_note") or ("info", "")
        rows = "".join(f"<tr><td align='left'>{money(row['debit'] or row['credit'])}</td>"      # Qt بيرسم أول خانة شمال
                       f"<td align='right'>{'من' if row['debit'] else 'إلى'} ح/ {escape(row['account_code'])} "
                       f"{escape(row['account_name'])}</td></tr>" for row in review.get("entry") or [])
        self.entry_label.setText((self._mark_html(state, note) if note else "") +
                                 (f"<table width='100%' cellspacing='4'>{rows}</table>" if rows else ""))

    @staticmethod
    def _mark_html(state: str, text: str) -> str:
        return (f"<div style='margin:3px 0'><b style='color:{MARKS[state][1]}'>\u200f{MARKS[state][0]}</b>&nbsp; "
                f"{escape(text)}</div>")

    def _show_hint(self) -> None:
        self.lines_hint.setText(f"عدد السطور: {len(self._lines)}" + (
            " · اضغط على سطر لتعديله بالأسفل" if self._lines and self.mode in EDITING else ""))

    # ---- الأوضاع ----------------------------------------------------------
    def editable_widgets(self) -> list[QWidget]:
        return [self.date_edit, self.from_wh, self.from_kind, self.to_wh, self.to_kind, self.description,
                self.swap_button, self.item_edit, self.item_button, self.add_unit, self.add_qty]

    def _is_editable_record(self) -> bool:
        rec = self.current_record or {}
        return rec.get("status") == "draft" and rec.get("year_status") != "closed"

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        editing = mode in EDITING
        self.cost_panel.set_editable(self._panel_editable())
        self._entry_buttons()
        if not editing:
            rec = self.current_record or {}
            self.edit_button.setEnabled(self.edit_button.isEnabled() and self._is_editable_record())
            self.delete_button.setEnabled(self.delete_button.isEnabled() and self._is_editable_record()
                                          and not rec.get("transfer_no"))
        self._show_hint()

    def update_extra_buttons(self) -> None:
        rec = self.current_record or {}
        editing = self.mode in EDITING
        year_open = rec.get("year_status") != "closed"
        self.find_button.setEnabled(not editing)
        self.post_button.setEnabled(self.can("post") and (
            (editing and self.can("save")) or
            (not editing and self.current_id is not None and year_open and rec.get("status") == "draft")))
        self.unpost_button.setEnabled(self.can("unpost") and not editing and self.current_id is not None
                                      and year_open and rec.get("status") == "posted")

    def new_record(self) -> None:
        self._reload_choices()
        super().new_record()
        if self.mode != "new":
            return
        self._show_status(None)
        self._refresh_review()
        self.item_edit.setFocus()

    def edit_record(self) -> None:
        if self.current_id is None or not self.can("edit"):
            return
        self._reload_choices()
        super().edit_record()                                      # بيجيب التحويل من جديد
        if self.mode == "edit" and not self._is_editable_record():  # جهاز تاني رحّله في الوقت ده
            self.load(self.current_id)
            messages.warn(self, "تعديل", "التحويل مرحّل — ألغِ ترحيله أولًا لتعديله.")
        self._refresh_review()                                     # المكتوب بشروط الحفظ (الصنف الموقوف مثلًا)
        self._fill_missing_costs()

    def save(self) -> None:
        if self._cost_settled():
            super().save()

    # ---- الترحيل / إلغاء الترحيل --------------------------------------------------
    def post_transfer(self) -> None:
        if not self.valid_document_dates() or not self.post_button.isEnabled() or not self._cost_settled():
            return
        self._refresh_review()
        problems = "\n".join(f"✖ {text}" for state, text in self._review["checks"] if state == "no")
        if problems:
            messages.warn(self, "الترحيل", f"لا يمكن ترحيل التحويل قبل إصلاح ما يلي:\n{problems}")
            if self._sel >= 0 or not self._entry_item_id():          # صنف جديد بيتكتب تحت ← يفضل زي ما هو
                self._go_missing()
            return
        if self.mode in EDITING:
            try:
                payload = self.collect()
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر الترحيل", exc)
                return
            if not messages.ask_yes_no(self, "ترحيل", "هل تريد حفظ التحويل وترحيله؟ ستتحرك الأصناف بين المخزنين، ولا "
                                                       "يُعدَّل بعدها إلا بـ «إلغاء الترحيل»."):
                return
            try:
                saved = self.service.save_draft(None if self.mode == "new" else int(self.current_id), payload,
                                                expected_version=self.current_version, post=True)
            except ConcurrentEditError as exc:
                self.on_conflict(exc)
                return
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, "تعذّر الترحيل", exc)
                return
            self.current_id = saved
            self.mode = "view"
        else:
            if not messages.ask_yes_no(self, "ترحيل", f"هل تريد ترحيل التحويل {transfer_label(self.current_record or {})}؟"):
                return
            try:
                self.service.post(int(self.current_id), expected_version=self.current_version)
            except Exception as exc:  # noqa: BLE001
                self.report_error("تعذّر الترحيل", exc)
                return
        self._after_action()
        messages.info(self, "تم الترحيل",
                      f"تم ترحيل التحويل برقم {ltr((self.current_record or {}).get('transfer_no'))}.")

    def unpost_transfer(self) -> None:
        if not self.unpost_button.isEnabled() or self.current_id is None:
            return
        label = transfer_label(self.current_record or {})
        if not messages.ask_yes_no(self, "إلغاء الترحيل",
                                   f"هل تريد إلغاء ترحيل التحويل {label}؟ ستُحذف حركاته (وقيده إن وُجد) ويعود مسودة "
                                   "برقمه."):
            return
        try:
            self.service.unpost(int(self.current_id), expected_version=self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error("تعذّر إلغاء الترحيل", exc)
            return
        self._after_action()
        messages.info(self, "تم", f"عاد التحويل {label} مسودة — اضغط «تعديل» لتعديله.")

    def _after_action(self) -> None:
        if not self.load(self.current_id):
            self.show_empty()
        self.record_saved.emit(self.current_id)

    # ---- البحث ---------------------------------------------------------------
    def _document_label(self) -> str:
        return transfer_label(self.current_record or {"draft_no": ""})

    def _search_dialog(self) -> DocumentSearchDialog:
        columns = [("transfer_no", "رقم التحويل"), ("transfer_date", "التاريخ"), ("from_name", "من مخزن"),
                   ("to_name", "إلى مخزن"), ("route_type", "النوع"), ("line_count", "أصناف"), ("description", "ملاحظات"),
                   ("status", "الحالة")]
        return DocumentSearchDialog(
            "بحث — التحويلات بين المخازن", columns, self.service.count_transfers, self.service.list_transfers,
            self._format_found, placeholder="🔍 رقم التحويل أو المخزن أو الصنف…", words=("تحويل", "مرحّلة"),
            period=self.service.search_period(), width=960, parent=self)

    @staticmethod
    def _format_found(key: str, value: Any, row: dict) -> str:
        if key == "transfer_no":
            return transfer_label(row)
        if key == "status":
            return "مرحّل ✔" if value == "posted" else "مسودة"
        if key == "route_type":
            crossing = row["from_kind"] != row["to_kind"]
            return f"{KINDS[row['from_kind']]} ← {KINDS[row['to_kind']]}" if crossing else ROUTE_TYPES[value][0]
        return default_format(key, value, row)

    def fetch_rows(self, keyword: str) -> list[dict]:
        return []

    # ---- البيانات ----------------------------------------------------------
    def _show_status(self, record: dict | None) -> None:
        if not record:
            self.status_label.setText("جديد")
            self.status_label.setStyleSheet(BADGE.format(bg="#EFF6FF", fg="#1D4ED8", bd="#BFDBFE"))
            self.year_note.hide()
            return
        text, bg, fg, bd = STATUS_BADGES[record["status"]]
        self.status_label.setText(text)
        self.status_label.setStyleSheet(BADGE.format(bg=bg, fg=fg, bd=bd))
        note = ""
        if record.get("year_status") == "closed":
            note = f"🔒 السنة المالية {record['year_code']} مقفلة — لا يمكن تعديل التحويل ولا إلغاء ترحيله."
        elif record["status"] == "posted" and record.get("posted_by_name"):
            when = record["posted_at"].astimezone().strftime("%d/%m/%Y %H:%M") if record.get("posted_at") else ""
            note = f"✔ رحّله {ltr(record['posted_by_name'])} — {ltr(when)}"
        self.year_note.setText(note)
        self.year_note.setStyleSheet(f"color:{'#5B21B6' if record.get('year_status') == 'closed' else MUTED}; "
                                     "font-weight:800;")
        self.year_note.setVisible(bool(note))

    def fetch_record(self, record_id: Any) -> dict | None:
        return self.service.get_transfer(int(record_id))

    def fill_form(self, record: dict) -> None:
        self._filling = True
        try:
            self.number_edit.setText(transfer_label(record))
            self.date_edit.setDate(_qdate(record["transfer_date"]))
            self.description.setText(record.get("description") or "")
            self._show_status(record)
            self._fill_header_choices(record)
            for ln in record["lines"]:
                self._learn_item(ln)
                self._learn_unit(ln)
            self._lines = [{"item_id": int(ln["item_id"]), "unit_id": int(ln["unit_id"]), "qty": ln["qty"],
                            "layer_cost": ln.get("layer_cost")} for ln in record["lines"]]
            self._priced_at = self._pricing()
            self.clear_entry()
        finally:
            self._filling = False
        self._refresh_review()

    def clear_form(self) -> None:
        self._filling = True
        try:
            self.number_edit.setText("يصدر مع الترحيل")
            self.description.clear()
            self.date_edit.setDate(_qdate(dt.date.today()))
            self.status_label.setText("")
            self.status_label.setStyleSheet("")
            self.year_note.hide()
            self._lines = []
            self._default_warehouses()
            self.clear_entry()
        finally:
            self._filling = False
        self._clear_review()

    def collect(self) -> dict:
        return self._data()

    def save_record(self, payload: dict, record_id: Any) -> Any:
        return self.service.save_draft(None if record_id is None else int(record_id), payload,
                                       expected_version=self.current_version)

    def delete_record(self, record_id: Any) -> None:
        self.service.delete_transfer(int(record_id), expected_version=self.current_version)
