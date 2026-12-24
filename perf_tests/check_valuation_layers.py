"""المرحلة 9: «تقييم المخزون» بسطر لكل سعر تكلفة — قبل وبعد على قاعدة الاختبار (كله جوه transaction بترجع).

    PYTHONUTF8=1 py -3.11 perf_tests/check_valuation_layers.py [عدد الأسعار = 2] [commit الأصلي = eb4cbe4]

قاعدة الاختبار حركاتها من غير أسعار ← نسخة من جدول الحركات كله (بفهارسه) كل حركة فيها على سعر من ``عدد الأسعار`` لكل
صنف، بتاخد مكان الجدول لحد الـ ROLLBACK (من غير UPDATE، فالجدول الأصلي مابيكبرش).
"""

from __future__ import annotations

import datetime as dt
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
import fake_layers  # noqa: E402
import psycopg  # noqa: E402
from check_stock_docs import original, with_average  # noqa: E402

ROUNDS = 3


def main() -> None:
    from app.database.db import Tx
    from app.repositories.stock_valuation_repository import StockValuationRepository, company_scope
    from app.services.stock_valuation_service import StockValuationService

    costs = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    ref = sys.argv[2] if len(sys.argv) > 2 else "eb4cbe4"
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    with_average(ref)
    sides = {"قبل": (original("app/repositories/stock_valuation_repository.py", "StockValuationRepository", ref)(db),
                     original("app/services/stock_valuation_service.py", "StockValuationService", ref)),
             "بعد": (StockValuationRepository(db), StockValuationService)}
    times: dict[str, dict[str, list[float]]] = {}
    shown: dict[tuple[str, str], dict] = {}

    def timed(label: str, side: str, action) -> None:
        start = time.perf_counter()
        shown[label, side] = action()
        times.setdefault(label, {}).setdefault(side, []).append(time.perf_counter() - start)

    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 180000")
        start = time.perf_counter()
        fake_layers.apply_scripts(tx, 75, 80)
        fake_layers.swap_movements(tx, costs)
        print(f"التجهيز {time.perf_counter() - start:.0f} ث · "
              f"{tx.fetch_value('SELECT count(*) FROM inv.stock_movements'):,} حركة · "
              f"{tx.fetch_value('SELECT count(*) FROM inv.stock_layers'):,} رصيد سعر", flush=True)
        tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        everything = company_scope(day)
        branch = tx.fetch_value("SELECT id FROM inv.warehouses WHERE NOT is_virtual ORDER BY seq OFFSET 1 LIMIT 1")
        item = tx.fetch_value("SELECT item_id FROM inv.stock_movements GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
        cases = {"كل المخازن + المطابقة": (everything, True), "مخزن واحد": (dict(everything, warehouse_id=branch), False),
                 "صنف واحد": (dict(everything, item_id=item), False),
                 "نص 2024": (dict(everything, date_to=dt.date(2024, 6, 30)), True),
                 "السالب فقط": (dict(everything, negative_only=True), False)}
        for n in range(ROUNDS):
            for side in (("قبل", "بعد") if n % 2 == 0 else ("بعد", "قبل")):
                repository, service = sides[side]
                for label, (scope, full) in cases.items():
                    if side == "بعد" or not scope["negative_only"]:
                        timed(label, side, lambda s=scope, f=full: service.calculate(s, repository.valuation_in(tx, s, f)))
                timed("كارت لوحة المؤشرات", side, lambda: service.calculate(*repository.current_in(tx, day)))
        company = shown["كل المخازن + المطابقة", "بعد"]
        assert company["value"] == shown["كارت لوحة المؤشرات", "بعد"]["value"] == sum(
            w["value"] for w in company["warehouses"]) == sum(
            service.calculate(s, sides["بعد"][0].valuation_in(tx, s, False))["value"] for s in (
                dict(everything, warehouse_id=w["warehouse_id"]) for w in company["warehouses"])), "المخازن ≠ الشركة"
        raise psycopg.Rollback
    for label, found in times.items():
        print(label + ": " + " ← ".join(
            f"{side} {found[side][0] * 1000:,.0f} أول مرة، {statistics.median(found[side][1:]) * 1000:,.0f} بعدها "
            f"({len(shown[label, side]['rows']):,} سطر)" for side in ("قبل", "بعد") if side in found) + " (مللي)")


if __name__ == "__main__":
    main()
