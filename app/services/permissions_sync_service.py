"""Only an exact match to the migration-pinned registry may synchronize it."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.database import migrator
from app.database.db import Database, Tx, get_db
from app.repositories.security_repository import SecurityRepository
from app.services.permission_registry import build_permission_rows

# Explicit retirements only. Changing either list requires a new migration pin.
RETIRED_CODES: frozenset[str] = frozenset()
_MISMATCH = ("دليل الصلاحيات غير متوافق مع نسخة البرنامج. لم يتم تعديل الصلاحيات. "
             "وحّد إصدارات الأجهزة وراجع تحديث الدليل مع مسؤول الصيانة.")


def catalog_fingerprint(rows: list[dict[str, Any]]) -> str:
    payload = json.dumps([rows, sorted(RETIRED_CODES)], ensure_ascii=False,
                         sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class PermissionsSyncService:
    def __init__(self, db: Database | None = None, repository: SecurityRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or SecurityRepository(self.db)

    def _checked_catalog(self, tx: Tx, *, read_only: bool):
        rows = build_permission_rows()
        codes = {row["permission_code"] for row in rows}
        pin = catalog_fingerprint(rows)
        if (not rows or len(codes) != len(rows) or codes & RETIRED_CODES
                or self.repository.catalog_pin(tx) != pin):
            raise migrator.MigrationError(_MISMATCH)
        stored = {p["permission_code"]: p for p in self.repository.list_permissions(False, ex=tx)}
        active = {code for code, p in stored.items() if p["is_active"]}
        changes = [r for r in rows if r["permission_code"] not in active
                   or not r.items() <= stored[r["permission_code"]].items()]
        if active - codes - RETIRED_CODES or (read_only and (changes or active != codes)):
            raise migrator.MigrationError(_MISMATCH)
        return changes, stored, pin, len(rows)

    def verify_runtime(self, tx: Tx) -> None:
        self._checked_catalog(tx, read_only=True)

    def sync(self) -> dict[str, Any]:
        if self.db.settings.runtime_only:
            raise migrator.MigrationError("مزامنة دليل الصلاحيات من جهاز الصيانة فقط.")
        with self.db.atomic() as tx:
            # Also covers manual sync in a window left open during an upgrade.
            migrator.verify_runtime(tx)
            self.repository.lock_catalog(tx)
            changes, existing, pin, total = self._checked_catalog(tx, read_only=False)
            self.repository.set_catalog_pin(tx, pin)
            for row in changes:
                self.repository.upsert_permission(row, ex=tx)
            deactivated = self.repository.retire_permissions(sorted(RETIRED_CODES), ex=tx)
            # A caller may have wrapped this operation in a larger transaction.
            self.repository.set_catalog_pin(tx, "")
        added = sum(1 for r in changes if r["permission_code"] not in existing)
        return {"added": added, "updated": len(changes) - added, "total": total, "deactivated": deactivated}
