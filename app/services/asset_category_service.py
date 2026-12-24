"""فئات الأصول الثابتة — نافذة «📂 الفئات» جوه «سجل الأصول الثابتة» (المرحلة 10ب «د» — 2026-12-06).

الفئة «زي أنواع المصروفات» (رد المستخدم: «الفئة = حساب أصل فرعي زي أنواع المصروفات» و«مجمع الإهلاك يتفرّع لكل فئة»):

* **الكود** ``FAC-01`` بيتولّد لوحده وقت الحفظ جوه قفل (``AssetCategoryRepository.next_seq``) وثابت.
* **حساب الأصل** (ثابت بعد الإضافة):
  - ``auto``: حساب فرعي جديد **باسم الفئة** في نفس الـ transaction تحت حساب رئيسي من الأصول غير المتداولة (12).
  - ``pick``: حساب موجود فرعي نشط من «الأصول غير المتداولة» مدين ومن غير دور نظامي.
* **مجمع الإهلاك** (ثابت بعد الإضافة): ``auto`` حساب جديد «مجمع إهلاك <الفئة>» تحت 1209 · ``pick`` حساب موجود
  فرعي نشط من الأصول دائن (``120901 — عام`` مسموح).
* **مصروف الإهلاك**: افتراضي = المفتاح ``depr_exp`` (5211) ويتغيّر في أي وقت.
* العمر والطريقة الافتراضيين (الأصل الجديد بياخدهم) · **الفئة اللي عليها أصول ماتتمسحش (توقف بس)** · المسح بيمسح
  الحسابات اللي اتعملت معاها (لو مفيش عليها قيود ولا فئة تانية).
* الصلاحيات = صلاحيات «سجل الأصول الثابتة» (``acc.fixed_assets``: create / edit / save / delete) — مفيش شاشة جديدة.
* كل حفظ / إيقاف / مسح في ``sec.audit_log`` في نفس الـ transaction (والحسابات اللي اتعملت معاها) + ``row_version``.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.account_repository import AccountRepository
from app.repositories.asset_category_repository import STATUSES, AssetCategoryRepository, format_code
from app.security.session import SESSION
from app.services.account_service import AccountService, code_width, next_child_code
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService

PERM = "acc.fixed_assets"
ENTITY, ENTITY_LABEL = "acc.asset_categories", "فئة أصول"
ACCOUNT_ENTITY, ACCOUNT_LABEL = "acc.accounts", "حساب"
NOT_FOUND = "الفئة دي مش موجودة (ممكن تكون اتمسحت) — دوس «تحديث»."
ACCOUNT_MODES = ("auto", "pick")
METHODS = {"straight": "قسط ثابت", "declining": "قسط متناقص"}
ASSET_PARENT_CODE, ACCUM_PARENT_CODE = "12", "1209"     # الحساب الجديد افتراضياً تحتهم
ACCUM_PREFIX = "مجمع إهلاك "
NAME_LIMIT = 120
DEFAULT_LIFE = Decimal("5")


def accum_name(category_name: str) -> str:
    """اسم المجمع اللي بيتعمل مع الفئة (نفس معادلة acc.asset_categories_sync_accounts في 0061)."""
    return (ACCUM_PREFIX + category_name)[:NAME_LIMIT]


def _label(row: dict[str, Any]) -> str:
    return f"«⁦{row['code']}⁩ {row['name_ar']}»"


def _db_message(exc: psycopg.Error) -> BusinessError:
    if isinstance(exc, psycopg.errors.UniqueViolation):
        return BusinessError("فيه فئة بنفس الاسم (ممكن تكون اتضافت من جهاز تاني دلوقتي) — دوس «تحديث».")
    if isinstance(exc, psycopg.errors.ForeignKeyViolation):
        return BusinessError("الفئة دي عليها أصول — مينفعش تتمسح (وقّفها بدل ما تمسحها).")
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


class AssetCategoryService:
    def __init__(self, db: Database | None = None, repository: AssetCategoryRepository | None = None,
                 accounts: AccountRepository | None = None, audit: AuditService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or AssetCategoryRepository(self.db)
        self.accounts = accounts or AccountRepository(self.db)
        self.audit = audit or AuditService(self.db)
        self.guard = ConcurrencyGuard(self.db)

    @staticmethod
    def can(action: str) -> bool:
        return SESSION.can(f"{PERM}.{action}")

    # ---- قراية -------------------------------------------------------------
    def list_categories(self, status: str = "all") -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        return self.repository.list_categories(status if status in STATUSES else "all")

    def get_category(self, category_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{PERM}.view")
        return self.repository.get_category(int(category_id))

    def choices(self) -> dict[str, Any]:
        """الحسابات اللي ينفع تتختار + الحسابات الرئيسية اللي الجديد بيتعمل تحتها."""
        PermissionService.require(f"{PERM}.view")
        return {"asset_accounts": self.repository.usable_asset_accounts(),
                "accum_accounts": self.repository.usable_accum_accounts(),
                "expense_accounts": self.repository.usable_expense_accounts(),
                "asset_parents": self.repository.asset_parents(),
                "accum_parents": self.repository.accum_parents()}

    def new_defaults(self, choices: dict[str, Any] | None = None) -> dict[str, Any]:
        """الفئة الجديدة: حساب جديد تحت 12 · مجمع جديد تحت 1209 · مصروف = depr_exp · 5 سنين قسط ثابت."""
        choices = choices or self.choices()

        def pick_parent(rows: list[dict], code: str) -> int | None:
            return next((r["id"] for r in rows if r["code"] == code), rows[0]["id"] if rows else None)

        return {"code": self.repository.suggested_code(), "name_ar": "", "is_active": True,
                "asset_mode": "auto", "asset_parent_id": pick_parent(choices["asset_parents"], ASSET_PARENT_CODE),
                "asset_account_id": None,
                "accum_mode": "auto", "accum_parent_id": pick_parent(choices["accum_parents"], ACCUM_PARENT_CODE),
                "accum_account_id": None,
                "expense_account_id": self.repository.default_expense_account_id(),
                "default_life_years": DEFAULT_LIFE, "default_method": "straight"}

    def suggested_account(self, parent_account_id: Any) -> dict[str, Any] | None:
        """الكود اللي الحساب الجديد هياخده (للعرض بس): ``{code, parent_code, parent_name}``."""
        if parent_account_id in (None, "", 0):
            return None
        parent = self.accounts.get_account(int(parent_account_id))
        if parent is None:
            return None
        return {"code": self._next_account_code(parent), "parent_code": parent["code"],
                "parent_name": parent["name_ar"]}

    # ---- التحقق --------------------------------------------------------------
    @staticmethod
    def _id(value: Any) -> int | None:
        return int(value) if value not in (None, "", 0) else None

    def _clean(self, data: dict[str, Any]) -> dict[str, Any]:
        name = " ".join((data.get("name_ar") or "").split())
        if not name:
            raise BusinessError("اسم الفئة مطلوب.")
        if len(name) > NAME_LIMIT:
            raise BusinessError(f"«اسم الفئة» أطول من المسموح ({NAME_LIMIT} حرف).")
        raw = str(data.get("default_life_years") if data.get("default_life_years") is not None else "").strip()
        try:
            life = Decimal(raw.replace(",", "")) if raw else None
        except InvalidOperation:
            life = None
        if life is None or not life.is_finite():
            raise BusinessError("العمر الافتراضي (بالسنين) مطلوب — رقم زي 5 أو 2.5.")
        if life <= 0 or life > 100:
            raise BusinessError("العمر الافتراضي لازم يبقى أكبر من صفر ولحد 100 سنة.")
        if life != life.quantize(Decimal("0.01")):
            raise BusinessError("العمر الافتراضي برقمين عشريين بالكتير (زي 2.5).")
        method = data.get("default_method") or "straight"
        if method not in METHODS:
            raise BusinessError("طريقة الإهلاك: «قسط ثابت» أو «قسط متناقص».")
        expense = self._id(data.get("expense_account_id"))
        if expense is None:
            raise BusinessError("اختار حساب مصروف الإهلاك.")
        return {"name_ar": name, "default_life_years": life, "default_method": method,
                "expense_account_id": expense, "is_active": bool(data.get("is_active", True))}

    # ---- الحسابات -----------------------------------------------------------------
    def _next_account_code(self, parent: dict[str, Any], ex: Executor | None = None) -> str:
        width = code_width(int(parent["level"]))
        used = self.accounts.codes_with_prefix(parent["code"], len(parent["code"]) + width, ex=ex)
        return next_child_code(parent["code"], int(parent["level"]), used)

    def _create_account(self, tx: Executor, parent_id: Any, name: str, *, accum: bool) -> int:
        """حساب فرعي جديد تحت الحساب الرئيسي المختار (جوه قفل الأب — جهازين مياخدوش نفس الكود)."""
        what = "المجمع" if accum else "حساب الأصل"
        if parent_id in (None, "", 0):
            raise BusinessError(f"اختار الحساب الرئيسي اللي {what} الجديد هيتعمل تحته "
                                f"({ACCUM_PARENT_CODE if accum else ASSET_PARENT_CODE}).")
        parent = self.accounts.get_account(int(parent_id), ex=tx, for_update=True)
        if parent is None:
            raise BusinessError("الحساب الرئيسي ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        label = _label(parent)
        if accum:
            ok = parent["account_type"] == "asset" and parent["nature"] == "cr"
            hint = f"حساب رئيسي من الأصول طبيعته دائن (زي {ACCUM_PARENT_CODE} «مجمع الإهلاك»)"
        else:
            ok = (parent["account_type"] == "asset" and parent["classification"] == "noncurrent"
                  and parent["nature"] == "dr")
            hint = f"حساب رئيسي من «الأصول غير المتداولة» (زي {ASSET_PARENT_CODE})"
        if parent["is_leaf"] or not ok:
            raise BusinessError(f"الحساب {label} مينفعش — {what} الجديد لازم يبقى تحت {hint}.")
        if not parent["is_active"]:
            raise BusinessError(f"الحساب {label} موقوف — اختار حساب نشط.")
        if int(parent["level"]) >= 5:
            raise BusinessError(f"الحساب {label} في آخر مستوى — مينفعش يتعمل تحته حساب.")
        code = self._next_account_code(parent, ex=tx)
        if not code:
            raise BusinessError(f"مفيش أكواد فاضية تحت {label} — اختار «حساب موجود».")
        account_name = accum_name(name) if accum else name
        data = AccountService._child_defaults(parent, code)
        data.update({"name_ar": account_name, "name_en": None, "is_leaf": True, "is_active": True,
                     "role_code": None, "party_kind": None})
        account_id = self.accounts.insert_account(data, ex=tx)
        after = self.accounts.get_account(account_id, ex=tx)
        self.audit.record(tx, action="create", entity=ACCOUNT_ENTITY, entity_id=account_id,
                          entity_label=ACCOUNT_LABEL, record_label=f"{code} {account_name}", after=after)
        return account_id

    def _pick_account(self, tx: Executor, account_id: Any, kind: str) -> int:
        """``kind`` = asset · accum · expense — نفس شروط القاعدة + من غير أدوار نظامية."""
        names = {"asset": "حساب الأصل", "accum": "حساب مجمع الإهلاك", "expense": "حساب مصروف الإهلاك"}
        if account_id in (None, "", 0):
            tail = "." if kind == "expense" else " (أو «يتعمل حساب جديد»)."
            raise BusinessError(f"اختار {names[kind]} من الدليل{tail}")
        account = self.accounts.get_account(int(account_id), ex=tx)
        if account is None:
            raise BusinessError("الحساب ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        label = _label(account)
        if not account["is_leaf"]:
            raise BusinessError(f"الحساب {label} رئيسي — {names[kind]} لازم يبقى حساب فرعي.")
        if not account["is_active"]:
            raise BusinessError(f"الحساب {label} موقوف — اختار حساب نشط.")
        if kind == "asset":
            if (account["account_type"] != "asset" or account["classification"] != "noncurrent"
                    or account["nature"] != "dr"):
                raise BusinessError(f"الحساب {label} مش من «الأصول غير المتداولة» المدينة — اختار حساب تحت 12.")
            if account["role_code"]:
                raise BusinessError(f"الحساب {label} حساب نظامي — اختار حساب أصل تاني.")
        elif kind == "accum":
            if account["account_type"] != "asset" or account["nature"] != "cr":
                raise BusinessError(f"الحساب {label} مش حساب مجمع إهلاك (أصول طبيعته دائن) — اختار حساب تحت 1209.")
            if account["role_code"] not in (None, "depr"):
                raise BusinessError(f"الحساب {label} حساب نظامي — اختار حساب مجمع تاني.")
        else:
            if account["account_type"] != "expense":
                raise BusinessError(f"الحساب {label} مش من المصروفات — اختار حساب تحت «5 المصروفات».")
            if account["role_code"] or account["classification"] == "cogs":
                raise BusinessError(f"الحساب {label} حساب نظامي — اختار حساب مصروف تاني.")
        return int(account["id"])

    # ---- حفظ / إيقاف / مسح -------------------------------------------------
    def save_category(self, category_id: int | None, data: dict[str, Any],
                      expected_version: int | None = None) -> int:
        PermissionService.require(f"{PERM}.create" if category_id is None else f"{PERM}.edit")
        PermissionService.require(f"{PERM}.save")
        clean = self._clean(data)
        try:
            with self.db.atomic() as tx:
                before = None
                if category_id is not None:
                    before = self.repository.get_category(int(category_id), ex=tx, for_update=True)
                    self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=category_id)
                    if before is None:
                        raise BusinessError(NOT_FOUND)
                if before is None:
                    clean["seq"] = self.repository.next_seq(tx)         # جوه قفل الترقيم (قبل فحص الاسم)
                taken = self.repository.name_taken(clean["name_ar"], None if before is None else int(category_id),
                                                   ex=tx)
                if taken:
                    raise BusinessError(f"فيه فئة بنفس الاسم {_label(taken)}.")
                if before is None:
                    category_id = self._insert(tx, clean, data)
                else:
                    if before["expense_account_id"] != clean["expense_account_id"]:
                        self._pick_account(tx, clean["expense_account_id"], "expense")
                    accounts_before = self._owned_accounts(tx, before)
                    updated = self.repository.update_category(int(category_id), clean, ex=tx,
                                                              expected_version=expected_version)
                    self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=category_id)
                    self._record_renamed_accounts(tx, accounts_before)
                after = self.repository.get_category(int(category_id), ex=tx)
                self.audit.record(tx, action="create" if before is None else "update", entity=ENTITY,
                                  entity_id=category_id, entity_label=ENTITY_LABEL,
                                  record_label=f"{after['code']} {after['name_ar']}", before=before, after=after)
        except psycopg.Error as exc:
            raise _db_message(exc) from exc
        return int(category_id)

    def _insert(self, tx: Executor, clean: dict[str, Any], data: dict[str, Any]) -> int:
        asset_mode = data.get("asset_mode") or "pick"
        accum_mode = data.get("accum_mode") or "pick"
        if asset_mode not in ACCOUNT_MODES or accum_mode not in ACCOUNT_MODES:
            raise BusinessError("الحساب: «حساب موجود» أو «يتعمل حساب جديد».")
        self._pick_account(tx, clean["expense_account_id"], "expense")
        if asset_mode == "auto":
            clean["asset_account_id"] = self._create_account(tx, data.get("asset_parent_id"), clean["name_ar"],
                                                             accum=False)
        else:
            clean["asset_account_id"] = self._pick_account(tx, data.get("asset_account_id"), "asset")
        if accum_mode == "auto":
            clean["accum_account_id"] = self._create_account(tx, data.get("accum_parent_id"), clean["name_ar"],
                                                             accum=True)
        else:
            clean["accum_account_id"] = self._pick_account(tx, data.get("accum_account_id"), "accum")
        clean["owns_asset_account"] = asset_mode == "auto"
        clean["owns_accum_account"] = accum_mode == "auto"
        return self.repository.insert_category(clean, ex=tx)

    def _owned_accounts(self, tx: Executor, row: dict[str, Any]) -> list[dict[str, Any]]:
        ids = [row[k] for k, own in (("asset_account_id", "owns_asset_account"),
                                     ("accum_account_id", "owns_accum_account")) if row[own]]
        return [a for a in (self.accounts.get_account(int(i), ex=tx) for i in ids) if a is not None]

    def _record_renamed_accounts(self, tx: Executor, accounts_before: list[dict[str, Any]]) -> None:
        """الحساب اللي اتعمل مع الفئة اسمه اتغيّر معاها (الـ trigger) ← سطر في السجل."""
        for before in accounts_before:
            after = self.accounts.get_account(int(before["id"]), ex=tx)
            if after is not None and after["row_version"] != before["row_version"]:
                self.audit.record(tx, action="update", entity=ACCOUNT_ENTITY, entity_id=after["id"],
                                  entity_label=ACCOUNT_LABEL, record_label=f"{after['code']} {after['name_ar']}",
                                  before=before, after=after)

    def set_active(self, category_id: int, active: bool, expected_version: int | None = None) -> None:
        """«إيقاف / تفعيل» — الموقوفة مابتظهرش في اختيار الأصل الجديد (والأصول اللي عليها بتفضل زي ما هي)."""
        PermissionService.require(f"{PERM}.edit")
        PermissionService.require(f"{PERM}.save")
        try:
            with self.db.atomic() as tx:
                before = self.repository.get_category(int(category_id), ex=tx, for_update=True)
                self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=category_id)
                if before is None:
                    raise BusinessError(NOT_FOUND)
                if bool(before["is_active"]) == bool(active):
                    return
                updated = self.repository.set_active(int(category_id), bool(active), ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=category_id)
                after = self.repository.get_category(int(category_id), ex=tx)
                self.audit.record(tx, action="update", entity=ENTITY, entity_id=category_id,
                                  entity_label=ENTITY_LABEL, record_label=f"{before['code']} {before['name_ar']}",
                                  before=before, after=after)
        except psycopg.Error as exc:
            raise _db_message(exc) from exc

    def delete_category(self, category_id: int, expected_version: int | None = None) -> None:
        """المسح للفئة اللي مفيش عليها أصول بس (+ الحسابات اللي اتعملت معاها لو فاضية)."""
        PermissionService.require(f"{PERM}.delete")
        try:
            with self.db.atomic() as tx:
                before = self.repository.get_category(int(category_id), ex=tx, for_update=True)
                self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=category_id)
                if before is None:
                    raise BusinessError(NOT_FOUND)
                if before["asset_count"]:
                    raise BusinessError(f"الفئة {_label(before)} عليها {before['asset_count']} أصل — مينفعش تتمسح "
                                        "(وقّفها بدل ما تمسحها).")
                deleted = self.repository.delete_category(int(category_id), ex=tx, expected_version=expected_version)
                self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=category_id)
                self.audit.record(tx, action="delete", entity=ENTITY, entity_id=category_id,
                                  entity_label=ENTITY_LABEL, record_label=f"{before['code']} {before['name_ar']}",
                                  before=before)
                for column, own in (("asset_account_id", "owns_asset_account"),
                                    ("accum_account_id", "owns_accum_account")):
                    if before[own]:
                        self._drop_owned_account(tx, int(before[column]), column)
        except psycopg.Error as exc:
            raise _db_message(exc) from exc

    def _drop_owned_account(self, tx: Executor, account_id: int, column: str) -> None:
        if self.repository.categories_on_account(account_id, column, ex=tx):
            return
        account = self.accounts.get_account(account_id, ex=tx, for_update=True)
        if account is None or account["has_children"] or self.repository.account_has_lines(account_id, ex=tx):
            return                                                  # اتستعمل في حاجة ← يفضل في الدليل
        self.accounts.delete_account(account_id, ex=tx)
        self.audit.record(tx, action="delete", entity=ACCOUNT_ENTITY, entity_id=account_id,
                          entity_label=ACCOUNT_LABEL, record_label=f"{account['code']} {account['name_ar']}",
                          before=account)

    @staticmethod
    def format_code(seq: int) -> str:
        return format_code(seq)
