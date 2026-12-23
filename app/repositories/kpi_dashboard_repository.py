"""أرقام كروت لوحة المؤشرات وتفاصيلها من استعلامات التقارير نفسها — مفيش معادلة جديدة هنا.

* كل كارت بينده استعلام الإجماليات بتاع تقريره، والزيادة شرط واحد بس: أوامر التوريد (``orders``) — أمر واحد أو كل
  أوامر المهندس. الشرط بيتضاف لما يتختار بس (``IS NULL OR`` بيبطّأ الاستعلام مع التكرار).
* ``orders``: ``None`` = من غير فلتر · قايمة فاضية = مفيش أمر مطابق ← صفر (مش الكل).
* تفاصيل المستندات: أرقام المستندات كلها من نفس شروط ولقطة الإجمالي (``documents`` · ``ids``)، وبعدين كل صفحة
  بمستنداتها هي بس ← مستند جديد من جهاز تاني مايحرّكش الصفحات.
* الرسوم: ``*_months`` = نفس شروط الكارت متجمّعة بالشهر.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace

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
VOUCHER_AMOUNTS = {"receipts": ("cash.customer_receipts v", "v.voucher_date", "v.amount_base"),
                   "payments": ("cash.supplier_payments v", "v.voucher_date", "v.amount_base"),
                   "expenses": ("exp.expenses e", "e.expense_date", "e.total_base")}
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

    @staticmethod
    def _trade_params(start, end, party_id, orders, kind=None):
        return {"f": start, "t": end, "st": ["posted"], "party": party_id, "item": None, "cats": None, "wh": None,
                "prj": None, "kind": kind, "sk": None, "pk": None, "noe": False, "fake": False, "q": "",
                "w": None, "whole": False, "orders": orders}

    def trade(self, tx, side, start, end, party_id, orders, kind=None):
        """إجماليات كل نوع (فاتورة / مرتجع) من تقرير المبيعات أو المشتريات — أو نوع واحد (``kind``) — ومعاها ``months``."""
        months = {}
        buckets = TRADE[side](self.db).totals(self._trade_params(start, end, party_id, orders, kind), tx, months)[0]
        for name, total in buckets.items():
            total["months"] = {month: amount for (bucket, month), amount in months.items() if bucket == name}
        return buckets

    def trade_months(self, tx, side, kind, start, end, party_id, orders):
        return TRADE[side](self.db).monthly(self._trade_params(start, end, party_id, orders, kind), kind, tx)

    def trade_documents(self, tx, side, kind, start, end, party_id, orders):
        return TRADE[side](self.db).documents(self._trade_params(start, end, party_id, orders, kind), tx)

    def trade_rows(self, ex, side, documents):
        return TRADE[side](self.db).document_rows(documents, ex)

    def _voucher_source(self, kind, start, end, party_id, orders):
        """(مستودع التقرير، شروطه) للسندات والمصروفات."""
        params = {"f": start, "t": end, "st": ["posted"], "kind": None, "tre": None, "bnk": None, "cur": None,
                  "prj": None, "q": "", "orders": orders}
        if kind == "expenses":
            return _Expenses(self.db), params | {"typ": None, "vat": False}
        repository, party = VOUCHERS[kind]
        return repository(self.db), params | {party: party_id, "adv": False}

    def vouchers(self, tx, kind, start, end, party_id, orders):
        """إجماليات سندات القبض أو الصرف أو المصروفات (``kind`` = مفتاح الكارت) لكل خزنة / بنك."""
        repository, params = self._voucher_source(kind, start, end, party_id, orders)
        return repository.summary(params, tx)

    def voucher_months(self, tx, kind, start, end, party_id, orders):
        repository, params = self._voucher_source(kind, start, end, party_id, orders)
        table, day, amount = VOUCHER_AMOUNTS[kind]
        return {r["month"]: r["total"] for r in tx.fetch_all(
            f"SELECT date_trunc('month', {day})::date AS month, sum({amount}) AS total FROM {table} "
            f"WHERE {repository._where(params)} GROUP BY 1", params)}

    def voucher_ids(self, tx, kind, start, end, party_id, orders):
        repository, params = self._voucher_source(kind, start, end, party_id, orders)
        return repository.ids(params, tx)

    def voucher_rows(self, ex, kind, ids):
        """الأحدث الأول (التقرير نفسه من الأقدم)."""
        repository = _Expenses if kind == "expenses" else VOUCHERS[kind][0]
        return repository(self.db).rows(ids, ex)[::-1]

    def balances(self, tx, party, start, end, party_id, orders):
        """سطر لكل طرف: رصيده قبل ``start`` (مدين − دائن) ومدين ودائن الفترة — دفتر الأستاذ بالجنيه."""
        scope = {"holder_id": party_id, "currency": None, "project_id": None}
        return PARTIES[party](self.db, orders).balances(scope, start, end, ["posted"], tx)

    def top_balances(self, tx, party, day, party_id, orders, sign, limit):
        """أكبر الأرصدة، ومع كل سطر ``total`` = رصيد الكل. فاضية = مفيش أي رصيد."""
        scope = {"holder_id": party_id, "currency": None, "project_id": None}
        return PARTIES[party](self.db, orders).top(scope, day, ["posted"], sign, limit, tx)

    def balance_months(self, tx, party, start, end, party_id, orders):
        """{أول الشهر: مدين − دائن}، و``None`` = الرصيد قبل ``start``."""
        scope = {"holder_id": party_id, "currency": None, "project_id": None}
        return PARTIES[party](self.db, orders).monthly(scope, start, end, ["posted"], tx)

    def stock(self, tx, day):
        """سطور تقييم المخزون من غير مقارنته بالقيود (المقارنة في تقريرها)."""
        return StockValuationRepository(self.db).current_in(tx, day)

    def profits(self, tx, start, end, customer_id, orders):
        return profitability.ProjectProfitabilityRepository(tx).lines(start, end, None, customer_id, orders=orders)

    def order_engineers(self, tx, ids):
        """لكل أمر: ``name`` المهندس زي ما هو مكتوب عليه، و``engineer_id`` و``engineer`` = رقمه واسمه في خانة الفلتر
        (نفس صفوف ``ProjectProfitabilityRepository.engineers``)."""
        key = profitability.engineer_key("sales_engineer")
        return {r["id"]: r for r in tx.fetch_all(f"""
            SELECT * FROM (
                SELECT id, sales_engineer AS name, min(id) OVER (PARTITION BY {key}) AS engineer_id,
                       first_value(sales_engineer) OVER (PARTITION BY {key} ORDER BY id DESC) AS engineer
                  FROM acc.projects) p
             WHERE id = ANY(%s::int[])""", [list(ids)])}
