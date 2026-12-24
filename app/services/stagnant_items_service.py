"""مدة الركود من آخر بيع أو صرف وهمي، وبحد أقصى عمر الرصيد الموجب الحالي."""
from app.database.db import get_db
from app.repositories.stagnant_items_repository import StagnantItemsRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.warehouse_balances_service import WarehouseBalancesService, layer_value
from app.services.warehouse_report_service import KINDS, LABELS, PAGE_SIZE, ZERO, movement_key

STATES = {"issued": "سبق صرفه", "never": "لم يُصرف"}


class StagnantItemsService:
    PERM = "rep.stagnant_items"
    SHOW_COST = WarehouseBalancesService.SHOW_COST

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = StagnantItemsRepository(self.db)

    @staticmethod
    def can_show_cost():
        return WarehouseBalancesService.can_show_cost()

    def choices(self):
        PermissionService.require(self.PERM + ".view")
        return self.repository.items(), self.repository.warehouses()

    def report(self, date_to, *, days=90, warehouse_id=None, item_id=None, stock_kind=None, state=None,
               unit_id=None, limit=10):
        PermissionService.require(self.PERM + ".view")
        if type(days) is not int or not 1 <= days <= 36500:
            raise BusinessError("اختار عدد أيام صحيح من ١ لحد ٣٦٥٠٠.")
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        if state is not None and state not in STATES:
            raise BusinessError("حالة الصرف غير معروفة.")
        if limit not in (5, 10, None):
            raise BusinessError("اختار أعلى ٥ أو ١٠ أو كل الأصناف.")
        scope = dict(date_to=date_to, days=days, warehouse_id=warehouse_id, item_id=item_id,
                     stock_kind=stock_kind, state=state, unit_id=unit_id, limit=limit)
        data = self.repository.balances(scope, self.can_show_cost())
        if data is None:
            raise BusinessError("المخزن مش موجود. حدّث القائمة.")
        parts, show_cost = data
        # تقريب كل جزء على حدة زي تقييم المخزون لكل مخزن ونوع وسعر، والأسعار نفسها على كل المخازن لنافذة الصنف.
        items = {}
        for part in parts:
            it = part["item_id"]
            if it not in items:
                row = {k: part[k] for k in ("item_id", "name", "code", "unit_id", "unit", "quantity",
                                             "last_issue", "started", "since")}
                row.update(item=f"{row['code']} — {row['name']}", days=(date_to-row["since"]).days)
                if show_cost:
                    row.update(value=ZERO, prices={})
                items[it] = row
            if show_cost:
                value = layer_value(part)
                items[it]["value"] += value
                price = items[it]["prices"].setdefault((part["stock_kind"], part["cost"]), dict(
                    kind=KINDS[part["stock_kind"]], cost=part["cost"], qty=ZERO, value=ZERO))
                price["qty"] += part["qty"]
                price["value"] += value
        if show_cost:
            for row in items.values():
                row["prices"] = [p for _, p in sorted(row["prices"].items()) if p["qty"] or p["value"]]

        groups = {}
        for row in items.values():
            uid = row["unit_id"]
            if uid not in groups:
                groups[uid] = dict(unit=row["unit"], unit_id=uid, count=0, never=0, quantity=ZERO, rows=[])
            g = groups[uid]
            g["count"] += 1
            g["never"] += row["last_issue"] is None
            g["quantity"] += row["quantity"]
            if show_cost:
                g["value"] = g.get("value", ZERO) + row["value"]
            if not limit or g["count"] <= limit:
                row["rank"] = g["count"]
                g["rows"].append(row)
        for g in groups.values():
            for row in g["rows"]:
                row["share"] = row["quantity"] / g["quantity"]
            shown = dict(total=True, item="إجمالي المعروض", unit=g["unit"],
                         quantity=sum(r["quantity"] for r in g["rows"]))
            shown["share"] = shown["quantity"] / g["quantity"]
            if show_cost:
                shown["value"] = sum(r["value"] for r in g["rows"])
            g["shown"] = shown
        result = dict(scope=scope, show_cost=show_cost, count=len(items),
                      never=sum(g["never"] for g in groups.values()),
                      groups=list(groups.values()), rows=[r for g in groups.values() for r in g["rows"]])
        if show_cost:
            result["value"] = sum((g["value"] for g in groups.values()), ZERO)
        return result

    def details(self, result, item_id, page=1, page_size=PAGE_SIZE):
        PermissionService.require(self.PERM + ".view")
        item = next((r for r in result["rows"] if r["item_id"] == item_id), None)
        if item is None:
            raise BusinessError("اختار صنف من النتائج.")
        scope = dict(result["scope"], item_id=item_id)
        page = max(1, page)
        rows = self.repository.details(scope, page_size, (page-1)*page_size)
        if not rows or (rows[0]["balance"], rows[0]["last_issue"], rows[0]["started"]) != (
                item["quantity"], item["last_issue"], item["started"]):
            raise BusinessError("حركات الصنف اتغيّرت. حدّث التقرير.")
        for r in rows:
            r.update(kind=KINDS[r["stock_kind"]], activity=LABELS[movement_key(r["source_type"], r["qty"]>0)],
                     received=max(r["qty"], ZERO), issued=max(-r["qty"], ZERO))
        return dict(page=page, pages=(rows[0]["line_count"]+page_size-1)//page_size, rows=rows,
                    balance=rows[0]["balance"])
