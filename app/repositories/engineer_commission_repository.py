"""SQL حركات صرف نسب مهندسين المبيعات (``sales.engineer_commissions`` — سكريبت 0077) — المرحلة 12ب.

الأرقام نفسها (الإيراد والتكلفة) من ``ProjectProfitabilityRepository.lines`` مش من هنا.
ترتيب القفل: المهندس ← أمر التوريد ← الحركة (نفس ترتيب حفظ أمر التوريد وتغيير اسم المهندس).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

FIELDS = ("commission_date", "project_id", "engineer_id", "date_from", "date_to", "basis", "percent", "revenue", "cost",
          "profit", "period_amount", "adjustment_amount", "total_amount", "notes")
ADJUSTMENT_FIELDS = ("source_id", "revenue", "cost", "profit", "previous_amount", "current_amount", "amount")


class EngineerCommissionRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- أمر التوريد ومهندسه -----------------------------------------------------------
    def project(self, project_id: int, ex: Executor | None = None, lock: bool = False) -> dict | None:
        """الأمر بمهندسه ونسبته. ``lock`` = حركات الأمر بالدور (ومابيعطّلش الفواتير الجديدة عليه)."""
        return self._x(ex).fetch_one(
            "SELECT p.id, p.code, p.name, p.status, p.engineer_id, p.commission_percent AS percent, "
            "p.commission_basis AS basis, e.name_ar AS engineer_name, e.is_active AS engineer_active "
            "FROM acc.projects p LEFT JOIN party.sales_engineers e ON e.id = p.engineer_id WHERE p.id = %s"
            + (" FOR NO KEY UPDATE OF p" if lock else ""), [project_id])

    def lock_engineer(self, engineer_id: int, ex: Executor) -> None:
        ex.fetch_one("SELECT id FROM party.sales_engineers WHERE id = %s FOR SHARE", [engineer_id])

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
            "SELECT c.*, p.code AS project_code, p.name AS project_name, e.code AS engineer_code, e.name_ar AS engineer_name "
            "FROM sales.engineer_commissions c JOIN acc.projects p ON p.id = c.project_id "
            "JOIN party.sales_engineers e ON e.id = c.engineer_id WHERE c.id = %s"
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

    def replace_adjustments(self, commission_id: int, rows: list[dict[str, Any]], ex: Executor) -> None:
        ex.execute("DELETE FROM sales.engineer_commission_adjustments WHERE commission_id = %s", [commission_id])
        for r in rows:
            ex.execute(f"INSERT INTO sales.engineer_commission_adjustments (commission_id, {', '.join(ADJUSTMENT_FIELDS)}) "
                       f"VALUES (%s, {', '.join(['%s'] * len(ADJUSTMENT_FIELDS))})",
                       [commission_id, *(r[f] for f in ADJUSTMENT_FIELDS)])
