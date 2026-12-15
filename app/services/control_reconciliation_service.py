"""مطابقة اكتمال الربط للأطراف والخزائن، ومقارنة التقييم بالأستاذ للمخزون."""
from collections import defaultdict
from decimal import Decimal

from app.database.db import get_db
from app.repositories.control_reconciliation_repository import ControlReconciliationRepository
from app.security.session import SESSION
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.stock_valuation_service import StockValuationService

ZERO = Decimal("0.00")
GROUPS = {"customers": "العملاء", "suppliers": "الموردين", "inventory": "المخزون", "cash": "الخزائن"}
STATES = {"ok": "مطابق", "gap": "فرق مالي", "review": "تنبيه ربط"}


def _result(kind, title, lines, detail, balances, movements, note, missing=0):
    ledger = sum((l["amount"] for l in lines), ZERO)
    gap = detail - ledger
    state = "gap" if gap else "review" if missing else "ok"
    return dict(item=title, kind=kind, group=GROUPS[kind], side="دائن" if kind == "suppliers" else "مدين",
                detail=detail, ledger=ledger, gap=gap, state=state, status=STATES[state], note=note,
                lines=lines, balances=balances, movements=movements, missing=missing)


def linked_account(account, lines):
    kind = account["kind"]
    by_holder = defaultdict(lambda: ZERO)
    missing = 0
    running = ZERO
    for line in lines:
        holder = line[kind]
        value = line["amount"]
        if holder:
            by_holder[holder] += value
        else:
            missing += 1
            running -= value
        line.update(holder=holder or ("بدون خزينة" if kind == "cash" else "بدون طرف"),
                    detail=value if holder else ZERO, change=ZERO if holder else -value, running=running)
    balances = [dict(holder=k, balance=v) for k, v in sorted(by_holder.items())]
    if kind == "cash":
        note = "حساب غير مربوط بخزينة" if missing else "الحساب مربوط"
    else:
        note = f"سطور بدون طرف ({missing})" if missing else "كل السطور مربوطة"
    if missing and not running:
        note += " · صافيها صفر"
    return _result(kind, f"{account['code']} — {account['name']}", lines, sum(by_holder.values(), ZERO),
                   balances, lines, note, missing)


def inventory(accounts, lines, stock):
    scope, daily = stock["scope"], stock["daily"]
    valuation = StockValuationService.calculate(scope, stock["valuation"])
    # الحركة بالقيمة الموقّعة، والتقييم النهائي بالمتوسط وتقريب كل رصيد للقرش.
    # ما ننسبش فرق تقييم لمستند بعينه من غير دليل.
    days = defaultdict(lambda: dict(detail=ZERO, amount=ZERO))
    for row in daily:
        amounts = days[row["entry_date"]]
        amounts["detail"] += row["detail"]
        amounts["description"] = row["documents"] or "حركة مخزون"
    for line in lines:
        days[line["entry_date"]]["amount"] += line["amount"]
    movements = []
    running = ZERO
    for day, amounts in sorted(days.items()):
        change = amounts["detail"] - amounts["amount"]
        running += change
        amounts.setdefault("description", "قيد أستاذ بدون حركة مخزون في اليوم")
        movements.append(dict(entry_date=day, change=change, running=running, **amounts))
    adjustment = valuation["value"] - sum((r["detail"] for r in daily), ZERO)
    if adjustment:
        running += adjustment
        movements.append(dict(entry_date=scope["date_to"], description="فرق التقييم عن قيم الحركات",
                              detail=adjustment, amount=ZERO, change=adjustment, running=running))
    title = "، ".join(a["code"] for a in accounts) or "بدون حساب"
    note = "التقييم مطابق" if not running else "فرق بين التقييم والأستاذ"
    return _result("inventory", title + " — مخزون الشركة", lines, valuation["value"], valuation["rows"],
                   movements, note)


class ControlReconciliationService:
    PERM = "rep.control_reconciliation"
    SHOW_COST = StockValuationService.SHOW_COST

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = ControlReconciliationRepository(self.db)

    @classmethod
    def require_access(cls, *, stock=False, export=False):
        PermissionService.require(cls.PERM + ".view")
        if stock:
            PermissionService.require(cls.SHOW_COST)
        if export:
            PermissionService.require(cls.PERM + ".export")

    @classmethod
    def groups(cls):
        cls.require_access()
        return {k: v for k, v in GROUPS.items() if k != "inventory" or SESSION.can(cls.SHOW_COST)}

    def report(self, day, *, group=None, status=None, keyword=""):
        self.require_access(stock=group == "inventory")
        if not day or (group is not None and group not in GROUPS) or status not in (None, "issues", *STATES):
            raise BusinessError("راجع التاريخ والقسم وحالة المطابقة.")
        groups = [group] if group else list(self.groups())
        controls, lines, stock = self.repository.snapshot(day, groups)
        by_account = {a["id"]: a for a in controls}
        grouped = defaultdict(list)
        for line in lines:
            account = by_account[line["account_id"]]
            sign = -1 if account["kind"] == "suppliers" else 1
            line.update(amount=sign * (line["debit"] - line["credit"]), code=account["code"])
            grouped[line["account_id"]].append(line)
        rows = []
        query = keyword.strip().casefold()
        for kind in groups:
            accounts = [a for a in controls if a["kind"] == kind]
            if kind == "inventory":
                lines_for_stock = [l for l in lines if by_account[l["account_id"]]["kind"] == kind]
                if not lines_for_stock and not stock["daily"]:
                    continue
                row = inventory(accounts, lines_for_stock, stock)
                if query in " ".join([row["item"], row["group"], *[a["name"] for a in accounts]]).casefold():
                    rows.append(row)
            else:
                for account in accounts:
                    if not grouped[account["id"]]:
                        continue
                    if query in f"{account['code']} {account['name']} {GROUPS[kind]}".casefold():
                        rows.append(linked_account(account, grouped[account["id"]]))
        if status:
            rows = [r for r in rows if (r["state"] != "ok" if status == "issues" else r["state"] == status)]
        counts = {s: sum(r["state"] == s for r in rows) for s in STATES}
        return dict(day=day, rows=rows, count=len(rows), matched=counts["ok"], issues=len(rows)-counts["ok"],
                    gaps=counts["gap"], warnings=counts["review"], stock=any(r["kind"] == "inventory" for r in rows),
                    absolute=sum((abs(r["gap"]) for r in rows), ZERO),
                    positive=sum((r["gap"] for r in rows if r["gap"] > 0), ZERO),
                    negative=sum((r["gap"] for r in rows if r["gap"] < 0), ZERO))
