"""المرحلة 3: أزمنة دفتر الأستاذ (قراية بس) — الملخص والسطور لوحدهم.   py -3.11 perf_tests/gl_probe.py"""
import datetime as dt
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

db = common.open_db()
common.login_admin(db)
from app.services.general_ledger_service import GeneralLedgerService  # noqa: E402

db.execute("SET statement_timeout = 0")
D = dt.date
svc = GeneralLedgerService(db)
real_summary, real_lines = svc.repository.summary, svc.repository.lines
took = {}


def timed(name, fn):
    def run(*a, **k):
        t = time.perf_counter()
        try:
            return fn(*a, **k)
        finally:
            took[name] = took.get(name, 0) + time.perf_counter() - t
    return run


svc.repository.summary, svc.repository.lines = timed("summary", real_summary), timed("lines", real_lines)
F, T = D(2022, 1, 1), D(2026, 12, 31)
cases = {"آخر شهرين (فتح الشاشة)": dict(date_from=D(2026, 11, 1), date_to=D(2026, 12, 31)),
         "5 سنين": dict(date_from=F, date_to=T)}
if len(sys.argv) > 1:
    cases |= {"5 سنين شهري": dict(date_from=F, date_to=T, monthly=True), "5 سنين مستوى 1": dict(date_from=F, date_to=T, level=1),
              "5 سنين آخر صفحة": dict(date_from=F, date_to=T, page="last"), "5 سنين بحث كابل": dict(date_from=F, date_to=T, search="كابل"),
              "5 سنين بحث INV-2026-00077": dict(date_from=F, date_to=T, search="INV-2026-00077"),
              "سنة بحث سرحان": dict(date_from=D(2026, 1, 1), date_to=T, search="سرحان")}
for label, kw in cases.items():
    took.clear()
    if kw.get("page") == "last":
        kw = {**kw, "page": svc.statement(date_from=F, date_to=T)["pages"]}
        took.clear()
    t = time.perf_counter()
    r = svc.statement(**kw)
    print(f"{label:28} {time.perf_counter() - t:6.2f}ث  ملخص {took.get('summary', 0):.2f} · سطور {took.get('lines', 0):.2f} · "
          f"{r['lines']:,} حركة · صفحات {r['pages']:,} · معروض {len(r['rows'])}", flush=True)
