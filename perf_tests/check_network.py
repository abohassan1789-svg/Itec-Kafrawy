"""بنود الشبكة في 1ج: الأجهزة بتستنى بعضها قد إيه وهي بتحفظ في نفس اللحظة؟

كل «جهاز» عملية لوحدها باتصالها، وكله بيتحفظ بجد ← على نسخة مؤقتة من قاعدة الاختبار بس (``perf_copy.py``):
    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_network.py --prepare      # مرة واحدة
    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_network.py --devices 1,5,20 --tag before

* ``sale`` فواتير بيع آجلة بأصناف وعملاء مختلفين ← بيتقابلوا على عدّاد الترقيم بس.
* ``expense`` مصروفات من نفس الخزنة ← بيتقابلوا على صف الخزنة، وجوه القفل بيتجمع رصيدها.
* ``receipt`` سندات قبض على نفس الخزنة ← مابتقفلهاش، فبيتقابلوا على عدّاد الترقيم بس.
``--rtt 0.5`` بيزوّد نص مللي على كل أمر (زمن الشبكة)، لأن الأوامر جوه القفل بتدفعه كله.
«جوه القفل» = من أول ما الجهاز ياخد القفل المشترك لحد آخر الحفظ. القياس بيشمل المتوسط وp95 والأقصى والمرفوض.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import multiprocessing as mp
import sys
import time
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

DAY = dt.date(2026, 12, 16)
NAMES = {"sale": "فاتورة بيع", "expense": "مصروف (نفس الخزنة)", "receipt": "سند قبض (نفس الخزنة)"}
PROBE = {"commands": 0, "locked_at": None, "locked_commands": 0}


def instrument(rtt_ms: float) -> None:
    """في الذاكرة بس: عدّ الأوامر، وزمن الشبكة، ولحظة أخد القفل."""
    from app.database.db import Tx
    from app.repositories.expense_repository import ExpenseRepository
    from app.repositories.sales_invoice_repository import SalesInvoiceRepository
    from app.repositories.voucher_repository import VoucherRepository

    def counted(real):                                # noqa: ANN001, ANN202
        def run(self, query, params=None):            # noqa: ANN001, ANN202
            PROBE["commands"] += 1
            if rtt_ms:
                time.sleep(rtt_ms / 1000)
            return real(self, query, params)
        return run

    def locking(real):                                # noqa: ANN001, ANN202
        def run(*args, **kwargs):                     # noqa: ANN002, ANN003, ANN202
            got = real(*args, **kwargs)
            PROBE.update(locked_at=time.perf_counter(), locked_commands=PROBE["commands"])
            return got
        return run
    for name in ("execute", "fetch_all", "fetch_one"):          # fetch_value بينادي fetch_one
        setattr(Tx, name, counted(getattr(Tx, name)))
    SalesInvoiceRepository.set_status = locking(SalesInvoiceRepository.set_status)
    VoucherRepository.set_status = locking(VoucherRepository.set_status)
    ExpenseRepository.lock_source = locking(ExpenseRepository.lock_source)


def session(db) -> None:                              # noqa: ANN001
    from app.security.session import SESSION
    SESSION.start({**db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1"), "is_admin": True}, set())


def device(args) -> tuple:                            # noqa: ANN001
    kind, jobs, rtt, barrier = args
    db = common.open_db()
    session(db)
    from app.services.expense_service import ExpenseService
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.services.voucher_service import VoucherService
    svc = {"sale": SalesInvoiceService, "expense": ExpenseService, "receipt": lambda d: VoucherService("receipt", d)}[kind](db)
    instrument(rtt)
    out, errors = [], []
    barrier.wait(timeout=120)
    began = time.time()
    for data in jobs:
        PROBE.update(commands=0, locked_at=None)
        start = time.perf_counter()
        try:
            svc.save_draft(None, data, post=True)
            end = time.perf_counter()
            out.append((end - start, end - PROBE["locked_at"], PROBE["commands"],
                        PROBE["commands"] - PROBE["locked_commands"]))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {' '.join(str(exc).split())[:160]}")
    ended = time.time()
    db.close()
    return out, errors, began, ended


def context(db) -> dict:                              # noqa: ANN001
    """عملاء وأصناف مختلفين لكل حفظ، وكل صنف بأول سعر تكلفة متاح ليه."""
    from app.services.stock_ledger_service import StockLedgerService
    places = [(r["item_id"], r["warehouse_id"], "invoice") for r in db.fetch_all(
        "SELECT b.item_id, b.warehouse_id FROM inv.stock_balances b JOIN inv.warehouses w ON w.id = b.warehouse_id "
        "AND NOT w.is_virtual JOIN inv.items i ON i.id = b.item_id AND i.is_active WHERE b.qty >= 50 "
        "AND b.stock_kind = 'invoice' AND EXISTS (SELECT 1 FROM inv.stock_layers s WHERE s.item_id = b.item_id "
        "AND s.warehouse_id = b.warehouse_id) ORDER BY b.item_id, b.warehouse_id")]
    layers = StockLedgerService(db).layers_many(places, DAY)
    items = {}
    for place in places:                              # الصنف مرة واحدة ← مفيش جهازين على نفس الصنف
        good = [x for x in layers.get(place, []) if x["qty"] >= 30]
        if good:
            items.setdefault(place[0], {"item_id": place[0], "warehouse_id": place[1], "layer_cost": good[0]["cost"]})
    return {"items": list(items.values()),
            "customers": [r["id"] for r in db.fetch_all("SELECT id FROM party.customers WHERE NOT is_system "
                                                        "AND is_active ORDER BY id LIMIT 500")],
            "vat": db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'"),
            "treasury": db.fetch_value("SELECT id FROM cash.treasuries ORDER BY seq LIMIT 1"),
            "type": db.fetch_value("SELECT id FROM exp.expense_types t WHERE is_active AND NOT EXISTS (SELECT 1 FROM "
                                   "exp.expense_types c WHERE c.parent_id = t.id) ORDER BY id LIMIT 1")}


def prepare(db) -> None:                              # noqa: ANN001
    """أسعار تكلفة وهمية لـ 400 صنف على النسخة (20 جهاز × 6 فواتير × 3 أصناف من غير تكرار)."""
    import check_chosen_cost
    from app.services.stock_ledger_service import StockLedgerService
    wh = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
    items = sorted(r["item_id"] for r in db.fetch_all(
        "SELECT b.item_id FROM inv.stock_balances b JOIN inv.items i ON i.id = b.item_id AND i.is_active "
        "WHERE b.warehouse_id = %s AND b.stock_kind = 'invoice' AND b.qty >= 200 ORDER BY md5(b.item_id::text) LIMIT 400", [wh]))
    with db.atomic() as tx:
        tx.execute("SET LOCAL statement_timeout = 0")
        check_chosen_cost.prepare(tx, StockLedgerService(db), items, 5, wh, {})
    db.execute("SET statement_timeout = 0")
    for table in ("inv.stock_movements", "inv.stock_layers", "acc.journal_lines", "acc.journal_entries"):
        db.execute(f"VACUUM ANALYZE {table}")


def job(ctx: dict, kind: str, n: int) -> dict:
    if kind == "expense":
        return {"expense_date": DAY, "expense_type_id": ctx["type"], "source_kind": "treasury", "alloc_mode": "none",
                "treasury_id": ctx["treasury"], "amount": f"{n % 90 + 10}", "description": "اختبار أجهزة متعددة"}
    if kind == "receipt":
        return {"voucher_date": DAY, "party_id": ctx["customers"][n % len(ctx["customers"])], "source_kind": "treasury",
                "treasury_id": ctx["treasury"], "bank_account_id": None, "amount": "150", "description": "اختبار أجهزة"}
    lines = [{**ctx["items"][(n * 3 + k) % len(ctx["items"])], "qty": "1", "unit_price": "100", "tax_code_id": ctx["vat"],
              "stock_kind": "invoice"} for k in range(3)]
    return {"invoice_date": DAY, "customer_id": ctx["customers"][n % len(ctx["customers"])], "currency_code": "EGP",
            "warehouse_id": lines[0]["warehouse_id"], "pay_kind": "credit", "due_date": DAY, "lines": lines}


def numbers(db) -> None:                              # noqa: ANN001
    """بعد الأجهزة: أرقام فواتير السنة متسلسلة من غير فجوات، ومفيش رقم مؤقت (0086) اتسجل."""
    row = db.fetch_one(
        "SELECT s.last_no, count(v.id) AS used, count(DISTINCT v.invoice_no) AS different FROM core.document_sequences s "
        "JOIN core.fiscal_years y ON y.id = s.fiscal_year_id AND %s BETWEEN y.start_date AND y.end_date "
        "LEFT JOIN sales.sales_invoices v ON v.invoice_no IS NOT NULL AND v.invoice_date BETWEEN y.start_date AND y.end_date "
        "WHERE s.doc_type = 'sales_invoice' GROUP BY 1", [DAY])
    left = db.fetch_value(
        "SELECT (SELECT count(*) FROM inv.stock_movements WHERE source_no LIKE '~%%' AND movement_date = %s) + "
        "(SELECT count(*) FROM acc.journal_entries WHERE (source_no LIKE '~%%' OR description LIKE '%%~%%') "
        "AND entry_date = %s)", [DAY, DAY])
    ok = row["last_no"] == row["used"] == row["different"] and not left
    print(f"{'✅' if ok else '❌'} العدّاد {row['last_no']:,} = فواتير {row['used']:,} = أرقام مختلفة {row['different']:,} · "
          f"أرقام مؤقتة متسجلة {left}")


def cash_balances(db) -> None:                        # noqa: ANN001
    """رصيد كل خزنة وبنك الجاهز (0087) = جمع دفتر اليومية، بالجنيه وبالعملة."""
    from tests.helpers import cash_balance_gaps
    if not db.fetch_value("SELECT to_regclass('acc.cash_balance_moves') IS NOT NULL"):
        return
    gaps = cash_balance_gaps(db)
    most = db.fetch_value("SELECT max(n) FROM (SELECT count(*) AS n FROM acc.cash_balance_moves GROUP BY account_id) x")
    print(f"{'❌ ' + str(gaps[:3]) if gaps else '✅ الأرصدة الجاهزة = دفتر اليومية'} · أكتر حساب عليه {most} سطر")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--devices", default="1,5,20")
    ap.add_argument("--kinds", default="sale,expense")
    ap.add_argument("--each", type=int, default=6)
    ap.add_argument("--rtt", type=float, default=0)
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    if common.TEST_DB == "erp_perf_test":
        sys.exit("وقف: السكريبت بيحفظ بجد — شغّله على النسخة (ITEC_PERF_DB=erp_perf_copy).")
    common.banner()
    db = common.open_db()
    session(db)
    if a.prepare:
        return prepare(db)
    ctx = context(db)
    db.close()
    print(f"أصناف متاحة {len(ctx['items'])}", flush=True)
    results, n = [], 0
    for kind in a.kinds.split(","):
        for count in map(int, a.devices.split(",")):
            jobs = [[job(ctx, kind, n + i * a.each + k) for k in range(a.each)] for i in range(count)]
            n += count * a.each
            with mp.Manager() as mgr, mp.get_context("spawn").Pool(count) as pool:
                barrier = mgr.Barrier(count)
                got = pool.map(device, [(kind, j, a.rtt, barrier) for j in jobs], chunksize=1)
            rows = sorted(x for g in got for x in g[0])
            errors = [e for g in got for e in g[1]]
            if not rows:
                print(f"{NAMES[kind]} {count}: كله فشل {errors[:2]}")
                continue
            wall = max(g[3] for g in got) - min(g[2] for g in got)
            row = {"kind": kind, "devices": count, "rtt_ms": a.rtt, "saves": len(rows), "errors": errors,
                   "avg_ms": mean(r[0] for r in rows) * 1000, "p95_ms": rows[int(len(rows) * .95) - 1][0] * 1000,
                   "max_ms": rows[-1][0] * 1000, "locked_ms": median(r[1] for r in rows) * 1000,
                   "commands": median(r[2] for r in rows), "locked_commands": median(r[3] for r in rows),
                   "per_sec": len(rows) / wall}
            results.append(row)
            print(f"{NAMES[kind]:20} {count:2} جهاز · شبكة {a.rtt} · متوسط {row['avg_ms']:.0f} · p95 {row['p95_ms']:.0f} · "
                  f"أقصى {row['max_ms']:.0f} مللي · جوه القفل {row['locked_ms']:.0f} مللي و{row['locked_commands']:.0f} من "
                  f"{row['commands']:.0f} أمر · {row['per_sec']:.0f}/ث · مرفوض {len(errors)} {errors[:1]}", flush=True)
    (HERE / "results" / f"network_{a.tag or 'run'}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    db = common.open_db()
    numbers(db)
    cash_balances(db)
    db.close()


if __name__ == "__main__":
    main()
