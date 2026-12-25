"""مطابقة اكتمال الربط للأطراف والخزائن، ومقارنة التقييم بالأستاذ للمخزون."""
from collections import defaultdict
from decimal import Decimal

from app.database.db import get_db
from app.repositories.control_reconciliation_repository import ControlReconciliationRepository
from app.security.session import SESSION
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.stock_valuation_service import ROUNDING_LABEL, StockValuationService, gap_state

ZERO = Decimal("0.00")
GROUPS = {"customers": "العملاء", "suppliers": "الموردين", "engineers": "مهندسين المبيعات", "inventory": "المخزون",
          "cash": "الخزائن"}
PARTIES = {"customers": "عميل", "suppliers": "مورد", "engineers": "مهندس مبيعات"}
CREDIT = ("suppliers", "engineers")                # رصيدهم الطبيعي دائن
STATES = {"ok": "مطابق", "gap": "فرق مالي", "review": "تنبيه ربط", "rounding": ROUNDING_LABEL}
MATCHED = ("ok", "rounding")                       # مش محتاجين مراجعة


def _result(kind, title, ledger, detail, balances, note, missing=0, **details):
    """``details`` = سطور الأستاذ وحركة الفرق، ومش موجودة في الملخص."""
    gap = detail - ledger
    # التقريب للمخزون بس: أي قرش في الأطراف والخزائن سطر مش مربوط.
    state = gap_state(gap) if kind == "inventory" else "gap" if gap else "review" if missing else "ok"
    return dict(item=title, kind=kind, group=GROUPS[kind], side="دائن" if kind in CREDIT else "مدين",
                detail=detail, ledger=ledger, gap=gap, state=state, status=STATES[state], note=note,
                balances=balances, missing=missing, **details)


def _link_note(kind, missing, examples, gap):
    if not missing:
        return "الحساب مربوط" if kind == "cash" else "كل السطور مربوطة"
    first = examples[0]
    if kind == "cash":
        reason = "الحساب غير مربوط بخزينة"
    else:
        party = PARTIES[kind]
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
    ledger = sum((l["amount"] for l in lines), ZERO)
    return _linked(account, by_holder, ledger, missing, examples, running, lines=lines, movements=lines)


def linked_totals(account, totals, examples):
    """نفس نتيجة ``linked_account`` من مجاميع القاعدة (سطر لكل طرف) من غير سحب السطور."""
    by_holder = defaultdict(lambda: ZERO)
    missing = 0
    ledger = unlinked = ZERO
    for total in totals:
        value = total["amount"]
        ledger += value
        if total["holder"]:
            by_holder[total["holder"]] += value
        else:
            missing += total["lines"]
            unlinked += value
    return _linked(account, by_holder, ledger, missing, examples, ZERO - unlinked, account_id=account["id"])


def _linked(account, by_holder, ledger, missing, examples, running, **details):
    kind = account["kind"]
    balances = [dict(holder=k, balance=v) for k, v in sorted(by_holder.items())]
    note = _link_note(kind, missing, examples, running)
    return _result(kind, f"{account['code']} — {account['name']}", ledger, sum(by_holder.values(), ZERO),
                   balances, note, missing, **details)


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
        parts.append(f"تقييم الرصيد بأسعار التكلفة {direction} من صافي الحركات بمقدار {abs(adjustment):,.2f}")
    return ". ".join(parts) + "."


def inventory(accounts, lines, stock, details=True):
    """``lines`` سطور الأستاذ، أو مجموعها لكل يوم في الملخص (``details=False``)."""
    scope, daily = stock["scope"], stock["daily"]
    valuation = StockValuationService.calculate(scope, stock["valuation"])
    # الحركة بالقيمة الموقّعة، والتقييم النهائي بسعر تكلفة كل رصيد وتقريبه للقرش.
    # ما ننسبش فرق تقييم لمستند بعينه من غير دليل.
    days = defaultdict(lambda: dict(detail=ZERO, amount=ZERO, has_stock=False, has_ledger=False))
    for row in daily:
        amounts = days[row["entry_date"]]
        amounts["has_stock"] = True
        amounts["detail"] += row["detail"]
        amounts["description"] = row.get("documents") or "حركة مخزون"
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
    extra = dict(lines=lines, movements=movements) if details else dict(account_id=None)
    return _result("inventory", title + " — مخزون الشركة", sum((l["amount"] for l in lines), ZERO),
                   valuation["value"], valuation["rows"], note, **extra)


class ControlReconciliationService:
    PERM = "rep.control_reconciliation"
    SHOW_COST = StockValuationService.SHOW_COST

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = ControlReconciliationRepository(self.db)

    @classmethod
    def require_access(cls, *, stock=False, export=False):
        codes = [cls.PERM + ".view"]
        if stock:
            codes.append(cls.SHOW_COST)
        if export:
            codes.append(cls.PERM + ".export")
        PermissionService.require(*codes)

    @classmethod
    def groups(cls):
        cls.require_access()
        return {k: v for k, v in GROUPS.items() if k != "inventory" or SESSION.can(cls.SHOW_COST)}

    def report(self, day, *, group=None, status=None, keyword="", details=False):
        """ملخص المطابقة. ``details=True`` (الإكسل) بيسحب كمان سطور الأستاذ وحركة الفرق لكل حساب."""
        self.require_access(stock=group == "inventory")
        if not day or (group is not None and group not in GROUPS) or status not in (None, "issues", *STATES):
            raise BusinessError("راجع التاريخ والقسم وحالة المطابقة.")
        groups = [group] if group else list(self.groups())
        rows = self._rows(day, groups, keyword, details)
        if status:
            wanted = {"issues": set(STATES) - set(MATCHED), "ok": MATCHED}.get(status, (status,))   # زي الكروت
            rows = [r for r in rows if r["state"] in wanted]
        counts = {s: sum(r["state"] == s for r in rows) for s in STATES}
        matched = sum(counts[s] for s in MATCHED)
        return dict(day=day, rows=rows, count=len(rows), matched=matched, issues=len(rows) - matched,
                    gaps=counts["gap"], warnings=counts["review"], stock=any(r["kind"] == "inventory" for r in rows),
                    absolute=sum((abs(r["gap"]) for r in rows), ZERO),
                    positive=sum((r["gap"] for r in rows if r["gap"] > 0), ZERO),
                    negative=sum((r["gap"] for r in rows if r["gap"] < 0), ZERO))

    def details(self, day, row):
        """صف الملخص ده بسطور الأستاذ وحركة الفرق والأرصدة، محسوب من لقطة جديدة. ``None`` لو مابقاش عليه حركة."""
        kind = row["kind"]
        self.require_access(stock=kind == "inventory")
        rows = self._rows(day, [kind], "", True, row["account_id"])
        return rows[0] if rows else None

    def _rows(self, day, groups, keyword, details, account_id=None):
        if details:
            controls, lines, stock = self.repository.snapshot(day, groups, account_id)
        else:                                         # ``lines`` هنا مجموع كل (حساب + طرف) مش السطور نفسها
            controls, lines, examples, stock = self.repository.summary(day, groups)
        by_account = {a["id"]: a for a in controls}
        grouped = defaultdict(list)
        for line in lines:
            account = by_account[line["account_id"]]
            sign = -1 if account["kind"] in CREDIT else 1
            line.update(amount=sign * (line["debit"] - line["credit"]), code=account["code"])
            grouped[line["account_id"], line.get("kind")].append(line)        # المجموع بنوع القسم، والسطر من غيره
        rows = []
        query = keyword.strip().casefold()
        for kind in groups:
            accounts = [a for a in controls if a["kind"] == kind]
            if kind == "inventory":
                postings = stock["ledger"] if not details else [
                    l for l in lines if by_account[l["account_id"]]["kind"] == kind]
                if not postings and not stock["daily"]:
                    continue
                row = inventory(accounts, postings, stock, details)
                if query in " ".join([row["item"], row["group"], *[a["name"] for a in accounts]]).casefold():
                    rows.append(row)
            else:
                for account in accounts:
                    found = grouped[account["id"], None if details else kind]
                    if not found:
                        continue
                    if query in f"{account['code']} {account['name']} {GROUPS[kind]}".casefold():
                        rows.append(linked_account(account, found) if details else linked_totals(
                            account, found, examples.get((account["id"], kind), [])))
        return rows
