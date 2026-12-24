"""مين يشوف سعر التكلفة ومين يختاره في المستندات اللي سطورها بسعر تكلفة مختار (قرار ق3): البيع والمرتجعات."""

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

    def _visible_calc(self, calc: dict[str, Any]) -> dict[str, Any]:
        """حسبة المستند من غير سعر التكلفة للي مالوش يشوفه."""
        if self.can_see_cost_price():
            return calc
        return {**calc, "lines": [{k: v for k, v in line.items() if k not in ("source", "unit_cost")}
                                  for line in calc["lines"]]}


__all__ = ["CostAccess"]
