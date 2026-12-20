"""SQL «الصرف الوهمي» (``sales.fake_dispatches`` + ``sales.fake_dispatch_lines`` — سكريبت 0055).

نفس ``SalesInvoiceRepository`` (الاختيارات · العملاء · الأصناف · العملات · أوامر التوريد · آخر سعر للعميل) بجدول تاني:

* الأعمدة في القاعدة ``dispatch_no`` / ``dispatch_date`` / ``dispatch_id``، والـ Repository بيرجّعها كمان باسم
  ``invoice_no`` / ``invoice_date`` عشان الـ Service والشاشة بتوع فاتورة البيع يشتغلوا عليها زي ما هم.
* القائمة **بفلتر فترة وصفحات** (index على ``dispatch_date``) · رقم الإذن الكامل من الـ unique index.
* الترحيل وإلغاؤه = تغيير ``status`` بس، والقاعدة بتصرف رقم FD جوه قفل العدّاد وبتتأكد من حركات المخزن الوهمي
  (ومفيش قيد) آخر الـ transaction · «حوّل لفاتورة بيع» = ``set_converted`` على الإذن المرحّل.
* **«التأثير على الحسابات»** (0059): ``affects_accounts`` + الدفع (``pay_kind`` · ``due_date`` · الخزنة / البنك) — من
  غير العلامة أعمدة الدفع كلها فاضية.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.database.db import Executor
from app.repositories.sales_invoice_repository import SalesInvoiceRepository
from app.repositories.versioning import version_clause

TABLE = "sales.fake_dispatches"
LINES = "sales.fake_dispatch_lines"
_FULL_NO = re.compile(r"^FD-\d{4}-\d+$", re.IGNORECASE)
STATUSES = ("all", "draft", "posted")
# مفتاح الـ Service ← عمود القاعدة
COLUMNS = {"invoice_date": "dispatch_date", "customer_id": "customer_id", "customer_ref": "customer_ref",
           "stock_kind": "stock_kind", "prices_include_vat": "prices_include_vat", "warehouse_id": "warehouse_id",
           "project_id": "project_id", "employee_id": "employee_id", "currency_mode": "currency_mode",
           "currency_code": "currency_code", "fx_rate": "fx_rate", "discount_amount": "discount_amount",
           "gross_amount": "gross_amount", "line_discount": "line_discount", "net_amount": "net_amount",
           "vat_amount": "vat_amount", "total_amount": "total_amount", "net_base": "net_base", "vat_base": "vat_base",
           "total_base": "total_base", "discount_base": "discount_base", "description": "description",
           "affects_accounts": "affects_accounts", "pay_kind": "pay_kind", "due_date": "due_date",
           "source_kind": "source_kind", "treasury_id": "treasury_id", "bank_account_id": "bank_account_id"}
LINE_FIELDS = ("item_id", "warehouse_id", "unit_id", "factor", "qty", "unit_price", "discount_pct", "tax_code_id",
               "tax_rate", "currency_code", "fx_rate", "gross_amount", "line_discount", "header_discount",
               "net_amount", "vat_amount", "total_amount", "net_base", "vat_base", "total_base", "discount_base")

_SELECT = f"""
    SELECT v.*, v.dispatch_no AS invoice_no, v.dispatch_date AS invoice_date,
           y.year_code, y.status AS year_status,
           c.code AS customer_code, c.name_ar AS customer_name, c.tax_reg_no AS customer_tax_no,
           c.payment_terms_days AS customer_terms, c.credit_limit AS customer_credit_limit,
           c.is_system AS customer_is_cash, c.currency_code AS customer_currency,
           w.name_ar AS warehouse_name, t.name_ar AS treasury_name,
           ba.code AS bank_code, b.name_ar AS bank_name, p.code AS project_code, p.name AS project_name,
           p.cost_center_id AS project_cost_center_id,
           em.code AS employee_code, em.name_ar AS employee_name,
           si.invoice_no AS converted_invoice_no, si.draft_no AS converted_draft_no,
           si.status AS converted_status,
           cu.username AS created_by_name, pu.username AS posted_by_name
    FROM {TABLE} v
    JOIN core.fiscal_years y ON y.id = v.fiscal_year_id
    JOIN party.customers c ON c.id = v.customer_id
    LEFT JOIN inv.warehouses w ON w.id = v.warehouse_id
    LEFT JOIN cash.treasuries t ON t.id = v.treasury_id
    LEFT JOIN cash.bank_accounts ba ON ba.id = v.bank_account_id
    LEFT JOIN cash.banks b ON b.id = ba.bank_id
    LEFT JOIN acc.projects p ON p.id = v.project_id
    LEFT JOIN party.employees em ON em.id = v.employee_id
    LEFT JOIN sales.sales_invoices si ON si.id = v.converted_invoice_id
    LEFT JOIN sec.app_users cu ON cu.id = v.created_by
    LEFT JOIN sec.app_users pu ON pu.id = v.posted_by
"""

_LIST = f"""
    SELECT v.id, v.dispatch_no AS invoice_no, v.draft_no, v.dispatch_date AS invoice_date, v.customer_id,
           v.customer_ref, v.stock_kind, v.currency_mode, v.currency_code, v.total_amount, v.total_base, v.status,
           v.description, v.affects_accounts, v.pay_kind, v.converted_invoice_id,
           si.invoice_no AS converted_invoice_no,
           si.draft_no AS converted_draft_no, c.code AS customer_code, c.name_ar AS customer_name,
           (SELECT count(*) FROM {LINES} l WHERE l.dispatch_id = v.id) AS line_count
    FROM {TABLE} v
    JOIN party.customers c ON c.id = v.customer_id
    LEFT JOIN sales.sales_invoices si ON si.id = v.converted_invoice_id
"""


class FakeDispatchRepository(SalesInvoiceRepository):
    PRINT_TABLE = TABLE
    PRINT_LINES = LINES
    PRINT_FK = "dispatch_id"
    PRINT_COLUMNS = ("v.dispatch_no AS invoice_no, v.dispatch_date AS invoice_date, "
                     "v.affects_accounts, v.converted_invoice_id IS NOT NULL AS converted")

    # ---- القائمة ---------------------------------------------------------------
    @staticmethod
    def _where(date_from: date | None, date_to: date | None, status: str, keyword: str,
               customer_id: int | None = None) -> tuple[str, list[Any]]:
        conds: list[str] = []
        params: list[Any] = []
        if date_from is not None:
            conds.append("v.dispatch_date >= %s")
            params.append(date_from)
        if date_to is not None:
            conds.append("v.dispatch_date <= %s")
            params.append(date_to)
        if status in ("draft", "posted"):
            conds.append("v.status = %s")
            params.append(status)
        if customer_id:
            conds.append("v.customer_id = %s")
            params.append(customer_id)
        keyword = keyword.strip()
        if keyword and _FULL_NO.match(keyword):
            conds.append("v.dispatch_no = %s")
            params.append(keyword.upper())
        elif keyword:
            like = f"%{keyword}%"
            conds.append("(v.dispatch_no ILIKE %s OR v.customer_ref ILIKE %s OR v.description ILIKE %s "
                         "OR c.name_ar ILIKE %s OR c.code = %s OR v.draft_no::text = %s "
                         f"OR EXISTS (SELECT 1 FROM {LINES} l JOIN inv.items i ON i.id = l.item_id "
                         "WHERE l.dispatch_id = v.id AND (i.code ILIKE %s OR i.name ILIKE %s)))")
            params += [like, like, like, like, keyword, keyword, like, like]
        return (" WHERE " + " AND ".join(conds)) if conds else "", params

    def list_invoices(self, date_from: date | None, date_to: date | None, status: str = "all", keyword: str = "",
                      customer_id: int | None = None, limit: int | None = None, offset: int = 0,
                      ex: Executor | None = None) -> list[dict]:
        where, params = self._where(date_from, date_to, status, keyword, customer_id)
        sql = _LIST + where + " ORDER BY v.dispatch_date DESC, v.id DESC"
        if limit is not None:
            sql += " LIMIT %s OFFSET %s"
            params += [limit, offset]
        return self._x(ex).fetch_all(sql, params)

    def count_invoices(self, date_from: date | None, date_to: date | None, status: str = "all", keyword: str = "",
                       customer_id: int | None = None, ex: Executor | None = None) -> dict:
        where, params = self._where(date_from, date_to, status, keyword, customer_id)
        return self._x(ex).fetch_one(
            "SELECT count(*) AS total, count(*) FILTER (WHERE v.status = 'draft') AS drafts, "
            "count(*) FILTER (WHERE v.status = 'posted') AS posted, coalesce(sum(v.total_base), 0) AS total_base "
            f"FROM {TABLE} v JOIN party.customers c ON c.id = v.customer_id" + where, params)

    # ---- الإذن ------------------------------------------------------------------
    def get_invoice(self, invoice_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(
            _SELECT + " WHERE v.id = %s" + (" FOR UPDATE OF v" if for_update else ""), [invoice_id])

    def lines(self, invoice_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT l.*, i.code AS item_code, i.name AS item_name, i.category_id, i.is_service, "
            "i.unit_id AS base_unit_id, bu.name_ar AS base_unit_name, u.name_ar AS unit_name, "
            "w.code AS warehouse_code, w.name_ar AS warehouse_name, tc.code AS tax_code, tc.name_ar AS tax_name "
            f"FROM {LINES} l JOIN inv.items i ON i.id = l.item_id JOIN inv.units u ON u.id = l.unit_id "
            "JOIN inv.units bu ON bu.id = i.unit_id LEFT JOIN inv.warehouses w ON w.id = l.warehouse_id "
            "LEFT JOIN acc.tax_codes tc ON tc.id = l.tax_code_id WHERE l.dispatch_id = %s ORDER BY l.line_no",
            [invoice_id])

    def insert_invoice(self, data: dict[str, Any], ex: Executor) -> int:
        cols = ", ".join((*COLUMNS.values(), "fiscal_year_id", "created_by"))
        marks = ", ".join(["%s"] * len(COLUMNS))
        return int(ex.fetch_value(
            f"INSERT INTO {TABLE} ({cols}) VALUES ({marks}, "
            "(SELECT id FROM core.fiscal_years WHERE %s BETWEEN start_date AND end_date), %s) RETURNING id",
            [*[data[k] for k in COLUMNS], data["invoice_date"], data.get("user_id")]))

    def update_invoice(self, invoice_id: int, data: dict[str, Any], ex: Executor,
                       expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        sets = ", ".join(f"{col} = %s" for col in COLUMNS.values())
        return ex.execute(f"UPDATE {TABLE} SET {sets}, row_version = row_version + 1 "
                          "WHERE id = %s AND status = 'draft'" + clause,
                          [*[data[k] for k in COLUMNS], invoice_id, *extra])

    def replace_lines(self, invoice_id: int, lines: list[dict[str, Any]], ex: Executor) -> None:
        ex.execute(f"DELETE FROM {LINES} WHERE dispatch_id = %s", [invoice_id])
        cols = ", ".join(("dispatch_id", "line_no", *LINE_FIELDS))
        marks = ", ".join(["%s"] * (len(LINE_FIELDS) + 2))
        for n, line in enumerate(lines, start=1):
            ex.execute(f"INSERT INTO {LINES} ({cols}) VALUES ({marks})",
                       [invoice_id, n, *[line[k] for k in LINE_FIELDS]])

    def set_status(self, invoice_id: int, status: str, user_id: int | None, ex: Executor,
                   expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute(f"UPDATE {TABLE} SET status = %s, posted_by = %s WHERE id = %s" + clause,
                          [status, user_id if status == "posted" else None, invoice_id, *extra])

    def set_converted(self, dispatch_id: int, invoice_id: int, ex: Executor,
                      expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute(f"UPDATE {TABLE} SET converted_invoice_id = %s, converted_at = now() "
                          "WHERE id = %s AND status = 'posted' AND converted_invoice_id IS NULL" + clause,
                          [invoice_id, dispatch_id, *extra])

    def delete_invoice(self, invoice_id: int, ex: Executor, expected_version: int | None = None) -> int:
        clause, extra = version_clause(expected_version)
        return ex.execute(f"DELETE FROM {TABLE} WHERE id = %s" + clause, [invoice_id, *extra])

    def default_real_warehouse(self, ex: Executor | None = None) -> int | None:
        """المخزن الحقيقي الافتراضي (لمسودة فاتورة البيع اللي بتتعمل من الإذن)."""
        value = self._x(ex).fetch_value(
            "SELECT id FROM inv.warehouses WHERE is_active AND NOT is_virtual ORDER BY is_default DESC, seq LIMIT 1")
        return int(value) if value is not None else None

    def invoice_draft_no(self, invoice_id: int, ex: Executor | None = None) -> int:
        return int(self._x(ex).fetch_value("SELECT draft_no FROM sales.sales_invoices WHERE id = %s", [invoice_id]))

    def first_base_treasury(self, ex: Executor | None = None) -> int | None:
        value = self._x(ex).fetch_value(
            "SELECT id FROM cash.treasuries WHERE is_active AND currency_code = "
            "(SELECT code FROM core.currencies WHERE is_base) ORDER BY seq LIMIT 1")
        return int(value) if value is not None else None

    # ---- حركات المخزن الوهمي بتاعة الإذن المرحّل ---------------------------------------------
    def movements(self, invoice_id: int, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT line_no, item_id, warehouse_id, stock_kind, qty, unit_cost, value, booked_value "
            "FROM inv.stock_movements WHERE source_type = 'fake_dispatch' AND source_id = %s ORDER BY line_no",
            [invoice_id])
