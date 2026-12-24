"""مطابقة تكلفة سطر الأكسس (``price5`` / ``PriceCost``) بأسعار التكلفة في البرنامج — من غير قاعدة (المرحلة 6 من البيع
بسعر التكلفة المختار).

الأكسس بيكتب على سطر البيع **سعر الشراء زي ما هو**، والبرنامج بيدخّل البضاعة بتكلفتها **بعد الخصم ومقرّبة** (قيمة السطر
÷ كميته). فسعر الأكسس بيتحوّل للتكلفة اللي البضاعة دخلت بيها، وإلا البيع يطلع من طبقة مالهاش رصيد:

* ``exact``    نفس تكلفة الشراء.
* ``cent``     الفرق أقل من قرش ← أقرب تكلفة.
* ``discount`` سطر الشراء كان عليه خصم ← التكلفة بعد الخصم.
* ``other``    للصنف أسعار شراء تانية ومفيش قريب ← السعر يفضل زي ما هو (وبيتكتب في الكشف).
* ``none``     الصنف مااتشراش خالص ← زي ما هو (وبيتكتب في الكشف).

نوع البضاعة (فاتورة / بيان) بتاع السطر أولى، وبعده النوع التاني. ولو نفس السعر دخل بكذا تكلفة (شراء بخصم وشراء من غيره)
بياخد اللي رصيدها مكفي.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

CENT = Decimal("0.01")
ZERO = Decimal(0)
UNMATCHED = ("other", "none")
HOW = {"exact": "نفس تكلفة الشراء", "cent": "الفرق أقل من قرش", "discount": "بعد خصم الشراء",
       "other": "للصنف أسعار تانية", "none": "الصنف مااتشراش"}


class CostMatcher:
    def __init__(self) -> None:
        self._sources: dict[int, dict[str, set[tuple[Decimal, Decimal]]]] = defaultdict(lambda: defaultdict(set))
        self._balance: dict[tuple[int, str, Decimal], Decimal] = defaultdict(Decimal)

    def add_price(self, item: int, kind: str, price: Decimal, cost: Decimal) -> None:
        """سطر شراء: السعر في الأكسس ← تكلفته في البرنامج."""
        self._sources[item][kind].add((price, cost))

    def move(self, item: int, kind: str, cost: Decimal, qty: Decimal | int) -> None:
        self._balance[(item, kind, cost)] += qty

    def match(self, item: int, kind: str, price: Decimal, qty: Decimal | int) -> tuple[Decimal, str]:
        """(التكلفة في البرنامج، الطريقة). ``qty`` = الكمية الخارجة (لاختيار اللي رصيدها مكفي)."""
        kinds = self._sources.get(item)
        if not kinds:
            return price, "none"
        for sources in [kinds[k] for k in sorted(kinds, key=lambda k: k != kind)]:
            same = {c for p, c in sources if price in (p, c)}
            if not same:
                near = [(min(abs(p - price), abs(c - price)), c) for p, c in sources]
                best = min(near)[0]
                same = {c for gap, c in near if gap == best and gap < CENT}
            if same:
                cost = max(same, key=lambda c: self._rank(item, kind, c, price, qty))
                return cost, self.how(price, cost)
        return price, "other"

    @staticmethod
    def how(price: Decimal, cost: Decimal) -> str:
        return "exact" if cost == price else "cent" if abs(cost - price) < CENT else "discount"

    def _rank(self, item: int, kind: str, cost: Decimal, price: Decimal, qty: Decimal | int) -> tuple:
        left = self._balance.get((item, kind, cost), ZERO)
        enough = left >= qty
        return enough, enough and cost == price, left, -cost
