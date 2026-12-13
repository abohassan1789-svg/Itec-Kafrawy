"""تقرير ميزان المراجعة. مستوى البداية مستقل عن فتح الفروع وتحليل العملاء."""
import datetime as dt
from collections import defaultdict

from app.database.db import Database, get_db
from app.repositories.trial_balance_report_repository import TrialBalanceReportRepository
from app.services.permission_service import PermissionService
from app.services.trial_balance_service import CENT, ZERO, TrialBalanceService, add_totals, columns8, is_balanced

PAGE_SIZE = 100


class TrialBalanceReportService:
    PERM = "rep.trial_balance_report"

    def __init__(self, db: Database | None = None):
        self.db = db or get_db()
        self.repository = TrialBalanceReportRepository(self.db)
        self.calendar = TrialBalanceService(self.db, self.repository)

    def default_period(self, today=None):
        return self.calendar.default_period(today)

    def year_end(self, today):
        year = self.repository.year_for(today)
        return year["end_date"] if year else today.replace(month=12, day=31)

    def report(self, date_from: dt.date, date_to: dt.date, *, include_closing=False):
        PermissionService.require(f"{self.PERM}.view")
        start, end = sorted((date_from, date_to))
        repo = self.repository
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            ys = self.calendar.year_start(start, tx)
            accounts = repo.accounts(tx)
            amounts = {s["account_id"]: s for s in repo.balances(start, end, ys, tx, include_closing=include_closing)}
            carried = sum((amounts[a["id"]]["carried"] for a in accounts
                           if a["is_leaf"] and a["id"] in amounts), ZERO)
            retained = repo.retained_account(tx) if abs(carried) >= CENT else None
            customers = repo.customers(start, end, include_closing, tx)

        children = defaultdict(list)
        by_id = {}
        leaves = []
        for a in accounts:
            aid = a["id"]
            by_id[aid] = a
            children[a["parent_id"]].append(a)
            if not a["is_leaf"]:
                continue
            s = amounts.get(aid, {})
            prev = s.get("prev", ZERO)
            if retained and aid == retained["id"]:
                prev += carried
            a.update(columns8(prev, s.get("debit", ZERO), s.get("credit", ZERO)))
            leaves.append(a)
        parties = defaultdict(list)
        for c in customers:
            c.update(columns8(c["prev"], c["debit"], c["credit"]))
            c.update(name=c["name"] or "غير منسوب لعميل", code=c["code"] or "—", kind="customer")
            parties[c["account_id"]].append(c)
        customer_path = set()
        for aid in parties:
            while aid is not None and aid not in customer_path:
                customer_path.add(aid)
                aid = by_id[aid]["parent_id"]
        grand = add_totals(leaves)
        return dict(date_from=start, date_to=end, include_closing=include_closing, grand=grand,
                    balanced=is_balanced(grand), children=children, accounts=by_id, parties=parties,
                    customer_path=customer_path, carried=carried)

    def statement(self, result, row, page=1):
        PermissionService.require(f"{self.PERM}.view")
        PermissionService.require("acc.account_statement.view")
        page = max(1, page)
        lines = self.repository.lines(row["account_id"], row.get("customer_id"), row["kind"] == "customer",
                                      result["date_from"], result["date_to"], result["include_closing"],
                                      (page - 1) * PAGE_SIZE, PAGE_SIZE + 1)
        for line in lines:
            line["balance"] = row["prev"] + line["running"]
        return lines[:PAGE_SIZE], len(lines) > PAGE_SIZE


def display(result, level=2, expanded=(), account_type=None, keyword="", show_zero=False, collapsed=()):
    """المجاميع من الحسابات الفرعية فقط. العميل تحليل لرصيد حساب الرقابة، مش حساب إضافي."""
    query = keyword.strip().casefold()
    selected = []
    groups = defaultdict(list)
    clients = {}
    auto_open = set()
    accounts = result["accounts"]

    def matches(row):
        return query in str(row["code"]).casefold() or query in row["name"].casefold()

    def active(row):
        return show_zero or row["prev"] or row["debit"] or row["credit"]

    for a in accounts.values():
        if not a["is_leaf"] or (account_type and a["account_type"] != account_type):
            continue
        aid = a["id"]
        people = [c for c in result["parties"].get(aid, []) if active(c)]
        if not active(a) and not people:
            continue
        path = [a]
        while path[-1]["parent_id"] is not None:
            path.append(accounts[path[-1]["parent_id"]])
        if query:
            customer_match = any(matches(c) for c in people)
            if not customer_match and not any(matches(n) for n in path):
                continue
            if customer_match or matches(a):
                auto_open.update(n["id"] for n in path[1:])
            if customer_match:
                auto_open.add(aid)
        selected.append(a)
        clients[aid] = people
        for parent in path[1:]:
            groups[parent["id"]].append(a)

    rows = []
    leaf_ids = set(clients)
    branches = set(groups) | {aid for aid, people in clients.items() if people}

    def visit(a, depth):
        aid = a["id"]
        if aid not in leaf_ids and aid not in groups:
            return
        if a["level"] < level and not a["is_leaf"]:
            for child in result["children"][aid]:
                visit(child, depth)
            return
        branch = aid in branches
        opened = branch and (aid in expanded or aid in auto_open) and aid not in collapsed
        values = {} if a["is_leaf"] else add_totals(groups[aid])
        rows.append(dict(a, **values, account_id=aid, kind="group" if branch else "account",
                         depth=depth, opened=opened, count=len(clients.get(aid, ()))))
        if opened:
            for child in result["children"].get(aid, ()):
                visit(child, depth + 1)
            rows.extend(dict(c, depth=depth + 1) for c in clients.get(aid, ()))

    for root in result["children"].get(None, ()):
        visit(root, 0)
    totals = add_totals(selected)
    rows.append(dict(name="الإجمالي", kind="total", **totals))
    return dict(rows=rows, totals=totals, count=len(selected), branches=branches, auto_open=auto_open)
