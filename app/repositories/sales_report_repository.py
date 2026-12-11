"""SQL تقرير «📊 تقرير المبيعات والمرتجعات والصرف الوهمي» (المرحلة 12 — نفس تصميم «🧾 تقرير المشتريات») — قراية بس.

* مفيش جداول للتقرير: سطور فواتير البيع (``sales.sales_invoice_lines``) + سطور مرتجعاتها
  (``sales.sales_return_lines``) + سطور الصرف الوهمي (``sales.fake_dispatch_lines``) في ``UNION ALL`` واحد —
  **المرتجع بالسالب** (الكمية والمبالغ والتكلفة) فالصافي = المبيعات − المرتجعات.
* **الصرف الوهمي** (قرار المستخدم 2026-12-11): ``bucket`` بيحدد هو داخل في الإجمالي ولا لأ —
  ``sale`` = الفاتورة + الإذن **المأثّر على الحسابات** (عليه قيد مبيعات وعلى رصيد العميل) · ``return`` = المرتجع ·
  ``fake`` = الإذن اللي **من غير تأثير** (كمية بس — بيظهر بـ ``fake`` = ☑ «الصرف الوهمي» أو النوع «صرف وهمي»
  ومابيدخلش في الصافي).
* المبالغ **بالجنيه** من أعمدة ``*_base`` (السعر = بعملة السطر × سعره · الخصم = ``discount_base``) · والعملة الأجنبية
  للعلم (``total_amount`` بعملة السطر + ``currency_code`` + ``fx_rate``).
* **التكلفة** (``line_cost``) = اللي اتقيّد في «تكلفة المبيعات» (``booked_value`` من دفتر المخزون لنفس السطر — زي
  قيد الفاتورة والمرتجع) · الخدمي = صفر · الصرف الوهمي والمسودة (مالهاش حركة) = ``NULL`` ومابتدخلش في الربح.
* **الفلاتر** (``_params``): الفترة · الحالة (``st``) · العميل · الصنف · فئات الصنف (``cats``) · المخزن (مخزن السطر) ·
  أمر التوريد · النوع (``kind``: sale / return / fake) · فاتورة / بيان · نقدي / آجل · ``noe`` = فواتير البيع (مش
  البيان ولا المرتجع ولا الوهمي) اللي مالهاش رقم إلكتروني · البحث.
* ``lines`` بصفحات (``LIMIT/OFFSET``) ومعاها ``total_rows`` · ``summary`` = إجماليات كل ``bucket`` على كل السطور.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db

# السطور الموحّدة (فاتورة + مرتجع + صرف وهمي) — الأعمدة بنفس الأسماء والترتيب في التلاتة.
_UNION = """
    SELECT 'sale'::text AS doc_kind, 'sale'::text AS bucket, h.id AS doc_id, h.invoice_no AS doc_no, h.draft_no,
           h.status, h.invoice_date AS doc_date, h.customer_id, h.customer_ref AS ref_no, h.e_invoice_no,
           h.stock_kind, h.pay_kind, h.project_id, NULL::text AS reason, NULL::text AS source_no,
           l.line_no, l.item_id, l.warehouse_id, l.unit_id, l.qty,
           round(l.unit_price * l.fx_rate, 6) AS price, l.discount_base AS discount,
           l.net_base AS net, l.vat_base AS vat, l.total_base AS total,
           -m.booked_value AS cost,
           l.currency_code, l.fx_rate, l.total_amount AS total_fc
      FROM sales.sales_invoices h
      JOIN sales.sales_invoice_lines l ON l.invoice_id = h.id
      LEFT JOIN inv.stock_movements m ON m.source_type = 'sales_invoice' AND m.source_id = h.id
                                     AND m.line_no = l.line_no
     WHERE h.invoice_date BETWEEN %(f)s AND %(t)s AND h.status = ANY(%(st)s)
       AND (%(kind)s::text IS NULL OR %(kind)s = 'sale')
       AND (NOT %(noe)s OR (h.stock_kind = 'invoice' AND coalesce(btrim(h.e_invoice_no), '') = ''))
    UNION ALL
    SELECT 'return', 'return', h.id, h.return_no, h.draft_no, h.status,
           h.return_date, h.customer_id, h.customer_ref, NULL,
           h.stock_kind, h.pay_kind, h.project_id, rr.name_ar, src.invoice_no,
           l.line_no, l.item_id, l.warehouse_id, l.unit_id, -l.qty,
           round(l.unit_price * l.fx_rate, 6), 0::numeric,
           -l.net_base, -l.vat_base, -l.total_base,
           -m.booked_value,
           l.currency_code, l.fx_rate, -l.total_amount
      FROM sales.sales_returns h
      JOIN sales.sales_return_lines l ON l.return_id = h.id
      LEFT JOIN sales.return_reasons rr ON rr.id = h.reason_id
      LEFT JOIN sales.sales_invoice_lines sl ON sl.id = l.source_line_id
      LEFT JOIN sales.sales_invoices src ON src.id = sl.invoice_id
      LEFT JOIN inv.stock_movements m ON m.source_type = 'sales_return' AND m.source_id = h.id
                                     AND m.line_no = l.line_no
     WHERE h.return_date BETWEEN %(f)s AND %(t)s AND h.status = ANY(%(st)s)
       AND (%(kind)s::text IS NULL OR %(kind)s = 'return')
       AND NOT %(noe)s
    UNION ALL
    SELECT 'fake', CASE WHEN h.affects_accounts THEN 'sale' ELSE 'fake' END, h.id, h.dispatch_no, h.draft_no,
           h.status, h.dispatch_date, h.customer_id, h.customer_ref, NULL,
           h.stock_kind, h.pay_kind, h.project_id, NULL, coalesce(ci.invoice_no, 'مسودة ' || ci.draft_no),
           l.line_no, l.item_id, l.warehouse_id, l.unit_id, l.qty,
           round(l.unit_price * l.fx_rate, 6), l.discount_base,
           l.net_base, l.vat_base, l.total_base,
           NULL::numeric,
           l.currency_code, l.fx_rate, l.total_amount
      FROM sales.fake_dispatches h
      JOIN sales.fake_dispatch_lines l ON l.dispatch_id = h.id
      LEFT JOIN sales.sales_invoices ci ON ci.id = h.converted_invoice_id
     WHERE h.dispatch_date BETWEEN %(f)s AND %(t)s AND h.status = ANY(%(st)s)
       AND (CASE WHEN %(kind)s::text IS NULL THEN h.affects_accounts OR %(fake)s
                 WHEN %(kind)s = 'sale' THEN h.affects_accounts
                 ELSE %(kind)s = 'fake' END)
       AND NOT %(noe)s
"""

_FILTERED = f"""
    SELECT u.*, c.name_ar AS customer_name, c.code AS customer_code, it.name AS item_name, it.code AS item_code,
           it.is_service, un.name_ar AS unit_name, w.name_ar AS warehouse_name, p.code AS project_code,
           p.name AS project_name,
           CASE WHEN u.doc_kind = 'fake' THEN NULL WHEN it.is_service THEN 0 ELSE u.cost END AS line_cost
      FROM ({_UNION}) u
      JOIN party.customers c ON c.id = u.customer_id
      JOIN inv.items it ON it.id = u.item_id
      JOIN inv.units un ON un.id = u.unit_id
      LEFT JOIN inv.warehouses w ON w.id = u.warehouse_id
      LEFT JOIN acc.projects p ON p.id = u.project_id
     WHERE (%(cust)s::int IS NULL OR u.customer_id = %(cust)s)
       AND (%(item)s::int IS NULL OR u.item_id = %(item)s)
       AND (%(cats)s::int[] IS NULL OR it.category_id = ANY(%(cats)s))
       AND (%(wh)s::int IS NULL OR u.warehouse_id = %(wh)s)
       AND (%(prj)s::int IS NULL OR u.project_id = %(prj)s)
       AND (%(sk)s::text IS NULL OR u.stock_kind = %(sk)s)
       AND (%(pk)s::text IS NULL OR u.pay_kind = %(pk)s)
       AND (%(q)s = '' OR concat_ws(' ', u.doc_no, 'مسودة ' || u.draft_no, c.name_ar, c.code, u.ref_no, it.name,
                                    it.code, u.e_invoice_no, u.source_no) ILIKE '%%' || %(q)s || '%%')
"""


class SalesReportRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات --------------------------------------------------------------
    def customers(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM party.customers "
            "ORDER BY is_system DESC, length(code), code")

    def items(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT i.id, i.code, i.name, i.is_service, i.is_active, i.category_id, u.name_ar AS unit_name "
            "FROM inv.items i JOIN inv.units u ON u.id = i.unit_id ORDER BY i.seq")

    def categories(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, coalesce(name_ar, name) AS name, parent_id, is_active FROM inv.item_categories "
            "ORDER BY code")

    def warehouses(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, is_active, is_virtual FROM inv.warehouses ORDER BY code")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- التقرير -----------------------------------------------------------------
    def summary(self, params: dict[str, Any], ex: Executor | None = None) -> list[dict]:
        """لكل ``bucket`` (sale / return / fake): عدد المستندات والسطور + الخصم والصافي والضريبة والإجمالي والتكلفة."""
        return self._x(ex).fetch_all(
            f"SELECT bucket, count(DISTINCT (doc_kind, doc_id)) AS docs, count(*) AS lines, "
            f"       coalesce(sum(discount), 0) AS discount, coalesce(sum(net), 0) AS net, "
            f"       coalesce(sum(vat), 0) AS vat, coalesce(sum(total), 0) AS total, "
            f"       coalesce(sum(line_cost), 0) AS cost, "
            f"       coalesce(sum(net) FILTER (WHERE line_cost IS NOT NULL), 0) AS costed_net "
            f"  FROM ({_FILTERED}) x GROUP BY bucket", params)

    def lines(self, params: dict[str, Any], limit: int | None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """سطور الفترة بالترتيب (التاريخ ← الفاتورة ← الوهمي ← المرتجع ← المستند ← السطر) — صفحة واحدة."""
        page = " LIMIT %(lim)s OFFSET %(off)s" if limit else ""
        return self._x(ex).fetch_all(
            f"SELECT x.*, count(*) OVER () AS total_rows FROM ({_FILTERED}) x "
            f"ORDER BY x.doc_date, CASE x.doc_kind WHEN 'sale' THEN 1 WHEN 'fake' THEN 2 ELSE 3 END, x.doc_id, "
            f"x.line_no{page}",
            params | {"lim": limit, "off": offset})
