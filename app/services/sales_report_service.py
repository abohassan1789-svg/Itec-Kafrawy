"""تقرير «📊 تقرير المبيعات والمرتجعات والصرف الوهمي» — المرحلة 12 «التقارير» (قرار المستخدم 2026-12-11: «التصميم
هيكون زي تقرير المشتريات» ← نفس النموذج 1 «سطر لكل صنف» من غير نماذج جديدة، والعميل بدل المورد).

* **بيفتح على «👥 كل العملاء» وآخر شهرين** (من أول الشهر اللي فات لحد آخر الشهر ده) من غير ما تختار حاجة.
* سطر لكل صنف في كل فاتورة بيع أو مرتجع أو إذن صرف وهمي — **المرتجع في نفس التقرير بالسالب** وجنبه سببه والفاتورة
  الأصلية · وفي الآخر: إجمالي المبيعات · إجمالي المرتجعات · **صافي المبيعات**.
* **الصرف الوهمي** (رد المستخدم 2026-12-11: «المأثّر داخل · الباقي بعلامة»): الإذن **المأثّر على الحسابات** (عليه قيد
  مبيعات وعلى رصيد العميل) داخل مع المبيعات من غير ما تعمل حاجة · والإذن **اللي من غير تأثير** (كمية بس) بيظهر بـ
  ☑ «الصرف الوهمي» (أو النوع «صرف وهمي») بسطور رمادي وإجمالي لوحده **ومابيدخلش في الصافي** · المتحوّل لفاتورة بيع
  مكتوب جنبه رقم الفاتورة (والفاتورة هي اللي بتتحسب — مفيش حساب مرتين).
* **المبالغ بالجنيه**: السعر · الخصم · الصافي قبل الضريبة · ض.ق.م · الإجمالي — والعملة الأجنبية للعلم ·
  **التكلفة والربح** (من «⚙ الأعمدة» — مقفولين افتراضياً) = تكلفة المبيعات اللي اتقيّدت · الربح = الصافي − التكلفة
  (السطور اللي ليها تكلفة بس: الخدمي تكلفته صفر · الصرف الوهمي والمسودة من غير تكلفة).
* **الفلاتر:** العميل · الصنف · فئة الصنف (والفئات اللي تحتها) · المخزن · أمر التوريد · النوع (مبيعات / مرتجعات /
  صرف وهمي) · فاتورة / بيان · نقدي / آجل · ☑ «من غير رقم إلكتروني» (فواتير البيع بس) · ☑ الصرف الوهمي ·
  ☑ المسودات · البحث. الأصناف الخدمية داخلة.
* **الشبكة:** قراية بس من غير قفل · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY) · السطور بصفحات.
* صلاحيات لوحدها: ``rep.sales_report.view`` · ``.export``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from itertools import chain
from typing import Any

from app.database.db import Database, get_db
from app.security.session import SESSION
from app.repositories.sales_report_repository import SalesReportRepository
from app.services.errors import BusinessError
from app.services.general_ledger_service import last_two_months
from app.services.permission_service import PermissionService
from app.services.purchase_report_service import PurchaseReportService

PERM = "rep.sales_report"
PAGE_SIZE = 200                 # رسم الصفحة سريع — الإجماليات والطباعة والتصدير على كل السطور (2026-12-22)
ZERO = Decimal("0")
DOC_KINDS = {"sale": "مبيعات", "return": "مرتجعات", "fake": "صرف وهمي"}
BUCKETS = ("sale", "return", "fake")
STOCK_KINDS = {"invoice": "فاتورة", "statement": "بيان"}
PAY_KINDS = {"credit": "آجل", "cash": "نقدي"}
SOURCE_TYPES = {"sale": "sales_invoice", "return": "sales_return", "fake": "fake_dispatch"}
MONEY = ("discount", "net", "vat", "total", "cost", "profit")


def _money(x: Any) -> Decimal:
    return Decimal(x or 0)


class SalesReportService:
    PERM = PERM
    SHOW_COST = "sales.sales_invoices.show_cost"

    @classmethod
    def can_show_cost(cls) -> bool:
        return SESSION.can(cls.SHOW_COST)

    def __init__(self, db: Database | None = None, repository: SalesReportRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or SalesReportRepository(self.db)

    # ---- الاختيارات --------------------------------------------------------------
    def _view(self) -> None:
        PermissionService.require(f"{PERM}.view")

    def customers(self, customer_id: int | None = None) -> list[dict[str, Any]]:
        """خانة العميل: كلهم (وقت البحث بس) أو واحد."""
        self._view()
        return self.repository.customers(customer_id=customer_id)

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

    _subtree = staticmethod(PurchaseReportService._subtree)

    # ---- التقرير -----------------------------------------------------------------
    def report(self, date_from: dt.date | None = None, date_to: dt.date | None = None, *,
               customer_id: int | None = None, item_id: int | None = None, category_id: int | None = None,
               warehouse_id: int | None = None, project_id: int | None = None, doc_kind: str | None = None,
               stock_kind: str | None = None, pay_kind: str | None = None, no_e_invoice: bool = False,
               include_fake: bool = False, include_drafts: bool = False, search: str = "", page: int = 1,
               page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """التقرير (صفحة واحدة من السطور) في لقطة واحدة من القاعدة.

        بيرجّع: ``sale`` / ``return`` / ``fake`` (لكل واحد: docs · lines · discount · net · vat · total · cost ·
        profit) · الصافي (``sale`` + ``return`` — الوهمي اللي من غير تأثير برّه) · ``lines`` · الصفحات و``rows`` = صفوف
        العرض بالترتيب، كل صف ``kind`` واحد من: line · total_sale · total_return · grand · total_fake.
        ``page_size=None`` = كله.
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
            "party": pick(customer_id), "item": pick(item_id), "cats": None, "wh": pick(warehouse_id),
            "prj": pick(project_id), "kind": doc_kind or None, "sk": stock_kind or None, "pk": pay_kind or None,
            "noe": bool(no_e_invoice), "fake": bool(include_fake), "q": search}
        with self.db.atomic() as tx:
            # لقطة واحدة: الإجماليات والسطور من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            # خطة تنفيذ على قد الفلاتر المطلوبة كل مرة (بعد كذا استخدام القاعدة بتتحول لخطة عامة محفوظة أبطأ).
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            if category_id:
                params["cats"] = self._subtree(self.repository.categories(tx), int(category_id))
            customer = None
            if params["party"]:
                customer = next(iter(self.repository.customers(tx, params["party"])), None)
                if customer is None:
                    raise BusinessError("العميل ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
            params = self.repository.with_search(params, tx)
            buckets, days = self.repository.totals(params, tx)
            total_rows = sum(days.values())
            page = max(1, int(page))
            if not page_size or (page - 1) * page_size >= total_rows:   # الصفحة اتشالت (الفلتر قلّل) ← أول صفحة
                page = 1
            lines = self.repository.lines(params, days, page_size, (page - 1) * page_size if page_size else 0, tx)
        pages = max(1, -(-total_rows // page_size)) if page_size else 1
        result: dict[str, Any] = {
            "date_from": date_from, "date_to": date_to, "customer": customer, "is_all": customer is None,
            "doc_kind": doc_kind or None, "include_drafts": include_drafts, "include_fake": bool(include_fake),
            "no_e_invoice": bool(no_e_invoice), "search": search, "page": page, "pages": pages, "lines": total_rows,
            "filtered": bool(item_id or category_id or warehouse_id or project_id or stock_kind or pay_kind
                             or no_e_invoice or search)}
        for bucket in BUCKETS:
            k = buckets.get(bucket, {})
            data = {"docs": int(k.get("docs") or 0), "lines": int(k.get("lines") or 0),
                    **{m: _money(k.get(m)) for m in MONEY if m != "profit"}}
            data["profit"] = _money(k.get("costed_net")) - data["cost"]
            if bucket == "fake":                                  # كمية بس — مالوش تكلفة ولا ربح
                data["cost"] = data["profit"] = None
            result[bucket] = data
        for m in MONEY:
            result[m] = result["sale"][m] + result["return"][m]
        result["docs"] = result["sale"]["docs"] + result["return"]["docs"]
        result["counted_lines"] = result["sale"]["lines"] + result["return"]["lines"]
        result["rows"] = self._rows(result, lines, last_page=page == pages)
        if not self.can_show_cost():
            for record in chain((result, result["sale"], result["return"]), result["rows"]):
                record["cost"] = record["profit"] = None
        return result

    # ---- صفوف العرض ---------------------------------------------------------------
    @staticmethod
    def _rows(result: dict, lines: list[dict], last_page: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = [{"id": n, "kind": "line", **_line(ln)} for n, ln in enumerate(lines, start=1)]
        if not last_page or not result["lines"]:
            return rows

        def add(kind: str, label: str, data: dict) -> None:
            rows.append({"id": len(rows) + 1, "kind": kind, "label": label, **{m: data[m] for m in MONEY}})

        sale, ret, fake = result["sale"], result["return"], result["fake"]
        if sale["lines"] and ret["lines"]:
            add("total_sale", f"إجمالي المبيعات ({sale['docs']:,} مستند · {sale['lines']:,} سطر)", sale)
            add("total_return", f"إجمالي المرتجعات ({ret['docs']:,} مرتجع · {ret['lines']:,} سطر)", ret)
        if result["counted_lines"]:
            label = "صافي المبيعات" if sale["lines"] else "إجمالي المرتجعات"
            add("grand", f"{label} — {result['docs']:,} مستند · {result['counted_lines']:,} سطر", result)
        if fake["lines"]:
            add("total_fake", f"الصرف الوهمي من غير تأثير ({fake['docs']:,} إذن · {fake['lines']:,} سطر) — "
                              "مش داخل في الصافي", fake)
        return rows


def _line(ln: dict[str, Any]) -> dict[str, Any]:
    kind = ln["doc_kind"]
    draft = ln["status"] == "draft"
    doc_no = ln["doc_no"] or f"مسودة {ln['draft_no']}"
    item = ln["item_name"]
    counted = ln["bucket"] != "fake"
    if kind == "return":
        note = " · ".join(x for x in (ln.get("reason"), f"من {ln['source_no']}" if ln.get("source_no") else "") if x)
        item_text = f"{item}  (مرتجع{' — ' + note if note else ''})"
    elif kind == "fake":
        note = "مأثّر على الحسابات" if counted else "كمية بس"
        if ln.get("source_no"):
            note += f" · اتحوّل لـ {ln['source_no']}"
        item_text = f"{item}  (صرف وهمي — {note})"
    else:
        item_text = item
    fc = ""
    if ln["currency_code"] != "EGP":
        fc = f"{Decimal(ln['total_fc']):,.2f} {ln['currency_code']} × {Decimal(ln['fx_rate']).normalize():f}"
    cost = None if ln.get("line_cost") is None else Decimal(ln["line_cost"])
    net = _money(ln["net"])
    return {
        "doc_date": ln["doc_date"], "doc_no": doc_no, "doc_kind": kind, "doc_id": int(ln["doc_id"]),
        "source_type": SOURCE_TYPES[kind], "is_draft": draft, "is_return": kind == "return",
        "is_fake": kind == "fake", "counted": counted,
        "customer": ln["customer_name"], "customer_id": int(ln["customer_id"]), "ref_no": ln.get("ref_no") or "",
        "item": item_text, "item_name": item, "item_code": ln["item_code"], "item_id": int(ln["item_id"]),
        "is_service": bool(ln["is_service"]), "unit": ln["unit_name"], "qty": Decimal(ln["qty"]),
        "price": Decimal(ln["price"]), "discount": _money(ln["discount"]), "net": net,
        "vat": _money(ln["vat"]), "total": _money(ln["total"]),
        "cost": cost, "profit": None if cost is None else net - cost,
        "project": ln.get("project_code") or "", "project_name": ln.get("project_name") or "",
        "warehouse": ln.get("warehouse_name") or "", "stock_kind": STOCK_KINDS.get(ln["stock_kind"], ""),
        "goods_kind": "" if ln["is_service"] else STOCK_KINDS.get(ln["goods_kind"], ""),
        "pay_kind": PAY_KINDS.get(ln["pay_kind"], ""), "e_invoice_no": ln.get("e_invoice_no") or "",
        "reason": ln.get("reason") or "", "source_no": ln.get("source_no") or "", "fc": fc,
        "currency_code": ln["currency_code"]}
