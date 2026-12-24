"""مين يشوف سعر التكلفة ومين يختاره في المستندات اللي سطورها بسعر تكلفة مختار (قرار ق3): البيع والمرتجعات والتحويلات."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg

from app.database.db import Executor
from app.security.session import SESSION
from app.services.errors import BusinessError
from app.services.stock_ledger_service import StockCostError, _db_message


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

    @contextmanager
    def _writing(self) -> Iterator[Executor]:
        """transaction الكتابة: رسالة القاعدة بنصها، ورفض دفتر المخزون من غير سعر التكلفة للي مالوش يشوفه."""
        try:
            with self.db.atomic() as tx:
                yield tx
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        except StockCostError as exc:
            if self.can_see_cost_price():
                raise
            raise BusinessError(exc.hidden) from None

    def _hide_costs(self, rows: list[dict[str, Any]], *keys: str) -> list[dict[str, Any]]:
        """الصفوف من غير ``keys`` (سعر التكلفة وقيمتها) للي مالوش يشوفها."""
        return rows if self.can_see_cost_price() else [{k: v for k, v in row.items() if k not in keys} for row in rows]

    def _visible_calc(self, calc: dict[str, Any]) -> dict[str, Any]:
        """حسبة المستند من غير سعر التكلفة للي مالوش يشوفه."""
        if self.can_see_cost_price():
            return calc
        return {**calc, "lines": self._hide_costs(calc["lines"], "source", "unit_cost")}


__all__ = ["CostAccess"]
