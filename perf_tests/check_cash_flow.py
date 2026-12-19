"""المرحلة 5: قائمة التدفقات النقدية قبل وبعد — نفس النتيجة بالظبط؟ وأسرع بقد إيه؟ (قراية بس).

    py -3.11 perf_tests/check_cash_flow.py [full]      # full = ومعاها 5 سنين (الأصلي بياخد دقايق)

كل قياس على اتصال جديد (السبب في ``check_sales_purchases.py``). الأعمدة الداخلية اللي ماحدش بيقراها (``INTERNAL``) اتشالت
من السطور الجديدة، فالمقارنة على الباقي.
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
INTERNAL = ("delta", "net", "gross", "preceding_amount", "available", "amount")
MONTH = dict(date_from=D(2026, 12, 1), date_to=D(2026, 12, 31))
YEAR = dict(date_from=D(2026, 1, 1), date_to=D(2026, 12, 31))
ALL = dict(date_from=D(2022, 1, 1), date_to=D(2026, 12, 31))


def same(a: dict, b: dict) -> bool:
    """النتيجتين زي بعض (بالقيمة وبشكل الرقم) من غير الأعمدة الداخلية."""
    old = [{k: v for k, v in r.items() if k not in INTERNAL} for r in a["rows"]]
    return {**a, "rows": old} == b and [repr(sorted(r.items())) for r in old] == [repr(sorted(r.items())) for r in b["rows"]]


def cases(db, new, full: bool) -> dict:
    bank = next(a["id"] for a in new.accounts() if db.fetch_value(
        "SELECT count(*) > 1000 FROM acc.journal_lines WHERE account_id = %s", [a["id"]]))
    row = db.fetch_one("SELECT e.source_no, e.description FROM acc.journal_entries e WHERE e.source_type = 'customer_receipt' "
                       "AND e.entry_date = '2026-12-10' ORDER BY e.id LIMIT 1")
    out = {"السنة (الفتح العادي)": YEAR, "السنة صفحة 40": {**YEAR, "page": 40}, "السنة آخر صفحة": {**YEAR, "page": "last"},
           "شهر": MONTH, "شهر صفحات 37 سطر": {**MONTH, "page": 9, "page_size": 37}, "صفحة مش موجودة": {**MONTH, "page": 999},
           "شهر كله (طباعة وإكسل)": {**MONTH, "page_size": None}, "السنة كلها (طباعة وإكسل)": {**YEAR, "page_size": None},
           "السنة تشغيل": {**YEAR, "activity": "op", "page": 3}, "السنة استثمار": {**YEAR, "activity": "inv"},
           "السنة قبض": {**YEAR, "direction": "in", "page": "last"}, "السنة صرف من حساب": {**YEAR, "direction": "out", "account_id": bank},
           "السنة تسويات": {**YEAR, "direction": "adjustment"}, "قبل أي حركة": dict(date_from=D(2020, 1, 1), date_to=D(2020, 12, 31)),
           "بحث رقم مستند": {**YEAR, "search": row["source_no"]}, "بحث بيان": {**YEAR, "search": row["description"]},
           "بحث كلمة": {**YEAR, "search": "تحصيل", "page": 2}, "بحث حساب مقابل": {**YEAR, "search": "العملاء"},
           "بحث من البيان للحساب": {**MONTH, "search": row["description"].split()[-1] + " "},
           "بحث مالوش نتيجة": {**YEAR, "search": "zzqq"}}
    if full:
        out |= {"5 سنين": ALL, "5 سنين صفحة 200": {**ALL, "page": 200}, "5 سنين آخر صفحة": {**ALL, "page": "last"},
                "5 سنين صرف تشغيل": {**ALL, "activity": "op", "direction": "out", "page": 7},
                "5 سنين بحث حساب مقابل": {**ALL, "search": "العملاء"}, "5 سنين بحث رقم مستند": {**ALL, "search": row["source_no"]},
                "5 سنين بحث مالوش نتيجة": {**ALL, "search": "zzqq"}}
    return out


def main() -> int:
    common.banner()
    full = "full" in sys.argv
    db = common.open_db()
    common.login_admin(db)
    from app.services.cash_flow_service import CashFlowService

    old = original("app/services/cash_flow_service.py", "CashFlowService")(
        db, repository=original("app/repositories/cash_flow_repository.py", "CashFlowRepository")(db))
    new = CashFlowService(db)
    out, bad = [], 0
    for label, kw in cases(db, new, full).items():
        if kw.get("page") == "last":
            kw = {**kw, "page": new.report(**{**kw, "page": 1})["pages"]}
        new.report(**kw)                                             # تسخين: البيانات في الذاكرة للاتنين
        b, after = timed(db, new.report, kw)
        a, before = timed(db, old.report, kw)
        ok = same(a, b)
        bad += not ok
        out.append({"case": label, "same": ok, "before": before, "after": after, "matches": a["matches"]})
        print(f"  {'✅' if ok else '❌'} {label:28} قبل {before:7.2f}ث ← بعد {after:6.2f}ث · {a['matches']:,} حركة · صفحة "
              f"{a['page']} من {a['pages']}", flush=True)
        if not ok:
            print("     ", {k: (a[k], b[k]) for k in a if k != "rows" and a[k] != b[k]}, len(a["rows"]), len(b["rows"]))
            print("     ", next(((x, y) for x, y in zip(a["rows"], b["rows"]) if repr(sorted(
                (k, v) for k, v in x.items() if k not in INTERNAL)) != repr(sorted(y.items()))), None))
    (HERE / "results" / f"cash_flow_p5{'_full' if full else ''}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
