"""ملخص اليوم: سيولة الدفتر، المستحق بالجنيه، وتنبيهات الشيكات المفتوحة."""
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.database.db import get_db
from app.repositories.daily_summary_repository import DailySummaryRepository
from app.security.session import SESSION
from app.services.cheque_service import ALERT_DAYS, KINDS, due_bucket, due_text, status_name
from app.services.debt_aging_service import DebtAgingService
from app.services.permission_service import PermissionService

ZERO = Decimal("0.00")
SOURCES = {
    "treasury": "rep.treasury_statement.view",
    "bank": "rep.bank_statement.view",
    "customer": DebtAgingService.PERM + ".view",
    "supplier": DebtAgingService.PERM + ".view",
    "in": KINDS["in"].perm + ".view",
    "out": KINDS["out"].perm + ".view",
}
TITLES = {"treasury": "رصيد الخزن", "bank": "رصيد البنوك", "customer": "مستحق على العملاء",
          "supplier": "مستحق للموردين", "in": "وارد", "out": "صادر"}


class DailySummaryService:
    PERM = "dashboard.daily_summary.view"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = DailySummaryRepository(self.db)

    @classmethod
    def allowed(cls):
        PermissionService.require(cls.PERM)
        return frozenset(key for key, perm in SOURCES.items() if SESSION.can(perm))

    def summary(self, today=None):
        allowed = self.allowed()
        today = today or date.today()
        until = today + timedelta(days=ALERT_DAYS)
        rows = self.repository.snapshot(today, until, allowed)
        accounts, cheques = [], []
        for kind in ("treasury", "bank"):
            for r in rows.get(kind, []):
                r["kind"] = kind
                r["balance"] = r["opening"] + r["received"] - r["paid"]
                r["holder"] = r["name"]
                accounts.append(r)
        for party in ("customer", "supplier"):
            if party not in rows:
                continue
            bills = [b for b in rows[party] if b["due_date"] <= today]
            for b in bills:
                b["balance"] = b["gross"] - b["paid"] - b["returned"]
                b["holder"] = b["name"]
            rows[party] = sorted(bills, key=lambda b: (b["due_date"], b["id"]))
        for direction in ("in", "out"):
            for r in rows.get(direction, []):
                r.update(direction=direction, direction_name=TITLES[direction], state=status_name(r["status"]),
                         bucket=due_bucket(r["due_date"], today), due_text=due_text(r["due_date"], today))
                cheques.append(r)
        cheques.sort(key=lambda r: (r["due_date"], r["id"]))
        totals = {k: sum((r["amount" if k in ("in", "out") else "balance"] for r in items), ZERO)
                  for k, items in rows.items()}
        return dict(day=today, until=until, updated=datetime.now(), allowed=allowed, rows=rows,
                    totals=totals, accounts=accounts, cheques=cheques,
                    liquidity=sum((r["balance"] for r in accounts), ZERO),
                    change=sum((r["received"]-r["paid"] for r in accounts), ZERO))
