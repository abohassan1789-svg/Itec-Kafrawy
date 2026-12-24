"""تقييم المخازن الحقيقية حتى نهاية اليوم = مجموع (كمية كل سعر تكلفة × السعر)."""
from decimal import Decimal

from app.database.db import get_db
from app.repositories.stock_valuation_repository import StockValuationRepository, company_scope
from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.permission_service import PermissionService
from app.services.warehouse_balances_service import WarehouseBalancesService, layer_value
from app.services.warehouse_report_service import KINDS, ZERO

# الأستاذ بيقرّب كل حركة والتقييم بيقرّب رصيد كل سعر، فالفرق الأقل من جنيه تقريب مش غلط (قرار المستخدم 2026-12-24).
ROUNDING_LIMIT = Decimal(1)
ROUNDING_LABEL = "فرق تقريب"
MATCH_STATES = {"ok": "متطابق", "rounding": ROUNDING_LABEL, "gap": "فيه فرق"}


def gap_state(gap):
    """حالة الفرق بين تقييم المخزون وحسابه: ``ok`` · ``rounding`` · ``gap``."""
    return "gap" if abs(gap) >= ROUNDING_LIMIT else "rounding" if gap else "ok"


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

    def report(self, date_to, *, warehouse_id=None, item_id=None, stock_kind=None, unit_id=None,
               negative_only=False):
        self.require_access()
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        scope = dict(date_to=date_to, warehouse_id=warehouse_id, item_id=item_id, stock_kind=stock_kind,
                     unit_id=unit_id, negative_only=negative_only)
        full = scope == company_scope(date_to)
        data = self.repository.valuation(scope, full)
        if data is None:
            raise BusinessError("اختار مخزن حقيقي للتقييم.")
        return self.calculate(scope, data)

    @staticmethod
    def calculate(scope, data):
        rows, accounts = data
        groups = {}
        totals = dict.fromkeys(KINDS, ZERO)
        for r in rows:
            kind = r["stock_kind"]
            value = layer_value(r)
            r.update(item=f"{r['code']} — {r['name']}", kind=KINDS[kind], value=value)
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
