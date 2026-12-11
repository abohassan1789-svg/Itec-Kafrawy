"""SQL تقرير «🧾 تقرير المشتريات والمرتجعات» (المرحلة 12 — النموذج 1 «سطر لكل صنف») — قراية بس.

* مفيش جداول للتقرير: سطور فواتير الشراء (``purch.purchase_invoice_lines``) + سطور مرتجعاتها
  (``purch.purchase_return_lines``) في ``UNION ALL`` واحد — **المرتجع بالسالب** (الكمية والمبالغ) فالصافي =
  المشتريات − المرتجعات.
* المبالغ **بالجنيه** من أعمدة ``*_base`` (السعر والخصم = بعملة السطر × سعره) · والعملة الأجنبية للعلم
  (``total_amount`` بعملة السطر + ``currency_code`` + ``fx_rate``).
* **الفلاتر** (``_params``): الفترة · الحالة (``st``: المرحّل بس أو + المسودات) · المورد · الصنف · فئات الصنف
  (``cats`` — الفئة وكل اللي تحتها، بيحسبها الـ Service) · المخزن (مخزن السطر) · أمر التوريد · النوع
  (``kind``: purchase / return) · فاتورة / بيان · نقدي / آجل · ``noe`` = فواتير الشراء (مش البيان ولا المرتجع)
  اللي مالهاش رقم إلكتروني · البحث (رقم المستند / المورد / رقم المورد / الصنف / الرقم الإلكتروني).
* ``lines`` بصفحات (``LIMIT/OFFSET``) ومعاها ``total_rows`` · ``summary`` = إجماليات كل نوع على كل السطور.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db

# السطور الموحّدة (فاتورة + مرتجع) — الأعمدة بنفس الأسماء والترتيب في الاتنين.
_UNION = """
    SELECT 'purchase'::text AS doc_kind, h.id AS doc_id, h.invoice_no AS doc_no, h.draft_no, h.status,
           h.invoice_date AS doc_date, h.supplier_id, h.supplier_invoice_no AS ref_no, h.e_invoice_no,
           h.stock_kind, h.pay_kind, h.project_id, NULL::text AS reason, NULL::text AS source_no,
           l.line_no, l.item_id, l.warehouse_id, l.unit_id, l.qty,
           round(l.unit_price * l.fx_rate, 6) AS price,
           round((l.line_discount + l.header_discount) * l.fx_rate, 2) AS discount,
           l.net_base AS net, l.vat_base AS vat, l.total_base AS total,
           l.currency_code, l.fx_rate, l.total_amount AS total_fc
      FROM purch.purchase_invoices h
      JOIN purch.purchase_invoice_lines l ON l.invoice_id = h.id
     WHERE h.invoice_date BETWEEN %(f)s AND %(t)s AND h.status = ANY(%(st)s)
       AND (%(kind)s::text IS NULL OR %(kind)s = 'purchase')
       AND (NOT %(noe)s OR (h.stock_kind = 'invoice' AND coalesce(btrim(h.e_invoice_no), '') = ''))
    UNION ALL
    SELECT 'return', h.id, h.return_no, h.draft_no, h.status,
           h.return_date, h.supplier_id, h.supplier_note_no, NULL,
           h.stock_kind, h.pay_kind, h.project_id, rr.name_ar, src.invoice_no,
           l.line_no, l.item_id, l.warehouse_id, l.unit_id, -l.qty,
           round(l.unit_price * l.fx_rate, 6), 0::numeric,
           -l.net_base, -l.vat_base, -l.total_base,
           l.currency_code, l.fx_rate, -l.total_amount
      FROM purch.purchase_returns h
      JOIN purch.purchase_return_lines l ON l.return_id = h.id
      LEFT JOIN purch.return_reasons rr ON rr.id = h.reason_id
      LEFT JOIN purch.purchase_invoice_lines sl ON sl.id = l.source_line_id
      LEFT JOIN purch.purchase_invoices src ON src.id = sl.invoice_id
     WHERE h.return_date BETWEEN %(f)s AND %(t)s AND h.status = ANY(%(st)s)
       AND (%(kind)s::text IS NULL OR %(kind)s = 'return')
       AND NOT %(noe)s
"""

_FILTERED = f"""
    SELECT u.*, s.name_ar AS supplier_name, it.name AS item_name, it.code AS item_code, it.is_service,
           un.name_ar AS unit_name, w.name_ar AS warehouse_name, p.code AS project_code, p.name AS project_name
      FROM ({_UNION}) u
      JOIN party.suppliers s ON s.id = u.supplier_id
      JOIN inv.items it ON it.id = u.item_id
      JOIN inv.units un ON un.id = u.unit_id
      LEFT JOIN inv.warehouses w ON w.id = u.warehouse_id
      LEFT JOIN acc.projects p ON p.id = u.project_id
     WHERE (%(sup)s::int IS NULL OR u.supplier_id = %(sup)s)
       AND (%(item)s::int IS NULL OR u.item_id = %(item)s)
       AND (%(cats)s::int[] IS NULL OR it.category_id = ANY(%(cats)s))
       AND (%(wh)s::int IS NULL OR u.warehouse_id = %(wh)s)
       AND (%(prj)s::int IS NULL OR u.project_id = %(prj)s)
       AND (%(sk)s::text IS NULL OR u.stock_kind = %(sk)s)
       AND (%(pk)s::text IS NULL OR u.pay_kind = %(pk)s)
       AND (%(q)s = '' OR concat_ws(' ', u.doc_no, 'مسودة ' || u.draft_no, s.name_ar, u.ref_no, it.name, it.code,
                                    u.e_invoice_no, u.source_no) ILIKE '%%' || %(q)s || '%%')
"""


class PurchaseReportRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات --------------------------------------------------------------
    def suppliers(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, currency_code, is_active FROM party.suppliers ORDER BY seq")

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
            "SELECT id, code, name_ar AS name, is_active FROM inv.warehouses ORDER BY code")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all("SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- التقرير -----------------------------------------------------------------
    def summary(self, params: dict[str, Any], ex: Executor | None = None) -> list[dict]:
        """لكل نوع (purchase / return): عدد المستندات والسطور + الخصم والصافي والضريبة والإجمالي."""
        return self._x(ex).fetch_all(
            f"SELECT doc_kind, count(DISTINCT doc_id) AS docs, count(*) AS lines, "
            f"       coalesce(sum(discount), 0) AS discount, coalesce(sum(net), 0) AS net, "
            f"       coalesce(sum(vat), 0) AS vat, coalesce(sum(total), 0) AS total "
            f"  FROM ({_FILTERED}) x GROUP BY doc_kind", params)

    def lines(self, params: dict[str, Any], limit: int | None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """سطور الفترة بالترتيب (التاريخ ← الفاتورة قبل المرتجع ← المستند ← السطر) — صفحة واحدة."""
        page = " LIMIT %(lim)s OFFSET %(off)s" if limit else ""
        return self._x(ex).fetch_all(
            f"SELECT x.*, count(*) OVER () AS total_rows FROM ({_FILTERED}) x "
            f"ORDER BY x.doc_date, x.doc_kind, x.doc_id, x.line_no{page}",
            params | {"lim": limit, "off": offset})
