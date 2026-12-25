"""SQL «💱 إعادة تقييم العملات الأجنبية» (``acc.fx_revaluations`` + السطور + الأسعار — سكريبت 0065).

* مستند لأي آخر شهر (REV-2026-00001 — القاعدة بتصرفه مع أول حفظ) · مسودة ← مرحّل · السطور والأسعار بتتمسح
  وتتكتب من جديد والمستند مسودة بس.
* ``lock_runs`` = نفس الـ advisory lock اللي trigger المستند بياخده: الحساب والحفظ والترحيل بالدور بين الأجهزة.
* ``foreign_balances`` = **الأرصدة بالعملة** من سطور القيود المرحّلة (``currency_code`` / ``amount_fc`` — 0048) لكل
  (حساب + طرف + عملة) لحد تاريخ: الرصيد بالعملة والدفتري بالجنيه (بسعر يوم كل حركة) — **الخزائن والبنوك والأطراف
  بس** (``REVALUED_LINES``). سطور التقييم والعكسي **من غير
  عملة** فمابتدخلش هنا — والتقييم اللي قبله اتعكس أول الشهر اللي بعده، فالدفتري دايماً بالسعر الأصلي.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

_RUN = """
    SELECT r.id, r.period, r.entry_date, r.reverse_date, r.fiscal_year_id, r.doc_no, r.status, r.line_count,
           r.total_gain, r.total_loss, r.created_by, r.posted_at, r.posted_by, r.created_at, r.updated_at,
           r.row_version, y.year_code, y.status AS year_status, cu.username AS created_by_name,
           pu.username AS posted_by_name,
           (SELECT e.entry_no FROM acc.journal_entries e WHERE e.source_type = 'fx_revaluation' AND e.source_id = r.id)
               AS entry_no,
           (SELECT e.entry_no FROM acc.journal_entries e
             WHERE e.source_type = 'fx_revaluation_rev' AND e.source_id = r.id) AS reverse_entry_no
    FROM acc.fx_revaluations r
    JOIN core.fiscal_years y ON y.id = r.fiscal_year_id
    LEFT JOIN sec.app_users cu ON cu.id = r.created_by
    LEFT JOIN sec.app_users pu ON pu.id = r.posted_by
"""

# بيانات العرض لأي صف فيه (account_id + الطرف + currency_code): النوع والكود والاسم.
_DISPLAY = """
    SELECT x.*, a.code AS account_code, a.name_ar AS account_name, cur.name_ar AS currency_name,
           CASE WHEN x.customer_id IS NOT NULL THEN 'customer' WHEN x.supplier_id IS NOT NULL THEN 'supplier'
                WHEN x.employee_id IS NOT NULL THEN 'employee' WHEN x.partner_id IS NOT NULL THEN 'partner'
                WHEN t.id IS NOT NULL THEN 'treasury' WHEN b.id IS NOT NULL THEN 'bank' ELSE 'other' END AS kind,
           coalesce(cu.code, su.code, em.code, pa.code, t.code, b.code, a.code) AS ref_code,
           coalesce(cu.name_ar, su.name_ar, em.name_ar, pa.name_ar, t.name_ar, b.name_ar, a.name_ar) AS ref_name
    FROM ({inner}) x
    JOIN acc.accounts a ON a.id = x.account_id
    JOIN core.currencies cur ON cur.code = x.currency_code
    LEFT JOIN party.customers cu ON cu.id = x.customer_id
    LEFT JOIN party.suppliers su ON su.id = x.supplier_id
    LEFT JOIN party.employees em ON em.id = x.employee_id
    LEFT JOIN party.partners pa ON pa.id = x.partner_id
    LEFT JOIN LATERAL (SELECT tr.id, tr.code, tr.name_ar FROM cash.treasuries tr WHERE tr.account_id = x.account_id
                       ORDER BY tr.id LIMIT 1) t ON true
    LEFT JOIN LATERAL (SELECT ba.id, ba.code, bk.name_ar FROM cash.bank_accounts ba
                       JOIN cash.banks bk ON bk.id = ba.bank_id WHERE ba.account_id = x.account_id
                       ORDER BY ba.id LIMIT 1) b ON true
"""
_KIND_ORDER = ("ORDER BY array_position(ARRAY['treasury', 'bank', 'customer', 'supplier', 'employee', 'partner', "
               "'other'], kind), ref_code, currency_code")

# اللي بيتقيّم = اللي هيتقبض أو يتدفع بالعملة: سطر عليه طرف، أو حساب خزنة أو بنك (قرار المستخدم 2026-12-25).
# الفواتير والمصروفات بتكتب العملة كمان على الإيراد والمخزون والضريبة والخصم والمصروف — ودول بسعر يوم المستند.
# ``l`` = ``acc.journal_lines``. نفس الشرط في تنبيه «إقفال السنة».
REVALUED_LINES = ("(num_nonnulls(l.customer_id, l.supplier_id, l.employee_id, l.partner_id) > 0 "
                  "OR l.account_id IN (SELECT account_id FROM cash.treasuries "
                  "UNION ALL SELECT account_id FROM cash.bank_accounts))")

LINE_FIELDS = ("account_id", "customer_id", "supplier_id", "employee_id", "partner_id", "currency_code", "balance_fc",
               "book_amount", "rate", "new_amount", "diff")
RATE_FIELDS = ("currency_code", "rate", "auto_rate", "auto_rate_date", "is_manual")


class FxRevaluationRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- القفل -----------------------------------------------------------------
    @staticmethod
    def lock_runs(ex: Executor) -> None:
        ex.execute("SELECT pg_advisory_xact_lock(hashtext('acc.fx_revaluations'))")

    # ---- المستندات --------------------------------------------------------------
    def runs(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(_RUN + " ORDER BY r.period")

    def get_run(self, run_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_RUN + " WHERE r.id = %s" + (" FOR UPDATE OF r" if for_update else ""),
                                     [run_id])

    def run_for(self, period: dt.date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(_RUN + " WHERE r.period = %s", [period])

    def draft_run(self, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(_RUN + " WHERE r.status = 'draft' ORDER BY r.period LIMIT 1")

    def last_posted(self, before: dt.date | None = None, ex: Executor | None = None) -> dict | None:
        """آخر تقييم مترحّل (أو آخر واحد **قبل** شهر معيّن)."""
        where = " WHERE r.status = 'posted'" + (" AND r.period < %s" if before else "")
        return self._x(ex).fetch_one(_RUN + where + " ORDER BY r.period DESC LIMIT 1", [before] if before else None)

    def later_run(self, period: dt.date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(_RUN + " WHERE r.period > %s ORDER BY r.period LIMIT 1", [period])

    def insert_run(self, period: dt.date, user_id: int | None, ex: Executor) -> int:
        # التواريخ والسنة والرقم بيتحسبوا في الـ trigger — القيم هنا مؤقتة عشان NOT NULL.
        return int(ex.fetch_value(
            "INSERT INTO acc.fx_revaluations (period, entry_date, reverse_date, fiscal_year_id, doc_no, created_by) "
            "VALUES (%s, %s, %s, (SELECT id FROM core.fiscal_years ORDER BY start_date LIMIT 1), '-', %s) "
            "RETURNING id", [period, period, period, user_id]))

    def update_totals(self, run_id: int, line_count: int, gain: Decimal, loss: Decimal, ex: Executor,
                      expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        # row_version بيزيد حتى لو الإجماليات زي ما هي (السطور والأسعار نفسها اتكتبت من جديد).
        return ex.execute("UPDATE acc.fx_revaluations SET line_count = %s, total_gain = %s, total_loss = %s, "
                          "row_version = row_version + 1 WHERE id = %s AND status = 'draft'" + clause,
                          [line_count, gain, loss, run_id, *extra])

    def set_status(self, run_id: int, status: str, user_id: int | None, ex: Executor,
                   expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("UPDATE acc.fx_revaluations SET status = %s, posted_by = %s WHERE id = %s" + clause,
                          [status, user_id if status == "posted" else None, run_id, *extra])

    def delete_run(self, run_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM acc.fx_revaluations WHERE id = %s AND status = 'draft'" + clause,
                          [run_id, *extra])

    # ---- السطور والأسعار ------------------------------------------------------------
    def replace_children(self, run_id: int, rates: list[dict[str, Any]], lines: list[dict[str, Any]],
                         ex: Executor) -> None:
        ex.execute("DELETE FROM acc.fx_revaluation_lines WHERE revaluation_id = %s", [run_id])
        ex.execute("DELETE FROM acc.fx_revaluation_rates WHERE revaluation_id = %s", [run_id])
        sql = (f"INSERT INTO acc.fx_revaluation_rates (revaluation_id, {', '.join(RATE_FIELDS)}) "
               f"VALUES (%s, {', '.join(['%s'] * len(RATE_FIELDS))})")
        for r in rates:
            ex.execute(sql, [run_id, *[r[k] for k in RATE_FIELDS]])
        sql = (f"INSERT INTO acc.fx_revaluation_lines (revaluation_id, {', '.join(LINE_FIELDS)}) "
               f"VALUES (%s, {', '.join(['%s'] * len(LINE_FIELDS))})")
        for line in lines:
            ex.execute(sql, [run_id, *[line[k] for k in LINE_FIELDS]])

    def run_lines(self, run_id: int, ex: Executor | None = None) -> list[dict]:
        inner = ("SELECT " + ", ".join(LINE_FIELDS) + " FROM acc.fx_revaluation_lines WHERE revaluation_id = %(r)s")
        return self._x(ex).fetch_all("SELECT * FROM (" + _DISPLAY.format(inner=inner) + ") z " + _KIND_ORDER,
                                     {"r": run_id})

    def run_rates(self, run_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT r.currency_code, r.rate, r.auto_rate, r.auto_rate_date, r.is_manual, c.name_ar AS currency_name "
            "FROM acc.fx_revaluation_rates r JOIN core.currencies c ON c.code = r.currency_code "
            "WHERE r.revaluation_id = %s ORDER BY r.currency_code", [run_id])

    # ---- الأرصدة والأسعار --------------------------------------------------------------
    def foreign_balances(self, as_of: dt.date, ex: Executor | None = None) -> list[dict]:
        """لكل (حساب + طرف + عملة) رصيده بالعملة ≠ صفر لحد ``as_of``: ``balance_fc`` (موجب مدين) · ``book_amount``
        (المدين − الدائن بالجنيه) — من سطور الخزائن والبنوك والأطراف المرحّلة اللي عليها عملة غير الأساسية."""
        inner = (
            "SELECT l.account_id, l.customer_id, l.supplier_id, l.employee_id, l.partner_id, l.currency_code, "
            "       sum(CASE WHEN l.debit > 0 THEN l.amount_fc ELSE -l.amount_fc END) AS balance_fc, "
            "       sum(l.debit - l.credit) AS book_amount "
            "FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            "JOIN core.currencies c ON c.code = l.currency_code AND NOT c.is_base "
            f"WHERE l.currency_code IS NOT NULL AND e.entry_date <= %(d)s AND {REVALUED_LINES} "
            "GROUP BY l.account_id, l.customer_id, l.supplier_id, l.employee_id, l.partner_id, l.currency_code "
            "HAVING sum(CASE WHEN l.debit > 0 THEN l.amount_fc ELSE -l.amount_fc END) <> 0")
        return self._x(ex).fetch_all("SELECT * FROM (" + _DISPLAY.format(inner=inner) + ") z " + _KIND_ORDER,
                                     {"d": as_of})

    def closing_rates(self, codes: list[str], day: dt.date, ex: Executor | None = None) -> dict[str, dict]:
        """آخر سعر في «أسعار الصرف» يوم ``day`` أو قبله لكل عملة ← {code: {name_ar, rate, rate_date}}."""
        rows = self._x(ex).fetch_all(
            "SELECT c.code, c.name_ar, r.rate, r.rate_date FROM core.currencies c "
            "LEFT JOIN LATERAL (SELECT x.rate, x.rate_date FROM core.exchange_rates x WHERE x.currency_id = c.id "
            "                   AND x.rate_date <= %s ORDER BY x.rate_date DESC LIMIT 1) r ON true "
            "WHERE c.code = ANY(%s)", [day, list(codes)])
        return {r["code"].strip(): r for r in rows}

    def currency_names(self, ex: Executor | None = None) -> dict[str, str]:
        return {r["code"].strip(): r["name_ar"]
                for r in self._x(ex).fetch_all("SELECT code, name_ar FROM core.currencies")}

    # ---- السنين ------------------------------------------------------------------
    def years(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, year_code, start_date, end_date, status FROM core.fiscal_years "
                                     "ORDER BY start_date")

    def year_of(self, day: dt.date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one("SELECT id, year_code, start_date, end_date, status FROM core.fiscal_years "
                                     "WHERE %s BETWEEN start_date AND end_date", [day])
