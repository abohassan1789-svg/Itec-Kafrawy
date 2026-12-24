"""مين يشوف سعر التكلفة ومين يختاره في المستندات اللي سطورها بسعر تكلفة مختار (قرار ق3): البيع والمرتجعات والتحويلات."""

from __future__ import annotations

from typing import Any

from app.security.session import SESSION


class CostAccess:
    PERM: str
    SHOW_COST = "sales.sales_invoices.show_cost"      # «إظهار التكلفة والربح»: صلاحية واحدة لكل البرنامج

    @classmethod
    def can_show_cost(cls) -> bool:
        return SESSION.can(cls.SHOW_COST)

    @classmethod
    def can_pick_cost(cls) -> bool:
        """بيسجّل أو بيعدّل المستند ← قوايم أسعار التكلفة."""
        return SESSION.can_any([f"{cls.PERM}.create", f"{cls.PERM}.edit"])

    @classmethod
    def can_see_cost_price(cls) -> bool:
        """سعر التكلفة على السطر: اللي بيسجّل المستند بيشوفه · اللي بيعرض بس لازم «إظهار التكلفة والربح»."""
        return cls.can_show_cost() or cls.can_pick_cost()

    @classmethod
    def can_negative(cls) -> bool:
        return SESSION.can(f"{cls.PERM}.negative")

    def _hide_costs(self, rows: list[dict[str, Any]], *keys: str) -> list[dict[str, Any]]:
        """الصفوف من غير ``keys`` (سعر التكلفة وقيمتها) للي مالوش يشوفها."""
        return rows if self.can_see_cost_price() else [{k: v for k, v in row.items() if k not in keys} for row in rows]

    def _visible_calc(self, calc: dict[str, Any]) -> dict[str, Any]:
        """حسبة المستند من غير سعر التكلفة للي مالوش يشوفه."""
        if self.can_see_cost_price():
            return calc
        return {**calc, "lines": self._hide_costs(calc["lines"], "source", "unit_cost")}


__all__ = ["CostAccess"]
