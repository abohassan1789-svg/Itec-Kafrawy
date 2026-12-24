"""نقل مستندات الأكسس (المرحلة 11 — قرارات المستخدم 2026-12-10: «كل الحركات من 2024» · «زي الأكسس بالظبط من غير
ضريبة» · التواريخ الغلط (2028–2031) ← نفس اليوم والشهر في 2026 · إقفال 2024 و2025 بعد النقل).

المستندات بتتنقل **بالترتيب الزمني كلها مع بعض** (عشان الشراء يدخل قبل البيع منه): في نفس اليوم المشتريات ←
مرتجع المبيعات ← المبيعات ← مرتجع المشتريات، وكل مستند **من خلال خدمته** (مسودة + ترحيل = نفس القيد وحركة المخزون
اللي الشاشة بتعملها) في transaction لوحده بيتعلّم بـ ``access_id`` ← لو النقل وقف أو اتشغّل تاني بيكمّل من مكانه.

* **من غير ضريبة**: السطور من غير كود ضريبة و«الأسعار شاملة» مقفولة ← الإجمالي = مجموع الأصناف زي الأكسس.
* **تكلفة كل سطر بيع ومرتجع من الأكسس نفسه** (``price5``) متطابقة مع تكلفة الشراء في البرنامج (``CostMatcher``)، واللي
  مالوش سعر قريب بيفضل زي ما هو ويتكتب في التقرير. سطر من غير ``price5`` ← النقل بيقف قبل ما يكتب أي حاجة.
* **نوع البضاعة زي رصيد الأكسس («Q-store») بالظبط:** البيع = نوع **السطر**، فالفاتورة المختلطة مستند واحد ونوعها (للضريبة)
  نوع الرأس · الشراء = نوع **الرأس** (الأكسس بيتجاهل نوع السطر) · مرتجع البيع = نوع السطر، والسطر اللي اتباع «بيان» على
  فاتورة «فاتورة» الأكسس بيرجّعه لرصيد «فاتورة» (تسويات الجرد اتعملت على الرصيد ده) · مرتجع الشراء = نوع السطر.
* السطر بسعر سالب (خصم) ← «خصم الفاتورة» · السطر بكمية صفر أو سالبة ← بيتشال ويتكتب في التقرير ·
  مستند مجموعه صفر أو سالب ← مابيتنقلش ويتكتب في التقرير.
* السطر على صنف اتمسح من جدول الأصناف في الأكسس **بيتساب برّه زي الأكسس** (كشوف الأكسس كانت بتسيبه — رد المستخدم
  2026-12-10) ويتكتب في التقرير · الصنف الموقوف بيتنشّط جوه transaction المستند بس ويرجع موقوف.
* المشتريات «الوهمي» ← المخزن الرئيسي (البرنامج مابيشتريش على الوهمي) · كله بالجنيه · النقدي من «الخزينة الرئيسية».
* أمر التوريد: بيتربط لو عميله نفس عميل الفاتورة (أو من غير عميل) — غير كده بيتشال ويتكتب في التقرير.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

from app.database.db import Database, get_db
from app.repositories.access_docs_repository import AccessDocsRepository
from app.services.access_cost_match import HOW, UNMATCHED, CostMatcher
from app.services.brand_service import clean_name
from app.services.purchase_invoice_service import calculate as purchase_calculate

LAST_YEAR = 2026
KIND = {"فاتورة": "invoice", "فاتورة0": "invoice", "بيان": "statement"}
ORDER = {"purchase": 0, "sales_return": 1, "sales": 2, "purchase_return": 3}
TABLE = {"purchase": "purch.purchase_invoices", "purchase_return": "purch.purchase_returns",
         "sales": "sales.sales_invoices", "sales_return": "sales.sales_returns"}
LABEL = {"purchase": "مشتريات", "purchase_return": "مرتجع مشتريات", "sales": "إذن صرف", "sales_return": "مرتجع صرف"}
CENT = Decimal("0.01")
Q4 = Decimal("0.0001")
Q6 = Decimal("0.000001")
MAIN_STORE = "رئيسى"
# تاريخ غلط في الأكسس المستخدم حدّد الصح ليه (رد 2026-12-24: قاعدة «نفس اليوم في 2026» كانت هتحطه قبل أول فاتورة للعميل)
DATE_FIXES = {("sales_return", 193): dt.datetime(2026, 12, 15)}
ACCOUNT_CLOSE = "تقفيل حساب"        # سطر شراء بسعر سالب على الصنف ده = تسوية رصيد مورد مش خصم (``AccessAccountClose``)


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

        closing = {int(r[0]) for r in cur.execute("SELECT id, matrialname FROM pruduct").fetchall()
                   if clean_name(r[1]) == ACCOUNT_CLOSE}
        lines_cols = {"quantity": "qty", "price": "unit_price", "type123": "kind"}
        data = {
            "purchase": docs("SELECT id, inv_date, res_id, op_type1, type123, YADNUMBER, NumberDak, notes, Raassy "
                             "FROM purchaseHead", {"res_id": "party_id", "type123": "kind", "YADNUMBER": "project",
                                                   "NumberDak": "e_invoice", "Raassy": "store"},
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
                                 "SELECT id, inv_id, item_id, quantity, price, price5, type123, type124 "
                                 "FROM Sallesdata1", {**lines_cols, "price5": "cost", "type124": "bill_kind"}),
        }
        for (kind, doc_id), day in DATE_FIXES.items():
            for d in data[kind]:
                if d["id"] == doc_id and d["inv_date"] and d["inv_date"].year > LAST_YEAR:
                    d["inv_date"] = day
        for d in data["purchase"]:
            for ln in d["lines"]:
                ln["account_close"] = ln["item_id"] in closing and (ln["unit_price"] or 0) < 0
        return data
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


def exact(value: Any, step: Decimal) -> Decimal:
    return Decimal(str(value or 0)).quantize(step, rounding=ROUND_HALF_UP)


def kind_of(value: Any) -> str | None:
    return KIND.get(clean_name(value))


@dataclass(frozen=True)
class StockTrace:
    """سطر أكسس: رصيده في «Q-store» (النوع · السعر · الكمية ±) وفي البرنامج (النوع · التكلفة · الكمية ±). الكمية صفر = الجهة دي
    مابتحسبوش. ``how`` = طريقة مطابقة السعر أو سبب إن السطر مااتحركش."""

    ref: str
    line: int
    item: int                            # رقم الصنف في الأكسس
    access: tuple[str | None, Decimal, Decimal]
    program: tuple[str, Decimal, Decimal]
    how: str


def _q_store(kind: str, d: dict, ln: dict) -> tuple[str | None, Decimal, Decimal]:
    """السطر زي ما استعلام الأكسس «q05» بيحسبه: (النوع · السعر · الكمية ±)."""
    qty = exact(ln.get("qty"), Q4)
    if kind == "purchase":
        counted = clean_name(d.get("store", MAIN_STORE)) == MAIN_STORE
        return kind_of(d.get("kind")), exact(ln.get("unit_price"), Q6), qty if counted else Decimal(0)
    own, cost = kind_of(ln.get("kind")), exact(ln.get("cost"), Q6)
    if kind != "sales_return":
        return own, cost, -qty
    bill = kind_of(ln["bill_kind"]) if "bill_kind" in ln else own
    counted = bill == "invoice" and own is not None or bill == own == "statement"
    return bill if counted else own, cost, qty if counted else Decimal(0)


def _line_kind(kind: str, head: str | None, ln: dict) -> str:
    """رصيد «فاتورة» ولا «بيان» اللي السطر بيتحرك عليه (شرح فوق)."""
    if kind == "purchase":
        return head or "invoice"
    own = kind_of(ln.get("kind"))
    if kind == "sales_return" and "invoice" in (own, kind_of(ln.get("bill_kind"))):
        return "invoice"
    return own or head or "invoice"


@dataclass
class DocsReport:
    posted: dict[str, int] = field(default_factory=dict)          # مستندات البرنامج لكل نوع
    access_docs: dict[str, int] = field(default_factory=dict)     # مستندات الأكسس اللي اتنقلت
    skipped_done: int = 0
    mixed: int = 0                                                # مستند واحد فيه سطور «فاتورة» وسطور «بيان»
    costs: Counter = field(default_factory=Counter)               # طريقة مطابقة التكلفة ← عدد السطور
    unmatched: list[str] = field(default_factory=list)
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
        out.append(f"مستندات فيها فاتورة + بيان مع بعض: {self.mixed} · خصم من سطور سالبة: {self.discounts}")
        out.append("تكلفة السطور: " + " · ".join(f"{HOW[k]} {self.costs[k]}" for k in HOW))
        out.append(f"أصناف ممسوحة من الأكسس (سطورها اتسابت برّه زي الأكسس): {len(self.deleted_items)}")
        for title, items in (("تواريخ اتصلّحت لـ 2026", self.redated), ("سطور اتشالت", self.dropped_lines),
                             ("مااتنقلش", self.not_imported), ("أمر توريد اتشال (عميل تاني)", self.project_dropped),
                             ("تكلفة مالهاش سعر شراء (اتنقلت زي ما هي)", self.unmatched)):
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
    def _document(self, kind: str, d: dict, ctx: dict, report: DocsReport,
                  matcher: CostMatcher) -> tuple[list[tuple[str, dict, list[int]]], list[StockTrace]]:
        """مستند أكسس ← [(نوع المستند، data للخدمة، الأصناف)] — أو [] لو مايتنقلش (والسبب في التقرير) — وأثر كل سطر."""
        ref = f"{LABEL[kind]} {d['id']}"
        head = kind_of(d.get("kind"))
        known = [ln for ln in d["lines"] if ln.get("item_id") is not None and int(ln["item_id"]) in ctx["items"]]

        def trace(ln: dict, how: str, cost: Decimal | None = None, qty: Decimal = Decimal(0)) -> StockTrace:
            access = _q_store(kind, d, ln)
            return StockTrace(ref, int(ln["id"]), int(ln["item_id"]), access,
                              (_line_kind(kind, head, ln), access[1] if cost is None else cost, qty), how)

        def skip(why: str) -> tuple[list, list[StockTrace]]:
            report.not_imported.append(f"{ref} ({why})")
            return [], [trace(ln, "not_imported") for ln in known]

        day, redated = fix_date(d.get("inv_date"))
        if day is None:
            return skip("من غير تاريخ")
        if redated:
            report.redated.append(f"{ref} ({d['inv_date']:%Y-%m-%d} ← {day})")
        purchase_side = kind in ("purchase", "purchase_return")
        parties = ctx["suppliers" if purchase_side else "customers"]
        pid = as_int(d.get("party_id"))
        party = parties.get(pid) if pid is not None else None
        if party is None:
            return skip(f"الطرف {pid} مش موجود")
        traces: list[StockTrace] = []
        groups: dict[str, list[tuple[dict, dict]]] = defaultdict(list)      # نوع المستند ← [(سطر الخدمة، سطر الأكسس)]
        discounts: dict[str, Decimal] = defaultdict(Decimal)
        for ln in d["lines"]:
            qty, price = exact(ln.get("qty"), Q4), exact(ln.get("unit_price"), Q6)
            item = ctx["items"].get(int(ln["item_id"])) if ln.get("item_id") is not None else None
            if item is None or qty <= 0:
                report.dropped_lines.append(f"{ref} سطر {ln['id']} ({'كمية ' + str(qty) if item else 'صنف ممسوح'})")
                if item is not None:
                    traces.append(trace(ln, "dropped"))
                continue
            line_kind = _line_kind(kind, head, ln)
            group = line_kind if purchase_side else ""        # المبيعات ومرتجعها: النوع على السطر ← مستند واحد
            if ln.get("account_close"):
                traces.append(trace(ln, "account_close"))
                continue
            if price < 0:
                discounts[group] += money(-price * qty)
                traces.append(trace(ln, "discount_line"))
                continue
            groups[group].append(({"item_id": item, "qty": str(qty), "unit_price": str(price),
                                   "stock_kind": line_kind}, ln))
        if not groups:
            report.not_imported.append(f"{ref} (مفيش أصناف)")
            return [], traces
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
        for group, pairs in groups.items():
            lines = [row for row, _ln in pairs]
            gross = sum(Decimal(x["qty"]) * Decimal(x["unit_price"]) for x in lines)
            disc = discounts.pop(group, Decimal(0))
            if disc and kind in ("purchase", "sales") and disc >= money(gross):
                report.not_imported.append(f"{ref} {group} (الخصم ≥ المجموع)".replace("  ", " "))
                traces += [trace(ln, "not_imported") for _row, ln in pairs]
                continue
            line_kinds = {x["stock_kind"] for x in lines}
            stock_kind = group or self._bill_kind(kind, head, [ln for _row, ln in pairs], line_kinds)
            report.mixed += len(line_kinds) > 1
            traces += self._costs(kind, d, pairs, disc, matcher, trace)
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
        for group, disc in discounts.items():                 # خصم على نوع مالوش أصناف ← مايتنقلش
            report.not_imported.append(f"{ref} خصم {disc} على «{group}» من غير أصناف")
        return out, traces

    @staticmethod
    def _bill_kind(kind: str, head: str | None, lines: list[dict], line_kinds: set[str]) -> str:
        """نوع المستند نفسه (للضريبة والتقارير): الرأس ← ولو فاضي: نوع فاتورة البيع اللي على سطور المرتجع ← نوع السطور."""
        if head is None and kind == "sales_return":
            bills = {kind_of(ln.get("bill_kind")) for ln in lines} - {None}
            head = bills.pop() if len(bills) == 1 else None
        return head or (next(iter(line_kinds)) if len(line_kinds) == 1 else "invoice")

    @staticmethod
    def _costs(kind: str, d: dict, pairs: list[tuple[dict, dict]], disc: Decimal, matcher: CostMatcher,
               trace: Callable[..., StockTrace]) -> list[StockTrace]:
        """تكلفة كل سطر: الشراء من حسبة خدمته نفسها، والباقي ``price5`` بعد المطابقة (بيتكتب على سطر الخدمة)."""
        out = []
        if kind == "purchase":
            virtual = clean_name(d.get("store", MAIN_STORE)) != MAIN_STORE          # هيتحوّل للمخزن الوهمي
            rows = purchase_calculate([{**x, "currency_code": "EGP", "fx_rate": 1} for x, _ln in pairs],
                                      discount_amount=disc)["lines"]
            for row, (x, ln) in zip(rows, pairs):
                price, cost = Decimal(x["unit_price"]), row["unit_cost"]
                matcher.add_price(int(ln["item_id"]), x["stock_kind"], price, cost)
                out.append(trace(ln, "virtual", cost) if virtual else
                           trace(ln, matcher.how(price, cost), cost, Decimal(x["qty"])))
            return out
        for x, ln in pairs:
            qty = Decimal(x["qty"]) * (1 if kind == "sales_return" else -1)
            cost, how = matcher.match(int(ln["item_id"]), x["stock_kind"], exact(ln["cost"], Q6), max(-qty, Decimal(0)))
            x["layer_cost" if kind == "sales" else "unit_cost"] = cost
            out.append(trace(ln, how, cost, qty))
        return out

    def plan(self, data: dict[str, list[dict]]) -> tuple[list[tuple], list[StockTrace], DocsReport]:
        """كل المستندات بالترتيب الزمني جاهزة للترحيل: ``[(اليوم، النوع، رقم الأكسس، المستندات)]`` + أثر كل سطر على المخزون +
        التقرير. **من غير كتابة** — والمطابقة (``compare_access_stock``) بتستعملها هي نفسها."""
        report = DocsReport()
        ctx = {"items": self.repo.item_access_map(self.db), "customers": self.repo.access_map(self.db, "party.customers"),
               "suppliers": self.repo.access_map(self.db, "party.suppliers"),
               "employees": self.repo.access_map(self.db, "party.employees"),
               "projects": self.repo.project_customers(self.db), "warehouse": self.repo.main_warehouse(self.db),
               "treasury": self.repo.main_treasury(self.db)}
        queue = [(fix_date(d.get("inv_date"))[0] or dt.date.min, ORDER[kind], int(d["id"]), kind, d)
                 for kind, docs in data.items() for d in docs]
        queue.sort(key=lambda q: q[:3])
        missing = [f"{LABEL[kind]} {d['id']} سطر {ln['id']}" for *_k, kind, d in queue if kind != "purchase"
                   for ln in d["lines"] if ln.get("cost") is None and ln.get("item_id") is not None
                   and int(ln["item_id"]) in ctx["items"] and exact(ln.get("qty"), Q4) > 0
                   and exact(ln.get("unit_price"), Q6) >= 0]
        if missing:
            raise RuntimeError(f"سطور من غير تكلفة (price5) في الأكسس: {len(missing)} — " + " · ".join(missing[:15]))
        matcher = CostMatcher()
        # كل المشتريات الأول: ممكن البيع يتسجّل بتاريخ قبل فاتورة شرائه. والأرصدة بتتحرك بالترتيب الزمني تحت.
        purchases = {aid: self._document(kind, d, ctx, report, matcher)
                     for _day, _order, aid, kind, d in queue if kind == "purchase"}
        plan, traces = [], []
        for day, _order, aid, kind, d in queue:
            built, moved = purchases[aid] if kind == "purchase" else self._document(kind, d, ctx, report, matcher)
            plan.append((day, kind, aid, built))
            traces += moved
            for t in moved:
                matcher.move(t.item, *t.program)
                if kind != "purchase" and t.how in HOW:
                    report.costs[t.how] += 1
                    if t.how in UNMATCHED:
                        report.unmatched.append(f"{t.ref} سطر {t.line} ({t.program[1].normalize():f})")
        return plan, traces, report

    def run(self, data: dict[str, list[dict]]) -> DocsReport:
        plan, _traces, report = self.plan(data)                # أي سطر ناقص بيوقف النقل قبل أي كتابة
        self._prepare(data, report)
        done = {k: self.repo.done_docs(self.db, TABLE[k]) for k in ORDER}
        inactive = self.repo.inactive_items(self.db)
        for n, (day, kind, aid, built) in enumerate(plan, start=1):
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
                    raise RuntimeError(f"{LABEL[kind]} {aid} ({stock_kind}) بتاريخ {day}: {exc}") from exc
                report.posted[kind] = report.posted.get(kind, 0) + 1
            if todo:
                report.access_docs[kind] = report.access_docs.get(kind, 0) + 1
            if n % 200 == 0:
                self.progress(f"{n:,} / {len(plan):,}")
        return report
