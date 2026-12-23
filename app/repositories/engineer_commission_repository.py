"""SQL حركات صرف نسب مهندسين المبيعات (``sales.engineer_commissions`` — سكريبت 0077) — المرحلة 12ب.

الأرقام نفسها (الإيراد والتكلفة) من ``ProjectProfitabilityRepository.lines`` مش من هنا.
ترتيب القفل: المهندسين (صاحب الأمر وأصحاب الفترات القديمة) ← أمر التوريد ← الحركة — نفس ترتيب حفظ أمر التوريد وتغيير
اسم المهندس. الترحيل وإلغاؤه = تغيير ``status`` بس، والقاعدة بتصرف رقم EC جوه قفل العدّاد.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

FIELDS = ("commission_date", "project_id", "engineer_id", "date_from", "date_to", "basis", "percent", "revenue", "cost",
          "profit", "period_amount", "adjustment_amount", "total_amount", "notes")
ADJUSTMENT_FIELDS = ("source_id", "revenue", "cost", "profit", "previous_amount", "current_amount", "amount")
STATUSES = ("draft", "posted", "cancelled")

_LIST_FROM = """
      FROM sales.engineer_commissions c
      JOIN acc.projects p ON p.id = c.project_id
      JOIN party.sales_engineers e ON e.id = c.engineer_id
"""
# الاسم بيتقارن من غير فرق بين «أ / إ / آ / ا» (زي شاشة المهندسين).
FOLD = "translate(lower({}), 'أإآ', 'ااا')"
HAMZA = str.maketrans("أإآ", "ااا")
_SEARCHED = ("c.commission_no", "'مسودة ' || c.draft_no", "e.code", "e.name_ar", "p.code", "p.name")


class EngineerCommissionRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- أمر التوريد ومهندسه -----------------------------------------------------------
    def project(self, project_id: int, ex: Executor | None = None, lock: bool = False) -> dict | None:
        """الأمر بمهندسه ونسبته. ``lock`` = حركات الأمر بالدور (ومابيعطّلش الفواتير الجديدة عليه)."""
        return self._x(ex).fetch_one(
            "SELECT p.id, p.code, p.name, p.status, p.engineer_id, p.cost_center_id, p.commission_percent AS percent, "
            "p.commission_basis AS basis, e.name_ar AS engineer_name, e.is_active AS engineer_active "
            "FROM acc.projects p LEFT JOIN party.sales_engineers e ON e.id = p.engineer_id WHERE p.id = %s"
            + (" FOR NO KEY UPDATE OF p" if lock else ""), [project_id])

    def involved_engineers(self, project_id: int, ex: Executor) -> list[int]:
        """مهندس الأمر وأصحاب الفترات المترحّلة عليه (ممكن ينزل عليهم فرق)."""
        return [r["id"] for r in ex.fetch_all(
            "SELECT engineer_id AS id FROM acc.projects WHERE id = %s AND engineer_id IS NOT NULL "
            "UNION SELECT engineer_id FROM sales.engineer_commissions WHERE project_id = %s AND status = 'posted' ORDER BY id",
            [project_id, project_id])]

    def lock_engineers(self, ids: list[int], ex: Executor, alone: bool = False) -> None:
        """``alone`` = مفيش حركة تانية على نفس المهندس في نفس اللحظة (إلغاء الترحيل بيراجع رصيده)."""
        ex.fetch_all("SELECT id FROM party.sales_engineers WHERE id = ANY(%s) ORDER BY id FOR "
                     + ("NO KEY UPDATE" if alone else "SHARE"), [list(ids)])

    # ---- الاختيارات ----------------------------------------------------------------------
    def engineers(self) -> list[dict]:
        return self.db.fetch_all("""
            SELECT e.id, e.code, e.name_ar, e.is_active, count(p.id) AS orders
              FROM party.sales_engineers e LEFT JOIN acc.projects p ON p.engineer_id = e.id AND p.status <> 'cancelled'
             GROUP BY e.id ORDER BY e.seq
        """)

    def orders(self, engineer_id: int) -> list[dict]:
        """أوامر المهندس اللي ينفع يتصرف لها (المقفول معاهم والملغي لأ) — ``paid_to`` آخر يوم محجوز بحركة."""
        return self.db.fetch_all("""
            SELECT p.id, p.code, p.name, p.status, p.commission_percent AS percent, p.commission_basis AS basis,
                   (SELECT max(c.date_to) FROM sales.engineer_commissions c
                     WHERE c.project_id = p.id AND c.status <> 'cancelled') AS paid_to
              FROM acc.projects p WHERE p.engineer_id = %s AND p.status <> 'cancelled'
             ORDER BY p.order_date DESC, p.id DESC
        """, [engineer_id])

    def paid_to(self, project_id: int) -> date | None:
        return self.db.fetch_value("SELECT max(date_to) FROM sales.engineer_commissions WHERE project_id = %s "
                                   "AND status <> 'cancelled'", [project_id])

    def balances(self, ids: list[int], ex: Executor | None = None) -> dict[int, Decimal]:
        """رصيد حساب كل مهندس من القيود المترحّلة (الموجب ليه)."""
        rows = self._x(ex).fetch_all(
            "SELECT l.engineer_id AS id, sum(l.credit - l.debit) AS amount FROM acc.journal_lines l "
            "JOIN acc.journal_entries j ON j.id = l.entry_id AND j.status = 'posted' "
            "WHERE l.engineer_id = ANY(%s) GROUP BY l.engineer_id", [list(ids)])
        return dict.fromkeys(ids, Decimal("0")) | {r["id"]: r["amount"] for r in rows}

    # ---- القايمة ---------------------------------------------------------------------------
    @staticmethod
    def _where(date_from: date | None, date_to: date | None, status: str, keyword: str,
               project_id: int | None) -> tuple[str, list[Any]]:
        conds: list[str] = []
        params: list[Any] = []
        for cond, value in (("c.commission_date >= %s", date_from), ("c.commission_date <= %s", date_to),
                            ("c.status = %s", status if status in STATUSES else None), ("c.project_id = %s", project_id)):
            if value is not None:
                conds.append(cond)
                params.append(value)
        if keyword:
            conds.append("(" + " OR ".join(f"strpos({FOLD.format(col)}, %s) > 0" for col in _SEARCHED) + ")")
            params += [keyword.lower().translate(HAMZA)] * len(_SEARCHED)
        return (" WHERE " + " AND ".join(conds)) if conds else "", params

    def list_commissions(self, date_from: date | None, date_to: date | None, status: str, keyword: str, limit: int | None,
                         offset: int, project_id: int | None = None) -> list[dict]:
        where, params = self._where(date_from, date_to, status, keyword, project_id)
        return self.db.fetch_all(
            "SELECT c.id, c.commission_no, c.draft_no, c.commission_date, c.engineer_id, e.code AS engineer_code, "
            "e.name_ar AS engineer_name, c.project_id, p.code AS project_code, p.name AS project_name, c.date_from, c.date_to, "
            "c.basis, c.percent, c.revenue, c.cost, c.profit, c.period_amount, c.adjustment_amount, c.total_amount, c.notes, "
            "c.status" + _LIST_FROM + where + " ORDER BY c.commission_date DESC, c.id DESC LIMIT %s OFFSET %s",
            [*params, limit, offset])

    def count_commissions(self, date_from: date | None, date_to: date | None, status: str, keyword: str) -> dict:
        where, params = self._where(date_from, date_to, status, keyword, None)
        return self.db.fetch_one(
            "SELECT count(*) AS total, " + ", ".join(f"count(*) FILTER (WHERE c.status = '{s}') AS {s}" for s in STATUSES)
            + ", coalesce(sum(c.total_amount) FILTER (WHERE c.status = 'posted'), 0) AS posted_amount" + _LIST_FROM + where, params)

    # ---- الحركات -----------------------------------------------------------------------
    def overlapping(self, project_id: int, date_from: date, date_to: date, exclude_id: int | None = None,
                    ex: Executor | None = None) -> dict | None:
        """أول حركة حاجزة أي يوم من الفترة على الأمر (الملغية مابتحجزش — نفس شرط القاعدة)."""
        return self._x(ex).fetch_one(
            "SELECT id, commission_no, draft_no, date_from, date_to FROM sales.engineer_commissions "
            "WHERE project_id = %s AND date_from <= %s AND date_to >= %s AND status <> 'cancelled' "
            "AND id IS DISTINCT FROM %s ORDER BY date_from LIMIT 1", [project_id, date_to, date_from, exclude_id])

    def paid_periods(self, project_id: int, ex: Executor | None = None) -> list[dict]:
        """الفترات المترحّلة على الأمر باللي اتصرف عن كل واحدة لحد دلوقتي (``paid`` = نسبتها + فروقها المترحّلة)."""
        return self._x(ex).fetch_all("""
            SELECT c.id, c.commission_no, c.engineer_id, e.name_ar AS engineer_name, e.is_active AS engineer_active,
                   c.date_from, c.date_to, c.basis, c.percent,
                   c.period_amount + coalesce((
                       SELECT sum(a.amount) FROM sales.engineer_commission_adjustments a
                         JOIN sales.engineer_commissions o ON o.id = a.commission_id AND o.status = 'posted'
                        WHERE a.source_id = c.id), 0) AS paid
              FROM sales.engineer_commissions c JOIN party.sales_engineers e ON e.id = c.engineer_id
             WHERE c.project_id = %s AND c.status = 'posted'
             ORDER BY c.date_from
        """, [project_id])

    def get_commission(self, commission_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT c.*, p.code AS project_code, p.name AS project_name, p.status AS project_status, p.cost_center_id, e.code AS engineer_code, "
            "e.name_ar AS engineer_name, y.year_code, y.status AS year_status, u.username AS posted_by_name "
            "FROM sales.engineer_commissions c JOIN acc.projects p ON p.id = c.project_id "
            "JOIN party.sales_engineers e ON e.id = c.engineer_id JOIN core.fiscal_years y ON y.id = c.fiscal_year_id "
            "LEFT JOIN sec.app_users u ON u.id = c.posted_by WHERE c.id = %s"
            + (" FOR UPDATE OF c" if for_update else ""), [commission_id])

    def adjustments(self, commission_id: int, ex: Executor | None = None) -> list[dict]:
        """فروق الفترات السابقة اللي نزلت في الحركة — كل واحد على مهندس فترته."""
        return self._x(ex).fetch_all(
            "SELECT a.source_id, s.commission_no AS source_no, s.date_from, s.date_to, s.basis, s.percent, s.engineer_id, "
            "e.name_ar AS engineer_name, a.revenue, a.cost, a.profit, a.previous_amount, a.current_amount, a.amount "
            "FROM sales.engineer_commission_adjustments a JOIN sales.engineer_commissions s ON s.id = a.source_id "
            "JOIN party.sales_engineers e ON e.id = s.engineer_id WHERE a.commission_id = %s ORDER BY s.date_from",
            [commission_id])

    def insert_commission(self, data: dict[str, Any], user_id: int | None, ex: Executor) -> int:
        cols = (*FIELDS, "created_by")
        return int(ex.fetch_value(
            f"INSERT INTO sales.engineer_commissions ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
            [*(data[f] for f in FIELDS), user_id]))

    def update_commission(self, commission_id: int, data: dict[str, Any], ex: Executor,
                          expected_version: int | None = None) -> int:
        """بيرجّع عدد الصفوف (0 = الإصدار اتغيّر من جهاز تاني). الفروق ممكن تتغيّر لوحدها ← الإصدار بيزيد صريح."""
        clause, extra = version_clause(expected_version)
        return ex.execute(
            f"UPDATE sales.engineer_commissions SET {', '.join(f'{f} = %s' for f in FIELDS)}, row_version = row_version + 1 "
            "WHERE id = %s" + clause, [*(data[f] for f in FIELDS), commission_id, *extra])

    def set_status(self, commission_id: int, status: str, user_id: int | None, ex: Executor,
                   expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("UPDATE sales.engineer_commissions SET status = %s, posted_by = %s WHERE id = %s" + clause,
                          [status, user_id, commission_id, *extra])

    def delete_commission(self, commission_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM sales.engineer_commissions WHERE id = %s" + clause, [commission_id, *extra])

    def replace_adjustments(self, commission_id: int, rows: list[dict[str, Any]], ex: Executor) -> None:
        ex.execute("DELETE FROM sales.engineer_commission_adjustments WHERE commission_id = %s", [commission_id])
        for r in rows:
            ex.execute(f"INSERT INTO sales.engineer_commission_adjustments (commission_id, {', '.join(ADJUSTMENT_FIELDS)}) "
                       f"VALUES (%s, {', '.join(['%s'] * len(ADJUSTMENT_FIELDS))})",
                       [commission_id, *(r[f] for f in ADJUSTMENT_FIELDS)])
