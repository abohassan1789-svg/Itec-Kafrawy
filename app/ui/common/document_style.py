"""شكل شاشات المستندات (الفاتورة السعودية بأخضر البرنامج): الستايل والأزرار وخلايا الجدول والأرقام والتواريخ."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
from typing import Any

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableWidgetItem

from app.ui.common.date_edit import DateEdit

GREEN, GREEN_DARK = "#137A38", "#0F6B30"      # أخضر البرنامج (اقتراح سؤال الألوان — مش #00843D)
FONT = "'Segoe UI', 'Tahoma', 'Arial'"
# (الخلفية، الكلام، الحد، hover) لكل نوع زرار — زي الفاتورة السعودية بأخضر البرنامج.
BTN_KINDS: dict[str, tuple[str, str, str, str]] = {
    "green": (GREEN, "#FFFFFF", GREEN, GREEN_DARK),
    "blue": ("#2563EB", "#FFFFFF", "#2563EB", "#1D4ED8"),
    "red": ("#DC2626", "#FFFFFF", "#DC2626", "#B91C1C"),
    "white": ("#FFFFFF", "#374151", "#D7DEE7", "#F3F4F6"),
    "gray": ("#4B5563", "#FFFFFF", "#4B5563", "#374151"),
}
INVOICE_STATUS = {"draft": ("مسودة", "#FEF3C7", "#92400E"), "posted": ("مرحّلة ✔", "#E7F6EE", "#087443"),
                "new": ("جديدة", "#EFF6FF", "#1D4ED8")}
MARK_COLORS = {"no": "#B91C1C", "warn": "#B45309"}

QSS = f"""
QWidget#purchaseInvoiceScreen {{ background:#F5F7FA; }}
QFrame#card {{ background:#FFFFFF; border:1px solid #E5E7EB; border-radius:12px; }}
QLabel {{ font-family:{FONT}; font-weight:700; background:transparent; }}
QLabel#titleLabel {{ color:#1F2D3D; font-size:21px; font-weight:800; }}
QLabel#subtitleLabel, QLabel#metaLabel {{ color:#6B7280; font-size:12px; font-weight:700; }}
QLabel#sectionTitle {{ color:{GREEN}; font-size:15px; font-weight:800; }}
QLabel#fieldLabel {{ color:#111827; font-size:12px; font-weight:700; }}
QLabel#infoLabel {{ color:#475569; font-size:12px; font-weight:700; }}
QLineEdit, QComboBox, QDateEdit {{ min-height:26px; max-height:30px; border:1px solid #D7DEE7; border-radius:6px;
    background:#FFFFFF; padding:1px 8px; color:#111827; font-size:12px; font-weight:700; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus {{ border:1px solid {GREEN}; }}
QLineEdit:read-only {{ background:#F4F6F9; }}
QLineEdit:disabled, QComboBox:disabled, QDateEdit:disabled {{ background:#F4F6F9; color:#4B5563; }}
QTableWidget {{ border:1px solid #E5E7EB; border-radius:8px; background:#FFFFFF; gridline-color:#EEF1F4;
    font-size:13px; font-weight:700; }}
QTableWidget::item {{ padding:3px; color:#374151; }}
QTableWidget::item:selected {{ background:#E7F6EE; color:#0B3B23; }}
QHeaderView::section {{ background:{GREEN}; color:#FFFFFF; font-size:12px; font-weight:800; border:none; padding:6px 4px; }}
QFrame#tableFooter {{ background:#EAF6EF; border:1px solid #D7EBDF; border-radius:8px; }}
QFrame#summaryRow {{ background:#F9FAFB; border:1px solid #EEF1F4; border-radius:8px; }}
QFrame#netBox {{ background:#E8F5EC; border:1px solid #BFE6CF; border-radius:10px; }}
QFrame#egpBox {{ background:#EFF6FF; border:1px solid #BFDBFE; border-radius:10px; }}
QLabel#netLabel {{ color:{GREEN}; font-size:12px; font-weight:800; }}
QLabel#netValue {{ color:{GREEN}; font-size:17px; font-weight:900; }}
QLabel#sumValue {{ color:#111827; font-size:14px; font-weight:800; }}
QPushButton#tabChip {{ background:#F9FAFB; color:#374151; border:1px solid #E5E7EB; border-radius:8px;
    padding:5px 16px; font-weight:800; font-size:12px; }}
QPushButton#tabChip:checked {{ background:{GREEN}; color:#FFFFFF; border-color:{GREEN}; }}
QPushButton#lookupButton {{ background:{GREEN}; color:#FFFFFF; border:none; border-radius:6px; font-weight:800; }}
QPushButton#lookupButton:hover {{ background:{GREEN_DARK}; }}
QPushButton#lookupButton:disabled {{ background:#CBD5E1; }}
QCheckBox {{ color:#111827; font-weight:800; font-size:12px; }}
"""


def button_qss(kind: str) -> str:
    bg, fg, border, hover = BTN_KINDS.get(kind, BTN_KINDS["gray"])
    return (f"QPushButton {{ background:{bg}; color:{fg}; border:1px solid {border}; border-radius:8px; "
            f"padding:3px 9px; font-family:{FONT}; font-size:12px; font-weight:800; }}"
            f"QPushButton:hover {{ background:{hover}; }}"
            "QPushButton:disabled { background:#EAECEF; color:#AEB6C0; border-color:#EAECEF; }")


def money(value: Any) -> str:
    if value in (None, ""):
        return ""
    return f"{Decimal(str(value)):,.2f}"


def num(value: Any) -> str:
    """رقم للخانات (من غير فواصل ولا أصفار زيادة)."""
    if value in (None, ""):
        return ""
    text = f"{Decimal(str(value)):f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text) or "0"


def _dec(text: Any) -> Decimal:
    try:
        return Decimal(str(text or "0").replace(",", "").strip() or "0")
    except InvalidOperation:
        return Decimal("0")


def _qdate(d: dt.date) -> QDate:
    return QDate(d.year, d.month, d.day)


def _pydate(q: QDate) -> dt.date:
    return dt.date(q.year(), q.month(), q.day())


def _date_edit() -> DateEdit:
    edit = DateEdit()
    edit.setCalendarPopup(True)
    edit.setDisplayFormat("dd/MM/yyyy")
    edit.setLayoutDirection(Qt.LeftToRight)
    edit.setDate(_qdate(dt.date.today()))
    return edit


def _cell(text: str, *, number: bool = False, color: str | None = None, bold: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment((Qt.AlignLeft if number else Qt.AlignCenter) | Qt.AlignAbsolute | Qt.AlignVCenter)
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    if color:
        item.setForeground(QColor(color))
    if bold:
        font = item.font()
        font.setBold(True)
        item.setFont(font)
    return item
