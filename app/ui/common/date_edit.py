"""خانة التاريخ بتاعة البرنامج كله — استعملها بدل ``QDateEdit`` في أي شاشة أو نافذة.

* **اليوم الأول:** البرنامج RTL، وQt بيعكس التنسيق (``yyyy/MM/dd``) لو اتحدد والخانة لسه RTL. هنا الخانة LTR من أول
  ما تتعمل، فترتيب النداءات بعد كده مابيفرقش.
* **اللي بيتكتب هو اللي بيتسجّل:** ``05112026`` و``05/11/2026`` و``5/11/2026`` كلهم 5 نوفمبر، حتى لو الشهر اللي ظاهر
  أقصر من اليوم (31/01 والخانة على فبراير). الأسهم والنتيجة المنسدلة شغل Qt زي ما هو.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QDateEdit

_FULL_DATE = re.compile(r"(\d\d)/?(\d\d)/?(\d{4})|(\d\d?)/(\d\d?)/(\d{4})")


class DateEdit(QDateEdit):
    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.setLayoutDirection(Qt.LeftToRight)
        self._typed = ""                                  # اللي اتكتب ورا بعضه من أول خانة اليوم
        self._section = -1                                # الجزء اللي آخر حرف وقّفنا عنده
        self._moved = False                               # Qt نقل للجزء ده لوحده بعد آخر رقم

    def keyPressEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        char, before = event.text(), self.currentSectionIndex()
        if before != self._section:                       # اتنقل بالماوس أو من الكود
            self._typed, self._moved = "", False
        if char == "/" and self._moved:                   # الـ «/» بعد النقل: من غيرها كانت بتنط جزء كمان
            self._moved = False
        else:
            super().keyPressEvent(event)
            self._moved = char.isdigit() and self.currentSectionIndex() != before
        self._section = self.currentSectionIndex()
        if not (char == "/" or char.isdigit()) or not (self._typed or before == 0):
            self._typed = ""
            return
        self._typed += char
        full = _FULL_DATE.fullmatch(self._typed)
        if full and self.displayFormat() == "dd/MM/yyyy":
            self._typed = ""
            day, month, year = (int(part) for part in full.groups() if part)
            date = QDate(year, month, day)
            if date.isValid() and self.minimumDate() <= date <= self.maximumDate():
                self.setDate(date)                        # Qt بيقيس اليوم على الشهر القديم فبيرفض 31 من غير رسالة
