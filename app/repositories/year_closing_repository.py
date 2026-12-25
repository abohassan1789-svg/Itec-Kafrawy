"""SQL «إقفال السنة» (``acc.year_end_closings`` + قيد ``year_closing`` — سكريبت 0058) — المرحلة 10.

* الأرصدة من سطور القيود **المرحّلة** بس — وقيد الإقفال بتاع السنة نفسها **مستبعد** في حسبة «قبل الإقفال».
* المراجعة: قيود ومستندات مسودة بتاريخ السنة · فروق تكلفة مستنية القيد · توازن السنة · أرصدة بعملة أجنبية ·
  شيكات مفتوحة.
* ``lock_years``: قفل صفوف السنين (اللي قبل · السنة · اللي بعد) ``FOR UPDATE`` **بترتيب التاريخ** — الإقفال وإلغاؤه
  بيقفلوا بنفس الترتيب فجهازين مايعملوش deadlock، وأي ترحيل بتاريخ السنة (الـ triggers بتقفل صف السنة ``FOR SHARE``)
  بيستنى لحد ما الإقفال يخلص.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.fx_revaluation_repository import REVALUED_LINES

# المستندات اللي ليها مسودات بتاريخ السنة (نفس قايمة core.fiscal_years_voucher_guard — 0057 / 0060) + اسمها في الرسالة.
DRAFT_DOCS: tuple[tuple[str, str], ...] = (
    ("cash.customer_receipts", "سند قبض"), ("cash.supplier_payments", "سند صرف"),
    ("cash.customer_payments", "سند صرف عملاء (قديم)"), ("cash.cash_transfers", "تحويل خزائن وبنوك"),
    ("cash.cheques", "شيك"), ("cash.custody_disbursements", "صرف عهدة"), ("cash.custody_settlements", "تسوية عهدة"),
    ("cash.partner_transactions", "حركة شريك"), ("acc.profit_distributions", "توزيع أرباح"),
    ("inv.stock_transfers", "تحويل مخازن"), ("inv.stock_counts", "جرد"), ("purch.purchase_invoices", "فاتورة شراء"),
    ("purch.purchase_returns", "مرتجع مشتريات"), ("sales.sales_invoices", "فاتورة بيع"),
    ("sales.sales_returns", "مرتجع مبيعات"), ("sales.fake_dispatches", "صرف وهمي"), ("exp.expenses", "مصروف"),
    ("acc.fixed_assets", "أصل ثابت"), ("acc.depreciation_runs", "إهلاك"),
    ("acc.asset_disposals", "بيع / استبعاد أصول"), ("acc.fx_revaluations", "إعادة تقييم عملات"),
    ("sales.engineer_commissions", "صرف نسبة مهندس مبيعات"), ("cash.engineer_payments", "سداد مهندس مبيعات"),
)
CHEQUE_OPEN = {"portfolio": "في الحافظة", "under_collection": "تحت التحصيل", "endorsed": "مظهّر",
               "issued": "صادر لسه ماتصرفش"}

_NOT_THIS_CLOSING = ("NOT (e.source_type = 'year_closing' AND e.fiscal_year_id = %(y)s)")


class YearClosingRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- السنين ------------------------------------------------------------------
    def years(self, ex: Executor | None = None) -> list[dict]:
        """كل السنين بالترتيب + الإقفال الشغّال (لو فيه)."""
        return self._x(ex).fetch_all(
            "SELECT y.id, y.year_code, y.name_ar, y.start_date, y.end_date, y.status, y.closed_at, y.row_version, "
            "       c.id AS closing_id, c.closing_no "
            "FROM core.fiscal_years y "
            "LEFT JOIN acc.year_end_closings c ON c.fiscal_year_id = y.id AND c.status = 'closed' "
            "ORDER BY y.start_date")

    def lock_years(self, year_ids: list[int], ex: Executor) -> None:
        if year_ids:
            # Opening posts lock the singleton before the year. Keep this order on close.
            ex.fetch_one("SELECT id FROM acc.opening_balances WHERE id=1 FOR UPDATE")
            ex.fetch_all("SELECT id FROM core.fiscal_years WHERE id = ANY(%s) ORDER BY start_date FOR UPDATE",
                         [sorted(set(year_ids))])

    def set_year_status(self, year_id: int, closed: bool, user_id: int | None, ex: Executor) -> int:
        if closed:
            return ex.execute("UPDATE core.fiscal_years SET status = 'closed', closed_at = now(), closed_by = %s "
                              "WHERE id = %s AND status = 'open'", [user_id, year_id])
        return ex.execute("UPDATE core.fiscal_years SET status = 'open', closed_at = NULL, closed_by = NULL "
                          "WHERE id = %s AND status = 'closed'", [year_id])

    # ---- الأرصدة (قبل قيد إقفال السنة دي) --------------------------------------------------
    def income_balances(self, year: dict, ex: Executor | None = None) -> list[dict]:
        """حسابات قائمة الدخل الفرعية في السنة: ``balance`` = مدين − دائن (من غير قيد إقفالها)."""
        return self._x(ex).fetch_all(
            "SELECT a.id AS account_id, a.code, a.name_ar AS name, a.account_type, "
            "       sum(l.debit - l.credit) AS balance "
            "FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            "JOIN acc.accounts a ON a.id = l.account_id AND a.statement = 'is' "
            f"WHERE e.entry_date BETWEEN %(s)s AND %(t)s AND {_NOT_THIS_CLOSING} "
            "GROUP BY a.id, a.code, a.name_ar, a.account_type HAVING sum(l.debit - l.credit) <> 0 "
            "ORDER BY a.code",
            {"s": year["start_date"], "t": year["end_date"], "y": year["id"]})

    def balance_sheet(self, year: dict, ex: Executor | None = None) -> list[dict]:
        """حسابات الميزانية الفرعية آخر السنة (كل اللي قبلها) — من غير قيد إقفال السنة دي."""
        return self._x(ex).fetch_all(
            "SELECT a.id AS account_id, a.code, a.name_ar AS name, a.account_type, "
            "       sum(l.debit - l.credit) AS balance "
            "FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            "JOIN acc.accounts a ON a.id = l.account_id AND a.statement = 'bs' "
            f"WHERE e.entry_date <= %(t)s AND {_NOT_THIS_CLOSING} "
            "GROUP BY a.id, a.code, a.name_ar, a.account_type "
            "ORDER BY a.code",
            {"t": year["end_date"], "y": year["id"]})

    def account_balance(self, account_id: int, year: dict, ex: Executor | None = None) -> Decimal:
        """رصيد حساب (مدين − دائن) آخر السنة من غير قيد إقفالها."""
        return Decimal(self._x(ex).fetch_value(
            "SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            f"WHERE l.account_id = %(a)s AND e.entry_date <= %(t)s AND {_NOT_THIS_CLOSING}",
            {"a": account_id, "t": year["end_date"], "y": year["id"]}))

    def retained_account(self, ex: Executor | None = None) -> dict | None:
        """الحساب الافتراضي «الأرباح المحتجزة» (المفتاح retained)."""
        return self._x(ex).fetch_one(
            "SELECT d.name_ar AS key_name, a.id, a.code, a.name_ar AS name, a.is_leaf, a.is_active "
            "FROM acc.default_accounts d LEFT JOIN acc.accounts a ON a.id = d.account_id WHERE d.key = 'retained'")

    # ---- المراجعة --------------------------------------------------------------------
    def draft_entries(self, year_id: int, ex: Executor | None = None) -> int:
        return int(self._x(ex).fetch_value(
            "SELECT count(*) FROM acc.journal_entries WHERE fiscal_year_id = %s AND status = 'draft'", [year_id]))

    def pending_opening(self, year_id: int, ex: Executor) -> bool:
        return bool(ex.fetch_value("""
            SELECT EXISTS (
                SELECT 1 FROM acc.opening_balances h
                JOIN core.fiscal_years y ON h.balance_date BETWEEN y.start_date AND y.end_date
                WHERE y.id=%s AND h.status='draft'
                  AND (EXISTS (SELECT 1 FROM acc.opening_balance_lines)
                       OR EXISTS (SELECT 1 FROM inv.opening_stock_lines))
            )""", [year_id]))

    def draft_documents(self, year_id: int, ex: Executor | None = None) -> list[dict]:
        """[{name, n}] لكل نوع مستند فيه مسودات في السنة."""
        x = self._x(ex)
        tables = [(t, name) for t, name in DRAFT_DOCS if x.fetch_value("SELECT to_regclass(%s) IS NOT NULL", [t])]
        if not tables:
            return []
        union = " UNION ALL ".join(
            f"SELECT {i} AS k, count(*) AS n FROM {t} WHERE fiscal_year_id = %(y)s AND status = 'draft'"
            for i, (t, _name) in enumerate(tables))
        rows = x.fetch_all(f"SELECT k, n FROM ({union}) s WHERE n > 0 ORDER BY k", {"y": year_id})
        return [{"name": tables[int(r["k"])][1], "n": int(r["n"])} for r in rows]

    def cost_pending(self, year: dict, ex: Executor | None = None) -> dict:
        """مستندات تكلفتها اتغيّرت ومستنية «فروق التكلفة» بتاريخ السنة (نفس شرط 0056)."""
        return self._x(ex).fetch_one(
            "SELECT count(*) AS n, coalesce(-sum(pending), 0) AS net FROM ("
            "  SELECT source_type, source_id, sum(pending) AS pending FROM inv.cost_pending_movements "
            "   WHERE movement_date BETWEEN %s AND %s GROUP BY source_type, source_id HAVING sum(pending) <> 0) x",
            [year["start_date"], year["end_date"]])

    def year_totals(self, year: dict, ex: Executor | None = None) -> dict:
        """مجموع المدين والدائن للقيود المرحّلة في السنة (من غير قيد إقفالها)."""
        return self._x(ex).fetch_one(
            "SELECT coalesce(sum(e.total_debit), 0) AS debit, coalesce(sum(e.total_credit), 0) AS credit, "
            "       count(*) AS entries "
            "FROM acc.journal_entries e WHERE e.fiscal_year_id = %(y)s AND e.status = 'posted' "
            "AND e.source_type <> 'year_closing'", {"y": year["id"]})

    def foreign_balances(self, year: dict, ex: Executor | None = None) -> list[dict]:
        """أرصدة بعملة أجنبية آخر السنة — نفس اللي «إعادة تقييم العملات» بتقيّمه (خزائن · بنوك · أطراف)."""
        return self._x(ex).fetch_all(
            "SELECT a.code, a.name_ar AS name, l.currency_code, "
            "       sum(CASE WHEN l.debit > 0 THEN l.amount_fc ELSE -l.amount_fc END) AS amount_fc "
            "FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            "JOIN acc.accounts a ON a.id = l.account_id "
            f"WHERE l.currency_code IS NOT NULL AND e.entry_date <= %s AND {REVALUED_LINES} "
            "GROUP BY a.code, a.name_ar, l.currency_code "
            "HAVING sum(CASE WHEN l.debit > 0 THEN l.amount_fc ELSE -l.amount_fc END) <> 0 "
            "ORDER BY a.code, l.currency_code", [year["end_date"]])

    def fx_revaluation_for(self, period, ex: Executor | None = None) -> dict | None:
        """مستند «💱 إعادة تقييم العملات» بتاع شهر (0065) — للتنبيه لو آخر شهر في السنة مااتقيّمش."""
        if not self._x(ex).fetch_value("SELECT to_regclass('acc.fx_revaluations') IS NOT NULL"):
            return None
        return self._x(ex).fetch_one("SELECT id, doc_no, status FROM acc.fx_revaluations WHERE period = %s", [period])

    def open_cheques(self, ex: Executor | None = None) -> list[dict]:
        """الشيكات اللي لسه ماخلصتش (حالياً): الحافظة · تحت التحصيل · مظهّر · صادر."""
        if not self._x(ex).fetch_value("SELECT to_regclass('cash.cheques') IS NOT NULL"):
            return []
        return self._x(ex).fetch_all(
            "SELECT status, count(*) AS n, sum(amount) AS amount FROM cash.cheques WHERE status = ANY(%s) "
            "GROUP BY status ORDER BY status", [list(CHEQUE_OPEN)])

    # ---- الإقفالات --------------------------------------------------------------------
    def active_closing(self, year_id: int, ex: Executor | None = None, *, lock: bool = False) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT c.*, u.username AS created_by_name FROM acc.year_end_closings c "
            "LEFT JOIN sec.app_users u ON u.id = c.created_by "
            "WHERE c.fiscal_year_id = %s AND c.status = 'closed'" + (" FOR UPDATE OF c" if lock else ""), [year_id])

    def get_closing(self, closing_id: int, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one("SELECT * FROM acc.year_end_closings WHERE id = %s", [closing_id])

    def closings(self, ex: Executor | None = None) -> list[dict]:
        """سجل الإقفالات كله (الأحدث فوق)."""
        return self._x(ex).fetch_all(
            "SELECT c.id, c.closing_no, c.fiscal_year_id, y.year_code, c.entry_date, c.net_profit, c.status, "
            "       c.cancel_reason, c.created_at, c.cancelled_at, u.username AS created_by_name, "
            "       cu.username AS cancelled_by_name "
            "FROM acc.year_end_closings c JOIN core.fiscal_years y ON y.id = c.fiscal_year_id "
            "LEFT JOIN sec.app_users u ON u.id = c.created_by LEFT JOIN sec.app_users cu ON cu.id = c.cancelled_by "
            "ORDER BY c.id DESC")

    def insert_closing(self, data: dict[str, Any], ex: Executor) -> dict:
        return ex.fetch_one(
            "INSERT INTO acc.year_end_closings (closing_no, fiscal_year_id, entry_date, retained_account_id, "
            "total_revenue, total_expense, net_profit, retained_before, retained_after, lines_count, balances, "
            "created_by) VALUES ('', %(y)s, %(d)s, %(r)s, %(rev)s, %(exp)s, %(net)s, %(rb)s, %(ra)s, %(n)s, "
            "%(bal)s::jsonb, %(u)s) RETURNING id, closing_no, entry_date",
            {"y": data["fiscal_year_id"], "d": data["entry_date"], "r": data["retained_account_id"],
             "rev": data["total_revenue"], "exp": data["total_expense"], "net": data["net_profit"],
             "rb": data["retained_before"], "ra": data["retained_after"], "n": data["lines_count"],
             "bal": json.dumps(data["balances"], ensure_ascii=False, default=str), "u": data.get("created_by")})

    def cancel_closing(self, closing_id: int, reason: str, user_id: int | None, ex: Executor,
                       expected_version: int | None = None) -> int:
        return ex.execute(
            "UPDATE acc.year_end_closings SET status = 'cancelled', cancel_reason = %s, cancelled_at = now(), "
            "cancelled_by = %s WHERE id = %s AND status = 'closed' AND (%s::int IS NULL OR row_version = %s)",
            [reason, user_id, closing_id, expected_version, expected_version])

    def today(self, ex: Executor | None = None) -> date:
        """تاريخ السيرفر (نفس اللي القاعدة بتقارن بيه «السنة خلصت»)."""
        return self._x(ex).fetch_value("SELECT current_date")
