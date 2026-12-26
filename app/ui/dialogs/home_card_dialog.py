"""تفاصيل كارت من كروت الواجهة الرئيسية: سطر لكل مورد أو عميل أو موظف.

* النافذة بمعظم الشاشة وبتتكبّر (طلب المستخدم 2026-12-26: «كبّرها في العرض والارتفاع»).
* نفس لقطة الكارت (مفيش استعلام تاني) ← الإجمالي هو رقم الكارت بالظبط. البحث وفلتر الاتجاه بيتجمعوا مع بعض.
* الدبل كليك يفتح كشف الحساب لحد يوم الكارت للي عنده صلاحيته، والنافذة بتفضل مفتوحة وراه.
"""
from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from app.security.session import SESSION
from app.services import permission_registry as registry
from app.services.general_ledger_service import last_two_months
from app.services.home_cards_service import CARDS, MODULE, HomeCardsService
from app.services.kpi_dashboard_service import KpiFilters
from app.ui.common import kpi_report, messages
from app.ui.common.home_cards import COLORS, amount
from app.ui.common.theme import TEXT_MUTED, toolbar_button_style
from app.ui.screens.daily_summary_screen import PagedTable, button, footer, label

PARTY_COLUMNS = [("state", "الحالة"), ("balance", "الرصيد")]
CUSTODY_COLUMNS = [("received", "المصروف"), ("paid", "تمت تسويته"), ("balance", "المتبقي")]
REPORTS = {"customer": ("customers", "customer_id", "rep.customer_statement.view"),
           "supplier": ("suppliers", "supplier_id", "rep.supplier_statement.view")}
ONE = {"لهم": "له", "عليهم": "عليه"}


class HomeCardDialog(QDialog):
    def __init__(self, service: HomeCardsService, data: dict[str, Any], opener: Callable[[str], QWidget | None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service, self.data, self.key = service, data, data["key"]
        self.opener = opener                                    # فتح شاشة بمفتاحها من نفس الواجهة الرئيسية
        self.card, self.side = CARDS[self.key], 0
        target = registry.find_target(MODULE, self.key)
        self.rows = [r | {"state": ONE.get(data["sides"][r["balance"] < 0]["title"], "")} for r in data["rows"]]
        self.setLayoutDirection(Qt.RightToLeft)
        self.setWindowTitle(f"تفاصيل {target.name_ar}")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        space = (parent.screen() if parent is not None else self.screen()).availableGeometry()
        self.resize(int(space.width() * 0.9), int(space.height() * 0.88))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(label(f"{target.icon}  تفاصيل {target.name_ar} حتى {data['day']:%d/%m/%Y}", COLORS[self.key], 20))
        head.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("بحث بالاسم أو الكود")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(280)
        self.search.textChanged.connect(self._filter)
        head.addWidget(self.search)
        self.chips = {}
        for side, title in ((0, "الكل"), *((s["side"], s["title"]) for s in data["sides"])):
            chip = self.chips[side] = button(title, lambda _c=False, s=side: self._choose(s))
            chip.setCheckable(True)
            chip.setAutoDefault(False)
            chip.setEnabled(not side or any(s["count"] for s in data["sides"] if s["side"] == side))
            head.addWidget(chip)
        layout.addLayout(head)

        columns = [("code", "الكود"), ("holder", self.card.who),
                   *(CUSTODY_COLUMNS if self.card.party == "employee" else PARTY_COLUMNS)]
        self.listing = PagedTable(columns, self.rows, self.open_row, self._allowed, self.card.who.removeprefix("ال"),
                                  link="holder", double=True, roomy=True)
        layout.addWidget(self.listing, 1)
        self.empty = label("لا توجد نتائج مطابقة." if self.rows else "لا توجد أرصدة للعرض.", TEXT_MUTED, 17)
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty, 1)
        layout.addWidget(label("انقر السطر نقرًا مزدوجًا لفتح كشف الحساب.", TEXT_MUTED, 14, False))
        self.total = footer()
        layout.addWidget(self.total)
        close = button("إغلاق", self.accept, toolbar_button_style("exit"))
        close.setAutoDefault(False)
        layout.addWidget(close, 0, Qt.AlignLeft)
        self._filter()
        self.search.setFocus()

    def _allowed(self) -> bool:
        """الصلاحية اتشالت والنافذة مفتوحة ← بتتقفل."""
        if self.key in self.service.allowed():
            return True
        self.reject()
        return False

    def _choose(self, side: int) -> None:
        self.side = side
        self._filter()

    def _filter(self, *_args: Any) -> None:
        for side, chip in self.chips.items():
            chip.setChecked(side == self.side)
        words = self.search.text().casefold().split()
        rows = [r for r in self.rows if (not self.side or r["balance"] * self.side > 0)
                and all(w in f"{r['code']} {r['holder']}".casefold() for w in words)]
        self.listing.records = rows
        self.listing.show_page(0)
        self.listing.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        total = sum((r["balance"] for r in rows), Decimal("0.00"))
        self.total.setText(f"العدد   {len(rows):,}      |      الإجمالي   {amount(total)} ج.م")

    def open_row(self, row: dict[str, Any]) -> None:
        day = self.data["day"]
        start = last_two_months(day)[0]
        try:
            if self.card.party == "employee":
                if self._can_open("acc.account_statement.view"):
                    screen = self.opener("account_statement")
                    if screen is not None:
                        screen.show_target("employee", row["id"], start, day)
                return
            report, field, perm = REPORTS[self.card.party]
            if self._can_open(perm):
                kpi_report.open_report(report, KpiFilters(start, day, **{field: row["id"]}), self.opener)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر فتح كشف الحساب", exc)

    def _can_open(self, perm: str) -> bool:
        if SESSION.can(perm):
            return True
        messages.warn(self, "كشف الحساب", "ليس لديك صلاحية لفتح كشف الحساب.")
        return False
