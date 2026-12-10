"""SQL نقل سندات وشيكات الأكسس (``AccessCashImport``)."""

from __future__ import annotations

import datetime as dt

from app.database.db import Executor

_VOUCHERS = {"receipt": "cash.customer_receipts", "payment": "cash.supplier_payments"}
_INVOICES = {"receipt": "sales.sales_invoices", "payment": "purch.purchase_invoices"}


class AccessCashRepository:
    @staticmethod
    def access_map(ex: Executor, table: str) -> dict[int, int]:
        assert table in ("party.customers", "party.suppliers")
        return {int(r["access_id"]): int(r["id"]) for r in ex.fetch_all(
            f"SELECT id, access_id FROM {table} WHERE access_id IS NOT NULL")}

    @staticmethod
    def bank_map(ex: Executor) -> dict[int, int]:
        return {int(r["access_id"]): int(r["id"]) for r in ex.fetch_all(
            "SELECT id, access_id FROM cash.bank_accounts WHERE access_id IS NOT NULL")}

    @staticmethod
    def main_treasury(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT id FROM cash.treasuries WHERE is_active ORDER BY seq LIMIT 1"))

    @staticmethod
    def main_treasury_account(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT account_id FROM cash.treasuries WHERE is_active ORDER BY seq LIMIT 1"))

    @staticmethod
    def control_account(ex: Executor, table: str) -> int:
        assert table in ("party.customer_groups", "party.supplier_groups")
        return int(ex.fetch_value(f"SELECT control_account_id FROM {table} WHERE is_system ORDER BY id LIMIT 1"))

    @staticmethod
    def done_refs(ex: Executor) -> set[str]:
        return {r["access_ref"] for r in ex.fetch_all(
            "SELECT access_ref FROM cash.customer_receipts WHERE access_ref IS NOT NULL UNION ALL "
            "SELECT access_ref FROM cash.supplier_payments WHERE access_ref IS NOT NULL UNION ALL "
            "SELECT access_ref FROM acc.journal_entries WHERE access_ref IS NOT NULL")}

    @staticmethod
    def set_voucher_ref(ex: Executor, kind: str, voucher_id: int, ref: str) -> None:
        ex.execute(f"UPDATE {_VOUCHERS[kind]} SET access_ref = %s WHERE id = %s", [ref, voucher_id])

    @staticmethod
    def set_entry_ref(ex: Executor, entry_id: int, ref: str) -> None:
        ex.execute("UPDATE acc.journal_entries SET access_ref = %s WHERE id = %s", [ref, entry_id])

    @staticmethod
    def invoice_dates(ex: Executor, kind: str, ids: list[int]) -> dict[int, dt.date]:
        if not ids:
            return {}
        return {int(r["id"]): r["invoice_date"] for r in ex.fetch_all(
            f"SELECT id, invoice_date FROM {_INVOICES[kind]} WHERE id = ANY(%s)", [ids])}
