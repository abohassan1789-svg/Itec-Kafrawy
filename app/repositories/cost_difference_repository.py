"""SQL «فروق التكلفة» (``inv.cost_adjustments`` + ``inv.cost_adjustment_lines`` + view ``inv.cost_pending_movements``
— سكريبت 0056).

* المستني القيد لكل مستند (من الـ view): اللي اتقيّد (قيد المستند + قيود فروقه) · الصح دلوقتي · الفرق.
* تفاصيل مستند: حركاته · الحركات اللي ممكن تكون غيّرت تكلفته (اتسجّلت بعده بتاريخ قبله) · قيود فروقه.
* القيد والإلغاء (المنطق والقيود في ``CostDifferenceService``) · مطابقة حسابات المخزون مع دفتر المخزون.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db

# الطرف / الجهة لكل نوع مستند (من غير ما الشاشة تعرف جداول المستندات).
_PARTY = """CASE d.source_type
    WHEN 'sales_invoice' THEN (SELECT c.name_ar FROM sales.sales_invoices x JOIN party.customers c ON c.id = x.customer_id
                                WHERE x.id = d.source_id)
    WHEN 'sales_return' THEN (SELECT c.name_ar FROM sales.sales_returns x JOIN party.customers c ON c.id = x.customer_id
                               WHERE x.id = d.source_id)
    WHEN 'purchase_invoice' THEN (SELECT s.name_ar FROM purch.purchase_invoices x
                                    JOIN party.suppliers s ON s.id = x.supplier_id WHERE x.id = d.source_id)
    WHEN 'purchase_return' THEN (SELECT s.name_ar FROM purch.purchase_returns x
                                   JOIN party.suppliers s ON s.id = x.supplier_id WHERE x.id = d.source_id)
    WHEN 'transfer' THEN (SELECT f.name_ar || ' ← ' || t.name_ar FROM inv.stock_transfers x
                            JOIN inv.warehouses f ON f.id = x.from_warehouse_id
                            JOIN inv.warehouses t ON t.id = x.to_warehouse_id WHERE x.id = d.source_id)
    WHEN 'stock_adjustment' THEN (SELECT 'جرد ' || w.name_ar FROM inv.stock_counts x
                                    JOIN inv.warehouses w ON w.id = x.warehouse_id WHERE x.id = d.source_id)
    WHEN 'opening_stock' THEN 'بضاعة أول المدة'
    ELSE NULL END"""

# اللي اتقيّد بقيود فروق مرحّلة لكل حركة.
_ADJ = """(SELECT l.movement_id, sum(l.diff) AS adjusted FROM inv.cost_adjustment_lines l
             JOIN inv.cost_adjustments a ON a.id = l.adjustment_id AND a.status = 'posted'
            WHERE l.movement_id IS NOT NULL GROUP BY l.movement_id)"""


class CostDifferenceRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- المستني القيد -----------------------------------------------------------
    def pending_documents(self, *, date_from: date | None = None, date_to: date | None = None,
                          source_type: str | None = None, item_id: int | None = None, show_zero: bool = False,
                          limit: int = 500, ex: Executor | None = None) -> list[dict]:
        """لكل مستند: ``booked`` (اللي اتقيّد) · ``current`` (الصح) · ``diff`` (+ التكلفة زادت) — بالتكلفة (موجب = طالع)."""
        return self._x(ex).fetch_all(
            f"""WITH d AS (
                SELECT p.source_type, p.source_id, max(p.source_no) AS source_no, min(p.movement_date) AS doc_date,
                       -sum(p.posted_value) AS booked, -sum(p.value) AS current, -sum(p.pending) AS diff,
                       count(*) AS lines, count(DISTINCT p.item_id) AS items,
                       (array_agg(p.item_id ORDER BY p.line_no))[1] AS first_item
                  FROM inv.cost_pending_movements p
                 WHERE (%(f)s::date IS NULL OR p.movement_date >= %(f)s)
                   AND (%(t)s::date IS NULL OR p.movement_date <= %(t)s)
                   AND (%(ty)s::text IS NULL OR p.source_type = %(ty)s)
                   AND (%(it)s::int IS NULL OR EXISTS (
                        SELECT 1 FROM inv.stock_movements q WHERE q.source_type = p.source_type
                           AND q.source_id = p.source_id AND q.item_id = %(it)s))
                 GROUP BY p.source_type, p.source_id
                HAVING %(z)s OR sum(p.pending) <> 0
                 ORDER BY min(p.movement_date), max(p.source_no)
                 LIMIT %(lim)s)
            SELECT d.*, t.name_ar AS type_name, i.name AS item_name, {_PARTY} AS party
              FROM d JOIN inv.stock_doc_types t ON t.code = d.source_type
              JOIN inv.items i ON i.id = d.first_item
             ORDER BY d.doc_date, d.source_no""",
            {"f": date_from, "t": date_to, "ty": source_type, "it": item_id, "z": bool(show_zero), "lim": int(limit)})

    def pending_movements(self, sources: list[tuple[str, int]], ex: Executor) -> list[dict]:
        """الحركات المستنية لمستندات معيّنة (بعد قفل الأصناف) — بالترتيب."""
        if not sources:
            return []
        types = [s[0] for s in sources]
        ids = [int(s[1]) for s in sources]
        return ex.fetch_all(
            "SELECT p.movement_id, p.source_type, p.source_id, p.source_no, p.line_no, p.movement_date, p.item_id, "
            "p.stock_kind, p.qty, p.posted_value, p.value, p.pending, i.category_id "
            "FROM inv.cost_pending_movements p JOIN inv.items i ON i.id = p.item_id "
            "JOIN unnest(%s::text[], %s::int[]) AS s(t, id) ON s.t = p.source_type AND s.id = p.source_id "
            "ORDER BY p.source_type, p.source_id, p.line_no", [types, ids])

    def source_items(self, sources: list[tuple[str, int]], ex: Executor) -> list[int]:
        if not sources:
            return []
        rows = ex.fetch_all(
            "SELECT DISTINCT m.item_id FROM inv.stock_movements m "
            "JOIN unnest(%s::text[], %s::int[]) AS s(t, id) ON s.t = m.source_type AND s.id = m.source_id",
            [[s[0] for s in sources], [int(s[1]) for s in sources]])
        return [int(r["item_id"]) for r in rows]

    def lock_items(self, item_ids: list[int], ex: Executor) -> None:
        """نفس قفل دفتر المخزون (``FOR NO KEY UPDATE`` بالترتيب) — القيد وإعادة الحساب بيتصفّوا ورا بعض."""
        if item_ids:
            ex.fetch_all("SELECT id FROM inv.items WHERE id = ANY(%s) ORDER BY id FOR NO KEY UPDATE",
                         [sorted(set(item_ids))])

    def pending_total(self, ex: Executor | None = None) -> Decimal:
        return self._x(ex).fetch_value("SELECT coalesce(-sum(pending), 0) FROM inv.cost_pending_movements")

    # ---- تفاصيل مستند --------------------------------------------------------------
    def source_movements(self, source_type: str, source_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            f"""SELECT m.id, m.line_no, m.movement_date, m.item_id, i.seq AS item_seq, i.name AS item_name,
                       u.name_ar AS unit_name, w.name_ar AS warehouse_name, m.stock_kind, m.qty, m.is_virtual,
                       m.booked_value + coalesce(a.adjusted, 0) AS posted_value, m.value,
                       m.value - m.booked_value - coalesce(a.adjusted, 0) AS pending, m.created_at
                  FROM inv.stock_movements m JOIN inv.items i ON i.id = m.item_id
                  JOIN inv.units u ON u.id = i.unit_id JOIN inv.warehouses w ON w.id = m.warehouse_id
                  LEFT JOIN {_ADJ} a ON a.movement_id = m.id
                 WHERE m.source_type = %s AND m.source_id = %s ORDER BY m.line_no""", [source_type, source_id])

    def possible_causes(self, source_type: str, source_id: int, limit: int = 12,
                        ex: Executor | None = None) -> list[dict]:
        """حركات نفس الأصناف اللي **اتسجّلت بعد المستند بتاريخ قبله** (شراء / مرتجع بتاريخ قديم …) — ولو المستند طلّع
        الرصيد بالسالب («من غير رصيد»): الداخل بعده اللي غطّاه (اتصلّح بسعره). اللي في نفس اليوم واترحّل بعده مابيأثرش
        (ترتيب الترحيل الفعلي — 0052)."""
        return self._x(ex).fetch_all(
            """WITH s AS (SELECT array_agg(DISTINCT item_id) AS items, max(movement_date) AS d, min(created_at) AS c,
                                bool_or(kind_qty_after < 0) AS short
                            FROM inv.stock_movements WHERE source_type = %(t)s AND source_id = %(id)s)
               SELECT x.source_type, t.name_ar AS type_name, x.source_no, x.movement_date, x.created_at,
                      i.name AS item_name, x.qty, x.unit_cost
                 FROM inv.stock_movements x CROSS JOIN s
                 JOIN inv.stock_doc_types t ON t.code = x.source_type JOIN inv.items i ON i.id = x.item_id
                WHERE x.item_id = ANY(s.items) AND NOT x.is_virtual AND x.created_at > s.c
                  AND (x.movement_date < s.d OR (s.short AND x.qty > 0))
                  AND NOT (x.source_type = %(t)s AND x.source_id = %(id)s)
                ORDER BY x.created_at DESC LIMIT %(lim)s""", {"t": source_type, "id": source_id, "lim": int(limit)})

    def source_adjustments(self, source_type: str, source_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT a.id, a.adj_no, a.adj_date, a.amount, a.status, a.cancel_reason, a.row_version, "
            "coalesce(u.full_name, u.username) AS created_by_name "
            "FROM inv.cost_adjustments a LEFT JOIN sec.app_users u ON u.id = a.created_by "
            "WHERE a.source_type = %s AND a.source_id = %s ORDER BY a.id", [source_type, source_id])

    # ---- القيود اللي اتعملت ---------------------------------------------------------
    def adjustments(self, *, date_from: date | None = None, date_to: date | None = None,
                    source_type: str | None = None, include_cancelled: bool = True, limit: int = 500,
                    ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            """SELECT a.id, a.adj_no, a.adj_date, a.source_type, t.name_ar AS type_name, a.source_id, a.source_no,
                      a.source_date, a.amount, a.status, a.cancel_reason, a.row_version, a.created_at,
                      coalesce(u.full_name, u.username) AS created_by_name
                 FROM inv.cost_adjustments a JOIN inv.stock_doc_types t ON t.code = a.source_type
                 LEFT JOIN sec.app_users u ON u.id = a.created_by
                WHERE (%(f)s::date IS NULL OR a.adj_date >= %(f)s) AND (%(t)s::date IS NULL OR a.adj_date <= %(t)s)
                  AND (%(ty)s::text IS NULL OR a.source_type = %(ty)s) AND (%(c)s OR a.status = 'posted')
                ORDER BY a.adj_date DESC, a.id DESC LIMIT %(lim)s""",
            {"f": date_from, "t": date_to, "ty": source_type, "c": bool(include_cancelled), "lim": int(limit)})

    def get_adjustment(self, adjustment_id: int, ex: Executor | None = None, *, lock: bool = False) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT * FROM inv.cost_adjustments WHERE id = %s" + (" FOR UPDATE" if lock else ""), [adjustment_id])

    def adjustment_lines(self, adjustment_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT movement_id, item_id, stock_kind, qty, booked_value, value, diff FROM inv.cost_adjustment_lines "
            "WHERE adjustment_id = %s ORDER BY id", [adjustment_id])

    def posted_for_source(self, source_type: str, source_id: int, ex: Executor) -> list[dict]:
        return ex.fetch_all(
            "SELECT * FROM inv.cost_adjustments WHERE source_type = %s AND source_id = %s AND status = 'posted' "
            "ORDER BY id FOR UPDATE", [source_type, source_id])

    def source_date(self, source_type: str, source_id: int, ex: Executor) -> date | None:
        return ex.fetch_value("SELECT max(movement_date) FROM inv.stock_movements WHERE source_type = %s "
                              "AND source_id = %s", [source_type, source_id])

    def insert_adjustment(self, data: dict[str, Any], ex: Executor) -> dict:
        return ex.fetch_one(
            "INSERT INTO inv.cost_adjustments (adj_no, adj_date, fiscal_year_id, source_type, source_id, source_no, "
            "source_date, amount, created_by) VALUES ('', %(adj_date)s, "
            "(SELECT id FROM core.fiscal_years WHERE %(adj_date)s BETWEEN start_date AND end_date), %(source_type)s, "
            "%(source_id)s, %(source_no)s, %(source_date)s, %(amount)s, %(created_by)s) RETURNING id, adj_no", data)

    def insert_lines(self, adjustment_id: int, lines: list[dict[str, Any]], ex: Executor) -> None:
        for line in lines:
            ex.execute(
                "INSERT INTO inv.cost_adjustment_lines (adjustment_id, movement_id, item_id, stock_kind, qty, "
                "booked_value, value, diff) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [adjustment_id, line["movement_id"], line["item_id"], line["stock_kind"], line["qty"],
                 line["posted_value"], line["value"], line["pending"]])

    def cancel(self, adjustment_id: int, reason: str, user_id: int | None, ex: Executor,
               expected_version: int | None = None) -> int:
        return ex.execute(
            "UPDATE inv.cost_adjustments SET status = 'cancelled', cancel_reason = %s, cancelled_at = now(), "
            "cancelled_by = %s WHERE id = %s AND status = 'posted' AND (%s::int IS NULL OR row_version = %s)",
            [reason, user_id, adjustment_id, expected_version, expected_version])

    # ---- المطابقة --------------------------------------------------------------------
    def inventory_accounts_balance(self, ex: Executor | None = None, *, through: date | None = None) -> Decimal:
        """رصيد حسابات المخزون (الافتراضي + حسابات أنواع الأصناف) من القيود المرحّلة."""
        return self._x(ex).fetch_value(
            """WITH accs AS (SELECT account_id FROM acc.default_accounts WHERE key = 'inventory' AND account_id IS NOT NULL
                             UNION SELECT inventory_account_id FROM inv.item_categories
                                    WHERE inventory_account_id IS NOT NULL)
               SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l
                 JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted'
                WHERE l.account_id IN (SELECT account_id FROM accs)
                  AND (%(day)s::date IS NULL OR e.entry_date <= %(day)s)""", {"day": through})

    def ledger_value(self, ex: Executor | None = None) -> Decimal:
        return self._x(ex).fetch_value("SELECT coalesce(sum(value), 0) FROM inv.item_costs")

    def doc_types(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT code, name_ar FROM inv.stock_doc_types WHERE code <> 'fake_dispatch' ORDER BY sort_order")

    def items(self, ex: Executor | None = None) -> list[dict]:
        """الأصناف المخزنية اللي ليها حركات (لفلتر الصنف)."""
        return self._x(ex).fetch_all(
            "SELECT i.id, i.seq, i.name FROM inv.items i WHERE NOT i.is_service "
            "AND EXISTS (SELECT 1 FROM inv.stock_movements m WHERE m.item_id = i.id) ORDER BY i.seq")
