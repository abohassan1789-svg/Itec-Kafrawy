"""نسخة مؤقتة من ``erp_perf_test`` للتجارب اللي لازم تحفظ بجد (جهازين في نفس اللحظة)، والأصلية ماتتلمسش.

    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/perf_copy.py create      # نسخة وعليها سكريبتات البرنامج كلها
    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_devices.py
    PYTHONUTF8=1 py -3.11 perf_tests/perf_copy.py drop        # بيمسح ``erp_perf_copy`` بس
"""
from __future__ import annotations

import sys
import time
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import psycopg  # noqa: E402

import common  # noqa: E402

SOURCE, COPY = "erp_perf_test", "erp_perf_copy"


def admin():                                      # noqa: ANN201
    """اتصال على ``postgres`` لإنشاء النسخة ومسحها بس."""
    kw = common._real_kwargs(common.db_module.Database(replace(common.TEST_SETTINGS, db_name="postgres")))
    return psycopg.connect(**kw, autocommit=True)


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ("create", "upgrade", "drop"):
        sys.exit(__doc__)
    if action == "upgrade":                       # لو السكريبتات وقفت في النص
        return upgrade()
    began = time.perf_counter()
    with admin() as conn:
        conn.execute("SET statement_timeout = 0")
        if action == "drop":
            conn.execute(f'DROP DATABASE IF EXISTS "{COPY}"')
            print(f"اتمسحت {COPY}")
            return
        conn.execute(f'CREATE DATABASE "{COPY}" TEMPLATE "{SOURCE}" STRATEGY FILE_COPY')      # بيقف لوحده لو موجودة
    print(f"النسخة {time.perf_counter() - began:.0f} ث", flush=True)
    upgrade()


def upgrade() -> None:
    """سكريبتات البرنامج اللي ناقصة على النسخة، ووقت كل واحد."""
    from app.database import migrator

    db, marks = common.db_module.Database(replace(common.TEST_SETTINGS, db_name=COPY)), []
    if db.fetch_value("SELECT current_database()") != COPY:
        sys.exit("وقف: دي مش النسخة.")
    try:
        migrator.migrate(db, progress=lambda _i, _n, name: marks.append((name, time.perf_counter())))
    finally:
        ends = [t for _, t in marks[1:]] + [time.perf_counter()]
        for (name, start), end in zip(marks, ends):
            print(f"  {name:32} {end - start:6.1f} ث", flush=True)
    print("النسخة على سكريبت", db.fetch_value("SELECT max(version) FROM core.schema_migrations"))


if __name__ == "__main__":
    main()
