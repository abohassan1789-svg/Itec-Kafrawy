"""حركة التحويلات بين المخازن بالوحدات الأساسية."""
from app.database.db import get_db
from app.repositories.stock_transfer_report_repository import StockTransferReportRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.stock_transfer_service import route_type
from app.services.warehouse_report_service import KINDS

ROUTES = {"wh": "بين مخزنين حقيقيين", "kind": "تغيير النوع بنفس المخزن", "virtual": "من أو إلى الوهمي"}


def label_sides(row):
    for key in ("from_kind", "to_kind"):
        row[key] = KINDS[row[key]]


def totals(lines):
    return [dict(total=True, item="الإجمالي", unit=r["unit"], base_qty=r["base_qty"]) for r in lines]


class StockTransferReportService:
    PERM = "rep.stock_transfer_report"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = StockTransferReportRepository(self.db)

    def choices(self):
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.items(), self.repository.warehouses()

    def report(self, date_from, date_to, *, source=None, target=None, item_id=None, route=None,
               page=1, page_size=100):
        PermissionService.require(f"{self.PERM}.view")
        if route is not None and route not in ROUTES:
            raise BusinessError("نوع التحويل غير معروف.")
        if date_from > date_to:
            raise BusinessError("تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.")
        scope = dict(date_from=date_from, date_to=date_to, source=source, target=target, item_id=item_id, route=route)
        summary, rows, page, pages = self.repository.report(scope, page, page_size)
        for row in rows:
            label_sides(row)
            row["item"] = f"{row['code']} — {row['name']}"
        counts = summary[0]
        return dict(scope=scope, rows=rows, totals=totals(summary[1:]), page=page, pages=pages,
                    count=counts["count"], documents=counts["documents"], items=counts["items"],
                    routes={key: counts[key] for key in ROUTES})

    def document(self, transfer_id):
        PermissionService.require(f"{self.PERM}.view")
        doc = self.repository.document(transfer_id)
        if not doc:
            raise BusinessError("التحويل مش موجود أو اتلغى ترحيله. حدّث التقرير.")
        label_sides(doc)
        doc["route"] = ROUTES[route_type(doc["from_warehouse_id"], doc["to_warehouse_id"],
                                         doc["from_virtual"], doc["to_virtual"])]
        units = {}
        for line in doc["lines"]:
            line["item"] = f"{line['item_code']} — {line['item_name']}"
            line["unit"] = line["base_unit_name"]
            group = units.setdefault(line["base_unit_id"], dict(unit=line["unit"], base_qty=0))
            group["base_qty"] += line["base_qty"]
        doc["totals"] = totals(units.values())
        return doc
