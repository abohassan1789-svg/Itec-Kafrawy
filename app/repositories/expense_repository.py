"""SQL «المصروفات» (``exp.expenses`` + ``exp.expense_allocations`` — سكريبت 0057).

* المصروف **سطر واحد**: نوع + مبلغ (+ ض.ق.م) + خزنة أو حساب بنك **بعملته** — والتحميل على أوامر التوريد في
  ``exp.expense_allocations`` (سطر للأمر الواحد · أكتر من سطر للموزّع).
* القائمة **بفلتر فترة وصفحات** (الـ index على ``expense_date DESC, id DESC``) · الرقم الكامل من الـ unique index.
* الترحيل وإلغاؤه = تغيير ``status`` بس، والقاعدة بتصرف رقم EXP جوه قفل العدّاد وبتحسب الضريبة والإجمالي.
* ``lock_source``: قفل صف الخزنة / الحساب البنكي ``FOR UPDATE`` قبل حساب الرصيد وقت الترحيل (جهازين بيصرفوا من نفس
  الخزنة ← واحد بيستنى التاني ويشوف رصيده الجديد).
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

_FULL_NO = re.compile(r"^EXP-\d{4}-\d+$", re.IGNORECASE)
STATUSES = ("all", "draft", "posted")
FIELDS = ("expense_date", "expense_type_id", "source_kind", "treasury_id", "bank_account_id", "currency_code",
          "fx_rate", "amount", "tax_code_id", "payee", "receipt_no", "description", "alloc_mode", "split_method")

_SELECT = """
    SELECT x.id, x.expense_no, x.draft_no, x.expense_date, x.fiscal_year_id, x.expense_type_id, x.source_kind,
           x.treasury_id, x.bank_account_id, x.currency_code, x.fx_rate, x.amount, x.tax_code_id, x.vat_rate,
           x.vat_amount, x.total_amount, x.total_base, x.payee, x.receipt_no, x.description, x.alloc_mode,
           x.split_method, x.status, x.created_by, x.posted_at, x.posted_by, x.created_at, x.updated_at,
           x.row_version,
           y.year_code, y.status AS year_status,
           et.code AS type_code, et.name_ar AS type_name, a.code AS account_code, a.name_ar AS account_name,
           t.code AS treasury_code, t.name_ar AS treasury_name,
           ba.code AS bank_code, b.name_ar AS bank_name,
           cu.username AS created_by_name, pu.username AS posted_by_name
    FROM exp.expenses x
    JOIN core.fiscal_years y ON y.id = x.fiscal_year_id
    JOIN exp.expense_types et ON et.id = x.expense_type_id
    JOIN acc.accounts a ON a.id = et.account_id
    LEFT JOIN cash.treasuries t ON t.id = x.treasury_id
    LEFT JOIN cash.bank_accounts ba ON ba.id = x.bank_account_id
    LEFT JOIN cash.banks b ON b.id = ba.bank_id
    LEFT JOIN sec.app_users cu ON cu.id = x.created_by
    LEFT JOIN sec.app_users pu ON pu.id = x.posted_by
"""

_LIST = """
    SELECT x.id, x.expense_no, x.draft_no, x.expense_date, x.amount, x.total_amount, x.total_base, x.currency_code,
           x.status, x.description, x.payee, x.receipt_no, x.alloc_mode, x.source_kind,
           et.code AS type_code, et.name_ar AS type_name, coalesce(t.name_ar, b.name_ar) AS source_name
    FROM exp.expenses x
    JOIN exp.expense_types et ON et.id = x.expense_type_id
    LEFT JOIN cash.treasuries t ON t.id = x.treasury_id
    LEFT JOIN cash.bank_accounts ba ON ba.id = x.bank_account_id
    LEFT JOIN cash.banks b ON b.id = ba.bank_id
"""


class ExpenseRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- القائمة ---------------------------------------------------------------
    @staticmethod
    def _where(date_from: date | None, date_to: date | None, status: str, keyword: str) -> tuple[str, list[Any]]:
        conds: list[str] = []
        params: list[Any] = []
        if date_from is not None:
            conds.append("x.expense_date >= %s")
            params.append(date_from)
        if date_to is not None:
            conds.append("x.expense_date <= %s")
            params.append(date_to)
        if status in ("draft", "posted"):
            conds.append("x.status = %s")
            params.append(status)
        keyword = keyword.strip()
        if keyword and _FULL_NO.match(keyword):
            conds.append("x.expense_no = %s")                       # من الـ unique index على طول
            params.append(keyword.upper())
        elif keyword:
            like = f"%{keyword}%"
            conds.append("(x.expense_no ILIKE %s OR x.description ILIKE %s OR x.payee ILIKE %s "
                         "OR x.receipt_no ILIKE %s OR et.name_ar ILIKE %s OR et.code = %s OR x.draft_no::text = %s)")
            params += [like, like, like, like, like, keyword.upper(), keyword]
        return (" WHERE " + " AND ".join(conds)) if conds else "", params

    def list_expenses(self, date_from: date | None, date_to: date | None, status: str = "all", keyword: str = "",
                      limit: int | None = None, offset: int = 0, ex: Executor | None = None) -> list[dict]:
        where, params = self._where(date_from, date_to, status, keyword)
        sql = _LIST + where + " ORDER BY x.expense_date DESC, x.id DESC"
        if limit is not None:
            sql += " LIMIT %s OFFSET %s"
            params += [limit, offset]
        return self._x(ex).fetch_all(sql, params)

    def count_expenses(self, date_from: date | None, date_to: date | None, status: str = "all", keyword: str = "",
                       ex: Executor | None = None) -> dict:
        where, params = self._where(date_from, date_to, status, keyword)
        return self._x(ex).fetch_one(
            "SELECT count(*) AS total, count(*) FILTER (WHERE x.status = 'draft') AS drafts, "
            "count(*) FILTER (WHERE x.status = 'posted') AS posted, "
            "coalesce(sum(x.total_base) FILTER (WHERE x.status = 'posted'), 0) AS posted_amount "
            "FROM exp.expenses x JOIN exp.expense_types et ON et.id = x.expense_type_id" + where, params)

    # ---- المصروف ----------------------------------------------------------------
    def get_expense(self, expense_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_SELECT + " WHERE x.id = %s" + (" FOR UPDATE OF x" if for_update else ""),
                                     [expense_id])

    def insert_expense(self, data: dict[str, Any], ex: Executor) -> int:
        cols = ", ".join((*FIELDS, "fiscal_year_id", "created_by"))
        marks = ", ".join(["%s"] * len(FIELDS))
        return int(ex.fetch_value(
            f"INSERT INTO exp.expenses ({cols}) VALUES ({marks}, "
            "(SELECT id FROM core.fiscal_years WHERE %s BETWEEN start_date AND end_date), %s) RETURNING id",
            [*[data[k] for k in FIELDS], data["expense_date"], data.get("user_id")]))

    def update_expense(self, expense_id: int, data: dict[str, Any], ex: Executor,
                       expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        # سطور التحميل ممكن تتغيّر والرأس زي ما هو ← الإصدار بيزيد صريح (جهاز تاني بنسخة قديمة يترفض).
        sets = ", ".join(f"{k} = %s" for k in FIELDS) + ", row_version = row_version + 1"
        return ex.execute(f"UPDATE exp.expenses SET {sets} WHERE id = %s AND status = 'draft'" + clause,
                          [*[data[k] for k in FIELDS], expense_id, *extra])

    def set_status(self, expense_id: int, status: str, user_id: int | None, ex: Executor,
                   expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("UPDATE exp.expenses SET status = %s, posted_by = %s WHERE id = %s" + clause,
                          [status, user_id if status == "posted" else None, expense_id, *extra])

    def delete_expense(self, expense_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM exp.expenses WHERE id = %s" + clause, [expense_id, *extra])

    # ---- التحميل على أوامر التوريد ---------------------------------------------------
    def allocations(self, expense_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT a.id, a.line_no, a.project_id, a.amount, p.code AS project_code, p.name AS project_name, "
            "p.status AS project_status, p.amount AS project_amount, p.currency_code AS project_currency, "
            "p.cost_center_id FROM exp.expense_allocations a JOIN acc.projects p ON p.id = a.project_id "
            "WHERE a.expense_id = %s ORDER BY a.line_no", [expense_id])

    def replace_allocations(self, expense_id: int, rows: list[dict[str, Any]], ex: Executor) -> None:
        ex.execute("DELETE FROM exp.expense_allocations WHERE expense_id = %s", [expense_id])
        for n, r in enumerate(rows, start=1):
            ex.execute("INSERT INTO exp.expense_allocations (expense_id, line_no, project_id, amount) "
                       "VALUES (%s, %s, %s, %s)", [expense_id, n, r["project_id"], r["amount"]])

    # ---- الاختيارات -------------------------------------------------------------
    def type_choices(self, ex: Executor | None = None) -> list[dict]:
        """أنواع المصروفات بحساباتها — ``has_children`` = النوع متفرّع (المصروف على الفرعي بس)."""
        return self._x(ex).fetch_all(
            "SELECT t.id, t.code, t.name_ar, t.parent_id, t.is_active, t.account_id, a.code AS account_code, "
            "a.name_ar AS account_name, a.requires_cost_center, a.is_active AS account_active, "
            "EXISTS (SELECT 1 FROM exp.expense_types c WHERE c.parent_id = t.id) AS has_children "
            "FROM exp.expense_types t JOIN acc.accounts a ON a.id = t.account_id ORDER BY t.seq")

    def expense_type(self, type_id: int, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT t.id, t.code, t.name_ar, t.is_active, t.account_id, a.code AS account_code, "
            "a.name_ar AS account_name, a.requires_cost_center, "
            "EXISTS (SELECT 1 FROM exp.expense_types c WHERE c.parent_id = t.id) AS has_children "
            "FROM exp.expense_types t JOIN acc.accounts a ON a.id = t.account_id WHERE t.id = %s", [type_id])

    def project_choices(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name, status, amount, currency_code, cost_center_id FROM acc.projects "
            "ORDER BY order_date DESC NULLS LAST, id DESC")

    def projects_by_id(self, ids: list[int], ex: Executor | None = None) -> dict[int, dict]:
        if not ids:
            return {}
        rows = self._x(ex).fetch_all(
            "SELECT id, code, name, status, amount, currency_code, cost_center_id FROM acc.projects "
            "WHERE id = ANY(%s)", [list(ids)])
        return {int(r["id"]): r for r in rows}

    def vat_code(self, ex: Executor | None = None) -> dict | None:
        """كود «ض.ق.م» بتاع تشيك بوكس المصروف: ضريبة إضافة نشطة للمشتريات (VAT14 الأول)."""
        return self._x(ex).fetch_one(
            "SELECT id, code, name_ar, rate FROM acc.tax_codes WHERE is_active AND kind = 'add' AND NOT is_exempt "
            "AND rate > 0 AND applies_to IN ('both', 'purch') ORDER BY (code = 'VAT14') DESC, calc_order, id LIMIT 1")

    def tax_code(self, tax_code_id: int, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one("SELECT id, code, name_ar, rate, is_active FROM acc.tax_codes WHERE id = %s",
                                     [tax_code_id])

    def payees(self, limit: int = 300, ex: Executor | None = None) -> list[str]:
        """آخر «المستلمين» اللي اتكتبوا (اقتراحات وانت بتكتب)."""
        rows = self._x(ex).fetch_all(
            "SELECT payee FROM exp.expenses WHERE payee IS NOT NULL GROUP BY payee ORDER BY max(id) DESC LIMIT %s",
            [limit])
        return [r["payee"] for r in rows]

    # ---- الأرصدة والتنبيهات ---------------------------------------------------------
    def lock_source(self, source_kind: str, source_id: int, ex: Executor) -> dict | None:
        """قفل صف الخزنة / الحساب البنكي ``FOR UPDATE`` (قبل حساب الرصيد وقت الترحيل)."""
        if source_kind == "treasury":
            return ex.fetch_one(
                "SELECT id, code, name_ar, currency_code, account_id, 0::numeric AS overdraft_limit "
                "FROM cash.treasuries WHERE id = %s FOR UPDATE", [source_id])
        return ex.fetch_one(
            "SELECT ba.id, ba.code, b.name_ar || ' — ' || ba.code AS name_ar, ba.currency_code, ba.account_id, "
            "coalesce(ba.overdraft_limit, 0) AS overdraft_limit FROM cash.bank_accounts ba "
            "JOIN cash.banks b ON b.id = ba.bank_id WHERE ba.id = %s FOR UPDATE OF ba", [source_id])

    def month_total(self, type_id: int, day: date, exclude_id: int | None = None,
                    ex: Executor | None = None) -> Decimal:
        """مصروفات النوع المرحّلة في شهر التاريخ ده (بالجنيه — قبل الضريبة)."""
        return Decimal(self._x(ex).fetch_value(
            "SELECT coalesce(sum(round(amount * fx_rate, 2)), 0) FROM exp.expenses "
            "WHERE expense_type_id = %s AND status = 'posted' "
            "AND expense_date >= date_trunc('month', %s::date) "
            "AND expense_date < date_trunc('month', %s::date) + interval '1 month' "
            "AND id IS DISTINCT FROM %s", [type_id, day, day, exclude_id]))

    def duplicate(self, type_id: int, day: date, amount: Decimal, currency: str, exclude_id: int | None = None,
                  ex: Executor | None = None) -> dict | None:
        """مصروف مرحّل بنفس النوع والمبلغ والتاريخ والعملة (تحذير «ممكن يكون متكرر»)."""
        return self._x(ex).fetch_one(
            "SELECT id, expense_no FROM exp.expenses WHERE expense_type_id = %s AND expense_date = %s "
            "AND amount = %s AND currency_code = %s AND status = 'posted' AND id IS DISTINCT FROM %s "
            "ORDER BY id LIMIT 1", [type_id, day, amount, currency, exclude_id])
