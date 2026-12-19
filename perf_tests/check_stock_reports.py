"""المرحلة 7: تقييم المخزون · أرصدة مخزن · الأصناف الراكدة قبل وبعد — نفس النتيجة بالظبط؟ وأسرع بقد إيه؟ (قراية بس).

    py -3.11 perf_tests/check_stock_reports.py [full] [valuation|balances|stagnant]

الأصلي = ملفات آخر commit (ومعاها متوسط التكلفة القديم). كل قياس على اتصال جديد (السبب في ``check_sales_purchases.py``).
"""

from __future__ import annotations

import datetime as dt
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
REPORTS = {"valuation": ("stock_valuation", "StockValuation", "تقييم المخزون"),
           "balances": ("warehouse_balances", "WarehouseBalances", "أرصدة مخزن"),
           "stagnant": ("stagnant_items", "StagnantItems", "الأصناف الراكدة")}


def old_service(db, key, cls):
    """الخدمة والـ Repository ومتوسط التكلفة زي آخر commit."""
    from app.repositories import stock_count_repository as counts

    service = original(f"app/services/{key}_service.py", cls + "Service")(db)
    service.repository = original(f"app/repositories/{key}_repository.py", cls + "Repository")(db)
    old_costs = original("app/repositories/stock_count_repository.py", "StockCountRepository").average_costs
    new_costs = counts.StockCountRepository.average_costs

    def report(*args, **kw):
        counts.StockCountRepository.average_costs = old_costs
        try:
            return service.report(*args, **kw)
        finally:
            counts.StockCountRepository.average_costs = new_costs

    return report


def cases(db, name, full):
    main, branch = (db.fetch_value("SELECT id FROM inv.warehouses WHERE NOT is_virtual ORDER BY seq OFFSET %s LIMIT 1", [n])
                    for n in (0, 1))
    virtual = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_virtual ORDER BY seq LIMIT 1")
    item = db.fetch_value("SELECT item_id FROM inv.stock_movements GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    unit = db.fetch_value("SELECT unit_id FROM inv.items WHERE id = %s", [item])
    if name == "valuation":
        out = {"الفتح العادي (كل المخازن)": dict(date_to=END), "مخزن واحد": dict(date_to=END, warehouse_id=branch)}
        more = {"نص 2024": dict(date_to=MID), "صنف واحد": dict(date_to=END, item_id=item),
                "وحدة + نوع": dict(date_to=END, unit_id=unit, stock_kind="invoice"), "بيان بس": dict(date_to=END, stock_kind="statement"),
                "أول أسبوع": dict(date_to=EARLY), "قبل أي حركة": dict(date_to=NONE),
                "مخزن + صنف نص 2024": dict(date_to=MID, warehouse_id=main, item_id=item)}
    elif name == "balances":
        out = {"الفتح العادي (المخزن الرئيسي)": dict(date_to=END, warehouse_id=main), "مخزن الفرع": dict(date_to=END, warehouse_id=branch)}
        more = {"نص 2024": dict(date_to=MID, warehouse_id=main), "المخزن الوهمي": dict(date_to=END, warehouse_id=virtual),
                "صنف واحد": dict(date_to=END, warehouse_id=main, item_id=item),
                "وحدة + نوع": dict(date_to=END, warehouse_id=main, unit_id=unit, stock_kind="invoice"),
                "أول يناير": dict(date_to=D(2025, 1, 1), warehouse_id=main), "أول أسبوع": dict(date_to=EARLY, warehouse_id=branch),
                "قبل أي حركة": dict(date_to=NONE, warehouse_id=main)}
    else:
        out = {"الفتح العادي (90 يوم)": dict(date_to=END), "كل الأصناف": dict(date_to=END, limit=None)}
        more = {"30 يوم نص 2024": dict(date_to=MID, days=30, limit=None), "يوم واحد": dict(date_to=END, days=1, limit=5),
                "مخزن واحد": dict(date_to=END, warehouse_id=branch, limit=None), "المخزن الوهمي": dict(date_to=END, warehouse_id=virtual, days=1),
                "صنف واحد": dict(date_to=END, item_id=item, days=1), "لم يُصرف": dict(date_to=END, state="never", days=10, limit=None),
                "سبق صرفه + وحدة": dict(date_to=END, state="issued", unit_id=unit, days=20, limit=None),
                "نوع فاتورة": dict(date_to=MID, stock_kind="invoice", days=45), "أول أسبوع": dict(date_to=EARLY, days=1, limit=None),
                "قبل أي حركة": dict(date_to=NONE)}
    return out | more if full else out


def main() -> int:
    common.banner()
    full = "full" in sys.argv
    wanted = [n for n in REPORTS if n in sys.argv] or list(REPORTS)
    db = common.open_db()
    common.login_admin(db)
    out, bad = [], 0
    for name in wanted:
        key, cls, title = REPORTS[name]
        module = __import__(f"app.services.{key}_service", fromlist=["x"])
        new, old = getattr(module, cls + "Service")(db).report, old_service(db, key, cls)
        print("== " + title, flush=True)
        for label, kw in cases(db, name, full).items():
            new(**kw)                                                # تسخين: البيانات في الذاكرة للاتنين
            b, after = timed(db, new, kw)
            a, before = timed(db, old, kw)
            ok = canon(a) == canon(b)
            bad += not ok
            size = len(a["rows"])
            out.append({"report": name, "case": label, "same": ok, "before": before, "after": after, "rows": size})
            print(f"  {'✅' if ok else '❌'} {label:30} قبل {before:7.2f}ث ← بعد {after:6.2f}ث · {size:,} سطر", flush=True)
            if not ok:
                print("     ", {k: (a[k], b.get(k)) for k in a if k not in ("rows", "groups", "totals", "warehouses")
                             and canon(a[k]) != canon(b.get(k))})
                print("     ", next(((x, y) for x, y in zip(a["rows"], b["rows"]) if canon(x) != canon(y)), None))
    (HERE / "results" / f"stock_reports_p7{'_full' if full else ''}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
