"""SQL تقرير «صرف نسب مهندسين المبيعات» (12ب، المرحلة 10) — قراية بس، والحركات المترحّلة بس.

سطر لكل مهندس في الحركة: مهندس الأمر بفترته وفروقه هو، وصاحب الفترة القديمة (لو غيره) بفرقه في سطر لوحده.
"""

from __future__ import annotations

from datetime import date

from app.database.db import Database, Executor, get_db
from app.repositories.project_profitability_repository import COMMISSION_DOC, COMMISSION_LINE
from app.repositories.sales_engineer_repository import EARNED_DOCS


class EngineerCommissionReportRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def rows(self, date_from: date, date_to: date, engineer_id: int | None, project_id: int | None, ex: Executor) -> list[dict]:
        """الفترة بتاريخ الصرف (= تاريخ القيد). الترتيب: التاريخ، وبعده الحركة، ومهندس الأمر قبل صاحب الفترة القديمة."""
        by_order = "" if project_id is None else "AND c.project_id = %(project)s"
        by_engineer = "" if engineer_id is None else "WHERE r.engineer_id = %(engineer)s"
        return ex.fetch_all(f"""
            WITH c AS MATERIALIZED (
                SELECT * FROM sales.engineer_commissions c
                 WHERE c.status = 'posted' AND c.commission_date BETWEEN %(start)s AND %(end)s {by_order}),
            d AS (
                SELECT a.commission_id, s.engineer_id, sum(a.amount) AS amount, min(s.date_from) AS date_from,
                       max(s.date_to) AS date_to, string_agg(s.commission_no, '، ' ORDER BY s.date_from) AS sources
                  FROM c JOIN sales.engineer_commission_adjustments a ON a.commission_id = c.id
                  JOIN sales.engineer_commissions s ON s.id = a.source_id
                 GROUP BY a.commission_id, s.engineer_id),
            r AS (
                SELECT c.id AS commission_id, c.engineer_id, false AS old, c.date_from, c.date_to, c.basis, c.percent,
                       c.revenue, c.cost, c.profit, c.period_amount, coalesce(d.amount, 0) AS adjustment, d.sources
                  FROM c LEFT JOIN d ON d.commission_id = c.id AND d.engineer_id = c.engineer_id
                UNION ALL
                SELECT c.id, d.engineer_id, true, d.date_from, d.date_to, NULL, NULL, NULL, NULL, NULL, 0, d.amount, d.sources
                  FROM c JOIN d ON d.commission_id = c.id AND d.engineer_id <> c.engineer_id)
            SELECT r.*, r.period_amount + r.adjustment AS value, c.commission_no AS number, c.commission_date,
                   e.code AS engineer_code, e.name_ar AS engineer, c.project_id, p.code AS order_code, p.name AS order_name,
                   coalesce(u.name_ar, 'بدون عميل') AS customer
              FROM r JOIN c ON c.id = r.commission_id
              JOIN party.sales_engineers e ON e.id = r.engineer_id
              JOIN acc.projects p ON p.id = c.project_id
              LEFT JOIN party.customers u ON u.id = p.customer_id
             {by_engineer}
             ORDER BY c.commission_date, c.id, r.old, e.seq
        """, {"start": date_from, "end": date_to, "engineer": engineer_id, "project": project_id})

    def accounts(self, engineer_ids: list[int], ex: Executor) -> list[dict]:
        """حساب كل مهندس من أوله: سطر لكل قيد (``amount`` اللي اتسجل له · ``paid`` المدفوع)، الأقدم الأول — نفس تعريف
        ``EngineerPaymentRepository.earned`` وكروت المهندسين."""
        return ex.fetch_all("""
            SELECT l.engineer_id, j.source_type, j.source_id,
                   sum(CASE WHEN j.source_type = ANY(%(earned)s) THEN l.credit - l.debit ELSE l.credit END) AS amount,
                   sum(CASE WHEN j.source_type = ANY(%(earned)s) THEN 0 ELSE l.debit END) AS paid
              FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id
             WHERE l.engineer_id = ANY(%(ids)s) AND j.status = 'posted'
             GROUP BY l.engineer_id, j.id ORDER BY l.engineer_id, j.entry_date, j.id
        """, {"earned": list(EARNED_DOCS), "ids": engineer_ids})

    def profit_item(self, date_from: date, date_to: date, project_id: int | None, ex: Executor) -> dict:
        """بند «نسبة مهندس المبيعات» في تقرير الربحية لنفس الفترة (``total``)، واللي فيه من غير حركات صرف (``manual``)."""
        by_order = "l.project_id IS NOT NULL" if project_id is None else "l.project_id = %(project)s"
        return ex.fetch_one(f"""
            SELECT coalesce(sum(l.debit - l.credit), 0) AS total,
                   coalesce(sum(l.debit - l.credit) FILTER (WHERE e.source_type IS DISTINCT FROM '{COMMISSION_DOC}'), 0) AS manual
              FROM acc.journal_lines l
              JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted'
              JOIN acc.accounts a ON a.id = l.account_id AND a.statement = 'is'
             WHERE e.entry_date BETWEEN %(start)s AND %(end)s AND e.source_type IS DISTINCT FROM 'year_closing'
               AND {by_order} AND {COMMISSION_LINE}
        """, {"start": date_from, "end": date_to, "project": project_id})

    # ---- اختيارات الفلاتر ------------------------------------------------------------------------
    def engineers(self, engineer_id: int | None = None) -> list[dict]:
        """اللي ليهم حركات صرف (الموقوف معاهم) — أو واحد برقمه حتى لو مالوش."""
        return self.db.fetch_all("""
            SELECT e.id, e.code, e.name_ar AS name, e.is_active FROM party.sales_engineers e
             WHERE CASE WHEN %(id)s::int IS NULL
                        THEN EXISTS (SELECT 1 FROM sales.engineer_commissions c WHERE c.engineer_id = e.id AND c.status = 'posted')
                        ELSE e.id = %(id)s END
             ORDER BY e.seq
        """, {"id": engineer_id})

    def orders(self, project_id: int | None = None) -> list[dict]:
        """أوامر التوريد اللي اتصرف عليها نسب — أو واحد برقمه."""
        return self.db.fetch_all("""
            SELECT p.id, p.code, p.name, coalesce(u.name_ar, 'بدون عميل') AS customer
              FROM acc.projects p LEFT JOIN party.customers u ON u.id = p.customer_id
             WHERE CASE WHEN %(id)s::int IS NULL
                        THEN EXISTS (SELECT 1 FROM sales.engineer_commissions c WHERE c.project_id = p.id AND c.status = 'posted')
                        ELSE p.id = %(id)s END
             ORDER BY p.order_date DESC, p.id DESC
        """, {"id": project_id})
