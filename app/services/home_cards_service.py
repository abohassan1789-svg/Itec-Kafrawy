"""كروت الأرصدة في الواجهة الرئيسية: مستحقات الموردين · مستحقاتنا لدى العملاء · عهد الموظفين.

* كل كارت بصلاحية لوحده (قسم ``home`` في سجل الصلاحيات)، واللي مالوش صلاحيته مابيتحسبش أصلًا.
* الموردين والعملاء = كشف حساب «الكل» لحد النهارده (نفس بطاقتين «ملخص اليوم») · العهد من دفتر اليومية لكل موظف.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.custody_repository import CustodyRepository
from app.repositories.daily_summary_repository import PARTIES as STATEMENTS
from app.repositories.daily_summary_repository import DailySummaryRepository
from app.security.session import SESSION
from app.services import permission_registry as registry
from app.services.daily_summary_service import PARTIES, party_balances
from app.services.errors import PermissionDenied
from app.services.permission_service import PermissionService

ZERO = Decimal("0.00")
MODULE = "home"


@dataclass(frozen=True)
class HomeCard:
    party: str                     # supplier / customer / employee
    who: str                       # عنوان عمود الاسم
    sides: tuple[int, str, str]    # طبيعة الرصيد (مدين 1 / دائن -1)، واسم الاتجاه الطبيعي ثم العكسي


CARDS: dict[str, HomeCard] = {
    "suppliers_due": HomeCard("supplier", "المورد", PARTIES["supplier"]),
    "customers_due": HomeCard("customer", "العميل", PARTIES["customer"]),
    "employees_custody": HomeCard("employee", "الموظف", (1, "لديهم", "لهم")),
}


def card_title(key: str) -> str:
    return registry.find_target(MODULE, key).name_ar


class HomeCardsService:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    @staticmethod
    def perm(key: str) -> str:
        return registry.permission_code(MODULE, key, "view")

    @classmethod
    def allowed(cls) -> tuple[str, ...]:
        """الكروت المسموحة بترتيب العرض (من الصلاحيات المتحمّلة في الجلسة)."""
        return tuple(key for key in CARDS if SESSION.can(cls.perm(key)))

    @classmethod
    def check(cls) -> tuple[str, ...]:
        """زي ``allowed`` بعد ما يتأكد من القاعدة (صلاحية اتشالت والبرنامج مفتوح)."""
        try:
            PermissionService.require(*map(cls.perm, CARDS))
        except PermissionDenied:
            pass                                       # ممنوع من واحد أو أكتر: ``allowed`` بعدها بالصلاحيات الجديدة
        return cls.allowed()

    def cards(self, today: date | None = None) -> Iterator[dict[str, Any]]:
        """كارت كارت، كل المسموح من لقطة واحدة: ``key`` · ``day`` · ``total`` (الصافي) · ``sides`` · ``rows``."""
        today, allowed = today or date.today(), self.check()
        if not allowed:
            return
        with DailySummaryRepository(self.db).read_snapshot() as tx:
            for key in allowed:
                card = CARDS[key]
                if card.party == "employee":
                    found = CustodyRepository(self.db).balances(today, tx)
                else:
                    found = STATEMENTS[card.party](self.db).balances({}, today, today, ["posted"], tx)
                rows, sides = party_balances(card.party, found, *card.sides)
                yield dict(key=key, day=today, rows=rows, sides=sides, total=sum((r["balance"] for r in rows), ZERO))
