"""الصفحات في التقارير الكبيرة: الترتيب بيبدأ بالتاريخ وعدد سطور كل يوم معروف ← نعرف الصفحة واقعة في أنهي أيام."""

from __future__ import annotations

from datetime import date


def page_days(days: dict[date, int], limit: int, offset: int) -> tuple[list[date], int]:
    """الأيام اللي الصفحة واقعة فيها + كام سطر نعدّيهم من أولها."""
    wanted: list[date] = []
    before = skip = 0
    for day in sorted(days):
        if before >= offset + limit:
            break
        if before + days[day] > offset:
            if not wanted:
                skip = offset - before
            wanted.append(day)
        before += days[day]
    return wanted, skip
