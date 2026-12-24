"""ترحيل حركات المخزون: محرك التكلفة المختارة قصاد محرك المتوسط القديم (tag ‏``average-cost``).

    py -3.11 perf_tests/check_chosen_cost.py [عدد الأسعار لكل صنف = 100]

كل حالة بتتعمل بالمحركين على نفس الأصناف جوه SAVEPOINT بيرجع، وكل محرك جوه transaction بترجع (مابيسيبش أثر في
erp_perf_test). المتوسط بيشتغل على بيانات قاعدة الاختبار زي ما هي، والجديد بعد ``fake_layers.build`` على نفس الحركات.
عشان المقارنة تبقى عادلة: التجهيز بيكتب كل حركة مرتين (نسخ ميتة في الجدول)، فالمتوسط بيتكتبله نفس العدد من غير تغيير،
و``VACUUM`` قبل كل محرك.
"""

from __future__ import annotations

import datetime as dt
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

import psycopg  # noqa: E402

import check_stock_docs as base  # noqa: E402
import fake_layers  # noqa: E402

ROUNDS = 5
OLD_ROUNDS = 3                 # الحفظ بتاريخ قديم ثانيتين في المرة
OLD_DAY = dt.date(2022, 6, 1)
_count = [0]
_real_execute = psycopg.Cursor.execute


def _counting(self, query, params=None, **kw):
    _count[0] += 1
    return _real_execute(self, query, params, **kw)


psycopg.Cursor.execute = _counting


def main() -> None:
    from app.services.stock_ledger_service import StockLedgerService

    costs = int(next((a for a in sys.argv[1:] if a.isdigit()), 100))
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    old_ledger = base.original("app/services/stock_ledger_service.py", "StockLedgerService", "average-cost")(
        db, repository=base.original("app/repositories/stock_ledger_repository.py", "StockLedgerRepository",
                                     "average-cost")(db))
    new_ledger = StockLedgerService(db)
    before = run_engine(db, old_ledger, old_ledger, costs)
    after = run_engine(db, new_ledger, old_ledger, costs)
    for (label, a), (_label, b) in zip(before, after):
        print(f"{label}\n     المتوسط {a[0]:.0f} ثم {a[1]:.0f} مللي ({a[2]} استعلام) ← التكلفة المختارة "
              f"{b[0]:.0f} ثم {b[1]:.0f} مللي ({b[2]} استعلام)", flush=True)
    print("اترجع:", db.fetch_value("SELECT to_regclass('inv.stock_layers') IS NULL"))
    db.close()


def run_engine(db, engine, old_ledger, costs):
    """تجهيز الأصناف للمحرك وقياس كل الحالات عليه ← ``[(الحالة، (أول مرة، بعدها، عدد الاستعلامات))]``."""
    from app.database.db import Tx
    from app.services.stock_ledger_service import StockLine

    db.execute("VACUUM inv.stock_movements")
    result = []
    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 120000")
        wh = tx.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
        counts = tx.fetch_all("SELECT item_id, count(*) AS n FROM inv.stock_movements WHERE warehouse_id = %s "
                              "AND stock_kind = 'invoice' GROUP BY 1 ORDER BY 2 DESC, 1", [wh])
        top, usual = counts[0]["item_id"], counts[len(counts) // 2]["item_id"]
        many = [r["item_id"] for r in counts[len(counts) // 2:][:50]]
        items = sorted({top, usual, *many})
        size = {r["item_id"]: r["n"] for r in counts}
        today = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        old_doc = tx.fetch_value(
            "SELECT source_id FROM inv.stock_movements WHERE item_id = %s AND source_type = 'purchase_invoice' "
            "AND movement_date < %s ORDER BY movement_date, id LIMIT 1", [top, OLD_DAY])
        doc_items = [r["item_id"] for r in tx.fetch_all(
            "SELECT DISTINCT item_id FROM inv.stock_movements WHERE source_type = 'purchase_invoice' AND source_id = %s",
            [old_doc])]
        items = sorted({*items, *doc_items})
        best: dict[int, object] = {}

        def post(ledger, doc, lines, day):
            return ledger.post(tx, doc_type=doc, source_id=1_999_999_999, source_no="PERF", movement_date=day,
                               lines=lines, allow_negative=True)

        def sale(ids, day):
            return lambda ledger: post(ledger, "sales_invoice", [
                StockLine(i, wh, -1, "invoice", unit_cost=None if ledger is old_ledger else best[i]) for i in ids], day)

        def purchase(ids, day):
            return lambda ledger: post(ledger, "purchase_invoice",
                                       [StockLine(i, wh, 7, "invoice", unit_cost="60") for i in ids], day)

        cases = [(f"بيع النهارده · صنف عادي ({size[usual]:,} حركة)", sale([usual], today)),
                 (f"بيع النهارده · أكتر صنف حركة ({size[top]:,})", sale([top], today)),
                 ("بيع النهارده · فاتورة 50 صنف", sale(many, today)),
                 ("شراء النهارده · أكتر صنف حركة", purchase([top], today)),
                 ("بيع بتاريخ 2022 · أكتر صنف حركة", sale([top], OLD_DAY)),
                 ("شراء بتاريخ 2022 · أكتر صنف حركة", purchase([top], OLD_DAY)),
                 (f"إلغاء شراء قديم ({len(doc_items)} أصناف)", lambda ledger: ledger.remove(
                     tx, doc_type="purchase_invoice", source_id=old_doc, allow_negative=True))]

        if engine is old_ledger:
            tx.execute("ALTER TABLE inv.stock_movements DISABLE TRIGGER USER")
            for _ in range(2):
                tx.execute("UPDATE inv.stock_movements SET source_no = source_no WHERE item_id = ANY(%s)", [items])
            tx.execute("ALTER TABLE inv.stock_movements ENABLE TRIGGER USER")
        else:
            prepare(tx, engine, items, costs, wh, best)
        for label, run in cases:
            times = []
            for _ in range(OLD_ROUNDS if "2022" in label or "قديم" in label else ROUNDS):
                tx.execute("SAVEPOINT one")
                _count[0], start = 0, time.perf_counter()
                run(engine)
                times.append((time.perf_counter() - start) * 1000)
                queries = _count[0]
                tx.execute("ROLLBACK TO SAVEPOINT one")
                tx.execute("RELEASE SAVEPOINT one")
            result.append((label, (times[0], statistics.median(times[1:]), queries)))
        if engine is not old_ledger:
            for label, when in (("دلوقتي", None), ("بتاريخ 2022", OLD_DAY)):
                times = []
                for _ in range(ROUNDS):
                    start = time.perf_counter()
                    rows = engine.layers(top, wh, "invoice", when, ex=tx)
                    times.append((time.perf_counter() - start) * 1000)
                print(f"قايمة الأسعار {label}: {len(rows)} سعر · {times[0]:.1f} ثم {statistics.median(times[1:]):.1f} مللي")
        raise psycopg.Rollback
    return result


def prepare(tx, ledger, items, costs, wh, best) -> None:
    """الطبقات الوهمية + إعادة حساب الأصناف بالمحرك الجديد + السعر اللي هنبيع منه لكل صنف."""
    fake_layers.apply_script(tx)
    made = fake_layers.build(tx, items, costs)
    start = time.perf_counter()
    firsts = ledger.repository.first_movement_dates(tx)
    locked = ledger.repository.lock_items(items, tx)
    for i in items:
        ledger._replay(tx, locked[i], firsts[i], _history(ledger, tx, i))
        best[i] = (tx.fetch_value("SELECT cost FROM inv.stock_layers WHERE item_id = %s AND warehouse_id = %s AND "
                                  "stock_kind = 'invoice' ORDER BY qty DESC, cost LIMIT 1", [i, wh]) or 60)
    print(f"تجهيز: {len(items)} صنف · {made['movements']:,} حركة · {costs} سعر لكل صنف · خروج أكبر من رصيد سعره "
          f"{made['over']:,} · إعادة حساب الكل {time.perf_counter() - start:.1f} ث", flush=True)
    bad = tx.fetch_value(
        "SELECT count(*) FROM (SELECT item_id, stock_kind, sum(qty) q, sum(value) v FROM inv.stock_movements "
        "WHERE item_id = ANY(%s) AND NOT is_virtual GROUP BY 1, 2) m JOIN inv.item_costs c USING (item_id, stock_kind) "
        "WHERE (c.qty, c.value) IS DISTINCT FROM (m.q, m.v)", [items])
    print("الأرصدة = الدفتر:", "✅" if not bad else f"❌ {bad}")


def _history(ledger, tx, item_id):
    from app.services.stock_ledger_service import _History

    return _History(ledger.repository.daily_qty(item_id, ex=tx))


if __name__ == "__main__":
    main()
