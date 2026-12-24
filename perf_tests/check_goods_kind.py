"""المرحلة 9: عمود «نوع البضاعة» في تقرير المبيعات — قبل وبعد على قاعدة الاختبار (كله جوه transaction بترجع).

    PYTHONUTF8=1 py -3.11 perf_tests/check_goods_kind.py [commit الأصلي = ff04964]

الأعمدة الجديدة (0081 · 0082) بتتعمل جوه الـ transaction، فأول سطور بعدها أبطأ في الناحيتين زي بعض.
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
import psycopg  # noqa: E402
from check_stock_docs import original  # noqa: E402

ROUNDS = 5


def main() -> None:
    from app.database.db import Tx
    from app.repositories import document_lines_report, sales_report_repository

    ref = sys.argv[1] if len(sys.argv) > 1 else "ff04964"
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    after = sales_report_repository.SalesReportRepository(db)
    base = original("app/repositories/document_lines_report.py", "DocumentLinesRepository", ref)
    before = type("Before", (sales_report_repository.SalesReportRepository,), {"lines": base.lines})(db)
    assert before.lines.__func__ is not document_lines_report.DocumentLinesRepository.lines
    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 180000")
        for table in ("sales_invoice_lines", "sales_return_lines"):
            tx.execute(f"ALTER TABLE sales.{table} ADD COLUMN IF NOT EXISTS stock_kind varchar(10) "
                       "NOT NULL DEFAULT 'invoice'")
        last = tx.fetch_value("SELECT max(invoice_date) FROM sales.sales_invoices")
        for label, start in (("آخر شهرين", last - dt.timedelta(days=60)), ("سنة", last - dt.timedelta(days=364))):
            params = after.with_search({"f": start, "t": last, "st": ["posted"], "party": None, "item": None,
                                        "cats": None, "wh": None, "prj": None, "sk": None, "pk": None, "kind": None,
                                        "fake": False, "noe": False, "q": ""}, ex=tx)
            _totals, days = after.totals(params, ex=tx)
            times, rows = {"قبل": [], "بعد": []}, {}
            for n in range(ROUNDS):
                sides = (("قبل", before), ("بعد", after))
                for side, repository in sides if n % 2 == 0 else sides[::-1]:
                    begin = time.perf_counter()
                    rows[side] = repository.lines(params, days, limit=1000, ex=tx)
                    times[side].append((time.perf_counter() - begin) * 1000)
            assert [{k: v for k, v in r.items() if k != "goods_kind"} for r in rows["بعد"]] == rows["قبل"]
            assert all(r["goods_kind"] for r in rows["بعد"])
            print(f"{label} (أول 1,000 سطر من {sum(days.values()):,}): " + " ← ".join(
                f"{side} {statistics.median(t):,.0f}" for side, t in times.items()) + " (مللي)")
        raise psycopg.Rollback


if __name__ == "__main__":
    main()
