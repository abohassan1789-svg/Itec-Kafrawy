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


def _link_note(kind, missing, examples, gap):
    if not missing:
        return "الحساب مربوط" if kind == "cash" else "كل السطور مربوطة"
    first = examples[0]
    if kind == "cash":
        reason = "الحساب غير مربوط بخزينة"
    else:
        party = "عميل" if kind == "customers" else "مورد"
        if missing == 1:
            side = " مدين" if first.get("debit") else " دائن" if first.get("credit") else ""
            reason = f"سطر{side} بلا {party}"
        elif missing == 2:
            reason = f"سطران بلا {party}"
        else:
            reason = f"سطور بلا {party} (عددها {missing})"
    if first.get("entry_no"):
        ref = f"القيد {first['entry_no']}"
    elif first.get("source_no"):
        ref = f"المستند {first['source_no']}"
    else:
        ref = ""
    if ref and missing == 1 and kind == "cash" and gap:
        return f"{ref} ظهر في الأستاذ فقط لأن الحساب غير مربوط بخزينة."
    second_no = examples[1].get("entry_no") if missing == 2 else None
    if second_no and first.get("entry_no") and second_no != first["entry_no"]:
        reason += f" في القيدين {first['entry_no']} و{second_no}"
    elif ref:
        reason += f" في {ref}" if missing <= 2 else f" · منها {ref}"
    if not gap:
        return reason + ". تساوى المدين والدائن فالصافي صفر."
    return reason + ". " + ("ظهر في الأستاذ فقط." if missing == 1 else "السطور ظهرت في الأستاذ فقط.")


def linked_account(account, lines):
    kind = account["kind"]
    by_holder = defaultdict(lambda: ZERO)
    missing = 0
    examples = []
    running = ZERO
    for line in lines:
        holder = line[kind]
        value = line["amount"]
        if holder:
            by_holder[holder] += value
        else:
            if missing < 2:
                examples.append(line)
            missing += 1
            running -= value
        line.update(holder=holder or ("بدون خزينة" if kind == "cash" else "بدون طرف"),
                    detail=value if holder else ZERO, change=ZERO if holder else -value, running=running)
    balances = [dict(holder=k, balance=v) for k, v in sorted(by_holder.items())]
    note = _link_note(kind, missing, examples, running)
    return _result(kind, f"{account['code']} — {account['name']}", lines, sum(by_holder.values(), ZERO),
                   balances, lines, note, missing)


def _inventory_note(days, movement_gap, adjustment):
    if movement_gap + adjustment == ZERO:
        return "التقييم مطابق"
    parts = []
    if movement_gap:
        changed = [day for day, amounts in days.items() if amounts["detail"] != amounts["amount"]]
        first = min(changed)
        when = f"يوم {first:%d/%m/%Y}"
        direction = "أعلى" if movement_gap > 0 else "أقل"
        if len(changed) > 1:
            parts.append(f"صافي حركة المخزون {direction} من الأستاذ بمقدار {abs(movement_gap):,.2f} "
                         f"وعدد أيام الاختلاف {len(changed)}، أولها {first:%d/%m/%Y}")
        elif not days[first]["has_ledger"]:
            parts.append(f"حركة مخزون بلا قيد أستاذ {when}")
        elif not days[first]["has_stock"]:
            parts.append(f"قيد أستاذ بلا حركة مخزون {when}")
        else:
            parts.append(f"حركة المخزون {direction} من حركة الأستاذ بمقدار {abs(movement_gap):,.2f} {when}")
    if adjustment:
        direction = "أعلى" if adjustment > 0 else "أقل"
        parts.append(f"تقييم الرصيد بمتوسط التكلفة {direction} من صافي الحركات بمقدار {abs(adjustment):,.2f}")
    return ". ".join(parts) + "."


def inventory(accounts, lines, stock):
    scope, daily = stock["scope"], stock["daily"]
    valuation = StockValuationService.calculate(scope, stock["valuation"])
    # الحركة بالقيمة الموقّعة، والتقييم النهائي بالمتوسط وتقريب كل رصيد للقرش.
    # ما ننسبش فرق تقييم لمستند بعينه من غير دليل.
    days = defaultdict(lambda: dict(detail=ZERO, amount=ZERO, has_stock=False, has_ledger=False))
    for row in daily:
        amounts = days[row["entry_date"]]
        amounts["has_stock"] = True
        amounts["detail"] += row["detail"]
        amounts["description"] = row["documents"] or "حركة مخزون"
    for line in lines:
        amounts = days[line["entry_date"]]
        amounts["has_ledger"] = True
        amounts["amount"] += line["amount"]
    movements = []
    running = ZERO
    for day, amounts in sorted(days.items()):
        change = amounts["detail"] - amounts["amount"]
        running += change
        amounts.setdefault("description", "قيد أستاذ بدون حركة مخزون في اليوم")
        movements.append(dict(entry_date=day, change=change, running=running, **amounts))
    adjustment = valuation["value"] - sum((r["detail"] for r in daily), ZERO)
    note = _inventory_note(days, running, adjustment)
    if adjustment:
        running += adjustment
        movements.append(dict(entry_date=scope["date_to"], description="فرق التقييم عن قيم الحركات",
                              detail=adjustment, amount=ZERO, change=adjustment, running=running))
    title = "، ".join(a["code"] for a in accounts) or "بدون حساب"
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
