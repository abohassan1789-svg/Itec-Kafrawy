"""بنود الشبكة في 1ج: الأجهزة بتستنى بعضها قد إيه وهي بتحفظ في نفس اللحظة؟

كل «جهاز» عملية لوحدها باتصالها، وكله بيتحفظ بجد ← على نسخة مؤقتة من قاعدة الاختبار بس (``perf_copy.py``):
    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_network.py --prepare      # مرة واحدة
    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_network.py --devices 1,5,20 --tag before

* ``sale`` فواتير بيع آجلة بأصناف وعملاء مختلفين ← بيتقابلوا على عدّاد الترقيم بس.
* ``expense`` مصروفات من نفس الخزنة ← بيتقابلوا على صف الخزنة، وجوه القفل بيتجمع رصيدها.
* ``expense_many`` مصروفات وكل جهاز من خزنته / بنكه ← بيتقابلوا على عدّاد الترقيم بس.
* ``receipt`` / ``payment`` سندات قبض وصرف على نفس الخزنة ← مابتقفلهاش، فبيتقابلوا على عدّاد الترقيم بس.
* ``purchase`` · ``sale_return`` · ``purchase_return`` · ``transfer`` بأصناف وأطراف مختلفين (الفواتير الأصلية قبل القياس).
``--items 3`` = كل الأجهزة على نفس 3 أصناف (بيستنوا بعض على الصنف نفسه — المهم مفيش مرفوض).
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
from dataclasses import dataclass, replace
from importlib import import_module
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

DAY = dt.date(2026, 12, 16)
RETURNS = {"sale_return": "sale", "purchase_return": "purchase"}      # المرتجع ← نوع فاتورته الأصلية


@dataclass(frozen=True)
class Doc:
    """نوع المستند: اسمه · عدّاده · جدوله وعمود رقمه وتاريخه · الـ service."""

    name: str
    counter: str
    table: str
    no: str
    day: str
    service: str                                      # الملف:الكلاس (والسندات بالنوع)

    def open(self, db):                               # noqa: ANN001, ANN201
        module, cls, *kind = self.service.split(":")
        return getattr(import_module(f"app.services.{module}"), cls)(*kind, db)


DOCS = {
    "sale": Doc("فاتورة بيع", "sales_invoice", "sales.sales_invoices", "invoice_no", "invoice_date",
                "sales_invoice_service:SalesInvoiceService"),
    "purchase": Doc("فاتورة شراء", "purchase_invoice", "purch.purchase_invoices", "invoice_no", "invoice_date",
                    "purchase_invoice_service:PurchaseInvoiceService"),
    "sale_return": Doc("مرتجع مبيعات", "sales_return", "sales.sales_returns", "return_no", "return_date",
                       "sales_return_service:SalesReturnService"),
    "purchase_return": Doc("مرتجع مشتريات", "purchase_return", "purch.purchase_returns", "return_no", "return_date",
                           "purchase_return_service:PurchaseReturnService"),
    "transfer": Doc("تحويل مخزني", "stock_transfer", "inv.stock_transfers", "transfer_no", "transfer_date",
                    "stock_transfer_service:StockTransferService"),
    "receipt": Doc("سند قبض (نفس الخزنة)", "customer_receipt", "cash.customer_receipts", "voucher_no", "voucher_date",
                   "voucher_service:VoucherService:receipt"),
    "payment": Doc("سند صرف (نفس الخزنة)", "supplier_payment", "cash.supplier_payments", "voucher_no", "voucher_date",
                   "voucher_service:VoucherService:payment"),
    "expense": Doc("مصروف (نفس الخزنة)", "expense", "exp.expenses", "expense_no", "expense_date",
                   "expense_service:ExpenseService"),
}
DOCS["expense_many"] = replace(DOCS["expense"], name="مصروف (خزن مختلفة)")
PROBE = {"commands": 0, "locked_at": None, "locked_commands": 0, "ready": False}


def instrument(rtt_ms: float) -> None:
    """في الذاكرة بس: عدّ الأوامر، وزمن الشبكة، ولحظة أخد القفل."""
    from app.database.db import Tx
    from app.repositories.expense_repository import ExpenseRepository
    from app.repositories.purchase_invoice_repository import PurchaseInvoiceRepository
    from app.repositories.purchase_return_repository import PurchaseReturnRepository
    from app.repositories.sales_invoice_repository import SalesInvoiceRepository
    from app.repositories.sales_return_repository import SalesReturnRepository
    from app.repositories.stock_transfer_repository import StockTransferRepository
    from app.repositories.voucher_repository import VoucherRepository
    if PROBE["ready"]:                                # نفس العملية بتشتغل كذا نوع
        return
    PROBE["ready"] = True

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
            if PROBE["locked_at"] is None:            # أول قفل مشترك (خزنة المصروف قبل العدّاد)
                PROBE.update(locked_at=time.perf_counter(), locked_commands=PROBE["commands"])
            return got
        return run
    for name in ("execute", "fetch_all", "fetch_one"):          # fetch_value بينادي fetch_one
        setattr(Tx, name, counted(getattr(Tx, name)))
    for repo in (SalesInvoiceRepository, PurchaseInvoiceRepository, SalesReturnRepository, PurchaseReturnRepository,
                 StockTransferRepository, VoucherRepository, ExpenseRepository):
        repo.set_status = locking(repo.set_status)
    ExpenseRepository.lock_source = locking(ExpenseRepository.lock_source)


def session(db) -> None:                              # noqa: ANN001
    from app.security.session import SESSION
    SESSION.start({**db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1"), "is_admin": True}, set())


def device(args) -> tuple:                            # noqa: ANN001
    kind, jobs, rtt, barrier = args
    db = common.open_db()
    session(db)
    svc = DOCS[kind].open(db)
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
            "suppliers": [r["id"] for r in db.fetch_all("SELECT id FROM party.suppliers WHERE is_active ORDER BY id LIMIT 500")],
            "sources": [(r["kind"], r["id"]) for r in db.fetch_all(
                "SELECT 'treasury' AS kind, id FROM cash.treasuries WHERE is_active AND currency_code = 'EGP' UNION ALL "
                "SELECT 'bank', id FROM cash.bank_accounts WHERE is_active AND currency_code = 'EGP' ORDER BY 1 DESC, 2")],
            "to_warehouse": db.fetch_value("SELECT id FROM inv.warehouses WHERE is_active AND NOT is_virtual "
                                           "AND NOT is_default ORDER BY id LIMIT 1"),
            "reasons": {"sale_return": db.fetch_value("SELECT id FROM sales.return_reasons WHERE is_active ORDER BY id LIMIT 1"),
                        "purchase_return": db.fetch_value("SELECT id FROM purch.return_reasons WHERE is_active ORDER BY id LIMIT 1")},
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


def job(ctx: dict, kind: str, n: int, each: int, qty: str = "1") -> dict:
    """بيانات حفظة رقم ``n`` (كل جهاز ``each`` حفظة ورا بعض)."""
    supplier, customer = (ctx[k][n % len(ctx[k])] for k in ("suppliers", "customers"))
    if kind.startswith("expense"):
        source, source_id = ctx["sources"][n // each % len(ctx["sources"]) if kind == "expense_many" else 0]
        return {"expense_date": DAY, "expense_type_id": ctx["type"], "source_kind": source, "alloc_mode": "none",
                ("treasury_id" if source == "treasury" else "bank_account_id"): source_id,
                "amount": f"{n % 90 + 10}", "description": "اختبار أجهزة متعددة"}
    if kind in ("receipt", "payment"):
        return {"voucher_date": DAY, "party_id": customer if kind == "receipt" else supplier, "source_kind": "treasury",
                "treasury_id": ctx["treasury"], "bank_account_id": None, "amount": "150", "description": "اختبار أجهزة"}
    items = [ctx["items"][(n * 3 + k) % len(ctx["items"])] for k in range(3)]
    warehouse = items[0]["warehouse_id"]
    if kind == "transfer":
        return {"transfer_date": DAY, "from_warehouse_id": warehouse, "to_warehouse_id": ctx["to_warehouse"],
                "from_kind": "invoice", "to_kind": "invoice", "description": "اختبار أجهزة",
                "lines": [{"item_id": i["item_id"], "qty": qty, "unit_id": None, "layer_cost": i["layer_cost"]} for i in items]}
    lines = [{**i, "qty": qty, "unit_price": "100", "tax_code_id": ctx["vat"], "stock_kind": "invoice"} for i in items]
    head = {"invoice_date": DAY, "currency_code": "EGP", "warehouse_id": warehouse, "pay_kind": "credit", "due_date": DAY,
            "stock_kind": "invoice", "lines": lines}
    return {**head, "customer_id": customer} if kind == "sale" else {**head, "supplier_id": supplier}


def device_jobs(db, ctx: dict, kind: str, first: int, each: int) -> list[dict]:      # noqa: ANN001
    """شغل جهاز واحد. المرتجعات: فاتورة أصلية بتتعمل هنا (برّه القياس) وكل مرتجع حتة من كل صنف فيها."""
    if kind not in RETURNS:
        return [job(ctx, kind, first + k, each) for k in range(each)]
    source = RETURNS[kind]
    data = job(ctx, source, first, each, qty=str(each))
    made = DOCS[source].open(db).save_draft(None, data, post=True)
    rows = db.fetch_all(f"SELECT id FROM {DOCS[source].table[:-1]}_lines WHERE invoice_id = %s ORDER BY line_no", [made])
    party = "customer_id" if source == "sale" else "supplier_id"
    return [{"return_date": DAY, "warehouse_id": data["warehouse_id"], "currency_code": "EGP", party: data[party],
             "reason_id": ctx["reasons"][kind], "lines": [{"source_line_id": r["id"], "qty": "1"} for r in rows]}
            for _ in range(each)]


def numbers(db) -> None:                              # noqa: ANN001
    """بعد الأجهزة: أرقام كل نوع في السنة متسلسلة من غير فجوات، ومفيش رقم مؤقت (0086) اتسجل."""
    for kind, doc in DOCS.items():
        if kind == "expense_many":                    # نفس جدول المصروفات
            continue
        row = db.fetch_one(
            f"SELECT s.last_no, count(v.id) AS used, count(DISTINCT v.{doc.no}) AS different FROM core.document_sequences s "
            "JOIN core.fiscal_years y ON y.id = s.fiscal_year_id AND %s BETWEEN y.start_date AND y.end_date "
            f"LEFT JOIN {doc.table} v ON v.{doc.no} IS NOT NULL AND v.{doc.day} BETWEEN y.start_date AND y.end_date "
            "WHERE s.doc_type = %s GROUP BY 1", [DAY, doc.counter]) or {"last_no": 0, "used": 0, "different": 0}
        ok = row["last_no"] == row["used"] == row["different"]
        print(f"{'✅' if ok else '❌'} {doc.counter}: العدّاد {row['last_no']:,} = مستندات {row['used']:,} = أرقام مختلفة "
              f"{row['different']:,}")
    left = db.fetch_value(
        "SELECT (SELECT count(*) FROM inv.stock_movements WHERE source_no LIKE '~%%' AND movement_date = %s) + "
        "(SELECT count(*) FROM acc.journal_entries WHERE (source_no LIKE '~%%' OR description LIKE '%%~%%') "
        "AND entry_date = %s)", [DAY, DAY])
    print(f"{'❌' if left else '✅'} أرقام مؤقتة متسجلة {left}")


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
    ap.add_argument("--kinds", default=",".join(DOCS))
    ap.add_argument("--each", type=int, default=6)
    ap.add_argument("--rtt", type=float, default=0)
    ap.add_argument("--items", type=int, default=0, help="كل الأجهزة على أول كام صنف بس (0 = أصناف مختلفة)")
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
    ctx["items"] = ctx["items"][-a.items:]            # 0 = الكل
    print(f"أصناف متاحة {len(ctx['items'])} · خزن وبنوك {len(ctx['sources'])}", flush=True)
    results, n = [], 0
    for count in map(int, a.devices.split(",")):      # الأجهزة بتفتح مرة واحدة وتمشي على الأنواع (كل نوع باتصال جديد)
        with mp.Manager() as mgr, mp.get_context("spawn").Pool(count) as pool:
            barrier = mgr.Barrier(count)
            for kind in a.kinds.split(","):
                jobs = [device_jobs(db, ctx, kind, n + i * a.each, a.each) for i in range(count)]
                n += count * a.each
                got = pool.map(device, [(kind, j, a.rtt, barrier) for j in jobs], chunksize=1)
                row = summary(kind, count, a.rtt, got)
                if row:
                    results.append(row)
    db.close()
    (HERE / "results" / f"network_{a.tag or 'run'}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    db = common.open_db()
    numbers(db)
    cash_balances(db)
    db.close()


def summary(kind: str, count: int, rtt: float, got: list) -> dict | None:
    """أرقام نوع واحد بعدد أجهزة واحد — وسطر على الشاشة."""
    rows, errors = sorted(x for g in got for x in g[0]), [e for g in got for e in g[1]]
    if not rows:
        print(f"{DOCS[kind].name} {count}: كله فشل {errors[:2]}")
        return None
    wall = max(g[3] for g in got) - min(g[2] for g in got)
    row = {"kind": kind, "devices": count, "rtt_ms": rtt, "saves": len(rows), "errors": errors,
           "avg_ms": mean(r[0] for r in rows) * 1000, "p95_ms": rows[int(len(rows) * .95) - 1][0] * 1000,
           "max_ms": rows[-1][0] * 1000, "locked_ms": median(r[1] for r in rows) * 1000,
           "commands": median(r[2] for r in rows), "locked_commands": median(r[3] for r in rows),
           "per_sec": len(rows) / wall}
    print(f"{DOCS[kind].name:20} {count:2} جهاز · شبكة {rtt} · متوسط {row['avg_ms']:.0f} · p95 {row['p95_ms']:.0f} · "
          f"أقصى {row['max_ms']:.0f} مللي · جوه القفل {row['locked_ms']:.0f} مللي و{row['locked_commands']:.0f} من "
          f"{row['commands']:.0f} أمر · {row['per_sec']:.0f}/ث · مرفوض {len(errors)} {errors[:1]}", flush=True)
    return row


if __name__ == "__main__":
    main()
