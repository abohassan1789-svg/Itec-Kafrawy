"""كروت لوحة المؤشرات وتفاصيلها: كل رقم من تقريره، وبصلاحية تقريره، وبالفلاتر اللي ليها معنى عليه بس.

* الحركات بين التاريخين، والأرصدة والمخزون لحد تاريخ «إلى».
* الفلتر اللي مالوش علاقة بالكارت بيوقفه من غير رقم (``applies = False``) بدل ما يعرض رقم مضلل.
* مهندس المبيعات على أمر التوريد (``engineer_id``) ← بيجيب مستندات أوامره بس (``via_order``)، واللي من غير أمر مابيدخلش.
* ``cards`` بتطلّع الكروت واحد ورا التاني من لقطة واحدة، والأبطأ في الآخر، عشان الشاشة ماتستناش الكل.
* ``detail`` = إجمالي الكارت بنفس حسابه وسطوره كلها من لقطة واحدة، و``detail_page`` = صفحة منها: المستندات بأرقامها
  (الصفحة بتتجاب من القاعدة لوحدها)، والأرصدة والأرباح والمخزون سطورها كلها معانا من الأول.
* ``overview`` = الكروت وبعدها رسم الشاشة الشهري (``CHART``) من نفس اللقطة، و``monthly`` = رسم كارت واحد. تقسيم الإيراد
  (``parts``) وأكبر الأرصدة (``top``) بيطلعوا مع كروتهم نفسها، وشهور الفترة من الكارت ← مفيش رقم بيتحسب مرتين.
* كل شاشة في اللوحة ليها service بصلاحيتها ورسمها: ``KpiDashboardService`` و``KpiMapService`` و``KpiOrdersService``.
* النصوص اللي بتظهر في الشاشة بالعربية الفصحى (طلب المستخدم 2026-12-23).
"""
from __future__ import annotations

from calendar import monthrange
from collections.abc import Iterator
from dataclasses import dataclass, replace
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


def chart_months(day: date, start: date | None = None) -> tuple[date, ...]:
    """أول يوم في كل شهر من شهور الرسم، الأقدم الأول: من شهر ``start`` لشهر ``day``، و12 شهر على الأقل."""
    last = day.year * 12 + day.month - 1
    first = last - CHART_MONTHS + 1
    if start is not None:
        first = min(first, start.year * 12 + start.month - 1)
    return tuple(date(n // 12, n % 12 + 1, 1) for n in range(first, last + 1))


def month_end(month: date) -> date:
    return month.replace(day=monthrange(month.year, month.month)[1])


@dataclass(frozen=True)
class KpiFilters:
    date_from: date
    date_to: date
    customer_id: int | None = None
    supplier_id: int | None = None
    engineer: int | None = None                # ``None`` = الكل · ``NO_ENGINEER`` = الأوامر اللي من غير مهندس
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
TRADE_CHART = ("sales", "purchases")
VOUCHERS = ("receipts", "payments", "expenses")
MONTHLY = frozenset({*TRADE, *VOUCHERS, "customers", "suppliers", "profits"})   # المخزون لـ 12 شهر: 20 ث على قاعدة الاختبار
CHART_MONTHS, TOP = 12, 5
LONGEST = 36                                   # شهور أكتر من كده في الرسم ← عمود لكل سنة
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
              "supplier_id": "يُقيَّم المخزون بأسعار التكلفة، ولا يُقسَّم على الموردين.",
              "engineer": "لا يُسجَّل على المخزون مهندس مبيعات.",
              "project_id": "رصيد المخزون غير مقسَّم على أوامر التوريد."},
}


class KpiDashboardService:
    PERM = "dashboard.kpi_dashboard"
    CHART = ("trade", TRADE_CHART)             # رسم آخر ``overview``: مفتاحه وكروته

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
        ``blocked`` (الفلاتر اللي وقّفته) · ``note`` · ``via_order`` — و``units`` للمخزون و``margin`` و``parts`` للأرباح
        و``top`` للأرصدة و``months`` للفواتير.
        """
        return self._open(filters, charts=False)

    def overview(self, filters: KpiFilters) -> Iterator[dict[str, Any]]:
        """``cards`` بصلاحية الشاشة، وبعد آخر كارت رسم ``CHART`` (شكله في ``_chart``) من الكروت المسموحة فيه."""
        self.require_access()
        return self._open(filters, charts=True)

    def _open(self, filters: KpiFilters, charts: bool) -> Iterator[dict[str, Any]]:
        keys = self.allowed()
        if not keys:
            raise PermissionDenied()
        self._check_dates(filters)
        return self._stream(filters, keys, charts)

    def _stream(self, f: KpiFilters, keys: tuple[str, ...], charts: bool) -> Iterator[dict[str, Any]]:
        with self.repository.read_snapshot() as tx:
            orders = self.repository.orders(tx, f.project_id, f.engineer)
            trades: dict[str, dict] = {}       # الفواتير ومرتجعاتها من استعلام واحد
            known: dict[str, dict] = {}        # شهور الفترة من كارتها ← الرسم بيجيب الباقي بس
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
                    known[key] = card.get("months")
                yield card
            name, chart_keys = self.CHART
            shown = [key for key in chart_keys if key in keys and key in self.allowed()]
            if charts and shown:
                yield self._chart(tx, name, shown, f, orders, known)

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
            return dict(value=total, net=net, vat=vat, count=row.get("docs", 0),
                        months={month: sign * amount for month, amount in row.get("months", {}).items()})
        if key in VOUCHERS:
            rows = repository.vouchers(tx, key, start, end, self._party(key, f), orders)
            out = dict(value=sum((r["amount"] for r in rows), ZERO), count=sum(r["docs"] for r in rows))
            if key == "expenses":
                out.update({name: sum((r[name] for r in rows), ZERO) for name in ("net", "vat")})
            return out
        if key in BALANCES:
            rows = repository.top_balances(tx, key, end, self._party(key, f), orders, BALANCES[key], TOP)
            return dict(value=rows[0]["total"] or ZERO if rows else ZERO,
                        top=[(f"{r['code']} — {r['name']}", r["balance"]) for r in rows])
        if key == "profits":
            return self._profit_card(self._profit_lines(tx, f, orders))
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

    @staticmethod
    def _profit_card(lines) -> dict[str, Any]:
        totals = profitability.summarize(lines)
        goods = totals["cogs"] + totals["buy"]
        # المصروفات = باقي التكلفة كلها (المباشر والموزّع ونسبة المهندس) ← مجموعهم دايمًا = الإيراد
        parts = dict(goods=goods, expenses=totals["cost"] - goods, profit=totals["profit"])
        return dict(value=totals["profit"], net=totals["revenue"], margin=totals["margin"], parts=parts,
                    count=len({line["project_id"] for line in lines}))

    def _profit_lines(self, tx, f, orders) -> list[dict]:
        lines = self.repository.profits(tx, f.date_from, f.date_to, f.customer_id, orders)
        for line in lines:
            line["bucket"] = profitability.bucket(line)
        return lines

    # ---- الرسوم الشهرية ------------------------------------------------------------------
    def monthly(self, key: str, f: KpiFilters, known: dict[date, Decimal] | None = None) -> dict[str, Any]:
        """رسم كارت واحد. ``known`` = ``months`` من تفاصيله لو معانا."""
        self._require_card(key)
        self._check_dates(f)
        if key not in MONTHLY or self.blocked(key, f):
            raise BusinessError("لا يتوفر رسم شهري لهذا المؤشر.")
        with self.repository.read_snapshot() as tx:
            return self._chart(tx, key, [key], f, self.repository.orders(tx, f.project_id, f.engineer), {key: known})

    def _chart(self, tx, name, keys, f, orders, known) -> dict[str, Any]:
        """``months`` (أول كل شهر، و``yearly`` = أول كل سنة) · ``series`` لكل كارت ينطبق عليه الفلتر ``key`` و``title`` و``values`` بترتيب الشهور ·
        ``blocked`` = الكروت اللي ماينطبقش عليها والفلاتر السبب. آخر شهر لحد تاريخ «إلى» بس.

        الرسم بيغطّي الفترة كلها (طلب المستخدم 2026-12-23)، والفترة الأقصر من سنة بتتعرض جوه آخر 12 شهر."""
        months = chart_months(f.date_to, f.date_from)
        blocked = {key: names for key in keys if (names := self.blocked(key, f))}
        series = [dict(key=key, title=CARDS[key].title,
                       values=self._month_values(tx, key, f, orders, months, known.get(key)))
                  for key in keys if key not in blocked]
        return dict(key=name, series=series, blocked=blocked, **self._shorten(months, series))

    @staticmethod
    def _shorten(months, series) -> dict[str, Any]:
        """أكتر من ``LONGEST``: الشهور الفاضية اللي في الأول بتتشال، ولو لسه أكتر يبقى عمود لكل سنة (``months`` = أولها):
        مجموع شهورها، أو رصيد آخرها. ``since`` = أول شهر محسوب (أول سنة ممكن ماتكونش كاملة)."""
        if len(months) <= LONGEST:
            return dict(months=months, yearly=False, since=months[0])
        empty = next((i for i in range(len(months)) if any(one["values"][i] for one in series)), len(months))
        cut = min(empty, len(months) - CHART_MONTHS)
        months = months[cut:]
        for one in series:
            one["values"] = one["values"][cut:]
        if len(months) <= LONGEST:
            return dict(months=months, yearly=False, since=months[0])
        years = range(months[0].year, months[-1].year + 1)
        for one in series:
            groups = [[v for month, v in zip(months, one["values"]) if month.year == year] for year in years]
            one["values"] = [group[-1] if one["key"] in BALANCES else sum(group, ZERO) for group in groups]
        return dict(months=tuple(date(year, 1, 1) for year in years), yearly=True, since=months[0])

    def _month_values(self, tx, key, f, orders, months, known) -> list[Decimal]:
        """الحركات = إجمالي الشهر · الأرصدة = الرصيد آخر الشهر · الأرباح = ربح الشهر."""
        repository, party = self.repository, self._party(key, f)
        if key in BALANCES:
            nets = repository.balance_months(tx, key, months[0], f.date_to, party, orders)
            balance, out = nets.get(None, ZERO), []
            for month in months:
                balance += nets.get(month, ZERO)
                out.append(BALANCES[key] * balance or ZERO)
            return out
        if key == "profits":
            groups: dict[date, list[dict]] = {}
            for line in self._profit_lines(tx, replace(f, date_from=months[0]), orders):
                groups.setdefault(line["entry_date"].replace(day=1), []).append(line)
            return [profitability.summarize(groups.get(month, ()))["profit"] for month in months]
        if key in VOUCHERS:
            found = repository.voucher_months(tx, key, months[0], f.date_to, party, orders)
            return [found.get(month, ZERO) for month in months]
        side, bucket, sign = TRADE[key]
        # الشهور اللي جوه الفترة بالكامل من الكارت، والأقدم منها من القاعدة (الفترة آخرها دايمًا آخر الرسم).
        older = [month for month in months if known is None or month < f.date_from]
        found = dict(known or {})
        if older:
            rows = repository.trade_months(tx, side, bucket, older[0], min(f.date_to, month_end(older[-1])), party, orders)
            found |= {month: sign * rows.get(month, ZERO) for month in older}
        return [found.get(month) or ZERO for month in months]

    # ---- تفاصيل الكارت ----------------------------------------------------------------
    def _require_card(self, key: str) -> None:
        self.require_access()
        if key not in self.allowed():
            raise PermissionDenied()

    def detail(self, key: str, f: KpiFilters) -> dict[str, Any]:
        """``value`` = رقم الكارت · ``totals`` = إجمالي كل عمود على كل الصفحات · ``count`` = عدد السطور ·
        ``first`` = أول صفحة · ``rows`` = كل السطور، أو ``None`` للمستندات و``ids`` أرقامها كلها ·
        ``months`` = شهور الفترة للفواتير (``monthly``)."""
        self._require_card(key)
        self._check_dates(f)
        if self.blocked(key, f):
            raise BusinessError("لا ينطبق أحد الفلاتر المختارة على هذا المؤشر.")
        with self.repository.read_snapshot() as tx:
            orders = self.repository.orders(tx, f.project_id, f.engineer)
            out = dict(key=key, rows=None, ids=None, months=None)
            if key in TRADE or key in VOUCHERS:
                card = self._value(tx, key, f, orders)
                out.update(value=card["value"], months=card.get("months"), ids=self._document_ids(tx, key, f, orders),
                           totals=dict(net=card.get("net"), vat=card.get("vat"), total=card["value"]))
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
        totals = self._profit_amounts(lines)
        return self._order_rows(tx, lines), totals, totals["profit"]

    def _order_rows(self, tx, lines) -> list[dict[str, Any]]:
        """سطر لكل أمر، الأعلى ربحًا الأول (المتساويين بترتيب الكود). ``engineer`` اسم المهندس،
        و``engineer_id`` = اختياره في خانة الفلتر (``None`` لو من غير مهندس)."""
        groups: dict[int, list[dict]] = {}
        for line in lines:
            groups.setdefault(line["project_id"], []).append(line)
        engineers = self.repository.order_engineers(tx, groups)
        rows = []
        for order_id, own in groups.items():
            p, engineer = own[0], engineers[order_id]
            rows.append(dict(project_id=order_id, code=p["code"], name=p["name"], order=f"{p['code']} — {p['name']}",
                             engineer=engineer["name"], engineer_id=engineer["engineer_id"],
                             engineer_active=engineer["is_active"],
                             party=p["customer"] if p["customer_id"] is not None else None, **self._profit_amounts(own)))
        rows.sort(key=lambda r: r["order"])
        rows.sort(key=lambda r: -r["profit"])
        return rows

    @staticmethod
    def _profit_amounts(lines) -> dict[str, Any]:
        sums = profitability.summarize(lines)
        return {k: sums[k] for k in ("revenue", "cost", "profit", "margin")}

    def _stock_rows(self, tx, _key, f, _orders):
        result = StockValuationService.calculate(*self.repository.stock(tx, f.date_to))
        rows = [{k: r[k] for k in ("item", "warehouse", "kind", "unit", "qty", "cost", "value")} for r in result["rows"]]
        return rows, dict(value=result["value"]), result["value"]


class KpiMapService(KpiDashboardService):
    """«خريطة البضاعة والنقدية»: نفس الكروت بصلاحية شاشتها، ورسمها القبض والصرف والمصروفات."""

    PERM = "dashboard.kpi_map"
    CHART = ("cash", VOUCHERS)


class KpiOrdersService(KpiDashboardService):
    """«أوامر التوريد والمهندسون»: كارت الأرباح أول كارت، ومعاه من نفس سطوره ربح كل مهندس (``engineers``) وجدول
    الأوامر (``orders``) ← مفيش استعلام تاني ليهم.

    المهندسين بفلتر العميل والتاريخين بس، والجدول بيزوّد المهندس المختار ← الاختيار من أي واحد فيهم مابيفضّيش الباقي."""

    PERM = "dashboard.kpi_orders"
    CHART = ("", ())                           # الجدول مكان الرسم الشهري، وبييجي مع كارته

    @staticmethod
    def allowed() -> tuple[str, ...]:
        return tuple(sorted(KpiDashboardService.allowed(), key=lambda key: key != "profits"))

    def _value(self, tx, key, f, orders, trades=None) -> dict[str, Any]:
        if key != "profits":
            return super()._value(tx, key, f, orders, trades)
        lines = self._profit_lines(tx, f, None)
        theirs = orders if f.project_id is None else self.repository.orders(tx, None, f.engineer)
        rows = self._order_rows(tx, lines)
        return self._profit_card(self._within(lines, orders)) | dict(
            engineers=self._engineers(rows),
            orders=dict(rows=self._within(rows, theirs), totals=self._profit_amounts(self._within(lines, theirs))))

    @staticmethod
    def _within(rows: list[dict], orders: list[int] | None) -> list[dict]:
        if orders is None:
            return rows
        wanted = set(orders)
        return [row for row in rows if row["project_id"] in wanted]

    @staticmethod
    def _engineers(rows) -> list[dict[str, Any]]:
        """ربح كل مهندس وعدد أوامره، الأعلى الأول (``id`` فاضي = الأوامر اللي من غير مهندس)."""
        out: dict[int | None, dict] = {}
        for row in rows:
            key = row["engineer_id"]
            engineer = out.setdefault(key, dict(id=key, name=row["engineer"], active=row["engineer_active"],
                                                 profit=ZERO, count=0))
            engineer["profit"] += row["profit"]
            engineer["count"] += 1
        return sorted(out.values(), key=lambda e: (-e["profit"], e["name"] or ""))
