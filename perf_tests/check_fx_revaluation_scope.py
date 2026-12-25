"""قياس «إعادة تقييم العملات» بعد قصرها على الخزائن والبنوك والأطراف: القديم ← الجديد على ``erp_perf_test``.

قاعدة الاختبار كلها بالجنيه ← السكريبت بيحوّل قيد من كل ``EVERY`` للدولار (كل سطوره بسعر 50) **جوه transaction بتعمل
ROLLBACK**، وبيشغّل الاستعلامين (الشاشة · تنبيه إقفال السنة) أول مرة وبعدها تكرار.

    py -3.11 perf_tests/check_fx_revaluation_scope.py
"""

from __future__ import annotations

import datetime as dt
import statistics
import time

import common

from app.repositories import fx_revaluation_repository as fx
from app.repositories import year_closing_repository as yc

EVERY, REPEATS = 20, 5
DAY = dt.date(2026, 12, 31)


class Rollback(Exception):
    pass


def timed(call) -> tuple[float, float, list]:
    took = []
    for _ in range(REPEATS + 1):
        start = time.perf_counter()
        rows = call()
        took.append((time.perf_counter() - start) * 1000)
    return took[0], statistics.median(took[1:]), rows


def main() -> None:
    db = common.open_db()
    common.banner()
    screen, closing = fx.FxRevaluationRepository(db), yc.YearClosingRepository(db)
    try:
        with db.atomic() as tx:
            tx.execute("SET LOCAL session_replication_role = replica")
            count = tx.execute(
                "UPDATE acc.journal_lines SET currency_code = 'USD', fx_rate = 50, "
                "amount_fc = round((debit + credit) / 50, 2) WHERE entry_id %% %s = 0 AND debit + credit >= 1", [EVERY])
            tx.execute("ANALYZE acc.journal_lines")
            print(f"سطور بالدولار: {count:,}")
            for name, module, call in (
                    ("شاشة التقييم", fx, lambda: screen.foreign_balances(DAY, ex=tx)),
                    ("تنبيه الإقفال", yc, lambda: closing.foreign_balances({"end_date": DAY}, ex=tx))):
                new_filter = module.REVALUED_LINES
                for label, value in (("القديم", "true"), ("الجديد", new_filter), ("القديم", "true"),
                                     ("الجديد", new_filter)):
                    module.REVALUED_LINES = value
                    first, again, rows = timed(call)
                    print(f"{name} · {label}: أول مرة {first:,.0f} مللي · التكرار {again:,.0f} · {len(rows):,} رصيد")
                module.REVALUED_LINES = new_filter
            raise Rollback
    except Rollback:
        print("ROLLBACK ✔ سطور بالدولار دلوقتي:",
              db.fetch_value("SELECT count(*) FROM acc.journal_lines WHERE currency_code IS NOT NULL"))


if __name__ == "__main__":
    main()
