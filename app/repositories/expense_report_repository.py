"""SQL تقرير «💳 تقرير المصروفات» (المرحلة 12 — زي تصميم «💸 تقرير سندات الصرف») — قراية بس.

* مفيش جداول للتقرير: سطر لكل مصروف (``exp.expenses``) ومعاه أكواد أوامر التوريد اللي اتحمّل عليها
  (``exp.expense_allocations``).
* المبالغ **بالجنيه**: ``total_base`` = اللي خرج من الخزنة / البنك (المصروف + ض.ق.م) × السعر · **ض.ق.م بالجنيه** =
  الضريبة × السعر · **المبلغ قبل الضريبة بالجنيه** = الإجمالي − الضريبة (فروق التقريب بتروح فيه عشان الجمع يطابق).
* «صرف من» = خزنة (``cash.treasuries``) أو حساب بنكي (``cash.bank_accounts`` — اسمه = اسم حسابه في الدليل).
* **النوع** بيجيب النوع وكل اللي تحته (الأنواع بتتفرّع لحد 5 مستويات والمصروف على الفرعي بس).
* **أمر التوريد** = المصروفات اللي محمّلة عليه (أمر واحد أو موزّعة على كذا أمر) — المبلغ بيظهر كامل.
* **الفلاتر** (``params``): الفترة · الحالة (``st``) · النوع (``typ``) · نوع المصدر (``kind``: treasury / bank) ·
  الخزنة (``tre``) أو الحساب البنكي (``bnk``) · العملة · أمر التوريد · ``vat`` = اللي عليها ض.ق.م · البحث (رقم المصروف /
  النوع / البيان / المستلم / رقم الإيصال / أكواد أوامر التوريد).
* ``lines`` بصفحات (``LIMIT/OFFSET``) ومعاها ``total_rows`` · ``summary`` = إجماليات كل مصدر على كل المصروفات.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db

_EXPENSES = """
    SELECT e.id, e.expense_no, e.draft_no, e.status, e.expense_date, e.expense_type_id, et.code AS type_code,
           et.name_ar AS type_name, e.source_kind, e.treasury_id, e.bank_account_id,
           coalesce(t.name_ar, ba.name_ar) AS source_name, coalesce(t.code, b.code) AS source_code,
           e.currency_code, e.fx_rate, e.amount AS net_fc, e.vat_amount AS vat_fc, e.total_amount,
           e.total_base AS amount_bs, round(e.vat_amount * e.fx_rate, 2) AS vat_bs,
           e.total_base - round(e.vat_amount * e.fx_rate, 2) AS net_bs,
           e.payee, e.receipt_no, e.description, e.alloc_mode, coalesce(al.projects, '') AS projects
      FROM exp.expenses e
      JOIN exp.expense_types et ON et.id = e.expense_type_id
      LEFT JOIN cash.treasuries t ON t.id = e.treasury_id
      LEFT JOIN cash.bank_accounts b ON b.id = e.bank_account_id
      LEFT JOIN acc.accounts ba ON ba.id = b.account_id
      LEFT JOIN LATERAL (
            SELECT string_agg(p.code, ' · ' ORDER BY a.line_no) AS projects
              FROM exp.expense_allocations a
              JOIN acc.projects p ON p.id = a.project_id
             WHERE a.expense_id = e.id) al ON true
     WHERE e.expense_date BETWEEN %(f)s AND %(t)s AND e.status = ANY(%(st)s)
       AND (%(typ)s::int IS NULL OR e.expense_type_id IN (
                WITH RECURSIVE sub AS (
                    SELECT id FROM exp.expense_types WHERE id = %(typ)s
                    UNION ALL
                    SELECT c.id FROM exp.expense_types c JOIN sub ON c.parent_id = sub.id)
                SELECT id FROM sub))
       AND (%(kind)s::text IS NULL OR e.source_kind = %(kind)s)
       AND (%(tre)s::int IS NULL OR e.treasury_id = %(tre)s)
       AND (%(bnk)s::int IS NULL OR e.bank_account_id = %(bnk)s)
       AND (%(cur)s::text IS NULL OR e.currency_code = %(cur)s)
       AND (%(prj)s::int IS NULL OR EXISTS (SELECT 1 FROM exp.expense_allocations a
                                             WHERE a.expense_id = e.id AND a.project_id = %(prj)s))
       AND (NOT %(vat)s OR e.vat_amount > 0)
"""

_FILTERED = f"""
    SELECT x.* FROM ({_EXPENSES}) x
     WHERE %(q)s = '' OR concat_ws(' ', x.expense_no, 'مسودة ' || x.draft_no, x.type_name, x.type_code, x.description,
                                   x.payee, x.receipt_no, x.projects) ILIKE '%%' || %(q)s || '%%'
"""


class ExpenseReportRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات --------------------------------------------------------------
    def expense_types(self, ex: Executor | None = None) -> list[dict]:
        """الأنواع بالترتيب ومعاها ``parent_id`` و``has_children`` (النوع الرئيسي بيجيب اللي تحته)."""
        return self._x(ex).fetch_all(
            "SELECT t.id, t.code, t.name_ar AS name, t.parent_id, t.is_active, "
            "EXISTS (SELECT 1 FROM exp.expense_types c WHERE c.parent_id = t.id) AS has_children "
            "FROM exp.expense_types t ORDER BY t.seq")

    def treasuries(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM cash.treasuries ORDER BY seq")

    def bank_accounts(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT b.id, b.code, a.name_ar AS name, b.currency_code, b.is_active "
            "FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id "
            "JOIN cash.banks bk ON bk.id = b.bank_id ORDER BY bk.seq, b.seq")

    def currencies(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT DISTINCT currency_code AS code FROM exp.expenses ORDER BY 1")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- التقرير -----------------------------------------------------------------
    def summary(self, params: dict[str, Any], ex: Executor | None = None) -> list[dict]:
        """لكل مصدر (treasury / bank): عدد المصروفات + الإجمالي بالجنيه وقبل الضريبة والضريبة."""
        return self._x(ex).fetch_all(
            f"SELECT source_kind, count(*) AS docs, coalesce(sum(amount_bs), 0) AS amount, "
            f"       coalesce(sum(net_bs), 0) AS net, coalesce(sum(vat_bs), 0) AS vat "
            f"  FROM ({_FILTERED}) y GROUP BY source_kind", params)

    def lines(self, params: dict[str, Any], limit: int | None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """المصروفات بالترتيب (التاريخ ← المصروف) — صفحة واحدة."""
        page = " LIMIT %(lim)s OFFSET %(off)s" if limit else ""
        return self._x(ex).fetch_all(
            f"SELECT y.*, count(*) OVER () AS total_rows FROM ({_FILTERED}) y "
            f"ORDER BY y.expense_date, y.id{page}",
            params | {"lim": limit, "off": offset})
