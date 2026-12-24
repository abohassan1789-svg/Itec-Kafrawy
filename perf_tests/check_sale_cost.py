"""فاتورة البيع كاملة (حفظ + ترحيل + القيد + فحوص القاعدة) بسعر التكلفة المختار قصاد كود المتوسط (tag ‏``average-cost``).

    py -3.11 perf_tests/check_sale_cost.py [عدد الأسعار لكل صنف = 100]

نفس طريقة ``check_chosen_cost.py``: كل طريقة جوه transaction بترجع، والطبقات الوهمية من ``fake_layers``، والمتوسط
بيتكتبله نفس عدد النسخ الميتة، و``VACUUM`` قبل كل طريقة. فحوص آخر الـ transaction بتتنفّذ جوه الوقت المقاس. كل قياس
فاتورة جديدة بترجع لوحدها.
"""

from __future__ import annotations

import datetime as dt
import statistics
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

import psycopg  # noqa: E402

import check_chosen_cost as engine  # noqa: E402
import check_stock_docs as base  # noqa: E402
import fake_layers  # noqa: E402

ROUNDS = 7
TAG = "average-cost"


def main() -> None:
    from app.services.sales_invoice_service import SalesInvoiceService

    costs = int(next((a for a in sys.argv[1:] if a.isdigit()), 100))
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    old_ledger = base.original("app/services/stock_ledger_service.py", "StockLedgerService", TAG)(
        db, repository=base.original("app/repositories/stock_ledger_repository.py", "StockLedgerRepository", TAG)(db))
    old = base.original("app/services/sales_invoice_service.py", "SalesInvoiceService", TAG)(
        db, repository=base.original("app/repositories/sales_invoice_repository.py", "SalesInvoiceRepository", TAG)(db),
        ledger=old_ledger)
    before = run(db, old, None)
    after = run(db, SalesInvoiceService(db), costs)
    for (label, a), (_label, b) in zip(before, after):
        print(f"{label}\n     المتوسط {show(a)} ← التكلفة المختارة {show(b)}", flush=True)
    print("اترجع:", db.fetch_value("SELECT to_regclass('inv.stock_layers') IS NULL"))
    db.close()


def show(result) -> str:
    first, usual, queries = result
    return f"{first:.0f} ثم {usual:.0f} مللي ({queries} استعلام)"


def run(db, service, costs: int | None):
    """``costs`` = عدد الأسعار لكل صنف · ``None`` = كود المتوسط على البيانات زي ما هي."""
    from app.database.db import Tx

    db.execute("VACUUM inv.stock_movements")
    result = []
    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 120000")
        fake_layers.apply_scripts(tx, 75, 78)           # محرك القيود في الكودين محتاج أعمدة مهندسين المبيعات
        wh = tx.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
        counts = tx.fetch_all(
            "SELECT m.item_id, count(*) AS n FROM inv.stock_movements m JOIN inv.items i ON i.id = m.item_id AND i.is_active "
            "WHERE m.warehouse_id = %s AND m.stock_kind = 'invoice' GROUP BY 1 ORDER BY 2 DESC, 1", [wh])
        top, usual = counts[0]["item_id"], counts[len(counts) // 2]["item_id"]
        many = [r["item_id"] for r in counts[len(counts) // 2:][:50]]
        size = {r["item_id"]: r["n"] for r in counts}
        items = sorted({top, *many})
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        customer = tx.fetch_value("SELECT id FROM party.customers WHERE NOT is_system AND is_active ORDER BY id LIMIT 1")
        vat = tx.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
        best: dict[int, Decimal] = {}
        if costs is None:
            tx.execute("ALTER TABLE inv.stock_movements DISABLE TRIGGER USER")
            for _ in range(2):
                tx.execute("UPDATE inv.stock_movements SET source_no = source_no WHERE item_id = ANY(%s)", [items])
            tx.execute("ALTER TABLE inv.stock_movements ENABLE TRIGGER USER")
        else:
            engine.prepare(tx, service.ledger, items, costs, wh, best)

        def invoice(ids):
            return {"invoice_date": day, "customer_id": customer, "warehouse_id": wh, "currency_code": "EGP",
                    "due_date": day, "lines": [{"item_id": i, "qty": "1", "unit_price": "300", "tax_code_id": vat}
                                               | ({"layer_cost": best[i]} if best else {}) for i in ids]}

        def post(ids):
            data = invoice(ids)

            def go():
                service.save_draft(None, data, post=True)
                tx.execute("SET CONSTRAINTS ALL IMMEDIATE")
            return go

        cases = [(f"حفظ وترحيل · سطر واحد · صنف عادي ({size[usual]:,} حركة)", post([usual])),
                 (f"حفظ وترحيل · سطر واحد · أكتر صنف حركة ({size[top]:,})", post([top])),
                 ("حفظ وترحيل · 50 سطر", post(many)),
                 ("مراجعة الشاشة · سطر واحد · أكتر صنف حركة", lambda: service.review(invoice([top]))),
                 ("مراجعة الشاشة · 50 سطر", lambda: service.review(invoice(many)))]
        for label, go in cases:
            times = []
            for _ in range(ROUNDS):
                with db.transaction():
                    engine._count[0], start = 0, time.perf_counter()
                    go()
                    times.append((time.perf_counter() - start) * 1000)
                    queries = engine._count[0]
                    raise psycopg.Rollback
            result.append((label, (times[0], statistics.median(times[1:]), queries)))
        if best:
            for label, item, when in ((f"أكتر صنف حركة ({costs} سعر)", top, day), ("صنف عادي", usual, day),
                                      ("أكتر صنف حركة بتاريخ 2022", top, dt.date(2022, 6, 1))):
                times = []
                for _ in range(ROUNDS):
                    start = time.perf_counter()
                    rows = service.cost_layers(item, wh, "invoice", when)
                    times.append((time.perf_counter() - start) * 1000)
                print(f"قايمة «سعر التكلفة» · {label}: {len(rows)} سعر · {times[0]:.1f} ثم "
                      f"{statistics.median(times[1:]):.1f} مللي", flush=True)
        raise psycopg.Rollback
    return result


if __name__ == "__main__":
    main()
