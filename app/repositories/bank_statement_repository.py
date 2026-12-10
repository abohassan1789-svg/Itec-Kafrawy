"""SQL تقرير «🏦 كشف حساب بنك» — الكود كله مشترك مع «💵 كشف حساب خزينة» في
:mod:`app.repositories.cash_statement_repository` (``kind="bank"``)."""

from __future__ import annotations

from app.database.db import Database, Executor
from app.repositories.cash_statement_repository import CashStatementRepository


class BankStatementRepository(CashStatementRepository):
    def __init__(self, db: Database | None = None) -> None:
        super().__init__("bank", db)

    def bank_accounts(self, ex: Executor | None = None) -> list[dict]:
        return self.holders(ex)
