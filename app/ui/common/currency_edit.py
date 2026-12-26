"""خانة العملة بأيقونة بحث 🔍 من غير قايمة منسدلة في الفواتير والمرتجعات (طلب المستخدم 2026-12-26 — زي خانة العميل).

نفس :class:`PartyEdit` (كود أو اسم ثم Enter · 🔍 · سهم ↓) بفرقين:

* القيمة = كود العملة نفسه (``"USD"``)، والعملات من اختيارات الشاشة المحمّلة (من غير استعلام جديد).
* **المستند لازم له عملة** ← الخانة مابتفضاش: مسحها بيرجّع المختار، والكلام اللي مالوش مطابق بيتعلّم أحمر والعملة
  المختارة زي ما هي، و:func:`currency_settled` بيوقف الحفظ لحد ما يتصلّح.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtWidgets import QWidget

from app.ui.common import messages
from app.ui.common.lookup_edit import BAD_STYLE
from app.ui.common.party_edit import PartyEdit

MULTI = "__multi__"
MULTI_ROW = {"id": MULTI, "code": "🌐", "name_ar": "متعدد العملات"}      # آخر صف في نافذة عملات الفاتورة
COLUMNS = (("code", "الكود"), ("name", "العملة"))


class CurrencyEdit(PartyEdit):
    """``rows()`` = عملات الشاشة (الأساسية الأول، واختيار زي «متعدد العملات» صف له ``id``) · ``short`` = الكود بس
    (الخانات الضيقة)."""

    def __init__(self, rows: Callable[[], list[dict]], *, short: bool = False) -> None:
        def fetch(code: str | None) -> list[dict]:
            found = [{**c, "id": c.get("id") or c["code"]} for c in rows()]
            return [r for r in found if code in (None, r["id"])]

        super().__init__("الكود… ثم Enter" if short else "كود أو اسم العملة… ثم Enter", fetch, "العملات",
                         columns=COLUMNS, label=(lambda r: r["code"]) if short else None)
        if short:
            self.setClearButtonEnabled(False)

    def set_party(self, value: Any, row: dict | None = None) -> None:
        """من غير إشارة (``None`` = الأساسية)."""
        if value is None:
            self._set(None, emit=False)
        else:
            self.set_saved(value, emit=False)

    def set_saved(self, code: str, emit: bool = True) -> None:
        """عملة مستند محفوظ: بتظهر حتى لو موقوفة، أو اتضافت من جهاز تاني بعد فتح الشاشة."""
        row = next((r for r in self._load(None) or [] if r["id"] == code), None)
        self._put(code, row or {"id": code, "code": code, "name_ar": code}, emit)

    # ---- القيمة مابتفضاش ------------------------------------------------------
    def _set(self, value: Any, emit: bool) -> None:
        """عملة مش موجودة أو موقوفة ← الأساسية."""
        rows = [r for r in self._load(None) or [] if self._usable(r)]
        row = next((r for r in rows if r["id"] == value), rows[0] if rows else None)
        self._put(row["id"] if row else None, row, emit)

    def _on_edited(self, _text: str) -> None:
        self.setStyleSheet("")

    def _resolve(self) -> None:
        if self.text().strip():
            super()._resolve()
        elif not self._searching and not self.isReadOnly():
            self._put(self._value, self._row, emit=False, text=self._text)

    def _reject(self, hits: int) -> None:
        self.setStyleSheet(BAD_STYLE)
        self.setToolTip(f"يوجد {hits} عملات مطابقة. أكمل الكتابة أو اختر بالبحث 🔍." if hits
                        else "لا توجد عملة مطابقة. اكتب الكود أو اختر بالبحث 🔍.")

    def settled(self) -> bool:
        """اللي ظاهر في الخانة هو العملة المختارة فعلاً."""
        self.resolve()
        return not self._typed()


def currency_settled(screen: QWidget, edit: CurrencyEdit) -> bool:
    """قبل الحفظ: عملة مكتوبة لم تُطابق لا يُحفظ المستند بغيرها في صمت."""
    if edit.settled():
        return True
    messages.warn(screen, "العملة", "العملة المكتوبة غير موجودة. اكتب كودها أو اخترها بالبحث 🔍.")
    return False


__all__ = ["MULTI", "MULTI_ROW", "CurrencyEdit", "currency_settled"]
