"""ملخص اليوم: سيولة الدفتر، أرصدة العملاء والموردين بالجنيه، وتنبيهات الشيكات المفتوحة."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.database.db import get_db
from app.repositories.daily_summary_repository import DailySummaryRepository
from app.security.session import SESSION
from app.services.cheque_service import ALERT_DAYS, KINDS, due_bucket, due_text, status_name
from app.services.customer_statement_service import CustomerStatementService
from app.services.errors import PermissionDenied
from app.services.permission_service import PermissionService
from app.services.supplier_statement_service import SupplierStatementService

ZERO = Decimal("0.00")
SOURCES = {
    "treasury": "rep.treasury_statement.view",
    "bank": "rep.bank_statement.view",
    "customer": CustomerStatementService.PERM + ".view",
    "supplier": SupplierStatementService.PERM + ".view",
    "in": KINDS["in"].perm + ".view",
    "out": KINDS["out"].perm + ".view",
}
TITLES = {"treasury": "رصيد الخزن", "bank": "رصيد البنوك", "customer": "رصيد العملاء",
          "supplier": "رصيد الموردين", "in": "وارد", "out": "صادر"}
# طبيعة رصيد الطرف، واسم الرصيد الطبيعي ثم العكسي: العميل مدين (عليه)، والمورد دائن (له).
PARTIES = {"customer": (CustomerStatementService.SIGN, "عليهم", "لهم"),
           "supplier": (SupplierStatementService.SIGN, "لهم", "عليهم")}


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
        return self._assemble(today, until, allowed, rows)

    @staticmethod
    def _assemble(today, until, allowed, rows):
        accounts, cheques, sides = [], [], {}
        for kind in ("treasury", "bank"):
            for r in rows.get(kind, []):
                r["kind"] = kind
                r["balance"] = r["opening"] + r["received"] - r["paid"]
                r["holder"] = r["name"]
                accounts.append(r)
        for party in PARTIES:
            if party in rows:
                rows[party], sides[party] = DailySummaryService._party_balances(party, rows[party])
        for direction in ("in", "out"):
            for r in rows.get(direction, []):
                r.update(direction=direction, direction_name=TITLES[direction], state=status_name(r["status"]),
                         bucket=due_bucket(r["due_date"], today), due_text=due_text(r["due_date"], today))
                cheques.append(r)
        cheques.sort(key=lambda r: (r["due_date"], r["id"]))
        totals = {k: sum((r["amount" if k in ("in", "out") else "balance"] for r in items), ZERO)
                  for k, items in rows.items()}
        return dict(day=today, until=until, updated=datetime.now(), allowed=allowed, rows=rows,
                    totals=totals, sides=sides, accounts=accounts, cheques=cheques,
                    liquidity=sum((r["balance"] for r in accounts), ZERO),
                    change=sum((r["received"]-r["paid"] for r in accounts), ZERO))

    @staticmethod
    def _party_balances(party, found):
        """(سطر لكل طرف عليه رصيد، الأكبر الأول والعكسي في الآخر · إجمالي كل اتجاه). اللي رصيده صفر مايظهرش."""
        sign, *titles = PARTIES[party]
        rows = []
        for r in found:
            opening = sign * r["opening"] or ZERO
            balance = opening + sign * (r["debit"] - r["credit"])
            if balance:
                rows.append(dict(id=r["id"], party=party, code=r["code"], holder=r["name"], opening=opening,
                                 received=r["debit"], paid=r["credit"], balance=balance))
        rows.sort(key=lambda r: -r["balance"])                      # المتساويين بترتيب الكود
        sides = []
        for title, side in zip(titles, (1, -1)):
            amounts = [side * r["balance"] for r in rows if side * r["balance"] > 0]
            sides.append(dict(title=title, side=side, count=len(amounts), amount=sum(amounts, ZERO)))
        return rows, sides


class DailySummaryPrintService:
    PERM = "dashboard.daily_summary"
    _tx = None

    def __init__(self, db):
        self.repository = DailySummaryRepository(db)

    @contextmanager
    def print_snapshot(self):
        with self.repository.read_snapshot() as tx:
            self._tx = tx
            try:
                yield
            finally:
                self._tx = None

    def report(self, today, direction="all"):
        PermissionService.require(self.PERM + ".export")
        allowed = DailySummaryService.allowed()
        if direction != "all":
            if direction not in ("in", "out") or direction not in allowed:
                raise PermissionDenied()
            allowed = allowed - ({"in", "out"} - {direction})
        if not allowed:
            raise PermissionDenied()
        if self._tx is not None:
            return self._load(today, allowed)
        with self.print_snapshot():
            return self._load(today, allowed)

    def _load(self, today, allowed):
        until = today + timedelta(days=ALERT_DAYS)
        rows = self.repository.snapshot_in(self._tx, today, until, allowed)
        return DailySummaryService._assemble(today, until, allowed, rows)
