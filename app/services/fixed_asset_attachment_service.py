"""«مرفقات الأصل» — المرحلة 10ب «هـ» (النموذج 7 «متجمّعة حسب التصنيف» — اختيار المستخدم 2026-12-06).

الفكرة من «المرفقات» في Hr GAD (``AttachmentsService``):
* الملف نفسه **جوه القاعدة** (bytea) — مفيش مسار على الجهاز بيتحفظ، والفتح / حفظ النسخة بيقرا من القاعدة.
* حد أقصى **20 ميجا** · الأنواع التسعة (``ALLOWED_EXTENSIONS``) · بصمة SHA-256 ← **نفس الملف مايتضافش مرتين على نفس
  الأصل** (رسالة فيها اسم المرفق القديم — والقاعدة بتمنعه برضه لو جهازين في نفس اللحظة).
* عنوان + تصنيف (``CATEGORIES``) + ملاحظات · مين رفع وإمتى · كل حاجة في ``sec.audit_log``.

الصلاحيات (رد المستخدم: «من صلاحيات الشاشة» — من غير صلاحية جديدة) على ``acc.fixed_assets``:
«عرض» = القايمة والفتح وحفظ نسخة · «تعديل» = إضافة مرفق وتعديل بياناته · «حذف» = مسح مرفق — **وده حتى لو الأصل
مرحّل** (رد المستخدم: «عادي بالصلاحيات» — المرفقات بيانات إدارية مالهاش قيد).
جهازين: المسح وتعديل البيانات بـ ``row_version`` المرفق · الإضافة بتقفل الأصل ``FOR SHARE`` (مايتمسحش في نفس اللحظة).
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
from pathlib import Path
from typing import Any

import psycopg

from app.database.db import Database, get_db
from app.repositories.fixed_asset_attachment_repository import FixedAssetAttachmentRepository
from app.security.session import SESSION
from app.services import attachment_previews
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError, PermissionDenied
from app.services.permission_service import PermissionService, guarded_output

PERM = "acc.fixed_assets"
ENTITY, ENTITY_LABEL = "acc.fixed_asset_attachments", "مرفق أصل ثابت"
MAX_FILE_SIZE = 20 * 1024 * 1024                       # 20 ميجا (زي Hr GAD — ونفس شرط القاعدة)
ALLOWED_EXTENSIONS = ("pdf", "jpg", "jpeg", "png", "doc", "docx", "xls", "xlsx", "txt")
IMAGE_EXTENSIONS = frozenset({"jpg", "jpeg", "png"})
# الترتيب = ترتيب المجموعات في التبويب.
CATEGORIES: dict[str, str] = {
    "invoice": "فاتورة الشراء", "warranty": "ضمان", "license": "رخصة / ترخيص", "contract": "عقد / صيانة",
    "photo": "صورة", "catalog": "كتالوج", "other": "أخرى",
}
MIME_BY_EXTENSION = {
    "pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "txt": "text/plain",
}
FILE_FILTER = "المرفقات المسموحة (" + " ".join(f"*.{e}" for e in ALLOWED_EXTENSIONS) + ")"
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def format_size(size: Any) -> str:
    """الحجم مقروء: B · KB · MB."""
    size = int(size or 0)
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def file_hash(data: bytes) -> str:
    return hashlib.sha256(data or b"").hexdigest()


def suggest_category(ext: str) -> str:
    """الصور ← «صورة» · الباقي ← «أخرى» (المستخدم بيغيّره في نافذة الإضافة)."""
    return "photo" if (ext or "").lower() in IMAGE_EXTENSIONS else "other"


def _text(value: Any, label: str, limit: int, required: bool = False) -> str | None:
    text = " ".join(str(value or "").split())
    if required and not text:
        raise BusinessError(f"اكتب «{label}».")
    if len(text) > limit:
        raise BusinessError(f"«{label}» أطول من المسموح ({limit} حرف).")
    return text or None


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


class FixedAssetAttachmentService:
    def __init__(self, db: Database | None = None, repository: FixedAssetAttachmentRepository | None = None,
                 audit: AuditService | None = None, max_file_size: int = MAX_FILE_SIZE) -> None:
        self._owner = SESSION.identity
        self.db = db or (repository.db if repository is not None else get_db())
        self.repository = repository or FixedAssetAttachmentRepository(self.db)
        self.audit = audit or AuditService(self.db)
        self.guard = ConcurrencyGuard(self.db)
        self.max_file_size = min(int(max_file_size), MAX_FILE_SIZE)

    # ---- الصلاحيات ----------------------------------------------------------------
    def _require(self, action: str = "view") -> None:
        settings = self.repository.db.settings
        if settings is None or settings != self.db.settings:
            raise PermissionDenied()
        PermissionService.require(f"{PERM}.{action}", owner=self._owner, settings=settings)

    def can_view(self) -> bool:
        return self._owner == SESSION.identity and SESSION.can(f"{PERM}.view")

    def can_add(self) -> bool:
        return self._owner == SESSION.identity and SESSION.can(f"{PERM}.edit")

    def can_delete(self) -> bool:
        return self._owner == SESSION.identity and SESSION.can(f"{PERM}.delete")

    # ---- الملف ---------------------------------------------------------------------
    def validate_file(self, file_name: str, size: int) -> str:
        """يرجّع الامتداد (حروف صغيرة) أو ``BusinessError`` برسالة عربي."""
        ext = Path(str(file_name or "")).suffix.lstrip(".").lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise BusinessError(f"نوع الملف «{ext or 'من غير امتداد'}» مش مسموح — المسموح: "
                                + " · ".join(ALLOWED_EXTENSIONS) + ".")
        if size <= 0:
            raise BusinessError("الملف فاضي.")
        if size > self.max_file_size:
            raise BusinessError(f"حجم الملف {format_size(size)} — الحد الأقصى "
                                f"{self.max_file_size // (1024 * 1024)} ميجا.")
        return ext

    def read_file(self, path: str | Path) -> dict[str, Any]:
        """يقرا الملف اللي اتختار (من غير ما يحفظ حاجة) ويتحقق من نوعه وحجمه قبل القراية."""
        p = Path(path)
        if not p.is_file():
            raise BusinessError("الملف المختار مش موجود.")
        ext = self.validate_file(p.name, p.stat().st_size)
        data = p.read_bytes()
        self.validate_file(p.name, len(data))
        return {"file_name": p.name, "file_ext": ext, "file_size": len(data), "file_hash": file_hash(data),
                "mime_type": mimetypes.guess_type(p.name)[0] or MIME_BY_EXTENSION[ext], "file_data": data}

    # ---- قراية -----------------------------------------------------------------------
    def list_for_asset(self, asset_id: int) -> list[dict[str, Any]]:
        """بيانات المرفقات من غير الملفات نفسها (التبويب)."""
        self._require("view")
        rows = self.repository.list_for_asset(int(asset_id))
        for row in rows:
            row["category_name"] = CATEGORIES.get(row["category"], row["category"])
        return rows

    def payload(self, attachment_id: int) -> dict[str, Any]:
        """الملف نفسه (للفتح / حفظ نسخة) — لو اتمسح من جهاز تاني ← رسالة."""
        self._require("view")
        row = self.repository.file_payload(int(attachment_id))
        if row is None:
            raise BusinessError("المرفق ده اتمسح من جهاز تاني — دوس «تحديث».")
        return row

    def _verified_payload(self, attachment_id: int) -> dict[str, Any]:
        row = self.payload(attachment_id)
        data, ext = row["file_data"], row["file_ext"]
        if (ext not in ALLOWED_EXTENSIONS or not data or len(data) != row["file_size"]
                or len(data) > MAX_FILE_SIZE or file_hash(data) != row["file_hash"]):
            raise BusinessError("بيانات المرفق لا تطابق بصمته أو حجمه المسجل. راجع المسؤول.")
        return row

    def save_copy(self, attachment_id: int, target: str | Path) -> Path:
        """«💾 حفظ نسخة»: الملف من القاعدة للمكان اللي اتختار."""
        row = self._verified_payload(attachment_id)
        target = Path(target)
        with guarded_output(target, self._require) as staged:
            staged.write_bytes(row["file_data"])
        return target

    def temp_copy(self, attachment_id: int) -> Path:
        """«👁 فتح»: نسخة مؤقتة على الجهاز (فولدر لوحده لكل مرفق) والشاشة بتفتحها بالبرنامج بتاعها."""
        row = self._verified_payload(attachment_id)
        data, ext = row["file_data"], row["file_ext"]
        name = _BAD_NAME.sub("_", row["file_name"]).strip()
        if (len(name) > 120 or Path(name).suffix.lower() != "." + ext
                or re.match(r"(?i)^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *[.]", name)):
            name = f"attachment.{ext}"
        return attachment_previews.create(name, data, row["file_hash"], self._require)

    # ---- كتابة ------------------------------------------------------------------------
    def _meta(self, title: Any, category: Any, notes: Any) -> dict[str, Any]:
        category = str(category or "other")
        if category not in CATEGORIES:
            raise BusinessError("اختار التصنيف من القايمة.")
        return {"title": _text(title, "العنوان", 150, required=True), "category": category,
                "notes": _text(notes, "الملاحظات", 500), "user_id": SESSION.user_id}

    def _record(self, tx: Any, action: str, attachment_id: int, before: dict | None, after: dict | None,
                asset: dict | None = None) -> None:
        row = after or before or {}
        label = f"{(asset or {}).get('code') or row.get('asset_id')} — {row.get('title') or ''} — {row.get('file_name') or ''}"
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=attachment_id, entity_label=ENTITY_LABEL,
                          record_label=label, before=before, after=after)

    def add(self, asset_id: int, file: str | Path | dict[str, Any], title: Any = None, category: Any = None,
            notes: Any = None) -> int:
        """إضافة مرفق (``file`` = مسار أو ناتج ``read_file``) ← رقم المرفق."""
        self._require("edit")
        info = file if isinstance(file, dict) else self.read_file(file)
        ext = self.validate_file(info["file_name"], len(info["file_data"]))
        meta = self._meta(title or Path(info["file_name"]).stem, category or suggest_category(ext), notes)
        data = {**meta, "asset_id": int(asset_id), "file_name": info["file_name"][:255], "file_ext": ext,
                "mime_type": info.get("mime_type") or MIME_BY_EXTENSION[ext], "file_size": len(info["file_data"]),
                "file_hash": file_hash(info["file_data"])}
        try:
            with self.db.atomic() as tx:
                asset = self.repository.lock_asset(int(asset_id), tx)
                if asset is None:
                    raise BusinessError("الأصل ده مش موجود (ممكن يكون اتمسح من جهاز تاني) — دوس «تحديث».")
                same = self.repository.by_hash(int(asset_id), data["file_hash"], ex=tx)
                if same is not None:
                    raise BusinessError(f"الملف ده متضاف قبل كده على الأصل {asset['code']} باسم «{same['title']}» "
                                        "(نفس المحتوى).")
                new_id = self.repository.insert(data, info["file_data"], ex=tx)
                self._record(tx, "create", new_id, None, self.repository.get(new_id, ex=tx), asset)
        except psycopg.errors.UniqueViolation as exc:            # جهاز تاني ضاف نفس الملف في نفس اللحظة
            raise BusinessError("الملف ده لسه متضاف على نفس الأصل من جهاز تاني (نفس المحتوى) — دوس «تحديث».") \
                from exc
        except (psycopg.errors.RaiseException, psycopg.errors.CheckViolation) as exc:
            raise _db_message(exc) from exc
        return new_id

    def update_meta(self, attachment_id: int, title: Any, category: Any, notes: Any = None,
                    expected_version: int | None = None) -> None:
        """تعديل العنوان والتصنيف والملاحظات (الملف نفسه ثابت)."""
        self._require("edit")
        meta = self._meta(title, category, notes)
        try:
            with self.db.atomic() as tx:
                before = self.repository.get(int(attachment_id), ex=tx, for_update=True)
                self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=attachment_id)
                if before is None:
                    raise BusinessError("المرفق ده اتمسح من جهاز تاني — دوس «تحديث».")
                updated = self.repository.update_meta(int(attachment_id), meta, ex=tx,
                                                      expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=attachment_id)
                self._record(tx, "update", int(attachment_id), before, self.repository.get(int(attachment_id), ex=tx))
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def delete(self, attachment_id: int, expected_version: int | None = None) -> None:
        """مسح مرفق (نهائي من القاعدة) — بالإصدار اللي الشاشة شافته."""
        self._require("delete")
        try:
            with self.db.atomic() as tx:
                before = self.repository.get(int(attachment_id), ex=tx, for_update=True)
                self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=attachment_id)
                if before is None:
                    raise BusinessError("المرفق ده اتمسح من جهاز تاني — دوس «تحديث».")
                deleted = self.repository.delete(int(attachment_id), ex=tx, expected_version=expected_version)
                self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=attachment_id)
                self._record(tx, "delete", int(attachment_id), before, None)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
