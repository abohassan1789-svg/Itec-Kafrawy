"""قائمة التغيرات في حقوق الملكية · مصفوفة التغيّرات وتفاصيل الشركاء · المبالغ بالجنيه."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QTabBar, QCheckBox, QDialog, QPushButton, QVBoxLayout, QWidget,
)

from decimal import Decimal
from app.printing.equity_statement import equity_statement_pdf
from app.printing.statement_job import StatementRequest
from app.ui.common.data_table import DataTable
from app.services.equity_statement_service import (
    HEADINGS, EquityStatementService, has_other, matrix_rows, partner_columns,
)
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen, export_rows_to_excel
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import BORDER_CARD, GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.trade_report_print import ReportPrintMixin

IN_COLOR, OUT_COLOR = "#087443", "#B91C1C"
CARDS = (("opening", "رصيد أول المدة", "#1E3A5F", "#1E3A5F", "#FFFFFF"),
         ("external", "صافي معاملات الشركاء", "#16A34A", IN_COLOR, "#FFFFFF"),
         ("profit", "نتيجة الفترة", "#16A34A", IN_COLOR, "#FFFFFF"),
         ("closing", "رصيد آخر المدة", GREEN, GREEN, "#E8F5EC"))


class EquityStatementScreen(ReportPrintMixin, ColumnChooserMixin, BaseScreen):
    DATE_FILTERS = True
    MODULE = "rep"
    TARGET = "equity_statement"
    TITLE = "قائمة التغيرات في حقوق الملكية"
    ICON = "🤝"
    LIST_TITLE = "قائمة التغيرات في حقوق الملكية · القيم بالجنيه"
    EXIT_LAST = True
    COLUMNS = [("name", "البيان"), *HEADINGS.items(), ("total", "الإجمالي")]
    LOCKED_COLUMNS = ("name", "total")
    MONEY_START = 1
    PARTNER_COLUMNS = [("name", "الشريك"), ("opening", "أول المدة"), ("partner_cap", "زيادة نقدية"),
                       ("partner_dep", "إيداعات"), ("partner_wd", "مسحوبات"), ("profit_dist", "توزيع / خسارة"),
                       ("transfer", "تحويل بين الجاري ورأس المال"), ("other", "أخرى"), ("ending", "آخر المدة"),
                       ("percent", "نسبة المساهمة"), ("side", "حالة الرصيد")]

    @property
    def pref_key(self):
        return self.TARGET + (".partners.columns" if self.COLUMNS is self.PARTNER_COLUMNS else ".columns")

    def __init__(self, service: EquityStatementService | None = None,
                 parent: QWidget | None = None, prefs: UserPrefsService | None = None,
                 today: dt.date | None = None) -> None:
        self.service = service or EquityStatementService()
        self.result: dict[str, Any] | None = None
        self._ready = False
        self.today = today or dt.date.today()
        self._from, self._to = self.service.default_period(self.today)
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self.search.hide()
        self._order_toolbar()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.cellClicked.connect(self._click)
        self.table.cellDoubleClicked.connect(self._double_click)
        self.hint = QLabel()
        self.hint.setStyleSheet(f"color:{TEXT_MUTED};font-weight:600;")
        self.count_label.parentWidget().layout().addWidget(self.hint)
        self._ready = True
        self.run()

    def build_form(self, box: QGroupBox) -> None:
        QVBoxLayout(box)

    def arrange_content(self, content: QHBoxLayout, form_box: QGroupBox, list_box: QGroupBox) -> None:
        form_box.hide()
        content.addWidget(list_box, 1)

    def _make_print_request(self) -> StatementRequest:
        service = type(self.service)
        res = self.result
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report,
            filters=dict(date_from=res["date_from"], date_to=res["date_to"],
                         include_closing=res["include_closing"], check_income=True),
            columns=tuple(c for c in self.COLUMNS if c[0] in self.visible_keys),
            render=equity_statement_pdf,
            options=dict(summary=bool(self.summary.currentIndex()),
                         expand=self.expand.currentIndex() if self.tabs.currentIndex() else None),
        )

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
        self.closed = QCheckBox("بعد الإقفال")
        self.closed.setToolTip("يشمل قيود الإقفال المرحّلة في نهاية السنة المالية")
        self.closed.toggled.connect(self.run)
        dates.addWidget(self.closed)
        bar = QHBoxLayout()
        self.tabs = QTabBar()
        self.tabs.addTab("مصفوفة التغيّرات")
        self.tabs.addTab("تفاصيل الشركاء")
        self.tabs.setStyleSheet(f"QTabBar::tab {{padding:8px 32px; font-weight:bold; background:white;}}"
                                f"QTabBar::tab:selected {{background:{GREEN};color:white;}}")
        self.tabs.currentChanged.connect(self._switch)
        bar.addWidget(self.tabs, 1)
        self.summary = QComboBox()
        self.summary.addItems(["كل الحركات", "الملخص"])
        self.expand = QComboBox()
        self.expand.addItems(["الإجمالي فقط", "رأس المال", "الجاري", "رأس المال والجاري"])
        self.expand.setCurrentIndex(2)
        self.expand.hide()
        for combo in (self.summary, self.expand):
            combo.currentIndexChanged.connect(self.refresh_list)
            bar.addWidget(combo)
        layout.insertLayout(0, bar)
        layout.insertLayout(2, self._build_cards())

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

    def fetch_record(self, record_id: Any) -> dict | None:
        return None

    def fill_form(self, record: dict) -> None:
        """مفيش فورم."""

    def clear_form(self) -> None:
        """مفيش فورم."""

    def _on_selection(self) -> None:
        """اختيار سطر مابيعملش حاجة (الدبل كليك هو اللي بيفتح القيد)."""


    def open_lookup(self):
        self.from_edit.setFocus()

    def _clear_result(self):
        self.result = None
        self.update_extra_buttons()
        self.table.set_rows([])
        self.count_label.clear()
        self.hint.clear()
        for label, note in self.cards.values():
            label.setText("—")
            note.clear()

    def _allowed(self):
        if not self.result:
            return False
        if not self.can_view_now():
            self._clear_result()
            return False
        return True

    def _switch(self, index):
        if self.result and not self._allowed():
            return
        self.summary.setVisible(index == 0)
        self.expand.setVisible(index == 1)
        self.COLUMNS = self.PARTNER_COLUMNS if index else type(self).COLUMNS
        self.LOCKED_COLUMNS = ("name", "ending") if index else type(self).LOCKED_COLUMNS
        self.visible_keys = self._load_columns()
        previous = self.columns_button.menu()
        self.columns_button.setMenu(self._build_columns_menu())
        previous.deleteLater()
        self.refresh_list()

    def run(self):
        if not self.prepare_report_dates():
            self._clear_result()
            return
        if not self._ready or not self.same_viewer():
            return
        try:
            res = self.service.report(_pydate(self.from_edit.date()), _pydate(self.to_edit.date()),
                                      include_closing=self.closed.isChecked())
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض التقرير", exc)
            return
        self.result = res
        self.update_extra_buttons()
        with QSignalBlocker(self.closed):
            self.closed.setEnabled(res["last_day"])
            self.closed.setChecked(res["include_closing"])
        opening, ending = sum(res["opening"].values()), sum(res["ending"].values())
        change = ending - opening
        for key, value in (("opening", opening), ("external", res["external"]),
                           ("profit", res["profit"]), ("closing", ending)):
            label, note = self.cards[key]
            label.setText(ltr(self.money(value)))
            fg = OUT_COLOR if value < 0 else "#1E3A5F" if key == "opening" else IN_COLOR
            label.setStyleSheet(f"color:{fg};font-weight:900;font-size:18px;")
            note.setText({"opening": res["date_from"].strftime("%d/%m/%Y"),
                          "closing": res["date_to"].strftime("%d/%m/%Y"),
                          "profit": "خسارة" if value < 0 else "ربح" if value else "—",
                          "external": "من غير التحويلات الداخلية"}[key])
        diff = ending - res["control"]
        status = f"فرق مع الميزانية {self.money(diff)}" if diff else "✓ مطابق للميزانية"
        equation = f"{opening:,.2f} {change:+,.2f} = {ending:,.2f}"
        self.count_label.setText(f"{status}     •     صافي التغيّر {ltr(self.money(change))}     •     {ltr(equation)}")
        fg, bg = (OUT_COLOR, "#FFF1EF") if diff else (IN_COLOR, "#E8F5EC")
        self.count_label.setStyleSheet(f"color:{fg};background:{bg};padding:8px;font-weight:bold;")
        self.refresh_list()

    def refresh_screen(self):
        self.run()

    @staticmethod
    def money(value):
        return f"({-value:,.2f})" if value < 0 else f"{value:,.2f}"

    def format_cell(self, key, value, row):
        if value is None:
            return "—" if key == "percent" else ""
        if key == "percent" and isinstance(value, Decimal):
            return f"{value:.2f}%"
        if isinstance(value, (Decimal, int)):
            return "—" if not value and row.get("kind") == "movement" else self.money(value)
        return str(value)

    def auto_hidden_columns(self):
        if self.tabs.currentIndex():
            return set()
        return set() if has_other(self.result) else {"other"}

    def _sections(self):
        # كل مجموعة لها عناوينها. صفوف الإجمالي فقط هي اللي بتدخل في إجمالي الشركة.
        res = self.result
        base = [("name", "البيان"), ("opening", "أول المدة"), ("change", "صافي الحركة"), ("ending", "آخر المدة")]
        yield base, dict(base), "header"
        for k, title in HEADINGS.items():
            if k == "other" and not has_other(self.result):
                continue
            bit = {"capital": 1, "partner": 2}.get(k, 0)
            expanded = bit & self.expand.currentIndex()
            prefix = ("▼  " if expanded else "◀  ") if bit else ""
            yield base, dict(name=prefix + title, opening=res["opening"][k], change=res["changes"][k],
                             ending=res["ending"][k], column=k, bit=bit), "group"
            if not expanded:
                continue
            cols = partner_columns(k, res["details"][k], self.visible_keys)
            yield cols, dict(cols), "subhead"
            for p in res["details"][k]:
                yield cols, dict(p, column=k), p.get("kind", "person")
        yield base, dict(name="إجمالي حقوق الملكية", opening=sum(res["opening"].values()),
                         change=sum(res["changes"].values()), ending=sum(res["ending"].values())), "closing"

    def refresh_list(self):
        if not self._ready or not self._allowed():
            return
        t = self.table
        t.clearSpans()
        partners = self.tabs.currentIndex() == 1
        self.hint.setText("اضغط على اسم الشريك لفتح كشف حسابه. نسبة المساهمة من رأس المال آخر المدة. القوسين للخصم."
                          if partners else "اضغط على بيان الحركة لعرض قيودها. المبالغ بين قوسين بتخصم من الرصيد.")
        t.horizontalHeader().setVisible(not partners)
        if partners:
            sections = list(self._sections())
            n = max(len(c) for c, _, _ in sections)
            columns = [(str(i), "") for i in range(n)]
            rows = []
            for cols, data, kind in sections:
                edges = [round(i * n / len(cols)) for i in range(len(cols) + 1)]
                cells = {str(edges[i]): self.format_cell(k, data.get(k), data) for i, (k, _) in enumerate(cols)}
                rows.append(dict(cells, kind=kind, data=data, edges=edges))
            t.setToolTip("اضغط على اسم الشريك لكشف حسابه. نسبة المساهمة من رأس المال آخر المدة.")
        else:
            columns = self.COLUMNS
            rows = matrix_rows(self.result, self.summary.currentIndex() == 1)
            t.setToolTip("اضغط على البيان لمراجعة الحركات. المبالغ بين قوسين بتخصم من الرصيد.")
        t.columns = columns
        t.setColumnCount(len(columns))
        t.setHorizontalHeaderLabels([title for _, title in columns])
        for i in range(len(columns)):
            t.showColumn(i)
        if not partners:
            self._apply_columns()
        t.set_rows(rows)
        header = t.horizontalHeader()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(96)
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setStyleSheet(f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:6px;}}")
        colors = {"header": (GREEN, "white"), "group": ("#E0E8F1", "#183354"),
                  "opening": ("#E0E8F1", "#183354"), "subhead": ("#ECF4FA", "#183354"),
                  "total": ("#E8F5EC", IN_COLOR), "net": ("#E8F5EC", IN_COLOR),
                  "closing": ("#193653", "white")}
        for i, row in enumerate(rows):
            kind = row["kind"]
            if partners:
                for left, right in zip(row["edges"], row["edges"][1:]):
                    if right - left > 1:
                        t.setSpan(i, left, 1, right - left)
            for j in range(len(columns)):
                item = t.item(i, j)
                if kind in colors:
                    bg, fg = colors[kind]
                    item.setBackground(QColor(bg))
                    item.setForeground(QColor(fg))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                elif j == 0:
                    item.setForeground(QColor("#1559A2"))
                elif item.text().startswith("(") or item.text() == "عليه":
                    item.setForeground(QColor(OUT_COLOR))
                elif item.text() not in ("", "—", "0.00", "متوازن"):
                    item.setForeground(QColor(IN_COLOR))

    def _double_click(self, i, j):
        if j and self.table.rows[i]["kind"] == "person":
            self._click(i, 0)

    def _click(self, i, j):
        if j:
            return
        row = self.table.rows[i]
        data = row.get("data", row)
        if data.get("bit"):
            self.expand.setCurrentIndex(self.expand.currentIndex() ^ data["bit"])
        elif row["kind"] == "person" and data.get("partner_id"):
            self.open_details(data)
        elif row["kind"] == "group" or (row["kind"] == "movement" and row["groups"] != ("carry",)):
            self.open_details(data)

    def open_details(self, data):
        if not self._allowed():
            return
        res = self.result
        pid, col = data.get("partner_id"), data.get("column")
        try:
            lines = self.service.details(res, column=col, partner_id=pid, groups=data.get("groups", ()))
        except Exception as exc:
            messages.show_error(self, "تعذّر فتح الكشف", exc)
            return
        dlg = QDialog(self)
        dlg.resize(930, 480)
        title = f"كشف حساب {data['name']} · {HEADINGS[col]}" if pid else data["name"]
        dlg.setWindowTitle(title)
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel(f"{title}    {res['date_from']:%d/%m/%Y} — {res['date_to']:%d/%m/%Y}"))
        columns = [("entry_date", "التاريخ"), ("entry_no", "القيد"), ("code", "الحساب"),
                   ("description", "البيان"), ("debit", "مدين"), ("credit", "دائن")]
        if pid:
            columns.append(("balance", "الرصيد"))
            balance = data["opening"]
            for line in lines:
                balance += line["amount"]
                line["balance"] = balance
            lines.insert(0, dict(description="رصيد أول المدة", balance=data["opening"]))
            lines.append(dict(description="رصيد آخر المدة", balance=balance))
        table = DataTable(columns, formatter=self.format_cell)
        table.set_rows(lines)
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        layout.addWidget(table)
        layout.addWidget(QLabel("الرصيد الدائن له، والمدين عليه بين قوسين." if pid else f"عدد السطور {len(lines)}"))
        dlg.exec()
        dlg.deleteLater()

    def export_excel(self):
        owner = self.export_owner()
        if not self.can("export") or not self.result:
            return
        res = self.result
        tab = self.tabs.tabText(self.tabs.currentIndex())
        state = "بعد الإقفال" if res["include_closing"] else "قبل الإقفال"
        title = f"{tab} {res['date_from']:%d-%m-%Y} — {res['date_to']:%d-%m-%Y} {state}"
        path, _ = QFileDialog.getSaveFileName(self, "تصدير إكسل", f"{title}.xlsx", "Excel (*.xlsx)")
        if not path or owner != self.export_owner() or not self.can("export"):
            return
        try:
            if self.tabs.currentIndex():
                sections = list(self._sections())
                columns = list(self.table.columns)
                rows = [{str(i): self.format_cell(k, data.get(k), data) for i, (k, _) in enumerate(cols)}
                        for cols, data, _ in sections]
                columns = [(k, rows[0].get(k, "")) for k, _ in columns]
                rows = rows[1:]
            else:
                columns, rows = self.shown_columns(), self.table.rows
            export_rows_to_excel(Path(path), tab, columns, rows, self.format_cell,
                                 before_save=self.export_guard(owner))
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "تصدير إكسل", f"اتصدّر تقرير {tab}.")
