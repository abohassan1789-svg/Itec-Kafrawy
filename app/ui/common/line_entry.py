"""الصنف والسطر في شاشات المستندات: كارت «إضافة صنف» وأزراره، والسطر المفتوح للتعديل، وجدول السطور — من غير أي علم بسعر
التكلفة (ده في ``CostEntryMixin`` اللي بيورث من هنا).

الشاشة لازم تكتب ``_entry`` (السطر المكتوب) و``_select_row`` و``clear_entry`` و``_show_lines`` و``_refresh_review`` و
``_load_choices`` و``_fill_header_choices`` و``_fill_add_choices`` و``_search_dialog`` و``_document_label``، وتحدد
``MERGE_KEYS`` و``ADD_TEXT``.
الأسماء المستعملة: ``_lines`` · ``_sel`` · ``_items`` · ``_choices`` · ``_filling`` · ``mode`` · ``add_unit`` · ``item_edit`` ·
``add_title`` (عنوان الكارت).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.errors import BusinessError
from app.services.stock_ledger_service import fmt_qty
from app.ui.common import messages
from app.ui.common.base_screen import EDITING, export_rows_to_excel
from app.ui.common.document_style import _dec, button_qss


class LineEntryMixin:
    ADD_TEXT = "＋ إضافة صنف"
    NAME_COLUMN = 1                            # العمود اللي بياخد باقي عرض الجدول
    EXPORT_ALWAYS: tuple[int, ...] = ()        # أعمدة بتنزل في الإكسل حتى وهي مخفية
    MERGE_KEYS: tuple[str, ...] = ()           # سطر جديد زي سطر موجود في دول كلهم ← الكمية بتتجمع عليه

    # ---- البناء -----------------------------------------------------------------------
    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(6)
        head = QHBoxLayout()
        label = QLabel(title)
        label.setObjectName("sectionTitle")
        head.addWidget(label)
        head.addStretch(1)
        layout.addLayout(head)
        return card, layout, head

    def _field(self, label: str, widget: QWidget, button=None) -> QWidget:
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
            row.setSpacing(4)
            row.addWidget(widget, 1)
            row.addWidget(button)
            lay.addLayout(row)
        return box

    def _small_button(self, text: str, slot, tip: str = "") -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("lookupButton")
        button.setFixedSize(30, 28)
        button.setCursor(Qt.PointingHandCursor)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    @staticmethod
    def _entry_row(widgets: list[tuple[QWidget, int]], spacing: int = 8) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(spacing)
        for widget, stretch in widgets:
            row.addWidget(widget, stretch)
        return row

    def _make_lines_table(self, headers: list[str]) -> QTableWidget:
        """جدول السطور للعرض، والضغط على سطر بيفتحه في «إضافة صنف»."""
        self.lines_table = table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(30)
        self._fit_columns(True)
        table.horizontalHeader().setMinimumSectionSize(48)
        table.setMinimumHeight(140)
        table.cellClicked.connect(self._on_row)
        return table

    def _fit_columns(self, on: bool) -> None:
        """مقاس الأعمدة على المكتوب. بيقف وقت الكتابة: من غير كده كل خلية بتقيس الجدول كله (50 سطر = ثانية)."""
        header = self.lines_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents if on else QHeaderView.Fixed)
        if on:
            header.setSectionResizeMode(self.NAME_COLUMN, QHeaderView.Stretch)

    def _make_entry_buttons(self) -> list[QPushButton]:
        """«إضافة / تحديث» · «تفريغ / سطر جديد» · «حذف الصنف»."""
        self.add_button = QPushButton(self.ADD_TEXT)
        self.clear_button = QPushButton("✎ تفريغ")
        self.remove_button = QPushButton("🗑 حذف الصنف")
        buttons = [self.add_button, self.clear_button, self.remove_button]
        for button, style, slot in zip(buttons, (button_qss("green"), button_qss("white"), button_qss("white")
                                                 + "QPushButton { color:#DC2626; }"),
                                       (self.add_line, self.clear_entry, self.remove_line)):
            button.setStyleSheet(style)
            button.setFixedHeight(34)
            button.clicked.connect(slot)
        return buttons

    # ---- البحث والتصدير ------------------------------------------------------------------
    def _search_dialog(self) -> QDialog:
        """نافذة البحث (``selected_id`` = المستند المختار)."""
        raise NotImplementedError

    def _document_label(self) -> str:
        """رقم المستند المفتوح — اسم ملف الإكسل."""
        raise NotImplementedError

    def open_lookup(self) -> None:
        if self.mode in EDITING:
            return
        try:
            dialog = self._search_dialog()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر البحث", exc)
            return
        if dialog.exec() and dialog.selected_id is not None:
            self.load(dialog.selected_id)

    def _before_export(self) -> None:
        """بعد اختيار الملف وقبل قراية الجدول."""

    def _export_check(self, owner, visible: list[int]):  # noqa: ANN001, ANN202
        """آخر تأكيد قبل كتابة الملف."""
        return self.export_guard(owner)

    def export_excel(self) -> None:
        """سطور المستند زي الجدول (ومعاهم أعمدة ``EXPORT_ALWAYS`` المخفية)."""
        owner = self.export_owner()
        if not self.can("export") or not self._lines:
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self._document_label()}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        self._before_export()
        table = self.lines_table
        visible = [c for c in range(table.columnCount()) if c in self.EXPORT_ALWAYS or not table.isColumnHidden(c)]
        columns = [(str(c), table.horizontalHeaderItem(c).text()) for c in visible]
        rows = self._export_rows(visible)
        try:
            export_rows_to_excel(Path(path), self.TITLE, columns, rows, lambda _k, v, _r: v,
                                 before_save=self._export_check(owner, visible))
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

    # ---- مساعدات -----------------------------------------------------------------------
    @staticmethod
    def _set_combo(combo: QComboBox, value: Any, text: str | None = None) -> None:
        index = combo.findData(value)
        if index < 0 and value is not None and text:
            combo.addItem(f"{text} (موقوف)", value)
            index = combo.count() - 1
        combo.setCurrentIndex(max(index, 0) if combo.count() else -1)

    @staticmethod
    def _focus(edit: QLineEdit) -> None:
        edit.setFocus()
        edit.selectAll()

    def _editing(self) -> bool:
        return self.mode in EDITING and not self._filling

    def _record_status(self) -> str | None:
        return (self.current_record or {}).get("status") if self.current_id is not None else None

    def _units(self, item_id: Any) -> list[tuple[int, str, Decimal]]:
        return self._choices["units"].get(int(item_id), []) if item_id else []

    def _unit_factor(self, item_id: Any, unit_id: Any) -> Decimal:
        return next((f for u, _n, f in self._units(item_id) if u == unit_id), Decimal("1"))

    def _fill_units(self, item_id: Any, unit_id: Any = None) -> None:
        self.add_unit.blockSignals(True)
        self.add_unit.clear()
        for uid, name, factor in self._units(item_id):
            self.add_unit.addItem(name if factor == 1 else f"{name} ({fmt_qty(factor)})", uid)
        self._set_combo(self.add_unit, unit_id)
        self.add_unit.blockSignals(False)

    def _learn_item(self, src: dict[str, Any]) -> None:
        """صنف على سطر محفوظ اتسجّل على جهاز تاني بعد فتح الشاشة ← بياناته من السطر لحد «تحديث»."""
        item_id = int(src["item_id"])
        if item_id not in self._items:
            self._items[item_id] = {"id": item_id, "code": src["item_code"], "name": src["item_name"],
                                    "unit_id": src["base_unit_id"], "unit_name": src["base_unit_name"],
                                    "is_service": src.get("is_service", False)}
            self._choices["units"][item_id] = [(int(src["base_unit_id"]), src["base_unit_name"], Decimal("1"))]
            self._learn_unit(src)

    def _learn_unit(self, src: dict[str, Any]) -> None:
        """وحدة على سطر محفوظ مابقتش من وحدات الصنف — بمعاملها المحفوظ."""
        units = self._choices["units"].setdefault(int(src["item_id"]), [])
        if all(unit_id != int(src["unit_id"]) for unit_id, _name, _factor in units):
            units.append((int(src["unit_id"]), src["unit_name"], Decimal(src["factor"])))

    def _find_item(self) -> None:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        rows = [{"id": i["id"], "code": i["code"], "name": i["name"], "unit_name": i["unit_name"]}
                for i in self._choices["items"] if i["is_active"]]
        dialog = LookupDialog("الأصناف", [("code", "الكود"), ("name", "الاسم"), ("unit_name", "الوحدة")], rows,
                              parent=self)
        if dialog.exec() and dialog.selected_id is not None:
            self.item_edit.set_value(dialog.selected_id)
            self._after_item()

    # ---- السطر ---------------------------------------------------------------------------
    def _entry(self) -> dict[str, Any]:
        """السطر المكتوب في «إضافة صنف» — ``BusinessError`` لو فيه حاجة ناقصة أو ممنوعة."""
        raise NotImplementedError

    def _entry_refused(self) -> None:
        """بعد رسالة رفض السطر."""

    def _after_add(self) -> None:
        self.item_edit.setFocus()

    def add_line(self) -> None:
        if self.mode not in EDITING:
            return
        try:
            line = self._entry()
        except BusinessError as exc:
            messages.warn(self, "إضافة صنف", str(exc))
            self._entry_refused()
            return
        if 0 <= self._sel < len(self._lines):
            self._lines[self._sel] = line
        else:
            self._put_line(line)
        self.clear_entry()
        self._show_lines()
        self._refresh_review()
        self._after_add()

    def _put_line(self, line: dict[str, Any]) -> None:
        """سطر جديد — أو كميته على سطر زيه بالظبط."""
        same = next((ln for ln in self._lines if all(ln.get(k) == line.get(k) for k in self.MERGE_KEYS)), None)
        if same is None:
            self._lines.append(line)
        else:
            same["qty"] = _dec(same["qty"]) + line["qty"]

    def remove_line(self) -> None:
        if self.mode not in EDITING or not 0 <= self._sel < len(self._lines):
            return
        del self._lines[self._sel]
        self.clear_entry()
        self._show_lines()
        self._refresh_review()

    def _on_row(self, row: int, _col: int = 0) -> None:
        if 0 <= row < len(self._lines):
            self._select_row(row)

    def _select_row(self, row: int) -> None:
        raise NotImplementedError

    def _entry_buttons(self) -> None:
        editing = self.mode in EDITING
        updating = 0 <= self._sel < len(self._lines)
        self.add_button.setText("✎ تحديث السطر" if updating else self.ADD_TEXT)
        self.add_button.setStyleSheet(button_qss("blue" if updating else "green"))
        self.clear_button.setText("＋ سطر جديد" if updating else "✎ تفريغ")
        self.add_button.setEnabled(editing)
        self.clear_button.setEnabled(editing)
        self.remove_button.setEnabled(editing and updating)
        self.add_title.setText(f"🏷 تعديل السطر {self._sel + 1}" if updating else "🏷 إضافة صنف")

    def _reload_choices(self) -> None:
        """الاختيارات من جديد في الخانات (اللي اتضاف من جهاز تاني) — ولو السيرفر واقع اللي متحمّل بيفضل."""
        if self._load_choices():
            self._filling = True
            try:
                self._fill_header_choices()
                self._fill_add_choices()
            finally:
                self._filling = False

    def refresh_screen(self) -> None:
        self._reload_choices()
        super().refresh_screen()
        if self.current_id is None:
            self._refresh_review()


__all__ = ["LineEntryMixin"]
