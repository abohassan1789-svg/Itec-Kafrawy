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
from check_stock_docs import original, with_average  # noqa: E402

ROUNDS = 3


def compare(key, cls, ref, make_cases, check):
    """الخدمة ``key`` من ``ref`` ومن الملفات الحالية على نفس الأسعار الوهمية ← (نتيجة كل حالة، الأوقات)."""
    from app.database.db import Tx

    costs = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    ref = sys.argv[2] if len(sys.argv) > 2 else ref
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    before = original(f"app/services/{key}_service.py", cls + "Service", ref)(db)
    before.repository = original(f"app/repositories/{key}_repository.py", cls + "Repository", ref)(db)
    with_average(ref)
    after = getattr(__import__(f"app.services.{key}_service", fromlist=["x"]), cls + "Service")(db)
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
        cases = make_cases(day, main_wh, item)
        for n in range(ROUNDS):
            for side in (("قبل", "بعد") if n % 2 == 0 else ("بعد", "قبل")):
                for label, (when, filters) in cases.items():
                    start = time.perf_counter()
                    shown[label, side] = sides[side].report(when, **filters)
                    times.setdefault(label, {}).setdefault(side, []).append(time.perf_counter() - start)
        for label, (when, filters) in cases.items():
            check(db, tx, label, when, filters, shown[label, "بعد"])
        raise psycopg.Rollback
    return {label: shown[label, "بعد"] for label in times}, times


def valuation(db, tx, when, filters):
    """تقييم المخزون من نفس الحركات: المرجع اللي أي تقرير بالقيمة لازم يساويه."""
    from app.repositories.stock_valuation_repository import StockValuationRepository, company_scope
    from app.services.stock_valuation_service import StockValuationService

    return StockValuationService.calculate(
        {}, StockValuationRepository(db).valuation_in(tx, dict(company_scope(when), **filters), False))


def show(results, times, layers_of):
    for label, found in times.items():
        rows = results[label]["rows"]
        layers = sum(map(layers_of, rows))
        print(f"{label} ({len(rows):,} صنف · {layers:,} سعر): " + " ← ".join(
            f"{side} {found[side][0] * 1000:,.0f} أول مرة، {statistics.median(found[side][1:]) * 1000:,.0f} بعدها"
            for side in ("قبل", "بعد")) + " (مللي)")


def main() -> None:
    def cases(day, main_wh, item):
        return {"أكبر مخزن": (day, dict(warehouse_id=main_wh)),
                "صنف واحد": (day, dict(warehouse_id=main_wh, item_id=item)),
                "نص 2024": (dt.date(2024, 6, 30), dict(warehouse_id=main_wh))}

    def check(db, tx, label, when, filters, result):
        assert sum(t["value"] for t in result["totals"]) == valuation(db, tx, when, filters)["value"], label

    show(*compare("warehouse_balances", "WarehouseBalances", "7f7372a", cases, check),
         lambda r: len(r["invoice_costs"]) + len(r["statement_costs"]))


if __name__ == "__main__":
    main()
