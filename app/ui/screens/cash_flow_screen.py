"""قائمة التدفقات النقدية · النموذج 5 «تفاصيل القيود» · المبالغ بالجنيه."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from app.printing.cash_flow import cash_flow_pdf
from app.printing.statement_job import StatementRequest
from app.security.session import SESSION
from app.services.cash_flow_service import ACTIVITIES, DIRECTIONS, PAGE_SIZE, CashFlowService
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import BORDER_CARD, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import CHIP_STYLE, Opener, _main_window_opener, _pydate, _qdate, ltr
from app.ui.screens.trade_report_print import ReportPrintMixin

IN_COLOR, OUT_COLOR = "#087443", "#B91C1C"
CARDS = (("opening", "رصيد أول المدة", "#1E3A5F", "#1E3A5F", "#FFFFFF"),
         ("receipts", "المقبوضات", "#16A34A", IN_COLOR, "#FFFFFF"),
         ("payments", "المدفوعات", "#DC2626", OUT_COLOR, "#FFFFFF"),
         ("closing", "رصيد آخر المدة", GREEN, GREEN, "#E8F5EC"))


class CashFlowScreen(ReportPrintMixin, ColumnChooserMixin, BaseScreen):
    DATE_FILTERS = True
    MODULE = "rep"
    TARGET = "cash_flow"
    TITLE = "قائمة التدفقات النقدية"
    ICON = "💧"
    LIST_TITLE = "قائمة التدفقات النقدية · تفاصيل الحركات والقيود بالجنيه"
    EXIT_LAST = True
    COLUMNS = [("entry_date", "التاريخ"), ("entry_no", "رقم القيد"), ("account", "الحساب"),
               ("activity_name", "النشاط"), ("item", "البند"), ("description", "البيان"),
               ("source_no", "المستند"), ("counterpart", "الحساب المقابل"),
               ("receipt", "قبض"), ("payment", "صرف"), ("balance", "رصيد الشركة بعد الحركة")]
    MONEY_START = 8
    LOCKED_COLUMNS = ("entry_no",)
    DEFAULT_COLUMNS = ("entry_date", "entry_no", "account", "item", "receipt", "payment", "balance")

    def __init__(self, service: CashFlowService | None = None, opener: Opener | None = None,
                 parent: QWidget | None = None, prefs: UserPrefsService | None = None,
                 today: dt.date | None = None) -> None:
        self.service = service or CashFlowService()
        self.opener = opener or _main_window_opener
        self.page = 1
        self.result: dict[str, Any] | None = None
        self._ready = False
        self.today = today or dt.date.today()
        self._from, self._to = self.service.default_period(self.today)
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        list_layout = self.count_label.parentWidget().layout()
        list_layout.removeWidget(self.count_label)
        list_layout.addLayout(self._build_footer())
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.setToolTip("دبل كليك لفتح القيد في شاشة القيود اليومية")
        self._ready = True
        self._load_choices()
        self.refresh_list()

    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def column_note(self, key: str) -> str:
        if key == "balance":
            return "  (في الطباعة يظهر صافي التدفق)"
        return super().column_note(key)

    def update_extra_buttons(self) -> None:
        super().update_extra_buttons()
        if self.result is not None and self.filters() != self._applied:
            self.print_button.setEnabled(False)
            self.print_button.setToolTip("اضغط عرض لتطبيق البحث قبل الطباعة")
        else:
            self.print_button.setToolTip("طباعة كل الحركات المطابقة حسب النشاط")

    def _make_print_request(self) -> StatementRequest:
        service = type(self.service)
        labels = [self.account_combo.currentText(), self.activity_combo.currentText(),
                  self.direction_combo.currentText() if self._applied["direction"] else "كل الحركات"]
        if self._applied["search"]:
            labels.append(f"بحث «{self._applied['search']}»")
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report,
            filters=dict(self._applied, page=1, page_size=None), columns=tuple(self.shown_columns()),
            render=cash_flow_pdf, options=dict(scope=tuple(labels)),
        )

    @staticmethod
    def _combo(items: list[tuple[Any, str]]) -> QComboBox:
        combo = QComboBox()
        for value, text in items:
            combo.addItem(text, value)
        return combo

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        dates = QHBoxLayout()
        self.from_edit, self.to_edit = DateEdit(), DateEdit()
        for label, edit, value in (("من", self.from_edit, self._from), ("إلى", self.to_edit, self._to)):
            edit.setCalendarPopup(True)
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setDate(_qdate(value))
            edit.dateChanged.connect(self.run)
            dates.addWidget(QLabel(label))
            dates.addWidget(edit, 1)
        for title, key in (("الشهر الحالي", "month"), ("الربع الحالي", "quarter"),
                           ("من أول السنة", "year"), ("حتى اليوم", "today")):
            button = QPushButton(title)
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda _checked=False, k=key: self._set_period(k))
            dates.addWidget(button)
        layout.insertLayout(0, dates)

        row = QHBoxLayout()
        self.activity_combo = self._combo([(None, "كل الأنشطة"), *ACTIVITIES.items()])
        self.account_combo = QComboBox()
        self.direction_combo = self._combo([(None, "الكل"), *DIRECTIONS.items()])
        for name, combo, stretch in (("النشاط", self.activity_combo, 2), ("الحساب", self.account_combo, 3),
                                     ("الحركة", self.direction_combo, 2)):
            row.addWidget(QLabel(name))
            row.addWidget(combo, stretch)
            combo.currentIndexChanged.connect(self.run)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("🔍 رقم القيد / المستند / البيان / الحساب…")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.returnPressed.connect(self.run)
        self.find_edit.textChanged.connect(lambda text: self.run() if not text else None)
        self.find_edit.textChanged.connect(self.update_extra_buttons)
        row.addWidget(self.find_edit, 3)
        layout.insertLayout(1, row)
        layout.insertLayout(2, self._build_cards())
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        layout.insertWidget(3, self.summary_label)

    def _build_cards(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        self.cards: dict[str, tuple[QLabel, QLabel]] = {}
        for key, title, bar, fg, bg in CARDS:
            card = QFrame()
            card.setObjectName(f"card_{key}")
            card.setStyleSheet(f"QFrame#card_{key} {{ background:{bg}; border:1px solid {BORDER_CARD}; "
                               f"border-top:4px solid {bar}; border-radius:10px; }}")
            box = QVBoxLayout(card)
            box.setContentsMargins(12, 4, 12, 4)
            box.setSpacing(0)
            caption = QLabel(title)
            caption.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:800;")
            value = QLabel("—")
            value.setStyleSheet(f"color:{fg}; font-weight:900; font-size:18px;")
            value.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
            note = QLabel("")
            note.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:700; font-size:11px;")
            box.addWidget(caption)
            box.addWidget(value)
            box.addWidget(note)
            self.cards[key] = (value, note)
            row.addWidget(card, 1)
        return row

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.addWidget(self.count_label, 1)
        self.prev_button = QPushButton("› السابق")
        self.next_button = QPushButton("التالي ‹")
        for button in (self.prev_button, self.next_button):
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(CHIP_STYLE)
        self.prev_button.clicked.connect(lambda: self._go_page(self.page - 1))
        self.next_button.clicked.connect(lambda: self._go_page(self.page + 1))
        self.page_label = QLabel("")
        self.page_label.setStyleSheet(f"color:{TEXT_MUTED}; font-weight:800;")
        footer.addWidget(self.prev_button)
        footer.addWidget(self.page_label)
        footer.addWidget(self.next_button)
        return footer

    def _load_choices(self) -> None:
        keep = self.account_combo.currentData()
        with QSignalBlocker(self.account_combo):
            self.account_combo.clear()
            self.account_combo.addItem("كل الخزائن والبنوك", None)
            try:
                for a in self.service.accounts():
                    self.account_combo.addItem(f"{a['code']} — {a['name']}" + ("" if a["is_active"] else " (موقوف)"),
                                               a["id"])
            except Exception as exc:
                messages.show_error(self, "تعذّر تحميل الحسابات", exc)
            if keep is not None:
                self.account_combo.setCurrentIndex(max(0, self.account_combo.findData(keep)))

    def _set_period(self, key: str) -> None:
        start, end = self.service.default_period(self.today)
        if key == "month":
            start = self.today.replace(day=1)
        elif key == "quarter":
            month = (self.today.month - 1) // 3 * 3 + 1
            start = self.today.replace(month=month, day=1)
            end = (start.replace(month=month + 3) - dt.timedelta(days=1) if month < 10
                   else start.replace(month=12, day=31))
        elif key == "today":
            end = self.today
        with QSignalBlocker(self.from_edit), QSignalBlocker(self.to_edit):
            self.from_edit.setDate(_qdate(start))
            self.to_edit.setDate(_qdate(end))
        self.run()

    def filters(self) -> dict[str, Any]:
        return {"date_from": _pydate(self.from_edit.date()), "date_to": _pydate(self.to_edit.date()),
                "activity": self.activity_combo.currentData(), "account_id": self.account_combo.currentData(),
                "direction": self.direction_combo.currentData(), "search": self.find_edit.text().strip()}

    def run(self) -> None:
        """«عرض ▶» = التقرير من أول صفحة بالفلاتر الحالية."""
        if not self._ready:
            return
        self.page = 1
        self.refresh_list()

    def refresh_screen(self) -> None:
        self._load_choices()
        self.refresh_list()

    def _go_page(self, page: int) -> None:
        pages = self.result["pages"] if self.result else 1
        self.page = max(1, min(pages, page))
        self.refresh_list()

    # ---- البيانات ----------------------------------------------------------
    def fetch_rows(self, keyword: str) -> list[dict]:
        if not self._ready or self.invalid_filters():
            return []
        self.result = None
        self._applied = self.filters()
        self.result = self.service.report(page=self.page, page_size=PAGE_SIZE, **self._applied)
        self.page = self.result["page"]
        return self.result["rows"]

    def fetch_record(self, record_id: Any) -> dict | None:
        return None

    def fill_form(self, record: dict) -> None:
        """مفيش فورم."""

    def clear_form(self) -> None:
        """مفيش فورم."""

    def _on_selection(self) -> None:
        """اختيار سطر مابيعملش حاجة (الدبل كليك هو اللي بيفتح القيد)."""

    def open_lookup(self) -> None:
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if row["kind"] != "line" and key == self._anchor:
            return row["label"]
        if value is None:
            return ""
        if key == "entry_date":
            return value.strftime("%d/%m/%Y")
        if key in ("receipt", "payment"):
            return f"{value:,.2f}" if value or row["kind"] == "grand" else ""
        if key == "balance":
            amount = f"({-value:,.2f})" if value < 0 else f"{value:,.2f}"
            return ("الصافي " if row["kind"] == "grand" else "") + amount
        if key == "item" and row.get("adjustment"):
            return f"{value} ({row['adjustment']:+,.2f})"
        return str(value)

    def refresh_list(self) -> None:
        self.table.clearSpans()
        self._apply_columns()
        if not super().refresh_list():
            self.result = None
        self.update_extra_buttons()
        if not self._ready:
            return
        self._update_paging()
        self._update_summary()
        self._paint_rows()

    def _update_summary(self) -> None:
        result = self.result
        for key, (number, note) in self.cards.items():
            number.setText(ltr(f"{result[key]:,.2f}") if result else "—")
            if not result:
                note.clear()
            elif key in ("opening", "closing"):
                day = result["date_from" if key == "opening" else "date_to"]
                note.setText(ltr(day.strftime("%d/%m/%Y")))
            else:
                note.setText("كل حسابات الشركة")
        if not result:
            self.summary_label.clear()
            self.count_label.clear()
            return
        diff = result["difference"]
        status = f"فرق المطابقة {diff:,.2f}" if diff else "✔ مطابق لرصيد النقدية بالميزانية"
        self.summary_label.setStyleSheet(
            f"background:{'#FEF2F2' if diff else '#E8F5EC'}; color:{OUT_COLOR if diff else GREEN}; "
            "font-weight:800; padding:6px; border-radius:6px;")
        text = f"صافي التدفقات {ltr(format(result['net'], ',.2f'))}  ·  {status}"
        if result["adjustments"] or result["shown_adjustment"]:
            text += f"  ·  أثر الأرصدة الافتتاحية والتقييم {ltr(format(result['adjustments'], '+,.2f'))}"
        if result["filtered"]:
            text += "  ·  الفلاتر للعرض فقط والرصيد للشركة بالكامل"
        self.summary_label.setText(text)
        self.count_label.setText(
            f"المعروض {result['matches']:,} حركة  ·  الصافي {ltr(format(result['shown_net'], ',.2f'))}"
            "  ·  دبل كليك لفتح القيد" if result["matches"] else "مفيش حركات بالفلاتر دي.")

    def _paint_rows(self) -> None:
        keys = self.column_keys()
        colors = {"entry_no": "#1D4ED8", "receipt": IN_COLOR, "payment": OUT_COLOR}
        anchor, span = self.anchor_col(), self.label_span()
        for r, row in enumerate(self.table.rows):
            special = row["kind"] != "line"
            if special and span > 1:
                self.table.setSpan(r, anchor, 1, span)
            for c, key in enumerate(keys):
                cell = self.table.item(r, c)
                if special:
                    total = row["kind"] == "grand"
                    cell.setBackground(QColor("#132747" if total else "#E2E8F0"))
                    cell.setForeground(QColor("#FFFFFF" if total else "#132747"))
                elif key in colors:
                    cell.setForeground(QColor(colors[key]))
                if special or key in colors:
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)
                if not special:
                    cell.setToolTip(f"{row['activity_name']} · {row['description'] or row['item']}")
        self._fit_columns()

    def _fit_columns(self) -> None:
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.Interactive)
        widths = {"entry_date": 115, "entry_no": 153, "account": 175, "item": 160, "balance": 202,
                  "description": 200, "counterpart": 180}
        visible = self.shown_keys()
        for c, (key, title) in enumerate(self.COLUMNS):
            if key not in visible:
                continue
            width = max(widths.get(key, 115), header.fontMetrics().horizontalAdvance(title) + 36)
            if key != self._anchor:
                width = max(width, min(300, self.table.sizeHintForColumn(c) + 20))
            self.table.setColumnWidth(c, width)
        self._spread_columns()

    def _spread_columns(self) -> None:
        # توزيع المساحة بعد ظهور الشاشة كمان، عشان عرض الجدول وقت الإنشاء بيبقى صغير.
        visible = self.shown_keys()
        flexible = [self.column_keys().index(k) for k in ("item", "account", "description") if k in visible]
        if not flexible:
            flexible = [self.anchor_col()]
        extra = self.table.viewport().width() - self.table.horizontalHeader().length()
        if extra > 0:
            for i, col in enumerate(flexible):
                self.table.setColumnWidth(col, self.table.columnWidth(col) + extra // len(flexible)
                                          + int(i < extra % len(flexible)))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._ready:
            QTimer.singleShot(0, self, self._fit_columns)

    def _update_paging(self) -> None:
        if not hasattr(self, "prev_button"):
            return
        pages = self.result["pages"] if self.result else 1
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.page_label.setText(f"صفحة {self.page} من {pages}")
        for widget in (self.prev_button, self.next_button, self.page_label):
            widget.setVisible(pages > 1)

    def _on_double_click(self, r: int, _c: int) -> None:
        if 0 <= r < len(self.table.rows):
            self.open_row(self.table.rows[r])

    def open_row(self, row: dict) -> None:
        if row.get("kind") != "line":
            return
        if not SESSION.can("acc.journal_entries.view"):
            messages.warn(self, "فتح القيد", "معندكش صلاحية عرض القيود اليومية.")
            return
        try:
            window = self.opener("journal_entries")
            if window is None:
                return
            if getattr(window, "mode", "view") != "view":
                messages.warn(self, "فتح القيد", "احفظ أو الغِ التعديل المفتوح في شاشة القيود الأول.")
                return
            if window.load(row["entry_id"]) and hasattr(window, "table"):
                # القيد ممكن يكون خارج فترة اليومية الحالية. إلغاء التحديد من غير
                # حجب الإشارة بيرجّع التحميل لآخر صف كان محدد في اليومية.
                with QSignalBlocker(window.table):
                    if not window.table.select_id(row["entry_id"]):
                        window.table.setCurrentCell(-1, -1)
                        window.table.clearSelection()
        except Exception as exc:
            messages.show_error(self, "تعذّر فتح القيد", exc)

    def export_excel(self) -> None:
        owner = self.export_owner()
        if not self.can("export") or not self.result:
            return
        res = self.result
        title = f"{self.TITLE} {res['date_from']:%d-%m-%Y} — {res['date_to']:%d-%m-%Y}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            full = self.service.report(page_size=None, **self._applied)
            export_rows_to_excel(Path(path), self.TITLE, self.shown_columns(), full["rows"], self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر التقرير ({full['matches']:,} حركة).")
