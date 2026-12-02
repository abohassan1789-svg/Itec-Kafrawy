"""أدوات مشتركة للاختبارات."""

from __future__ import annotations


def raw_close_year(db, year_code: str | None = None) -> None:
    """يقفل السنة (أو كل السنين) من غير قيد إقفال — **للاختبارات بس** (اختبارات «السنة المقفولة بتمنع الترحيل»).

    من 0058 مفيش سنة تتقفل من غير «إقفال السنة» (القيد + الترتيب + السنة خلصت + الجديدة موجودة)، والإعداد
    ``core.fiscal_year_raw_lock`` (SET LOCAL جوه نفس الـ transaction) بيعدّي الشروط دي بس — المسودات وفروق التكلفة
    لسه بتمنع زي ما هي.
    """
    with db.atomic() as tx:
        tx.execute("SELECT set_config('core.fiscal_year_raw_lock', 'on', true)")
        tx.execute("UPDATE core.fiscal_years SET status = 'closed', closed_at = now()"
                   + (" WHERE year_code = %s" if year_code else ""), [year_code] if year_code else None)
