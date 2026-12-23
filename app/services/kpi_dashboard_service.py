"""كروت لوحة المؤشرات وتفاصيلها: كل رقم من تقريره، وبصلاحية تقريره، وبالفلاتر اللي ليها معنى عليه بس.

* الحركات بين التاريخين، والأرصدة والمخزون لحد تاريخ «إلى».
* الفلتر اللي مالوش علاقة بالكارت بيوقفه من غير رقم (``applies = False``) بدل ما يعرض رقم مضلل.
* مهندس المبيعات مكتوب على أمر التوريد ← بيجيب مستندات أوامره بس (``via_order``)، واللي من غير أمر مابيدخلش.
* ``cards`` بتطلّع الكروت واحد ورا التاني من لقطة واحدة، والأبطأ في الآخر، عشان الشاشة ماتستناش الكل.
* ``detail`` = إجمالي الكارت بنفس حسابه وسطوره كلها من لقطة واحدة، و``detail_page`` = صفحة منها: المستندات بأرقامها
  (الصفحة بتتجاب من القاعدة لوحدها)، والأرصدة والأرباح والمخزون سطورها كلها معانا من الأول.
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
from app.services.cash_statement_service import PAGE_SIZE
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
VOUCHERS = ("receipts", "payments", "expenses")
BALANCES = {"customers": 1, "suppliers": -1}   # طبيعة الرصيد: المورد دائن ← موجب = مستحق له

_SALES = {"supplier_id": "مستندات البيع تخص العملاء، ولا يُسجَّل عليها مورد."}
_PURCHASES = {"customer_id": "مستندات الشراء تخص الموردين، ولا يُسجَّل عليها عميل."}
WHY_BLOCKED = {                                # ليه الفلتر مالوش علاقة بالكارت
    "sales": _SALES, "sales_returns": _SALES, "purchases": _PURCHASES, "purchase_returns": _PURCHASES,
    "receipts": {"supplier_id": "سندات القبض هنا من العملاء فقط."},
    "payments": {"customer_id": "سندات الصرف هنا للموردين فقط."},
    "customers": {"supplier_id": "هذه أرصدة العملاء، ولا تُقسَّم على الموردين."},
    "suppliers": {"customer_id": "هذه أرصدة الموردين، ولا تُقسَّم على العملاء."},
    "expenses": {"customer_id": "لا يُسجَّل على المصروف عميل.", "supplier_id": "لا يُسجَّل على المصروف مورد."},
    "profits": {"supplier_id": "يُحسب الربح لأمر التوريد كاملًا، ولا يُقسَّم على الموردين."},
    "stock": {"customer_id": "المخزون غير محجوز لعميل بعينه.",
              "supplier_id": "يُقيَّم المخزون بمتوسط التكلفة، ولا يُقسَّم على الموردين.",
              "engineer": "لا يُسجَّل على المخزون مهندس مبيعات.",
              "project_id": "رصيد المخزون غير مقسَّم على أوامر التوريد."},
}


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

    # ---- الكارت وفلاتره ---------------------------------------------------------------
    @staticmethod
    def blocked(key: str, f: KpiFilters) -> tuple[str, ...]:
        """الفلاتر المختارة اللي مالهاش علاقة بالكارت (بتوقّفه من غير رقم)."""
        return tuple(name for name in f.active if name not in CARDS[key].filters)

    @staticmethod
    def report_gaps(key: str, f: KpiFilters) -> tuple[str, ...]:
        """الفلاتر المختارة اللي تقرير الكارت مالوش خانة ليها ← فتحه كان هيعرض رقم تاني.

        الربحية فيها المهندس ومافيهاش أمر توريد (بحث بالكلام بس، وبيجيب الأوامر المتشابهة)، والباقي بالعكس."""
        missing = "project_id" if key == "profits" else "engineer"
        return tuple(name for name in f.active if name == missing)

    @staticmethod
    def report_target(key: str) -> str:
        return CARDS[key].service.PERM.partition(".")[2]

    @staticmethod
    def _check_dates(f: KpiFilters) -> None:
        if f.date_from > f.date_to:
            raise BusinessError("يجب أن يسبق تاريخ البداية تاريخ النهاية أو يساويه.")

    # ---- الكروت --------------------------------------------------------------------
    def cards(self, filters: KpiFilters) -> Iterator[dict[str, Any]]:
        """الكروت المسموحة واحد ورا التاني. كل كارت:

        ``value`` (شامل الضريبة للمستندات) · ``net`` (قبلها، وللأرباح = الإيراد) · ``count`` · ``applies`` ·
        ``blocked`` (الفلاتر اللي وقّفته) · ``note`` · ``via_order`` — و``units`` للمخزون و``margin`` للأرباح.
        """
        keys = self.allowed()
        if not keys:
            raise PermissionDenied()
        self._check_dates(filters)
        return self._stream(filters, keys)

    def _stream(self, f: KpiFilters, keys: tuple[str, ...]) -> Iterator[dict[str, Any]]:
        with self.repository.read_snapshot() as tx:
            orders = self.repository.orders(tx, f.project_id, f.engineer)
            trades: dict[str, dict] = {}       # الفواتير ومرتجعاتها من استعلام واحد
            for key in keys:
                spec = CARDS[key]
                blocked = self.blocked(key, f)
                card = dict(key=key, title=spec.title, applies=not blocked, blocked=blocked, value=None, net=None,
                            count=None, note="", via_order=not blocked and f.engineer is not None and key != "profits")
                if blocked:
                    names = " و".join(f"«{FILTERS[name]}»" for name in blocked)
                    card["note"] = f"لا ينطبق {names} على هذا المؤشر"
                else:
                    card.update(self._value(tx, key, f, orders, trades))
                yield card

    def _value(self, tx, key, f, orders, trades=None) -> dict[str, Any]:
        """``trades``: الفواتير ومرتجعاتها لكارتين ورا بعض — ومن غيرها نوع الكارت بس."""
        repository, start, end = self.repository, f.date_from, f.date_to
        if key in TRADE:
            side, bucket, sign = TRADE[key]
            only, trades = (bucket, {}) if trades is None else (None, trades)
            if side not in trades:
                trades[side] = repository.trade(tx, side, start, end, self._party(key, f), orders, only)
            row = trades[side].get(bucket, {})
            total, net, vat = (sign * row.get(name, ZERO) or ZERO for name in ("total", "net", "vat"))
            return dict(value=total, net=net, vat=vat, count=row.get("docs", 0))
        if key in VOUCHERS:
            rows = repository.vouchers(tx, key, start, end, self._party(key, f), orders)
            out = dict(value=sum((r["amount"] for r in rows), ZERO), count=sum(r["docs"] for r in rows))
            if key == "expenses":
                out.update({name: sum((r[name] for r in rows), ZERO) for name in ("net", "vat")})
            return out
        if key in BALANCES:
            return dict(value=BALANCES[key] * repository.balance(tx, key, end, self._party(key, f), orders) or ZERO)
        if key == "profits":
            lines = self._profit_lines(tx, f, orders)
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

    @staticmethod
    def _party(key: str, f: KpiFilters) -> int | None:
        return f.customer_id if "customer_id" in CARDS[key].filters else f.supplier_id

    def _profit_lines(self, tx, f, orders) -> list[dict]:
        lines = self.repository.profits(tx, f.date_from, f.date_to, f.customer_id, orders)
        for line in lines:
            line["bucket"] = profitability.bucket(line)
        return lines

    # ---- تفاصيل الكارت ----------------------------------------------------------------
    def _require_card(self, key: str) -> None:
        self.require_access()
        if key not in self.allowed():
            raise PermissionDenied()

    def detail(self, key: str, f: KpiFilters) -> dict[str, Any]:
        """``value`` = رقم الكارت · ``totals`` = إجمالي كل عمود على كل الصفحات · ``count`` = عدد السطور ·
        ``first`` = أول صفحة · ``rows`` = كل السطور، أو ``None`` للمستندات و``ids`` أرقامها كلها."""
        self._require_card(key)
        self._check_dates(f)
        if self.blocked(key, f):
            raise BusinessError("لا ينطبق أحد الفلاتر المختارة على هذا المؤشر.")
        with self.repository.read_snapshot() as tx:
            orders = self.repository.orders(tx, f.project_id, f.engineer)
            out = dict(key=key, rows=None, ids=None)
            if key in TRADE or key in VOUCHERS:
                card = self._value(tx, key, f, orders)
                out.update(value=card["value"], ids=self._document_ids(tx, key, f, orders), totals=dict(
                    net=card.get("net"), vat=card.get("vat"), total=card["value"]))
                out["count"] = len(out["ids"])
                out["first"] = self._documents(tx, key, out["ids"][:PAGE_SIZE])
                return out
            rows, totals, value = (self._balance_rows if key in BALANCES else self._profit_rows if key == "profits"
                                   else self._stock_rows)(tx, key, f, orders)
        out.update(rows=rows, totals=totals, value=value, count=len(rows), first=rows[:PAGE_SIZE])
        return out

    def detail_page(self, detail: dict[str, Any], page: int) -> list[dict[str, Any]]:
        """صفحة من تفاصيل اتفتحت قبل كده (من 1)."""
        key, start = detail["key"], (page - 1) * PAGE_SIZE
        self._require_card(key)
        if detail["rows"] is not None:
            return detail["rows"][start:start + PAGE_SIZE]
        return self._documents(self.repository.db, key, detail["ids"][start:start + PAGE_SIZE])

    def _document_ids(self, tx, key, f, orders) -> list:
        args = f.date_from, f.date_to, self._party(key, f), orders
        if key in TRADE:
            return self.repository.trade_documents(tx, *TRADE[key][:2], *args)
        return self.repository.voucher_ids(tx, key, *args)

    def _documents(self, ex, key, ids) -> list[dict[str, Any]]:
        if key in TRADE:
            side, _bucket, sign = TRADE[key]
            rows = self.repository.trade_rows(ex, side, ids)
            out = [dict(date=r["doc_date"], doc=r["doc_no"], party=r["party"], order=r["project_code"],
                        order_name=r["project_name"], **{k: sign * r[k] or ZERO for k in ("net", "vat", "total")})
                   for r in rows]
        else:
            rows = self.repository.voucher_rows(ex, key, ids)
            if key == "expenses":
                out = [dict(date=r["expense_date"], doc=r["expense_no"], party=r["type_name"], order=r["projects"],
                            net=r["net_bs"], vat=r["vat_bs"], total=r["amount_bs"]) for r in rows]
            else:
                name = "customer_name" if key == "receipts" else "supplier_name"
                out = [dict(date=r["voucher_date"], doc=r["voucher_no"], party=r[name], place=r["source_name"],
                            order=r["project_code"], order_name=r["project_name"], total=r["amount_bs"]) for r in rows]
        if len(rows) != len(ids) or any(r["status"] != "posted" for r in rows):
            raise BusinessError("تغيّرت بعض المستندات من جهاز آخر بعد فتح التفاصيل. اضغط «تحديث» لعرض الأرقام الحالية.")
        return out

    def _balance_rows(self, tx, key, f, orders):
        sign = BALANCES[key]
        rows = []
        for r in self.repository.balances(tx, key, f.date_from, f.date_to, self._party(key, f), orders):
            opening = sign * r["opening"] or ZERO
            rows.append(dict(party=f"{r['code']} — {r['name']}", opening=opening, debit=r["debit"], credit=r["credit"],
                             balance=opening + sign * (r["debit"] - r["credit"])))
        rows.sort(key=lambda r: -r["balance"])                      # المتساويين بترتيب الكود
        totals = {k: sum((r[k] for r in rows), ZERO) for k in ("opening", "debit", "credit", "balance")}
        return rows, totals, totals["balance"]

    def _profit_rows(self, tx, _key, f, orders):
        lines = self._profit_lines(tx, f, orders)
        groups: dict[int, list[dict]] = {}
        for line in lines:
            groups.setdefault(line["project_id"], []).append(line)
        engineers = self.repository.order_engineers(tx, groups)
        rows = []
        for order_id, own in groups.items():
            p = own[0]
            rows.append(dict(order=f"{p['code']} — {p['name']}", engineer=engineers.get(order_id),
                             party=p["customer"] if p["customer_id"] is not None else None, **self._profit_amounts(own)))
        rows.sort(key=lambda r: r["order"])
        rows.sort(key=lambda r: -r["profit"])
        totals = self._profit_amounts(lines)
        return rows, totals, totals["profit"]

    @staticmethod
    def _profit_amounts(lines) -> dict[str, Any]:
        sums = profitability.summarize(lines)
        return {k: sums[k] for k in ("revenue", "cost", "profit", "margin")}

    def _stock_rows(self, tx, _key, f, _orders):
        result = StockValuationService.calculate(*self.repository.stock(tx, f.date_to))
        rows = [{k: r[k] for k in ("item", "warehouse", "kind", "unit", "qty", "cost", "value")} for r in result["rows"]]
        return rows, dict(value=result["value"]), result["value"]
