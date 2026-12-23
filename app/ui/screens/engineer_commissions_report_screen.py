"""تقرير «صرف نسب مهندسين المبيعات» · النموذج 1 بتعديل المستخدم (mockups/phase12/29_engineer_commissions_report.html).

الكروت: الإيرادات · التكاليف · الربح (قبل النسب) · قيمة النسب. الجدول سطر لكل مهندس في الحركة وتحته إجمالي ثابت، والضغط
على السطر بيوري حسابه ومنه للحركة نفسها. «الباقي» مش هنا (طلب المستخدم) — مكانه كشف حساب المهندس.
"""
from __future__ import annotations

from typing import Any

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from app.printing.engineer_commissions_report import commissions_pdf
from app.printing.statement_job import StatementRequest
from app.services.engineer_commission_report_service import MONEY, EngineerCommissionReportService, cell_text, value_note
from app.services.errors import BusinessError
from app.services.project_service import COMMISSION_BASES
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common.party_edit import PartyEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import _pydate, _qdate, ltr  # noqa: F401 - _qdate للاختبارات
from app.ui.screens.engineer_report_base import ALL, EngineerReportBase, money, write_scope
from app.ui.screens.stock_report_base import NAVY, RED
from app.ui.screens.trade_report_print import ReportPrintMixin
from app.ui.screens.valuation_report_base import fill_sheet

UNDER = {"commission_date": "تحت رقم الحركة", "customer": "تحت أمر التوريد"}       # بيبانوا سطر تاني في خانة اللي قبلهم
# عمودين الشاشة المركّبين ← أعمدة إكسل منفصلة (تواريخ وأرقام)
EXCEL_COLUMNS = {"period": [("date_from", "من"), ("date_to", "لـ")], "rate": [("percent", "النسبة %"), ("basis_name", "أساس النسبة")]}


def write_excel(path: str, result: dict[str, Any], columns: list[tuple[str, str]]) -> None:
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "صرف نسب المهندسين"
    titles = [new for key, title in columns for new in EXCEL_COLUMNS.get(key, [(key, title)])] + [("note", "ملاحظات")]
    rows = [{**r, "order": f"{r['order_code']} — {r['order_name']}", "basis_name": COMMISSION_BASES.get(r["basis"]),
             "note": value_note(r) or None} for r in result["rows"]]
    fill_sheet(sheet, titles, [*rows, {"number": "الإجمالي", "total": True, **{k: result[k] for k in MONEY}}])
    write_scope(sheet, (("تاريخ الصرف من", result["date_from"]), ("لحد", result["date_to"]),
                        ("المهندس", result["engineer"] or "كل المهندسين"), ("أمر التوريد", result["order"] or "كل أوامر التوريد"),
                        ("بالجنيه المصري", "الحركات المترحّلة بس")))
    book.save(path)


class EngineerCommissionsReportScreen(ReportPrintMixin, EngineerReportBase):
    TARGET = "engineer_commissions_report"
    TITLE = "تقرير صرف نسب مهندسين المبيعات"
    ICON = "💼"
    LIST_TITLE = "نسب المهندسين بالجنيه  •  حسب تاريخ الصرف"
    COLUMNS = [("number", "الحركة"), ("commission_date", "تاريخ الصرف"), ("engineer", "المهندس"), ("order", "أمر التوريد"),
               ("customer", "العميل"), ("period", "عن فترة"), ("revenue", "إيراد المبيعات"), ("cost", "التكلفة"),
               ("profit", "ربح الفترة"), ("rate", "النسبة"), ("value", "القيمة"), ("settled", "المسدد")]
    LOCKED_COLUMNS = ("number", "value")
    MONEY_START = 6
    CARDS = (("revenue", "إجمالي الإيرادات", NAVY), ("cost", "إجمالي التكاليف", "#19569A"), ("profit", "إجمالي الربح", "#0E7490"),
             ("value", "إجمالي قيمة النسب", GREEN))

    PERIODS = (("two", "آخر شهرين"), ("month", "الشهر الحالي"), ("quarter", "الربع الحالي"), ("year", "من أول السنة"))
    FLEX = "order"
    TEXT = {"from": "تاريخ الصرف من", "to": "لحد", "reset": "إعادة ضبط", "hint": "اضغط على السطر تشوف نسبته اتحسبت إزاي",
            "bad_period": "تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.", "run_error": "تعذّر عرض التقرير",
            "detail_error": "تعذّر عرض التوضيح", "open": "افتح الحركة", "open_error": "تعذّر فتح الحركة",
            "export": "تصدير إكسل", "export_error": "تعذّر التصدير", "exported": "اتصدّرت كل الصفحات حسب الفلاتر."}

    def __init__(self, service: EngineerCommissionReportService | None = None, **extra: Any) -> None:
        super().__init__(service or EngineerCommissionReportService(), **extra)

    # ---- الفلاتر ---------------------------------------------------------------------------------
    def add_list_filters(self, layout: QVBoxLayout) -> None:
        row, parties = QHBoxLayout(), QHBoxLayout()
        self._add_dates(row)
        self.engineer_edit = PartyEdit("اكتب كود المهندس أو اسمه…", self.service.engineers, "مهندسين المبيعات",
                                       extras=[(ALL, "كل المهندسين")], include_inactive=True, label=lambda r: r["name"])
        self.order_edit = PartyEdit("اكتب رقم الأمر أو اسمه…", self.service.orders, "أوامر التوريد",
                                    columns=[("code", "الأمر"), ("name", "الاسم"), ("customer", "العميل")],
                                    extras=[(ALL, "كل أوامر التوريد")])
        self.engineer_find = self._add_party(parties, "المهندس", self.engineer_edit)
        self.order_find = self._add_party(parties, "أمر التوريد", self.order_edit)
        self._add_reset(parties)
        self._place_filters(layout, row, parties, (0, 1))
        layout.insertLayout(1, self._noted_cards(self.CARDS))
        self.notes["profit"].setText("قبل قيمة النسب")

    def _configure_table(self) -> None:
        super()._configure_table()
        self.table.horizontalHeaderItem(self.column_keys().index("settled")).setToolTip(
            "بالدفعات والخصومات لحد النهارده، موزّعة على الأقدم الأول (الدفعة على حساب المهندس كله)")

    def column_note(self, key: str) -> str:
        return f"  ({UNDER[key]})" if key in UNDER else super().column_note(key)

    def reset(self) -> None:
        self.engineer_edit.set_party(ALL)
        self.order_edit.set_party(ALL)
        self._set_period("two")

    def refresh_screen(self) -> None:
        self.engineer_edit.reload()
        self.order_edit.reload()
        self.run()

    def filters(self) -> dict[str, Any]:
        return dict(date_from=_pydate(self.from_edit.date()), date_to=_pydate(self.to_edit.date()), engineer_id=self._picked(self.engineer_edit),
                    project_id=self._picked(self.order_edit))

    # ---- العرض -----------------------------------------------------------------------------------
    def _clear_result(self) -> None:
        super()._clear_result()
        self.notes["value"].clear()

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        return cell_text(key, row, self.visible_keys, ltr)

    def refresh_list(self) -> None:
        if not self._ready or not self._allowed():
            return
        r = self.result
        count = len(r["rows"])
        start, pages = self._turn_page(count, PAGE_SIZE)
        self.export_button.setEnabled(bool(count) and self.can("export"))
        keys = self.column_keys()
        for key in UNDER:
            self.table.setColumnHidden(keys.index(key), True)
        self.table.set_rows(r["rows"][start:start + PAGE_SIZE])
        self.table.horizontalHeader().setStretchLastSection(False)
        for i, row in enumerate(self.table.rows):
            self.table.setRowHeight(i, 38)
            value = self.table.item(i, keys.index("value"))
            value.setForeground(QColor(RED if row["value"] < 0 else GREEN if row["value"] else "#64748B"))
            if row["profit"] is not None and row["profit"] < 0:
                self.table.item(i, keys.index("profit")).setForeground(QColor(RED))
            settled = self.table.item(i, keys.index("settled"))
            settled.setForeground(QColor("#9A3412" if row["value"] < 0 else GREEN if row["full"] else "#111827"))
        for key, label in self.cards.items():
            label.setText(f"{r[key]:,.2f}")
        self.notes["value"].setText(f"بعد خصم {money(r['deducted'])}" if r["deducted"] else "")
        self._show_totals({"number": f"الإجمالي ({count} سطر)", **{k: money(r[k]) for k in MONEY}} if count else {})
        self._show_check()
        self.count_label.setText(
            f"{r['commissions']} حركة  •  {r['engineers']} مهندس  •  {r['orders']} أمر توريد  •  صفحة {self.page} من {pages}  •  "
            "الحركات المترحّلة بس  •  اضغط على السطر تشوف حسابه" if count else "مفيش نسب اتصرفت بالفلاتر دي.")

    def _show_check(self) -> None:
        r = self.result
        self.check.setVisible(r["profit_item"] is not None and bool(r["rows"]))
        if r["profit_item"] is None:
            return
        same = r["value"] + r["manual"] == r["profit_item"]
        extra = f" + قيود يدوي على الحساب {money(r['manual'])}" if r["manual"] else ""
        self._show_verdict(f"قيمة النسب {money(r['value'])}{extra} {'=' if same else '≠'} بند «نسبة مهندس المبيعات» في تقرير الربحية "
                           f"لنفس الفترة {money(r['profit_item'])} {'✔' if same else '⚠'}", same)

    # ---- التوضيح وفتح الحركة ------------------------------------------------------------------------
    def detail_title(self, row: dict[str, Any]) -> str:
        return f"{row['number']}  •  {row['engineer']}  •  {row['order_code']}"

    def document(self, row: dict[str, Any]) -> tuple[str, int]:
        return "engineer_commissions", row["commission_id"]

    # ---- الطباعة ----------------------------------------------------------------------------------
    def _make_print_request(self) -> StatementRequest:
        for edit in (self.engineer_edit, self.order_edit):
            edit.resolve()                                       # كلام مكتوب والخانة لسه ماتسابتش
            if edit.currentData() is None:
                raise BusinessError(f"راجع اختيار {edit.accessibleName()} قبل الطباعة. اختار من البحث أو اختار الكل.")
        service = type(self.service)
        return StatementRequest(settings=self.service.db.settings, service_type=service, load=service.report, filters=self.filters(),
                                columns=tuple(self.shown_columns()), render=commissions_pdf, options=dict(cards=self.CARDS))

    # ---- الإكسل -----------------------------------------------------------------------------------
    def write_excel(self, path: str) -> None:
        write_excel(path, self.result, self.shown_columns())
