"""أعمار الفواتير المفتوحة. المستحق الفعلي دايمًا حسب الاستحقاق حتى مع التجميع من الإصدار."""
from datetime import date
from decimal import Decimal

from app.database.db import get_db
from app.repositories.debt_aging_repository import DebtAgingRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService

BANDS = {"future": "لم يستحق", "d30": "٠ إلى ٣٠", "d60": "٣١ إلى ٦٠", "d90": "٦١ إلى ٩٠",
         "older": "أكتر من ٩٠"}
PARTIES = {"customer": "العملاء", "supplier": "الموردين"}
BASES = {"due_date": "الاستحقاق", "invoice_date": "الفاتورة"}
ZERO = Decimal("0.00")


def age_band(days):
    if days < 0:
        return "future"
    if days <= 30:
        return "d30"
    if days <= 60:
        return "d60"
    return "d90" if days <= 90 else "older"


def summarize(invoices):
    totals = dict.fromkeys([*BANDS, "gross", "paid", "returned", "value", "not_due"], ZERO)
    for bill in invoices:
        for key in ("gross", "paid", "returned", "value"):
            totals[key] += bill[key]
        totals[bill["band"]] += bill["value"]
        if bill["not_due"]:
            totals["not_due"] += bill["value"]
    totals["due"] = totals["value"] - totals["not_due"]
    return dict(count=len(invoices), **totals)


class DebtAgingService:
    PERM = "rep.debt_aging"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = DebtAgingRepository(self.db)

    @classmethod
    def require_access(cls, *, export=False):
        PermissionService.require(cls.PERM + ".view")
        if export:
            PermissionService.require(cls.PERM + ".export")

    def choices(self):
        self.require_access()
        return self.repository.currencies()

    def report(self, as_of, currency, party="customer", basis="due_date", band=None, keyword=""):
        self.require_access()
        if not as_of or not currency or party not in PARTIES or basis not in BASES:
            raise BusinessError("اختار الطرف والعملة وتاريخ التقرير وأساس العمر.")
        if band is not None and (band not in BANDS or (band == "future" and basis == "invoice_date")):
            raise BusinessError("شريحة العمر غير متاحة.")
        query = keyword.strip().casefold()
        invoices = []
        for bill in self.repository.open_invoices(party, as_of, currency):
            if query and not any(query in str(bill[k]).casefold() for k in ("name", "code", "invoice_no")):
                continue
            age = (as_of - bill[basis]).days
            key = age_band(age)
            if band and key != band:
                continue
            for move in bill["movements"]:
                move["day"] = date.fromisoformat(move["day"])
                move["amount"] = Decimal(move["amount"])
                move["title"] = ("مرتجع آجل" if move["kind"] == "returned" else
                                 "سند قبض" if party == "customer" else "سند صرف")
            invoices.append(dict(bill, age=age, band=key, band_title=BANDS[key],
                                 not_due=bill["due_date"] > as_of,
                                 value=bill["gross"] - bill["returned"] - bill["paid"]))
        invoices.sort(key=lambda b: (-b["age"], b["id"]))
        groups = {}
        for bill in invoices:
            groups.setdefault(bill["party_id"], []).append(bill)
        rows = [dict(id=pid, item=bills[0]["name"], code=bills[0]["code"], invoices=bills,
                     **summarize(bills)) for pid, bills in groups.items()]
        rows.sort(key=lambda r: (-r["value"], r["item"], r["id"]))
        return dict(rows=rows, invoices=invoices, as_of=as_of, currency=currency, party=party,
                    basis=basis, band=band, keyword=keyword, **summarize(invoices))
