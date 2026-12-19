"""اختبار أجهزة متعددة في نفس اللحظة (على erp_perf_test بس).

    py -3.11 perf_tests/concurrency.py --devices 1,5,10,20 --each 10

كل «جهاز» = عملية لوحدها باتصال لوحده، وكلهم بيبدأوا في نفس اللحظة (Barrier):
* سند قبض على **نفس الخزنة الرئيسية** (أسوأ حالة: كل الكاشيرات على خزنة واحدة).
* فاتورة بيع آجلة (عملاء مختلفين — بيتقابلوا على عدّاد الترقيم).
بيقيس زمن كل حفظ (المتوسط · p95 · الأقصى) وعدد اللي فشلوا.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import multiprocessing as mp
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

DAY = dt.date(2026, 12, 16)
RESULTS = HERE / "results"


def device(args):
    idx, kind, each, barrier, ctx = args
    db = common.open_db()
    if ctx.get("late"):
        import fix_numbering

        fix_numbering.patch()
    for attempt in range(6):          # 20 جهاز بيعملوا مزامنة الصلاحيات مع بعض ← ممكن deadlock عابر
        try:
            common.login_admin(db)
            break
        except Exception:  # noqa: BLE001
            if attempt == 5:
                raise
            time.sleep(0.3 * (attempt + 1) + idx * 0.05)
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.services.voucher_service import VoucherService

    out, errors = [], []
    svc = VoucherService("receipt", db) if kind == "receipt" else SalesInvoiceService(db)
    barrier.wait(timeout=300)   # لو جهاز وقع قبل البداية مانفضلش مستنيين للأبد
    started = time.time()
    for n in range(each):
        if kind == "receipt":
            data = {"voucher_date": DAY, "party_id": ctx["customers"][(idx * each + n) % len(ctx["customers"])],
                    "source_kind": "treasury", "treasury_id": ctx["treasury"], "bank_account_id": None,
                    "amount": "150.00", "description": "اختبار أجهزة متعددة"}
        else:
            it = ctx["items"][(idx * each + n) % len(ctx["items"])]
            data = {"invoice_date": DAY, "customer_id": ctx["customers"][(idx * 7 + n) % len(ctx["customers"])],
                    "warehouse_id": it["warehouse_id"], "currency_code": "EGP", "pay_kind": "credit",
                    "due_date": DAY, "lines": [{"item_id": it["item_id"], "qty": "1", "unit_price": "100",
                                                 "tax_code_id": ctx["vat"]}]}
        t = time.perf_counter()
        try:
            svc.save_draft(None, data, post=True)
            out.append(time.perf_counter() - t)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {str(exc)[:120]}")
    ended = time.time()
    db.close()
    return out, errors, started, ended


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--devices", default="1,5,10,20")
    ap.add_argument("--each", type=int, default=10)
    ap.add_argument("--kinds", default="receipt,sale")
    ap.add_argument("--hot", action="store_true", help="أصعب حالة: كل الأجهزة على نفس 3 أصناف و2 عملاء")
    ap.add_argument("--late-number", action="store_true", help="تجربة الحل (fix_numbering.py)")
    ap.add_argument("--tag", default="", help="اسم إضافي لملف النتيجة (قبل / بعد)")
    a = ap.parse_args()
    common.banner()
    db = common.open_db()
    print("متصل بـ:", db.fetch_value("SELECT current_database()"), flush=True)
    common.login_admin(db)
    ctx = {"late": a.late_number, "treasury": db.fetch_value("SELECT id FROM cash.treasuries ORDER BY seq LIMIT 1"),
           "vat": db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'"),
           "customers": [r["id"] for r in db.fetch_all(
               "SELECT id FROM party.customers WHERE NOT is_system ORDER BY id LIMIT 500")],
           "items": db.fetch_all("SELECT item_id, warehouse_id FROM inv.stock_balances WHERE qty >= 50 "
                                 "AND stock_kind = 'invoice' ORDER BY qty DESC LIMIT 400")}
    if a.hot:
        ctx["customers"], ctx["items"] = ctx["customers"][:2], ctx["items"][:3]
    lines = db.fetch_value("SELECT count(*) FROM acc.journal_lines l JOIN cash.treasuries t ON t.account_id = "
                           "l.account_id WHERE t.id = %s", [ctx["treasury"]])
    db.close()
    results = []
    for kind in a.kinds.split(","):
        for n in [int(x) for x in a.devices.split(",")]:
            mgr = mp.Manager()
            barrier = mgr.Barrier(n)
            with mp.get_context("spawn").Pool(n) as pool:
                got = pool.map(device, [(i, kind, a.each, barrier, ctx) for i in range(n)])
            # الوقت من لحظة البداية المشتركة لحد آخر جهاز خلص (من غير وقت تشغيل العمليات نفسها)
            wall = max(g[3] for g in got) - min(g[2] for g in got)
            times = sorted(x for g in got for x in g[0])
            errs = [err for g in got for err in g[1]]
            row = {"kind": kind, "devices": n, "saves": len(times), "errors": len(errs),
                   "error_sample": errs[:2], "avg": statistics.mean(times) if times else None,
                   "p95": times[int(len(times) * 0.95) - 1] if times else None,
                   "max": times[-1] if times else None, "wall": wall,
                   "per_sec": len(times) / wall if wall else None, "treasury_lines": lines}
            results.append(row)
            label = "سند قبض (نفس الخزنة)" if kind == "receipt" else "فاتورة بيع"
            if times:
                print(f"  {label:22} {n:3} جهاز · متوسط {row['avg']:.3f}ث · p95 {row['p95']:.3f}ث · أقصى "
                      f"{row['max']:.3f}ث · {row['per_sec']:.1f} مستند/ث · فشل {len(errs)} {errs[:1]}", flush=True)
            else:
                print(f"  {label:22} {n:3} جهاز · كله فشل: {errs[:2]}", flush=True)
            mgr.shutdown()
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / ("concurrency" + ("_hot" if a.hot else "") + ("_late" if a.late_number else "") + a.tag + ".json")).write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str),
                                              encoding="utf-8")


if __name__ == "__main__":
    main()
