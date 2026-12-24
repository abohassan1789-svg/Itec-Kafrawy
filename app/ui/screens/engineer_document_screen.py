"""الهيكل المشترك لشاشتين «صرف نسب مهندسين المبيعات» و«سداد مهندسين المبيعات» (المرحلة 12ب — نفس النموذج، اختيار المستخدم
2026-12-23): المستند بعرض الشاشة في نصين ← 5 كروت ← تبويبات، والقايمة في نافذة «🔍 بحث» (F1).

هنا: الشكل · الأوضاع والأزرار · إلغاء الترحيل والإلغاء والمسح · البحث والتصدير · حالة المستند. اللي بيتغيّر من شاشة للتانية:
الخانات (``build_form``) · الأرقام (``_refresh_side``) · الترحيل (``post_document``) · والنصوص والـ Service من الثوابت والدوال
الصغيرة في أول الكلاس.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.ui.common import messages
from app.ui.common.base_screen import EDITING, BaseScreen, export_rows_to_excel
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit
from app.ui.common.lookup_edit import LookupEdit
from app.ui.screens.expenses_screen import ExpenseSearchDialog
from app.ui.screens.journal_entries_screen import BADGE, CHIP_STYLE, STATUS_BADGES, ltr, money
from app.ui.screens.sales_engineers_screen import SummaryCard
from app.ui.screens.vouchers_screen import (
    DRAFT_COLOR,
    LOOKUP_STYLE,
    MUTED,
    OK_COLOR,
    ROW_GAP,
    ROW_HEIGHT,
    _ColumnLayout,
    _num_item,
    _pydate,
    _qdate,
    _text_item,
)

STATUS_COLORS = {"draft": DRAFT_COLOR, "posted": OK_COLOR, "cancelled": MUTED}
MIN_TABS = 230                                           # أقل طول للتبويبات
NOTE = "color:{fg}; background:{bg}; border:1px {line} {bd}; border-radius:7px; padding:7px 12px; font-weight:700;"
PLAIN = NOTE.format(fg="#475569", bg="#F8FAFC", bd="#E2E8F0", line="solid")
INFO = NOTE.format(fg="#475569", bg="#FFFFFF", bd="#94A3B8", line="dashed")
ORANGE = NOTE.format(fg="#7C2D12", bg="#FFF7ED", bd="#FED7AA", line="solid")
RED = NOTE.format(fg="#991B1B", bg="#FEF2F2", bd="#FECACA", line="solid")
OK_NOTE = NOTE.format(fg="#087443", bg="#ECFDF3", bd="#B7E4C7", line="solid")
ENTRY = ["الحساب", "المهندس", "مدين", "دائن"]


def signed(value: Any) -> str:
    """المبلغ بعلامته الصح جوه الكلام العربي (السالب «-900.00» مش «900.00-»)."""
    return ltr(money(value))


def day(value: dt.date) -> str:
    return ltr(f"{value:%d/%m/%Y}")


def balance_text(value: Decimal) -> str:
    return f"{ltr(money(abs(value)))} {'له' if value > 0 else 'عليه' if value < 0 else ''}".strip()


def badges(posted: str, cancelled: str) -> dict[str, tuple[str, str, str, str]]:
    """شكل الحالات بكلمتها (مرحّلة / مرحّل · ملغية / ملغي)."""
    return {**STATUS_BADGES, "posted": (f"{posted} ✔", *STATUS_BADGES["posted"][1:]),
            "cancelled": (cancelled, "#F1F5F9", "#64748B", "#CBD5E1")}


def table(headers: list[str], stretch: int = 0) -> QTableWidget:
    """جدول عرض بس (من غير اختيار ولا كتابة)."""
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(28)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionMode(QAbstractItemView.NoSelection)
    t.setFocusPolicy(Qt.NoFocus)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    t.horizontalHeader().setMinimumSectionSize(90)
    return t


def note_label(style: str = PLAIN) -> QLabel:
    label = QLabel("")
    label.setWordWrap(True)
    label.setStyleSheet(style)
    return label


def row_of(*items: Any) -> QHBoxLayout:
    """سطر خانات: ``widget`` أو ``(widget, stretch)`` أو نص."""
    lay = QHBoxLayout()
    lay.setSpacing(8)
    for item in items:
        widget, stretch = item if isinstance(item, tuple) else (item, 0)
        lay.addWidget(QLabel(widget) if isinstance(widget, str) else widget, stretch)
    return lay


def tab_page(*widgets: Any) -> QWidget:
    """صفحة تبويب من ``(widget أو layout, stretch)``."""
    box = QWidget()
    col = QVBoxLayout(box)
    col.setContentsMargins(10, 10, 10, 8)
    col.setSpacing(8)
    for item, stretch in widgets:
        (col.addWidget if isinstance(item, QWidget) else col.addLayout)(item, stretch)
    return box


def cards_row(cards: tuple[tuple[str, ...], ...]) -> tuple[QHBoxLayout, dict[str, SummaryCard]]:
    """كروت من (المفتاح، الأيقونة، العنوان، السطر الصغير، اللون)."""
    row, out = QHBoxLayout(), {}
    row.setSpacing(10)
    for key, icon, title, note, color in cards:
        out[key] = SummaryCard(icon, title, note, color)
        row.addWidget(out[key], 1)
    return row, out


def tint_card(card: SummaryCard, color: str) -> None:
    card.number.setStyleSheet(f"color:{color}; font-weight:900; font-size:25px; background:transparent; border:none;")


class EngineerDocumentScreen(BaseScreen):
    MODULE = "sales"
    EXIT_LAST = True
    # ---- اللي كل شاشة بتحدده ----
    NUMBER = ""                                              # عمود الرقم الرسمي
    NUMBER_TIP = ""
    CARDS: tuple[tuple[str, ...], ...] = ()
    HISTORY_COLUMNS: list[tuple[str, str]] = []
    HISTORY_STRETCH = ""
    HISTORY_TAB = 2                                          # بيتحمّل لما يتفتح بس
    BADGES: dict[str, tuple[str, str, str, str]] = {}
    NEW_BADGE = ""
    CANCEL_TEXT = ""                                         # زرار «حذف» للمسودة اللي خدت رقم
    TEXTS: dict[str, str] = {}                               # find_tip · post_tip · unpost_tip · not_draft · unpost_ask · unposted
    #                                                          cancel_ask · delete_ask · closed · posted_by · exported · history_error

    def document_label(self, row: dict[str, Any]) -> str:
        raise NotImplementedError

    def documents(self, **filters: Any) -> list[dict[str, Any]]:
        """``Service.list_…(None, None, **filters)``."""
        raise NotImplementedError

    def history_filter(self) -> dict[str, Any] | None:
        """فلتر تبويب الحركات السابقة (``None`` = لسه مفيش اختيار)."""
        raise NotImplementedError

    def search_dialog(self) -> type[ExpenseSearchDialog]:
        raise NotImplementedError

    def cancel_document(self, record_id: int, version: int | None) -> None:
        raise NotImplementedError

    def delete_document(self, record_id: int, version: int | None) -> None:
        raise NotImplementedError

    def post_document(self) -> None:
        raise NotImplementedError

    def _build_tabs(self) -> QTabWidget:
        raise NotImplementedError

    def _refresh_side(self) -> None:
        """الكروت والتبويبات من اللي على الشاشة."""
        if self.can_view_now():
            self._update_side()

    def _update_side(self) -> None:
        raise NotImplementedError

    def _fill(self, rec: dict | None) -> None:
        raise NotImplementedError

    def _sync_inputs(self) -> None:
        """الخانات والأزرار اللي بتتفتح حسب الاختيار."""

    def __init__(self, service: Any, parent: QWidget | None = None) -> None:
        self.service = service
        self._engineers: list[dict[str, Any]] = []
        self._filling = False
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_side)
        super().__init__(parent)
        for button, text in ((self.save_button, "حفظ مسودة"), (self.cancel_button, "تراجع"), (self.delete_button, self.CANCEL_TEXT)):
            button.setText(text)
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(text) + 30)
        try:                                                     # الشاشة بتفتح على آخر مستند
            latest = self.documents(page_size=1)
        except Exception:  # noqa: BLE001 - الشاشة بتفتح فاضية
            latest = []
        if latest:
            self.load(latest[0]["id"])
        else:
            self.show_empty()

    @staticmethod
    def today() -> dt.date:
        return dt.date.today()

    # ---- البناء ------------------------------------------------------------
    def _halves(self) -> tuple[QHBoxLayout, QFormLayout, QFormLayout]:
        """(السطر كله، النص اليمين، النص الشمال)."""
        both = QHBoxLayout()
        both.setSpacing(34)
        halves = []
        for _side in range(2):
            form = QFormLayout()
            form.setHorizontalSpacing(12)
            form.setVerticalSpacing(ROW_GAP)
            both.addLayout(form, 1)
            halves.append(form)
        return both, halves[0], halves[1]

    def _common_fields(self) -> None:
        """الرقم والحالة والمهندس — في الشاشتين."""
        self.number_edit = QLineEdit()
        self.number_edit.setReadOnly(True)
        self.number_edit.setToolTip(self.NUMBER_TIP)
        self.status_label = QLabel("")
        self.state_label = QLabel("")
        self.state_label.setStyleSheet(f"color:{MUTED}; font-weight:800;")
        self.engineer = LookupEdit("اكتب اسم المهندس أو كوده… *")
        self.engineer_find = self._lookup_button(self._find_engineer, "اختار المهندس من القايمة")

    def _date_field(self) -> DateEdit:
        edit = DateEdit()
        edit.setLayoutDirection(Qt.LeftToRight)                  # قبل الشكل: من غيرها Qt بيعكسه لسنة/شهر/يوم
        edit.setCalendarPopup(True)
        edit.setDisplayFormat("dd/MM/yyyy")
        edit.dateChanged.connect(self._changed)
        return edit

    def _lookup_button(self, slot, tip: str) -> QPushButton:
        button = QPushButton("🔍")
        button.setFixedSize(34, ROW_HEIGHT)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(LOOKUP_STYLE)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    @staticmethod
    def _chips(items: tuple[tuple[str, str], ...], slot) -> dict[str, QPushButton]:
        out = {}
        for key, text in items:
            out[key] = button = QPushButton(text)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda _c=False, k=key: slot(k))
        return out

    def _history_table(self, tip: str) -> DataTable:
        self.history = DataTable(self.HISTORY_COLUMNS, formatter=self.format_cell)
        self.history.setToolTip(tip)
        self.history.doubleClicked.connect(lambda _i: self._open_from_history())
        self.history.horizontalHeader().setSectionResizeMode([k for k, _t in self.HISTORY_COLUMNS].index(self.HISTORY_STRETCH),
                                                             QHeaderView.Stretch)
        return self.history

    def _tab_widget(self, *pages: tuple[QWidget, str]) -> QTabWidget:
        self.tabs = QTabWidget()
        for page, title in pages:
            self.tabs.addTab(page, title)
        self.tabs.currentChanged.connect(lambda _i: (self._refresh_history(), self._fit_tabs()))
        self.tabs.setMinimumHeight(MIN_TABS)
        return self.tabs

    def _under_cards(self) -> list[QWidget]:
        """حاجة بين الكروت والتبويبات."""
        return []

    def _fit_tabs(self) -> None:
        """الكلام الطويل مايتقصش على الشاشة الصغيرة: التبويبات بتطول والشاشة بتعمل سكرول."""
        page = self.tabs.currentWidget()
        needed = page.layout().totalHeightForWidth(max(page.width(), 300)) + self.tabs.tabBar().sizeHint().height() + 6
        self.tabs.setMinimumHeight(max(MIN_TABS, needed))

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self._fit_tabs)               # بعد ما العرض الجديد يتوزّع

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        """المستند بعرض الشاشة ← الكروت ← التبويبات. القايمة مستخبية (البحث بزرار)."""
        list_box.setParent(self)                                 # الـ Base محتاجها — مابتبانش
        list_box.hide()
        holder = QWidget()
        holder.setObjectName("documentHolder")
        holder.setStyleSheet("QWidget#documentHolder { background:transparent; }")
        column = _ColumnLayout(holder)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(10)
        column.addWidget(form_box)
        cards, self.cards = cards_row(self.CARDS)
        column.addLayout(cards)
        for widget in self._under_cards():
            column.addWidget(widget)
        column.addWidget(self._build_tabs(), 1)
        scroll = QScrollArea()                                   # الشاشة الصغيرة: سكرول بدل ما البنود تتلزّق
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background:transparent; }")
        scroll.setWidget(holder)
        scroll.viewport().setAutoFillBackground(False)
        content.addWidget(scroll, 1)

    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.find_button = self._button("🔍 بحث", "new", self.open_lookup)
        self.find_button.setToolTip(self.TEXTS["find_tip"])
        layout.insertWidget(0, self.find_button)
        self.post_button = self._button("ترحيل ✔", "primary", self.post_document)
        self.post_button.setToolTip(self.TEXTS["post_tip"])
        self.unpost_button = self._button("إلغاء الترحيل", "lock", self.unpost_document)
        self.unpost_button.setToolTip(self.TEXTS["unpost_tip"])
        index = layout.indexOf(self.save_button)
        layout.insertWidget(index + 1, self.post_button)
        layout.insertWidget(index + 2, self.unpost_button)

    # ---- الاختيارات -----------------------------------------------------------
    @staticmethod
    def _engineer_text(row: dict[str, Any]) -> str:
        return f"{row['code']} — {row['name_ar']}" + ("" if row["is_active"] else " (موقوف)")

    def _set_engineers(self, value: int | None) -> None:
        self.engineer.set_items([(e["id"], e["code"], self._engineer_text(e)) for e in self._engineers], value)

    def _find_engineer(self) -> None:
        raise NotImplementedError

    def _read(self, action, *args: Any) -> Any:
        """قراية من اختيار المستخدم: الغلط (قطع اتصال…) بيطلع رسالة ← ``None``."""
        try:
            return action(*args)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التحميل", exc)
            return None

    def _pick(self, title: str, columns: list[tuple[str, str]], rows: list[dict]) -> Any:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        dialog = LookupDialog(title, columns, rows, parent=self)
        return dialog.selected_id if dialog.exec() else None

    def _changed(self, *_args: Any) -> None:
        if not self._filling:
            self._sync_inputs()
            self._timer.start()

    # ---- القيد والحركات السابقة -----------------------------------------------------------
    def _set_entry(self, lines: list[dict[str, Any]], text: str, error: str = "") -> None:
        self.entry_table.setRowCount(len(lines))
        for n, line in enumerate(lines):
            self.entry_table.setItem(n, 0, _text_item(f"{ltr(line['account_code'])} {line['account_name']}"))
            self.entry_table.setItem(n, 1, _text_item(line["engineer_name"] or ""))
            for c, key in ((2, "debit"), (3, "credit")):
                self.entry_table.setItem(n, c, _num_item(money(line[key]) if line[key] else ""))
        if lines and not error:
            text += f" · متوازن {ltr(money(sum(x['debit'] for x in lines)))}"
        self.entry_label.setText(error or text)
        self.entry_label.setStyleSheet(RED if error else PLAIN)

    def _refresh_history(self) -> None:
        if self.tabs.currentIndex() != self.HISTORY_TAB:         # بتتحمّل لما التبويب يتفتح
            return
        if not self.can_view_now():
            self.history.set_rows([])
            return
        filters = self.history_filter()
        try:
            rows = self.documents(**filters) if filters else []
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, self.TEXTS["history_error"], exc)
            rows = []
        self.history.set_rows(rows)
        keys, dialog = [k for k, _t in self.history.columns], self.search_dialog()
        for r, row in enumerate(rows):
            for key, color in dialog.colors(row).items():
                self.history.item(r, keys.index(key)).setForeground(QColor(color))

    def _open_from_history(self) -> None:
        picked = self.history.current_id()
        if self.mode not in EDITING and picked is not None and picked != self.current_id:
            self.load(picked)

    # ---- الأوضاع ----------------------------------------------------------
    def _open_draft(self) -> bool:
        rec = self.current_record or {}
        return rec.get("status") == "draft" and rec.get("year_status") != "closed"

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        if mode not in EDITING:
            for button in (self.edit_button, self.delete_button):
                button.setEnabled(button.isEnabled() and self._open_draft())
        self.delete_button.setText(self.CANCEL_TEXT if (self.current_record or {}).get(self.NUMBER) else "حذف")
        self.find_button.setEnabled(mode not in EDITING)
        self._sync_inputs()

    def update_extra_buttons(self) -> None:
        rec, editing = self.current_record or {}, self.mode in EDITING
        self.post_button.setEnabled(self.can("post") and ((editing and self.can("save")) or (not editing and self._open_draft())))
        self.unpost_button.setEnabled(self.can("unpost") and not editing and rec.get("status") == "posted"
                                      and rec.get("year_status") != "closed")

    def new_record(self) -> None:
        super().new_record()
        if self.mode != "new":
            return
        self.number_edit.setText("بيتاخد مع الترحيل")
        self._badge(self.NEW_BADGE, "#EFF6FF", "#1D4ED8", "#BFDBFE")
        self._refresh_side()
        self.engineer.setFocus()

    def edit_record(self) -> None:
        super().edit_record()                                    # بيجيب المستند من جديد
        if self.mode != "edit":
            return
        if not self._open_draft():                               # جهاز تاني رحّله في الوقت ده
            self.load(self.current_id)
            messages.warn(self, "تعديل", self.TEXTS["not_draft"])
            return
        self._refresh_side()

    # ---- إلغاء الترحيل / الإلغاء / المسح ------------------------------------------------
    def _ask_and_do(self, title: str, question: str, action, failed: str) -> bool:
        if not messages.ask_yes_no(self, title, question):
            return False
        try:
            action(int(self.current_id), self.current_version)
        except Exception as exc:  # noqa: BLE001
            self.report_error(failed, exc)
            return False
        return True

    def unpost_document(self) -> None:
        if not self.unpost_button.isEnabled():
            return
        name = ltr(self.document_label(self.current_record))
        if self._ask_and_do("إلغاء الترحيل", self.TEXTS["unpost_ask"].format(name=name), self.service.unpost, "تعذّر إلغاء الترحيل"):
            self._after_action()
            messages.info(self, "تم", self.TEXTS["unposted"].format(name=name))

    def delete(self) -> None:
        if not self.delete_button.isEnabled():
            return
        name = ltr(self.document_label(self.current_record))
        if self.current_record[self.NUMBER]:
            if self._ask_and_do(self.CANCEL_TEXT, self.TEXTS["cancel_ask"].format(name=name), self.cancel_document, "تعذّر الإلغاء"):
                self._after_action()
        elif self._ask_and_do("حذف المسودة", self.TEXTS["delete_ask"].format(name=name), self.delete_document, "تعذّر الحذف"):
            self.show_empty()

    def _after_action(self) -> None:
        if not self.load(self.current_id):
            self.show_empty()
        self.record_saved.emit(self.current_id)

    # ---- البحث (نافذة منبثقة) والتصدير ---------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        """القايمة اللي ورا مستخبية (البحث بزرار «🔍 بحث») — مفيش استعلام على الفاضي."""
        return []

    def open_lookup(self) -> None:
        if self.mode in EDITING:
            return
        try:
            dialog = self.search_dialog()(self.service, self.format_cell, self)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر البحث", exc)
            return
        if dialog.exec() and dialog.selected_id is not None:
            self.load(dialog.selected_id)

    def export_excel(self) -> None:
        """الكل (من غير فلتر) لإكسل."""
        owner = self.export_owner()
        if not self.can("export"):
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{self.TITLE}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            rows = self.documents(page_size=None)
            export_rows_to_excel(Path(path), self.TITLE, self.EXPORT_COLUMNS, rows,
                                 lambda k, v, row: self.format_cell(k, v, row).strip("⁦⁩"),
                                 before_save=self.export_guard(owner))
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", self.TEXTS["exported"].format(n=len(rows)))

    # ---- البيانات ----------------------------------------------------------
    def _badge(self, text: str, bg: str, fg: str, bd: str) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(BADGE.format(bg=bg, fg=fg, bd=bd))

    def _set_number(self, rec: dict | None) -> None:
        self.number_edit.setText("" if not rec else rec[self.NUMBER] or
                                 f"{self.document_label(rec)} — الرقم الرسمي بيتاخد مع الترحيل")

    def _show_state(self, rec: dict) -> None:
        self._badge(*self.BADGES[rec["status"]])
        text = ""
        if rec["year_status"] == "closed":
            text = self.TEXTS["closed"].format(year=ltr(rec["year_code"]))
        elif rec["status"] == "posted" and rec["posted_by_name"]:
            text = self.TEXTS["posted_by"].format(user=ltr(rec["posted_by_name"]),
                                                  at=ltr(rec["posted_at"].astimezone().strftime("%d/%m/%Y %H:%M")))
        self._set_state(text)

    def _set_state(self, text: str) -> None:
        self.state_label.setText(text)
        self.state_label.setVisible(bool(text))                  # الفاضي مايسيبش سطر فاضي على الشاشة الصغيرة

    def _set_date(self, edit: DateEdit, value: dt.date | None) -> None:
        edit.setDate(_qdate(value or self.today()))

    @staticmethod
    def _date_of(edit: DateEdit) -> dt.date:
        return _pydate(edit.date())

    def fill_form(self, record: dict) -> None:
        self._fill(record)
        self._show_state(record)

    def clear_form(self) -> None:
        self._fill(None)
        self.status_label.setText("")
        self.status_label.setStyleSheet("")
        self._set_state("")

    def load(self, record_id: Any) -> bool:
        loaded = super().load(record_id)
        if loaded:
            self._refresh_side()
        return loaded

    def show_empty(self) -> None:
        super().show_empty()
        self._refresh_side()
