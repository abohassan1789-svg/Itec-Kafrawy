"""الترتيب لكل وحدة مستقلة. النسب من إجمالي الوحدة قبل تحديد أعلى الأصناف."""
from app.database.db import get_db
from app.repositories.top_issued_items_repository import TopIssuedItemsRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.warehouse_report_service import KINDS, PAGE_SIZE, ZERO

SOURCES = {"sales_invoice": "بيع", "fake_dispatch": "صرف وهمي"}
AMOUNTS = ("sale", "issue", "quantity")


class TopIssuedItemsService:
    PERM = "rep.top_issued_items"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = TopIssuedItemsRepository(self.db)

    def choices(self):
        PermissionService.require(self.PERM + ".view")
        return self.repository.items(), self.repository.warehouses()

    def report(self, date_from, date_to, *, warehouse_id=None, item_id=None, stock_kind=None,
               source=None, unit_id=None, limit=10):
        PermissionService.require(self.PERM + ".view")
        if date_from > date_to:
            raise BusinessError("تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.")
        if stock_kind is not None and stock_kind not in KINDS:
            raise BusinessError("نوع المخزون غير معروف.")
        if source is not None and source not in SOURCES:
            raise BusinessError("اختار بيع أو صرف وهمي أو الكل.")
        if limit not in (5, 10, None):
            raise BusinessError("اختار أعلى ٥ أو ١٠ أو كل الأصناف.")
        scope = dict(date_from=date_from, date_to=date_to, warehouse_id=warehouse_id, item_id=item_id,
                     stock_kind=stock_kind, source=source, unit_id=unit_id, limit=limit)
        rows = self.repository.ranking(scope)
        groups = {}
        for row in rows:
            uid = row["unit_id"]
            if uid not in groups:
                groups[uid] = dict(unit_id=uid, unit=row["unit"], count=row["unit_count"], rows=[],
                                   **{key: row["unit_" + key] for key in AMOUNTS})
            group = groups[uid]
            row["item"] = f"{row['code']} — {row['name']}"
            row["share"] = row["quantity"] / group["quantity"]
            group["rows"].append(row)
        for group in groups.values():
            shown = {k: sum((r[k] for r in group["rows"]), ZERO) for k in AMOUNTS}
            shown.update(total=True, item="إجمالي المعروض", unit=group["unit"],
                         share=shown["quantity"] / group["quantity"])
            group["shown"] = shown
        return dict(scope=scope, rows=rows, groups=list(groups.values()),
                    count=sum(g["count"] for g in groups.values()))

    def details(self, result, item_id, page=1, page_size=PAGE_SIZE):
        PermissionService.require(self.PERM + ".view")
        if not any(r["item_id"] == item_id for r in result["rows"]):
            raise BusinessError("اختار صنف من النتائج.")
        scope = dict(result["scope"], item_id=item_id)
        page = max(1, page)
        rows = self.repository.details(scope, page_size, (page-1) * page_size)
        if not rows:
            raise BusinessError("حركات الصنف اتغيّرت. حدّث التقرير.")
        for row in rows:
            row.update(kind=KINDS[row["stock_kind"]], activity=SOURCES[row["source_type"]])
        count = rows[0]["line_count"]
        return dict(rows=rows, count=count, page=page, pages=(count+page_size-1)//page_size, total=rows[0]["total"])
