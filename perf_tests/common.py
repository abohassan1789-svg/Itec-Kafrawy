"""مشترك لسكريبتات اختبار الأداء: الاتصال بقاعدة الاختبار **بس** + دخول المدير.

أي اتصال في البرنامج كله (حتى ``Database()`` من غير إعدادات أو ``get_db()``) بيتوجّه لـ erp_perf_test،
ولو أي كود حاول يتصل بقاعدة تانية ← خطأ فوراً (حماية DBITEC).
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# ITEC_PERF_DB = نسخة مؤقتة من قاعدة الاختبار (``perf_copy.py``) للتجارب اللي لازم تحفظ بجد.
TEST_DB = os.environ.get("ITEC_PERF_DB") or "erp_perf_test"
if not TEST_DB.startswith("erp_perf_"):
    sys.exit(f"وقف: {TEST_DB} مش قاعدة اختبار (لازم الاسم يبدأ بـ erp_perf_).")

from app.config import settings as settings_module  # noqa: E402
from app.database import db as db_module  # noqa: E402

_real_get_settings = settings_module.get_settings
WORK_DB = _real_get_settings().db_name
TEST_SETTINGS = replace(_real_get_settings(), db_name=TEST_DB)
if WORK_DB == TEST_DB:
    sys.exit("وقف: ملف الاتصال بيشاور على قاعدة الاختبار نفسها — مش متوقّع.")


def _test_settings():
    return TEST_SETTINGS


settings_module.get_settings = _test_settings
db_module.get_settings = _test_settings

_real_kwargs = db_module.Database.connect_kwargs


def _guarded_kwargs(self):
    kw = _real_kwargs(self)
    if kw["dbname"] != TEST_DB:
        raise RuntimeError(f"وقف: محاولة اتصال بقاعدة {kw['dbname']} — المسموح {TEST_DB} بس")
    return kw


db_module.Database.connect_kwargs = _guarded_kwargs


def open_db():
    """القاعدة المشتركة للبرنامج = قاعدة الاختبار، مع تأكيد اسمها من السيرفر."""
    db_module.reset_db()
    db = db_module.Database(TEST_SETTINGS)
    db_module._default = db
    name = db.fetch_value("SELECT current_database()")
    if name != TEST_DB:
        raise RuntimeError(f"وقف: القاعدة المتصلة {name}")
    return db


def banner() -> None:
    print(f"قاعدة الشغل (مش هنلمسها): {WORK_DB}  ·  قاعدة الاختبار: {TEST_DB}", flush=True)


def need_version(db, version: int) -> None:
    """الشاشات والاتصالات المنفصلة ماينفعش تتجرّب جوه ROLLBACK ← لازم السكريبتات تكون على قاعدة الاختبار نفسها."""
    found = db.fetch_value("SELECT max(version) FROM core.schema_migrations")
    if found < version:
        sys.exit(f"وقف: قاعدة الاختبار على سكريبت {found}، والقياس ده محتاج {version:04d}.")


def login_admin(db) -> None:
    from app.database.migrator import MigrationError
    from app.security.session import SESSION
    from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
    from app.services.permissions_sync_service import PermissionsSyncService

    AuthService(db).seed_admin()
    try:
        PermissionsSyncService(db).sync()
    except MigrationError:                       # قاعدة الاختبار أقدم من السكريبتات (بتتنفّذ جوه ROLLBACK) — المدير له كل حاجة
        print("تنبيه: دليل الصلاحيات مااتزامنش (قاعدة الاختبار أقدم من الكود)", flush=True)
    SESSION.clear()
    result = AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    if not result.ok:
        raise RuntimeError("دخول المدير فشل على قاعدة الاختبار")
