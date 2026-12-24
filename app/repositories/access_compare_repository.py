"""SQL المطابقة بعد نقل الأكسس (``AccessCompareService``) — قراية بس."""

from __future__ import annotations

from app.database.db import Executor

# قيود اللي اتعمل من البرنامج ومالوش أصل في الأكسس (مش هيرجع مع النقل).
_LOCAL_ENTRY = """(
    e.source_type IN ('opening_balance', 'fixed_asset', 'depreciation', 'asset_disposal', 'fx_revaluation',
                      'engineer_opening', 'engineer_commission', 'engineer_payment', 'fake_dispatch')
    OR e.source_type = 'manual' AND e.access_ref IS NULL
    OR (e.source_type, e.source_id) IN (
        SELECT t, id FROM sales.sales_invoices, unnest(ARRAY['sales_invoice', 'sales_receipt']) t WHERE access_id IS NULL
        UNION ALL SELECT t, id FROM sales.sales_returns, unnest(ARRAY['sales_return', 'sales_refund']) t
                   WHERE access_id IS NULL
        UNION ALL SELECT t, id FROM purch.purchase_invoices, unnest(ARRAY['purchase_invoice', 'purchase_payment']) t
                   WHERE access_id IS NULL
        UNION ALL SELECT t, id FROM purch.purchase_returns, unnest(ARRAY['purchase_return', 'purchase_refund']) t
                   WHERE access_id IS NULL
        UNION ALL SELECT 'customer_receipt', id FROM cash.customer_receipts WHERE access_ref IS NULL
        UNION ALL SELECT 'supplier_payment', id FROM cash.supplier_payments WHERE access_ref IS NULL
        UNION ALL SELECT 'expense', id FROM exp.expenses WHERE access_ref IS NULL))"""


class AccessCompareRepository:
    @staticmethod
    def items(ex: Executor) -> dict[int, dict]:
        return {int(r["access_id"]): r for r in ex.fetch_all(
            "SELECT access_id, code, name FROM inv.items WHERE access_id IS NOT NULL")}

    @staticmethod
    def layers(ex: Executor) -> list[dict]:
        """رصيد كل (صنف + نوع + تكلفة) في المخازن الحقيقية كلها."""
        return ex.fetch_all(
            "SELECT i.access_id, s.stock_kind, s.cost, sum(s.qty) AS qty FROM inv.stock_layers s "
            "JOIN inv.items i ON i.id = s.item_id WHERE i.access_id IS NOT NULL GROUP BY 1, 2, 3")

    @staticmethod
    def balances(ex: Executor, access_only: bool) -> list[dict]:
        """رصيد كل عميل ومورد وخزينة وحساب بنكي (مدين − دائن) من دفتر اليومية."""
        return ex.fetch_all(
            "WITH lines AS (SELECT l.* FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
            f"WHERE e.status = 'posted' AND NOT (%s AND {_LOCAL_ENTRY})) "
            "SELECT x.type, x.code, x.name, sum(l.debit - l.credit) AS balance FROM ("
            " SELECT 'customer' AS type, 1 AS n, id, code::text, name_ar AS name FROM party.customers"
            " UNION ALL SELECT 'supplier', 2, id, code::text, name_ar FROM party.suppliers"
            " UNION ALL SELECT 'treasury', 3, account_id, code::text, name_ar FROM cash.treasuries"
            " UNION ALL SELECT 'bank', 4, b.account_id, b.code::text, a.name_ar FROM cash.bank_accounts b"
            "           JOIN acc.accounts a ON a.id = b.account_id) x "
            "JOIN lines l ON x.id = CASE x.type WHEN 'customer' THEN l.customer_id WHEN 'supplier' THEN l.supplier_id "
            "ELSE l.account_id END "
            "GROUP BY x.type, x.n, x.code, x.name HAVING sum(l.debit - l.credit) <> 0 ORDER BY x.n, x.code", [access_only])

    @staticmethod
    def profit(ex: Executor, access_only: bool) -> list[dict]:
        """إيرادات ومصروفات كل سنة لكل حساب (من غير قيد الإقفال) · ``part`` = إيراد / تكلفة مبيعات / باقي المصروفات."""
        return ex.fetch_all(
            "SELECT y.year_code, CASE WHEN a.account_type = 'revenue' THEN 'revenue' WHEN a.role_code = 'cogs' THEN 'cogs' "
            "ELSE 'other' END AS part, sum(l.credit - l.debit) AS amount FROM acc.journal_lines l "
            "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
            "JOIN acc.accounts a ON a.id = l.account_id AND a.statement = 'is' "
            "JOIN core.fiscal_years y ON e.entry_date BETWEEN y.start_date AND y.end_date "
            f"WHERE e.source_type <> 'year_closing' AND NOT (%s AND {_LOCAL_ENTRY}) "
            "GROUP BY 1, 2 ORDER BY 1, 2", [access_only])

    @staticmethod
    def health(ex: Executor) -> dict:
        """أرقام لازم تبقى صفر أو متساوية بعد النقل."""
        return ex.fetch_one(
            "SELECT (SELECT count(*) FROM acc.journal_entries) AS entries, "
            "(SELECT count(*) FROM (SELECT entry_id FROM acc.journal_lines GROUP BY 1 HAVING sum(debit) <> sum(credit)) q) "
            " AS unbalanced, "
            "(SELECT coalesce(sum(value), 0) FROM inv.item_costs) AS stock_value, "
            "(SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l JOIN acc.accounts a "
            " ON a.id = l.account_id JOIN acc.journal_entries e ON e.id = l.entry_id "
            " WHERE a.role_code = 'inventory' AND e.status = 'posted') AS stock_account")
