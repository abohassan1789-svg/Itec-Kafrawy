"""SQL «📊 قائمة الدخل» (المرحلة 12 — أول القوائم المالية، النموذج 1 «القايمة الكلاسيكية») — قراية بس.

* مفيش جداول للقايمة: كله من سطور القيود (``acc.journal_lines`` + ``acc.journal_entries``) — **المرحّل بس** و**من
  غير قيود إقفال السنة** (``source_type = 'year_closing'``) فالسنة المقفولة بتطلع بإيراداتها ومصروفاتها زي ميزان
  المراجعة بالظبط.
* ``accounts``: حسابات قائمة الدخل (``statement = 'is'``) من الدليل بالتصنيف (``classification``) والدور
  (``role_code``) والمفتاح الافتراضي (``acc.default_accounts`` — فروق العملة المحققة وغير المحققة) — **مفيش أكواد ثابتة**.
* ``amounts``: **SUM واحد لكل حساب فرعي** في الفترة = ``دائن − مدين`` (الأثر على الربح: الإيراد موجب والمصروف سالب) —
  بفلتر مركز التكلفة (``cc`` — المركز وكل اللي تحته) وأمر التوريد (``prj``) على السطر نفسه.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db


class IncomeStatementRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات --------------------------------------------------------------
    def accounts(self, ex: Executor | None = None) -> list[dict]:
        """حسابات الإيرادات والمصروفات بالترتيب ومعاها مفتاحها الافتراضي (لو ليها)."""
        return self._x(ex).fetch_all(
            "SELECT a.id, a.code, a.name_ar AS name, a.parent_id, a.level, a.is_leaf, a.account_type, "
            "       a.classification, a.role_code, a.is_active, "
            "       (SELECT string_agg(d.key, ',' ORDER BY d.key) FROM acc.default_accounts d "
            "         WHERE d.account_id = a.id) AS default_keys "
            "FROM acc.accounts a WHERE a.statement = 'is' ORDER BY a.code")

    def cost_centers(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, parent_id, is_leaf, is_active FROM acc.cost_centers ORDER BY code")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- القايمة -----------------------------------------------------------------
    def amounts(self, date_from: date, date_to: date, cc: list[int] | None = None, prj: int | None = None,
                ex: Executor | None = None) -> list[dict]:
        """لكل حساب فرعي في قائمة الدخل اتحرّك في الفترة: ``amount`` = دائن − مدين · ``lines`` = عدد السطور."""
        params: dict[str, Any] = {"f": date_from, "t": date_to, "cc": list(cc) if cc else None,
                                  "prj": int(prj) if prj else None}
        return self._x(ex).fetch_all(
            "SELECT l.account_id, sum(l.credit - l.debit) AS amount, count(*) AS lines "
            "FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            "JOIN acc.accounts a ON a.id = l.account_id AND a.statement = 'is' "
            "WHERE e.entry_date BETWEEN %(f)s AND %(t)s AND e.source_type IS DISTINCT FROM 'year_closing' "
            "  AND (%(cc)s::int[] IS NULL OR l.cost_center_id = ANY(%(cc)s)) "
            "  AND (%(prj)s::int IS NULL OR l.project_id = %(prj)s) "
            "GROUP BY l.account_id", params)
