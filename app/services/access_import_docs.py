"""نقل مستندات الأكسس (المرحلة 11 — قرارات المستخدم 2026-12-10: «كل الحركات من 2024» · «زي الأكسس بالظبط من غير
ضريبة» · التواريخ الغلط (2028–2031) ← نفس اليوم والشهر في 2026 · إقفال 2024 و2025 بعد النقل).

المستندات بتتنقل **بالترتيب الزمني كلها مع بعض** (عشان الشراء يدخل قبل البيع منه): في نفس اليوم المشتريات ←
مرتجع المبيعات ← المبيعات ← مرتجع المشتريات، وكل مستند **من خلال خدمته** (مسودة + ترحيل = نفس القيد وحركة المخزون
اللي الشاشة بتعملها) في transaction لوحده بيتعلّم بـ ``access_id`` ← لو النقل وقف أو اتشغّل تاني بيكمّل من مكانه.

* **من غير ضريبة**: السطور من غير كود ضريبة و«الأسعار شاملة» مقفولة ← الإجمالي = مجموع الأصناف زي الأكسس.
* **تكلفة كل سطر بيع ومرتجع من الأكسس نفسه** (``price5``) — زي ما هي؛ مطابقتها مع أسعار الشراء في المرحلة 6 من
  خطة البيع بسعر التكلفة المختار.
* **نوع المخزون على السطر في الأكسس** (فاتورة / بيان) ← مستند لكل نوع (``access_id`` + ``stock_kind``).
* السطر بسعر سالب (خصم) ← «خصم الفاتورة» · السطر بكمية صفر أو سالبة ← بيتشال ويتكتب في التقرير ·
  مستند مجموعه صفر أو سالب ← مابيتنقلش ويتكتب في التقرير.
* السطر على صنف اتمسح من جدول الأصناف في الأكسس **بيتساب برّه زي الأكسس** (كشوف الأكسس كانت بتسيبه — رد المستخدم
  2026-12-10) ويتكتب في التقرير · الصنف الموقوف بيتنشّط جوه transaction المستند بس ويرجع موقوف.
* المشتريات «الوهمي» ← المخزن الرئيسي (البرنامج مابيشتريش على الوهمي) · كله بالجنيه · النقدي من «الخزينة الرئيسية».
* أمر التوريد: بيتربط لو عميله نفس عميل الفاتورة (أو من غير عميل) — غير كده بيتشال ويتكتب في التقرير.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

from app.database.db import Database, get_db
from app.repositories.access_docs_repository import AccessDocsRepository
from app.services.brand_service import clean_name

LAST_YEAR = 2026
KIND = {"فاتورة": "invoice", "فاتورة0": "invoice", "بيان": "statement"}
ORDER = {"purchase": 0, "sales_return": 1, "sales": 2, "purchase_return": 3}
TABLE = {"purchase": "purch.purchase_invoices", "purchase_return": "purch.purchase_returns",
         "sales": "sales.sales_invoices", "sales_return": "sales.sales_returns"}
LABEL = {"purchase": "مشتريات", "purchase_return": "مرتجع مشتريات", "sales": "إذن صرف", "sales_return": "مرتجع صرف"}
CENT = Decimal("0.01")


def read_access_docs(path: str) -> dict[str, list[dict[str, Any]]]:
    """يقرا رؤوس وسطور المشتريات والمبيعات ومرتجعاتهم من الأكسس (قراية بس)."""
    import pyodbc  # noqa: PLC0415 - مطلوب للنقل بس

    conn = pyodbc.connect(f"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};ReadOnly=1")
    try:
        cur = conn.cursor()

        def rows(sql: str, names: dict[str, str]) -> list[dict[str, Any]]:
            cur.execute(sql)
            cols = [names.get(c[0], c[0]) for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        def docs(head_sql: str, head_names: dict[str, str], line_sql: str, line_names: dict[str, str]) -> list[dict]:
            heads = rows(head_sql, head_names)
            lines: dict[int, list[dict]] = defaultdict(list)
            for ln in rows(line_sql, line_names):
                if ln["inv_id"] is not None:
                    lines[int(ln["inv_id"])].append(ln)
            for h in heads:
                h["lines"] = lines.get(int(h["id"]), [])
            return heads

        lines_cols = {"quantity": "qty", "price": "unit_price", "type123": "kind"}
        return {
            "purchase": docs("SELECT id, inv_date, res_id, op_type1, type123, YADNUMBER, NumberDak, notes "
                             "FROM purchaseHead", {"res_id": "party_id", "type123": "kind", "YADNUMBER": "project",
                                                   "NumberDak": "e_invoice"},
                             "SELECT id, inv_id, code_id, quantity, price, type123 FROM purchaseData",
                             {**lines_cols, "code_id": "item_id"}),
            "purchase_return": docs("SELECT id, inv_date, REs_id, op_type1, type123, YADNUMBER, notes "
                                    "FROM PurchaseHead2", {"REs_id": "party_id", "type123": "kind",
                                                           "YADNUMBER": "project"},
                                    "SELECT id, inv_id, item_id, quantity, price, price5, type123 FROM Purchasedata2",
                                    {**lines_cols, "price5": "cost"}),
            "sales": docs("SELECT id, inv_date, cus_id, op_type1, type124, YADNUMBER, NumberDak, Empid, notes "
                          "FROM sallesHead", {"cus_id": "party_id", "type124": "kind", "YADNUMBER": "project",
                                              "NumberDak": "e_invoice", "Empid": "employee"},
                          "SELECT id, inv_id, item_id, quantity, price, price5, type123 FROM Sallesdata",
                          {**lines_cols, "price5": "cost"}),
            "sales_return": docs("SELECT id, inv_date, cus_id, op_type1, type123, YADNUMBER, notes "
                                 "FROM sallesHead1", {"cus_id": "party_id", "type123": "kind",
                                                      "YADNUMBER": "project"},
                                 "SELECT id, inv_id, item_id, quantity, price, price5, type123 FROM Sallesdata1",
                                 {**lines_cols, "price5": "cost"}),
        }
    finally:
        conn.close()


def fix_date(value: Any) -> tuple[dt.date | None, bool]:
    """التاريخ الغلط بعد 2026 ← نفس اليوم والشهر في 2026 (رد المستخدم)."""
    if value is None:
        return None, False
    day = value.date() if isinstance(value, dt.datetime) else value
    if day.year > LAST_YEAR:
        return day.replace(year=LAST_YEAR), True
    return day, False


def as_int(value: Any) -> int | None:
    """رقم من الأكسس (ممكن يبقى نص زي نص في خانة أمر التوريد) ← None لو مش رقم."""
    try:
        return int(str(value).strip().split(".")[0]) if value not in (None, "") else None
    except ValueError:
        return None


def money(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class DocsReport:
    posted: dict[str, int] = field(default_factory=dict)          # مستندات البرنامج لكل نوع
    access_docs: dict[str, int] = field(default_factory=dict)     # مستندات الأكسس اللي اتنقلت
    skipped_done: int = 0
    split: int = 0
    years_created: list[str] = field(default_factory=list)
    deleted_items: list[int] = field(default_factory=list)
    redated: list[str] = field(default_factory=list)
    dropped_lines: list[str] = field(default_factory=list)
    not_imported: list[str] = field(default_factory=list)
    project_dropped: list[str] = field(default_factory=list)
    discounts: int = 0

    def lines(self) -> list[str]:
        out = ["اتنقل: " + " · ".join(f"{LABEL[k]} {self.access_docs.get(k, 0)} (مستندات {self.posted.get(k, 0)})"
                                      for k in ORDER)]
        if self.skipped_done:
            out.append(f"اتعدّوا (اتنقلوا قبل كده): {self.skipped_done}")
        if self.years_created:
            out.append("سنين مالية اتعملت: " + " · ".join(self.years_created))
        out.append(f"مستندات اتقسمت فاتورة + بيان: {self.split} · خصم من سطور سالبة: {self.discounts}")
        out.append(f"أصناف ممسوحة من الأكسس (سطورها اتسابت برّه زي الأكسس): {len(self.deleted_items)}")
        for title, items in (("تواريخ اتصلّحت لـ 2026", self.redated), ("سطور اتشالت", self.dropped_lines),
                             ("مااتنقلش", self.not_imported), ("أمر توريد اتشال (عميل تاني)", self.project_dropped)):
            if items:
                out.append(f"{title}: {len(items)} — " + " · ".join(items[:15]) + (" …" if len(items) > 15 else ""))
        return out


class AccessDocsImport:
    def __init__(self, db: Database | None = None, repository: AccessDocsRepository | None = None,
                 progress: Callable[[str], None] | None = None) -> None:
        from app.services.purchase_invoice_service import PurchaseInvoiceService  # noqa: PLC0415
        from app.services.purchase_return_service import PurchaseReturnService  # noqa: PLC0415
        from app.services.sales_invoice_service import SalesInvoiceService  # noqa: PLC0415
        from app.services.sales_return_service import SalesReturnService  # noqa: PLC0415

        self.db = db or get_db()
        self.repo = repository or AccessDocsRepository()
        self.progress = progress or (lambda _m: None)
        self.services = {"purchase": PurchaseInvoiceService(self.db), "purchase_return": PurchaseReturnService(self.db),
                         "sales": SalesInvoiceService(self.db), "sales_return": SalesReturnService(self.db)}

    # ------------------------------------------------------------------ التجهيز
    def _prepare(self, data: dict[str, list[dict]], report: DocsReport) -> None:
        years: set[int] = set()
        used_items: set[int] = set()
        for kind, docs in data.items():
            for d in docs:
                day, _ = fix_date(d.get("inv_date"))
                if day:
                    years.add(day.year)
                used_items.update(int(ln["item_id"]) for ln in d["lines"] if ln.get("item_id") is not None)
        with self.db.atomic() as tx:
            have = self.repo.year_codes(tx)
            for y in sorted(years, reverse=True):          # من الأحدث للأقدم: كل سنة جنب اللي بعدها (من غير فجوة)
                if str(y) not in have:
                    self.repo.insert_year(tx, y)
                    report.years_created.append(str(y))
            items = self.repo.item_access_map(tx)
            report.deleted_items = sorted(used_items - set(items))      # أصناف ممسوحة من الأكسس (سطورها برّه)

    # ------------------------------------------------------------------ المستند
    def _build(self, kind: str, d: dict, ctx: dict, report: DocsReport) -> list[tuple[str, dict, list[int]]]:
        """مستند أكسس ← [(نوع المخزون، data للخدمة، الأصناف)] — أو [] لو مايتنقلش (والسبب في التقرير)."""
        ref = f"{LABEL[kind]} {d['id']}"
        day, redated = fix_date(d.get("inv_date"))
        if day is None:
            report.not_imported.append(f"{ref} (من غير تاريخ)")
            return []
        if redated:
            report.redated.append(f"{ref} ({d['inv_date']:%Y-%m-%d} ← {day})")
        purchase_side = kind in ("purchase", "purchase_return")
        parties = ctx["suppliers" if purchase_side else "customers"]
        pid = as_int(d.get("party_id"))
        party = parties.get(pid) if pid is not None else None
        if party is None:
            report.not_imported.append(f"{ref} (الطرف {pid} مش موجود)")
            return []
        groups: dict[str, list[dict]] = defaultdict(list)
        discounts: dict[str, Decimal] = defaultdict(Decimal)
        head_kind = KIND.get(clean_name(d.get("kind")), "invoice")
        for ln in d["lines"]:
            qty = Decimal(str(ln.get("qty") or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            price = Decimal(str(ln.get("unit_price") or 0)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            item = ctx["items"].get(int(ln["item_id"])) if ln.get("item_id") is not None else None
            line_kind = KIND.get(clean_name(ln.get("kind")), head_kind)
            if item is None or qty <= 0:
                report.dropped_lines.append(f"{ref} سطر {ln['id']} ({'كمية ' + str(qty) if item else 'صنف ممسوح'})")
                continue
            if price < 0:
                discounts[line_kind] += money(-price * qty)
                continue
            row = {"item_id": item, "qty": str(qty), "unit_price": str(price)}
            if ln.get("cost") is not None:                          # price5: المبيعات والمرتجعين
                row["layer_cost" if kind == "sales" else "unit_cost"] = Decimal(str(ln["cost"])).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            groups[line_kind].append(row)
        if not groups:
            report.not_imported.append(f"{ref} (مفيش أصناف)")
            return []
        if len(groups) > 1:
            report.split += 1
        cash = clean_name(d.get("op_type1")) == "نقدى"
        project = None
        if as_int(d.get("project")) in ctx["projects"]:
            project, owner = ctx["projects"][as_int(d["project"])]
            if not purchase_side and owner is not None and owner != party:
                report.project_dropped.append(ref)
                project = None
        note = clean_name(d.get("notes"))
        desc = (f"من الأكسس — {ref}" + (f" — {note}" if note else ""))[:500]
        out = []
        for stock_kind, lines in groups.items():
            gross = sum(Decimal(x["qty"]) * Decimal(x["unit_price"]) for x in lines)
            disc = discounts.pop(stock_kind, Decimal(0))
            if disc and kind in ("purchase", "sales") and disc >= money(gross):
                report.not_imported.append(f"{ref} {stock_kind} (الخصم ≥ المجموع)")
                continue
            date_key = "return_date" if kind.endswith("return") else "invoice_date"
            data = {date_key: day, "warehouse_id": ctx["warehouse"], "currency_code": "EGP", "stock_kind": stock_kind,
                    "pay_kind": "cash" if cash else "credit", "source_kind": "treasury", "treasury_id": ctx["treasury"],
                    "project_id": project, "description": desc,
                    "lines": [{**x, "tax_code_id": None} for x in lines]}
            data["supplier_id" if purchase_side else "customer_id"] = party
            if kind in ("purchase", "sales"):
                data["due_date"] = day
                data["prices_include_vat"] = False
                if d.get("e_invoice") not in (None, "", 0):
                    data["e_invoice_no"] = str(d["e_invoice"]).strip()[:60] or None
                if disc:
                    data["discount_amount"] = str(disc)
                    report.discounts += 1
            if kind == "sales" and d.get("employee") is not None:
                data["employee_id"] = ctx["employees"].get(int(d["employee"]))
            out.append((stock_kind, data, [x["item_id"] for x in lines]))
        for stock_kind, disc in discounts.items():           # خصم على نوع مالوش أصناف ← مايتنقلش
            report.not_imported.append(f"{ref} خصم {disc} على «{stock_kind}» من غير أصناف")
        return out

    def run(self, data: dict[str, list[dict]]) -> DocsReport:
        report = DocsReport()
        self._prepare(data, report)
        with self.db.atomic() as tx:
            ctx = {"items": self.repo.item_access_map(tx), "customers": self.repo.access_map(tx, "party.customers"),
                   "suppliers": self.repo.access_map(tx, "party.suppliers"),
                   "employees": self.repo.access_map(tx, "party.employees"),
                   "projects": self.repo.project_customers(tx), "warehouse": self.repo.main_warehouse(tx),
                   "treasury": self.repo.main_treasury(tx)}
            done = {k: self.repo.done_docs(tx, TABLE[k]) for k in ORDER}
            inactive = self.repo.inactive_items(tx)
        queue = []
        for kind, docs in data.items():
            for d in docs:
                day, _ = fix_date(d.get("inv_date"))
                queue.append((day or dt.date.min, ORDER[kind], int(d["id"]), kind, d))
        queue.sort(key=lambda q: q[:3])
        total = len(queue)
        for n, (_day, _o, aid, kind, d) in enumerate(queue, start=1):
            built = self._build(kind, d, ctx, report)
            todo = [b for b in built if (aid, b[0]) not in done[kind]]
            if built and not todo:
                report.skipped_done += 1
                continue
            for stock_kind, payload, items in todo:
                wake = sorted(set(items) & inactive)
                try:
                    with self.db.atomic() as tx:
                        self.repo.set_items_active(tx, wake, True)
                        service = self.services[kind]
                        doc_id = service.save_draft(None, payload)
                        self.repo.set_doc_access_id(tx, TABLE[kind], doc_id, aid)    # المرحّل مايتعدّلش
                        service.post(doc_id)
                        self.repo.set_items_active(tx, wake, False)
                except Exception as exc:
                    raise RuntimeError(f"{LABEL[kind]} {aid} ({stock_kind}) بتاريخ {_day}: {exc}") from exc
                report.posted[kind] = report.posted.get(kind, 0) + 1
            if todo:
                report.access_docs[kind] = report.access_docs.get(kind, 0) + 1
            if n % 200 == 0:
                self.progress(f"{n:,} / {total:,}")
        return report
