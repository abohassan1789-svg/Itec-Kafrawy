"""خانة التاريخ بتاعة البرنامج كله — استعملها بدل ``QDateEdit`` في أي شاشة أو نافذة.

* **اليوم الأول:** البرنامج RTL، وQt بيعكس التنسيق (``yyyy/MM/dd``) لو اتحدد والخانة لسه RTL. هنا الخانة LTR من أول
  ما تتعمل، فترتيب النداءات بعد كده مابيفرقش.
* **اللي بيتكتب هو اللي بيتسجّل:** ``05112026`` و``05/11/2026`` و``5/11/2026`` كلهم 5 نوفمبر، حتى لو الشهر اللي ظاهر
  أقصر من اليوم (31/01 والخانة على فبراير). الأسهم والنتيجة المنسدلة شغل Qt زي ما هو.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QDate, Qt, QSignalBlocker, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QDateEdit, QToolTip, QWidget

from app.services.errors import BusinessError
from app.ui.common import messages

_FULL_DATE = re.compile(r"(\d\d)/?(\d\d)/?(\d{4})|(\d\d?)/(\d\d?)/(\d{4})")


class DateEdit(QDateEdit):
    rejectedDate = Signal(str)

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.setLayoutDirection(Qt.LeftToRight)
        self._typed = ""                                  # اللي اتكتب ورا بعضه من أول خانة اليوم
        self._section = -1                                # الجزء اللي آخر حرف وقّفنا عنده
        self._moved = False                               # Qt نقل للجزء ده لوحده بعد آخر رقم

        self._origin = None
        self._error = ""
        self._calendar = None                             # النتيجة اللي اتوصّلنا بيها (بتتعمل عند أول غلطة بس)
        self.dateChanged.connect(self._accepted)

    def _accepted(self, *_):
        if self._error:
            self._error = ""
            self.lineEdit().setStyleSheet(self._old_style)
            self.setToolTip(self._old_tip)
            QToolTip.hideText()

    def setDate(self, date):  # noqa: N802
        self._typed, self._origin, self._moved = "", None, False
        corrected = bool(self._error) and date == self.date()
        self._accepted()
        super().setDate(date)
        if corrected:
            self.dateChanged.emit(date)

    def _picked(self, date):
        # Qt sends no dateChanged when the picked day is the one already shown.
        if self._error and date == self.date():
            self.setDate(date)

    @property
    def date_error(self):
        return self._error

    def require_valid(self):
        if self._error:
            raise BusinessError(self._error)

    def _finish(self, raw=None):
        origin, self._origin = self._origin, None
        self._typed, self._moved = "", False
        if origin is None:
            return
        full = _FULL_DATE.fullmatch(raw or "")
        date = self.date()
        if full:
            day, month, year = (int(part) for part in full.groups() if part)
            date = QDate(year, month, day)
        if raw and (not full or not date.isValid() or not self.minimumDate() <= date <= self.maximumDate()):
            with QSignalBlocker(self):
                super().setDate(origin)
                self.setCurrentSection(self.Section.DaySection)
                self.setSelectedSection(self.Section.DaySection)
            if not self._error:
                self._old_style, self._old_tip = self.lineEdit().styleSheet(), self.toolTip()
            self._error = f"التاريخ {raw} غير صالح. أعد إدخال التاريخ أو اختره من التقويم."
            self.lineEdit().setStyleSheet(self._old_style + " QLineEdit {color:#b91c1c;background:#fee2e2;}")
            self.setToolTip(self._error)
            if self.calendarPopup() and self._calendar is not self.calendarWidget():
                self._calendar = self.calendarWidget()
                self._calendar.clicked.connect(self._picked)
                self._calendar.activated.connect(self._picked)
            QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()), self._error, self)
            self.rejectedDate.emit(self._error)
            return
        if full:
            rejected = bool(self._error)
            self._accepted()
            with QSignalBlocker(self):
                super().setDate(date)
            if date != origin or rejected:
                self.dateChanged.emit(date)
        elif date != origin:
            self.dateChanged.emit(date)

    def focusOutEvent(self, event):  # noqa: N802
        self._finish()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if self.isReadOnly() or self.displayFormat() != "dd/MM/yyyy":
            return super().keyPressEvent(event)
        char, before = event.text(), self.currentSectionIndex()
        if event.matches(QKeySequence.Paste):
            raw = QApplication.clipboard().text().strip()
            if len(raw) >= 6 and all(c.isdigit() or c == "/" for c in raw):
                if self._origin is None:
                    self._origin = self.date()
                self._finish(raw)
                return
        if before != self._section:
            self._finish()
        if not (char == "/" or char.isdigit()) or not (self._typed or before == 0):
            self._finish()
            return super().keyPressEvent(event)
        if not self._typed:
            self._origin = self.date()
        # Qt can clamp individual sections before the complete date is known.
        # Do not run report/filter slots with any of those intermediate dates.
        with QSignalBlocker(self):
            if char == "/" and self._moved:
                self._moved = False
            else:
                super().keyPressEvent(event)
                self._moved = char.isdigit() and self.currentSectionIndex() != before
        self._section = self.currentSectionIndex()
        self._typed += char
        if _FULL_DATE.fullmatch(self._typed):
            self._finish(self._typed)


def valid_input_dates(parent: QWidget, unused: tuple[DateEdit, ...] = ()) -> bool:
    """Check active dates in this form, excluding child dialogs and disabled optional filters.

    ``unused`` = fields the document does not save right now. Visibility alone is no guide: a date on another tab is
    hidden too and is still saved."""
    for edit in parent.findChildren(DateEdit):
        if edit.date_error and edit not in unused and edit.isEnabled() and edit.window() is parent.window():
            messages.warn(parent, "راجع التاريخ", edit.date_error)
            edit.setFocus()
            return False
    return True
