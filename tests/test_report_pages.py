"""تقسيم صفحات التقارير بالعرض وقت الرسم (الموديول المشترك)."""
import pytest

from app.printing import landscape as pages


@pytest.mark.parametrize("carry", [19, 0])   # ميزان المراجعة بـ«يُرحّل» · تقرير المخزن من غيره
@pytest.mark.parametrize("heights", [[], [19] * 3, [19] * 60, [19, 80, 19] * 15, [31] * 21, [400], [19] * 19])
def test_pages_fit_carry_and_tail(heights, carry):
    first, later = pages.TABLE_TOP + pages.CARDS_HEIGHT + 34, pages.TABLE_TOP + 34 + carry
    split = dict(first=first, later=later, reserve=carry, tail=22 + pages.CLOSING_HEIGHT)
    asked = []

    def height(i):
        asked.append(i)
        return heights[i]

    lazy = pages.paginate(height, len(heights), **split)
    if len(heights) > 40:
        next(lazy)
        assert max(asked) < 30   # أول صفحة مابتقيسش صفوف التقرير كله
    result = [*pages.paginate(heights.__getitem__, len(heights), **split)]
    assert [last for *_, last in result] == [False] * (len(result) - 1) + [True]
    assert result[0][0] == 0 and result[-1][1] == len(heights)
    assert all(a[1] == b[0] for a, b in zip(result, result[1:]))
    for n, (start, end, _) in enumerate(result):
        used = (first if not n else later) + sum(heights[start:end])
        last = n == len(result) - 1
        if end - start > 1 or (last and start == end):
            assert used + (split['tail'] if last else split['reserve']) <= pages.BOTTOM
