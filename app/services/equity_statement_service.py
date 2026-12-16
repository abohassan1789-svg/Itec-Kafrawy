"""قائمة التغيرات في حقوق الملكية. الموجب دائن، والسالب مدين."""
from collections import defaultdict
import datetime as dt
from decimal import Decimal

from app.database.db import Database, get_db
from app.repositories.equity_statement_repository import EquityStatementRepository
from app.repositories.income_statement_repository import IncomeStatementRepository
from app.services.balance_sheet_service import build as balance_sheet, roles_up
from app.services.income_statement_service import build as income_statement, end_of_month
from app.services.permission_service import PermissionService

ZERO = Decimal(0)
HEADINGS = {"capital": "رأس المال", "partner": "جاري الشركاء", "retained": "أرباح محتجزة",
            "profit": "نتيجة السنة", "other": "حقوق ملكية أخرى"}
LABELS = {"opening_balance": "أرصدة افتتاحية", "partner_cap": "زيادة رأس المال نقدًا",
          "partner_dep": "إيداعات الشركاء", "partner_wd": "مسحوبات الشركاء",
          "transfer": "تحويل الجاري لرأس المال", "profit_dist": "توزيع أرباح / تحميل خسارة",
          "adjust": "حركات أخرى", "income": "صافي ربح الفترة", "carry": "ترحيل نتيجة سنوات سابقة",
          "year_closing": "إقفال نتيجة السنة"}
EXTERNAL = ("partner_cap", "partner_dep", "partner_wd")
INTERNAL = ("transfer", "profit_dist")


def category(line):
    source = line["source_type"]
    if source == "year_closing":
        return source
    if line["statement"] == "is":
        return "income"
    if source == "partner_cap" and line["source_kind"] == "current":
        return "transfer"
    return source if source in LABELS else "adjust"


def vector():
    return dict.fromkeys(HEADINGS, ZERO)


def matrix_row(name, values, kind, groups=()):
    return dict(name=name, **values, total=sum(values.values()), kind=kind, groups=groups)


def matrix_rows(result, summary=False):
    moves = result["moves"]
    rows = [matrix_row("رصيد أول المدة", result["opening"], "opening")]
    for key, title in LABELS.items():
        group = (key,)
        if summary and key in EXTERNAL + INTERNAL:
            group = EXTERNAL if key in EXTERNAL else INTERNAL
            if key != group[0]:
                continue
            title = "صافي معاملات الشركاء" if group == EXTERNAL else "تحويلات داخلية"
        if not any(k in moves for k in group):
            continue
        if key == "income" and result["profit"] < 0:
            title = "صافي خسارة الفترة"
        values = {col: sum(moves[k][col] for k in group if k in moves) for col in HEADINGS}
        rows.append(matrix_row(title, values, "movement", group))
    rows.append(matrix_row("صافي التغيّر", result["changes"], "net"))
    rows.append(matrix_row("رصيد آخر المدة", result["ending"], "closing"))
    return rows


def has_other(result):
    return bool(result["opening"]["other"] or any(m["other"] for m in result["moves"].values()))


def partner_columns(column, rows, visible):
    cols = [("name", "الشريك"), ("opening", "أول المدة")]
    if column == "capital":
        cols += [("partner_cap", "زيادة نقدية"), ("transfer", "تحويل من الجاري")]
    else:
        cols += [("partner_dep", "إيداعات"), ("partner_wd", "مسحوبات"),
                 ("profit_dist", "توزيع / خسارة"), ("transfer", "لرأس المال")]
    if any(p["other"] for p in rows):
        cols.append(("other", "أخرى"))
    cols.append(("ending", "آخر المدة"))
    cols.append(("percent", "نسبة المساهمة") if column == "capital" else ("side", "حالة الرصيد"))
    return [(key, label) for key, label in cols if key in visible]


def partner_rows(people, amounts, column, capital):
    keys = ("opening", "partner_cap", "partner_dep", "partner_wd", "transfer", "profit_dist",
            "opening_balance", "adjust", "year_closing")
    rows = []
    totals = dict.fromkeys(keys, ZERO)
    for pid, name in people.items():
        data = amounts[column, pid]
        values = {k: data[k] for k in keys}
        for k in keys:
            totals[k] += values[k]
        rows.append(dict(name=name, partner_id=pid, **values))
    rows.append(dict(name="إجمالي " + HEADINGS[column], kind="total", **totals))
    for row in rows:
        row["ending"] = sum(row[k] for k in keys)
        row["change"] = row["ending"] - row["opening"]
        row["other"] = row["adjust"] + row["opening_balance"] + row["year_closing"]
        if column == "capital":
            row["percent"] = (row["ending"] * 100 / capital).quantize(Decimal("0.01")) if capital else None
        elif row.get("kind") != "total":
            row["side"] = "له" if row["ending"] > 0 else "عليه" if row["ending"] < 0 else "متوازن"
    return rows


class EquityStatementService:
    PERM = "rep.equity_statement"

    def __init__(self, db: Database | None = None):
        self.db = db or get_db()
        self.repository = EquityStatementRepository(self.db)

    def default_period(self, today: dt.date):
        year = self.repository.year_for(today)
        return (year["start_date"] if year else today.replace(month=1, day=1)), end_of_month(today)

    def report(self, date_from: dt.date, date_to: dt.date, *, include_closing=False, check_income=False):
        PermissionService.require(f"{self.PERM}.view")
        start, end = sorted((date_from, date_to))
        repo = self.repository
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            year = repo.year_for(end, tx)
            ys = year["start_date"] if year else end.replace(month=1, day=1)
            last = end == (year["end_date"] if year else end.replace(month=12, day=31))
            closing = last and include_closing
            accounts = repo.accounts(tx)
            people = {p["id"]: p["name"] for p in repo.partners(tx)}
            lines = repo.movements(start, end, ys, closing, tx)
            control = balance_sheet(accounts, repo.balances(end, ys, closing, tx), repo.retained_account(tx))
            # مرجع مستقل لناتج الفترة في الطباعة، من نفس اللقطة ودون قيود الإقفال.
            income_control = None
            if check_income:
                income = IncomeStatementRepository(self.db)
                sums = {r["account_id"]: r for r in income.amounts(start, end, ex=tx)}
                income_control = income_statement(income.accounts(tx), sums)["totals"]["npat"]
        by_id = {a["id"]: a for a in accounts}
        columns = {}
        for a in accounts:
            roles = roles_up(a, by_id)
            columns[a["id"]] = next((k for k in ("capital", "partner", "retained") if k in roles), "other")
        opening = vector()
        moves = defaultdict(vector)
        amounts = defaultdict(lambda: defaultdict(Decimal))
        for line in lines:
            amount = line["amount"]
            col = columns.get(line["account_id"], "profit")
            key = category(line)
            if line["prior"]:
                if col == "profit" and line["carried"]:
                    col = "retained"
                opening[col] += amount
            else:
                moves[key][col] += amount
                # لو الفترة عبرت سنة مالية، النتيجة الأقدم بتظهر ضمن المحتجزة في الميزانية.
                if col == "profit" and line["carried"] and amount:
                    moves["carry"]["retained"] += amount
                    moves["carry"]["profit"] -= amount
            if col in ("capital", "partner"):
                pid = line["partner_id"]
                people.setdefault(pid, "غير منسوب لشريك")
                amounts[col, pid]["opening" if line["prior"] else key] += amount
        changes = {k: sum((v[k] for v in moves.values()), ZERO) for k in HEADINGS}
        ending = {k: opening[k] + changes[k] for k in HEADINGS}
        return dict(date_from=start, date_to=end, year_start=ys, last_day=last, include_closing=closing,
                    opening=opening, changes=changes, ending=ending, moves=dict(moves), columns=columns,
                    income_control=income_control,
                    external=sum((sum(moves[k].values()) for k in EXTERNAL if k in moves), ZERO),
                    profit=moves.get("income", {}).get("profit", ZERO), control=control["totals"]["eq"],
                    details={k: partner_rows(people, amounts, k, ending["capital"]) for k in ("capital", "partner")})

    def details(self, result, *, column=None, partner_id=None, groups=()):
        PermissionService.require(f"{self.PERM}.view")
        PermissionService.require("acc.account_statement.view")
        ids = [i for i, k in result["columns"].items() if k == column] if column and column != "profit" else None
        with self.db.atomic() as tx:
            rows = self.repository.movements(result["date_from"], result["date_to"], result["year_start"],
                                             result["include_closing"], tx, detail=True, accounts=ids,
                                             partner=partner_id)
        return [r for r in rows if (column != "profit" or r["statement"] == "is")
                and (not groups or category(r) in groups)]
