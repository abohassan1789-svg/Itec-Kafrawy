"""السنين المالية لأكتر من repository."""

from __future__ import annotations

from datetime import date

from app.database.db import Executor


def years_span(ex: Executor) -> tuple[date, date]:
    """أول يوم وآخر يوم في كل السنين المالية (النهارده لو مفيش سنين) — فترة «🔍 بحث»."""
    row = ex.fetch_one("SELECT coalesce(min(start_date), current_date) AS first, "
                       "coalesce(max(end_date), current_date) AS last FROM core.fiscal_years")
    return row["first"], row["last"]


__all__ = ["years_span"]
