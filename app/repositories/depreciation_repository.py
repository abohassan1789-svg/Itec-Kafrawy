"""SQL «الإهلاك» (``acc.depreciation_runs`` + ``acc.depreciation_lines`` — سكريبت 0063).

* مستند لكل شهر (DEP-2026-00001 — القاعدة بتصرفه مع أول حفظ) · مسودة ← مرحّل · السطور بتتمسح وتتحسب من جديد
  والمستند مسودة بس.
* ``lock_runs`` = نفس الـ advisory lock اللي trigger المستند بياخده: الحساب والحفظ والترحيل بالدور بين الأجهزة.
* ``depreciable_assets(lock=True)`` بيقفل الأصول المرحّلة ``FOR UPDATE`` (بالترتيب عشان مايحصلش deadlock) — الحساب
  جوه نفس الـ transaction.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

_RUN = """
    SELECT r.id, r.period, r.entry_date, r.fiscal_year_id, r.doc_no, r.status, r.asset_count, r.total_amount,
           r.created_by, r.posted_at, r.posted_by, r.created_at, r.updated_at, r.row_version, r.stale_note,
           y.year_code, y.status AS year_status, cu.username AS created_by_name, pu.username AS posted_by_name,
           (SELECT e.entry_no FROM acc.journal_entries e WHERE e.source_type = 'depreciation' AND e.source_id = r.id)
               AS entry_no
    FROM acc.depreciation_runs r
    JOIN core.fiscal_years y ON y.id = r.fiscal_year_id
    LEFT JOIN sec.app_users cu ON cu.id = r.created_by
    LEFT JOIN sec.app_users pu ON pu.id = r.posted_by
"""

# بيانات الأصل اللي جدول الإهلاك محتاجها + حسابات الفئة دلوقتي.
_ASSETS = """
    SELECT f.id, f.code, f.seq, f.name_ar, f.category_id, f.acquisition_kind, f.purchase_date, f.depreciation_start,
           f.cost, f.salvage_value, f.life_years, f.method, f.declining_rate, f.opening_accum, f.depreciation_frozen,
           f.status, c.name_ar AS category_name, c.expense_account_id, c.accum_account_id
    FROM acc.fixed_assets f
    JOIN acc.asset_categories c ON c.id = f.category_id
"""

LINE_FIELDS = ("asset_id", "category_id", "period", "kind", "row_no", "amount", "expense_account_id",
               "accum_account_id")


class DepreciationRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- القفل -----------------------------------------------------------------
    @staticmethod
    def lock_runs(ex: Executor) -> None:
        ex.execute("SELECT pg_advisory_xact_lock(hashtext('acc.depreciation_runs'))")

    # ---- المستندات --------------------------------------------------------------
    def runs(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(_RUN + " ORDER BY r.period")

    def get_run(self, run_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_RUN + " WHERE r.id = %s" + (" FOR UPDATE OF r" if for_update else ""),
                                     [run_id])

    def last_run(self, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(_RUN + " ORDER BY r.period DESC LIMIT 1")

    def later_run(self, period: dt.date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(_RUN + " WHERE r.period > %s ORDER BY r.period LIMIT 1", [period])

    def insert_run(self, period: dt.date, user_id: int | None, ex: Executor) -> int:
        # التاريخ والسنة والرقم بيتحسبوا في الـ trigger — القيم هنا مؤقتة عشان NOT NULL.
        return int(ex.fetch_value(
            "INSERT INTO acc.depreciation_runs (period, entry_date, fiscal_year_id, doc_no, created_by) "
            "VALUES (%s, %s, (SELECT id FROM core.fiscal_years ORDER BY start_date LIMIT 1), '-', %s) RETURNING id",
            [period, period, user_id]))

    def update_totals(self, run_id: int, asset_count: int, total: Decimal, ex: Executor,
                      expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        # row_version بيزيد حتى لو الإجماليات زي ما هي (السطور نفسها اتحسبت من جديد — طلب صريح زي 0008) ·
        # «الأرقام اتغيّرت» (أصل اتباع — 0064) بتتشال مع إعادة الحساب.
        return ex.execute("UPDATE acc.depreciation_runs SET asset_count = %s, total_amount = %s, stale_note = NULL, "
                          "row_version = row_version + 1 WHERE id = %s AND status = 'draft'" + clause,
                          [asset_count, total, run_id, *extra])

    def set_status(self, run_id: int, status: str, user_id: int | None, ex: Executor,
                   expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("UPDATE acc.depreciation_runs SET status = %s, posted_by = %s WHERE id = %s" + clause,
                          [status, user_id if status == "posted" else None, run_id, *extra])

    def delete_run(self, run_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM acc.depreciation_runs WHERE id = %s AND status = 'draft'" + clause,
                          [run_id, *extra])

    # ---- السطور -----------------------------------------------------------------
    def delete_lines(self, run_id: int, ex: Executor) -> int:
        return ex.execute("DELETE FROM acc.depreciation_lines WHERE run_id = %s", [run_id])

    def insert_lines(self, run_id: int, lines: list[dict[str, Any]], ex: Executor) -> None:
        sql = (f"INSERT INTO acc.depreciation_lines (run_id, {', '.join(LINE_FIELDS)}) "
               f"VALUES (%s, {', '.join(['%s'] * len(LINE_FIELDS))})")
        for line in lines:
            ex.execute(sql, [run_id, *[line[k] for k in LINE_FIELDS]])

    def run_lines(self, run_id: int, ex: Executor | None = None) -> list[dict]:
        """سطور المستند + اللي اتهلك من الأصل في الشهور اللي قبله (``prior`` — للمجمع قبل / بعد)."""
        return self._x(ex).fetch_all(
            "SELECT l.asset_id, l.category_id, l.period, l.kind, l.row_no, l.amount, l.expense_account_id, "
            "l.accum_account_id, "
            "(SELECT coalesce(sum(p.amount), 0) FROM acc.depreciation_lines p "
            " JOIN acc.depreciation_runs pr ON pr.id = p.run_id WHERE p.asset_id = l.asset_id AND pr.period < r.period)"
            " AS prior "
            "FROM acc.depreciation_lines l JOIN acc.depreciation_runs r ON r.id = l.run_id "
            "WHERE l.run_id = %s ORDER BY l.asset_id, l.period", [run_id])

    def covered(self, exclude_run_id: int | None = None, ex: Executor | None = None) -> dict[int, dict]:
        """لكل أصل: الشهور اللي اتغطّت (إهلاك أو موقوف) · آخر صف في جدوله · اللي اتهلك — من غير مستند معيّن."""
        rows = self._x(ex).fetch_all(
            "SELECT asset_id, array_agg(period ORDER BY period) AS periods, max(row_no) AS last_row, "
            "coalesce(sum(amount), 0) AS used FROM acc.depreciation_lines "
            "WHERE run_id IS DISTINCT FROM %s GROUP BY asset_id", [exclude_run_id])
        return {int(r["asset_id"]): r for r in rows}

    # ---- الأصول -----------------------------------------------------------------
    def depreciable_assets(self, ex: Executor | None = None, lock: bool = False) -> list[dict]:
        """الأصول المرحّلة اللي لسه في الخدمة (المباع / المستبعد بمستند مرحّل بيخرج — 0064) — مقفولة ``FOR UPDATE``
        بترتيب الـ id لو ``lock``."""
        return self._x(ex).fetch_all(_ASSETS + " WHERE f.status = 'posted' AND NOT EXISTS ("
                                     "SELECT 1 FROM acc.asset_disposal_lines dl JOIN acc.asset_disposals d "
                                     "ON d.id = dl.disposal_id AND d.status = 'posted' WHERE dl.asset_id = f.id) "
                                     "ORDER BY f.id" + (" FOR UPDATE OF f" if lock else ""))

    def draft_assets(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(_ASSETS + " WHERE f.status = 'draft' ORDER BY f.seq")

    def assets(self, ids: list[int], ex: Executor | None = None) -> dict[int, dict]:
        rows = self._x(ex).fetch_all(_ASSETS + " WHERE f.id = ANY(%s)", [list(ids)])
        return {int(r["id"]): r for r in rows}

    def first_year_start(self, ex: Executor | None = None) -> dt.date | None:
        return self._x(ex).fetch_value("SELECT min(start_date) FROM core.fiscal_years")

    def open_years(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, year_code, start_date, end_date, status FROM core.fiscal_years "
                                     "ORDER BY start_date")

    # ---- سجل الأصول ---------------------------------------------------------------
    def asset_history(self, asset_id: int, ex: Executor | None = None) -> list[dict]:
        """إهلاك الأصل: كل شهر اتغطّى (المرحّل والمسودة) برقم المستند وقيده — و«إهلاك لحد البيع» (``disposal``)."""
        return self._x(ex).fetch_all(
            "SELECT l.period, l.kind, l.row_no, l.amount, r.id AS run_id, r.period AS run_period, "
            "coalesce(r.doc_no, d.doc_no) AS doc_no, coalesce(r.status, d.status) AS status, "
            "l.disposal_id IS NOT NULL AS disposal, "
            "(SELECT e.entry_no FROM acc.journal_entries e WHERE e.source_type = 'depreciation' AND e.source_id = r.id)"
            " AS entry_no FROM acc.depreciation_lines l LEFT JOIN acc.depreciation_runs r ON r.id = l.run_id "
            "LEFT JOIN acc.asset_disposals d ON d.id = l.disposal_id "
            "WHERE l.asset_id = %s ORDER BY l.period", [asset_id])

    def posted_summary(self, asset_id: int, ex: Executor | None = None) -> dict:
        """الإهلاك المرحّل للأصل (+ «إهلاك لحد البيع» المرحّل — 0064): ``total`` (المبلغ) · ``months`` (عدد الشهور)."""
        return self._x(ex).fetch_one(
            "SELECT coalesce(sum(l.amount), 0) AS total, count(*) FILTER (WHERE l.kind = 'depr') AS months "
            "FROM acc.depreciation_lines l LEFT JOIN acc.depreciation_runs r ON r.id = l.run_id "
            "LEFT JOIN acc.asset_disposals d ON d.id = l.disposal_id "
            "WHERE l.asset_id = %s AND coalesce(r.status, d.status) = 'posted'", [asset_id])

    def next_due_period(self, ex: Executor | None = None) -> dt.date | None:
        """الشهر اللي عليه الدور: المسودة لو فيه · وإلا بعد آخر شهر مرحّل · ``None`` لو مفيش مستندات."""
        last = self._x(ex).fetch_one("SELECT period, status FROM acc.depreciation_runs ORDER BY period DESC LIMIT 1")
        if last is None:
            return None
        if last["status"] == "draft":
            return last["period"]
        p = last["period"]
        return dt.date(p.year + p.month // 12, p.month % 12 + 1, 1)

    def last_posted_period(self, asset_id: int, ex: Executor | None = None) -> dt.date | None:
        return self._x(ex).fetch_value(
            "SELECT max(l.period) FROM acc.depreciation_lines l "
            "JOIN acc.depreciation_runs r ON r.id = l.run_id AND r.status = 'posted' "
            "WHERE l.asset_id = %s AND l.kind = 'depr'", [asset_id])
