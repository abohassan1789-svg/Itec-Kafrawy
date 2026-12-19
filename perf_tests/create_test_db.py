"""ينشئ قاعدة اختبار الأداء erp_perf_test — الهيكل بس (السكريبتات)، من غير أي بيانات من DBITEC.

التشغيل (من فولدر المشروع):  py -3.11 perf_tests/create_test_db.py
- بيقرا إعدادات الاتصال من connection.json (كلمة السر DPAPI) ويغيّر اسم القاعدة بس.
- بيرفض يكمّل لو الاسم مش erp_perf_test، ولو القاعدة موجودة قبل كده (مابيمسحش حاجة).
- الهيكل بيتبني بنفس migrator البرنامج على قاعدة جديدة فاضية (template0) — مفيش نسخ من قاعدة الشغل.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from app.config.settings import get_settings  # noqa: E402
from app.database import migrator  # noqa: E402
from app.database.db import Database  # noqa: E402

TEST_DB = "erp_perf_test"


def main() -> None:
    base = get_settings()
    work_db = base.db_name
    print(f"قاعدة الشغل (مش هنلمسها): {work_db}")
    print(f"القاعدة اللي هنتصل بيها:   {TEST_DB}  على {base.db_host}:{base.db_port}")
    if TEST_DB == work_db or not TEST_DB.startswith("erp_perf_test"):
        sys.exit("وقف: اسم قاعدة الاختبار هو نفس قاعدة الشغل!")

    admin = dict(host=base.db_host, port=base.db_port, dbname="postgres", user=base.db_user,
                 password=base.db_password, autocommit=True)
    with psycopg.connect(**admin) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [TEST_DB]).fetchone()
        if exists:
            sys.exit(f"وقف: القاعدة {TEST_DB} موجودة بالفعل — مش هنمسحها ولا نعيد بناءها.")
        conn.execute(f'CREATE DATABASE "{TEST_DB}" ENCODING \'UTF8\' TEMPLATE template0')
    print(f"اتعملت القاعدة {TEST_DB} ✅")

    settings = replace(base, db_name=TEST_DB)
    db = Database(settings)
    try:
        done = migrator.migrate(db)
        print(f"اتنفذ {len(done)} سكريبت هيكل ✅")
    finally:
        db.close()

    # تأكيد: إحنا فعلاً على قاعدة الاختبار
    with psycopg.connect(**{**admin, "dbname": TEST_DB}) as conn:
        print("current_database() =", conn.execute("SELECT current_database()").fetchone()[0])


if __name__ == "__main__":
    main()
