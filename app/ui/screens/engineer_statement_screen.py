"""«كشف حساب مهندسي المبيعات» · النموذج 1 (mockups/phase12/30_engineer_statement.html)، وكل كلام الشاشة بالعربية الفصحى
(طلب المستخدم 2026-12-23).

الجدول: رصيد أول المدة ← الحركات بالرصيد بعد كل حركة ← الإجمالي الثابت تحت، وجنبه ملخص حسب النوع. «جميع المهندسين» بعمود
المهندس والرصيد الإجمالي، واختيار مهندس بيطلّع بياناته ورصيده. الضغط على السطر بيوري توضيحه ومنه للمستند.
"""
from __future__ import annotations

from html import escape
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QVBoxLayout

from app.printing.engineer_statement import statement_pdf
from app.printing.statement_job import StatementRequest, displayed_report
from app.repositories.engineer_payment_repository import PAYMENT_DOC
from app.repositories.project_profitability_repository import COMMISSION_DOC
from app.services.engineer_statement_service import (
    EVERYONE, KINDS, EngineerStatementService, balance_column, balance_text, balance_title, card_notes, cell_text, engineer_info,
    engineers_text, ledger_check, moves_text, opening_text,
)
from app.services.errors import BusinessError
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common.data_table import DataTable
from app.ui.common.party_edit import PartyEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import _pydate, _qdate, ltr  # noqa: F401 - _qdate للاختبارات
from app.ui.screens.engineer_report_base import ALL, EngineerReportBase, money, write_scope
from app.ui.screens.stock_report_base import NAVY, RED
from app.ui.screens.trade_report_print import ReportPrintMixin
from app.ui.screens.valuation_report_base import fill_sheet

BLUE, TEAL, MUTED, CUT = "#19569A", "#0E7490", "#64748B", "#9A3412"
OPENING_BG = "#EFF6FF"
SCREENS = {COMMISSION_DOC: "engineer_commissions", PAYMENT_DOC: "engineer_payments"}


def write_excel(path: str, result: dict[str, Any], columns: list[tuple[str, str]]) -> None:
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "كشف حساب المهندسين"
    rows = [{**r, "kind": KINDS[r["kind"]], "description": cell_text("description", r).replace("\n", " • "), "due": r["due"] or None,
             "paid": r["paid"] or None} for r in result["rows"]]
    fill_sheet(sheet, columns, [{"description": "رصيد أول المدة", "balance": result["opening"]}, *rows,
                                {"entry_date": "الإجمالي", "total": True, **{k: result[k] for k in ("due", "paid", "balance")}}])
    engineer = result["engineer"]
    write_scope(sheet, (("المهندس", f"{engineer['code']} — {engineer['name_ar']}" if engineer else EVERYONE), ("من", result["date_from"]),
                        ("إلى", result["date_to"]), ("بالجنيه المصري", "الحركات المرحّلة فقط")))
    book.save(path)


class EngineerStatementScreen(ReportPrintMixin, EngineerReportBase):
    TARGET = "engineer_statement"
    TITLE = "كشف حساب مهندسي المبيعات"
    ICON = "📒"
    LIST_TITLE = f"{EVERYONE}  •  بالجنيه"
    COLUMNS = [("entry_date", "التاريخ"), ("engineer", "المهندس"), ("kind", "النوع"), ("number", "رقم المستند"),
               ("description", "البيان"), ("due", "المستحق"), ("paid", "المسدد"), ("balance", "الرصيد")]
    LOCKED_COLUMNS = ("entry_date", "description", "balance")
    MONEY_START = 5
    FLEX = "description"
    ONE_ROW_WIDTH = 1200
    CARDS = (("opening", "رصيد أول المدة", BLUE), ("due", "المستحق خلال الفترة", GREEN), ("paid", "المسدد خلال الفترة", TEAL),
             ("balance", "المتبقي لهم", NAVY))
    PERIODS = (("month", "الشهر الحالي"), ("two", "آخر شهرين"), ("three", "آخر ثلاثة أشهر"), ("full", "السنة كاملة"))
    TEXT = {"from": "من", "to": "إلى", "reset": "إعادة التعيين", "hint": "اضغط على أي سطر لعرض تفاصيله",
            "bad_period": "يجب أن يسبق تاريخ البداية تاريخ النهاية أو يساويه.", "bad_party": "اختر المهندس من البحث، أو اختر «جميع المهندسين».",
            "run_error": "تعذّر عرض الكشف", "detail_error": "تعذّر عرض التفاصيل", "open": "فتح المستند", "open_error": "تعذّر فتح المستند",
            "export": "تصدير إلى إكسل", "export_error": "تعذّر التصدير", "exported": "تم تصدير جميع الحركات حسب الفترة والمهندس."}

    def __init__(self, service: EngineerStatementService | None = None, **extra: Any) -> None:
        super().__init__(service or EngineerStatementService(), **extra)

    # ---- البناء ----------------------------------------------------------------------------------
    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        super().add_toolbar_buttons(layout)
        self.run_button.setToolTip("عرض الكشف حسب المهندس والفترة")
        self.print_button.setToolTip("معاينة الكشف وطباعته أو حفظه بصيغة PDF")
        self.columns_button.setToolTip("اختر الأعمدة الظاهرة، ويُحفظ اختيارك")
        self.export_button.setText(self.TEXT["export"])
        self.export_button.setMinimumWidth(self.export_button.fontMetrics().horizontalAdvance(self.TEXT["export"]) + 30)

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        party, dates = QHBoxLayout(), QHBoxLayout()
        self.engineer_edit = PartyEdit(
            "اكتب كود المهندس أو اسمه…", self.service.engineers, "مهندسو المبيعات", extras=[(ALL, EVERYONE)], include_inactive=True,
            columns=[("code", "الكود"), ("name", "المهندس"), ("phone", "الهاتف"), ("left", "المتبقي له")],
            to_row=lambda e: {"code": e["code"], "name": e["name_ar"] + ("" if e["is_active"] else " (موقوف)"), "phone": e["phone"] or "",
                              "left": balance_text(e["left"], ltr)})
        party.addWidget(QLabel("المهندس"))
        self.engineer_find = self._add_party(party, "المهندس", self.engineer_edit)
        self.engineer_find.setToolTip("بحث واختيار المهندس (F1)")
        self._add_dates(dates)
        self._add_reset(dates)
        self._place_filters(layout, party, dates, (1, 0))
        self.info = QLabel()
        self.info.setTextFormat(Qt.RichText)
        self.info.setStyleSheet(f"QLabel {{background:white;border:1px solid #E2E8F0;border-right:4px solid {GREEN};border-radius:6px;"
                                "padding:5px 11px;}")
        self.info.hide()
        layout.insertWidget(1, self.info)
        layout.insertLayout(2, self._noted_cards(self.CARDS))

    def _configure_table(self) -> None:
        super()._configure_table()
        self.summary = DataTable([("title", "ملخص حسب النوع"), ("count", "العدد"), ("value", "القيمة")],
                                 formatter=lambda key, value, _row: money(value) if key == "value" else str(value))
        self.summary.setSelectionMode(DataTable.NoSelection)
        self.summary.setFocusPolicy(Qt.NoFocus)
        self.summary.horizontalHeader().setStyleSheet(self.table.horizontalHeader().styleSheet())
        self.table_row.addWidget(self.summary)

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        if hasattr(self, "summary"):
            self.summary.setFixedWidth(min(390, max(270, event.size().width() // 5)))

    def column_note(self, key: str) -> str:
        return "  (مع جميع المهندسين فقط)" if key == "engineer" else super().column_note(key)

    def auto_hidden_columns(self) -> set[str]:
        return {"engineer"} if self.result and self.result["engineer"] else set()

    # ---- الفلاتر ---------------------------------------------------------------------------------
    def _on_choice(self, value: Any) -> None:
        if value is None:
            self.engineer_edit.setToolTip(self.TEXT["bad_party"])
        self.run()

    def reset(self) -> None:
        self.engineer_edit.set_party(ALL)
        self._set_period("two")

    def refresh_screen(self) -> None:
        self.engineer_edit.reload()
        self.run()

    def filters(self) -> dict[str, Any]:
        return dict(date_from=_pydate(self.from_edit.date()), date_to=_pydate(self.to_edit.date()), engineer_id=self._picked(self.engineer_edit))

    def run(self) -> None:
        if self._ready and not self.same_viewer():
            self._clear_result()
            return
        if self._ready and self.engineer_edit.currentData() is None:         # كلام مالوش مهندس ← مايتعرضش كشف الكل مكانه
            self._clear_result()
            self.count_label.setText(self.TEXT["bad_party"])
            return
        super().run()

    # ---- العرض -----------------------------------------------------------------------------------
    def _clear_result(self) -> None:
        super()._clear_result()
        self.summary.set_rows([])
        self.info.hide()
        for note in self.notes.values():
            note.clear()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if row["kind"] == "opening":
            return row["text"] if key == "entry_date" else balance_text(value, ltr) if key == "balance" else ""
        return cell_text(key, row, ltr)

    def _opening_row(self, start: int) -> dict[str, Any]:
        """أول صف في الصفحة: رصيد أول المدة، أو الرصيد المنقول من الصفحة اللي قبلها."""
        r = self.result
        if start:
            return {"kind": "opening", "text": "رصيد منقول من الصفحة السابقة", "balance": r["rows"][start - 1]["balance"]}
        return {"kind": "opening", "text": opening_text(r, ltr), "balance": r["opening"]}

    def refresh_list(self) -> None:
        if not self._ready or not self._allowed():
            return
        r = self.result
        count = len(r["rows"])
        self.table.clearSpans()
        start, pages = self._turn_page(count, PAGE_SIZE)
        self.export_button.setEnabled(bool(count or r["opening"]) and self.can("export"))
        self.table.set_rows([self._opening_row(start), *r["rows"][start:start + PAGE_SIZE]])
        self.table.horizontalHeader().setStretchLastSection(False)
        self._paint_rows()
        self._show_cards()
        self._show_info()
        self._show_summary()
        self._show_totals({"entry_date": f"الإجمالي ({moves_text(count)})" if count else "الإجمالي",
                           **{k: money(r[k]) for k in ("due", "paid")}, "balance": balance_text(r["balance"], ltr)})
        self._show_check()
        whom = "" if r["engineer"] else f"{engineers_text(r['engineers'])}  •  " if r["engineers"] else ""
        moves = f"{moves_text(count)} خلال الفترة" if count else "لا توجد حركات خلال الفترة"
        self.count_label.setText(f"{whom}{moves}  •  صفحة {self.page} من {pages}  •  الحركات المرحّلة فقط  •  {self.TEXT['hint']}")

    def _paint_rows(self) -> None:
        keys = {key: i for i, key in enumerate(self.column_keys())}
        self.table.setSpan(0, 0, 1, self.MONEY_START)
        for i, row in enumerate(self.table.rows):
            opening = row["kind"] == "opening"
            self.table.setRowHeight(i, 30 if opening else 38)
            balance = self.table.item(i, keys["balance"])
            if opening:
                for c in range(len(keys)):
                    item = self.table.item(i, c)
                    item.setBackground(QColor(OPENING_BG))
                    item.setForeground(QColor(BLUE))
                self.table.item(i, 0).setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                self.table.item(i, 0).setSizeHint(QSize(1, 1))   # الكلام ممدود على الأعمدة ← مايعرّضش عمود التاريخ
            else:
                self.table.item(i, keys["due"]).setForeground(QColor(RED if row["due"] < 0 else GREEN if row["due"] else MUTED))
                self.table.item(i, keys["paid"]).setForeground(QColor(BLUE if row["paid"] else MUTED))
                if row["kind"] == "deduction":
                    self.table.item(i, keys["kind"]).setForeground(QColor(CUT))
                description = self.table.item(i, keys["description"])
                description.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
                description.setToolTip(description.text())
            font = balance.font()
            font.setBold(True)
            balance.setFont(font)
            if row["balance"] < 0:
                balance.setForeground(QColor(RED))

    def _show_cards(self) -> None:
        r = self.result
        for key in ("opening", "due", "paid"):
            self.cards[key].setText(money(r[key]))
        self.card_titles["balance"].setText(balance_title(r))
        self.cards["balance"].setText(money(abs(r["balance"])))
        for key, note in card_notes(r, ltr).items():
            self.notes[key].setText(note)

    def _show_info(self) -> None:
        engineer = self.result["engineer"]
        self.table.horizontalHeaderItem(self.column_keys().index("balance")).setText(balance_column(self.result))
        self.table.parentWidget().setTitle(f"{engineer['name_ar'] if engineer else EVERYONE}  •  بالجنيه")
        self.info.setVisible(engineer is not None)
        if engineer is None:
            return
        self.info.setText(f"<b>{escape(engineer['name_ar'])}</b>" + "".join(
            f"<span style='color:#5B6B80'>&nbsp;&nbsp;&nbsp;•&nbsp;&nbsp;&nbsp;{escape(part)}</span>" for part in engineer_info(self.result, ltr)))

    def _show_summary(self) -> None:
        self.summary.set_rows(self.result["summary"])
        header = self.summary.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        for i, row in enumerate(self.result["summary"]):
            self.summary.item(i, 2).setForeground(QColor(RED if row["value"] < 0 else BLUE if row["paid"] else GREEN))

    def _show_check(self) -> None:
        equation, verdict, same = ledger_check(self.result, ltr)
        self.check.show()
        self._show_verdict(f"{equation}      {verdict} {'✔' if same else '⚠'}", same)

    # ---- التفاصيل وفتح المستند ----------------------------------------------------------------------
    def detail_title(self, row: dict[str, Any]) -> str:
        return "  •  ".join(filter(None, (row["number"], row["engineer"], row["order_code"])))

    def document(self, row: dict[str, Any]) -> tuple[str, int]:
        screen = SCREENS.get(row["source_type"])
        return (screen, row["source_id"]) if screen else ("journal_entries", row["entry_id"])

    def _details(self, index: int, column: int) -> None:
        if index < len(self.table.rows) and self.table.rows[index]["kind"] != "opening":
            super()._details(index, column)

    # ---- الطباعة ----------------------------------------------------------------------------------
    def _make_print_request(self) -> StatementRequest:
        self.engineer_edit.resolve()                             # كلام مكتوب والخانة لسه ماتسابتش
        if self.engineer_edit.currentData() is None:
            raise BusinessError(self.TEXT["bad_party"])
        filters = self.filters()
        if not self._allowed() or any(self.result[k] != value for k, value in filters.items()):
            raise BusinessError("أعد عرض الكشف قبل الطباعة.")
        return StatementRequest(settings=self.service.db.settings, service_type=type(self.service),
                                load=displayed_report(self.result), filters=filters,
                                columns=tuple(self.shown_columns()), render=statement_pdf, options=dict(cards=self.CARDS))

    # ---- الإكسل -----------------------------------------------------------------------------------
    def write_excel(self, path: str) -> None:
        write_excel(path, self.result, self.shown_columns())
