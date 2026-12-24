"""خانة الطرف (العميل · المورد …) من غير قايمة منسدلة (طلب المستخدم 2026-12-22 — عشان الشاشة تفتح أسرع).

الأسماء **مابتتحمّلش مع فتح الشاشة**: ``fetch(None)`` = كل الأطراف (وقت البحث بس) · ``fetch(id)`` = الطرف ده لوحده
(بيانات المختار: الرقم الضريبي · العملة · الحد…).

* بتكتب وتدوس **Enter**: كود كامل أو مطابق واحد ← بيتختار · غير كده ← نافذة البحث بتفتح متفلترة باللي كتبته.
* **🔍** (``search_button()`` جنب الخانة، أو ``add_search_icon()`` جواها في الجداول) أو سهم ↓ ← نافذة البحث.
* سيبان الخانة بكلام مالوش مطابق واحد ← أحمر والقيمة فاضية (زي :class:`LookupEdit`).

``set_items`` بترجّعها خانة عادية باختيارات ثابتة (زي حساب الشريك في القيد)، و``set_source`` بترجّعها للبحث —
و:func:`account_party` بتختار بينهم لخلية الطرف في سطر القيد حسب حسابه.
"""

from __future__ import annotations

from functools import partial
from typing import Any, Callable, Sequence

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QAction, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QLineEdit, QPushButton, QWidget

from app.services.journal_service import PARTY_COLUMNS, PARTY_LABELS
from app.ui.common import messages
from app.ui.common.lookup_edit import LookupEdit

Fetch = Callable[[int | None], list[dict]]
INACTIVE = " (موقوف)"
SUPPLIER_COLUMNS = (("code", "الكود"), ("name_ar", "الاسم"), ("currency_code", "العملة"))
COLUMNS = (("code", "الكود"), ("name", "الاسم"))
PARTY_TITLES = {"customer": "العملاء", "supplier": "الموردين", "employee": "الموظفين", "partner": "الشركاء",
                "engineer": "مهندسين المبيعات"}
BUTTON_STYLE = ("QPushButton { background:#137A38; color:#FFFFFF; border:none; border-radius:6px; font-weight:800; }"
                "QPushButton:hover { background:#0F6A30; } QPushButton:disabled { background:#CBD5E1; }")


def party_name(row: dict) -> str:
    return row.get("name_ar") or row.get("name") or ""


def _search_icon() -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    font = painter.font()
    font.setPixelSize(22)
    painter.setFont(font)
    painter.drawText(QRect(0, 0, 32, 32), Qt.AlignCenter, "🔍")
    painter.end()
    return QIcon(pixmap)


class PartyEdit(LookupEdit):
    """``extras`` = اختيارات ثابتة فوق الأطراف: ``[(القيمة، النص)]`` زي ``(0, "👥 كل العملاء")``.
    ``to_row`` = صف النافذة من صف الطرف (للأعمدة الزيادة) · ``include_inactive`` للتقارير."""

    def __init__(self, placeholder: str, fetch: Fetch | None = None, title: str = "العملاء", *,
                 columns: Sequence[tuple[str, str]] = COLUMNS, to_row: Callable[[dict], dict] | None = None,
                 extras: Sequence[tuple[Any, str]] = (), include_inactive: bool = False,
                 label: Callable[[dict], str] | None = None, window_size: tuple[int, int] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(placeholder, parent)
        self._window_size = window_size              # مقاس نافذة البحث (None = المعتاد)
        self._completer.setParent(self._model)       # من غيرها Qt بيمسح الاقتراحات مع setCompleter(None)
        self._columns, self._to_row, self._include_inactive = columns, to_row, include_inactive
        self._label = label or (lambda r: f"{r['code']} — {party_name(r)}")
        self._row: dict | None = None               # صف المختار (None = لسه ماتجابش)
        self._text = ""
        self._searching = False
        self._icon: QAction | None = None
        self._fetch: Fetch | None = None
        self._extras: list[tuple[Any, str]] = []
        if fetch is not None:
            self.set_source(fetch, title, extras=extras)

    # ---- المصدر ------------------------------------------------------------
    def set_source(self, fetch: Fetch, title: str, *, extras: Sequence[tuple[Any, str]] = (),
                   placeholder: str | None = None) -> None:
        """البحث في القاعدة وقت الطلب — والقيمة بتفضى (أو أول اختيار ثابت)."""
        self._fetch, self._title, self._extras = fetch, title, list(extras)
        self.setCompleter(None)
        self._show_icon()
        self._rows = []
        self.setPlaceholderText(placeholder or self._placeholder)
        self._set(self._extras[0][0] if self._extras else None, emit=False)

    def set_items(self, rows, value=None, missing_text=None, placeholder=None) -> None:  # noqa: ANN001
        self._fetch, self._extras = None, []
        self.setCompleter(self._completer)
        self._show_icon()
        super().set_items(rows, value, missing_text, placeholder)

    def set_party(self, value: Any, row: dict | None = None) -> None:
        """قيمة المستند المفتوح (من غير إشارة) — الموقوف بيظهر بعلامته. ``row`` لو بياناته معانا (من غير استعلام)."""
        if value is None or any(v == value for v, _t in self._extras):
            self._set(value, emit=False)
            return
        row = row or self._one(value)
        self._put(value if row else None, row, emit=False)

    def first_value(self) -> Any:
        return super().first_value() if self._fetch is None else self._extras[0][0] if self._extras else None

    def reload(self) -> None:
        """«تحديث» (من غير إشارة): بيانات المختار من جديد — ولو اتمسح يرجع لأول اختيار ثابت («الكل»)."""
        self.set_party(self._value)
        if self._value is None and self._extras:
            self.set_party(self._extras[0][0])

    def row(self) -> dict | None:
        """بيانات المختار (``None`` لو فاضي أو اختيار ثابت)."""
        return self._row if self._value is not None else None

    # ---- البيانات ----------------------------------------------------------
    def _load(self, party_id: int | None) -> list[dict] | None:
        """``None`` = القاعدة ماردتش (والرسالة ظهرت)."""
        self._searching = True                       # الرسالة بتاخد التركيز ← ماتحكمش على الخانة تاني
        try:
            return self._fetch(party_id) if self._fetch else []
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, f"تعذّر تحميل {self._title}", exc)
            return None
        finally:
            self._searching = False

    def _one(self, value: Any) -> dict | None:
        return next(iter(self._load(int(value)) or []), None)

    def _text_for(self, row: dict) -> str:
        return self._label(row) + ("" if row.get("is_active", True) else INACTIVE)

    def _usable(self, row: dict) -> bool:
        return self._include_inactive or bool(row.get("is_active", True))

    # ---- القيمة ------------------------------------------------------------
    def _text_of(self, value: Any) -> str:
        if self._fetch is None:
            return super()._text_of(value)
        return self._text if value is not None and value == self._value else ""

    def _set(self, value: Any, emit: bool) -> None:
        if self._fetch is None:
            super()._set(value, emit)
            return
        extra = next((t for v, t in self._extras if value is not None and v == value), None)
        if value is None or extra is not None:
            self._put(value, None, emit, extra or "")
            return
        row = self._row if value == self._value and self._row else self._one(value)
        self._put(value if row and self._usable(row) else None, row, emit)

    def _put(self, value: Any, row: dict | None, emit: bool, text: str | None = None) -> None:
        changed = value != self._value
        self._value = value
        self._row = row if value is not None else None
        self._text = "" if value is None else text if text is not None else self._text_for(row or {})
        self.blockSignals(True)
        self.setText(self._text)
        self.setCursorPosition(0)
        self.blockSignals(False)
        self.setStyleSheet("")
        self.setToolTip("")
        if emit and changed:
            self.value_changed.emit(value)

    # ---- البحث -------------------------------------------------------------
    def _hits(self, text: str, rows: list[dict]) -> list[tuple[Any, dict | None]]:
        """المطابقين: كود كامل أو النص كله الأول، وإلا اللي فيه الكلام."""
        needle = " ".join(text.split()).casefold()
        items = [(int(r["id"]), str(r["code"]), " ".join(self._text_for(r).split()), r) for r in rows if self._usable(r)]
        texts = [(v, "", t, None) for v, t in self._extras] + items
        exact = [i for i in texts if i[2].casefold() == needle or (i[1] and i[1].casefold() == needle)]
        return [(i[0], i[3]) for i in exact or [i for i in texts if needle in i[2].casefold()]]

    def _pick(self, value: Any, row: dict | None) -> None:
        if row is None:
            self._set(value, emit=True)
        else:
            self._put(value, row, emit=True)

    def resolve(self) -> None:
        """يحكم على اللي مكتوب دلوقتي (قبل الحفظ من غير ما الخانة تتساب)."""
        self._resolve()

    def _typed(self) -> str:
        """الكلام المكتوب اللي لسه مااتختارش (فاضي لو الخانة على المختار)."""
        text = " ".join(self.text().split())
        return "" if self._value is not None and text == " ".join(self._text.split()) else text

    def _resolve(self) -> None:
        if self._fetch is None:
            super()._resolve()
            return
        if self._searching or self.isReadOnly():
            return
        text = self._typed()
        if not text:
            if not self.text().strip():
                self._set(None, emit=True)
            return
        hits = self._hits(text, self._load(None) or [])
        if len(hits) == 1:
            self._pick(*hits[0])
        else:
            self._reject(len(hits))

    def open_search(self) -> None:
        """نافذة البحث — متفلترة باللي مكتوب في الخانة ولسه مااتختارش."""
        if self._fetch is not None and self.isEnabled():
            rows = self._load(None)
            if rows is not None:
                self._search(self._typed(), rows)

    def _search(self, text: str, rows: list[dict]) -> None:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        rows = [r for r in rows if self._usable(r)]
        shown = [{"id": v, "code": "—", self._columns[1][0]: t} for v, t in self._extras]
        shown += [(self._to_row(r) if self._to_row else {**r, "name": party_name(r)}) | {"id": int(r["id"])}
                  for r in rows]
        self._searching = True                       # النافذة بتاخد التركيز ← ``editingFinished`` مايحكمش قبل الاختيار
        try:
            dialog = LookupDialog(self._title, self._columns, shown, parent=self.window(), text=text)
            if self._window_size:
                room = self.screen().availableGeometry()      # لا تتجاوز شاشة الجهاز الصغيرة
                dialog.resize(min(self._window_size[0], room.width() - 40), min(self._window_size[1], room.height() - 60))
            picked = dialog.selected_id if dialog.exec() else None
        finally:
            self._searching = False
        if picked is not None:
            self._pick(picked, next((r for r in rows if int(r["id"]) == picked), None)
                       if all(v != picked for v, _t in self._extras) else None)
            self.setFocus()
        elif text:
            self._reject(len(self._hits(text, rows)))     # اتقفلت من غير اختيار ← الكلام مش عميل متختار

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        if self._fetch is not None and not self.isReadOnly():
            if event.key() == Qt.Key_Down:
                self.open_search()
                return
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                text = self._typed()
                if text:
                    rows = self._load(None)
                    hits = self._hits(text, rows or [])
                    if len(hits) == 1:
                        self._pick(*hits[0])
                    elif rows is not None:
                        self._search(text, rows)
                    return
            QLineEdit.keyPressEvent(self, event)
            return
        super().keyPressEvent(event)

    # ---- 🔍 ------------------------------------------------------------------
    def search_button(self, width: int = 34, height: int = 30) -> QPushButton:
        """زرار 🔍 الأخضر اللي بيتحط جنب الخانة (الشاشة بتقفله وتفتحه مع الخانة)."""
        button = QPushButton("🔍")
        button.setFixedSize(width, height)
        button.setAutoDefault(False)                 # جوه نافذة: Enter في خانة تانية مايضغطش عليه
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(BUTTON_STYLE)
        button.setToolTip("بحث واختيار من القايمة")
        button.clicked.connect(self.open_search)
        return button

    def add_search_icon(self) -> None:
        """🔍 جوه الخانة نفسها (خلايا الجداول) — بتستخبى مع الاختيارات الثابتة (مفيش بحث)."""
        self._icon = self.addAction(_search_icon(), QLineEdit.TrailingPosition)
        self._icon.setToolTip("بحث واختيار من القايمة")
        self._icon.triggered.connect(self.open_search)
        self._show_icon()

    def _show_icon(self) -> None:
        if self._icon is not None:
            self._icon.setVisible(self._fetch is not None)


ORDER_WINDOW = (1080, 680)
ORDER_COLUMNS = (("code", "رقم الأمر"), ("name", "المشروع"), ("customer_name", "العميل"))


def order_edit(fetch: Fetch) -> PartyEdit:
    """خانة أمر التوريد (اختيارية): ``fetch(None)`` وقت البحث · ``fetch(id)`` للأمر المختار وحده."""
    return PartyEdit("رقم الأمر أو اسمه… ثم Enter (اختياري)", fetch, "أوامر التوريد", columns=ORDER_COLUMNS,
                     to_row=lambda p: {**p, "customer_name": p.get("customer_name") or "—"},
                     label=lambda p: f"{p['code']} · {p['name']}", window_size=ORDER_WINDOW)


def fill_order_customer(order: PartyEdit, customer: PartyEdit) -> None:
    """اختيار أمر توريد يملأ عميله، ويبدّله لو كان المختار عميلاً آخر (أمر بلا عميل لا يغيّر شيئاً)."""
    owner = (order.row() or {}).get("customer_id")
    if owner and owner != customer.currentData():
        customer.set_value(int(owner))


def drop_other_order(order: PartyEdit, customer: PartyEdit) -> None:
    """بعد تغيير العميل: أمر مقفول أو لعميل آخر لا يبقى مختاراً."""
    row, owner = order.row(), customer.currentData()
    if row and (row["status"] != "open" or (owner and row["customer_id"] not in (None, owner))):
        order.set_party(None)


def order_settled(screen: QWidget, edit: PartyEdit) -> bool:
    """قبل الحفظ: نص مكتوب لم يُطابق أمراً لا يُحفظ المستند بدونه في صمت."""
    edit.resolve()
    if edit.currentData() is None and edit.text().strip():
        messages.warn(screen, "أمر التوريد", "أمر التوريد المكتوب غير موجود. اختره بالبحث 🔍 أو امسح الخانة.")
        return False
    return True


def account_party(edit: PartyEdit, account: dict | None, parties: Callable[..., list[dict]], no_party: str,
                  line: dict | None = None) -> bool:
    """خلية الطرف في سطر قيد حسب حسابه — ``True`` لو الحساب ليه طرف (الشاشة بتفتح الخلية).

    حساب رقابة ← بحث في نوعه (``parties(kind, party_id)``) · حساب شريك (0042) ← الشريك صاحبه بس ومتملّي لوحده ·
    غيره ← فاضية ومكتوب فيها ``no_party``. ``line`` = سطر محفوظ: طرفه بيظهر من بياناته من غير استعلام."""
    kind = (account or {}).get("party_kind")
    if not kind:
        edit.set_items([], placeholder=no_party)
        return False
    owner = account.get("owner_partner_id")
    if owner:
        code = account["owner_partner_code"]
        edit.set_items([(owner, code, f"{code} — {account['owner_partner_name']}")], owner)
        return True
    edit.set_source(partial(parties, kind), PARTY_TITLES[kind],
                    placeholder=f"{PARTY_LABELS[kind]} * — كود أو اسم ثم Enter")      # الخلية ضيّقة ← النوع الأول
    line = line or {}
    edit.set_party(next((line[c] for c in PARTY_COLUMNS.values() if line.get(c)), None),
                   {"code": line.get("party_code"), "name_ar": line.get("party_name"),
                    "is_active": line.get("party_active", True)})
    return True
