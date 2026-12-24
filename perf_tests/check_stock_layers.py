"""أرصدة أسعار التكلفة (0079): قراية القايمة والحفظ لأكتر صنف حركة وعليه 100 سعر.

    py -3.11 perf_tests/check_stock_layers.py

السكريبت والطبقات الوهمية جوه transaction واحدة بترجع (مابيسيبش أثر في erp_perf_test).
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

COSTS = 100
ROUNDS = 5


def timed(label, fn, rounds=ROUNDS):
    times = []
    for _ in range(rounds):
        start = time.perf_counter()
        result = fn()
        times.append((time.perf_counter() - start) * 1000)
    print(f"{label}: أول مرة {times[0]:.1f} مللي · بعدها {statistics.median(times[1:] or times):.1f} مللي", flush=True)
    return result


def main() -> None:
    from app.config.paths import resource_root
    from app.database.db import Tx
    from app.repositories.stock_layer_repository import StockLayerRepository
    from app.repositories.stock_ledger_repository import StockLedgerRepository
    from app.services.stock_ledger_service import StockLedgerService, StockLine

    common.banner()
    db = common.open_db()
    common.login_admin(db)
    script = resource_root() / "app/database/migrations/0079_stock_layers.sql"
    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 60000")
        top = tx.fetch_one("SELECT item_id, warehouse_id, stock_kind, count(*) AS n FROM inv.stock_movements "
                           "WHERE NOT is_virtual GROUP BY 1, 2, 3 ORDER BY 4 DESC LIMIT 1")
        item, wh, kind = top["item_id"], top["warehouse_id"], top["stock_kind"]
        print(f"أكتر صنف حركة: {top['n']:,} حركة في المخزن · كل الحركات "
              f"{tx.fetch_value('SELECT count(*) FROM inv.stock_movements'):,}")
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        ledger = StockLedgerService(db)
        serial = [1_999_000_000]

        def buy():
            serial[0] += 1
            ledger.post(tx, doc_type="purchase_invoice", source_id=serial[0], source_no="PERF", movement_date=day,
                        lines=[StockLine(item, wh, 7, kind, unit_cost="12.345678")], allow_negative=True)

        if not tx.fetch_value("SELECT to_regclass('inv.stock_layers') IS NOT NULL"):
            timed("سكريبت 0079", lambda: tx.execute(script.read_text(encoding="utf-8")), rounds=1)
        tx.execute("ALTER TABLE inv.stock_movements DISABLE TRIGGER USER")
        tx.execute("UPDATE inv.stock_movements SET layer_cost = 50 + id %% %s WHERE item_id = %s AND NOT is_virtual",
                   [COSTS, item])
        tx.execute("ALTER TABLE inv.stock_movements ENABLE TRIGGER USER")
        repo, layers = StockLedgerRepository(db), StockLayerRepository(db)
        timed("تحديث أرصدة الصنف كلها مع كل حفظ", lambda: repo.refresh_balances(item, tx))
        timed("منها أسعار التكلفة بس (القراية من الدفتر)", lambda: tx.fetch_all(
            "SELECT warehouse_id, stock_kind, layer_cost, sum(qty) FROM inv.stock_movements WHERE item_id = %s "
            "AND layer_cost IS NOT NULL GROUP BY 1, 2, 3 HAVING sum(qty) <> 0", [item]))
        timed("ترحيل شراء للصنف ده", buy)
        rows = timed("قايمة الأسعار دلوقتي", lambda: layers.layers(item, wh, kind, ex=tx))
        print(f"  {len(rows)} سعر عليه رصيد من {COSTS}")
        for label, when in (("آخر يوم", day), ("يوم قديم (2022)", dt.date(2022, 6, 1))):
            timed(f"القايمة بتاريخ {label}", lambda when=when: layers.layers(item, wh, kind, when, ex=tx))
        raise psycopg.Rollback
    print("اترجع:", db.fetch_value("SELECT to_regclass('inv.stock_layers') IS NULL"))
    db.close()


if __name__ == "__main__":
    main()
