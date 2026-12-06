"""SQL «مرفقات الأصل» (``acc.fixed_asset_attachments`` — سكريبت 0062).

* الملف نفسه جوه القاعدة (bytea) زي Hr GAD — **القايمة عمرها ما بتقرا ``file_data``**: بيتقري لمرفق واحد بس لما
  يتفتح / تتحفظ منه نسخة (``file_payload``).
* نفس الملف مرتين على نفس الأصل ممنوع (unique على الأصل + البصمة) — ``by_hash`` للرسالة قبل الإضافة.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

_META = """
    SELECT t.id, t.asset_id, t.title, t.category, t.file_name, t.file_ext, t.mime_type, t.file_size, t.file_hash,
           t.notes, t.created_by, t.created_at, t.updated_by, t.updated_at, t.row_version,
           cu.username AS created_by_name, uu.username AS updated_by_name
    FROM acc.fixed_asset_attachments t
    LEFT JOIN sec.app_users cu ON cu.id = t.created_by
    LEFT JOIN sec.app_users uu ON uu.id = t.updated_by
"""


class FixedAssetAttachmentRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- قراية (من غير الملف نفسه) -------------------------------------------------
    def list_for_asset(self, asset_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(_META + " WHERE t.asset_id = %s ORDER BY t.id", [int(asset_id)])

    def get(self, attachment_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_META + " WHERE t.id = %s" + (" FOR UPDATE OF t" if for_update else ""),
                                     [int(attachment_id)])

    def by_hash(self, asset_id: int, file_hash: str, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(_META + " WHERE t.asset_id = %s AND t.file_hash = %s",
                                     [int(asset_id), file_hash])

    def count_for_asset(self, asset_id: int, ex: Executor | None = None) -> int:
        return int(self._x(ex).fetch_value(
            "SELECT count(*) FROM acc.fixed_asset_attachments WHERE asset_id = %s", [int(asset_id)]))

    def file_payload(self, attachment_id: int, ex: Executor | None = None) -> dict | None:
        """الدالة الوحيدة اللي بتقرا ``file_data``."""
        row = self._x(ex).fetch_one(
            "SELECT id, asset_id, title, file_name, file_ext, mime_type, file_size, file_hash, row_version, file_data "
            "FROM acc.fixed_asset_attachments WHERE id = %s", [int(attachment_id)])
        if row is not None and row.get("file_data") is not None:
            row["file_data"] = bytes(row["file_data"])
        return row

    def lock_asset(self, asset_id: int, ex: Executor) -> dict | None:
        """الأصل ``FOR SHARE`` وقت الإضافة: مايتمسحش من جهاز تاني في نفس اللحظة (والتعديل عليه ماشي عادي)."""
        return ex.fetch_one("SELECT id, code, name_ar, status FROM acc.fixed_assets WHERE id = %s FOR SHARE",
                            [int(asset_id)])

    # ---- كتابة -------------------------------------------------------------------
    def insert(self, data: dict[str, Any], file_data: bytes, ex: Executor) -> int:
        return int(ex.fetch_value(
            "INSERT INTO acc.fixed_asset_attachments (asset_id, title, category, file_name, file_ext, mime_type, "
            "file_size, file_hash, file_data, notes, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            [data["asset_id"], data["title"], data["category"], data["file_name"], data["file_ext"],
             data["mime_type"], data["file_size"], data["file_hash"], file_data, data["notes"], data["user_id"]]))

    def update_meta(self, attachment_id: int, data: dict[str, Any], ex: Executor,
                    expected_version: int | None = None) -> int:
        """العنوان والتصنيف والملاحظات بس (الملف نفسه ثابت)."""
        clause, extra = version_clause(expected_version)
        return ex.execute(
            "UPDATE acc.fixed_asset_attachments SET title = %s, category = %s, notes = %s, updated_by = %s "
            "WHERE id = %s" + clause,
            [data["title"], data["category"], data["notes"], data["user_id"], int(attachment_id), *extra])

    def delete(self, attachment_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM acc.fixed_asset_attachments WHERE id = %s" + clause,
                          [int(attachment_id), *extra])
