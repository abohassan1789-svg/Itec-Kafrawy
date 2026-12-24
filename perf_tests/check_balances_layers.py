"""المرحلة 9: «أرصدة مخزن» بقيمة أسعار التكلفة — قبل وبعد على قاعدة الاختبار (كله جوه transaction بترجع).

    PYTHONUTF8=1 py -3.11 perf_tests/check_balances_layers.py [عدد الأسعار = 2] [commit الأصلي = 7f7372a]

نفس تجهيز ``check_valuation_layers.py``، والقيمة بعد التعديل لازم تساوي تقييم المخزون لنفس المخزن واليوم.
"""

from __future__ import annotations

import datetime as dt
import statistics
import sys
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
import fake_layers  # noqa: E402
import psycopg  # noqa: E402
from check_stock_docs import original  # noqa: E402

ROUNDS = 3


def main() -> None:
    from app.database.db import Tx
    from app.repositories.stock_valuation_repository import StockValuationRepository, company_scope
    from app.repositories.warehouse_balances_repository import WarehouseBalancesRepository
    from app.services.stock_valuation_service import StockValuationService
    from app.services.warehouse_balances_service import WarehouseBalancesService

    costs = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    ref = sys.argv[2] if len(sys.argv) > 2 else "7f7372a"
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    before = original("app/services/warehouse_balances_service.py", "WarehouseBalancesService", ref)(db)
    before.repository = original("app/repositories/warehouse_balances_repository.py", "WarehouseBalancesRepository", ref)(db)
    after = WarehouseBalancesService(db)
    assert isinstance(after.repository, WarehouseBalancesRepository)
    sides = {"قبل": before, "بعد": after}
    times: dict[str, dict[str, list[float]]] = {}
    shown: dict[tuple[str, str], dict] = {}
    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 180000")
        fake_layers.apply_scripts(tx, 75, 80)
        fake_layers.swap_movements(tx, costs)
        execute = tx.execute

        @contextmanager
        def inside():
            """الشاشة بتفتح transaction قراية لوحدها: هنا جوه نفس الـ transaction عشان تشوف الأسعار الوهمية."""
            yield tx

        db.atomic = inside
        tx.execute = lambda q, p=None: 0 if "ISOLATION LEVEL" in str(q) else execute(q, p)
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        main_wh = tx.fetch_value("SELECT warehouse_id FROM inv.stock_movements WHERE NOT is_virtual "
                                 "GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
        item = tx.fetch_value("SELECT item_id FROM inv.stock_movements GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
        cases = {"أكبر مخزن": (day, dict(warehouse_id=main_wh)),
                 "صنف واحد": (day, dict(warehouse_id=main_wh, item_id=item)),
                 "نص 2024": (dt.date(2024, 6, 30), dict(warehouse_id=main_wh))}
        for n in range(ROUNDS):
            for side in (("قبل", "بعد") if n % 2 == 0 else ("بعد", "قبل")):
                for label, (when, filters) in cases.items():
                    start = time.perf_counter()
                    shown[label, side] = sides[side].report(when, **filters)
                    times.setdefault(label, {}).setdefault(side, []).append(time.perf_counter() - start)
        valuation = StockValuationRepository(db)
        for label, (when, filters) in cases.items():
            ref_value = StockValuationService.calculate(
                {}, valuation.valuation_in(tx, dict(company_scope(when), **filters), False))["value"]
            assert sum(t["value"] for t in shown[label, "بعد"]["totals"]) == ref_value, label
        raise psycopg.Rollback
    for label, found in times.items():
        rows = shown[label, "بعد"]["rows"]
        layers = sum(len(r[k + "_costs"]) for r in rows for k in ("invoice", "statement"))
        print(f"{label} ({len(rows):,} صنف · {layers:,} سعر): " + " ← ".join(
            f"{side} {found[side][0] * 1000:,.0f} أول مرة، {statistics.median(found[side][1:]) * 1000:,.0f} بعدها"
            for side in ("قبل", "بعد")) + " (مللي)")


if __name__ == "__main__":
    main()
