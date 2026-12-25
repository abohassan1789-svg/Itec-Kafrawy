"""ملخص اليوم بعد ما بطاقتين العملاء والموردين بقوا بأرصدة كشف الحساب: السرعة قبل ← بعد، والمطابقة (قراية بس).

    py -3.11 perf_tests/check_daily_summary_balances.py

الأصلي (من الفواتير المفتوحة) = ملفات ``BASE``. «أول مرة» على اتصال جديد، وبعدها التكرار على نفس الاتصال.
"""
import common

import sys
from datetime import date
from time import perf_counter as clock

from check_stock_docs import original

BASE = "aa8269b"                       # آخر commit كان بيحسب من الفواتير
DAY = date(2026, 12, 31)
REPEAT = 3


def main():
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    from app.services.customer_statement_service import CustomerStatementService
    from app.services.daily_summary_service import DailySummaryPrintService, DailySummaryService
    from app.services.supplier_statement_service import SupplierStatementService

    debts = original("app/repositories/debt_aging_repository.py", "DebtAgingRepository", BASE)
    repository = original("app/repositories/daily_summary_repository.py", "DailySummaryRepository", BASE)
    sys.modules["original_daily_summary_repository"].DebtAgingRepository = debts
    old = original("app/services/daily_summary_service.py", "DailySummaryService", BASE)

    def fresh(kind):
        db.close()
        service = kind(db)
        if kind is old:
            service.repository = repository(db)
        db.fetch_value("SELECT 1")
        return service

    def run(kind):
        service, times = fresh(kind), []
        for _ in range(1+REPEAT):
            start = clock()
            result = service.summary(DAY)
            times.append(clock()-start)
        return result, times

    run(DailySummaryService)                                   # تسخين: البيانات في الذاكرة للاتنين
    run(old)
    for turn in (1, 2):
        for label, kind in (("قبل", old), ("بعد", DailySummaryService)):
            result, times = run(kind)
            print(turn, label, "أول مرة", round(times[0], 3), "· التكرار", [round(t, 3) for t in times[1:]], flush=True)
    for party, service in (("customer", CustomerStatementService), ("supplier", SupplierStatementService)):
        end = service(db).statement(None, DAY, DAY)["end"]
        print(party, len(result["rows"][party]), "سطر · البطاقة", result["totals"][party], "· كشف الحساب", end)
        assert result["totals"][party] == end == sum(r["balance"] for r in result["rows"][party])
    start = clock()
    printed = DailySummaryPrintService(db).report(DAY)
    print("بيانات الطباعة كلها", round(clock()-start, 3))
    assert printed["totals"] == result["totals"] and printed["rows"] == result["rows"]
    print("كله مطابق")
    db.close()


if __name__ == "__main__":
    main()
