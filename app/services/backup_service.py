"""PostgreSQL plain SQL backups for a single configured database and Windows user."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryFile
from uuid import uuid4

from app.config.paths import app_root, resource_root, user_data_dir
from app.database.db import get_db
from app.repositories.backup_repository import BackupRepository
from app.security.session import SESSION
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService

DEFAULT_MAX_BACKUPS = 20
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BackupResult:
    backup_type: str
    path: Path
    error_message: str = ""

    @property
    def success(self):
        return not self.error_message

    @property
    def file_name(self):
        return self.path.name


def pg_tool(name="pg_dump"):
    executable = name + (".exe" if os.name == "nt" else "")
    bundled = resource_root() / "pgtools" / executable
    if getattr(sys, "frozen", False) and bundled.is_file():
        return str(bundled)
    root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL"
    tools = sorted(root.glob("*/bin/" + executable),
                   key=lambda p: int(p.parents[1].name) if p.parents[1].name.isdecimal() else 0, reverse=True)
    for path in [*tools, app_root() / "pgtools" / executable]:
        if path.is_file():
            return str(path)
    if os.name != "nt" and (path := shutil.which(executable)):
        return path
    raise BusinessError(f"أداة {name} غير موجودة. ثبّت أدوات PostgreSQL على جهاز النسخ.")


# Explicit non-file prevents libpq from silently picking up a user pgpass.
NO_PASSFILE = os.devnull if os.name == "nt" else "/dev/null/pgpass"


def pg_environment(settings, *, isolated=False):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}
    if isolated:
        env = {k: v for k, v in env.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SYSTEMDRIVE"}}
        env["PGPASSFILE"] = NO_PASSFILE
    env.update(PGHOST=settings.db_host, PGPORT=str(settings.db_port), PGUSER=settings.db_user,
               PGDATABASE=settings.db_name, PGPASSWORD=settings.db_password, PGSSLMODE=settings.db_sslmode,
               PGCONNECT_TIMEOUT="15", PGCLIENTENCODING="UTF8", LC_MESSAGES="C")
    return env


def dump(settings, path, *, snapshot=None):
    command = [pg_tool(), "--no-password", "--format=plain", "--encoding=UTF8", "--lock-wait-timeout=60s"]
    if snapshot is not None:
        command.append("--snapshot=" + snapshot)
    with path.open("xb") as handle:
        env = pg_environment(settings, isolated=True) if snapshot is not None else pg_environment(settings)
        result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL,
                                stdout=handle, stderr=subprocess.PIPE, timeout=7200,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            if snapshot is not None:
                raise BusinessError("فشل نسخ قاعدة السيرفر.")
            raise BusinessError(result.stderr.decode("utf8", "replace").strip() or "فشل pg_dump.")
        handle.flush()
        os.fsync(handle.fileno())
    with path.open("rb") as handle:
        handle.seek(max(0, path.stat().st_size - 65536))
        if b"-- PostgreSQL database dump complete" not in handle.read().splitlines():
            raise BusinessError("ملف النسخة فارغ أو غير مكتمل.")


class BackupService:
    def __init__(self, db=None, root=None):
        self.settings = (db or get_db()).settings
        s = self.settings
        key = sha256(f"{s.db_host}:{s.db_port}/{s.db_name}".encode()).hexdigest()[:16]
        self.root = (root or user_data_dir()) / "backups" / key
        self.repository = BackupRepository(self.root / "history.sqlite3")
        self.prefix = "ITEC_" + key[:8] + "_"

    def get_settings(self):
        return self.repository.settings()

    @property
    def backup_dir(self):
        return self.get_settings().get("backup_dir") or str(self.root / "SQL")

    def decline_setup(self):
        PermissionService.require("sys.backup.save")
        self.repository.decline(DEFAULT_MAX_BACKUPS)

    def set_backup_dir(self, folder):
        PermissionService.require("sys.backup.save")
        path = Path(folder)
        if not path.is_absolute():
            raise BusinessError("اختار مسار كامل لمجلد النسخ.")
        path.mkdir(parents=True, exist_ok=True)
        with TemporaryFile(dir=path):
            pass
        self.repository.set_folder(str(path.resolve()), DEFAULT_MAX_BACKUPS)
        return self.backup_dir

    def save_settings(self, options):
        PermissionService.require("sys.backup.save")
        keep = int(options["max_backups"])
        if keep < 0:
            raise BusinessError("عدد النسخ لازم يكون صفر أو أكبر.")
        if not self.get_settings().get("backup_dir"):
            raise BusinessError("اختار مجلد النسخ الأول.")
        self.repository.configure(bool(options["backup_on_startup"]), bool(options["backup_on_shutdown"]), keep)

    def list_backups(self):
        PermissionService.require("sys.backup.view")
        return self.repository.recent()

    def manual(self):
        PermissionService.require("sys.backup.create")
        if not self.get_settings().get("backup_dir"):
            raise BusinessError("اختار مجلد النسخ الأول.")
        return self._create("manual", SESSION.username)

    def automatic(self, kind, user=""):
        if kind not in ("startup", "shutdown"):
            raise ValueError(kind)
        if self.get_settings().get("backup_on_" + kind):
            return self._create(kind, user)

    def before_upgrade(self):
        result = self._create("upgrade", "")
        if not result.success:
            raise BusinessError(result.error_message)
        return result

    def _create(self, kind, user):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        folder = Path(self.backup_dir)
        final = folder / f"{self.prefix}{kind}_{stamp}_{uuid4().hex}.sql"
        partial = final.with_suffix(".partial")
        error = ""
        try:
            if kind == "upgrade" and not self.get_settings().get("backup_dir"):
                folder.mkdir(parents=True, exist_ok=True)
            if not folder.is_dir():
                raise BusinessError("مجلد النسخ غير متاح. راجع المسار والاتصال.")
            dump(self.settings, partial)
            partial.rename(final)
        except Exception as exc:
            error = str(exc) or "تعذّر النسخ."
            if self.settings.db_password:
                error = error.replace(self.settings.db_password, "***")
            error = error[:1200]
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove incomplete backup")
        try:
            self.repository.record(kind, final, error, user)
            if not error and kind in ("startup", "shutdown"):
                self._prune(folder)
        except Exception:
            logger.exception("Could not update local backup history")
        return BackupResult(kind, final, error)

    def _prune(self, folder):
        keep = self.get_settings()["max_backups"]
        if keep:
            rows = [r for r in self.repository.automatic() if Path(r["file_path"]).parent == folder
                    and Path(r["file_path"]).is_file()]
            for row in rows[keep:]:
                self._delete(row, folder)

    def delete_backup(self, key):
        PermissionService.require("sys.backup.delete")
        row = self.repository.get(key)
        if not row:
            raise BusinessError("السجل غير موجود.")
        if row["status"] == "failed":
            self.repository.remove(key)
        else:
            self._delete(row, Path(self.backup_dir))

    def _delete(self, row, folder):
        path = Path(row["file_path"])
        pattern = self.prefix + r"(startup|shutdown|manual|upgrade)_\d{8}_\d{6}_[a-f0-9]{32}\.sql"
        if (not re.fullmatch(pattern, path.name) or path.name != row["file_name"] or path.is_symlink()
                or path.parent != folder or path.resolve().parent != folder.resolve()):
            raise BusinessError("الحذف متاح فقط لملفات البرنامج داخل مجلد النسخ الحالي.")
        path.unlink(missing_ok=True)
        self.repository.remove(row["id"])
