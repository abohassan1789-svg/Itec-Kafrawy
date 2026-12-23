"""تقرير «🧾 تقرير المشتريات والمرتجعات» — المرحلة 12 «التقارير» (النموذج 1 «سطر لكل صنف (زي الأكسس)» — اختيار
المستخدم وردوده 2026-12-11).

* **بيفتح على «🏭 كل الموردين» وآخر شهرين** (من أول الشهر اللي فات لحد آخر الشهر ده) من غير ما تختار حاجة.
* سطر لكل صنف في كل فاتورة شراء أو مرتجع — **المرتجع في نفس التقرير بالسالب** (رد المستخدم) وجنبه سببه والفاتورة
  الأصلية · وفي الآخر: إجمالي المشتريات · إجمالي المرتجعات · **صافي المشتريات**.
* **المبالغ بالجنيه**: السعر · الخصم · الصافي قبل الضريبة · ض.ق.م · الإجمالي — والعملة الأجنبية للعلم.
* **الفلاتر:** المورد · الصنف · فئة الصنف (والفئات اللي تحتها) · **المخزن** (طلب المستخدم) · أمر التوريد · النوع
  (مشتريات / مرتجعات) · فاتورة / بيان · نقدي / آجل · ☑ «من غير رقم إلكتروني» (بدل تقرير الأكسس «مشتريات بدون رقم
  داخلي» — فواتير الشراء بس، مش البيان) · ☑ المسودات · البحث. «رئيسي / وهمي» و«الموظف» بتوع الأكسس اتشالوا (رد
  المستخدم — ممكن يرجعوا بعدين). الأصناف الخدمية داخلة.
* **الشبكة:** قراية بس من غير قفل · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY) · السطور بصفحات.
* صلاحيات لوحدها: ``rep.purchases_report.view`` · ``.export``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.purchase_report_repository import PurchaseReportRepository
from app.services.errors import BusinessError
from app.services.general_ledger_service import last_two_months
from app.services.permission_service import PermissionService

PERM = "rep.purchases_report"
PAGE_SIZE = 200                 # رسم الصفحة سريع — الإجماليات والطباعة والتصدير على كل السطور (2026-12-23)
ZERO = Decimal("0")
DOC_KINDS = {"purchase": "مشتريات", "return": "مرتجعات"}
STOCK_KINDS = {"invoice": "فاتورة", "statement": "بيان"}
PAY_KINDS = {"credit": "آجل", "cash": "نقدي"}
SOURCE_TYPES = {"purchase": "purchase_invoice", "return": "purchase_return"}
MONEY = ("discount", "net", "vat", "total")


def _money(x: Any) -> Decimal:
    return Decimal(x or 0)


class PurchaseReportService:
    PERM = PERM

    def __init__(self, db: Database | None = None, repository: PurchaseReportRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or PurchaseReportRepository(self.db)

    # ---- الاختيارات --------------------------------------------------------------
    def _view(self) -> None:
        PermissionService.require(f"{PERM}.view")

    def suppliers(self, supplier_id: int | None = None) -> list[dict[str, Any]]:
        """خانة المورد: كلهم (وقت البحث بس) أو واحد."""
        self._view()
        return self.repository.suppliers(supplier_id=supplier_id)

    def items(self) -> list[dict[str, Any]]:
        self._view()
        return self.repository.items()

    def categories(self) -> list[dict[str, Any]]:
        self._view()
        return self.repository.categories()

    def warehouses(self) -> list[dict[str, Any]]:
        self._view()
        return self.repository.warehouses()

    def projects(self) -> list[dict[str, Any]]:
        self._view()
        return self.repository.projects()

    def default_period(self, today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        return last_two_months(today)

    def year_start(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["start_date"] if year else d.replace(month=1, day=1)

    def year_end(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["end_date"] if year else d.replace(month=12, day=31)

    @staticmethod
    def _subtree(categories: list[dict], root: int) -> list[int]:
        """الفئة وكل الفئات اللي تحتها."""
        kids: dict[int, list[int]] = {}
        for c in categories:
            if c["parent_id"] is not None:
                kids.setdefault(int(c["parent_id"]), []).append(int(c["id"]))
        if root not in {int(c["id"]) for c in categories}:
            raise BusinessError("فئة الصنف دي مش موجودة (ممكن تكون اتمسحت) — دوس «تحديث».")
        out, stack = [], [root]
        while stack:
            cur = stack.pop()
            out.append(cur)
            stack.extend(kids.get(cur, []))
        return out

    # ---- التقرير -----------------------------------------------------------------
    def report(self, date_from: dt.date | None = None, date_to: dt.date | None = None, *,
               supplier_id: int | None = None, item_id: int | None = None, category_id: int | None = None,
               warehouse_id: int | None = None, project_id: int | None = None, doc_kind: str | None = None,
               stock_kind: str | None = None, pay_kind: str | None = None, no_e_invoice: bool = False,
               include_drafts: bool = False, search: str = "", page: int = 1,
               page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """التقرير (صفحة واحدة من السطور) في لقطة واحدة من القاعدة.

        بيرجّع: ``purchase`` / ``return`` (لكل نوع: docs · lines · discount · net · vat · total) · الصافي
        (``net`` · ``vat`` · ``total`` · ``discount``) · ``lines`` · الصفحات و``rows`` = صفوف العرض بالترتيب، كل صف
        ``kind`` واحد من: line · total_purchase · total_return · grand. ``page_size=None`` = كله.
        """
        self._view()
        default_from, default_to = self.default_period()
        date_from, date_to = date_from or default_from, date_to or default_to
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        for value, allowed, name in ((doc_kind, DOC_KINDS, "النوع"), (stock_kind, STOCK_KINDS, "فاتورة / بيان"),
                                     (pay_kind, PAY_KINDS, "نقدي / آجل")):
            if value and value not in allowed:
                raise BusinessError(f"قيمة «{name}» مش معروفة.")
        search = (search or "").strip()
        pick = lambda v: int(v) if v else None  # noqa: E731
        params: dict[str, Any] = {
            "f": date_from, "t": date_to, "st": ["posted", "draft"] if include_drafts else ["posted"],
            "party": pick(supplier_id), "item": pick(item_id), "cats": None, "wh": pick(warehouse_id),
            "prj": pick(project_id), "kind": doc_kind or None, "sk": stock_kind or None, "pk": pay_kind or None,
            "noe": bool(no_e_invoice), "q": search}
        with self.db.atomic() as tx:
            # لقطة واحدة: الإجماليات والسطور من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            # خطة تنفيذ على قد الفلاتر المطلوبة كل مرة (بعد كذا استخدام القاعدة بتتحول لخطة عامة محفوظة أبطأ).
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            if category_id:
                params["cats"] = self._subtree(self.repository.categories(tx), int(category_id))
            supplier = None
            if params["party"]:
                supplier = next(iter(self.repository.suppliers(tx, params["party"])), None)
                if supplier is None:
                    raise BusinessError("المورد ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
            params = self.repository.with_search(params, tx)
            kinds, days = self.repository.totals(params, tx)
            total_rows = sum(days.values())
            page = max(1, int(page))
            if not page_size or (page - 1) * page_size >= total_rows:   # الصفحة اتشالت (الفلتر قلّل) ← أول صفحة
                page = 1
            lines = self.repository.lines(params, days, page_size, (page - 1) * page_size if page_size else 0, tx)
        pages = max(1, -(-total_rows // page_size)) if page_size else 1
        result: dict[str, Any] = {
            "date_from": date_from, "date_to": date_to, "supplier": supplier, "is_all": supplier is None,
            "doc_kind": doc_kind or None, "include_drafts": include_drafts, "no_e_invoice": bool(no_e_invoice),
            "search": search, "page": page, "pages": pages, "lines": total_rows,
            "filtered": bool(item_id or category_id or warehouse_id or project_id or stock_kind or pay_kind
                             or no_e_invoice or search)}
        for kind in DOC_KINDS:
            k = kinds.get(kind, {})
            result[kind] = {"docs": int(k.get("docs") or 0), "lines": int(k.get("lines") or 0),
                            **{m: _money(k.get(m)) for m in MONEY}}
        for m in MONEY:
            result[m] = result["purchase"][m] + result["return"][m]
        result["docs"] = result["purchase"]["docs"] + result["return"]["docs"]
        result["rows"] = self._rows(result, lines, last_page=page == pages)
        return result

    # ---- صفوف العرض ---------------------------------------------------------------
    @staticmethod
    def _rows(result: dict, lines: list[dict], last_page: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = [{"id": n, "kind": "line", **_line(ln)} for n, ln in enumerate(lines, start=1)]
        if not last_page or not result["lines"]:
            return rows

        def add(kind: str, label: str, data: dict) -> None:
            rows.append({"id": len(rows) + 1, "kind": kind, "label": label, **{m: data[m] for m in MONEY}})

        pur, ret = result["purchase"], result["return"]
        if pur["lines"] and ret["lines"]:
            add("total_purchase", f"إجمالي المشتريات ({pur['docs']:,} فاتورة · {pur['lines']:,} سطر)", pur)
            add("total_return", f"إجمالي المرتجعات ({ret['docs']:,} مرتجع · {ret['lines']:,} سطر)", ret)
        label = "صافي المشتريات" if pur["lines"] else "إجمالي المرتجعات"
        add("grand", f"{label} — {result['docs']:,} مستند · {result['lines']:,} سطر", result)
        return rows


def _line(ln: dict[str, Any]) -> dict[str, Any]:
    kind = ln["doc_kind"]
    draft = ln["status"] == "draft"
    doc_no = ln["doc_no"] or f"مسودة {ln['draft_no']}"
    item = ln["item_name"]
    if kind == "return":
        note = " · ".join(x for x in (ln.get("reason"), f"من {ln['source_no']}" if ln.get("source_no") else "") if x)
        item_text = f"{item}  (مرتجع{' — ' + note if note else ''})"
    else:
        item_text = item
    fc = ""
    if ln["currency_code"] != "EGP":
        fc = f"{Decimal(ln['total_fc']):,.2f} {ln['currency_code']} × {Decimal(ln['fx_rate']).normalize():f}"
    return {
        "doc_date": ln["doc_date"], "doc_no": doc_no, "doc_kind": kind, "doc_id": int(ln["doc_id"]),
        "source_type": SOURCE_TYPES[kind], "is_draft": draft, "is_return": kind == "return",
        "supplier": ln["supplier_name"], "supplier_id": int(ln["supplier_id"]), "ref_no": ln.get("ref_no") or "",
        "item": item_text, "item_name": item, "item_code": ln["item_code"], "item_id": int(ln["item_id"]),
        "is_service": bool(ln["is_service"]), "unit": ln["unit_name"], "qty": Decimal(ln["qty"]),
        "price": Decimal(ln["price"]), "discount": _money(ln["discount"]), "net": _money(ln["net"]),
        "vat": _money(ln["vat"]), "total": _money(ln["total"]),
        "project": ln.get("project_code") or "", "project_name": ln.get("project_name") or "",
        "warehouse": ln.get("warehouse_name") or "", "stock_kind": STOCK_KINDS.get(ln["stock_kind"], ""),
        "pay_kind": PAY_KINDS.get(ln["pay_kind"], ""), "e_invoice_no": ln.get("e_invoice_no") or "",
        "reason": ln.get("reason") or "", "source_no": ln.get("source_no") or "", "fc": fc,
        "currency_code": ln["currency_code"]}
