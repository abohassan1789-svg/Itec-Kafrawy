"""حركة صنف واحد بالوحدة الأساسية ورصيد كل سطر."""
import datetime as dt

from app.database.db import Database, get_db
from app.repositories.item_movement_repository import ItemMovementRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.warehouse_report_service import KINDS, LABELS, ZERO, movement_key


class ItemMovementService:
    PERM = "rep.item_movement"

    def __init__(self, db: Database | None = None):
        self.db = db or get_db()
        self.repository = ItemMovementRepository(self.db)

    def choices(self):
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.items(), self.repository.warehouses()

    def report(self, date_from: dt.date, date_to: dt.date, *, item_id, warehouse_id=None,
               stock_kind=None, real_only=False, page=1, page_size=100):
        PermissionService.require(f"{self.PERM}.view")
        if not item_id:
            raise BusinessError("اختار صنف لعرض حركته.")
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        if page_size is not None and page_size < 1:
            raise BusinessError("عدد الحركات في الصفحة لازم يكون موجب.")
        start, end = sorted((date_from, date_to))
        scope = dict(start=start, end=end, item=item_id, wh=warehouse_id, kind=stock_kind, real=real_only)
        result = self.repository.card(scope, page, page_size)
        if result is None:
            raise BusinessError("الصنف مش موجود أو مش صنف مخزني.")
        for line in result["rows"]:
            qty = line["qty"]
            key = movement_key(line["source_type"], qty > 0)
            line.update(before=line["balance"] - qty, activity=LABELS[key], kind=KINDS[line["stock_kind"]],
                        received=max(qty, ZERO), issued=max(-qty, ZERO), other_kind=KINDS.get(line["other_kind"]))
        return result
