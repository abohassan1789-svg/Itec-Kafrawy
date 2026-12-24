"""اختبار الاتصال بقاعدة البيانات (بيستخدمه شاشة إعداد الاتصال وتسلسل فتح البرنامج)."""

from __future__ import annotations

from dataclasses import dataclass

import psycopg

from app.config import connection_config as cc
from app.config.db_errors import describe_connection_error
from app.database.db import APPLICATION_NAME, CONNECT_TIMEOUT_SECONDS


@dataclass(frozen=True)
class ConnectionTestResult:
    ok: bool
    message: str
    server_version: str = ""


def test_connection(profile: cc.ConnectionProfile) -> ConnectionTestResult:
    errors = profile.validate()
    if errors:
        return ConnectionTestResult(False, " | ".join(errors))
    if profile.runtime_only:
        from app.config.settings import Settings
        from app.database.db import Database
        from app.services.startup_service import prepare_database

        settings = Settings(db_host=profile.server_address, db_port=int(profile.server_port),
                            db_name=profile.db_name, db_user=profile.db_user, db_password=profile.db_password,
                            db_sslmode=profile.sslmode, runtime_only=True)
        db = Database(settings)
        try:
            checked = prepare_database(db)
            return ConnectionTestResult(checked.ok, checked.message, checked.server_version)
        finally:
            db.close()
    try:
        with psycopg.connect(
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            application_name=APPLICATION_NAME,
            **profile.conninfo(),
        ) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
    except Exception as exc:  # noqa: BLE001 — كل الأخطاء بتتحول لرسالة عربي
        return ConnectionTestResult(False, describe_connection_error(
            exc,
            host=profile.server_address,
            port=profile.server_port,
            db_name=profile.db_name,
            password=profile.db_password,
        ))
    return ConnectionTestResult(
        True,
        f"تم الاتصال بقاعدة «{profile.db_name}» بنجاح (PostgreSQL {version}).",
        str(version),
    )
