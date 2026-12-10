"""تقريرين «🏭 كشف حساب مورد إجمالي» و«🏭 كشف حساب مورد تفصيلي» — المرحلة 12 «التقارير» (قرار المستخدم
2026-12-10: «زي تصميم كشف حساب عميل» — من غير نماذج).

نفس كود كشف العميل (:mod:`app.services.party_statement_service`) بالعكس:
* **كل الموردين** (``supplier_id=None`` — الافتراضي) أو مورد واحد · آخر شهرين · فلتر العملة وأمر التوريد · في
  «الكل» التحويل من مورد لمورد (صافيه صفر) مابيظهرش.
* حساب الموردين **دائن** (``SIGN = -1``): «له (دائن)» = علينا للمورد (فواتير الشراء…) · «عليه (مدين)» = دفعنا
  (سداد · مرتجع · شيكات صادرة) · **«الرصيد المستحق للمورد»** = الدائن − المدين — موجب لما يبقى علينا، وهو نفس رقم
  دفتر الأستاذ («X دائن») بالجنيه.
* بيانات المورد (المجموعة · الموبايل · مدة السداد) و**الشيكات الصادرة اللي لسه ماتصرفتش** للعلم.
* **التفصيلي** (``SupplierDetailStatementService``): أصناف فاتورة الشراء + «ض.ق.م» + «خصم» · مرتجع الشراء بأصنافه
  في «سداد نقدي» · «سداد نقدي» و«سداد بشيك / بنك» بدل «تحصيل» · الخصم المكتسب (قيد يدوي مدين) في «سداد نقدي».
* الصلاحيات: ``rep.supplier_statement.view`` / ``.export`` · ``rep.supplier_statement_detail.view`` / ``.export``.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.database.db import Database
from app.repositories.supplier_statement_repository import SupplierStatementRepository
from app.services.cash_statement_service import PAGE_SIZE
from app.services.party_statement_service import DetailMixin, PartyStatementService

__all__ = ["DETAIL_PERM", "PAGE_SIZE", "PERM", "SupplierDetailStatementService", "SupplierStatementService"]

PERM = "rep.supplier_statement"
DETAIL_PERM = "rep.supplier_statement_detail"
CHEQUE_STATUS = {"issued": "لسه ماتصرفش"}


class SupplierStatementService(PartyStatementService):
    PERM = PERM
    HOLDER = "supplier"
    HOLDERS = "suppliers"
    SIGN = -1
    CHEQUE_STATUS = CHEQUE_STATUS
    NOT_FOUND = "المورد ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث»."
    NO_HOLDERS = "مفيش موردين متسجّلين — ضيف مورد من «الموردين» الأول."

    def __init__(self, db: Database | None = None, repository: SupplierStatementRepository | None = None) -> None:
        super().__init__(db, repository)

    @staticmethod
    def make_repository(db: Database) -> SupplierStatementRepository:
        return SupplierStatementRepository(db)

    def suppliers(self) -> list[dict[str, Any]]:
        return self.holders()

    def statement(self, supplier_id: int | None, date_from: dt.date, date_to: dt.date, currency: str | None = None,
                  project_id: int | None = None, include_drafts: bool = False, source_type: str | None = None,
                  search: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """``supplier_id=None`` = كل الموردين."""
        return self._statement(supplier_id, date_from, date_to, currency, project_id, include_drafts, source_type,
                               search, page, page_size)


class SupplierDetailStatementService(DetailMixin, SupplierStatementService):
    """«كشف حساب مورد تفصيلي» — نفس الكشف بأعمدة الأكسس (الأصناف · سداد نقدي · سداد بشيك / بنك)."""

    PERM = DETAIL_PERM
