"""تقرير «💵 كشف حساب خزينة» — المرحلة 12 «التقارير» (النموذج 2 «كروت ملخص فوق + جدول + ملخص بالنوع» من
غير الرسم البياني — اختيار المستخدم وردوده 2026-12-10).

الكود كله مشترك مع «🏦 كشف حساب بنك» في :mod:`app.services.cash_statement_service` — هنا الفروق بس:
* **الخزنة** واحدة أو **«كل الخزائن»** (``treasury_id=None``) · فلتر **العملة** (خزائن عملة معيّنة أو الكل).
* الصلاحيات: ``rep.treasury_statement.view`` (عرض) · ``rep.treasury_statement.export`` (تصدير إكسل) — لوحدها
  ومش مربوطة بشاشة «كشف الحساب» في «الحسابات».
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.database.db import Database
from app.repositories.treasury_statement_repository import TreasuryStatementRepository
from app.services.cash_statement_service import ALL, PAGE_SIZE, PARTY_NAMES, ZERO, CashStatementService

__all__ = ["ALL", "PAGE_SIZE", "PARTY_NAMES", "PERM", "ZERO", "TreasuryStatementService"]

PERM = "rep.treasury_statement"
NOT_FOUND = "الخزنة دي مش موجودة (ممكن تكون اتمسحت) — دوس «تحديث»."
NO_TREASURY = "مفيش خزائن متسجّلة — ضيف خزنة من «الخزائن» الأول."
NO_CURRENCY = "مفيش خزائن بعملة {code}."


class TreasuryStatementService(CashStatementService):
    PERM = PERM
    HOLDER = "treasury"
    HOLDERS = "treasuries"
    NOT_FOUND = NOT_FOUND
    NO_HOLDERS = NO_TREASURY
    NO_CURRENCY = NO_CURRENCY

    def __init__(self, db: Database | None = None, repository: TreasuryStatementRepository | None = None) -> None:
        super().__init__(db, repository)

    @staticmethod
    def make_repository(db: Database) -> TreasuryStatementRepository:
        return TreasuryStatementRepository(db)

    def treasuries(self) -> list[dict[str, Any]]:
        return self.holders()

    def statement(self, treasury_id: int | None, date_from: dt.date, date_to: dt.date, currency: str | None = None,
                  include_drafts: bool = False, source_type: str | None = None, search: str = "",
                  page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        return self._statement(treasury_id, date_from, date_to, currency, None, include_drafts, source_type,
                               search, page, page_size)
