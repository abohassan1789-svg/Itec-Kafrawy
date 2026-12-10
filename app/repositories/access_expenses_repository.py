"""SQL نقل المصروفات والعهد من الأكسس (``AccessExpensesImport``)."""

from __future__ import annotations

from app.database.db import Executor

_REF_TABLES = ("exp.expenses", "cash.custody_disbursements", "cash.custody_settlements")


class AccessExpensesRepository:
    @staticmethod
    def types_by_seq(ex: Executor) -> dict[int, int]:
        return {int(r["seq"]): int(r["id"]) for r in ex.fetch_all("SELECT id, seq FROM exp.expense_types")}

    @staticmethod
    def type_by_name(ex: Executor, name: str) -> int | None:
        value = ex.fetch_value("SELECT id FROM exp.expense_types WHERE lower(btrim(name_ar)) = lower(btrim(%s))",
                               [name])
        return int(value) if value is not None else None

    @staticmethod
    def account_id(ex: Executor, code: str) -> int:
        return int(ex.fetch_value("SELECT id FROM acc.accounts WHERE code = %s", [code]))

    @staticmethod
    def main_treasury(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT id FROM cash.treasuries WHERE is_active ORDER BY seq LIMIT 1"))

    @staticmethod
    def project_codes(ex: Executor) -> dict[str, int]:
        """رقم الأمر (كابيتال) ← الأمر — **من غير** الأرقام المتكررة في الأكسس (اللي اتعمل لها « (2)»)."""
        return {r["c"]: int(r["id"]) for r in ex.fetch_all(
            "SELECT upper(p.code) AS c, p.id FROM acc.projects p WHERE p.status = 'open' AND NOT EXISTS "
            "(SELECT 1 FROM acc.projects q WHERE lower(q.code) LIKE lower(p.code) || ' (%%')")}

    @staticmethod
    def employees(ex: Executor) -> dict[int, int]:
        return {int(r["access_id"]): int(r["id"]) for r in ex.fetch_all(
            "SELECT id, access_id FROM party.employees WHERE access_id IS NOT NULL")}

    @staticmethod
    def done_refs(ex: Executor) -> set[str]:
        return {r["access_ref"] for r in ex.fetch_all(
            " UNION ALL ".join(f"SELECT access_ref FROM {t} WHERE access_ref IS NOT NULL" for t in _REF_TABLES))}

    @staticmethod
    def set_ref(ex: Executor, table: str, doc_id: int, ref: str) -> None:
        assert table in _REF_TABLES
        ex.execute(f"UPDATE {table} SET access_ref = %s WHERE id = %s", [ref, doc_id])

    @staticmethod
    def types_needing_cost_center(ex: Executor) -> set[int]:
        """أنواع المصروفات اللي حسابها بيطلب مركز تكلفة (لازم أمر توريد)."""
        return {int(r["id"]) for r in ex.fetch_all(
            "SELECT t.id FROM exp.expense_types t JOIN acc.accounts a ON a.id = t.account_id "
            "WHERE a.requires_cost_center")}
