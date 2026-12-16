"""ضريبة الشهر بالجنيه حسب القيد المرحّل. التصنيف والوعاء من سطور المستند بعد الخصم."""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from app.database.db import get_db
from app.repositories.vat_return_repository import VatReturnRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService

ZERO = Decimal("0.00")
SCOPES = {"all": "كل المستندات", "trade": "الفواتير والمرتجعات فقط"}
SIDES = {"output": "المخرجات", "input": "المدخلات"}
SOURCES = {
    "output": {"sales_invoice": "فواتير البيع", "fake_dispatch": "الصرف الوهمي",
               "asset_disposal": "بيع أصول", "sales_return": "مرتجعات البيع"},
    "input": {"purchase_invoice": "فواتير الشراء", "expense": "مصروفات",
              "fixed_asset": "شراء أصول", "purchase_return": "مرتجعات الشراء"},
}
RETURNS = {"sales_return", "purchase_return"}
TRADE = {"sales_invoice", "purchase_invoice", *RETURNS}
MONEY = ("taxable", "zero", "exempt", "base", "vat")


def _summary(item, records, level="source"):
    amounts = {key: sum((r[key] for r in records), ZERO) for key in MONEY}
    return dict(item=item, count=len(records), records=records, level=level, total=level == "net", **amounts)


def _panel(side, docs, scope):
    rows = []
    items = [d for d in docs if d["side"] == side]
    for kind, title in SOURCES[side].items():
        if scope == "trade" and kind not in TRADE:
            continue
        if kind in RETURNS and scope == "all":
            regular = [d for d in items if d["source_type"] not in RETURNS]
            rows.append(_summary("قبل المرتجعات", regular, "subtotal"))
        rows.append(_summary(title, [d for d in items if d["source_type"] == kind]))
    rows.append(_summary("صافي " + SIDES[side], items, "net"))
    return rows


def _classify(row, scope):
    kind = row["source_type"]
    side = next((s for s in SIDES if kind in SOURCES[s]), None)
    row["source"] = SOURCES[side][kind] if side else "قيد يدوي" if kind == "manual" else kind
    row["effect"] = row["credit"] - row["debit"]
    row["side"] = side
    row["included"] = bool(side and row["codes"] and (scope == "all" or kind in TRADE))
    sign = -1 if kind in RETURNS else 1
    for key in ("uncoded", "expected", "taxable", "zero", "exempt"):
        row[key] = sign * row[key] if row[key] else ZERO
    row["base"] = row["taxable"] + row["zero"] + row["exempt"]
    row["vat"] = -row["effect"] if side == "input" else row["effect"]
    notes = []
    if row["included"]:
        if row["vat"] != row["expected"]:
            notes.append("ضريبة القيد مختلفة عن المستند، راجع ربط الحساب")
    elif row["accounts"]:
        if kind == "manual":
            notes.append("قيد يدوي خارج الصافي")
        elif scope == "trade" and side and kind not in TRADE:
            notes.append("خارج نطاق الفواتير والمرتجعات")
        else:
            notes.append("حركة ضريبية بدون مستند مطابق")
    if row["uncoded"]:
        notes.append("وعاء بدون كود خارج الحساب")
    row["note"] = " • ".join(notes)


class VatReturnService:
    PERM = "rep.vat_return"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = VatReturnRepository(self.db)

    @classmethod
    def require_access(cls, *, export=False):
        PermissionService.require(cls.PERM + ".view")
        if export:
            PermissionService.require(cls.PERM + ".export")

    def report(self, month, scope="all"):
        self.require_access()
        if not isinstance(month, date) or scope not in SCOPES:
            raise BusinessError("اختار شهر ومصادر صحيحة للإقرار.")
        first = date(month.year, month.month, 1)
        last = first.replace(day=monthrange(first.year, first.month)[1])
        records = self.repository.month(first, last)
        for row in records:
            _classify(row, scope)
        docs = [r for r in records if r["included"]]
        review = [r for r in records if r["note"]]
        panels = {s: _panel(s, docs, scope) for s in SIDES}
        output, inputs = (panels[s][-1]["vat"] for s in ("output", "input"))
        net = output - inputs
        ledger = sum((r["effect"] for r in records), ZERO)
        mismatches = sum(d["expected"] != d["vat"] for d in docs)
        state = "مستحق" if net > 0 else "فائض مدخلات" if net < 0 else "متعادل" if docs else "بدون حركة"
        if mismatches:
            state = "راجع ربط الضريبة"
        rates = sorted({rate for r in docs for rate in r["rates"] or ()})
        return dict(month=first, scope=scope, count=len(docs), docs=docs, panels=panels, output=output,
                    input=inputs, net=net, state=state, ledger=ledger, gap=ledger-net, review=review,
                    mismatches=mismatches, rates=rates, movements=records)
