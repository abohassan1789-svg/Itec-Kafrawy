"""SQL «🏛 الميزانية العمومية» (المرحلة 12 — تاني القوائم المالية، النموذج 3 «جنب بعض») — قراية بس.

* مفيش جداول للميزانية: كله من سطور القيود (``acc.journal_lines`` + ``acc.journal_entries``) — **المرحّل بس** ولحد
  «في تاريخ» — و**من غير قيود إقفال السنة** (``source_type = 'year_closing'``) إلا لو اتطلب «بعد الإقفال»
  (زي ميزان المراجعة بالظبط).
* ``accounts``: الدليل كله بالترتيب بالكود — النوع (``account_type``) والتصنيف (``classification``: متداول / غير
  متداول) والدور (``role_code``: المخزون · الخزائن · البنوك للنسب المالية) — **مفيش أكواد ثابتة**.
* ``balances``: **SUM واحد لكل حساب فرعي**: ``balance`` = مدين − دائن لحسابات الميزانية لحد التاريخ · ``profit`` =
  دائن − مدين لحسابات قائمة الدخل من أول السنة المالية لحد التاريخ (صافي ربح السنة) · ``carried`` = دائن − مدين لحسابات
  قائمة الدخل **قبل** أول السنة (أرباح سنين لسه ماتقفلتش ← على «الأرباح المحتجزة» زي الميزان).
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date

from app.database.db import Database, Executor, get_db


class BalanceSheetRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    def accounts(self, ex: Executor | None = None) -> list[dict]:
        """حسابات الميزانية (أصول · خصوم · حقوق ملكية) بالترتيب بالكود."""
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, parent_id, level, is_leaf, account_type, classification, role_code, "
            "       is_active "
            "FROM acc.accounts WHERE statement = 'bs' ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    def balances(self, as_of: date, year_start: date, include_closing: bool = False,
                 ex: Executor | None = None) -> list[dict]:
        """لكل حساب فرعي اتحرّك لحد التاريخ: ``balance`` (ميزانية: مدين − دائن) · ``profit`` و``carried`` (دخل:
        دائن − مدين من أول السنة / قبلها)."""
        return self._x(ex).fetch_all(
            "SELECT l.account_id, a.statement, "
            "  coalesce(sum(l.debit - l.credit) FILTER (WHERE a.statement = 'bs'), 0) AS balance, "
            "  coalesce(sum(l.credit - l.debit) FILTER (WHERE a.statement = 'is' AND e.entry_date >= %(ys)s), 0) "
            "    AS profit, "
            "  coalesce(sum(l.credit - l.debit) FILTER (WHERE a.statement = 'is' AND e.entry_date < %(ys)s), 0) "
            "    AS carried "
            "FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            "JOIN acc.accounts a ON a.id = l.account_id "
            "WHERE e.entry_date <= %(d)s AND (%(ic)s OR e.source_type IS DISTINCT FROM 'year_closing') "
            "GROUP BY l.account_id, a.statement",
            {"d": as_of, "ys": year_start, "ic": bool(include_closing)})

    def retained_account(self, ex: Executor | None = None) -> dict | None:
        """حساب «الأرباح المحتجزة» من الحسابات الافتراضية (وإلا أول حساب فرعي بدور «أرباح محتجزة») — زي الميزان."""
        x = self._x(ex)
        row = x.fetch_one(
            "SELECT a.id, a.code, a.name_ar AS name FROM acc.default_accounts d "
            "JOIN acc.accounts a ON a.id = d.account_id WHERE d.key = 'retained'")
        return row or x.fetch_one(
            "SELECT id, code, name_ar AS name FROM acc.accounts WHERE role_code = 'retained' AND is_leaf "
            "ORDER BY code LIMIT 1")
