"""مهندسين المبيعات على المليون مستند: وقت سكريبت 0075، وسطور القيود قبله وبعده.

كله جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار بتفضل زي ما هي.
    py -3.11 perf_tests/check_sales_engineers.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

LINES = 200


def add_entry(cur) -> float:
    """قيد يدوي مسودة بـ ``LINES`` سطر عملاء وخزنة، بالمللي (نفس فحوصات السطر بتشتغل لكل سطر)."""
    start = time.perf_counter()
    cur.execute("INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) SELECT start_date, id, 'قياس' "
                "FROM core.fiscal_years WHERE status = 'open' ORDER BY id DESC LIMIT 1 RETURNING id")
    entry = cur.fetchone()["id"]
    cur.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, customer_id) "
                "SELECT %s, n, CASE WHEN n %% 2 = 0 THEN c.account ELSE b.account END, (n %% 2) * 10, (1 - n %% 2) * 10, "
                "CASE WHEN n %% 2 = 0 THEN c.id END FROM generate_series(1, %s) n, "
                "(SELECT p.id, g.control_account_id AS account FROM party.customers p JOIN party.customer_groups g "
                " ON g.id = p.group_id WHERE p.is_active ORDER BY p.id LIMIT 1) c, "
                "(SELECT account_id AS account FROM cash.treasuries WHERE is_active ORDER BY id LIMIT 1) b", [entry, LINES])
    return (time.perf_counter() - start) * 1000


def main() -> None:
    common.banner()
    db = common.open_db()
    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '60s'; SET LOCAL lock_timeout = '3s'")
            cur.execute("SELECT count(*) AS n, (SELECT max(version) FROM core.schema_migrations) AS v FROM acc.journal_lines")
            row = cur.fetchone()
            print(f"سطور القيود: {row['n']:,} · آخر سكريبت: {row['v']}", flush=True)
            add_entry(cur)
            before = [add_entry(cur) for _ in range(7)]
            start = time.perf_counter()
            cur.execute((HERE.parent / "app/database/migrations/0075_sales_engineers.sql").read_text(encoding="utf-8"))
            print(f"السكريبت: {time.perf_counter() - start:.2f} ث", flush=True)
            add_entry(cur)
            after = [add_entry(cur) for _ in range(7)]
            print(f"قيد {LINES} سطر: {median(before):.1f} ← {median(after):.1f} مللي", flush=True)
            cur.execute("SELECT code, name_ar FROM acc.accounts WHERE role_code = 'eng_payable' OR code = '5302'")
            print([tuple(r.values()) for r in cur.fetchall()])
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    left = db.fetch_value("SELECT to_regclass('party.sales_engineers')")
    print("رجعت زي ما كانت" if left is None else "⚠️ الجدول لسه موجود")


if __name__ == "__main__":
    main()
