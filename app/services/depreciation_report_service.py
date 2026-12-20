"""تقرير الإهلاك · الأصول القائمة وحركة المستبعد خلال شهور كاملة."""
from datetime import date
from decimal import Decimal
from itertools import groupby
from operator import itemgetter

from app.database.db import get_db
from app.repositories.depreciation_report_repository import DepreciationReportRepository
from app.services.depreciation_service import method_label, month_end, month_name, month_start
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService

ZERO = Decimal("0.00")
AMOUNTS = ("end_cost", "before", "charge", "removed", "accum", "book")


def totals(rows):
    return {key: sum((row[key] for row in rows), ZERO) for key in AMOUNTS}


def _asset(lines, first):
    a = lines[0]
    cost, accum = a["cost"], a["before"]
    disposed = a["disposal_date"] is not None
    details = []
    for line in lines:
        if line["booked"] is None:
            continue
        accum += line["amount"]
        kind = "موقوف" if line["kind"] == "frozen" else "إهلاك شهري"
        if line["on_exit"]:
            kind = "إهلاك لحد الاستبعاد" if a["exit_kind"] == "scrap" else "إهلاك لحد البيع"
        details.append(dict(booked=line["booked"], doc_no=line["doc_no"], period=month_name(line["period"]),
                            activity=kind, amount=line["amount"], accum=accum, book=cost-accum))
    charge = accum - a["before"]
    if disposed:
        state = "مستبعد" if a["exit_kind"] == "scrap" else "مباع"
        # الخروج ممكن من غير قسط جديد، وبرضه لازم مستنده يبان في التفاصيل.
        details.append(dict(booked=a["disposal_date"], doc_no=a["exit_doc"], period="—",
                            activity="خروج الأصل", amount=None, accum=ZERO, book=ZERO))
    elif cost - accum == a["salvage_value"]:
        state = "مكتمل"
    elif lines[-1]["kind"] == "frozen":
        state = "موقوف"
    elif a["entry_date"] >= first and a["acquisition_kind"] != "opening":
        state = "جديد"
    else:
        state = ""
    return dict(id=a["id"], category_id=a["category_id"], category=a["category"],
                description=f"{a['code']}  —  {a['name_ar']}", state=state, method=method_label(a),
                exit_date=a["disposal_date"], doc=a["exit_doc"],
                cost=cost, salvage=a["salvage_value"], before=a["before"], charge=charge,
                removed=accum if disposed else ZERO, end_cost=ZERO if disposed else cost,
                accum=ZERO if disposed else accum, book=ZERO if disposed else cost-accum, details=details)


class DepreciationReportService:
    PERM = "rep.depreciation_report"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = DepreciationReportRepository(self.db)

    def choices(self):
        PermissionService.require(self.PERM + ".view")
        latest = self.repository.latest_month()
        return self.repository.categories(), month_start(latest) if latest else None

    def report(self, date_from: date, date_to: date, *, category_id=None, keyword=""):
        PermissionService.require(self.PERM + ".view")
        first, last = month_start(date_from), month_end(date_to)
        if first > last:
            raise BusinessError("شهر البداية لازم يكون قبل شهر النهاية أو نفس الشهر.")
        raw = self.repository.rows(first, last, category_id, keyword.strip())
        rows = [_asset(list(lines), first) for _, lines in groupby(raw, itemgetter("id"))]
        groups = []
        for category, items in groupby(rows, itemgetter("category_id")):
            assets = list(items)
            groups.append(dict(category_id=category, description=assets[0]["category"],
                               rows=assets, **totals(assets)))
        return dict(first=first, last=last, groups=groups, rows=rows, totals=totals(rows))


def disposal_summary(result):
    """الأصل الخارج يُحسب مرة واحدة حتى لو اتسجلت له أقساط متعددة مع مستند الخروج."""
    exits, active = [], []
    for group in result["groups"]:
        kept = []
        for row in group["rows"]:
            if row["exit_date"] is not None:
                exits.append(row)
            else:
                kept.append(row)
        if kept:
            active.append(dict(description=group["description"], count=len(kept), **totals(kept)))
    exits.sort(key=lambda r: (r["exit_date"], r["doc"], r["id"]))
    cost = sum((r["cost"] for r in exits), ZERO)
    return dict(exits=exits, out=dict(totals(exits), cost=cost),
                cost=result["totals"]["end_cost"] + cost, active=active,
                kept=dict(totals(active), count=sum(g["count"] for g in active)))
