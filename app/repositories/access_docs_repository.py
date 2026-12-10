"""SQL نقل مستندات الأكسس (``AccessDocsImport``) — السنين المالية · الأصناف المحذوفة · ربط ``access_id``."""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.database.db import Executor

_DOC_TABLES = ("purch.purchase_invoices", "purch.purchase_returns", "sales.sales_invoices", "sales.sales_returns")


class AccessDocsRepository:
    @staticmethod
    def year_codes(ex: Executor) -> set[str]:
        return {r["year_code"] for r in ex.fetch_all("SELECT year_code FROM core.fiscal_years")}

    @staticmethod
    def insert_year(ex: Executor, year: int) -> None:
        ex.execute("INSERT INTO core.fiscal_years (year_code, name_ar, start_date, end_date) VALUES (%s, %s, %s, %s)",
                   [str(year), f"السنة المالية {year}", dt.date(year, 1, 1), dt.date(year, 12, 31)])

    @staticmethod
    def item_access_map(ex: Executor) -> dict[int, int]:
        return {int(r["access_id"]): int(r["id"]) for r in ex.fetch_all(
            "SELECT id, access_id FROM inv.items WHERE access_id IS NOT NULL")}

    @staticmethod
    def inactive_items(ex: Executor) -> set[int]:
        return {int(r["id"]) for r in ex.fetch_all("SELECT id FROM inv.items WHERE NOT is_active")}

    @staticmethod
    def set_items_active(ex: Executor, ids: list[int], active: bool) -> None:
        if ids:
            ex.execute("UPDATE inv.items SET is_active = %s WHERE id = ANY(%s)", [active, ids])

    @staticmethod
    def done_docs(ex: Executor, table: str) -> set[tuple[int, str]]:
        assert table in _DOC_TABLES
        return {(int(r["access_id"]), r["stock_kind"]) for r in ex.fetch_all(
            f"SELECT access_id, stock_kind FROM {table} WHERE access_id IS NOT NULL")}

    @staticmethod
    def set_doc_access_id(ex: Executor, table: str, doc_id: int, access_id: int) -> None:
        assert table in _DOC_TABLES
        ex.execute(f"UPDATE {table} SET access_id = %s WHERE id = %s", [access_id, doc_id])

    @staticmethod
    def project_customers(ex: Executor) -> dict[int, tuple[int, int | None]]:
        """رقم الأكسس ← (رقم أمر التوريد، عميله)."""
        return {int(r["access_id"]): (int(r["id"]), r["customer_id"]) for r in ex.fetch_all(
            "SELECT id, access_id, customer_id FROM acc.projects WHERE access_id IS NOT NULL")}

    @staticmethod
    def main_warehouse(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT id FROM inv.warehouses WHERE is_default"))

    @staticmethod
    def main_treasury(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT id FROM cash.treasuries WHERE is_active ORDER BY seq LIMIT 1"))

    @staticmethod
    def system_party(ex: Executor, table: str) -> int:
        assert table in ("party.customers", "party.suppliers")
        return int(ex.fetch_value(f"SELECT id FROM {table} WHERE is_system ORDER BY id LIMIT 1"))

    @staticmethod
    def access_map(ex: Executor, table: str) -> dict[int, int]:
        assert table in ("party.customers", "party.suppliers", "party.employees")
        return {int(r["access_id"]): int(r["id"]) for r in ex.fetch_all(
            f"SELECT id, access_id FROM {table} WHERE access_id IS NOT NULL")}

    @staticmethod
    def count_rows(ex: Executor, sql: str, params: Any = None) -> int:
        return int(ex.fetch_value(sql, params) or 0)
