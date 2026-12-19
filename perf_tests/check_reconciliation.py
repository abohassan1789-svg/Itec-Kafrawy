"""المرحلة 6: مطابقة حسابات الرقابة قبل وبعد — نفس النتيجة بالظبط؟ وأسرع بقد إيه؟ (قراية بس).

    py -3.11 perf_tests/check_reconciliation.py [full]     # full = ومعاها تفاصيل الحسابات وتواريخ أكتر

الأصلي كان بيرجّع مع كل حساب سطوره كلها. الجديد بيرجّع الملخص بس (``report``) والسطور بتيجي لحساب واحد
(``details``) أو للإكسل (``report(details=True)``). فالمقارنة: الملخص = الأصلي من غير السطور، والتفاصيل = الأصلي كله.
كل قياس على اتصال جديد (السبب في ``check_sales_purchases.py``).
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_sales_purchases import timed  # noqa: E402
from check_stock_docs import original  # noqa: E402

D = dt.date
DETAILS = ("lines", "movements")


def canon(value):
    """شكل واحد للمقارنة بالقيمة وبشكل الرقم، من غير ترتيب المفاتيح."""
    if isinstance(value, dict):
        return tuple(sorted((k, canon(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return [canon(v) for v in value]
    return repr(value)


def summary_of(result: dict) -> dict:
    return {**result, "rows": [{k: v for k, v in r.items() if k not in DETAILS} for r in result["rows"]]}


def without_id(result: dict) -> dict:
    return {**result, "rows": [{k: v for k, v in r.items() if k != "account_id"} for r in result["rows"]]}


def old_service(db):
    """الخدمة والـ Repository ومتوسط التكلفة زي آخر commit."""
    from app.repositories import stock_count_repository as counts

    service = original("app/services/control_reconciliation_service.py", "ControlReconciliationService")(db)
    service.repository = original("app/repositories/control_reconciliation_repository.py",
                                  "ControlReconciliationRepository")(db)
    old_costs = original("app/repositories/stock_count_repository.py", "StockCountRepository").average_costs
    new_costs = counts.StockCountRepository.average_costs

    def report(*args, **kw):
        counts.StockCountRepository.average_costs = old_costs
        try:
            return service.report(*args, **kw)
        finally:
            counts.StockCountRepository.average_costs = new_costs

    return report


def main() -> int:
    common.banner()
    full = "full" in sys.argv
    db = common.open_db()
    common.login_admin(db)
    from app.services.control_reconciliation_service import ControlReconciliationService

    new, old = ControlReconciliationService(db), old_service(db)
    end = D(2026, 12, 31)
    cases = {"الفتح العادي (كل الأقسام)": dict(day=end), "المخزون بس": dict(day=end, group="inventory"),
             "العملاء بس": dict(day=end, group="customers"), "قبل أي حركة": dict(day=D(2021, 1, 1))}
    if full:
        cases |= {"الموردين": dict(day=end, group="suppliers"), "الخزائن": dict(day=end, group="cash"),
                  "محتاج مراجعة": dict(day=end, status="issues"), "مطابق + بحث": dict(day=end, status="ok", keyword="خزينة"),
                  "نص 2024": dict(day=D(2024, 6, 30)), "أول يوم": dict(day=D(2022, 1, 2)),
                  "بحث مالوش نتيجة": dict(day=end, keyword="zzqq")}
    out, bad, kept = [], 0, None
    for label, kw in cases.items():
        new.report(**kw)                                             # تسخين: البيانات في الذاكرة للاتنين
        b, after = timed(db, new.report, kw)
        a, before = timed(db, old, kw)
        ok = canon(summary_of(a)) == canon(without_id(b))
        bad += not ok
        out.append({"case": label, "same": ok, "before": before, "after": after, "rows": a["count"]})
        print(f"  {'✅' if ok else '❌'} {label:28} قبل {before:7.2f}ث ← بعد {after:6.2f}ث · {a['count']} حساب · "
              f"محتاج مراجعة {a['issues']}", flush=True)
        if not ok:
            for x, y in zip(summary_of(a)["rows"], without_id(b)["rows"]):
                if canon(x) != canon(y):
                    print("     ", {k: (x[k], y.get(k)) for k in x if k != "balances" and canon(x[k]) != canon(y.get(k))})
        if label.startswith("الفتح"):
            kept = (a, b)
        del a, b
    if full:                                                         # تفاصيل حساب واحد = صف الأصلي كله
        a, b = kept
        picked = {}
        for index, row in enumerate(b["rows"]):
            picked.setdefault(row["kind"], index)
        for kind, index in picked.items():
            expected = canon(a["rows"][index])
            a["rows"][index] = None                                  # الذاكرة
            row, took = timed(db, new.details, dict(day=end, row=b["rows"][index]))
            ok = canon(row) == expected
            bad += not ok
            out.append({"case": f"تفاصيل {kind}", "same": ok, "after": took, "rows": len(row["lines"])})
            print(f"  {'✅' if ok else '❌'} تفاصيل {row['item'][:30]:32} {took:6.2f}ث · {len(row['lines']):,} سطر", flush=True)
            del row, expected
    (HERE / "results" / f"reconciliation_p6{'_full' if full else ''}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
