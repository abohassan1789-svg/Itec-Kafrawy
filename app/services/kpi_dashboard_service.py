"""كروت لوحة المؤشرات: كل رقم من تقريره، وبصلاحية تقريره، وبالفلاتر اللي ليها معنى عليه بس.

* الحركات بين التاريخين، والأرصدة والمخزون لحد تاريخ «إلى».
* الفلتر اللي مالوش علاقة بالكارت بيوقفه من غير رقم (``applies = False``) بدل ما يعرض رقم مضلل.
* مهندس المبيعات مكتوب على أمر التوريد ← بيجيب مستندات أوامره بس (``via_order``)، واللي من غير أمر مابيدخلش.
* ``cards`` بتطلّع الكروت واحد ورا التاني من لقطة واحدة، والأبطأ في الآخر، عشان الشاشة ماتستناش الكل.
* النصوص اللي بتظهر في الشاشة بالعربية الفصحى (طلب المستخدم 2026-12-23).
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.database.db import get_db
from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
from app.security.session import SESSION
from app.services import project_profitability_service as profitability
from app.services.customer_statement_service import CustomerStatementService
from app.services.errors import BusinessError, PermissionDenied
from app.services.expense_report_service import ExpenseReportService
from app.services.general_ledger_service import last_two_months
from app.services.payment_report_service import PaymentReportService
from app.services.permission_service import PermissionService
from app.services.purchase_report_service import PurchaseReportService
from app.services.receipt_report_service import ReceiptReportService
from app.services.sales_report_service import SalesReportService
from app.services.stock_valuation_service import StockValuationService
from app.services.supplier_statement_service import SupplierStatementService

ZERO = Decimal("0.00")
FILTERS = {"customer_id": "العميل", "supplier_id": "المورد", "engineer": "مهندس المبيعات", "project_id": "أمر التوريد"}
ORDER = frozenset({"engineer", "project_id"})


@dataclass(frozen=True)
class KpiFilters:
    date_from: date
    date_to: date
    customer_id: int | None = None
    supplier_id: int | None = None
    engineer: str | None = None                # ``None`` = الكل · فاضي = الأوامر اللي من غير مهندس
    project_id: int | None = None

    @property
    def active(self) -> tuple[str, ...]:
        return tuple(name for name in FILTERS if getattr(self, name) is not None)


@dataclass(frozen=True)
class Card:
    title: str
    service: type                              # تقرير الكارت (صلاحيته هي صلاحية الكارت)
    filters: frozenset[str]                    # الفلاتر اللي ليها معنى عليه


CUSTOMER, SUPPLIER = ORDER | {"customer_id"}, ORDER | {"supplier_id"}
# بترتيب الحساب: الأسرع الأول.
CARDS = {
    "sales": Card("إجمالي المبيعات", SalesReportService, CUSTOMER),
    "sales_returns": Card("مرتجعات المبيعات", SalesReportService, CUSTOMER),
    "purchases": Card("إجمالي المشتريات", PurchaseReportService, SUPPLIER),
    "purchase_returns": Card("مرتجعات المشتريات", PurchaseReportService, SUPPLIER),
    "receipts": Card("سندات القبض من العملاء", ReceiptReportService, CUSTOMER),
    "payments": Card("سندات الصرف للموردين", PaymentReportService, SUPPLIER),
    "expenses": Card("إجمالي المصروفات", ExpenseReportService, ORDER),
    "profits": Card("أرباح أوامر التوريد", profitability.ProjectProfitabilityService, CUSTOMER),
    "suppliers": Card("أرصدة الموردين", SupplierStatementService, SUPPLIER),
    "customers": Card("أرصدة العملاء", CustomerStatementService, CUSTOMER),
    "stock": Card("رصيد المخزون", StockValuationService, frozenset()),
}
TRADE = {"sales": ("sales", "sale", 1), "sales_returns": ("sales", "return", -1),
         "purchases": ("purchases", "purchase", 1), "purchase_returns": ("purchases", "return", -1)}


class KpiDashboardService:
    PERM = "dashboard.kpi_dashboard"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = KpiDashboardRepository(self.db)

    @staticmethod
    def allowed() -> tuple[str, ...]:
        """الكروت اللي المستخدم معاه صلاحية تقاريرها (المخزون بالتكلفة محتاج «إظهار التكلفة والربح» كمان)."""
        return tuple(key for key, card in CARDS.items() if SESSION.can(card.service.PERM + ".view")
                     and (key != "stock" or SESSION.can(StockValuationService.SHOW_COST)))

    # ---- اختيارات الفلاتر (وقت البحث بس) ---------------------------------------------
    @classmethod
    def require_access(cls) -> None:
        PermissionService.require(cls.PERM + ".view")

    @classmethod
    def filter_names(cls) -> tuple[str, ...]:
        """الفلاتر اللي ليها كارت واحد على الأقل من المسموح — غير كده أسماء الطرف مابتتعرضش أصلاً."""
        keys = cls.allowed()
        return tuple(name for name in FILTERS if any(name in CARDS[key].filters for key in keys))

    def options(self, name: str, row_id: int | None = None) -> list[dict[str, Any]]:
        """اختيارات فلتر (كلها أو واحد) بصلاحية الداشبورد، من غير صلاحية شاشة العميل أو المورد نفسها."""
        self.require_access()
        if name not in self.filter_names():
            raise PermissionDenied()
        return self.repository.options(name, row_id)

    @staticmethod
    def default_period(today: date | None = None) -> tuple[date, date]:
        return last_two_months(today)

    # ---- الكروت --------------------------------------------------------------------
    def cards(self, filters: KpiFilters) -> Iterator[dict[str, Any]]:
        """الكروت المسموحة واحد ورا التاني. كل كارت:

        ``value`` (شامل الضريبة للمستندات) · ``net`` (قبلها، وللأرباح = الإيراد) · ``count`` · ``applies`` ·
        ``blocked`` (الفلاتر اللي وقّفته) · ``note`` · ``via_order`` — و``units`` للمخزون و``margin`` للأرباح.
        """
        keys = self.allowed()
        if not keys:
            raise PermissionDenied()
        if filters.date_from > filters.date_to:
            raise BusinessError("يجب أن يسبق تاريخ البداية تاريخ النهاية أو يساويه.")
        return self._stream(filters, keys)

    def _stream(self, f: KpiFilters, keys: tuple[str, ...]) -> Iterator[dict[str, Any]]:
        with self.repository.read_snapshot() as tx:
            orders = self.repository.orders(tx, f.project_id, f.engineer)
            trades: dict[str, dict] = {}       # الفواتير ومرتجعاتها من استعلام واحد
            for key in keys:
                spec = CARDS[key]
                blocked = tuple(name for name in f.active if name not in spec.filters)
                card = dict(key=key, title=spec.title, applies=not blocked, blocked=blocked, value=None, net=None,
                            count=None, note="", via_order=not blocked and f.engineer is not None and key != "profits")
                if blocked:
                    names = " و".join(f"«{FILTERS[name]}»" for name in blocked)
                    card["note"] = f"لا ينطبق {names} على هذا المؤشر"
                else:
                    card.update(self._value(tx, key, f, orders, trades))
                yield card

    def _value(self, tx, key, f, orders, trades) -> dict[str, Any]:
        repository, start, end = self.repository, f.date_from, f.date_to
        if key in TRADE:
            side, bucket, sign = TRADE[key]
            if side not in trades:
                party = f.customer_id if side == "sales" else f.supplier_id
                trades[side] = repository.trade(tx, side, start, end, party, orders)
            row = trades[side].get(bucket, {})
            return dict(value=sign * row.get("total", ZERO) or ZERO, net=sign * row.get("net", ZERO) or ZERO,
                        count=row.get("docs", 0))
        if key in ("receipts", "payments"):
            party = f.customer_id if key == "receipts" else f.supplier_id
            rows = repository.vouchers(tx, key, start, end, party, orders)
            return dict(value=sum((r["amount"] for r in rows), ZERO), count=sum(r["docs"] for r in rows))
        if key == "expenses":
            rows = repository.expenses(tx, start, end, orders)
            return dict(value=sum((r["amount"] for r in rows), ZERO), net=sum((r["net"] for r in rows), ZERO),
                        count=sum(r["docs"] for r in rows))
        if key == "customers":
            return dict(value=repository.balance(tx, key, end, f.customer_id, orders))
        if key == "suppliers":                 # طبيعته دائن: موجب = مستحق للمورد
            return dict(value=-repository.balance(tx, key, end, f.supplier_id, orders) or ZERO)
        if key == "profits":
            lines = repository.profits(tx, start, end, f.customer_id, orders)
            for line in lines:
                line["bucket"] = profitability.bucket(line)
            totals = profitability.summarize(lines)
            return dict(value=totals["profit"], net=totals["revenue"], margin=totals["margin"],
                        count=len({line["project_id"] for line in lines}))
        result = StockValuationService.calculate(*repository.stock(tx, end))
        units: dict[int, dict] = {}            # الكميات لكل وحدة لوحدها: جمع القطعة على المتر مالوش معنى
        for row in result["rows"]:
            unit = units.setdefault(row["unit_id"], dict(unit=row["unit"], qty=Decimal(0)))
            unit["qty"] += row["qty"]
        return dict(value=result["value"], count=result["count"],
                    units=sorted(units.values(), key=lambda u: (-u["qty"], u["unit"])))
