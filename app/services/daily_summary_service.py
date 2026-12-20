"""ملخص اليوم: سيولة الدفتر، المستحق بالجنيه، وتنبيهات الشيكات المفتوحة."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.database.db import get_db
from app.repositories.daily_summary_repository import DailySummaryRepository
from app.repositories.debt_aging_repository import DebtAgingRepository
from app.security.session import SESSION
from app.services.cheque_service import ALERT_DAYS, KINDS, due_bucket, due_text, status_name
from app.services.debt_aging_service import DebtAgingService
from app.services.errors import BusinessError, PermissionDenied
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
        return self._assemble(today, until, allowed, rows)

    @staticmethod
    def _assemble(today, until, allowed, rows):
        accounts, cheques, counts, totals = [], [], {}, {}
        for kind in ("treasury", "bank"):
            for r in rows.get(kind, []):
                r["kind"] = kind
                r["balance"] = r["opening"] + r["received"] - r["paid"]
                r["holder"] = r["name"]
                accounts.append(r)
        for party in ("customer", "supplier"):
            if party in rows:                    # الفواتير نفسها من ``bills`` وقت فتح التفاصيل
                parties = rows.pop(party)
                counts[party] = dict(parties=len(parties), bills=sum(p["bills"] for p in parties))
                totals[party] = sum((p["balance"] for p in parties), ZERO)
        for direction in ("in", "out"):
            for r in rows.get(direction, []):
                r.update(direction=direction, direction_name=TITLES[direction], state=status_name(r["status"]),
                         bucket=due_bucket(r["due_date"], today), due_text=due_text(r["due_date"], today))
                cheques.append(r)
        cheques.sort(key=lambda r: (r["due_date"], r["id"]))
        totals.update({k: sum((r["amount" if k in ("in", "out") else "balance"] for r in items), ZERO)
                       for k, items in rows.items()})
        return dict(day=today, until=until, updated=datetime.now(), allowed=allowed, rows=rows,
                    totals=totals, counts=counts, accounts=accounts, cheques=cheques,
                    liquidity=sum((r["balance"] for r in accounts), ZERO),
                    change=sum((r["received"]-r["paid"] for r in accounts), ZERO))

    def bills(self, party, today):
        """الفواتير المستحقة على طرف البطاقة في اليوم ده، الأقدم استحقاقاً الأول."""
        if party not in ("customer", "supplier") or party not in self.allowed():
            raise PermissionDenied()
        bills = [b for b in self.repository.bills(party, today) if b["due_date"] <= today]
        for b in bills:
            b["balance"] = b["gross"] - b["paid"] - b["returned"]
            b["holder"] = b["name"]
        return sorted(bills, key=lambda b: (b["due_date"], b["id"]))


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
        # Direct PDF builds can redraw the first page. Materialize before closing the snapshot.
        with self.print_snapshot():
            result = self._load(today, allowed)
            result["bills"] = list(result["bills"])
            return result

    def _load(self, today, allowed):
        until = today + timedelta(days=ALERT_DAYS)
        rows = self.repository.snapshot_in(self._tx, today, until, allowed)
        result = DailySummaryService._assemble(today, until, allowed, rows)
        result["bills"] = self._bills(result)
        return result

    def _bills(self, result):
        for party, counts in result["counts"].items():
            if not counts["bills"]:
                continue
            count, total = 0, ZERO
            for row in DebtAgingRepository.stream_due_in(self._tx, party, result["day"]):
                row["balance"] = row["gross"] - row["paid"] - row["returned"]
                row["party"] = party
                count += 1
                total += row["balance"]
                yield row
            if count != counts["bills"] or total != result["totals"][party]:
                raise BusinessError("تفاصيل الفواتير لا تطابق إجمالي المستحقات. حدّث الملخص.")
