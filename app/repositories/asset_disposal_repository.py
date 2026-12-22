"""SQL «بيع / استبعاد الأصول» (``acc.asset_disposals`` + ``acc.asset_disposal_lines`` — سكريبت 0064).

* الرقم ``DSP-2026-00001`` بتصرفه القاعدة مع أول حفظ (ورقم المسودة اللي اتمسحت بيرجع للجاية) · مسودة ← مرحّل.
* السطور بتتمسح وتتكتب من جديد والمستند مسودة بس · الأصل في مستند واحد بس (unique).
* ``lock_assets`` بيقفل الأصول ``FOR UPDATE`` بترتيب الـ id (زي «الإهلاك» — مفيش deadlock) · الحساب والترحيل جوه
  advisory lock «الإهلاك» عشان ترحيل البيع وترحيل شهر إهلاك مايحصلوش في نفس اللحظة.
* سطور «إهلاك لحد البيع» في ``acc.depreciation_lines`` بـ ``disposal_id`` (وقت الترحيل بس).
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.depreciation_repository import LINE_FIELDS as DEPR_FIELDS
from app.repositories.versioning import version_clause

HEADER_FIELDS = ("disposal_date", "kind", "source_kind", "treasury_id", "bank_account_id", "customer_id", "reason",
                 "tax_code_id", "catch_up", "description")
TOTAL_FIELDS = ("asset_count", "total_cost", "total_depr", "total_accum", "total_book", "total_price", "vat_amount",
                "total_amount", "gain_amount", "loss_amount")
LINE_FIELDS = ("line_no", "asset_id", "category_id", "asset_account_id", "accum_account_id", "expense_account_id",
               "cost", "accum_before", "depr_from", "depr_to", "depr_months", "depr_amount", "accum_total",
               "book_value", "price", "vat_amount", "gain_loss")
STATUSES = ("all", "draft", "posted")

_DOC = """
    SELECT d.id, d.doc_no, d.disposal_date, d.fiscal_year_id, d.kind, d.source_kind, d.treasury_id, d.bank_account_id,
           d.customer_id, d.reason, d.tax_code_id, d.vat_rate, d.catch_up, d.description, d.asset_count, d.total_cost,
           d.total_depr, d.total_accum, d.total_book, d.total_price, d.vat_amount, d.total_amount, d.gain_amount,
           d.loss_amount, d.status, d.created_by, d.posted_at, d.posted_by, d.created_at, d.updated_at, d.row_version,
           y.year_code, y.status AS year_status,
           t.code AS treasury_code, t.name_ar AS treasury_name, ba.code AS bank_code, b.name_ar AS bank_name,
           c.code AS customer_code, c.name_ar AS customer_name,
           cu.username AS created_by_name, pu.username AS posted_by_name,
           (SELECT e.entry_no FROM acc.journal_entries e WHERE e.source_type = 'asset_disposal' AND e.source_id = d.id)
               AS entry_no
    FROM acc.asset_disposals d
    JOIN core.fiscal_years y ON y.id = d.fiscal_year_id
    LEFT JOIN cash.treasuries t ON t.id = d.treasury_id
    LEFT JOIN cash.bank_accounts ba ON ba.id = d.bank_account_id
    LEFT JOIN cash.banks b ON b.id = ba.bank_id
    LEFT JOIN party.customers c ON c.id = d.customer_id
    LEFT JOIN sec.app_users cu ON cu.id = d.created_by
    LEFT JOIN sec.app_users pu ON pu.id = d.posted_by
"""

# الأصل + حسابات فئته دلوقتي + أي مستند بيع هو فيه.
_ASSET = """
    SELECT f.id, f.code, f.seq, f.name_ar, f.category_id, f.acquisition_kind, f.purchase_date, f.depreciation_start,
           f.cost, f.salvage_value, f.life_years, f.method, f.declining_rate, f.opening_accum, f.depreciation_frozen,
           f.status, f.tax_code_id, c.name_ar AS category_name, c.asset_account_id, c.accum_account_id,
           c.expense_account_id,
           (SELECT x.doc_no FROM acc.asset_disposal_lines l JOIN acc.asset_disposals x ON x.id = l.disposal_id
             WHERE l.asset_id = f.id) AS disposal_no,
           (SELECT l.disposal_id FROM acc.asset_disposal_lines l WHERE l.asset_id = f.id) AS disposal_id
    FROM acc.fixed_assets f
    JOIN acc.asset_categories c ON c.id = f.category_id
"""


class AssetDisposalRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- القفل -----------------------------------------------------------------
    @staticmethod
    def lock_depreciation(ex: Executor) -> None:
        """نفس advisory lock بتاع «📉 الإهلاك» (حفظ / ترحيل الشهر) — البيع والإهلاك بالدور."""
        ex.execute("SELECT pg_advisory_xact_lock(hashtext('acc.depreciation_runs'))")

    @staticmethod
    def lock_assets(ids: list[int], ex: Executor) -> None:
        if ids:
            ex.execute("SELECT id FROM acc.fixed_assets WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
                       [sorted({int(i) for i in ids})])

    # ---- المستندات --------------------------------------------------------------
    @staticmethod
    def _where(date_from: dt.date | None, date_to: dt.date | None, status: str, keyword: str,
               kind: str | None) -> tuple[str, list[Any]]:
        conds, params = [], []
        if date_from is not None:
            conds.append("d.disposal_date >= %s")
            params.append(date_from)
        if date_to is not None:
            conds.append("d.disposal_date <= %s")
            params.append(date_to)
        if status in ("draft", "posted"):
            conds.append("d.status = %s")
            params.append(status)
        if kind in ("cash", "credit", "scrap"):
            conds.append("d.kind = %s")
            params.append(kind)
        if keyword:
            like = f"%{keyword.lower()}%"
            conds.append("(lower(d.doc_no) LIKE %s OR lower(coalesce(c.name_ar, '')) LIKE %s "
                         "OR lower(coalesce(d.description, '')) LIKE %s OR EXISTS ("
                         "SELECT 1 FROM acc.asset_disposal_lines l JOIN acc.fixed_assets f ON f.id = l.asset_id "
                         "WHERE l.disposal_id = d.id AND (lower(f.code) LIKE %s OR lower(f.name_ar) LIKE %s)))")
            params += [like] * 5
        return (" WHERE " + " AND ".join(conds)) if conds else "", params

    def list_docs(self, date_from: dt.date | None, date_to: dt.date | None, status: str = "all", keyword: str = "",
                  kind: str | None = None, limit: int | None = 50, offset: int = 0,
                  ex: Executor | None = None) -> list[dict]:
        where, params = self._where(date_from, date_to, status, keyword, kind)
        page = ""
        if limit:
            page = " LIMIT %s OFFSET %s"
            params += [int(limit), int(offset)]
        return self._x(ex).fetch_all(_DOC + where + " ORDER BY d.disposal_date DESC, d.id DESC" + page, params)

    def count_docs(self, date_from: dt.date | None, date_to: dt.date | None, status: str = "all", keyword: str = "",
                   kind: str | None = None, ex: Executor | None = None) -> int:
        where, params = self._where(date_from, date_to, status, keyword, kind)
        return int(self._x(ex).fetch_value(
            "SELECT count(*) FROM acc.asset_disposals d LEFT JOIN party.customers c ON c.id = d.customer_id" + where,
            params))

    def get_doc(self, disposal_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_DOC + " WHERE d.id = %s" + (" FOR UPDATE OF d" if for_update else ""),
                                     [disposal_id])

    def latest_id(self, ex: Executor | None = None) -> int | None:
        return self._x(ex).fetch_value("SELECT id FROM acc.asset_disposals ORDER BY disposal_date DESC, id DESC LIMIT 1")

    def insert_doc(self, data: dict[str, Any], user_id: int | None, ex: Executor) -> int:
        # الرقم والسنة بيتحسبوا في الـ trigger — القيم هنا مؤقتة عشان NOT NULL.
        cols = [*HEADER_FIELDS, *TOTAL_FIELDS]
        return int(ex.fetch_value(
            f"INSERT INTO acc.asset_disposals ({', '.join(cols)}, doc_no, fiscal_year_id, created_by) "
            f"VALUES ({', '.join(['%s'] * len(cols))}, '-', "
            "(SELECT id FROM core.fiscal_years ORDER BY start_date LIMIT 1), %s) RETURNING id",
            [*[data[k] for k in cols], user_id]))

    def update_doc(self, disposal_id: int, data: dict[str, Any], ex: Executor,
                   expected_version: int | None = None) -> int:
        cols = [*HEADER_FIELDS, *TOTAL_FIELDS]
        clause, extra = version_clause(expected_version)
        # row_version بيزيد حتى لو مفيش حاجة اتغيّرت (إعادة الحساب — زي «الإهلاك»).
        return ex.execute(
            f"UPDATE acc.asset_disposals SET {', '.join(f'{k} = %s' for k in cols)}, row_version = row_version + 1 "
            "WHERE id = %s AND status = 'draft'" + clause, [*[data[k] for k in cols], disposal_id, *extra])

    def set_status(self, disposal_id: int, status: str, user_id: int | None, ex: Executor,
                   expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("UPDATE acc.asset_disposals SET status = %s, posted_by = %s WHERE id = %s" + clause,
                          [status, user_id if status == "posted" else None, disposal_id, *extra])

    def delete_doc(self, disposal_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM acc.asset_disposals WHERE id = %s AND status = 'draft'" + clause,
                          [disposal_id, *extra])

    # ---- السطور -----------------------------------------------------------------
    def lines(self, disposal_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT l.*, f.code, f.name_ar, f.seq, f.salvage_value, f.depreciation_frozen, c.name_ar AS category_name "
            "FROM acc.asset_disposal_lines l JOIN acc.fixed_assets f ON f.id = l.asset_id "
            "JOIN acc.asset_categories c ON c.id = l.category_id WHERE l.disposal_id = %s ORDER BY l.line_no",
            [disposal_id])

    def replace_lines(self, disposal_id: int, lines: list[dict[str, Any]], ex: Executor) -> None:
        ex.execute("DELETE FROM acc.asset_disposal_lines WHERE disposal_id = %s", [disposal_id])
        sql = (f"INSERT INTO acc.asset_disposal_lines (disposal_id, {', '.join(LINE_FIELDS)}) "
               f"VALUES (%s, {', '.join(['%s'] * len(LINE_FIELDS))})")
        for line in lines:
            ex.execute(sql, [disposal_id, *[line[k] for k in LINE_FIELDS]])

    # ---- الأصول والإهلاك -----------------------------------------------------------
    def assets(self, ids: list[int], ex: Executor | None = None) -> dict[int, dict]:
        rows = self._x(ex).fetch_all(_ASSET + " WHERE f.id = ANY(%s)", [list({int(i) for i in ids})])
        return {int(r["id"]): r for r in rows}

    def available_assets(self, disposal_id: int | None = None, ex: Executor | None = None) -> list[dict]:
        """الأصول اللي ينفع تتضاف: المرحّلة («في الخدمة») ومش في مستند تاني."""
        return self._x(ex).fetch_all(
            _ASSET + " WHERE f.status = 'posted' AND NOT EXISTS (SELECT 1 FROM acc.asset_disposal_lines l "
            "WHERE l.asset_id = f.id AND l.disposal_id IS DISTINCT FROM %s) ORDER BY f.seq", [disposal_id])

    def posted_depreciation(self, ids: list[int], ex: Executor | None = None) -> dict[int, dict]:
        """لكل أصل: الشهور اللي اتغطّت في «📉 الإهلاك» **المرحّل** (إهلاك أو موقوف) · آخر صف · المبلغ · آخر شهر."""
        rows = self._x(ex).fetch_all(
            "SELECT l.asset_id, array_agg(l.period ORDER BY l.period) AS periods, max(l.row_no) AS last_row, "
            "coalesce(sum(l.amount), 0) AS used, max(l.period) AS last_period "
            "FROM acc.depreciation_lines l JOIN acc.depreciation_runs r ON r.id = l.run_id AND r.status = 'posted' "
            "WHERE l.asset_id = ANY(%s) GROUP BY l.asset_id", [list({int(i) for i in ids})])
        return {int(r["asset_id"]): r for r in rows}

    def draft_run_lines(self, ids: list[int], ex: Executor | None = None) -> list[dict]:
        """سطور الأصول دي في مسودة «📉 الإهلاك» (بتتشال مع ترحيل البيع)."""
        return self._x(ex).fetch_all(
            "SELECT l.run_id, r.doc_no, r.period, l.asset_id, l.period AS line_period, l.amount "
            "FROM acc.depreciation_lines l JOIN acc.depreciation_runs r ON r.id = l.run_id AND r.status = 'draft' "
            "WHERE l.asset_id = ANY(%s) ORDER BY l.run_id, l.asset_id, l.period", [list({int(i) for i in ids})])

    def drop_from_draft_runs(self, ids: list[int], note: str, ex: Executor) -> list[int]:
        """يشيل سطور الأصول من مسودات الإهلاك ويظبط إجمالياتها ويعلّمها «الأرقام اتغيّرت» ← المسودات اللي اتغيّرت."""
        runs = [int(r["run_id"]) for r in ex.fetch_all(
            "DELETE FROM acc.depreciation_lines l USING acc.depreciation_runs r "
            "WHERE r.id = l.run_id AND r.status = 'draft' AND l.asset_id = ANY(%s) RETURNING l.run_id",
            [sorted({int(i) for i in ids})])]
        for run_id in sorted(set(runs)):
            ex.execute(
                "UPDATE acc.depreciation_runs r SET "
                "asset_count = (SELECT count(DISTINCT asset_id) FILTER (WHERE kind = 'depr') FROM acc.depreciation_lines "
                "               WHERE run_id = r.id), "
                "total_amount = (SELECT coalesce(sum(amount), 0) FROM acc.depreciation_lines WHERE run_id = r.id), "
                "stale_note = left(concat_ws(' · ', r.stale_note, %s::text), 300) WHERE r.id = %s", [note, run_id])
        return sorted(set(runs))

    def insert_depreciation(self, disposal_id: int, lines: list[dict[str, Any]], ex: Executor) -> None:
        sql = (f"INSERT INTO acc.depreciation_lines (disposal_id, {', '.join(DEPR_FIELDS)}) "
               f"VALUES (%s, {', '.join(['%s'] * len(DEPR_FIELDS))})")
        for line in lines:
            ex.execute(sql, [disposal_id, *[line[k] for k in DEPR_FIELDS]])

    def delete_depreciation(self, disposal_id: int, ex: Executor) -> list[dict]:
        return ex.fetch_all("DELETE FROM acc.depreciation_lines WHERE disposal_id = %s "
                            "RETURNING asset_id, period, row_no, amount", [disposal_id])

    def depreciation_of(self, disposal_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT l.asset_id, f.code, f.name_ar, l.period, l.row_no, l.amount FROM acc.depreciation_lines l "
            "JOIN acc.fixed_assets f ON f.id = l.asset_id WHERE l.disposal_id = %s ORDER BY f.seq, l.period",
            [disposal_id])

    def first_year_start(self, ex: Executor | None = None) -> dt.date | None:
        return self._x(ex).fetch_value("SELECT min(start_date) FROM core.fiscal_years")

    def last_posted_run(self, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT period, doc_no FROM acc.depreciation_runs WHERE status = 'posted' ORDER BY period DESC LIMIT 1")

    def year_of(self, day: dt.date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, status FROM core.fiscal_years WHERE %s BETWEEN start_date AND end_date", [day])

    # ---- العميل والضريبة ------------------------------------------------------------
    def customer_choices(self, ex: Executor | None = None, customer_id: int | None = None) -> list[dict]:
        """العملاء اللي ينفع البيع الآجل عليهم: نشطين · مش «عميل نقدي» · بالعملة الأساسية."""
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar, credit_limit FROM party.customers WHERE is_active AND NOT is_system "
            "AND currency_code = (SELECT code FROM core.currencies WHERE is_base) "
            "AND (%(id)s::int IS NULL OR id = %(id)s) "
            "ORDER BY CASE WHEN code ~ '^[0-9]+$' THEN lpad(code, 10, '0') ELSE code END", {"id": customer_id})

    def customer(self, customer_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, code, name_ar, is_active, is_system, currency_code, credit_limit FROM party.customers "
            "WHERE id = %s" + (" FOR UPDATE" if for_update else ""), [customer_id])

    def customer_balance(self, customer_id: int, ex: Executor | None = None) -> Decimal:
        """رصيد العميل من القيود المرحّلة (مدين − دائن) بالجنيه."""
        return Decimal(self._x(ex).fetch_value(
            "SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' WHERE l.customer_id = %s",
            [customer_id]))

    def vat_code(self, ex: Executor | None = None) -> dict | None:
        """كود «ض.ق.م» بتاع التشيك بوكس: ضريبة إضافة نشطة للمبيعات (VAT14 الأول)."""
        return self._x(ex).fetch_one(
            "SELECT id, code, name_ar, rate FROM acc.tax_codes WHERE is_active AND kind = 'add' AND NOT is_exempt "
            "AND rate > 0 AND applies_to IN ('both', 'sales') ORDER BY (code = 'VAT14') DESC, calc_order, id LIMIT 1")

    def tax_code(self, tax_code_id: int, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one("SELECT id, code, name_ar, rate, is_active FROM acc.tax_codes WHERE id = %s",
                                     [tax_code_id])

    # ---- «سجل الأصول الثابتة» ---------------------------------------------------------
    def asset_disposal(self, asset_id: int, ex: Executor | None = None) -> dict | None:
        """مستند البيع / الاستبعاد بتاع الأصل (لو فيه) + سطره."""
        return self._x(ex).fetch_one(
            "SELECT d.id AS disposal_id, d.doc_no, d.disposal_date, d.kind, d.status, d.reason, d.vat_rate, "
            "d.posted_at, c.code AS customer_code, c.name_ar AS customer_name, t.name_ar AS treasury_name, "
            "b.name_ar AS bank_name, ba.code AS bank_code, pu.username AS posted_by_name, "
            "(SELECT e.entry_no FROM acc.journal_entries e WHERE e.source_type = 'asset_disposal' AND e.source_id = d.id)"
            " AS entry_no, l.cost, l.accum_before, l.depr_from, l.depr_to, l.depr_months, l.depr_amount, "
            "l.accum_total, l.book_value, l.price, l.vat_amount, l.gain_loss "
            "FROM acc.asset_disposal_lines l JOIN acc.asset_disposals d ON d.id = l.disposal_id "
            "LEFT JOIN party.customers c ON c.id = d.customer_id LEFT JOIN cash.treasuries t ON t.id = d.treasury_id "
            "LEFT JOIN cash.bank_accounts ba ON ba.id = d.bank_account_id LEFT JOIN cash.banks b ON b.id = ba.bank_id "
            "LEFT JOIN sec.app_users pu ON pu.id = d.posted_by WHERE l.asset_id = %s", [asset_id])

    def disposed_ids(self, ex: Executor | None = None) -> dict[int, dict]:
        """الأصول اللي في مستند بيع / استبعاد ← ``{asset_id: {doc_no, status, kind}}`` (للقايمة والشريط)."""
        rows = self._x(ex).fetch_all(
            "SELECT l.asset_id, d.doc_no, d.status, d.kind FROM acc.asset_disposal_lines l "
            "JOIN acc.asset_disposals d ON d.id = l.disposal_id")
        return {int(r["asset_id"]): r for r in rows}
