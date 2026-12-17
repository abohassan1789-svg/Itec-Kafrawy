"""حركة كل الأصناف أو صنف واحد بالوحدة الأساسية ورصيد كل سطر."""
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

    def report(self, date_from: dt.date, date_to: dt.date, *, item_id=None, warehouse_id=None,
               stock_kind=None, real_only=False, page=1, page_size=100):
        PermissionService.require(f"{self.PERM}.view")
        item_id = item_id or None
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        if page_size is not None and page_size < 1:
            raise BusinessError("عدد الحركات في الصفحة لازم يكون موجب.")
        start, end = sorted((date_from, date_to))
        scope = dict(start=start, end=end, item=item_id, wh=warehouse_id, kind=stock_kind, real=real_only)
        result = self.repository.card(scope, page, page_size)
        if result is None:
            raise BusinessError("الصنف مش موجود أو مش صنف مخزني.")
        items = {i["item_id"]: i for i in result.pop("items")}
        if item_id is not None:
            result.update(items[item_id])
        else:
            result["code"] = "كل الأصناف"
        totals = {}
        for item in items.values():
            group = totals.setdefault(item["unit_id"], dict(unit=item["unit"]))
            for key in ("opening", "received", "issued", "ending"):
                group[key] = group.get(key, ZERO) + item[key]
        result["totals"] = list(totals.values())
        for line in result["rows"]:
            item = items[line["item_id"]]
            line.update(item_totals=item, name=item["name"], unit=item["unit"], idle=line["id"] is None,
                        item=f"{item['code']} · {item['name']} ({item['unit']})")
            line["balance"] = item["opening"] + (line.pop("net") or ZERO)
            if line["idle"]:
                line.update(activity="بدون حركة", source_no="—", before=item["opening"],
                            received=ZERO, issued=ZERO, qty=ZERO)
                continue
            qty = line["qty"]
            key = movement_key(line["source_type"], qty > 0)
            line.update(before=line["balance"] - qty, activity=LABELS[key], kind=KINDS[line["stock_kind"]],
                        received=max(qty, ZERO), issued=max(-qty, ZERO), other_kind=KINDS.get(line["other_kind"]))
        # آخر رصيد جاري لكل صنف لازم يساوي آخر المدة، وأول المدة + الوارد − المنصرف = آخر المدة.
        result["balanced"] = all(i["opening"] + i["received"] - i["issued"] == i["ending"] for i in items.values()) \
            and all(line["balance"] == line["item_totals"]["ending"] for line in result["rows"]
                    if line["idle"] or line["seq"] == line["item_totals"]["count"])
        return result
