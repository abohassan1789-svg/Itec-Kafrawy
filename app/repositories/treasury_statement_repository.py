"""SQL تقرير «💵 كشف حساب خزينة» — الكود كله مشترك مع «🏦 كشف حساب بنك» في
:mod:`app.repositories.cash_statement_repository` (``kind="treasury"``)."""

from __future__ import annotations

from app.database.db import Database, Executor
from app.repositories.cash_statement_repository import PARTY_KINDS, CashStatementRepository

__all__ = ["PARTY_KINDS", "TreasuryStatementRepository"]


class TreasuryStatementRepository(CashStatementRepository):
    def __init__(self, db: Database | None = None) -> None:
        super().__init__("treasury", db)

    def treasuries(self, ex: Executor | None = None) -> list[dict]:
        return self.holders(ex)
