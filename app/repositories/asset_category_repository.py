"""SQL فئات الأصول الثابتة (``acc.asset_categories`` — سكريبت 0060 + 0061) — نافذة «📂 الفئات» (المرحلة 10ب «د»).

* الكود ``FAC-01`` محسوب في القاعدة من المسلسل ``seq`` (البرنامج بيكتب المسلسل بس — جوه advisory lock عشان
  جهازين بيضيفوا فئة في نفس اللحظة مايخدوش نفس المسلسل).
* القائمة بتجيب الحسابات التلاتة وعدد الأصول على كل فئة في نفس الاستعلام.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

CODE_PREFIX = "FAC-"
_CODE_LOCK = "SELECT pg_advisory_xact_lock(hashtext('acc.asset_categories.code'))"
_NEXT_SEQ = "SELECT coalesce(max(seq), 0) + 1 FROM acc.asset_categories"
STATUSES = ("all", "active", "inactive")

# الأعمدة اللي بتتكتب مع الإضافة · واللي بتتعدّل (حساب الأصل والمجمع ثابتين بعد الإضافة).
INSERT_FIELDS = ("seq", "name_ar", "asset_account_id", "accum_account_id", "expense_account_id", "default_life_years",
                 "default_method", "is_active", "owns_asset_account", "owns_accum_account")
UPDATE_FIELDS = ("name_ar", "expense_account_id", "default_life_years", "default_method", "is_active")

# الحسابات اللي ينفع تتربط بفئة (نفس حماية acc.asset_categories_guard + من غير أدوار نظامية).
USABLE_ASSET = ("a.is_leaf AND a.is_active AND a.account_type = 'asset' AND a.classification = 'noncurrent' "
                "AND a.nature = 'dr' AND a.role_code IS NULL")
USABLE_ACCUM = ("a.is_leaf AND a.is_active AND a.account_type = 'asset' AND a.nature = 'cr' "
                "AND (a.role_code IS NULL OR a.role_code = 'depr')")
USABLE_EXPENSE = ("a.is_leaf AND a.is_active AND a.account_type = 'expense' AND a.role_code IS NULL "
                  "AND a.classification <> 'cogs'")
# الحسابات الرئيسية اللي الحساب الجديد بيتعمل تحتها (12 للأصل · 1209 للمجمع).
ASSET_PARENT = ("NOT a.is_leaf AND a.is_active AND a.account_type = 'asset' AND a.classification = 'noncurrent' "
                "AND a.nature = 'dr' AND a.level >= 2 AND a.level < 5")
ACCUM_PARENT = "NOT a.is_leaf AND a.is_active AND a.account_type = 'asset' AND a.nature = 'cr' AND a.level < 5"

_SELECT = """
    SELECT c.id, c.seq, c.code, c.name_ar, c.default_life_years, c.default_method, c.is_active, c.row_version,
           c.owns_asset_account, c.owns_accum_account, c.created_at, c.updated_at,
           c.asset_account_id, a.code AS asset_account_code, a.name_ar AS asset_account_name,
           c.accum_account_id, d.code AS accum_account_code, d.name_ar AS accum_account_name,
           c.expense_account_id, e.code AS expense_account_code, e.name_ar AS expense_account_name,
           (SELECT count(*) FROM acc.fixed_assets f WHERE f.category_id = c.id) AS asset_count
    FROM acc.asset_categories c
    JOIN acc.accounts a ON a.id = c.asset_account_id
    JOIN acc.accounts d ON d.id = c.accum_account_id
    JOIN acc.accounts e ON e.id = c.expense_account_id
"""


def format_code(seq: int) -> str:
    """نفس معادلة العمود المحسوب في القاعدة: FAC-01 … FAC-99 ← FAC-100."""
    seq = int(seq)
    return f"{CODE_PREFIX}{seq:02d}" if seq < 100 else f"{CODE_PREFIX}{seq}"


class AssetCategoryRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- القراية ---------------------------------------------------------------
    def list_categories(self, status: str = "all", ex: Executor | None = None) -> list[dict]:
        where = {"active": " WHERE c.is_active", "inactive": " WHERE NOT c.is_active"}.get(status, "")
        return self._x(ex).fetch_all(_SELECT + where + " ORDER BY c.seq")

    def get_category(self, category_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_SELECT + " WHERE c.id = %s" + (" FOR UPDATE OF c" if for_update else ""),
                                     [category_id])

    def name_taken(self, name: str, exclude_id: int | None = None, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, code, name_ar FROM acc.asset_categories WHERE lower(btrim(name_ar)) = lower(btrim(%s)) "
            "AND id IS DISTINCT FROM %s", [name, exclude_id])

    def categories_on_account(self, account_id: int, column: str, exclude_id: int | None = None,
                              ex: Executor | None = None) -> list[dict]:
        """الفئات التانية اللي على نفس الحساب (``column`` = asset_account_id / accum_account_id)."""
        if column not in ("asset_account_id", "accum_account_id"):
            raise ValueError(column)
        return self._x(ex).fetch_all(
            f"SELECT id, code, name_ar FROM acc.asset_categories WHERE {column} = %s AND id IS DISTINCT FROM %s "
            "ORDER BY seq", [account_id, exclude_id])

    def account_has_lines(self, account_id: int, ex: Executor | None = None) -> bool:
        """عليه سطور قيود (أي حالة) — الحساب اللي اتعمل مع الفئة مايتمسحش معاها ساعتها."""
        return bool(self._x(ex).fetch_value(
            "SELECT EXISTS (SELECT 1 FROM acc.journal_lines WHERE account_id = %s)", [account_id]))

    # ---- الحسابات ----------------------------------------------------------------
    def _accounts(self, cond: str, ex: Executor | None) -> list[dict]:
        return self._x(ex).fetch_all(
            f"SELECT a.id, a.code, a.name_ar, a.level FROM acc.accounts a WHERE {cond} ORDER BY a.code")

    def usable_asset_accounts(self, ex: Executor | None = None) -> list[dict]:
        return self._accounts(USABLE_ASSET, ex)

    def usable_accum_accounts(self, ex: Executor | None = None) -> list[dict]:
        return self._accounts(USABLE_ACCUM, ex)

    def usable_expense_accounts(self, ex: Executor | None = None) -> list[dict]:
        return self._accounts(USABLE_EXPENSE, ex)

    def asset_parents(self, ex: Executor | None = None) -> list[dict]:
        return self._accounts(ASSET_PARENT, ex)

    def accum_parents(self, ex: Executor | None = None) -> list[dict]:
        return self._accounts(ACCUM_PARENT, ex)

    def default_expense_account_id(self, ex: Executor | None = None) -> int | None:
        """المفتاح الافتراضي «مصروف الإهلاك» (depr_exp — 5211)."""
        return self._x(ex).fetch_value("SELECT account_id FROM acc.default_accounts WHERE key = 'depr_exp'")

    # ---- الكتابة ---------------------------------------------------------------
    def next_seq(self, ex: Executor) -> int:
        """المسلسل الجاي (جوه قفل الترقيم — لازم ``ex`` يبقى الـ Tx اللي هيعمل الإضافة)."""
        ex.execute(_CODE_LOCK)
        return int(ex.fetch_value(_NEXT_SEQ))

    def suggested_code(self, ex: Executor | None = None) -> str:
        """للعرض بس في وضع «جديدة» (الرقم الفعلي وقت الحفظ جوه القفل)."""
        return format_code(int(self._x(ex).fetch_value(_NEXT_SEQ)))

    def insert_category(self, data: dict[str, Any], ex: Executor) -> int:
        cols = ", ".join(INSERT_FIELDS)
        marks = ", ".join(["%s"] * len(INSERT_FIELDS))
        return int(ex.fetch_value(f"INSERT INTO acc.asset_categories ({cols}) VALUES ({marks}) RETURNING id",
                                  [data[f] for f in INSERT_FIELDS]))

    def update_category(self, category_id: int, data: dict[str, Any], ex: Executor,
                        expected_version: int | None = None) -> int:
        """بيرجّع عدد الصفوف (0 = الإصدار اتغيّر من جهاز تاني)."""
        sets = ", ".join(f"{f} = %s" for f in UPDATE_FIELDS)
        cond, extra = version_clause(expected_version)
        return ex.execute(f"UPDATE acc.asset_categories SET {sets} WHERE id = %s{cond}",
                          [data[f] for f in UPDATE_FIELDS] + [category_id, *extra])

    def set_active(self, category_id: int, active: bool, ex: Executor, expected_version: int | None = None) -> int:
        cond, extra = version_clause(expected_version)
        return ex.execute("UPDATE acc.asset_categories SET is_active = %s WHERE id = %s" + cond,
                          [active, category_id, *extra])

    def delete_category(self, category_id: int, ex: Executor, expected_version: int | None = None) -> int:
        cond, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM acc.asset_categories WHERE id = %s" + cond, [category_id, *extra])
