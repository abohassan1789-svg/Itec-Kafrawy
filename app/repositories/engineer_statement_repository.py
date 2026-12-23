"""SQL «كشف حساب مهندسي المبيعات» (12ب، المرحلة 11) — قراية بس، من القيود المترحّلة بس.

نفس تعريف كروت المهندسين (``SalesEngineerRepository.list_balances``): المدين في ``EARNED_DOCS`` خصم من «المستحق»، وأي مدين
تاني «مسدد». الرصيد الموجب = له.
"""

from __future__ import annotations

from datetime import date

from app.database.db import Database, Executor, get_db
from app.repositories.engineer_payment_repository import PAYMENT_DOC
from app.repositories.project_profitability_repository import COMMISSION_DOC
from app.repositories.sales_engineer_repository import EARNED_DOCS, OPENING_DOC

_LINES = "acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id AND j.status = 'posted'"


class EngineerStatementRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    @staticmethod
    def _whose(engineer_id: int | None) -> str:
        return "l.engineer_id IS NOT NULL" if engineer_id is None else "l.engineer_id = %(engineer)s"

    def openings(self, date_from: date, date_to: date, engineer_id: int | None, ex: Executor) -> list[dict]:
        """رصيد كل مهندس قبل الفترة، ومعاه قيد رصيده الافتتاحي لو تاريخه جوه الفترة (``inside``)."""
        return ex.fetch_all(f"""
            SELECT l.engineer_id, sum(l.credit - l.debit) AS balance, bool_or(j.entry_date >= %(start)s) AS inside
              FROM {_LINES}
             WHERE {self._whose(engineer_id)}
               AND (j.entry_date < %(start)s OR (j.source_type = '{OPENING_DOC}' AND j.entry_date <= %(end)s))
             GROUP BY l.engineer_id
        """, {"start": date_from, "end": date_to, "engineer": engineer_id})

    def moves(self, date_from: date, date_to: date, engineer_id: int | None, ex: Executor) -> list[dict]:
        """سطر لكل مهندس في القيد، الأقدم الأول. ``own`` = الحركة على أمره هو، وإلا فرق فترة قديمة على أمر اتنقل لغيره."""
        return ex.fetch_all(f"""
            WITH m AS MATERIALIZED (
                SELECT l.engineer_id, j.id AS entry_id, j.entry_date, j.source_type, j.source_id,
                       coalesce(j.source_no, j.entry_no) AS number,
                       min(coalesce(nullif(btrim(l.description), ''), j.description)) AS note,
                       sum(CASE WHEN j.source_type = ANY(%(earned)s) THEN l.credit - l.debit ELSE l.credit END) AS due,
                       sum(CASE WHEN j.source_type = ANY(%(earned)s) THEN 0 ELSE l.debit END) AS paid
                  FROM {_LINES}
                 WHERE {self._whose(engineer_id)} AND j.entry_date BETWEEN %(start)s AND %(end)s AND j.source_type <> '{OPENING_DOC}'
                 GROUP BY l.engineer_id, j.id),
            d AS (
                SELECT a.commission_id, s.engineer_id, sum(a.amount) AS amount,
                       string_agg(s.commission_no, '، ' ORDER BY s.date_from) AS sources
                  FROM sales.engineer_commission_adjustments a JOIN sales.engineer_commissions s ON s.id = a.source_id
                 WHERE a.commission_id IN (SELECT source_id FROM m WHERE source_type = '{COMMISSION_DOC}')
                 GROUP BY a.commission_id, s.engineer_id)
            SELECT m.*, e.code AS engineer_code, e.name_ar AS engineer, c.engineer_id = m.engineer_id AS own,
                   c.date_from, c.date_to, c.basis, c.percent, c.revenue, c.profit, c.period_amount,
                   d.amount AS adjustment, d.sources, o.code AS order_code, o.name AS order_name,
                   y.source_kind, y.reference_no, y.description AS payment_note, coalesce(t.name_ar, b.name_ar) AS source_name
              FROM m JOIN party.sales_engineers e ON e.id = m.engineer_id
              LEFT JOIN sales.engineer_commissions c ON m.source_type = '{COMMISSION_DOC}' AND c.id = m.source_id
              LEFT JOIN d ON d.commission_id = c.id AND d.engineer_id = m.engineer_id
              LEFT JOIN acc.projects o ON o.id = c.project_id
              LEFT JOIN cash.engineer_payments y ON m.source_type = '{PAYMENT_DOC}' AND y.id = m.source_id
              LEFT JOIN cash.treasuries t ON t.id = y.treasury_id
              LEFT JOIN cash.bank_accounts ba ON ba.id = y.bank_account_id
              LEFT JOIN cash.banks b ON b.id = ba.bank_id
             ORDER BY m.entry_date, m.entry_id, own DESC NULLS LAST, e.seq
        """, {"start": date_from, "end": date_to, "engineer": engineer_id, "earned": list(EARNED_DOCS)})

    def ledger(self, date_to: date, engineer_id: int | None, ex: Executor):
        """الرصيد في دفتر الأستاذ لحد آخر الفترة: حساب مستحقات المهندسين نفسه، أو سطور المهندس."""
        accounts = []
        where = self._whose(engineer_id)
        if engineer_id is None:                      # أرقام الحسابات قيمة صريحة ← الخطة بفهرس الحساب بدل قراية كل السطور
            accounts = [a["id"] for a in ex.fetch_all("SELECT id FROM acc.accounts WHERE party_kind = 'engineer'")]
            where = "l.account_id = ANY(%(accounts)s)"
        return ex.fetch_value(f"SELECT coalesce(sum(l.credit - l.debit), 0) FROM {_LINES} WHERE {where} AND j.entry_date <= %(end)s",
                              {"end": date_to, "engineer": engineer_id, "accounts": accounts})

    def orders_count(self, engineer_id: int, ex: Executor) -> int:
        """أوامر التوريد اللي اتصرف له عليها نسب."""
        return int(ex.fetch_value("SELECT count(DISTINCT project_id) FROM sales.engineer_commissions "
                                  "WHERE engineer_id = %s AND status = 'posted'", [engineer_id]))
