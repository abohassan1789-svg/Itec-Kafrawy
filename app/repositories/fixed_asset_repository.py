"""SQL «سجل الأصول الثابتة» (``acc.fixed_assets`` + ``acc.asset_categories`` — سكريبت 0060).

* الكود ``AST-001`` محسوب في القاعدة من المسلسل ``seq`` (البرنامج بيكتب المسلسل بس — جوه advisory lock عشان
  جهازين بيضيفوا في نفس اللحظة مايخدوش نفس المسلسل).
* الترحيل وإلغاؤه = تغيير ``status`` بس، والقاعدة بتصرف رقم القيد FA جوه قفل العدّاد وبتحسب الضريبة والإجمالي.
* القائمة بفلتر (الفئة · الحالة · كلمة) وصفحات · الكود الكامل من الـ unique على ``seq``.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

CODE_PREFIX = "AST-"
_FULL_CODE = re.compile(r"^AST-(\d+)$", re.IGNORECASE)
_CODE_LOCK = "SELECT pg_advisory_xact_lock(hashtext('acc.fixed_assets.code'))"
_NEXT_SEQ = "SELECT coalesce(max(seq), 0) + 1 FROM acc.fixed_assets"
STATUSES = ("all", "draft", "posted")

# البيانات المالية (بتتعدّل والأصل مسودة بس) + الإدارية (بتتعدّل بعد الترحيل بصلاحية).
FIELDS = ("name_ar", "category_id", "acquisition_kind", "opening_registered", "purchase_date", "depreciation_start",
          "cost", "salvage_value", "life_years", "method", "declining_rate", "opening_accum", "source_kind",
          "treasury_id", "bank_account_id", "supplier_id", "tax_code_id")
ADMIN_FIELDS = ("custodian_employee_id", "location", "serial_no", "invoice_ref", "notes", "depreciation_frozen")


def format_code(seq: int) -> str:
    """نفس معادلة العمود المحسوب في القاعدة: AST-001 … AST-999 ← AST-1000."""
    seq = int(seq)
    return f"{CODE_PREFIX}{seq:03d}" if seq < 1000 else f"{CODE_PREFIX}{seq}"


_SELECT = """
    SELECT f.id, f.seq, f.code, f.name_ar, f.category_id, f.acquisition_kind, f.opening_registered, f.purchase_date,
           f.depreciation_start, f.entry_date, f.fiscal_year_id, f.cost, f.salvage_value, f.life_years, f.method,
           f.declining_rate, f.opening_accum, f.source_kind, f.treasury_id, f.bank_account_id, f.supplier_id,
           f.tax_code_id, f.vat_rate, f.vat_amount, f.total_amount, f.entry_no, f.custodian_employee_id, f.location,
           f.serial_no, f.invoice_ref, f.notes, f.depreciation_frozen, f.status, f.created_by, f.posted_at,
           f.posted_by, f.created_at, f.updated_at, f.row_version,
           y.year_code, y.status AS year_status,
           c.code AS category_code, c.name_ar AS category_name,
           c.asset_account_id, a.code AS asset_account_code, a.name_ar AS asset_account_name,
           c.accum_account_id, d.code AS accum_account_code, d.name_ar AS accum_account_name,
           c.expense_account_id, e.code AS expense_account_code, e.name_ar AS expense_account_name,
           t.code AS treasury_code, t.name_ar AS treasury_name, ba.code AS bank_code, b.name_ar AS bank_name,
           s.code AS supplier_code, s.name_ar AS supplier_name, em.name_ar AS custodian_name,
           cu.username AS created_by_name, pu.username AS posted_by_name,
           ds.doc_no AS disposal_no, ds.status AS disposal_status, ds.kind AS disposal_kind
    FROM acc.fixed_assets f
    JOIN core.fiscal_years y ON y.id = f.fiscal_year_id
    JOIN acc.asset_categories c ON c.id = f.category_id
    JOIN acc.accounts a ON a.id = c.asset_account_id
    JOIN acc.accounts d ON d.id = c.accum_account_id
    JOIN acc.accounts e ON e.id = c.expense_account_id
    LEFT JOIN cash.treasuries t ON t.id = f.treasury_id
    LEFT JOIN cash.bank_accounts ba ON ba.id = f.bank_account_id
    LEFT JOIN cash.banks b ON b.id = ba.bank_id
    LEFT JOIN party.suppliers s ON s.id = f.supplier_id
    LEFT JOIN party.employees em ON em.id = f.custodian_employee_id
    LEFT JOIN sec.app_users cu ON cu.id = f.created_by
    LEFT JOIN sec.app_users pu ON pu.id = f.posted_by
    LEFT JOIN acc.asset_disposal_lines dl ON dl.asset_id = f.id          -- بيع / استبعاد (0064 — مستند واحد للأصل)
    LEFT JOIN acc.asset_disposals ds ON ds.id = dl.disposal_id
"""

_LIST = """
    SELECT f.id, f.code, f.name_ar, f.category_id, c.name_ar AS category_name, f.acquisition_kind,
           f.opening_registered, f.purchase_date, f.depreciation_start, f.cost, f.salvage_value, f.life_years,
           f.method, f.declining_rate, f.opening_accum, f.total_amount, f.entry_no, f.status, f.serial_no,
           f.location, f.depreciation_frozen, em.name_ar AS custodian_name
    FROM acc.fixed_assets f
    JOIN acc.asset_categories c ON c.id = f.category_id
    LEFT JOIN party.employees em ON em.id = f.custodian_employee_id
"""


class FixedAssetRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- القائمة ---------------------------------------------------------------
    @staticmethod
    def _where(category_id: int | None, status: str, keyword: str) -> tuple[str, list[Any]]:
        conds: list[str] = []
        params: list[Any] = []
        if category_id:
            conds.append("f.category_id = %s")
            params.append(int(category_id))
        if status in ("draft", "posted"):
            conds.append("f.status = %s")
            params.append(status)
        keyword = keyword.strip()
        full = _FULL_CODE.match(keyword)
        if full:
            conds.append("f.seq = %s")                                 # من الـ unique على طول
            params.append(int(full.group(1)))
        elif keyword:
            like = f"%{keyword}%"
            conds.append("(f.name_ar ILIKE %s OR f.serial_no ILIKE %s OR f.location ILIKE %s OR f.notes ILIKE %s "
                         "OR f.invoice_ref ILIKE %s OR f.entry_no ILIKE %s OR em.name_ar ILIKE %s)")
            params += [like] * 7
        return (" WHERE " + " AND ".join(conds)) if conds else "", params

    def list_assets(self, category_id: int | None = None, status: str = "all", keyword: str = "",
                    limit: int | None = None, offset: int = 0, ex: Executor | None = None) -> list[dict]:
        where, params = self._where(category_id, status, keyword)
        sql = _LIST + where + " ORDER BY f.seq DESC"
        if limit is not None:
            sql += " LIMIT %s OFFSET %s"
            params += [limit, offset]
        return self._x(ex).fetch_all(sql, params)

    def count_assets(self, category_id: int | None = None, status: str = "all", keyword: str = "",
                     ex: Executor | None = None) -> dict:
        where, params = self._where(category_id, status, keyword)
        return self._x(ex).fetch_one(
            "SELECT count(*) AS total, count(*) FILTER (WHERE f.status = 'draft') AS drafts, "
            "count(*) FILTER (WHERE f.status = 'posted') AS posted, "
            "coalesce(sum(f.cost) FILTER (WHERE f.status = 'posted'), 0) AS posted_cost "
            "FROM acc.fixed_assets f LEFT JOIN party.employees em ON em.id = f.custodian_employee_id" + where,
            params)

    def latest_id(self, ex: Executor | None = None) -> int | None:
        return self._x(ex).fetch_value("SELECT id FROM acc.fixed_assets ORDER BY seq DESC LIMIT 1")

    # ---- الأصل -------------------------------------------------------------------
    def get_asset(self, asset_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_SELECT + " WHERE f.id = %s" + (" FOR UPDATE OF f" if for_update else ""),
                                     [asset_id])

    def next_code(self, ex: Executor | None = None) -> str:
        """الكود اللي هياخده الأصل الجديد (للعرض بس — المسلسل الحقيقي وقت الحفظ جوه القفل)."""
        return format_code(int(self._x(ex).fetch_value(_NEXT_SEQ)))

    def insert_asset(self, data: dict[str, Any], ex: Executor) -> int:
        ex.execute(_CODE_LOCK)
        seq = int(ex.fetch_value(_NEXT_SEQ))
        cols = (*FIELDS, *ADMIN_FIELDS)
        names = ", ".join((*cols, "seq", "entry_date", "fiscal_year_id", "total_amount", "created_by"))
        marks = ", ".join(["%s"] * len(cols))
        # entry_date / fiscal_year_id / total_amount بتتحسب في الـ trigger — القيم هنا مؤقتة عشان NOT NULL.
        return int(ex.fetch_value(
            f"INSERT INTO acc.fixed_assets ({names}) VALUES ({marks}, %s, %s, "
            "(SELECT id FROM core.fiscal_years ORDER BY start_date LIMIT 1), %s, %s) RETURNING id",
            [*[data[k] for k in cols], seq, data["purchase_date"], data["cost"], data.get("user_id")]))

    def update_asset(self, asset_id: int, data: dict[str, Any], ex: Executor,
                     expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        cols = (*FIELDS, *ADMIN_FIELDS)
        sets = ", ".join(f"{k} = %s" for k in cols)
        return ex.execute(f"UPDATE acc.fixed_assets SET {sets} WHERE id = %s AND status = 'draft'" + clause,
                          [*[data[k] for k in cols], asset_id, *extra])

    def update_admin(self, asset_id: int, data: dict[str, Any], ex: Executor,
                     expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        sets = ", ".join(f"{k} = %s" for k in ADMIN_FIELDS)
        return ex.execute(f"UPDATE acc.fixed_assets SET {sets} WHERE id = %s" + clause,
                          [*[data[k] for k in ADMIN_FIELDS], asset_id, *extra])

    def set_status(self, asset_id: int, status: str, user_id: int | None, ex: Executor,
                   expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("UPDATE acc.fixed_assets SET status = %s, posted_by = %s WHERE id = %s" + clause,
                          [status, user_id if status == "posted" else None, asset_id, *extra])

    def delete_asset(self, asset_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM acc.fixed_assets WHERE id = %s" + clause, [asset_id, *extra])

    def serial_owner(self, serial_no: str, exclude_id: int | None = None, ex: Executor | None = None) -> dict | None:
        """أصل تاني بنفس الرقم المسلسل (تحذير بس)."""
        return self._x(ex).fetch_one(
            "SELECT id, code, name_ar FROM acc.fixed_assets WHERE serial_no = %s AND id IS DISTINCT FROM %s "
            "ORDER BY seq LIMIT 1", [serial_no, exclude_id])

    # ---- الفئات والاختيارات --------------------------------------------------------
    def categories(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT c.id, c.seq, c.code, c.name_ar, c.default_life_years, c.default_method, c.is_active, "
            "c.row_version, c.asset_account_id, a.code AS asset_account_code, a.name_ar AS asset_account_name, "
            "c.accum_account_id, d.code AS accum_account_code, d.name_ar AS accum_account_name, "
            "c.expense_account_id, e.code AS expense_account_code, e.name_ar AS expense_account_name, "
            "(SELECT count(*) FROM acc.fixed_assets f WHERE f.category_id = c.id) AS asset_count "
            "FROM acc.asset_categories c JOIN acc.accounts a ON a.id = c.asset_account_id "
            "JOIN acc.accounts d ON d.id = c.accum_account_id JOIN acc.accounts e ON e.id = c.expense_account_id "
            "ORDER BY c.seq")

    def category(self, category_id: int, ex: Executor | None = None) -> dict | None:
        return next((c for c in self.categories(ex) if c["id"] == int(category_id)), None)

    def supplier_choices(self, ex: Executor | None = None, supplier_id: int | None = None) -> list[dict]:
        """كل الموردين (وقت البحث) أو مورد واحد بـ ``supplier_id``."""
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar, is_active FROM party.suppliers "
            "WHERE %(id)s::int IS NULL OR id = %(id)s ORDER BY seq", {"id": supplier_id})

    def employee_choices(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name_ar, job_title, is_active FROM party.employees ORDER BY seq")

    def vat_code(self, ex: Executor | None = None) -> dict | None:
        """كود «ض.ق.م» بتاع التشيك بوكس: ضريبة إضافة نشطة للمشتريات (VAT14 الأول) — نفس المصروفات."""
        return self._x(ex).fetch_one(
            "SELECT id, code, name_ar, rate FROM acc.tax_codes WHERE is_active AND kind = 'add' AND NOT is_exempt "
            "AND rate > 0 AND applies_to IN ('both', 'purch') ORDER BY (code = 'VAT14') DESC, calc_order, id LIMIT 1")

    def tax_code(self, tax_code_id: int, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one("SELECT id, code, name_ar, rate, is_active FROM acc.tax_codes WHERE id = %s",
                                     [tax_code_id])

    def first_year_start(self, ex: Executor | None = None) -> date | None:
        """أول يوم في أول سنة في البرنامج (تاريخ قيد الأصل القديم)."""
        return self._x(ex).fetch_value("SELECT min(start_date) FROM core.fiscal_years")

    def lock_source(self, source_kind: str, source_id: int, ex: Executor) -> dict | None:
        """قفل صف الخزنة / الحساب البنكي ``FOR UPDATE`` (قبل حساب الرصيد وقت الترحيل)."""
        if source_kind == "treasury":
            return ex.fetch_one("SELECT id, account_id FROM cash.treasuries WHERE id = %s FOR UPDATE", [source_id])
        return ex.fetch_one("SELECT id, account_id, coalesce(overdraft_limit, 0) AS overdraft_limit "
                            "FROM cash.bank_accounts WHERE id = %s FOR UPDATE", [source_id])

    # ---- مقارنة «متسجّل في الأرصدة الافتتاحية» برصيد الحساب ------------------------------
    def registered_totals(self, category_id: int, ex: Executor | None = None) -> dict:
        """مجموع تكلفة ومجمع الأصول القديمة المرحّلة «متسجّلة في الأرصدة الافتتاحية» على حساب الفئة ومجمعها —
        بيجمع كل الفئات اللي على نفس الحساب (نافذة «📂 الفئات» بتسمح بكذا فئة على نفس الحساب — 0061)."""
        return self._x(ex).fetch_one(
            "SELECT coalesce(sum(f.cost) FILTER (WHERE c.asset_account_id = x.asset_account_id), 0) AS cost, "
            "coalesce(sum(f.opening_accum) FILTER (WHERE c.accum_account_id = x.accum_account_id), 0) AS accum, "
            "count(*) FILTER (WHERE c.asset_account_id = x.asset_account_id) AS n "
            "FROM acc.asset_categories x "
            "JOIN acc.asset_categories c ON c.asset_account_id = x.asset_account_id "
            "OR c.accum_account_id = x.accum_account_id "
            "JOIN acc.fixed_assets f ON f.category_id = c.id AND f.status = 'posted' AND f.opening_registered "
            "WHERE x.id = %s", [category_id])

    def opening_balance(self, account_id: int, ex: Executor | None = None) -> Decimal:
        """رصيد الحساب (مدين − دائن) في قيد «الأرصدة الافتتاحية» المرحّل."""
        return Decimal(self._x(ex).fetch_value(
            "SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            "AND e.source_type = 'opening_balance' WHERE l.account_id = %s", [account_id]))

    def disposal_doc(self, asset_id: int, ex: Executor | None = None) -> dict | None:
        """مستند البيع / الاستبعاد اللي الأصل فيه (مسودة أو مرحّل — 0064) أو ``None``."""
        return self._x(ex).fetch_one(
            "SELECT d.id, d.doc_no, d.status, d.kind, d.disposal_date FROM acc.asset_disposal_lines l "
            "JOIN acc.asset_disposals d ON d.id = l.disposal_id WHERE l.asset_id = %s", [asset_id])
