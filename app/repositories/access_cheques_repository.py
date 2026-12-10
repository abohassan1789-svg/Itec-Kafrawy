"""SQL نقل الشيكات غير المدفوعة من الأكسس (``AccessChequesImport``)."""

from __future__ import annotations

from app.database.db import Executor


class AccessChequesRepository:
    @staticmethod
    def parties(ex: Executor, table: str) -> dict[int, int]:
        assert table in ("party.customers", "party.suppliers")
        return {int(r["access_id"]): int(r["id"]) for r in ex.fetch_all(
            f"SELECT id, access_id FROM {table} WHERE access_id IS NOT NULL")}

    @staticmethod
    def bank_accounts(ex: Executor) -> dict[int, dict]:
        """رقم البنك في الأكسس ← (الحساب البنكي، البنك)."""
        return {int(r["access_id"]): r for r in ex.fetch_all(
            "SELECT id, bank_id, access_id FROM cash.bank_accounts WHERE access_id IS NOT NULL")}

    @staticmethod
    def done_refs(ex: Executor) -> set[str]:
        return {r["access_ref"] for r in ex.fetch_all(
            "SELECT access_ref FROM cash.cheques WHERE access_ref IS NOT NULL")}

    @staticmethod
    def set_ref(ex: Executor, cheque_id: int, ref: str) -> None:
        ex.execute("UPDATE cash.cheques SET access_ref = %s WHERE id = %s", [ref, cheque_id])
