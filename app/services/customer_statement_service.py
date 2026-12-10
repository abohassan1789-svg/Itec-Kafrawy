"""تقريرين «👤 كشف حساب عميل إجمالي» و«👤 كشف حساب عميل تفصيلي» — المرحلة 12 «التقارير» (قرارات المستخدم
2026-12-10 — ``mockups/phase12/02_customer_statement.html``).

الكود مشترك مع «🏭 كشف حساب مورد» في :mod:`app.services.party_statement_service` (ومع الخزينة والبنك تحته):
* **كل العملاء** (``customer_id=None`` — الافتراضي) أو عميل واحد · آخر شهرين · فلتر العملة وأمر التوريد.
* «عليه (مدين)» / «له (دائن)» والرصيد = المدين − الدائن (حساب العملاء مدين) — بالجنيه زي دفتر الأستاذ.
* بيانات العميل (المجموعة · مدة السداد · **حد الائتمان ومستخدم كام %**) و**الشيكات اللي لسه في الحافظة / تحت
  التحصيل** للعلم.
* **التفصيلي** (``CustomerDetailStatementService``): الأصناف · تحصيل نقدي · تحصيل بشيك / بنك · الرصيد التراكمي —
  المرتجع والخصم المسموح به في «تحصيل نقدي» · الشيك الراجع بالسالب في «تحصيل بشيك / بنك».
* الصلاحيات: ``rep.customer_statement.view`` / ``.export`` · ``rep.customer_statement_detail.view`` / ``.export``.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.database.db import Database
from app.repositories.customer_statement_repository import CustomerStatementRepository
from app.services.cash_statement_service import PAGE_SIZE
from app.services.party_statement_service import DetailMixin, PartyStatementService

__all__ = ["DETAIL_PERM", "PAGE_SIZE", "PERM", "CustomerDetailStatementService", "CustomerStatementService"]

PERM = "rep.customer_statement"
DETAIL_PERM = "rep.customer_statement_detail"
CHEQUE_STATUS = {"portfolio": "في الحافظة", "under_collection": "تحت التحصيل"}


class CustomerStatementService(PartyStatementService):
    PERM = PERM
    HOLDER = "customer"
    HOLDERS = "customers"
    SIGN = 1
    CHEQUE_STATUS = CHEQUE_STATUS
    NOT_FOUND = "العميل ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث»."
    NO_HOLDERS = "مفيش عملاء متسجّلين — ضيف عميل من «العملاء» الأول."

    def __init__(self, db: Database | None = None, repository: CustomerStatementRepository | None = None) -> None:
        super().__init__(db, repository)

    @staticmethod
    def make_repository(db: Database) -> CustomerStatementRepository:
        return CustomerStatementRepository(db)

    def customers(self) -> list[dict[str, Any]]:
        return self.holders()

    def statement(self, customer_id: int | None, date_from: dt.date, date_to: dt.date, currency: str | None = None,
                  project_id: int | None = None, include_drafts: bool = False, source_type: str | None = None,
                  search: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """``customer_id=None`` = كل العملاء."""
        return self._statement(customer_id, date_from, date_to, currency, project_id, include_drafts, source_type,
                               search, page, page_size)


class CustomerDetailStatementService(DetailMixin, CustomerStatementService):
    """«كشف حساب عميل تفصيلي» — نفس الكشف بأعمدة الأكسس (الأصناف · تحصيل نقدي · تحصيل بشيك / بنك)."""

    PERM = DETAIL_PERM
