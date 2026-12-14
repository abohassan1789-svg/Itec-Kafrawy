"""توزيع الرصيد في تاريخ، بالوحدة الأساسية لكل صنف."""
import datetime as dt

from app.database.db import Database, get_db
from app.repositories.item_warehouse_balances_repository import ItemWarehouseBalancesRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.warehouse_report_service import KINDS, ZERO


class ItemWarehouseBalancesService:
    PERM = "rep.item_warehouse_balances"

    def __init__(self, db: Database | None = None):
        self.db = db or get_db()
        self.repository = ItemWarehouseBalancesRepository(self.db)

    def choices(self):
        PermissionService.require(f"{self.PERM}.view")
        items = self.repository.items()
        units = {r["unit_id"]: r["unit"] for r in items}
        return items, sorted(units.items(), key=lambda pair: pair[1])

    def report(self, date_to: dt.date, *, item_id=None, stock_kind=None, unit_id=None):
        PermissionService.require(f"{self.PERM}.view")
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        scope = dict(end=date_to, item=item_id or None, kind=stock_kind, unit=unit_id, wh=None, real=False)
        warehouses, lines = self.repository.balances(scope)
        warehouses.sort(key=lambda w: w["is_virtual"])
        grouped = {}
        for line in lines:
            if line["id"] not in grouped:
                row = {k: line[k] for k in ("id", "code", "name", "unit_id", "unit")}
                row.update(parts={}, real=ZERO, virtual=ZERO, invoice=ZERO, statement=ZERO)
                grouped[row["id"]] = row
            row = grouped[line["id"]]
            wid = line["warehouse_id"]
            if wid is None:
                row["ending"] = line["ending"] or ZERO
            else:
                invoice, statement = line["invoice"] or ZERO, line["statement"] or ZERO
                row["parts"][wid] = dict(invoice=invoice, statement=statement, ending=invoice + statement)

        totals = {}
        balanced = True
        for row in grouped.values():
            uid = row["unit_id"]
            if uid not in totals:
                totals[uid] = dict(name="الإجمالي", unit=row["unit"], total=True,
                                   real=ZERO, virtual=ZERO, ending=ZERO, parts={})
            total = totals[uid]
            largest = ZERO
            row.update(largest=None, percent=None, negative=False)
            for w in warehouses:
                wid = w["id"]
                part = row["parts"].get(wid)
                if not part:
                    continue
                amount = part["ending"]
                row["virtual" if w["is_virtual"] else "real"] += amount
                for key in KINDS:
                    row[key] += part[key]
                subtotal = total["parts"].setdefault(wid, dict(ending=ZERO))
                subtotal["ending"] += amount
                if amount < 0:
                    row["negative"] = True
                if amount > largest:
                    largest = amount
                    row["largest"] = w["name"]
            if row["real"] + row["virtual"] != row["ending"]:
                balanced = False
            # نسبة من صافي فيه عجز ممكن تتعدى ١٠٠٪ أو تقلب الإشارة.
            if row["ending"] > 0 and not row["negative"]:
                row["percent"] = largest * 100 / row["ending"]
            for key in ("real", "virtual", "ending"):
                total[key] += row[key]
        return dict(scope=scope, warehouses=warehouses, rows=list(grouped.values()),
                    totals=list(totals.values()), balanced=balanced)

    def details(self, result, row):
        PermissionService.require(f"{self.PERM}.view")
        details = []
        for w in result["warehouses"]:
            part = row["parts"].get(w["id"], dict(invoice=ZERO, statement=ZERO, ending=ZERO))
            details.append(dict(name=w["name"], **part))
        details.append(dict(name="الإجمالي", total=True, invoice=row["invoice"],
                            statement=row["statement"], ending=row["ending"]))
        return details
