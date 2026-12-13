"""تقرير المخزن · إجمالي كل نوع حركة من دفتر المخزون."""
import datetime as dt
from decimal import Decimal

from app.database.db import Database, get_db
from app.repositories.warehouse_report_repository import WarehouseReportRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService

ZERO = Decimal(0)
PAGE_SIZE = 100
KINDS = {"invoice": "فاتورة", "statement": "بيان"}
INCOMING = {"purchase_invoice": "مشتريات", "sales_return": "مرتجع مبيعات",
            "transfer_in": "تحويل وارد", "count_in": "إضافة جرد", "opening_stock": "افتتاحي داخل الفترة"}
OUTGOING = {"sales_invoice": "مبيعات", "purchase_return": "مرتجع مشتريات", "fake_dispatch": "صرف وهمي",
            "transfer_out": "تحويل صادر", "count_out": "خصم جرد"}
LABELS = {**INCOMING, **OUTGOING}
QUANTITIES = ("opening", *LABELS, "received", "issued", "ending")


def movement_key(source, incoming):
    if source in ("transfer", "stock_adjustment"):
        return ("transfer" if source == "transfer" else "count") + ("_in" if incoming else "_out")
    if source not in (INCOMING if incoming else OUTGOING):
        raise BusinessError(f"نوع أو اتجاه حركة مخزن غير معروف ({source}).")
    return source


class WarehouseReportService:
    PERM = "rep.warehouse_report"

    def __init__(self, db: Database | None = None):
        self.db = db or get_db()
        self.repository = WarehouseReportRepository(self.db)

    def choices(self):
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.items(), self.repository.warehouses()

    def report(self, date_from: dt.date, date_to: dt.date, *, warehouse_id=None, item_id=None,
               stock_kind=None, real_only=False):
        PermissionService.require(f"{self.PERM}.view")
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        start, end = sorted((date_from, date_to))
        scope = dict(start=start, end=end, wh=warehouse_id, item=item_id, kind=stock_kind, real=real_only)
        grouped = {}
        for line in self.repository.totals(scope):
            aid = line["id"]
            if aid not in grouped:
                grouped[aid] = {k: line[k] for k in ("id", "code", "name", "unit_id", "unit")}
                grouped[aid].update(dict.fromkeys(QUANTITIES, ZERO))
            row = grouped[aid]
            row["ending"] += line["qty"]
            if line["prior"]:
                row["opening"] += line["qty"]
            else:
                key = movement_key(line["source_type"], line["incoming"])
                row[key] += abs(line["qty"])

        totals, rows = {}, []
        for row in grouped.values():
            row["received"] = sum((row[k] for k in INCOMING), ZERO)
            row["issued"] = sum((row[k] for k in OUTGOING), ZERO)
            if not (row["opening"] or row["received"] or row["issued"] or row["id"] == item_id):
                continue
            rows.append(row)
            uid = row["unit_id"]
            if uid not in totals:
                totals[uid] = dict.fromkeys(QUANTITIES, ZERO)
                totals[uid].update(name="الإجمالي", unit=row["unit"], total=True)
            for key in QUANTITIES:
                totals[uid][key] += row[key]
        balanced = all(r["opening"] + r["received"] - r["issued"] == r["ending"] for r in rows)
        return dict(scope=scope, rows=rows, totals=list(totals.values()), balanced=balanced)

    def details(self, result, item_id, page=1):
        PermissionService.require(f"{self.PERM}.view")
        scope = dict(result["scope"], item=item_id)
        lines = self.repository.lines(scope, PAGE_SIZE + 1, (max(page, 1) - 1) * PAGE_SIZE)
        for line in lines:
            qty = line["qty"]
            key = movement_key(line["source_type"], qty > 0)
            line.update(activity=LABELS[key], kind=KINDS[line["stock_kind"]],
                        received=max(qty, ZERO), issued=max(-qty, ZERO))
        return lines[:PAGE_SIZE], len(lines) > PAGE_SIZE
