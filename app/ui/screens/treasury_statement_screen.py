"""تقرير «💵 كشف حساب خزينة» — المرحلة 12 «التقارير» (النموذج 2 من غير الرسم البياني — اختيار المستخدم
وردوده 2026-12-10).

الشاشة كلها مشتركة مع «🏦 كشف حساب بنك» في :mod:`app.ui.screens.cash_statement_screen` — هنا الكلام بس:
الخزنة 🔍 أو «🧮 كل الخزائن» · العملة · مقبوضات / مدفوعات · صلاحيتين ``rep.treasury_statement.view`` / ``.export``.
"""

from __future__ import annotations

from PySide6.QtWidgets import QFileDialog  # noqa: F401  (الاختبارات بتبدّل getSaveFileName من هنا)

from app.services.treasury_statement_service import TreasuryStatementService
from app.ui.common.lookup_edit import LookupEdit
from app.ui.screens.cash_statement_screen import ALL_ID, HOLDER_COL, CashStatementScreen

__all__ = ["ALL_ID", "HOLDER_COL", "TreasuryStatementScreen"]


class TreasuryStatementScreen(CashStatementScreen):
    TARGET = "treasury_statement"
    TITLE = "كشف حساب خزينة"
    ICON = "💵"
    LIST_TITLE = "كشف حساب خزينة"
    COLUMNS = [("entry_date", "التاريخ"), ("treasury_code", "الخزنة"), ("doc_type_name", "نوع المستند"),
               ("doc_no", "رقم المستند"), ("description", "البيان"), ("party", "الطرف"),
               ("debit", "مقبوضات"), ("credit", "مدفوعات"), ("balance", "الرصيد")]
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
