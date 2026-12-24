"""تجهيز القاعدة وقت فتح البرنامج: اتصال ← تنفيذ الـ migrations ← المدير الافتراضي ← مزامنة الصلاحيات."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

from app.config.db_errors import describe_connection_error
from app.database import migrator
from app.database.db import Database
from app.repositories import runtime_repository

logger = logging.getLogger(__name__)

StepFn = Callable[[int, str], None]


@dataclass
class StartupResult:
    ok: bool
    message: str = ""
    db_name: str = ""
    server: str = ""
    server_version: str = ""
    schema_version: int = 0
    applied_now: list[str] = field(default_factory=list)
    admin_created: bool = False
    superuser: bool = False
    permissions: dict = field(default_factory=dict)


def check_runtime(db: Database, role: dict) -> int:
    from app.repositories.security_repository import SecurityRepository
    from app.services.permission_registry import build_permission_rows

    if not role or role["elevated"]:
        raise migrator.MigrationError("حساب التشغيل له صلاحيات زائدة. راجع مسؤول قاعدة البيانات.")
    with db.atomic() as tx:
        version = migrator.verify_runtime(tx)
        if not runtime_repository.runtime_ready(tx):
            raise migrator.MigrationError("راجع صلاحيات حساب التشغيل وتهيئة القاعدة مع المسؤول.")
        actual = SecurityRepository(db).list_permissions(True, ex=tx)
        if {r["permission_code"] for r in actual} != {r["permission_code"] for r in build_permission_rows()}:
            raise migrator.MigrationError("دليل الصلاحيات غير مطابق. اطلب مزامنته بحساب الصيانة.")
        return version


def prepare_database(db: Database, step: StepFn | None = None, *,
                     backup_runner: Callable | None = None) -> StartupResult:
    step = step or (lambda _p, _t: None)
    s = db.settings
    try:
        if s.runtime_only and not s.db_user.strip():
            return StartupResult(False, "حدد حساب التشغيل أولًا.", s.db_name)
        step(15, "الاتصال بقاعدة البيانات…")
        version = db.server_version()
        role = runtime_repository.role_status(db)
        if s.runtime_only:
            step(40, "التحقق من حساب التشغيل وإصدار القاعدة…")
            schema = check_runtime(db, role)
            step(100, "جاهز")
            return StartupResult(True, "تم التحقق من قاعدة التشغيل.", db_name=s.db_name,
                                 server=f"{s.db_host}:{s.db_port}", server_version=version,
                                 schema_version=schema)

        step(40, "تحديث هيكل قاعدة البيانات…")
        # Validate already-applied scripts and reject newer schemas even when nothing is pending.

        def progress(index: int, total: int, name: str) -> None:
            step(40 + int(50 * index / max(total, 1)), f"تنفيذ سكريبت {index} من {total}: {name}")

        def before_upgrade():
            from app.services.backup_service import BackupService

            step(40, "حفظ نسخة احتياطية قبل التحديث…")
            try:
                job = BackupService(db).before_upgrade
                if backup_runner:
                    backup_runner(job)
                else:
                    job()
            except Exception as exc:
                raise migrator.MigrationError(f"توقف التحديث لتعذر حفظ نسخة احتياطية.\n{exc}") from exc

        applied = migrator.migrate(db, progress=progress, before_upgrade=before_upgrade)
        schema_version = migrator.current_version(db)

        from app.services.auth_service import AuthService
        from app.services.company_service import CompanyService
        from app.services.permissions_sync_service import PermissionsSyncService

        step(91, "تجهيز شعار الشركة…")
        CompanyService(db).seed_logo()
        step(92, "تجهيز المستخدمين…")
        admin_created = AuthService(db).seed_admin()
        step(96, "مزامنة الصلاحيات…")
        sync = PermissionsSyncService(db).sync()
        logger.info("مزامنة الصلاحيات: %s", sync)

        from app.services.stock_ledger_service import StockLedgerService

        step(98, "مراجعة دفتر المخزون…")
        recomputed = StockLedgerService(db).run_recompute_requests()     # مرة واحدة بعد تغيير قاعدة الحساب (0052)
        if recomputed:
            logger.info("دفتر المخزون: اتعاد حساب %s صنف", recomputed)
        step(100, "جاهز")
    except migrator.MigrationError as exc:
        logger.exception("فشل تحديث هيكل القاعدة")
        return StartupResult(False, str(exc), s.db_name)
    except Exception as exc:  # noqa: BLE001
        logger.error("فشل تجهيز القاعدة (%s)", type(exc).__name__)
        return StartupResult(False, describe_connection_error(
            exc, host=s.db_host, port=s.db_port, db_name=s.db_name, password=s.db_password,
            fallback_prefix="تعذّر تجهيز قاعدة البيانات",
        ), s.db_name)

    return StartupResult(
        True,
        "تم الاتصال وتجهيز القاعدة.",
        db_name=s.db_name,
        server=f"{s.db_host}:{s.db_port}",
        server_version=version,
        schema_version=schema_version,
        applied_now=[f"{m.version:04d}_{m.name}" for m in applied],
        admin_created=admin_created,
        superuser=role["superuser"],
        permissions=sync,
    )
