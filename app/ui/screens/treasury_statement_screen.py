"""تقرير «💵 كشف حساب خزينة» — المرحلة 12 «التقارير» (النموذج 2 من غير الرسم البياني — اختيار المستخدم
وردوده 2026-12-10).

الطباعة خاصة بكشف الخزينة. النموذج ١ «ملخص الأرصدة» بالعرض ومن غير توقيعات.
الخزنة 🔍 أو «🧮 كل الخزائن» · العملة · مقبوضات / مدفوعات · صلاحيتين ``rep.treasury_statement.view`` / ``.export``.
"""

from __future__ import annotations

from PySide6.QtWidgets import QFileDialog  # noqa: F401  (اختبارات التصدير)

from app.printing.treasury import COLUMNS as TREASURY_COLUMNS, treasury_pdf
from app.services.treasury_statement_service import TreasuryStatementService
from app.ui.common.lookup_edit import LookupEdit
from app.ui.screens.cash_statement_screen import ALL_ID, HOLDER_COL, PrintableCashStatementScreen

__all__ = ["ALL_ID", "HOLDER_COL", "TreasuryStatementScreen"]


class TreasuryStatementScreen(PrintableCashStatementScreen):
    TARGET = "treasury_statement"
    TITLE = "كشف حساب خزينة"
    ICON = "💵"
    LIST_TITLE = "كشف حساب خزينة"
    COLUMNS = TREASURY_COLUMNS
    render_pdf = staticmethod(treasury_pdf)
    HOLDER_KEY = "treasury_id"
    HOLDER_LABEL = "الخزنة"
    HOLDER_ICON = "💵"
    HOLDERS_TITLE = "الخزائن"
    ALL_TEXT = "🧮 كل الخزائن"
    COUNT_NOUN = "خزنة"
    INACTIVE_TEXT = " (موقوفة)"
    PLACEHOLDER = "اكتب كود الخزنة أو اسمها…"
    TRANSFER_NOTE = "التحويل بين خزنتين مابيظهرش (صافيه صفر)"
    IN_TITLE, OUT_TITLE = "مقبوضات", "مدفوعات"

    @staticmethod
    def make_service() -> TreasuryStatementService:
        return TreasuryStatementService()

    @property
    def treasury_edit(self) -> LookupEdit:
        return self.holder_edit
