"""نفس مشكلة رفض الفواتير في المستندات التانية؟ — كذا جهاز على نفس 3 أصناف في نفس اللحظة (erp_perf_test بس).

    py -3.11 perf_tests/concurrency_docs.py --kinds purchase,purchase_return,sale_return,transfer --devices 5,20
    py -3.11 perf_tests/concurrency_docs.py --kinds sale_post_mix,sale_edit_mix --devices 5,20 --tag _after

* ``purchase`` فاتورة شراء · ``purchase_return`` / ``sale_return`` مرتجع (كل جهاز من فاتورته) · ``transfer`` تحويل.
* ``sale_post_mix``: نص الأجهزة بترحّل **مسودات محفوظة** (زرار «ترحيل») والنص التاني «حفظ + ترحيل» فواتير جديدة.
* ``sale_edit_mix``: نص الأجهزة بتعدّل مسودة وترحّلها في خطوة، والنص التاني فواتير جديدة (نفس عميلين).
قياس بس — مفيش أي تعديل في البرنامج.
"""

from __future__ import annotations

import argparse
import collections
import json
import multiprocessing as mp
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from concurrency import DAY, RESULTS  # noqa: E402

NAMES = {"purchase": "فاتورة شراء", "purchase_return": "مرتجع مشتريات", "sale_return": "مرتجع مبيعات",
         "transfer": "تحويل مخزني", "sale_post_mix": "بيع: ترحيل مسودة + جديد", "sale_edit_mix": "بيع: تعديل مسودة + جديد"}


def services(db):
    from app.services.purchase_invoice_service import PurchaseInvoiceService
    from app.services.purchase_return_service import PurchaseReturnService
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.services.sales_return_service import SalesReturnService
    from app.services.stock_transfer_service import StockTransferService
    return {"purchase": PurchaseInvoiceService(db), "purchase_return": PurchaseReturnService(db),
            "sale_return": SalesReturnService(db), "transfer": StockTransferService(db),
            "sale": SalesInvoiceService(db)}


def try_draft_locks():
    """تجربة في الذاكرة بس (مش في البرنامج): نفس ترتيب القفل للمسودة المحفوظة — العميل أول التعديل، والأصناف قبل العدّاد."""
    from app.repositories.sales_invoice_repository import SalesInvoiceRepository as Repo

    update_invoice, set_status = Repo.update_invoice, Repo.set_status

    def locked_update(self, invoice_id, data, ex, expected_version=None):
        self.customer(int(data["customer_id"]), ex=ex, for_update=True)
        return update_invoice(self, invoice_id, data, ex=ex, expected_version=expected_version)

    def locked_status(self, invoice_id, status, user_id, ex, expected_version=None):
        if status == "posted":
            ex.fetch_all("SELECT id FROM inv.items WHERE id IN (SELECT item_id FROM sales.sales_invoice_lines "
                         "WHERE invoice_id = %s) ORDER BY id FOR NO KEY UPDATE", [invoice_id])
        return set_status(self, invoice_id, status, user_id, ex=ex, expected_version=expected_version)

    Repo.update_invoice, Repo.set_status = locked_update, locked_status


def login(db, idx=0):
    for attempt in range(6):
        try:
            return common.login_admin(db)
        except Exception:  # noqa: BLE001
            if attempt == 5:
                raise
            time.sleep(0.3 * (attempt + 1) + idx * 0.05)


def device(args):
    idx, jobs, barrier, trial = args
    if trial:
        try_draft_locks()
    db = common.open_db()
    login(db, idx)
    svc = services(db)
    times, errors = [], []
    barrier.wait(timeout=300)
    started = time.time()
    for kind, action, doc_id, version, data in jobs:
        t = time.perf_counter()
        try:
            if action == "post":
                svc[kind].post(doc_id, expected_version=version)
            else:
                svc[kind].save_draft(doc_id, data, expected_version=version, post=True)
            times.append(time.perf_counter() - t)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {' '.join(str(exc).split())[:160]}")
    ended = time.time()
    db.close()
    return times, errors, started, ended


def prepare(db, svc, ctx, kind, n, each):
    """شغل كل جهاز (المسودات والفواتير الأصلية بتتعمل هنا قبل القياس)."""
    items, wh, vat = ctx["items"], ctx["wh"], ctx["vat"]

    def line(k, qty="1"):
        return {"item_id": items[k % 3], "qty": qty, "unit_price": "100", "tax_code_id": vat}

    def purchase(lines, i):
        return {"invoice_date": DAY, "supplier_id": ctx["suppliers"][i % len(ctx["suppliers"])], "warehouse_id": wh,
                "currency_code": "EGP", "due_date": DAY, "stock_kind": "invoice", "lines": lines}

    def sale(lines, i):
        return {"invoice_date": DAY, "customer_id": ctx["customers"][i % len(ctx["customers"])], "warehouse_id": wh,
                "currency_code": "EGP", "pay_kind": "credit", "due_date": DAY, "lines": lines}
    out = []
    for i in range(n):
        jobs = []
        if kind == "purchase":
            jobs = [("purchase", "save", None, None, purchase([line(i + k)], i)) for k in range(each)]
        elif kind == "transfer":
            jobs = [("transfer", "save", None, None,
                     {"transfer_date": DAY, "from_warehouse_id": wh, "to_warehouse_id": ctx["wh2"],
                      "from_kind": "invoice", "to_kind": "invoice", "description": "اختبار أجهزة",
                      "lines": [{"item_id": items[(i + k) % 3], "qty": "1", "unit_id": None}]}) for k in range(each)]
        elif kind in ("purchase_return", "sale_return"):
            buying = kind == "purchase_return"
            body = [line(k, str(each)) for k in range(3)]
            src = svc["purchase" if buying else "sale"].save_draft(
                None, purchase(body, i) if buying else sale(body, i), post=True)
            table = "purch.purchase_invoice_lines" if buying else "sales.sales_invoice_lines"
            rows = [r["id"] for r in db.fetch_all(f"SELECT id FROM {table} WHERE invoice_id = %s ORDER BY line_no", [src])]
            party = ({"supplier_id": purchase([], i)["supplier_id"], "reason_id": ctx["p_reason"]} if buying else
                     {"customer_id": sale([], i)["customer_id"], "reason_id": ctx["s_reason"]})
            jobs = [(kind, "save", None, None, {"return_date": DAY, "warehouse_id": wh, "currency_code": "EGP", **party,
                                                 "lines": [{"source_line_id": rows[(i + k) % 3], "qty": "1"}]})
                    for k in range(each)]
        else:
            for k in range(each):
                data = sale([line(i + k)], i + k)
                if i % 2:
                    jobs.append(("sale", "save", None, None, data))
                else:
                    draft = svc["sale"].save_draft(None, data)
                    version = svc["sale"].get_invoice(draft)["row_version"]
                    jobs.append(("sale", "post" if kind == "sale_post_mix" else "save", draft, version, data))
        out.append(jobs)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kinds", default="purchase,purchase_return,sale_return,transfer")
    ap.add_argument("--devices", default="5,20")
    ap.add_argument("--each", type=int, default=10)
    ap.add_argument("--tag", default="")
    ap.add_argument("--try-draft-locks", action="store_true", help="تجربة قفل المسودات في الذاكرة (مش في البرنامج)")
    a = ap.parse_args()
    common.banner()
    db = common.open_db()
    print("متصل بـ:", db.fetch_value("SELECT current_database()"), flush=True)
    login(db)
    svc = services(db)
    wh = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
    ctx = {"wh": wh, "wh2": db.fetch_value("SELECT id FROM inv.warehouses WHERE NOT is_default AND NOT is_virtual AND "
                                           "is_active ORDER BY id LIMIT 1"),
           "vat": db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'"),
           "p_reason": db.fetch_value("SELECT id FROM purch.return_reasons ORDER BY id LIMIT 1"),
           "s_reason": db.fetch_value("SELECT id FROM sales.return_reasons ORDER BY id LIMIT 1"),
           "customers": [r["id"] for r in db.fetch_all(
               "SELECT id FROM party.customers WHERE NOT is_system ORDER BY id LIMIT 2")],
           "suppliers": [r["id"] for r in db.fetch_all(
               "SELECT id FROM party.suppliers WHERE seq > 0 AND is_active ORDER BY id LIMIT 20")],
           "items": [r["item_id"] for r in db.fetch_all(
               "SELECT item_id FROM inv.stock_balances WHERE warehouse_id = %s AND stock_kind = 'invoice' "
               "ORDER BY qty DESC LIMIT 3", [wh])]}
    results = []
    for kind in a.kinds.split(","):
        for n in [int(x) for x in a.devices.split(",")]:
            jobs = prepare(db, svc, ctx, kind, n, a.each)
            mgr = mp.Manager()
            barrier = mgr.Barrier(n)
            with mp.get_context("spawn").Pool(n) as pool:
                got = pool.map(device, [(i, jobs[i], barrier, a.try_draft_locks) for i in range(n)])
            mgr.shutdown()
            wall = max(g[3] for g in got) - min(g[2] for g in got)
            times = sorted(x for g in got for x in g[0])
            errs = [e for g in got for e in g[1]]
            row = {"kind": kind, "devices": n, "total": n * a.each, "saved": len(times), "errors": len(errs),
                   "error_types": dict(collections.Counter(e.split(":")[0] for e in errs)), "error_sample": errs[:2],
                   "avg": statistics.mean(times) if times else None, "max": times[-1] if times else None, "wall": wall}
            results.append(row)
            print(f"  {NAMES[kind]:26} {n:3} جهاز · اتسجل {len(times)} من {n * a.each} · رفض {len(errs)} "
                  f"{row['error_types']} · متوسط {row['avg'] or 0:.2f}ث · أقصى {row['max'] or 0:.2f}ث · الكل {wall:.0f}ث",
                  flush=True)
            (RESULTS / f"concurrency_docs{a.tag}.json").write_text(
                json.dumps(results, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    db.close()


if __name__ == "__main__":
    main()
