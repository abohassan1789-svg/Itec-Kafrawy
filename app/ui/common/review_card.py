"""كارت «المراجعة» على شمال شاشة المستند (التحويلات والجرد): الشروط ✔ / ✖ / ⚠، والقيد، والإجمالي تحت — ومعاه شارة حالة
المستند وسطر الترحيل / قفل السنة تحت الرأس.

الشاشة بتورث ``ReviewCardMixin`` ومعاها ``LineEntryMixin`` (الكارت نفسه من ``_card``)، ولازم يكون فيها ``status_label`` و
``year_note`` عشان ``_show_status``.
"""

from __future__ import annotations

from html import escape
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from app.ui.common.document_style import money
from app.ui.screens.journal_entries_screen import BADGE, STATUS_BADGES, ltr
from app.ui.screens.vouchers_screen import BAD, MUTED, OK_COLOR

SIDE_WIDTH = 320
# علامات لوحة المراجعة بترتيب ظهورها: (الرمز، اللون)
MARKS = {"no": ("✖", BAD), "warn": ("⚠", "#B45309"), "ok": ("✔", OK_COLOR), "info": ("ℹ", "#2563EB")}


class ReviewCardMixin:
    TOTAL_CAPTION = "إجمالي القيمة"
    LOCKED_YEAR_NOTE = "لا يمكن تعديل المستند ولا إلغاء ترحيله."

    def _build_review(self) -> QFrame:
        """الشمال: الشروط والقيد (بيتسحبوا لو طوال) والإجمالي."""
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
        caption = QLabel(self.TOTAL_CAPTION)
        caption.setObjectName("netLabel")
        self.total_label = QLabel("")
        self.total_label.setObjectName("netValue")
        total.addWidget(caption, 1)
        total.addWidget(self.total_label)
        layout.addWidget(self.value_box)
        return card

    def _clear_review_card(self) -> None:
        self.review_title.setText("المراجعة")
        self.review_title.setStyleSheet("")
        for label in (self.checks_label, self.entry_title, self.entry_label, self.total_label):
            label.clear()

    def _show_review(self, review: dict[str, Any], posted: bool) -> None:
        """``review`` = ``checks`` · ``ready`` · ``value`` (نص جاهز أو رقم) · ``entry`` · ``entry_note``."""
        title, color = ("✔ مرحّل", OK_COLOR) if posted else ("✔ جاهز للترحيل", OK_COLOR) if review["ready"] \
            else ("✖ المراجعة — توجد مشاكل", BAD)
        self.review_title.setText(title)
        self.review_title.setStyleSheet(f"color:{color};")
        self._show_checks(review["checks"])
        value = review.get("value")
        self.total_label.setText("" if value is None else value if isinstance(value, str) else money(value))
        self.entry_title.setText("📒 القيد المرحّل" if posted else "📒 القيد عند الترحيل")
        state, note = review.get("entry_note") or ("info", "")
        rows = "".join(f"<tr><td align='left'>{money(row['debit'] or row['credit'])}</td>"      # Qt بيرسم أول خانة شمال
                       f"<td align='right'>{'من' if row['debit'] else 'إلى'} ح/ {escape(row['account_code'])} "
                       f"{escape(row['account_name'])}</td></tr>" for row in review.get("entry") or [])
        self.entry_label.setText((self._mark_html(state, note) if note else "") +
                                 (f"<table width='100%' cellspacing='4'>{rows}</table>" if rows else ""))

    def _show_checks(self, checks: list[tuple[str, str]]) -> None:
        self.checks_label.setText("".join(self._mark_html(state, text) for state, text in
                                          sorted(checks, key=lambda c: tuple(MARKS).index(c[0]))))

    @staticmethod
    def _mark_html(state: str, text: str) -> str:
        return (f"<div style='margin:3px 0'><b style='color:{MARKS[state][1]}'>\u200f{MARKS[state][0]}</b>&nbsp; "
                f"{escape(text)}</div>")

    # ---- الحالة ---------------------------------------------------------------------------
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
            note = f"🔒 السنة المالية {record['year_code']} مقفلة — {self.LOCKED_YEAR_NOTE}"
        elif record["status"] == "posted" and record.get("posted_by_name"):
            when = record["posted_at"].astimezone().strftime("%d/%m/%Y %H:%M") if record.get("posted_at") else ""
            note = f"✔ رحّله {ltr(record['posted_by_name'])} — {ltr(when)}"
        self.year_note.setText(note)
        self.year_note.setStyleSheet(f"color:{'#5B21B6' if record.get('year_status') == 'closed' else MUTED}; "
                                     "font-weight:800;")
        self.year_note.setVisible(bool(note))


__all__ = ["MARKS", "ReviewCardMixin", "SIDE_WIDTH"]
