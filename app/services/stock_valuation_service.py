"""تقييم المخازن الحقيقية حسب متوسط الصنف والنوع حتى نهاية اليوم."""
from decimal import ROUND_HALF_UP

from app.database.db import get_db
from app.repositories.stock_valuation_repository import StockValuationRepository
from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.permission_service import PermissionService
from app.services.warehouse_balances_service import CENT, WarehouseBalancesService
from app.services.warehouse_report_service import KINDS, ZERO


class StockValuationService:
    PERM = "rep.stock_valuation"
    SHOW_COST = WarehouseBalancesService.SHOW_COST

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = StockValuationRepository(self.db)

    @classmethod
    def require_access(cls, *, export=False):
        PermissionService.require(cls.PERM + ".view")
        if not SESSION.can(cls.SHOW_COST):
            raise PermissionDenied("تقييم المخزون محتاج صلاحية «إظهار التكلفة والربح».")
        if export:
            PermissionService.require(cls.PERM + ".export")

    def choices(self):
        self.require_access()
        return self.repository.items(), [w for w in self.repository.warehouses() if not w["is_virtual"]]

    def report(self, date_to, *, warehouse_id=None, item_id=None, stock_kind=None, unit_id=None):
        self.require_access()
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        scope = dict(date_to=date_to, warehouse_id=warehouse_id, item_id=item_id, stock_kind=stock_kind,
                     unit_id=unit_id)
        full = all(v is None for v in (warehouse_id, item_id, stock_kind, unit_id))
        data = self.repository.valuation(scope, full)
        if data is None:
            raise BusinessError("اختار مخزن حقيقي للتقييم.")
        return self.calculate(scope, data)

    @staticmethod
    def calculate(scope, data):
        rows, costs, accounts = data
        groups = {}
        totals = dict.fromkeys(KINDS, ZERO)
        for r in rows:
            kind = r["stock_kind"]
            cost = costs[r["item_id"], kind]
            value = (r["qty"] * cost).quantize(CENT, rounding=ROUND_HALF_UP)
            r.update(item=f"{r['code']} — {r['name']}", kind=KINDS[kind], cost=cost, value=value)
            wh = r["warehouse_id"]
            if wh not in groups:
                groups[wh] = dict(warehouse_id=wh, warehouse=r["warehouse"], invoice=ZERO, statement=ZERO, value=ZERO)
            groups[wh][kind] += value
            groups[wh]["value"] += value
            totals[kind] += value
        total = sum(totals.values(), ZERO)
        return dict(scope=scope, rows=rows, count=len({r["item_id"] for r in rows}), **totals, value=total,
                    warehouses=list(groups.values()), accounts=accounts,
                    gap=total - accounts if accounts is not None else None)
