"""SQL مسح الحركات قبل نقل الأكسس من جديد (``MovementResetService``)."""

from __future__ import annotations

from app.database.db import Executor

SCHEMAS = ["sec", "core", "acc", "party", "inv", "sales", "purch", "cash", "exp"]

# المستندات اللي مالهاش أصل في الأكسس (اتعملت من البرنامج نفسه) ← مش هترجع مع النقل.
_LOCAL = {
    "فواتير بيع": "sales.sales_invoices WHERE access_id IS NULL",
    "مرتجعات بيع": "sales.sales_returns WHERE access_id IS NULL",
    "صرف وهمي": "sales.fake_dispatches",
    "نسب مهندسين المبيعات": "sales.engineer_commissions",
    "فواتير شراء": "purch.purchase_invoices WHERE access_id IS NULL",
    "مرتجعات شراء": "purch.purchase_returns WHERE access_id IS NULL",
    "سندات قبض": "cash.customer_receipts WHERE access_ref IS NULL",
    "سندات صرف": "cash.supplier_payments WHERE access_ref IS NULL",
    "شيكات": "cash.cheques WHERE access_ref IS NULL",
    "تحويلات خزائن وبنوك": "cash.cash_transfers",
    "حركات الشركاء": "cash.partner_transactions",
    "توزيعات أرباح": "acc.profit_distributions",
    "صرف مهندسين المبيعات": "cash.engineer_payments",
    "صرف عهدة": "cash.custody_disbursements WHERE access_ref IS NULL",
    "تسويات عهدة": "cash.custody_settlements WHERE access_ref IS NULL",
    "مصروفات": "exp.expenses WHERE access_ref IS NULL",
    "بضاعة أول المدة (سطور)": "inv.opening_stock_lines",
    "تحويلات مخازن": "inv.stock_transfers WHERE access_ref IS NULL",
    "جرد": "inv.stock_counts WHERE access_ref IS NULL",
    "قيود يدوي": "acc.journal_entries WHERE source_type = 'manual' AND access_ref IS NULL",
    "أرصدة افتتاحية (سطور)": "acc.opening_balance_lines",
    "أرصدة أول المدة لمهندسين المبيعات": "acc.journal_entries WHERE source_type = 'engineer_opening'",
    # شيك العميل بيتنقل مسودة (من غير خطوات) ومكتوب في بيانه «تاريخه في الأكسس» ← أي خطوة عليه من البرنامج
    "شيكات من الأكسس اتحركت من البرنامج": "cash.cheques c WHERE access_ref IS NOT NULL AND "
                                          "(SELECT count(*) FROM cash.cheque_events e WHERE e.cheque_id = c.id) > "
                                          "CASE WHEN c.description LIKE '%تاريخه في الأكسس%' THEN 0 ELSE 1 END",
    "أصول ثابتة": "acc.fixed_assets",
    "إهلاك (شهور)": "acc.depreciation_runs",
    "استبعاد أصول": "acc.asset_disposals",
    "إعادة تقييم عملات": "acc.fx_revaluations",
}


# مستندات الأكسس اللي ترحيلها اتلغى من البرنامج بعد النقل ← تعديلها هيضيع.
_FROM_ACCESS = {
    "sales.sales_invoices": "access_id", "sales.sales_returns": "access_id", "purch.purchase_invoices": "access_id",
    "purch.purchase_returns": "access_id", "cash.customer_receipts": "access_ref", "cash.supplier_payments": "access_ref",
    "cash.cheques": "access_ref", "cash.custody_disbursements": "access_ref", "cash.custody_settlements": "access_ref",
    "exp.expenses": "access_ref", "inv.stock_transfers": "access_ref",
    "inv.stock_counts": "access_ref",
}


class MovementResetRepository:
    @staticmethod
    def tables(ex: Executor) -> set[str]:
        return {r["name"] for r in ex.fetch_all(
            "SELECT schemaname || '.' || tablename AS name FROM pg_tables WHERE schemaname = ANY(%s)", [SCHEMAS])}

    @staticmethod
    def count(ex: Executor, table: str) -> int:
        return int(ex.fetch_value(f"SELECT count(*) FROM {table}"))

    @staticmethod
    def local_documents(ex: Executor) -> dict[str, int]:
        found = {name: int(ex.fetch_value(f"SELECT count(*) FROM {source}")) for name, source in _LOCAL.items()}
        found["مستندات من الأكسس اتعدّلت من البرنامج"] = sum(int(ex.fetch_value(
            f"SELECT count(*) FROM {table} h WHERE h.{column} IS NOT NULL AND EXISTS (SELECT 1 FROM sec.audit_log a "
            "WHERE a.entity = %s AND a.entity_id = h.id::text AND a.action = 'unpost')", [table]))
            for table, column in _FROM_ACCESS.items())
        return {name: n for name, n in found.items() if n}

    @staticmethod
    def local_parties(ex: Executor) -> list[str]:
        """العملاء والموردين ومهندسين المبيعات اللي اتضافوا من البرنامج (من غير «عميل نقدي» و«مورد نقدي» الأساسيين)."""
        return [r["label"] for r in ex.fetch_all(
            "SELECT 'عميل ' || code || ' «' || name_ar || '»' AS label, 1 AS n, id FROM party.customers "
            "WHERE access_id IS NULL AND NOT is_system UNION ALL "
            "SELECT 'مورد ' || code || ' «' || name_ar || '»', 2, id FROM party.suppliers "
            "WHERE access_id IS NULL AND NOT is_system UNION ALL "
            "SELECT 'مهندس ' || code || ' «' || name_ar || '»', 3, id FROM party.sales_engineers ORDER BY n, id")]

    @staticmethod
    def deletable_account(ex: Executor, code: str) -> bool:
        """حساب فرعي مش أساسي في البرنامج (واللي مربوط بأي إعداد بيوقفه فحص الـ FK)."""
        return bool(ex.fetch_value("SELECT count(*) FROM acc.accounts WHERE code = %s AND is_leaf AND NOT is_system", [code]))

    @staticmethod
    def closed_years(ex: Executor) -> list[str]:
        return [r["year_code"] for r in ex.fetch_all(
            "SELECT year_code FROM core.fiscal_years WHERE status = 'closed' ORDER BY start_date")]

    @staticmethod
    def wipe(ex: Executor, tables: list[str], drop_trial: bool = False, drop_accounts: list[str] = ()) -> None:
        """يقفل الجداول ويفضّيها ويفتح السنين. الحماية (triggers والـ FK) متعطّلة جوه الـ transaction دي بس."""
        ex.execute(f"LOCK TABLE {', '.join(tables)} IN ACCESS EXCLUSIVE MODE")
        ex.execute("SET LOCAL session_replication_role = replica")
        for table in tables:
            ex.execute(f"DELETE FROM {table}")
        if drop_trial:
            for table in ("party.customers", "party.suppliers"):
                ex.execute(f"DELETE FROM {table} WHERE access_id IS NULL AND NOT is_system")
            ex.execute("UPDATE acc.projects SET engineer_id = NULL, sales_engineer = NULL, commission_percent = 0 "
                       "WHERE engineer_id IS NOT NULL")
            ex.execute("DELETE FROM party.sales_engineers")
        if drop_accounts:
            ex.execute("DELETE FROM acc.accounts WHERE code = ANY(%s)", [list(drop_accounts)])
        ex.execute("UPDATE core.fiscal_years SET status = 'open', closed_at = NULL, closed_by = NULL "
                   "WHERE status = 'closed'")
        ex.execute("SET LOCAL session_replication_role = origin")

    @staticmethod
    def orphans(ex: Executor) -> list[str]:
        """كل FK في القاعدة: سطور بتشاور على سجل مش موجود (الفحص اللي المسح عطّله)."""
        found = []
        for fk in ex.fetch_all(
                "SELECT c.conname, c.conrelid::regclass::text AS child, c.confrelid::regclass::text AS parent, "
                "(SELECT array_agg(a.attname::text ORDER BY k.n) FROM unnest(c.conkey) WITH ORDINALITY k(num, n) "
                " JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.num) AS cols, "
                "(SELECT array_agg(a.attname::text ORDER BY k.n) FROM unnest(c.confkey) WITH ORDINALITY k(num, n) "
                " JOIN pg_attribute a ON a.attrelid = c.confrelid AND a.attnum = k.num) AS keys "
                "FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
                "WHERE c.contype = 'f' AND n.nspname = ANY(%s) ORDER BY 2, 1", [SCHEMAS]):
            filled = " AND ".join(f'c."{col}" IS NOT NULL' for col in fk["cols"])
            same = " AND ".join(f'p."{key}" = c."{col}"' for col, key in zip(fk["cols"], fk["keys"]))
            n = ex.fetch_value(f"SELECT count(*) FROM {fk['child']} c WHERE {filled} "
                               f"AND NOT EXISTS (SELECT 1 FROM {fk['parent']} p WHERE {same})")
            if n:
                found.append(f"{fk['child']} ← {fk['parent']} ({fk['conname']}): {n}")
        return found
