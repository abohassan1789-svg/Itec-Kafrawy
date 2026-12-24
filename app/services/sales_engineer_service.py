"""مهندسين المبيعات (المرحلة 12ب — النموذج 1 من غير القايمة، اختيار المستخدم 2026-12-23).

* الكود ``ENG-001`` بيتولّد لوحده جوه قفل وثابت · الاسم مايتكررش (والهمزة مابتفرقش).
* **رصيد أول المدة**: مبلغ موجب + الجنب (``cr`` = له · ``dr`` = عليه)، وبيتخزّن بإشارته (له موجب وعليه سالب).
  تاريخه الجاهز أول يوم في السنة المفتوحة وبيتغيّر لأي يوم جوه سنة مفتوحة.
* الحفظ بيرحّل قيد الرصيد لوحده (``engineer_opening``) **في نفس الـ transaction**: رصيد أو تاريخ اتغيّر ← القيد
  القديم بيتلغي والجديد بيترحّل · الرصيد صفر ← من غير قيد · الرصيد زي ما هو ← القيد مابيتلمسش.
* **النسبة مش هنا** — مكانها أمر التوريد.
* القايمة والكروت (طلب المستخدم 2026-12-23): المستحق والمدفوع والمتبقي من القيود المترحّلة بس.
* «إيقاف / تفعيل» (طلب المستخدم 2026-12-23): الموقوف مابيتختارش في حركة جديدة، ورصيده مابيتغيّرش غير بعد التفعيل.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.journal_repository import JournalRepository
from app.repositories.sales_engineer_repository import OPENING_DOC, SalesEngineerRepository, format_code
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.journal_service import parse_money
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService

ENTITY, ENTITY_LABEL = "party.sales_engineers", "مهندس مبيعات"
PERM = "sales.sales_engineers"
NOT_FOUND = "المهندس ده مش موجود (ممكن يكون اتمسح)."
SIDES = {"cr": "له", "dr": "عليه"}
OPENING_TEXT = "رصيد أول المدة لمهندس المبيعات"
FILTERS = {"all": lambda r: True, "active": lambda r: r["is_active"], "stopped": lambda r: not r["is_active"],
           "owed": lambda r: r["left"] > 0}
_HAMZA = str.maketrans("أإآ", "ااا")
# (المفتاح، الاسم، أقصى طول) للخانات النصية الاختيارية
_TEXTS = (("phone", "رقم الهاتف", 30), ("address", "العنوان", 300))


class SalesEngineerService:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.repository = SalesEngineerRepository(self.db)
        self.journal = JournalRepository(self.db)
        self.audit = AuditService(self.db)
        self.posting = PostingService(self.db, audit=self.audit)
        self.guard = ConcurrencyGuard(self.db)

    # ---- قراية -------------------------------------------------------------
    def list_engineers(self) -> list[dict[str, Any]]:
        """كل المهندسين (نافذة البحث F1 وتصدير الإكسل)."""
        PermissionService.require(f"{PERM}.view")
        return self.repository.list_engineers()

    def overview(self, keyword: str = "", status: str = "all") -> dict[str, Any]:
        """القايمة بالبحث والفلتر + إجماليات الكروت (على **كل** المهندسين) — من نفس الاستعلام."""
        PermissionService.require(f"{PERM}.view")
        everyone = self.repository.list_balances()
        needle = " ".join(keyword.split()).translate(_HAMZA).casefold()
        rows = [r for r in everyone if FILTERS[status](r) and any(
            needle in (r[k] or "").translate(_HAMZA).casefold() for k in ("code", "name_ar", "phone"))]
        active = sum(1 for r in everyone if r["is_active"])
        totals = {"count": len(everyone), "active": active, "stopped": len(everyone) - active}
        totals |= {k: sum((r[k] for r in everyone), Decimal("0")) for k in ("due", "paid", "left")}
        return {"rows": rows, "totals": totals}

    def engineer_orders(self, engineer_id: int) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        return self.repository.engineer_orders(int(engineer_id))

    def get_engineer(self, engineer_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{PERM}.view")
        return self.repository.get_engineer(int(engineer_id))

    def new_defaults(self) -> dict[str, Any]:
        return {"code": self.repository.suggested_code(),
                "opening_date": self.repository.first_open_day() or date(date.today().year, 1, 1)}

    # ---- الحفظ -------------------------------------------------------------
    @staticmethod
    def _clean(data: dict[str, Any]) -> dict[str, Any]:
        name = " ".join((data.get("name_ar") or "").split())
        if not name:
            raise BusinessError("اسم المهندس مطلوب.")
        if len(name) > 200:
            raise BusinessError("«الاسم» أطول من المسموح (200 حرف).")
        clean: dict[str, Any] = {"name_ar": name}
        for key, label, size in _TEXTS:
            value = (data.get(key) or "").strip() or None
            if value and len(value) > size:
                raise BusinessError(f"«{label}» أطول من المسموح ({size} حرف).")
            clean[key] = value
        amount = parse_money(data.get("opening_amount"), "رصيد أول المدة")
        day = data.get("opening_date") or None
        if isinstance(day, datetime):
            day = day.date()
        if amount and day is None:
            raise BusinessError("اكتب تاريخ رصيد أول المدة.")
        clean["opening_balance"] = -amount if data.get("opening_side") == "dr" else amount
        clean["opening_date"] = day
        return clean

    def save_engineer(self, engineer_id: int | None, data: dict[str, Any], expected_version: int | None = None) -> int:
        PermissionService.require(f"{PERM}.create" if engineer_id is None else f"{PERM}.edit")
        PermissionService.require(f"{PERM}.save")
        clean = self._clean(data)
        try:
            with self.db.atomic() as tx:
                return self._save(tx, engineer_id, clean, expected_version)
        except psycopg.errors.UniqueViolation as exc:            # جهازين غيّروا لنفس الاسم في نفس اللحظة
            raise BusinessError(f"فيه مهندس بنفس الاسم «{clean['name_ar']}» اتسجل من جهاز تاني.") from exc

    def _save(self, tx: Executor, engineer_id: int | None, clean: dict[str, Any], expected_version: int | None) -> int:
        before = None
        if engineer_id is None:
            seq = self.repository.next_seq(tx)                   # جوه قفل الترقيم
        else:
            engineer_id = int(engineer_id)
            before = self.repository.get_engineer(engineer_id, ex=tx, for_update=True)
            self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=engineer_id)
            if before is None:
                raise BusinessError(NOT_FOUND)
            seq = before["seq"]                                  # الكود ثابت بعد الإضافة
        taken = self.repository.name_taken(clean["name_ar"], engineer_id, ex=tx)
        if taken:
            raise BusinessError(f"فيه مهندس بنفس الاسم «{taken['name_ar']}» ({taken['code']}) — "
                                "لو شخص تاني ميّزه (مثلاً اسم الأب).")
        if before is None:
            engineer_id = self.repository.insert_engineer(seq, clean, ex=tx)
        else:
            updated = self.repository.update_engineer(engineer_id, clean, ex=tx, expected_version=expected_version)
            self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=engineer_id)
        code = format_code(seq)
        self._post_opening(tx, engineer_id, code, before, clean)
        self.audit.record(tx, action="create" if before is None else "update", entity=ENTITY, entity_id=engineer_id,
                          entity_label=ENTITY_LABEL, record_label=f"{code} {clean['name_ar']}", before=before,
                          after=self.repository.get_engineer(engineer_id, ex=tx))
        return engineer_id

    # ---- قيد رصيد أول المدة ---------------------------------------------------
    def _post_opening(self, tx: Executor, engineer_id: int, code: str, before: dict | None, after: dict) -> None:
        """القيد يطابق الرصيد والتاريخ الجداد (لو اتغيّروا بس)."""
        old = Decimal(before["opening_balance"]) if before else Decimal("0")
        new = after["opening_balance"]
        if old == new and (not new or before["opening_date"] == after["opening_date"]):
            return
        if before and not before["is_active"]:
            raise BusinessError("المهندس موقوف — فعّله الأول عشان تغيّر رصيد أول المدة.")
        if old:
            self._need_open_year(tx, before["opening_date"])
        if not new:
            self.posting.unpost_document(tx, doc_type=OPENING_DOC, source_id=engineer_id)
            return
        self._need_open_year(tx, after["opening_date"])
        self.posting.post_document(
            tx, doc_type=OPENING_DOC, source_id=engineer_id, source_no=code, entry_date=after["opening_date"],
            description=OPENING_TEXT, lines=[PostingLine("payable", new, party=("engineer", engineer_id)),
                                             PostingLine("opening", new)])

    def _need_open_year(self, tx: Executor, day: date) -> None:
        year = self.journal.year_for(day, ex=tx)
        if year is None:
            raise BusinessError(f"تاريخ رصيد أول المدة ⁦{day:%d/%m/%Y}⁩ برّه السنين المالية المتسجلة — "
                                "اختار يوم جوه السنة المالية المفتوحة.")
        if year["status"] != "open":
            raise BusinessError(f"السنة المالية {year['year_code']} مقفولة — رصيد أول المدة بتاريخها مايتغيّرش.")

    # ---- إيقاف / حذف ---------------------------------------------------------
    def _locked(self, tx: Executor, engineer_id: int, expected_version: int | None) -> dict[str, Any]:
        row = self.repository.get_engineer(engineer_id, ex=tx, for_update=True)
        self.guard.check(tx, row, expected_version, entity=ENTITY, entity_id=engineer_id)
        if row is None:
            raise BusinessError(NOT_FOUND)
        return row

    def set_active(self, engineer_id: int, active: bool, expected_version: int | None = None) -> None:
        PermissionService.require(f"{PERM}.edit")
        PermissionService.require(f"{PERM}.save")
        engineer_id = int(engineer_id)
        with self.db.atomic() as tx:
            before = self._locked(tx, engineer_id, expected_version)
            if before["is_active"] == bool(active):
                return
            updated = self.repository.set_active(engineer_id, bool(active), ex=tx, expected_version=expected_version)
            self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=engineer_id)
            self.audit.record(tx, action="update", entity=ENTITY, entity_id=engineer_id, entity_label=ENTITY_LABEL,
                              record_label=f"{before['code']} {before['name_ar']}", before=before,
                              after=self.repository.get_engineer(engineer_id, ex=tx))

    def delete_engineer(self, engineer_id: int, expected_version: int | None = None) -> None:
        """قيد رصيد أول المدة بيتلغي معاه · عليه أمر توريد أو أي حركة تانية ← مايتمسحش."""
        PermissionService.require(f"{PERM}.delete")
        engineer_id = int(engineer_id)
        with self.db.atomic() as tx:
            before = self._locked(tx, engineer_id, expected_version)
            orders = self.repository.orders_count(engineer_id, ex=tx)
            if orders:
                raise BusinessError(f"المهندس «{before['name_ar']}» عليه أوامر توريد (عددها: {orders}) — "
                                    "وقّفه بدل ما تمسحه.")
            commissions = self.repository.commissions_count(engineer_id, ex=tx)
            if commissions:
                raise BusinessError(f"المهندس «{before['name_ar']}» عليه حركات صرف نسب (عددها: {commissions}) — "
                                    "وقّفه بدل ما تمسحه.")
            payments = self.repository.payments_count(engineer_id, ex=tx)
            if payments:
                raise BusinessError(f"المهندس «{before['name_ar']}» عليه سداد (عدده: {payments}) — وقّفه بدل ما تمسحه.")
            used = self.repository.entries_count(engineer_id, ex=tx)
            if used:
                raise BusinessError(f"المهندس «{before['name_ar']}» عليه حركات (عدد القيود: {used}) — "
                                    "وقّفه بدل ما تمسحه.")
            if before["opening_balance"]:
                self._need_open_year(tx, before["opening_date"])
                self.posting.unpost_document(tx, doc_type=OPENING_DOC, source_id=engineer_id)
            deleted = self.repository.delete_engineer(engineer_id, ex=tx, expected_version=expected_version)
            self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=engineer_id)
            self.audit.record(tx, action="delete", entity=ENTITY, entity_id=engineer_id, entity_label=ENTITY_LABEL,
                              record_label=f"{before['code']} {before['name_ar']}", before=before)
