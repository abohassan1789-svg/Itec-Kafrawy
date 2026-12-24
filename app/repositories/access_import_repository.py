"""SQL نقل الأصناف والماركات من الأكسس (``AccessImportService``) — كل الكتابة جوه ``Tx`` واحد."""

from __future__ import annotations

from typing import Any

from app.database.db import Executor


class AccessImportRepository:
    @staticmethod
    def lock(ex: Executor) -> None:
        """نفس أقفال الترقيم بتاعة الشاشات (جهاز بيضيف صنف أو ماركة في نفس الوقت بيستنى النقل يخلص)."""
        ex.execute("SELECT pg_advisory_xact_lock(hashtext('inv.item_brands.code'))")
        ex.execute("SELECT pg_advisory_xact_lock(hashtext('inv.items.code'))")

    @staticmethod
    def brands(ex: Executor) -> list[dict]:
        return ex.fetch_all("SELECT id, name FROM inv.item_brands")

    @staticmethod
    def next_brand_seq(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT coalesce(max(seq), 0) + 1 FROM inv.item_brands"))

    @staticmethod
    def insert_brand(ex: Executor, seq: int, name: str, notes: str | None) -> int:
        return int(ex.fetch_value(
            "INSERT INTO inv.item_brands (seq, name, notes) VALUES (%s, %s, %s) RETURNING id", [seq, name, notes]))

    @staticmethod
    def categories(ex: Executor) -> list[dict]:
        return ex.fetch_all("SELECT id, name, access_name FROM inv.item_categories")

    @staticmethod
    def units(ex: Executor) -> dict[str, int]:
        return {r["code"]: int(r["id"]) for r in ex.fetch_all("SELECT id, code FROM inv.units")}

    @staticmethod
    def tax_id(ex: Executor, code: str) -> int | None:
        value = ex.fetch_value("SELECT id FROM acc.tax_codes WHERE code = %s", [code])
        return int(value) if value is not None else None

    @staticmethod
    def items(ex: Executor) -> list[dict]:
        """الأصناف اللي موجودة (للاسم المتكرر في نفس النوع ولتعدية اللي اتنقل قبل كده)."""
        return ex.fetch_all("SELECT id, name, category_id, access_id FROM inv.items")

    @staticmethod
    def next_item_seq(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT coalesce(max(seq), 0) + 1 FROM inv.items"))

    @staticmethod
    def insert_item(ex: Executor, row: dict[str, Any]) -> int:
        cols = ("seq", "name", "description", "category_id", "brand_id", "unit_id", "tax_code_id", "notes",
                "is_active", "access_id")
        return int(ex.fetch_value(
            f"INSERT INTO inv.items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
            [row[c] for c in cols]))

    @staticmethod
    def delete_unused_item(ex: Executor, item_id: int) -> bool:
        """يمسح الصنف لو مفيش أي جدول بيشاور عليه (بعد مسح الحركات) — غير كده False والصنف بيفضل."""
        refs = ex.fetch_all(
            "SELECT c.conrelid::regclass::text AS t, a.attname AS col FROM pg_constraint c JOIN pg_attribute a "
            "ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] WHERE c.contype = 'f' "
            "AND c.confrelid = 'inv.items'::regclass AND array_length(c.conkey, 1) = 1")
        if any(ex.fetch_value(f"SELECT EXISTS (SELECT 1 FROM {r['t']} WHERE \"{r['col']}\" = %s)", [item_id])
               for r in refs):
            return False
        ex.execute("DELETE FROM inv.items WHERE id = %s", [item_id])
        return True

    @staticmethod
    def update_row(ex: Executor, table: str, row_id: int, values: dict[str, Any]) -> None:
        """تعديل سجل أساسي من ملف أكسس أحدث (``AccessRefresh``)."""
        assert table in ("inv.items", "party.customers", "party.suppliers", "party.employees", "acc.projects")
        ex.execute(f"UPDATE {table} SET {', '.join(f'{c} = %s' for c in values)} WHERE id = %s",
                   [*values.values(), row_id])

    # ================================================================ البيانات الأساسية (0066)
    @staticmethod
    def lock_master(ex: Executor) -> None:
        """نفس أقفال الترقيم بتاعة شاشات العملاء والموردين والموظفين."""
        for key in ("party.customers.code", "party.suppliers.code", "party.employees.code"):
            ex.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [key])

    @staticmethod
    def access_ids(ex: Executor, table: str) -> set[int]:
        assert table in ("party.customers", "party.suppliers", "party.employees", "cash.bank_accounts",
                         "acc.projects")
        return {int(r["access_id"]) for r in ex.fetch_all(
            f"SELECT access_id FROM {table} WHERE access_id IS NOT NULL")}

    @staticmethod
    def access_map(ex: Executor, table: str) -> dict[int, int]:
        """رقم الأكسس ← رقم السجل في البرنامج."""
        assert table in ("party.customers", "party.suppliers", "party.employees", "cash.bank_accounts",
                         "acc.projects")
        return {int(r["access_id"]): int(r["id"]) for r in ex.fetch_all(
            f"SELECT id, access_id FROM {table} WHERE access_id IS NOT NULL")}

    @staticmethod
    def names(ex: Executor, table: str) -> set[str]:
        assert table in ("party.customers", "party.suppliers", "party.employees")
        return {r["n"] for r in ex.fetch_all(f"SELECT lower(btrim(name_ar)) AS n FROM {table}")}

    @staticmethod
    def tax_numbers(ex: Executor, table: str) -> set[str]:
        assert table in ("party.customers", "party.suppliers")
        return {r["n"] for r in ex.fetch_all(
            f"SELECT party.normalize_tax_no(tax_reg_no) AS n FROM {table} WHERE tax_reg_no IS NOT NULL")}

    @staticmethod
    def system_group(ex: Executor, table: str) -> dict:
        assert table in ("party.customer_groups", "party.supplier_groups")
        return ex.fetch_one(f"SELECT * FROM {table} WHERE is_system ORDER BY id LIMIT 1")

    @staticmethod
    def next_customer_code(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT coalesce(max(code::bigint), 0) + 1 FROM party.customers"))

    @staticmethod
    def next_seq(ex: Executor, table: str) -> int:
        assert table in ("party.suppliers", "party.employees")
        return int(ex.fetch_value(f"SELECT coalesce(max(seq), 0) + 1 FROM {table}"))

    @staticmethod
    def _insert(ex: Executor, table: str, row: dict[str, Any]) -> int:
        cols = list(row)
        return int(ex.fetch_value(
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
            [row[c] for c in cols]))

    def insert_customer(self, ex: Executor, row: dict[str, Any]) -> int:
        return self._insert(ex, "party.customers", row)

    def insert_supplier(self, ex: Executor, row: dict[str, Any]) -> int:
        return self._insert(ex, "party.suppliers", row)

    def insert_employee(self, ex: Executor, row: dict[str, Any]) -> int:
        return self._insert(ex, "party.employees", row)

    def insert_project(self, ex: Executor, row: dict[str, Any]) -> int:
        return self._insert(ex, "acc.projects", row)

    @staticmethod
    def project_codes(ex: Executor) -> set[str]:
        return {r["c"] for r in ex.fetch_all("SELECT lower(code) AS c FROM acc.projects")}

    @staticmethod
    def cost_center_id(ex: Executor, code: str) -> int | None:
        value = ex.fetch_value("SELECT id FROM acc.cost_centers WHERE code = %s", [code])
        return int(value) if value is not None else None

    @staticmethod
    def treasury_by_name(ex: Executor, name: str) -> dict | None:
        return ex.fetch_one("SELECT id FROM cash.treasuries WHERE lower(btrim(name_ar)) = lower(%s)", [name])

    @staticmethod
    def account_id_by_code(ex: Executor, code: str) -> int | None:
        value = ex.fetch_value("SELECT id FROM acc.accounts WHERE code = %s", [code])
        return int(value) if value is not None else None

    @staticmethod
    def bank_by_name(ex: Executor, name: str) -> dict | None:
        return ex.fetch_one("SELECT id FROM cash.banks WHERE lower(btrim(name_ar)) = lower(%s)", [name])

    @staticmethod
    def set_bank_account_access_id(ex: Executor, bank_account_id: int, access_id: int) -> None:
        ex.execute("UPDATE cash.bank_accounts SET access_id = %s WHERE id = %s", [access_id, bank_account_id])

    @staticmethod
    def bank_account_gl(ex: Executor, bank_account_id: int) -> int:
        return int(ex.fetch_value("SELECT account_id FROM cash.bank_accounts WHERE id = %s", [bank_account_id]))

    @staticmethod
    def default_account(ex: Executor, key: str) -> int | None:
        value = ex.fetch_value("SELECT account_id FROM acc.default_accounts WHERE key = %s", [key])
        return int(value) if value is not None else None

    @staticmethod
    def is_bank_account_gl(ex: Executor, account_id: int | None) -> bool:
        return account_id is not None and bool(ex.fetch_value(
            "SELECT EXISTS (SELECT 1 FROM cash.bank_accounts WHERE account_id = %s AND is_active)", [account_id]))

    @staticmethod
    def set_default_account(ex: Executor, key: str, account_id: int) -> None:
        ex.execute("UPDATE acc.default_accounts SET account_id = %s WHERE key = %s", [account_id, key])
