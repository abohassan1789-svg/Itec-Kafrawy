"""المرحلة 8: أعمار الديون وملخص اليوم قبل وبعد — نفس النتيجة بالظبط؟ وأسرع بقد إيه؟ (قراية بس).

    py -3.11 perf_tests/check_debt_reports.py [full] [aging|daily]

الأصلي = ملفات آخر commit. كل قياس على اتصال جديد (السبب في ``check_sales_purchases.py``).
ملخص اليوم الجديد بيرجّع إجمالي البطاقة وعدد فواتيرها بس، والفواتير نفسها من ``bills`` وقت فتح التفاصيل:
بنقارن الإجمالي والعدد بالأصلي، وقايمة ``bills`` بقايمة الأصلي.
"""

from __future__ import annotations

import datetime as dt
import gc
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_reconciliation import canon  # noqa: E402
from check_sales_purchases import timed  # noqa: E402
from check_stock_docs import original  # noqa: E402

D = dt.date
END, MID, EARLY, NONE = D(2026, 12, 31), D(2024, 6, 30), D(2022, 1, 5), D(2021, 1, 1)


def old_services(db):
    """الخدمتين والـ Repositories زي آخر commit."""
    old_repo = original("app/repositories/debt_aging_repository.py", "DebtAgingRepository")
    aging = original("app/services/debt_aging_service.py", "DebtAgingService")(db)
    aging.repository = old_repo(db)
    daily = original("app/services/daily_summary_service.py", "DailySummaryService")(db)
    daily.repository = original("app/repositories/daily_summary_repository.py", "DailySummaryRepository")(db)
    sys.modules["original_daily_summary_repository"].DebtAgingRepository = old_repo
    return aging, daily


def mark(value) -> str:
    """بصمة النتيجة كلها (بالقيمة وبشكل الرقم) — عشان مانشيلش نتيجتين كبار في الذاكرة وقت القياس."""
    return hashlib.sha1(repr(canon(value)).encode("utf-8")).hexdigest()


def measured(db, run, kw, digest=mark):
    """قياس على اتصال جديد وذاكرة نضيفة: النتيجة الكبيرة بتتحول لبصمة وتتشال قبل القياس اللي بعده."""
    gc.collect()
    result, took = timed(db, run, kw)
    out = digest(result)
    del result
    gc.collect()
    return out, took


def aging_cases(db, full):
    name = db.fetch_value("SELECT p.name_ar FROM party.customers p JOIN sales.sales_invoices i ON i.customer_id = p.id "
                          "GROUP BY p.id ORDER BY count(*) DESC, p.id LIMIT 1")
    no = db.fetch_value("SELECT invoice_no FROM sales.sales_invoices WHERE pay_kind = 'credit' AND status = 'posted' "
                        "ORDER BY id DESC LIMIT 1")
    out = {"الفتح العادي (العملاء)": dict(as_of=END, currency="EGP"),
           "الموردين": dict(as_of=END, currency="EGP", party="supplier")}
    more = {"العملاء من تاريخ الفاتورة": dict(as_of=END, currency="EGP", basis="invoice_date"),
            "العملاء شريحة أكتر من 90": dict(as_of=END, currency="EGP", band="older"),
            "العملاء لم يستحق": dict(as_of=MID, currency="EGP", band="future"),
            "العملاء نص 2024": dict(as_of=MID, currency="EGP"),
            "العملاء بحث باسم": dict(as_of=END, currency="EGP", keyword=name),
            "العملاء بحث برقم فاتورة": dict(as_of=END, currency="EGP", keyword=no),
            "العملاء دولار": dict(as_of=END, currency="USD"),
            "العملاء أول أسبوع": dict(as_of=EARLY, currency="EGP"),
            "العملاء قبل أي حركة": dict(as_of=NONE, currency="EGP"),
            "الموردين نص 2024 من تاريخ الفاتورة": dict(as_of=MID, currency="EGP", party="supplier", basis="invoice_date"),
            "الموردين شريحة 31–60": dict(as_of=END, currency="EGP", party="supplier", band="d60"),
            "الموردين دولار": dict(as_of=END, currency="USD", party="supplier"),
            "الموردين أول أسبوع": dict(as_of=EARLY, currency="EGP", party="supplier")}
    return out | more if full else out


def main() -> int:
    common.banner()
    full = "full" in sys.argv
    wanted = [n for n in ("aging", "daily") if n in sys.argv] or ["aging", "daily"]
    db = common.open_db()
    common.login_admin(db)
    from app.services.daily_summary_service import DailySummaryService
    from app.services.debt_aging_service import DebtAgingService

    old_aging, old_daily = old_services(db)
    new_aging, new_daily = DebtAgingService(db), DailySummaryService(db)
    out, bad = [], 0

    def note(report, label, ok, before, after, size):
        nonlocal bad
        bad += not ok
        out.append({"report": report, "case": label, "same": ok, "before": before, "after": after, "rows": size})
        print(f"  {'✅' if ok else '❌'} {label:36} قبل {before:7.2f}ث ← بعد {after:6.2f}ث · {size:,} سطر", flush=True)

    if "aging" in wanted:
        print("== أعمار الديون", flush=True)
        for label, kw in aging_cases(db, full).items():
            size = len(new_aging.report(**kw)["invoices"])           # تسخين: البيانات في الذاكرة للاتنين
            b, after = measured(db, new_aging.report, kw)
            a, before = measured(db, old_aging.report, kw)
            note("aging", label, a == b, before, after, size)
    if "daily" in wanted:
        print("== ملخص اليوم", flush=True)
        for label, day in ({"الفتح العادي (آخر 2026)": END} | ({"نص 2024": MID, "أول أسبوع": EARLY, "قبل أي حركة": NONE} if full else {})).items():
            def split(result):
                """(الملخص من غير قوايم الفواتير وعددها، {الطرف: (عدد الأطراف والفواتير، بصمة القايمة أو None)})."""
                result.pop("updated")
                counts = result.pop("counts", None)
                lists = {p: result["rows"].pop(p, None) for p in ("customer", "supplier")}
                return mark(result), {p: (counts[p] if counts else dict(parties=len({x["party_id"] for x in rows}), bills=len(rows)),
                                          None if rows is None else mark(rows)) for p, rows in lists.items()}

            new_daily.summary(day)
            b, after = measured(db, new_daily.summary, {"today": day}, split)
            a, before = measured(db, old_daily.summary, {"today": day}, split)
            ok = a[0] == b[0] and all(a[1][p][0] == b[1][p][0] for p in a[1])
            note("daily", label, ok, before, after, sum(c["bills"] for c, _ in a[1].values()))
            for party, (count, digest) in a[1].items():
                bills, took = measured(db, new_daily.bills, {"party": party, "today": day})
                note("daily", f"  تفاصيل بطاقة {'العملاء' if party == 'customer' else 'الموردين'} · {label}",
                     bills == digest, 0.0, took, count["bills"])
    (HERE / "results" / f"debt_reports_p8{'_full' if full else ''}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
