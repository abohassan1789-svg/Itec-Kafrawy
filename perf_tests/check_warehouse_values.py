"""المرحلة 9: قيمة شاشة المخازن وكارت الصنف من أسعار التكلفة — قبل وبعد على قاعدة الاختبار (كله جوه transaction بترجع).

    PYTHONUTF8=1 py -3.11 perf_tests/check_warehouse_values.py [عدد الأسعار = 2] [commit الأصلي = 9517e2a]

«قبل» بيقرا ``inv.item_costs`` (المتوسط)، و«بعد» بيقرا ``inv.stock_layers`` الوهمية، ولازم يساوي تقييم المخزون.
"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
import fake_layers  # noqa: E402
import psycopg  # noqa: E402
from check_balances_layers import valuation  # noqa: E402
from check_stock_docs import original  # noqa: E402

ROUNDS = 5


def main() -> None:
    from app.database.db import Tx
    from app.repositories.stock_ledger_repository import StockLedgerRepository

    costs = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    ref = sys.argv[2] if len(sys.argv) > 2 else "9517e2a"
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    sides = {"قبل": original("app/repositories/stock_ledger_repository.py", "StockLedgerRepository", ref)(db),
             "بعد": StockLedgerRepository(db)}
    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 180000")
        fake_layers.apply_scripts(tx, 75, 80)
        fake_layers.swap_movements(tx, costs)
        item = tx.fetch_value("SELECT item_id FROM inv.stock_layers GROUP BY item_id ORDER BY count(*) DESC, 1 LIMIT 1")
        cases = {"كارت قيمة المخزون": lambda r: r.total_value(ex=tx),
                 "قيمة كل مخزن": lambda r: r.warehouse_summary(ex=tx),
                 "كارت الصنف": lambda r: r.item_summary(item, ex=tx)}
        got = {}
        for label, call in cases.items():
            times = {side: [] for side in sides}
            for _ in range(ROUNDS):
                for side, repository in sides.items():
                    start = time.perf_counter()
                    got[label] = call(repository)
                    times[side].append((time.perf_counter() - start) * 1000)
            print(f"{label}: " + " ← ".join(f"{side} {t[0]:,.1f} أول مرة، {statistics.median(t[1:]):,.1f} بعدها"
                                            for side, t in times.items()) + " (مللي)")
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        report = valuation(db, tx, day, {})
        assert got["كارت قيمة المخزون"] == report["value"]
        by_warehouse = {w["warehouse_id"]: w["value"] for w in report["warehouses"]}
        assert {w: got["قيمة كل مخزن"][w]["value"] for w in by_warehouse} == by_warehouse
        print("الأرقام = تقييم المخزون.")
        raise psycopg.Rollback


if __name__ == "__main__":
    main()
