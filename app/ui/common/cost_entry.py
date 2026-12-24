"""«إضافة صنف» بسعر التكلفة المختار — المشترك بين شاشات المستندات (البيع في المرحلة 7، والمرتجعات والتحويلات في 8).

الشاشة بتورث ``CostEntryMixin`` وتحط ``CostPanel`` جنب «إضافة صنف»؛ والمشترك هنا: تحميل أسعار الصنف في اللوحة، والرصيد
بعد سطور المستند نفسه، والاختيار على السطر المفتوح، والسطور اللي ناقصها السعر، والوقوف قبل الحفظ لو السعر الظاهر مااتأكدش،
وعمود «سعر التكلفة» وملء الجدول.

* ``COST_KEY`` = اسم سعر التكلفة على السطر (``layer_cost`` أو ``unit_cost``) · ``GOODS_IN`` = البضاعة داخلة: كل الأسعار
  بتظهر ومفيش منع برصيد.
* الشاشة لازم تكتب ``_cost_rows`` (قايمة الخدمة) و``_entry_unchanged`` و``_select_row`` و``_info_text``، ولو سطرها ممكن
  ياخد سعره من مستند تاني تكتب ``_linked_cost``.
* مكان الرصيد (الصنف، المخزن، النوع) من ``add_wh`` و``add_kind`` و``kind_combo``؛ واللي رصيد سطورها من رأس المستند
  (التحويلات) تكتب ``_entry_place`` و``_place`` و``_has_stock`` و``_panel_caption`` بدلهم.
* وكمان: ``service`` · ``_timer`` · ``_review`` · ``info_label`` · ``add_qty`` · ``add_price`` (أو ``_after_cost``).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QComboBox, QFileDialog, QWidget

from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.stock_ledger_service import KINDS, NO_COST, fmt_qty
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, export_rows_to_excel
from app.ui.common.cost_panel import CostPanel, cost_text
from app.ui.common.line_entry import LineEntryMixin
from app.ui.common.document_style import MARK_COLORS, _cell, _dec, num

ZERO = Decimal("0")
INFO_COLORS = {**MARK_COLORS, "": "#475569"}
NEED_BG = QColor("#FFF7ED")                    # السطر اللي فيه ✖


def cost_qss(base: str) -> str:
    """ستايل الفاتورة + خانات التكلفة. لون الـ item في الأساس كان بيغطّي الأحمر بتاع السطر الناقص."""
    return base.replace("QTableWidget::item { padding:3px; color:#374151; }",
                        "QTableWidget { color:#374151; }\nQTableWidget::item { padding:3px; }") + """
QWidget#keyField { background:#F0FDF4; border-radius:6px; }
QLabel#sumCaption { font-size:12px; font-weight:700; }
"""


def lines_without_cost(n: int) -> str:
    return {1: "سطر واحد ينقصه سعر التكلفة", 2: "سطران ينقصهما سعر التكلفة"}.get(
        n, f"{n} {'سطور' if n < 11 else 'سطرًا'} ينقصها سعر التكلفة")


class KindCombo(QComboBox):
    """«نوع البضاعة»: Enter بينقل للخانة اللي بعدها."""

    entered = Signal()

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.entered.emit()
            return
        super().keyPressEvent(event)


class CostEntryMixin(LineEntryMixin):
    SHOW_COSTS = True                          # نوع البضاعة وسعر التكلفة واللوحة
    COST_KEY = "layer_cost"
    GOODS_IN = False
    COST_COLUMN = 4
    PICK_ITEM_TEXT = "اختر الصنف"
    PICK_COST_TEXT = "اختر سعر التكلفة"
    PICK_ITEM_NOTE = "اختر الصنف لتظهر أسعاره التي عليها رصيد."
    NO_COSTS_NOTE = "لا يوجد رصيد لهذا الصنف في المخزن ونوع البضاعة المختارين."
    NO_COSTS_HINT = "\nالبيع بدون رصيد يحتاج إلى صلاحية «من غير رصيد»."
    OVER_HINT = "البيع بأكثر من الرصيد يحتاج إلى صلاحية «من غير رصيد»."

    def _init_costs(self) -> None:
        """قبل بناء الشاشة."""
        self._painting = False
        self._loading_entry = False
        self._found: list[dict[str, Any]] | None = []  # أسعار صنف «إضافة صنف» قبل سطور المستند · None = فشل التحميل
        self._panel_args: dict[str, Any] = {}
        self._filled_missing = False                   # السعر لسه متحطوط على سطر كان ناقصه
        self._read_cost_access()

    # ---- اللي الشاشة بتكتبه ------------------------------------------------------------
    def _cost_rows(self, place: tuple[int, int, str]) -> list[dict[str, Any]]:
        """أسعار (الصنف، المخزن، نوع البضاعة) من الخدمة."""
        raise NotImplementedError

    def _cost_rows_many(self, places: list[tuple[int, int, str]]) -> dict[tuple, list[dict[str, Any]]]:
        return {place: self._cost_rows(place) for place in places}

    def _entry_item_id(self) -> int | None:
        return self.item_edit.currentData()

    def _linked_cost(self) -> tuple[bool, Decimal | None]:
        """(السطر اللي في «إضافة صنف» سعره من مستند تاني ومايتغيّرش، السعر)."""
        return False, None

    def _entry_unchanged(self) -> bool:
        """«إضافة صنف» لسه زي السطر المفتوح (ما عدا سعر التكلفة)."""
        raise NotImplementedError

    def _info_text(self, item: dict[str, Any]) -> tuple[str, str]:
        """سطر المعلومات تحت الخانات ← (النص، درجته في ``INFO_COLORS``)."""
        raise NotImplementedError

    # ---- البناء -----------------------------------------------------------------------
    def _make_cost_panel(self) -> CostPanel:
        self.cost_panel = CostPanel()
        self.cost_panel.picked.connect(self._on_cost_picked)
        self.cost_panel.accepted.connect(self._on_cost_accepted)
        return self.cost_panel

    def _make_cost_fields(self) -> None:
        """خانتين «سعر التكلفة» و«الرصيد» (بعد ``_make_cost_panel``)."""
        self._cost_boxes = [self._key_field("سعر التكلفة", self.cost_panel.cost_edit, 108),
                            self._key_field("الرصيد", self.cost_panel.balance_edit, 96)]

    def _make_kind_field(self) -> None:
        """خانة «نوع البضاعة» لو على السطر."""
        self.add_kind = KindCombo()
        for kind, name in KINDS.items():
            self.add_kind.addItem(name, kind)
        self.add_kind.currentIndexChanged.connect(self._load_costs)
        self.add_kind.entered.connect(self._after_kind)
        self.add_kind_box = self._key_field("نوع البضاعة", self.add_kind, 92)

    def _key_field(self, label: str, widget: QWidget, width: int) -> QWidget:
        """خانات اختيار التكلفة بخلفية خضرا فاتحة زي النموذج."""
        box = self._field(label, widget)
        box.setObjectName("keyField")
        box.setAttribute(Qt.WA_StyledBackground)
        widget.setFixedWidth(width)
        return box

    # ---- الصلاحية ----------------------------------------------------------------------
    def _read_cost_access(self) -> None:
        self._show_cost = self.service.can_show_cost()
        self._see_cost = self.SHOW_COSTS and self.service.can_see_cost_price()
        self._can_pick = self.SHOW_COSTS and self.service.can_pick_cost()

    def _apply_cost_access(self) -> None:
        for box in (*self._cost_boxes, self.cost_panel):
            box.setVisible(self._can_pick)
        if not self._can_pick:
            self.cost_panel.load([])

    def _sync_cost_visibility(self) -> None:
        """الصلاحية ممكن تتسحب والشاشة مفتوحة."""
        could_pick = self._can_pick
        self._read_cost_access()
        self.lines_table.setColumnHidden(self.COST_COLUMN, not self._see_cost)
        if self._can_pick != could_pick:
            self._apply_cost_access()
            self._update_info()

    def _cost_guard(self, owner, with_cost: bool, show_cost: str):  # noqa: ANN001, ANN202
        """قبل كتابة الملف: ``export_guard`` + لو فيه سعر التكلفة، لسه معاه صلاحية يشوفه (``show_cost`` أو التسجيل)."""
        guard = self.export_guard(owner)

        def check() -> None:
            guard()
            if with_cost:
                PermissionService.require_any(self.code("view"), show_cost, self.code("create"), self.code("edit"))

        return check

    def export_excel(self) -> None:
        """سطور المستند زي الجدول (ومعاهم أعمدة ``EXPORT_ALWAYS`` المخفية) — وسعر التكلفة للي يشوفه بس."""
        owner = self.export_owner()
        if not self.can("export") or not self._lines:
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self._document_label()}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        self._sync_cost_visibility()
        table = self.lines_table
        visible = [c for c in range(table.columnCount()) if c in self.EXPORT_ALWAYS or not table.isColumnHidden(c)]
        columns = [(str(c), table.horizontalHeaderItem(c).text()) for c in visible]
        rows = self._export_rows(visible)
        try:
            export_rows_to_excel(Path(path), self.TITLE, columns, rows, lambda _k, v, _r: v,
                                 before_save=self._cost_guard(owner, self.COST_COLUMN in visible, self.service.SHOW_COST))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"تم تصدير {len(rows)} صنف.")

    def _export_rows(self, visible: list[int]) -> list[dict[str, str]]:
        """صفوف الإكسل زي الجدول، واسم الصنف من غير التنبيه اللي تحته (ممكن يكون فيه سعر تكلفة)."""
        def text(row: int, column: int) -> str:
            cell = self.lines_table.item(row, column)
            value = cell.text() if cell else ""
            return value.split("\n")[0] if column == self.NAME_COLUMN else value

        return [{str(c): text(r, c) for c in visible} for r in range(self.lines_table.rowCount())]

    # ---- السطر --------------------------------------------------------------------------
    def _factor(self) -> Decimal:
        return self._unit_factor(self._entry_item_id(), self.add_unit.currentData())

    def _place(self, ln: dict[str, Any]) -> tuple[int, int, str]:
        """(الصنف، المخزن، نوع البضاعة) — مكان رصيد السطر."""
        return (int(ln["item_id"]), int(ln["warehouse_id"]), ln.get("stock_kind") or self.kind_combo.currentData())

    def _has_stock(self, ln: dict[str, Any]) -> bool:
        return bool(ln.get("warehouse_id")) and not (self._items.get(int(ln["item_id"])) or {}).get("is_service")

    def _needs_cost(self, ln: dict[str, Any]) -> bool:
        return self._has_stock(ln) and ln.get(self.COST_KEY) is None

    def _base_qty(self, ln: dict[str, Any]) -> Decimal:
        return _dec(ln["qty"]) * self._unit_factor(ln["item_id"], ln["unit_id"])

    def _may_exceed(self) -> bool:
        return self.GOODS_IN or self.service.can_negative()

    # ---- اللوحة ---------------------------------------------------------------------------
    def _balances(self, place: tuple[int, int, str], rows: list[dict[str, Any]], skip: int = -1,
                  keep: Decimal | None = None) -> list[dict[str, Any]]:
        """أسعار المكان بعد باقي سطور المستند (ما عدا ``skip``): الخارجة بتنقص والداخلة بتزوّد. الخارجة: اللي فاضل منه حاجة
        بس، و``keep`` (سعر السطر نفسه) بيفضل ظاهر، ولو كله خلص صاحب «من غير رصيد» يشوفهم زي ما هم عشان يقدر يكمّل."""
        used: dict[Decimal, Decimal] = {}
        if self._record_status() != "posted":             # المرحّل سطوره في الرصيد خلاص
            for n, ln in enumerate(self._lines):
                if n != skip and self._has_stock(ln) and ln.get(self.COST_KEY) is not None and self._place(ln) == place:
                    cost = _dec(ln[self.COST_KEY])
                    used[cost] = used.get(cost, ZERO) + (self._base_qty(ln) if self.GOODS_IN else -self._base_qty(ln))
        left = [{"cost": r["cost"], "qty": r["qty"] + used.get(r["cost"], ZERO)} for r in rows]
        if keep is not None and all(r["cost"] != keep for r in left):
            left.append({"cost": keep, "qty": used.get(keep, ZERO)})
            left.sort(key=lambda r: r["cost"])
        if self.GOODS_IN or all(r["qty"] <= 0 for r in left) and self.service.can_negative():
            return left
        return [r for r in left if r["qty"] > 0 or r["cost"] == keep]

    def _load_costs(self, *_args: Any, cost: Decimal | None = None) -> None:
        """اللوحة على الصنف والمخزن والنوع اللي في «إضافة صنف» (``cost`` = سعر السطر اللي بيتعدّل)."""
        if self._loading_entry:
            return
        if self._can_pick:
            item = self._items.get(int(self._entry_item_id())) if self._entry_item_id() else None
            note, unit, caption = self.PICK_ITEM_NOTE, "", ""
            self._found = []
            linked, fixed = self._linked_cost()
            if item is not None and item.get("is_service"):
                note = "صنف خدمي — لا مخزون له ولا تكلفة."
            elif item is not None and self._entry_place():
                unit = item["unit_name"]
                caption = self._panel_caption(item)
                note = self.NO_COSTS_NOTE
                try:
                    self._found = self._cost_rows(self._entry_place())
                except Exception as exc:  # noqa: BLE001 - اللوحة بس اللي تقف، والمستند المفتوح زي ما هو
                    self._found = None
                    note = f"تعذّر تحميل أسعار التكلفة: {messages.error_text(exc)}"
                if linked:
                    cost = fixed
                    if self._found is not None:
                        self._found = [r for r in self._found if r["cost"] == fixed] or (
                            [] if fixed is None else [{"cost": fixed, "qty": ZERO}])
            if not self._entry_place():
                cost = None                                  # مالوش مكان رصيد ← مالوش سعر
            self._panel_args = {"unit_name": unit, "caption": caption, "note": note}
            self._show_costs(cost)
            self._adopt_single()
        self._update_info()

    def _open_cost(self) -> Decimal | None:
        """سعر السطر المفتوح — لو «إضافة صنف» لسه على صنفه (سعر صنف مايتعرضش على صنف تاني)."""
        ln = self._lines[self._sel] if 0 <= self._sel < len(self._lines) else None
        return ln[self.COST_KEY] if ln is not None and ln["item_id"] == self._entry_item_id() else None

    def _panel_caption(self, item: dict[str, Any]) -> str:
        return f"{item['name']} · {self.add_wh.currentText()} · {self.add_kind.currentText()}"

    def _entry_place(self) -> tuple[int, int, str] | None:
        item_id, wh = self._entry_item_id(), self.add_wh.currentData()
        return (int(item_id), int(wh), self.add_kind.currentData()) if item_id and wh else None

    def _panel_editable(self) -> bool:
        return self.mode in EDITING and not self._linked_cost()[0]

    def _show_costs(self, cost: Decimal | None) -> None:
        """اللوحة من آخر أسعار اتحمّلت بعد سطور المستند دلوقتي (من غير استعلام)."""
        place = self._entry_place()
        rows = self._balances(place, self._found, self._sel, cost) if place and self._found is not None else []
        self.cost_panel.editable = self._panel_editable()
        self.cost_panel.load(rows, cost=cost, **self._panel_args)

    def _reload_costs(self) -> None:
        """تاريخ المستند اتغيّر ← الرصيد بتاريخه الجديد، والمختار يفضل لو لسه عليه رصيد (وسعر السطر المفتوح حتى من غيره)."""
        chosen = self.cost_panel.cost()
        self._load_costs(cost=chosen if self._sel >= 0 else None)
        if chosen is not None and self.cost_panel.has(chosen):
            self.cost_panel.set_cost(chosen)
            self._update_info()

    def _recount(self) -> None:
        """سطور المستند اتغيّرت ← الرصيد في اللوحة، والمختار زي ما هو."""
        if self._can_pick and self._found:
            self._show_costs(self.cost_panel.cost())
        self._update_info()

    def _adopt_single(self) -> None:
        """السطر المفتوح ناقصه السعر ومافاضلش غير سعر واحد ← بيتحط عليه على طول."""
        if (self.mode in EDITING and 0 <= self._sel < len(self._lines) and self._needs_cost(self._lines[self._sel])
                and self.cost_panel.cost() is not None and self._entry_unchanged()):
            self._lines[self._sel][self.COST_KEY] = self.cost_panel.cost()
            self._timer.start()

    def _fill_costs(self, numbers: Any, *, drop_finished: bool = False) -> bool:
        """السطور اللي من غير تكلفة: الصنف اللي ليه سعر واحد بياخده، واللي ليه كذا سعر يستنى المستخدم.
        ``drop_finished`` = السعر اللي رصيده خلص بيتفضّى الأول. ``False`` = الأسعار مااتحملتش والسطور زي ما هي."""
        rows = [n for n in numbers if self._has_stock(self._lines[n])]
        if not rows or not self._can_pick:
            return True
        try:
            found = self._cost_rows_many(list({self._place(self._lines[n]) for n in rows}))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل أسعار التكلفة", exc)
            return False
        if drop_finished:
            for n in rows:
                if self._lines[n].get(self.COST_KEY) not in [r["cost"] for r in found[self._place(self._lines[n])]]:
                    self._lines[n][self.COST_KEY] = None
        for n in rows:
            ln = self._lines[n]
            if ln.get(self.COST_KEY) is None:
                place = self._place(ln)
                left = self._balances(place, found[place], n)
                if len(left) == 1:
                    ln[self.COST_KEY] = left[0]["cost"]
        return True

    def _recheck_costs(self, numbers: Any) -> list[int]:
        """مكان رصيد السطور دي اتغيّر (النوع أو المخزن): السعر اللي مالوش رصيد في المكان الجديد بيتفضّى، والوحيد بيتحط، ولو
        الأسعار مااتحملتش بيتفضّوا كلهم. بيرجّع أرقام السطور اللي سعرها اتغيّر."""
        was = {n: self._lines[n].get(self.COST_KEY) for n in numbers}
        if not self._fill_costs(was, drop_finished=True):
            for n in was:
                self._lines[n][self.COST_KEY] = None
        return [n + 1 for n, cost in was.items() if cost is not None and self._lines[n][self.COST_KEY] != cost]

    def _tell_changed_costs(self, title: str, changed: list[int]) -> None:
        if changed:
            messages.info(self, title, f"تغيّر سعر التكلفة في السطور: {'، '.join(map(str, changed))} — راجعها قبل الترحيل.")

    def _fill_missing_costs(self) -> None:
        """بداية تعديل مسودة فيها سطور من غير سعر تكلفة: الوحيد بيتحط، واللوحة على أول ناقص."""
        missing = [n for n, ln in enumerate(self._lines) if self._needs_cost(ln)] if self.mode == "edit" else []
        if missing and self._can_pick:
            self._fill_costs(missing)
            self._refresh_review()
            self._go_missing()

    def _go_missing(self) -> bool:
        """اللوحة على أول سطر ناقصه سعر التكلفة."""
        if not self._can_pick or self.mode not in EDITING:
            return False
        for row, ln in enumerate(self._lines):
            if self._needs_cost(ln):
                self._select_row(row)                    # السعر الوحيد الباقي بيتحط لوحده ← اللي بعده
                if self._needs_cost(ln):
                    return True
        return False

    def _missing_text(self) -> str:
        """«سطران ينقصهما سعر التكلفة» (فاضي = مفيش ناقص)."""
        count = sum(self._needs_cost(ln) for ln in self._lines) if self._can_pick else 0
        return lines_without_cost(count) if count and self._record_status() != "posted" else ""

    # ---- تخطي الرصيد (الخارجة بس) -------------------------------------------------------------
    def _over_text(self, ln: dict[str, Any], have: Decimal) -> str:
        """رسالة تخطي رصيد السعر (فاضية = مسموح)."""
        need = self._base_qty(ln)
        if need <= have or self._may_exceed():
            return ""
        item = self._items[int(ln["item_id"])]
        return (f"رصيد «{item['name']}» على سعر التكلفة {cost_text(_dec(ln[self.COST_KEY]))} هو "
                f"{fmt_qty(max(have, ZERO))} {item['unit_name']}، والكمية المطلوبة {fmt_qty(need)} {item['unit_name']}.\n"
                f"قلّل الكمية{'' if self._linked_cost()[0] else ' أو اختر سعر تكلفة آخر'}. {self.OVER_HINT}")

    def _over_in_table(self, row: int, **change: Any) -> bool:
        """الكمية أو الوحدة زادت في الجدول عن رصيد سعر السطر ← رسالة والتعديل مايتسجّلش."""
        old = self._lines[row]
        new = {**old, **change}
        if (not self._can_pick or old.get(self.COST_KEY) is None or not self._has_stock(old)
                or self._base_qty(new) <= self._base_qty(old) or self._may_exceed()):
            return False
        cost, place = _dec(old[self.COST_KEY]), self._place(old)
        try:
            found = self._cost_rows(place)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل أسعار التكلفة", exc)
            return True
        have = next(r["qty"] for r in self._balances(place, found, row, cost) if r["cost"] == cost)
        text = self._over_text(new, have)
        if text:
            messages.warn(self, "الرصيد لا يكفي", text)
        return bool(text)

    # ---- الاختيار -----------------------------------------------------------------------------
    def _on_cost_picked(self, cost: Decimal) -> None:
        """سطر من الجدول من غير تعديل تاني فيه ← السعر بيتحط عليه على طول (والانتقال للي بعده في ``_on_cost_accepted``:
        اللي ساب الخانة بس بيفضل على نفس السطر)."""
        self._recount()
        if self.mode in EDITING and 0 <= self._sel < len(self._lines) and self._entry_unchanged():
            ln = self._lines[self._sel]
            was = ln.get(self.COST_KEY)
            text = self._over_text({**ln, self.COST_KEY: cost}, self.cost_panel.available())
            if text:
                messages.warn(self, "الرصيد لا يكفي", text)
                self.cost_panel.set_cost(None if was is None else _dec(was))
            else:
                ln[self.COST_KEY] = cost
                self._filled_missing = self._filled_missing or was is None
                self._show_lines()
                self._timer.start()
        self._update_info()

    def _on_cost_accepted(self) -> None:
        """ضغطة على السعر أو Enter: السطر اللي كان ناقصه ← الناقص اللي بعده · غير كده ← السعر."""
        if self._filled_missing and not self._go_missing():
            self.clear_entry()
        if not self._entry_item_id():
            self.item_edit.setFocus()
        elif self.cost_panel.needs_choice():
            self.cost_panel.cost_edit.setFocus()
        else:
            self._after_cost()

    def _after_cost(self) -> None:
        """الخانة اللي بعد سعر التكلفة."""
        self._focus(self.add_price)

    def _entry_refused(self) -> None:
        if self.cost_panel.needs_choice() and self._can_pick:
            self.cost_panel.cost_edit.setFocus()

    def _entry_cost(self, line: dict[str, Any]) -> Decimal | None:
        """سعر التكلفة للسطر اللي في «إضافة صنف» بعد التأكد من رصيده. ``None`` = السطر كان ناقصه أصلًا ويفضل متعلّم."""
        panel, old = self.cost_panel, self._lines[self._sel] if 0 <= self._sel < len(self._lines) else None
        self._recount()
        cost = panel.cost()
        if self._found is None:                          # الأسعار مااتحملتش: التعديل اللي مابيزوّدش البضاعة الخارجة بس
            if (old is not None and old.get(self.COST_KEY) == cost and self._has_stock(old)
                    and self._place(old) == self._place(line)
                    and (self.GOODS_IN or self._base_qty(line) <= self._base_qty(old))):
                return cost
            raise BusinessError(panel.note_label.text())
        if cost is None:
            if old is not None and old.get(self.COST_KEY) is None:
                return None
            raise BusinessError(f"{NO_COST} أولًا." if panel.rows() else panel.note_label.text() + self.NO_COSTS_HINT)
        text = self._over_text({**line, self.COST_KEY: cost}, panel.available())
        if text:
            raise BusinessError(text)
        return cost

    def _cost_settled(self) -> bool:
        """السعر الظاهر في اللوحة هو اللي على السطر المفتوح — وإلا المستند يتسجّل بسعر غير اللي المستخدم شايفه."""
        if self.mode in EDITING and self._can_pick and 0 <= self._sel < len(self._lines):
            shown, cost = self.cost_panel.cost(), self._lines[self._sel].get(self.COST_KEY)
            if shown is not None and (cost is None or _dec(cost) != shown):
                messages.warn(self, "سعر التكلفة", f"السعر المختار للسطر {self._sel + 1} لم يُعتمد بعد — اضغط "
                                                   "«تحديث السطر» لاعتماده، أو «سطر جديد» لتركه كما كان.")
                return False
        return True

    # ---- التنقّل والمعلومات --------------------------------------------------------------------
    def _after_item(self) -> None:
        """الصنف ← نوع البضاعة (ولو مقفول ← سعر التكلفة، والخدمي ← السعر على طول)."""
        if self.SHOW_COSTS and self._entry_item_id():
            if self.add_kind.isEnabled():
                self.add_kind.setFocus()
            else:
                self._after_kind()

    def _after_kind(self) -> None:
        if self.cost_panel.needs_choice():
            self._focus(self.cost_panel.cost_edit)
        else:
            self._after_cost()

    def _after_price(self) -> None:
        self._focus(self.add_qty)

    def _update_info(self, *_args: Any) -> None:
        item = self._items.get(int(self._entry_item_id())) if self._entry_item_id() else None
        text, level = (self.PICK_ITEM_TEXT, "") if item is None else self._info_text(item)
        self.info_label.setText(text)
        self.info_label.setStyleSheet(f"color:{INFO_COLORS[level]};")

    def _after_text(self, unit: str) -> tuple[str, str]:
        """رصيد السعر المختار بعد الكمية المكتوبة ← (النص، درجته)."""
        cost, have = self.cost_panel.cost_edit.text(), self.cost_panel.available()
        need = _dec(self.add_qty.text()) * self._factor()
        if self.GOODS_IN:
            return f"يصبح رصيد سعر التكلفة {cost}: {fmt_qty(have + need)} {unit}", ""
        if need <= have:
            return f"يبقى من هذا السعر: {fmt_qty(have - need)} {unit}", ""
        short = f"رصيد سعر التكلفة {cost} هو {fmt_qty(max(have, ZERO))} {unit}، والمطلوب {fmt_qty(need)}"
        return (f"⚠ {short} — مسموح بصلاحيتك", "warn") if self._may_exceed() else (f"✖ {short}", "no")

    def _cost_info(self, item: dict[str, Any], parts: list[str]) -> tuple[str, str]:
        """سطر المعلومات: السعر المختار ورصيده بعد الكمية، وبعدهم ``parts``."""
        if not self._can_pick:
            return " · ".join(parts), ""
        if not self.cost_panel.rows():
            return "✖ " + self.cost_panel.note_label.text(), "no"
        text, level = "", ""
        if self.mode in EDITING:
            text, level = (self.PICK_COST_TEXT, "") if self.cost_panel.cost() is None else self._after_text(item["unit_name"])
        return " · ".join([text, *parts] if text else parts), level

    def _factor_text(self, item: dict[str, Any]) -> list[str]:
        factor = self._factor()
        name = next((n for u, n, _f in self._units(item["id"]) if u == self.add_unit.currentData()), "")
        return [f"{name} = {fmt_qty(factor)} {item['unit_name']}"] if factor != 1 else []

    # ---- الجدول -----------------------------------------------------------------------------
    def _sync_entry(self, row: int, *values: Any) -> None:
        """اللي اتعدّل في الجدول ينزل في السطر المفتوح تحت (الخانة دي بس)، والمتبقي في اللوحة يتحسب من جديد.
        ``values`` = خانة ثم قيمتها…"""
        if row == self._sel:
            self._loading_entry = True
            try:
                for widget, value in zip(values[::2], values[1::2]):
                    if isinstance(widget, QComboBox):
                        self._set_combo(widget, value)
                    else:
                        widget.setText(num(value))
            finally:
                self._loading_entry = False
        self._recount()

    def _tint_rows(self) -> None:
        """السطر المفتوح تحت بلون التحديد، والسطر اللي فيه ✖ بلون (لون الخلية بيغطّي التحديد)."""
        table = self.lines_table
        if 0 <= self._sel < table.rowCount():                # selectRow مابيحددش حاجة هنا، والخلية الحالية ماتتحركش
            table.selectionModel().select(table.model().index(self._sel, self.NAME_COLUMN),
                                          QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        marks = (self._review or {}).get("lines") or {}
        was, self._painting = self._painting, True
        try:
            for r in range(table.rowCount()):
                need = r != self._sel and marks.get(r + 1, ("",))[0] == "no"
                for column in range(table.columnCount()):
                    cell = table.item(r, column)
                    if cell is not None:
                        cell.setBackground(NEED_BG if need else QBrush())
        finally:
            self._painting = was

    def _line_costs(self) -> dict[int, list[Decimal]]:
        """أسعار كل صنف في سطور المستند (عشان سعرين زي بعض في رقمين عشريين يبانوا بكل الكسور)."""
        costs: dict[int, list[Decimal]] = {}
        for ln in self._lines:
            if ln.get(self.COST_KEY) is not None:
                costs.setdefault(int(ln["item_id"]), []).append(_dec(ln[self.COST_KEY]))
        return costs

    def _cost_cell(self, ln: dict[str, Any], costs: Any, stock: bool, posted: bool):  # noqa: ANN202 - QTableWidgetItem
        """«سعر التكلفة» في الجدول (الضغط عليه بينزّل السطر واللوحة تعرض أسعاره)."""
        cost = ln.get(self.COST_KEY)
        if not self._see_cost:
            return _cell("")
        if not stock or (cost is None and posted):
            return _cell("—")
        if cost is None:
            return _cell("اختر السعر", color=MARK_COLORS["no"], bold=True)
        cell = _cell(cost_text(_dec(cost), costs), number=True)
        cell.setToolTip(f"سعر تكلفة الوحدة الأساسية: {num(cost)}")
        return cell


__all__ = ["CostEntryMixin", "KindCombo", "ZERO", "cost_qss", "lines_without_cost"]
