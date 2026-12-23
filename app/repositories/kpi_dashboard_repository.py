"""أرقام كروت لوحة المؤشرات من استعلامات التقارير نفسها — مفيش معادلة جديدة هنا.

* كل كارت بينده استعلام الإجماليات بتاع تقريره، والزيادة شرط واحد بس: أوامر التوريد (``orders``) — أمر واحد أو كل
  أوامر المهندس. الشرط بيتضاف لما يتختار بس (``IS NULL OR`` بيبطّأ الاستعلام مع التكرار).
* ``orders``: ``None`` = من غير فلتر · قايمة فاضية = مفيش أمر مطابق ← صفر (مش الكل).
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta

from app.repositories import project_profitability_repository as profitability
from app.repositories.customer_statement_repository import CustomerStatementRepository
from app.repositories.expense_report_repository import ExpenseReportRepository
from app.repositories.payment_report_repository import PaymentReportRepository
from app.repositories.purchase_report_repository import PurchaseReportRepository
from app.repositories.receipt_report_repository import ReceiptReportRepository
from app.repositories.sales_report_repository import SalesReportRepository
from app.repositories.stock_valuation_repository import StockValuationRepository
from app.repositories.supplier_statement_repository import SupplierStatementRepository


class _TradeOrders:
    """فواتير ومرتجعات: أمر التوريد على رأس المستند."""

    def _where(self, kind, params):
        extra = "" if params["orders"] is None else " AND h.project_id = ANY(%(orders)s::int[])"
        return super()._where(kind, params) + extra


class _Sales(_TradeOrders, SalesReportRepository):
    # التكلفة مش في الكارت ← من غير دفتر المخزون (أبطأ جزء في إجماليات تقرير المبيعات)
    KINDS = tuple(replace(k, movement="") for k in SalesReportRepository.KINDS)


class _Purchases(_TradeOrders, PurchaseReportRepository):
    pass


class _VoucherOrders:
    def _where(self, params):
        extra = "" if params["orders"] is None else " AND v.project_id = ANY(%(orders)s::int[])"
        return super()._where(params) + extra


class _Receipts(_VoucherOrders, ReceiptReportRepository):
    pass


class _Payments(_VoucherOrders, PaymentReportRepository):
    pass


class _Expenses(ExpenseReportRepository):
    """المصروف ممكن يتوزّع على كذا أمر ← بمبلغه كامل ومرة واحدة (زي فلتر أمر التوريد في التقرير)."""

    def _where(self, params):
        extra = "" if params["orders"] is None else (
            " AND EXISTS (SELECT 1 FROM exp.expense_allocations o "
            "WHERE o.expense_id = e.id AND o.project_id = ANY(%(orders)s::int[]))")
        return super()._where(params) + extra


class _PartyOrders:
    def __init__(self, db, orders):
        super().__init__(db)
        self.orders = orders
        if orders is not None:
            self.SCOPE += " AND l.project_id = ANY(%(orders)s::int[])"

    def _params(self, scope):
        return super()._params(scope) | {"orders": self.orders}


class _Customers(_PartyOrders, CustomerStatementRepository):
    pass


class _Suppliers(_PartyOrders, SupplierStatementRepository):
    pass


TRADE = {"sales": _Sales, "purchases": _Purchases}
VOUCHERS = {"receipts": (_Receipts, "cus"), "payments": (_Payments, "sup")}
PARTIES = {"customers": _Customers, "suppliers": _Suppliers}


class KpiDashboardRepository:
    def __init__(self, db):
        self.db = db

    @contextmanager
    def read_snapshot(self):
        """كل الكروت من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل."""
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            # التكرار في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة أبطأ.
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            yield tx

    def options(self, name, row_id=None):
        """صفوف خانة فلتر: كلها (وقت البحث بس) أو صف واحد — من قوايم التقارير نفسها."""
        if name == "customer_id":
            return SalesReportRepository(self.db).customers(customer_id=row_id)
        if name == "supplier_id":
            return PurchaseReportRepository(self.db).suppliers(supplier_id=row_id)
        if name == "engineer":
            return profitability.ProjectProfitabilityRepository(self.db).engineers(row_id)
        return self.db.fetch_all(
            "SELECT id, code, name FROM acc.projects WHERE %(id)s::int IS NULL OR id = %(id)s ORDER BY code",
            {"id": row_id})

    def orders(self, tx, project_id, engineer):
        """أرقام الأوامر المطلوبة، أو ``None`` لو مفيش فلتر أمر ولا مهندس. ``engineer`` فاضي = اللي من غير مهندس."""
        if project_id is None and engineer is None:
            return None
        where, params = [], {"project": project_id, "engineer": engineer}
        if project_id is not None:
            where.append("p.id = %(project)s")
        if engineer is not None:
            name = profitability.engineer_key("coalesce(p.sales_engineer, '')")
            where.append(f"{name} = {profitability.engineer_key('%(engineer)s::text')}")
        return [r["id"] for r in tx.fetch_all(f"SELECT p.id FROM acc.projects p WHERE {' AND '.join(where)}", params)]

    def trade(self, tx, side, start, end, party_id, orders):
        """إجماليات كل نوع (فاتورة / مرتجع) من تقرير المبيعات أو المشتريات."""
        params = {"f": start, "t": end, "st": ["posted"], "party": party_id, "item": None, "cats": None, "wh": None,
                  "prj": None, "kind": None, "sk": None, "pk": None, "noe": False, "fake": False, "q": "",
                  "w": None, "whole": False, "orders": orders}
        return TRADE[side](self.db).totals(params, tx)[0]

    def vouchers(self, tx, kind, start, end, party_id, orders):
        repository, party = VOUCHERS[kind]
        return repository(self.db).summary(
            {"f": start, "t": end, "st": ["posted"], party: party_id, "kind": None, "tre": None, "bnk": None,
             "cur": None, "prj": None, "adv": False, "q": "", "orders": orders}, tx)

    def expenses(self, tx, start, end, orders):
        return _Expenses(self.db).summary(
            {"f": start, "t": end, "st": ["posted"], "typ": None, "kind": None, "tre": None, "bnk": None, "cur": None,
             "prj": None, "vat": False, "q": "", "orders": orders}, tx)

    def balance(self, tx, party, day: date, party_id, orders):
        """رصيد دفتر الأستاذ آخر يوم ``day`` بالجنيه (مدين − دائن) = «الرصيد الختامي» في كشف الحساب."""
        scope = {"holder_id": party_id, "currency": None, "project_id": None}
        return PARTIES[party](self.db, orders).previous_balance(scope, day + timedelta(days=1), ["posted"], tx)

    def stock(self, tx, day):
        """سطور تقييم المخزون من غير مقارنته بالقيود (المقارنة في تقريرها)."""
        return StockValuationRepository(self.db).current_in(tx, day)

    def profits(self, tx, start, end, customer_id, orders):
        return profitability.ProjectProfitabilityRepository(tx).lines(start, end, None, customer_id, orders=orders)
