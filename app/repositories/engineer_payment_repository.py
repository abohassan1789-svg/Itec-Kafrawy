"""SQL سداد مهندسين المبيعات (``cash.engineer_payments`` — سكريبت 0078) — المرحلة 12ب.

ترتيب القفل: المهندس ← السداد ← الخزنة / الحساب البنكي (``ExpenseRepository.lock_source``، وقبل أي كتابة لو هيترحّل). قفل المهندس بيستنى صرف النسب
وإلغاءه (بيقفلوه هما كمان) ← المتبقي له بيتحسب على آخر حاجة. الترحيل وإلغاؤه = تغيير ``status`` بس، والقاعدة بتصرف رقم EP
جوه قفل العدّاد.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.engineer_commission_repository import FOLD, HAMZA
from app.repositories.project_profitability_repository import COMMISSION_DOC
from app.repositories.sales_engineer_repository import EARNED_DOCS
from app.repositories.versioning import version_clause

FIELDS = ("payment_date", "engineer_id", "source_kind", "treasury_id", "bank_account_id", "amount", "reference_no",
          "description")
STATUSES = ("draft", "posted", "cancelled")
PAYMENT_DOC = "engineer_payment"

_FROM = """
      FROM cash.engineer_payments p
      JOIN party.sales_engineers e ON e.id = p.engineer_id
      LEFT JOIN cash.treasuries t ON t.id = p.treasury_id
      LEFT JOIN cash.bank_accounts ba ON ba.id = p.bank_account_id
      LEFT JOIN cash.banks b ON b.id = ba.bank_id
"""
_NAMES = ("e.code AS engineer_code, e.name_ar AS engineer_name, coalesce(p.treasury_id, p.bank_account_id) AS source_id, "
          "coalesce(t.code, ba.code) AS source_code, coalesce(t.name_ar, b.name_ar) AS source_name")
_SEARCHED = ("coalesce(p.payment_no, 'مسودة ' || p.draft_no)", "e.code", "e.name_ar", "coalesce(t.code, ba.code)",
             "coalesce(t.name_ar, b.name_ar)", "p.reference_no", "p.description")


class EngineerPaymentRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- المهندس وحسابه --------------------------------------------------------------------
    def lock_engineer(self, engineer_id: int, ex: Executor) -> dict | None:
        return ex.fetch_one("SELECT id, code, name_ar, is_active FROM party.sales_engineers WHERE id = %s FOR NO KEY UPDATE",
                            [engineer_id])

    def earned(self, engineer_id: int) -> list[dict]:
        """اللي اتسجل له من القيود المترحّلة، الأقدم الأول (الخصم بالسالب) — مجموعه = «المستحق» في كروت المهندسين."""
        return self.db.fetch_all("""
            SELECT x.*, o.code AS order_code, o.name AS order_name
              FROM (SELECT j.id, j.entry_date, j.source_type, j.source_id, coalesce(j.source_no, j.entry_no) AS number,
                           sum(CASE WHEN j.source_type = ANY(%s) THEN l.credit - l.debit ELSE l.credit END) AS amount
                      FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id
                     WHERE l.engineer_id = %s AND j.status = 'posted' GROUP BY j.id) x
              LEFT JOIN sales.engineer_commissions c ON x.source_type = %s AND c.id = x.source_id
              LEFT JOIN acc.projects o ON o.id = c.project_id
             WHERE x.amount <> 0 ORDER BY x.entry_date, x.id
        """, [list(EARNED_DOCS), engineer_id, COMMISSION_DOC])

    def paid_by_payments(self, engineer_id: int, ex: Executor) -> dict:
        """سداده المترحّل من الشاشة دي: مجموعه ورقم آخر واحد."""
        return ex.fetch_one("SELECT coalesce(sum(amount), 0) AS amount, (array_agg(payment_no ORDER BY payment_date DESC, id DESC))[1] "
                            "AS last_no FROM cash.engineer_payments WHERE engineer_id = %s AND status = 'posted'", [engineer_id])

    def posted_count(self, engineer_id: int, exclude_id: int | None = None, ex: Executor | None = None) -> int:
        return int(self._x(ex).fetch_value("SELECT count(*) FROM cash.engineer_payments WHERE engineer_id = %s AND status = 'posted' "
                                           "AND id IS DISTINCT FROM %s", [engineer_id, exclude_id]))

    def other_drafts(self, engineer_id: int, exclude_id: int | None = None, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, payment_no, draft_no, amount FROM cash.engineer_payments WHERE engineer_id = %s "
                                     "AND status = 'draft' AND id IS DISTINCT FROM %s ORDER BY id", [engineer_id, exclude_id])

    # ---- القايمة ---------------------------------------------------------------------------
    @staticmethod
    def _where(date_from: date | None, date_to: date | None, status: str, keyword: str,
               engineer_id: int | None) -> tuple[str, list[Any]]:
        conds: list[str] = []
        params: list[Any] = []
        for cond, value in (("p.payment_date >= %s", date_from), ("p.payment_date <= %s", date_to),
                            ("p.status = %s", status if status in STATUSES else None), ("p.engineer_id = %s", engineer_id)):
            if value is not None:
                conds.append(cond)
                params.append(value)
        if keyword:
            conds.append("(" + " OR ".join(f"strpos({FOLD.format(col)}, %s) > 0" for col in _SEARCHED) + ")")
            params += [keyword.lower().translate(HAMZA)] * len(_SEARCHED)
        return (" WHERE " + " AND ".join(conds)) if conds else "", params

    def list_payments(self, date_from: date | None, date_to: date | None, status: str, keyword: str, limit: int | None,
                      offset: int, engineer_id: int | None = None) -> list[dict]:
        where, params = self._where(date_from, date_to, status, keyword, engineer_id)
        return self.db.fetch_all(
            "SELECT p.id, p.payment_no, p.draft_no, p.payment_date, p.engineer_id, p.source_kind, p.amount, p.reference_no, "
            "p.description, p.status, " + _NAMES + _FROM + where + " ORDER BY p.payment_date DESC, p.id DESC LIMIT %s OFFSET %s",
            [*params, limit, offset])

    def count_payments(self, date_from: date | None, date_to: date | None, status: str, keyword: str) -> dict:
        where, params = self._where(date_from, date_to, status, keyword, None)
        return self.db.fetch_one(
            "SELECT count(*) AS total, " + ", ".join(f"count(*) FILTER (WHERE p.status = '{s}') AS {s}" for s in STATUSES)
            + ", coalesce(sum(p.amount) FILTER (WHERE p.status = 'posted'), 0) AS posted_amount" + _FROM + where, params)

    # ---- السداد ----------------------------------------------------------------------------
    def get_payment(self, payment_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT p.*, " + _NAMES + ", e.is_active AS engineer_active, y.year_code, y.status AS year_status, "
            "u.username AS posted_by_name" + _FROM + " JOIN core.fiscal_years y ON y.id = p.fiscal_year_id "
            "LEFT JOIN sec.app_users u ON u.id = p.posted_by WHERE p.id = %s" + (" FOR UPDATE OF p" if for_update else ""),
            [payment_id])

    def insert_payment(self, data: dict[str, Any], user_id: int | None, ex: Executor) -> int:
        cols = (*FIELDS, "created_by")
        return int(ex.fetch_value(
            f"INSERT INTO cash.engineer_payments ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
            [*(data[f] for f in FIELDS), user_id]))

    def update_payment(self, payment_id: int, data: dict[str, Any], ex: Executor, expected_version: int | None = None) -> int:
        """بيرجّع عدد الصفوف (0 = الإصدار اتغيّر من جهاز تاني)."""
        clause, extra = version_clause(expected_version)
        return ex.execute(f"UPDATE cash.engineer_payments SET {', '.join(f'{f} = %s' for f in FIELDS)} WHERE id = %s" + clause,
                          [*(data[f] for f in FIELDS), payment_id, *extra])

    def set_status(self, payment_id: int, status: str, user_id: int | None, ex: Executor,
                   expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("UPDATE cash.engineer_payments SET status = %s, posted_by = %s WHERE id = %s" + clause,
                          [status, user_id, payment_id, *extra])

    def delete_payment(self, payment_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM cash.engineer_payments WHERE id = %s" + clause, [payment_id, *extra])
