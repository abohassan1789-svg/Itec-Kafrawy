"""تقرير «🏦 كشف حساب بنك» — المرحلة 12 «التقارير» (نفس تصميم «💵 كشف حساب خزينة» بالظبط — قرار المستخدم
2026-12-10: «زي تصميم كشف حساب خزينة»، من غير نماذج).

```
┌ [عرض ▶] [تصدير إكسل] [تحديث] [خروج]                                                              ┐
│ الحساب [BNK-001-01 — … / 🏦 كل الحسابات البنكية] 🔍  البنك [كل البنوك ▾]  العملة [▾]  من [..]  إلى [..] │
│ (الشهر ده) (آخر 3 شهور) (من أول السنة) (السنة كلها)  نوع المستند [الكل ▾]  بحث [….]  ☐ المسودات      │
│ ┌ رصيد أول المدة ┐ ┌ الإيداعات ┐ ┌ السحوبات ┐ ┌ رصيد آخر المدة ┐                                    │
│ ╔ التاريخ │ (الحساب) │ نوع المستند │ رقمه │ البيان │ الطرف │ إيداعات │ سحوبات │ الرصيد ╗ ┌ ملخص بالنوع ┐ │
└ N حركة · دبل كليك على السطر = يفتح المستند                              › السابق صفحة 1 من 1 التالي ‹ ┘
```
الشاشة كلها مشتركة مع الخزينة في :mod:`app.ui.screens.cash_statement_screen` — هنا الكلام بس + فلتر «البنك»
(في «كل الحسابات البنكية» بس) · صلاحيتين ``rep.bank_statement.view`` / ``.export``.
"""

from __future__ import annotations

from app.services.bank_statement_service import BankStatementService
from app.ui.common.lookup_edit import LookupEdit
from app.ui.screens.cash_statement_screen import ALL_ID, HOLDER_COL, CashStatementScreen

__all__ = ["ALL_ID", "HOLDER_COL", "BankStatementScreen"]


class BankStatementScreen(CashStatementScreen):
    TARGET = "bank_statement"
    TITLE = "كشف حساب بنك"
    ICON = "🏦"
    LIST_TITLE = "كشف حساب بنك"
    COLUMNS = [("entry_date", "التاريخ"), ("bank_account_code", "الحساب"), ("doc_type_name", "نوع المستند"),
               ("doc_no", "رقم المستند"), ("description", "البيان"), ("party", "الطرف"),
               ("debit", "إيداعات"), ("credit", "سحوبات"), ("balance", "الرصيد")]
    HOLDER_KEY = "bank_account_id"
    HOLDER_LABEL = "الحساب"
    HOLDER_ICON = "🏦"
    HOLDERS_TITLE = "الحسابات البنكية"
    ALL_TEXT = "🏦 كل الحسابات البنكية"
    COUNT_NOUN = "حساب"
    INACTIVE_TEXT = " (موقوف)"
    PLACEHOLDER = "اكتب كود الحساب البنكي أو اسمه…"
    TRANSFER_NOTE = "التحويل بين حسابين بنكيين مابيظهرش (صافيه صفر)"
    IN_TITLE, OUT_TITLE = "إيداعات", "سحوبات"
    GROUP_KEY = "bank_id"
    GROUP_LABEL = "البنك"
    GROUP_ALL = "كل البنوك"

    @staticmethod
    def make_service() -> BankStatementService:
        return BankStatementService()

    @property
    def account_edit(self) -> LookupEdit:
        return self.holder_edit

    def _lookup_columns(self) -> list[tuple[str, str]]:
        return [("code", "الكود"), ("name", "الحساب"), ("bank", "البنك"), ("currency", "العملة")]

    def _lookup_row(self, h: dict) -> dict:
        return super()._lookup_row(h) | {"bank": h["bank_name"]}
