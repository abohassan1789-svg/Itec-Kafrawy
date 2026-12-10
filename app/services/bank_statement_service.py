"""تقرير «🏦 كشف حساب بنك» — المرحلة 12 «التقارير» (نفس تصميم «💵 كشف حساب خزينة» بالظبط — قرار المستخدم
2026-12-10: «زي تصميم كشف حساب خزينة»، من غير نماذج).

الكود كله مشترك مع الخزينة في :mod:`app.services.cash_statement_service` — هنا الفروق بس:
* **الحساب البنكي** واحد أو **«كل الحسابات البنكية»** (``bank_account_id=None``) · فلتر **البنك** (``bank_id``)
  وفلتر **العملة** — الاتنين في «الكل» بس. التحويل بين حسابين بنكيين في الكشف مابيظهرش (صافيه صفر).
* مقبوضات = إيداعات · مدفوعات = سحوبات (الأرقام بالجنيه زي دفتر الأستاذ).
* الصلاحيات: ``rep.bank_statement.view`` (عرض) · ``rep.bank_statement.export`` (تصدير إكسل) — لوحدها.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.database.db import Database
from app.repositories.bank_statement_repository import BankStatementRepository
from app.services.cash_statement_service import ALL, PAGE_SIZE, CashStatementService

__all__ = ["ALL", "PAGE_SIZE", "PERM", "BankStatementService"]

PERM = "rep.bank_statement"


class BankStatementService(CashStatementService):
    PERM = PERM
    HOLDER = "bank_account"
    HOLDERS = "bank_accounts"
    GROUP = "bank"
    NOT_FOUND = "الحساب البنكي ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث»."
    NO_HOLDERS = "مفيش حسابات بنكية متسجّلة — ضيف حساب من «البنوك» الأول."
    NO_CURRENCY = "مفيش حسابات بنكية بعملة {code}."
    NO_GROUP = "البنك ده مالوش حسابات بنكية."

    def __init__(self, db: Database | None = None, repository: BankStatementRepository | None = None) -> None:
        super().__init__(db, repository)

    @staticmethod
    def make_repository(db: Database) -> BankStatementRepository:
        return BankStatementRepository(db)

    def bank_accounts(self) -> list[dict[str, Any]]:
        return self.holders()

    def banks(self) -> list[dict[str, Any]]:
        """البنوك اللي ليها حسابات (بالترتيب، من غير تكرار) — لفلتر «البنك»."""
        seen: dict[int, dict[str, Any]] = {}
        for h in self.holders():
            seen.setdefault(int(h["bank_id"]), {"id": int(h["bank_id"]), "code": h["bank_code"],
                                                "name": h["bank_name"]})
        return list(seen.values())

    def statement(self, bank_account_id: int | None, date_from: dt.date, date_to: dt.date,
                  currency: str | None = None, bank_id: int | None = None, include_drafts: bool = False,
                  source_type: str | None = None, search: str = "", page: int = 1,
                  page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        return self._statement(bank_account_id, date_from, date_to, currency, bank_id, include_drafts, source_type,
                               search, page, page_size)
