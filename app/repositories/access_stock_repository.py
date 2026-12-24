"""SQL نقل تسويات الجرد من الأكسس (``AccessStockImport``)."""

from __future__ import annotations

from app.database.db import Executor


class AccessStockRepository:
    @staticmethod
    def items(ex: Executor) -> dict[int, int]:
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
    def main_warehouse(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT id FROM inv.warehouses WHERE is_default"))

    @staticmethod
    def done_refs(ex: Executor) -> set[str]:
        return {r["access_ref"] for r in ex.fetch_all(
            "SELECT access_ref FROM inv.stock_counts WHERE access_ref IS NOT NULL")}

    @staticmethod
    def set_ref(ex: Executor, count_id: int, ref: str) -> None:
        ex.execute("UPDATE inv.stock_counts SET access_ref = %s WHERE id = %s", [ref, count_id])

    @staticmethod
    def last_purchase_costs(ex: Executor) -> dict[int, str]:
        """آخر سعر شراء لكل صنف (لتسوية صنف مالوش تكلفة في الأكسس)."""
        return {int(r["item_id"]): str(r["cost"]) for r in ex.fetch_all(
            "SELECT DISTINCT ON (l.item_id) l.item_id, l.unit_cost AS cost FROM purch.purchase_invoice_lines l "
            "JOIN purch.purchase_invoices h ON h.id = l.invoice_id WHERE h.status = 'posted' AND l.unit_cost > 0 "
            "ORDER BY l.item_id, h.invoice_date DESC, h.id DESC")}

    @staticmethod
    def purchase_prices(ex: Executor) -> list[dict]:
        """سعر كل سطر شراء مرحّل (للوحدة الأساسية) وتكلفته بعد الخصم."""
        return ex.fetch_all(
            "SELECT DISTINCT l.item_id, h.stock_kind, round(l.unit_price / l.factor, 6) AS price, l.unit_cost "
            "FROM purch.purchase_invoice_lines l JOIN purch.purchase_invoices h ON h.id = l.invoice_id "
            "WHERE h.status = 'posted'")

    @staticmethod
    def layers_without_counts(ex: Executor) -> list[dict]:
        """رصيد كل سعر تكلفة في المخازن الحقيقية من غير تسويات الجرد."""
        return ex.fetch_all(
            "SELECT item_id, stock_kind, layer_cost AS cost, sum(qty) AS qty FROM inv.stock_movements "
            "WHERE layer_cost IS NOT NULL AND source_type <> 'stock_adjustment' GROUP BY 1, 2, 3")

    @staticmethod
    def virtual_warehouse(ex: Executor) -> int:
        return int(ex.fetch_value("SELECT id FROM inv.warehouses WHERE is_virtual AND is_active ORDER BY seq LIMIT 1"))

    @staticmethod
    def purchase_lines(ex: Executor, access_ids: list[int]) -> list[dict]:
        """سطور فواتير الشراء اللي اتنقلت من الأكسس (بالرقم) بتكلفتها — للتحويل للوهمي."""
        if not access_ids:
            return []
        return ex.fetch_all(
            "SELECT h.access_id, h.stock_kind, h.invoice_date, l.item_id, l.unit_cost, sum(l.qty * l.factor) AS qty "
            "FROM purch.purchase_invoices h JOIN purch.purchase_invoice_lines l ON l.invoice_id = h.id "
            "JOIN inv.items i ON i.id = l.item_id WHERE h.status = 'posted' AND h.access_id = ANY(%s) "
            "AND NOT i.is_service GROUP BY 1, 2, 3, 4, 5 ORDER BY 3, 1, 2, 4, 5", [access_ids])

    @staticmethod
    def done_transfers(ex: Executor) -> set[str]:
        return {r["access_ref"] for r in ex.fetch_all(
            "SELECT access_ref FROM inv.stock_transfers WHERE access_ref IS NOT NULL")}

    @staticmethod
    def set_transfer_ref(ex: Executor, transfer_id: int, ref: str) -> None:
        ex.execute("UPDATE inv.stock_transfers SET access_ref = %s WHERE id = %s", [ref, transfer_id])
