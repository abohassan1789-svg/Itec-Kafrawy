"""قاعدة مؤقتة لدليل الاستخدام: بالسكريبتات وبيانات وهمية، ومن غير ما نلمس DBITEC.

القاعدة اسمها ``itec_guide_<random>`` على نفس السيرفر بإعدادات ملف الاتصال، وبتتمسح في الآخر.
"""
from __future__ import annotations

import sys
import uuid
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from app.config.settings import get_settings  # noqa: E402
from app.database import db as db_module  # noqa: E402
from app.database import migrator  # noqa: E402
from app.database.db import Database  # noqa: E402


def _admin(settings):
    return dict(host=settings.db_host, port=settings.db_port, dbname="postgres", user=settings.db_user,
                password=settings.db_password, autocommit=True)


@contextmanager
def guide_db():
    """قاعدة جديدة متجهّزة وبيانات وهمية، وبتبقى القاعدة الافتراضية للبرنامج (get_db) لحد ما نخلص."""
    from demo_data import seed

    from app.services import audit_service, auth_service

    # اسم جهاز وهمي في سجل الدخول وسجل التعديلات بدل اسم الجهاز اللي بيصوّر (الدليل بيترفع على GitHub).
    audit_service.device_name = auth_service.device_name = lambda: "PC-ACCOUNTS-01"
    settings = get_settings()
    name = f"itec_guide_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(**_admin(settings)) as conn:
        conn.execute(f"CREATE DATABASE \"{name}\" ENCODING 'UTF8' TEMPLATE template0")
    db = Database(replace(settings, db_name=name))
    try:
        migrator.migrate(db)
        seed(db)
        db_module._default = db
        yield db
    finally:
        db_module._default = None
        db.close()
        with psycopg.connect(**_admin(settings)) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
