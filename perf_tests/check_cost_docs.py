"""المرتجعات والتحويل والجرد (حفظ + ترحيل + القيد + فحوص القاعدة) بسعر التكلفة المختار قصاد كود المتوسط
(tag ‏``average-cost``) — المرحلة 5 من خطة البيع بسعر التكلفة المختار.

    py -3.11 perf_tests/check_cost_docs.py [sale_return] [purchase_return] [transfer] [count] [عدد الأسعار = 100]

من غير أسماء = الأربعة ورا بعض (كل مستند في تشغيلة لوحده أقل من دقيقة).

نفس طريقة ``check_sale_cost.py``: كل طريقة جوه transaction بترجع، والطبقات الوهمية من ``fake_layers``، وفحوص آخر الـ
transaction جوه الوقت المقاس، وكل قياس مستند جديد بيرجع لوحده. المرتجعات من فاتورة أصلية بتتعمل قبل القياس.
"""

from __future__ import annotations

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
from check_sale_cost import TAG, show  # noqa: E402

ROUNDS = 5
DOCS = {"sale_return": "مرتجع بيع", "purchase_return": "مرتجع مشتريات", "transfer": "تحويل", "count": "جرد"}
FILES = {"sale": ("sales_invoice", "SalesInvoice"), "purchase": ("purchase_invoice", "PurchaseInvoice"),
         "sale_return": ("sales_return", "SalesReturn"), "purchase_return": ("purchase_return", "PurchaseReturn"),
         "transfer": ("stock_transfer", "StockTransfer"), "count": ("stock_count", "StockCount")}


def old_services(db) -> dict:
    ledger = base.original("app/services/stock_ledger_service.py", "StockLedgerService", TAG)(
        db, repository=base.original("app/repositories/stock_ledger_repository.py", "StockLedgerRepository", TAG)(db))
    return {kind: base.original(f"app/services/{file}_service.py", cls + "Service", TAG)(
        db, repository=base.original(f"app/repositories/{file}_repository.py", cls + "Repository", TAG)(db),
        ledger=ledger) for kind, (file, cls) in FILES.items()}


def new_services(db) -> dict:
    import importlib

    return {kind: getattr(importlib.import_module(f"app.services.{file}_service"), cls + "Service")(db)
            for kind, (file, cls) in FILES.items()}


def main() -> None:
    costs = int(next((a for a in sys.argv[1:] if a.isdigit()), 100))
    kinds = [k for k in DOCS if k in sys.argv[1:]] or list(DOCS)
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    before = run(db, old_services(db), None, kinds)
    after = run(db, new_services(db), costs, kinds)
    for (label, a), (_label, b) in zip(before, after):
        print(f"{label}\n     المتوسط {show(a)} ← التكلفة المختارة {show(b)}", flush=True)
    print("اترجع:", db.fetch_value("SELECT to_regclass('inv.stock_layers') IS NULL"))
    db.close()


def run(db, svc, costs: int | None, kinds: list[str]):
    """``costs`` = عدد الأسعار لكل صنف · ``None`` = كود المتوسط على البيانات زي ما هي."""
    from app.database.db import Tx

    db.execute("VACUUM inv.stock_movements")
    result = []
    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 120000")
        fake_layers.apply_scripts(tx, 75, 78)
        one = tx.fetch_value
        wh = one("SELECT id FROM inv.warehouses WHERE is_default")
        wh2 = one("SELECT id FROM inv.warehouses WHERE NOT is_default AND NOT is_virtual AND is_active ORDER BY id LIMIT 1")
        counts = tx.fetch_all(
            "SELECT m.item_id, count(*) AS n FROM inv.stock_movements m JOIN inv.items i ON i.id = m.item_id AND i.is_active "
            "WHERE m.warehouse_id = %s AND m.stock_kind = 'invoice' GROUP BY 1 ORDER BY 2 DESC, 1", [wh])
        top, usual = counts[0]["item_id"], counts[len(counts) // 2]["item_id"]
        many = [r["item_id"] for r in counts[len(counts) // 2:][:50]]
        size = {r["item_id"]: r["n"] for r in counts}
        items = sorted({top, *many})
        day = one("SELECT max(movement_date) FROM inv.stock_movements")
        customer = one("SELECT id FROM party.customers WHERE NOT is_system AND is_active ORDER BY id LIMIT 1")
        supplier = one("SELECT id FROM party.suppliers WHERE seq > 0 AND is_active ORDER BY id LIMIT 1")
        best: dict[int, Decimal] = {}
        if costs is None:
            tx.execute("ALTER TABLE inv.stock_movements DISABLE TRIGGER USER")
            for _ in range(2):
                tx.execute("UPDATE inv.stock_movements SET source_no = source_no WHERE item_id = ANY(%s)", [items])
            tx.execute("ALTER TABLE inv.stock_movements ENABLE TRIGGER USER")
        else:
            engine.prepare(tx, svc["sale"].ledger, items, costs, wh, best)

        def with_cost(item, key="layer_cost"):
            return {key: best[item]} if best else {}

        groups = {f"سطر · صنف عادي ({size[usual]:,} حركة)": [usual], f"سطر · أكتر صنف حركة ({size[top]:,})": [top],
                  "50 سطر": many}
        shared = {"warehouse_id": wh, "currency_code": "EGP"}

        def returned(ids, buying):
            """مرتجع وحدة من كل سطر في فاتورة أصلية جديدة مرحّلة."""
            party = {"supplier_id": supplier} if buying else {"customer_id": customer}
            source = svc["purchase" if buying else "sale"].save_draft(None, {
                **shared, **party, "invoice_date": day, "due_date": day,
                "lines": [{"item_id": i, "qty": "2", "unit_price": "60"} if buying else
                          {"item_id": i, "qty": "2", "unit_price": "300", **with_cost(i)} for i in ids]}, post=True)
            table = "purch.purchase_invoice_lines" if buying else "sales.sales_invoice_lines"
            rows = tx.fetch_all(f"SELECT id FROM {table} WHERE invoice_id = %s ORDER BY line_no", [source])
            return {**shared, **party, "return_date": day,
                    "lines": [{"source_line_id": r["id"], "qty": "1"} for r in rows]}

        def transfer(ids):
            return {"transfer_date": day, "from_warehouse_id": wh, "to_warehouse_id": wh2, "from_kind": "invoice",
                    "to_kind": "invoice", "lines": [{"item_id": i, "qty": "1", **with_cost(i)} for i in ids]}

        def count(ids):
            return {"count_date": day, "warehouse_id": wh, "count_type": "periodic", "lines": [
                {"item_id": i, "stock_kind": "invoice", "counted_qty": max(0, books[i] - 1), **with_cost(i, "unit_cost")}
                for i in ids]}

        books = {r["item_id"]: r["qty"] for r in tx.fetch_all(
            "SELECT item_id, sum(qty) AS qty FROM inv.stock_movements WHERE warehouse_id = %s AND stock_kind = 'invoice' "
            "AND item_id = ANY(%s) GROUP BY 1", [wh, items])}
        make = {"sale_return": lambda ids: returned(ids, False), "purchase_return": lambda ids: returned(ids, True),
                "transfer": transfer, "count": count}
        cases = [(f"{DOCS[kind]} · {text}", kind, make[kind](ids)) for kind in kinds for text, ids in groups.items()]
        tx.execute("SET CONSTRAINTS ALL IMMEDIATE")
        tx.execute("SET CONSTRAINTS ALL DEFERRED")

        def timed(label, go, rounds=ROUNDS):
            times = []
            for _ in range(rounds):
                with db.transaction():
                    engine._count[0], start = 0, time.perf_counter()
                    go()
                    times.append((time.perf_counter() - start) * 1000)
                    queries = engine._count[0]
                    raise psycopg.Rollback
            result.append((label, (times[0], statistics.median(times[1:]), queries)))

        for label, kind, data in cases:
            def post(service=svc[kind], payload=data):
                service.save_draft(None, payload, post=True)
                tx.execute("SET CONSTRAINTS ALL IMMEDIATE")
            timed("حفظ وترحيل " + label, post)
        for label, kind, data in cases:
            if label.endswith("50 سطر"):
                timed("مراجعة الشاشة " + label, lambda service=svc[kind], payload=data: service.review(payload))
        if "count" in kinds:
            timed("فتح ورقة الجرد للمخزن كله", lambda: svc["count"].sheet(wh, day), rounds=3)
        if best:
            for kind, label, go in (("sale_return", "تكاليف مرتجع البيع الحر (كل أسعار الصنف)",
                               lambda: svc["sale_return"].cost_choices(top, wh, "invoice")),
                              ("purchase_return", "تكاليف مرتجع المشتريات الحر (اللي عليها رصيد)",
                               lambda: svc["purchase_return"].cost_layers(top, wh, "invoice", day)),
                              ("count", "تكاليف توزيع فرق الجرد", lambda: svc["count"].cost_choices(top, "invoice", wh, day))):
                if kind not in kinds:
                    continue
                times = []
                for _ in range(ROUNDS):
                    start = time.perf_counter()
                    rows = go()
                    times.append((time.perf_counter() - start) * 1000)
                print(f"{label} · أكتر صنف حركة: {len(rows)} سعر · {times[0]:.1f} ثم {statistics.median(times[1:]):.1f} "
                      "مللي", flush=True)
        raise psycopg.Rollback
    return result


if __name__ == "__main__":
    main()
