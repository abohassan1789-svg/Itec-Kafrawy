"""الجرد الدفتري لمخزن في تاريخ، فاتورة وبيان منفصلين."""
import datetime as dt
from decimal import Decimal, ROUND_HALF_UP

from app.database.db import Database, get_db
from app.repositories.warehouse_balances_repository import WarehouseBalancesRepository
from app.security.session import SESSION
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.stock_ledger_service import price_count
from app.services.warehouse_report_service import KINDS, ZERO

CENT = Decimal("0.01")
QUANTITIES = ("invoice", "statement", "opening", "received", "issued", "ending")


def layer_value(layer):
    """قيمة رصيد سعر تكلفة واحد = الكمية × السعر لأقرب قرش (لأرصدة المخزن وتقييم المخزون)."""
    if layer["cost"] is None:                      # حركات المتوسط القديمة قبل إعادة النقل
        raise BusinessError("توجد حركات مخزون قديمة بلا سعر تكلفة، ويلزم إعادة نقل البيانات قبل عرض قيمة المخزون.")
    return (layer["qty"] * layer["cost"]).quantize(CENT, rounding=ROUND_HALF_UP)


class WarehouseBalancesService:
    PERM = "rep.warehouse_balances"
    SHOW_COST = "sales.sales_invoices.show_cost"

    def __init__(self, db: Database | None = None):
        self.db = db or get_db()
        self.repository = WarehouseBalancesRepository(self.db)

    def choices(self):
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.items(), self.repository.warehouses()

    @classmethod
    def can_show_cost(cls):
        return SESSION.can(cls.SHOW_COST)

    def report(self, date_to: dt.date, *, warehouse_id, item_id=None, unit_id=None, stock_kind=None):
        PermissionService.require(f"{self.PERM}.view")
        if not warehouse_id:
            raise BusinessError("اختار مخزن لعرض الأرصدة.")
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        scope = dict(start=date_to.replace(month=1, day=1), end=date_to, wh=warehouse_id,
                     item=item_id or None, unit=unit_id, kind=stock_kind, real=False)
        data = self.repository.balances(scope, self.can_show_cost())
        if data is None:
            raise BusinessError("المخزن مش موجود. حدّث القائمة واختار مخزن تاني.")
        warehouse, rows, costs = data
        kinds = (stock_kind,) if stock_kind else tuple(KINDS)
        keys = list(QUANTITIES)
        if costs is not None:
            keys.extend(f"{kind}_value" for kind in kinds)
            keys.append("value")
        totals = {}
        for row in rows:
            row["ending"] = row["invoice"] + row["statement"]
            if costs is not None:
                row["value"] = ZERO
                for kind in kinds:
                    layers = [dict(c, value=layer_value(c)) for c in costs.get((row["id"], kind), ())]
                    row[f"{kind}_costs"] = layers
                    # خانة السعر: السعر نفسه لو واحد، و«3 أسعار» لو أكتر، وفاضية من غير رصيد.
                    row[f"{kind}_cost"] = (price_count(len(layers)) if len(layers) > 1 else
                                           layers[0]["cost"] if layers else None)
                    row[f"{kind}_value"] = sum((c["value"] for c in layers), ZERO)
                    row["value"] += row[f"{kind}_value"]
            uid = row["unit_id"]
            if uid not in totals:
                totals[uid] = dict.fromkeys(keys, ZERO)
                totals[uid].update(name="الإجمالي", unit=row["unit"], total=True)
            for key in keys:
                totals[uid][key] += row[key]
        balanced = all(r["opening"] + r["received"] - r["issued"] == r["ending"] for r in rows)
        return dict(scope=scope, warehouse=warehouse, rows=rows, totals=list(totals.values()),
                    kinds=kinds, show_cost=costs is not None, balanced=balanced)
