"""مولّد بيانات وهمية مترابطة لاختبار الأداء — على erp_perf_test بس.

    py -3.11 perf_tests/gen_data.py --stage 1 [--workers 1]

* كل المستندات بتتحفظ وتترحّل **بخدمات البرنامج نفسها** (save_draft(post=True)) — يعني القيود وحركات المخزن
  والأرصدة وسجل التعديلات بتطلع بالظبط زي ما البرنامج بيعملها، ووقت كل حفظ بيتسجّل.
* «الحركة» = مستند واحد: فاتورة بيع / شراء · مردود بيع / شراء · سند قبض / صرف · مصروف · تحويل مخزني.
* الفترة 2022-01-01 → 2026-12-15 (5 سنين) · من غير الجمعة · الحجم بيزيد مع السنين · الأسعار بتزيد بالتضخم.
* المرحلة بتكمّل لحد العدد الإجمالي (10 آلاف ← 100 ألف ← مليون). كل مرحلة ليها **أصناف جديدة** عشان المستندات
  بتواريخ قديمة ماتعملش إعادة حساب تكلفة لأصناف المرحلة اللي قبلها (ده سلوك البرنامج الطبيعي مع التاريخ القديم —
  مقاس لوحده في سكريبت القياس).
* كل worker ليه أصناف لوحده (مفيش تعارض قفل على نفس الصنف) والعملاء والموردين والخزن مشتركين.
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import json
import math
import multiprocessing as mp
import random
import sys
import time
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402  (لازم قبل أي import من البرنامج — بيوجّه الاتصال لقاعدة الاختبار)

STATE = HERE / "state"
RESULTS = HERE / "results"
START, END = dt.date(2022, 1, 1), dt.date(2026, 12, 15)

STAGES = {
    1: {"target": 10_000, "customers": 300, "suppliers": 80, "items": 400},
    2: {"target": 100_000, "customers": 2_000, "suppliers": 300, "items": 2_500},
    3: {"target": 1_000_000, "customers": 10_000, "suppliers": 1_000, "items": 12_000},
}
# توزيع أنواع المستندات (من كل 1000)
MIX = {"sale": 400, "purchase": 170, "receipt": 180, "payment": 90, "expense": 110,
       "transfer": 30, "sale_return": 15, "purchase_return": 5}

DOC_TABLES = ["sales.sales_invoices", "purch.purchase_invoices", "sales.sales_returns", "purch.purchase_returns",
              "cash.customer_receipts", "cash.supplier_payments", "exp.expenses", "inv.stock_transfers"]

# ---- أسماء وهمية --------------------------------------------------------------
FIRST = ["أحمد", "محمد", "محمود", "مصطفى", "خالد", "عمرو", "حسام", "طارق", "ياسر", "شريف", "هشام", "وليد", "إبراهيم",
         "سامح", "عادل", "كريم", "أيمن", "رامي", "تامر", "علاء", "حسن", "سعيد", "مجدي", "نبيل", "فتحي", "جمال", "عصام"]
FAMILY = ["النجار", "الشريف", "عبد الحميد", "السيد", "منصور", "فهمي", "الجمال", "عثمان", "سليمان", "رضوان", "الشافعي",
          "زكي", "حلمي", "عبد الله", "البدري", "القاضي", "سالم", "حجازي", "الدسوقي", "المصري", "عبد العزيز", "شاكر",
          "يوسف", "الفقي", "غنيم", "سرحان", "بركات", "عوض", "مرسي", "الحسيني"]
PREFIX = ["شركة", "مؤسسة", "مكتب", "مجموعة", "معرض", "مصنع", "شركة", "شركة"]
ACTIVITY = ["للمقاولات", "للتوريدات", "للتجارة", "للمقاولات الكهربائية", "للهندسة", "للإنشاءات", "للأنظمة الذكية",
            "للتكييف والتبريد", "للاستثمار العقاري", "للصناعات المعدنية", "للتشطيبات", "للخدمات الهندسية"]
SUP_ACTIVITY = ["لتوزيع الكابلات", "للأدوات الكهربائية", "لمستلزمات الإنارة", "للوحات الكهربائية", "للاستيراد والتصدير",
                "لأنظمة الإنذار", "للمعدات الصناعية", "للتوكيلات التجارية"]
CITIES = ["القاهرة", "الجيزة", "الإسكندرية", "المنصورة", "طنطا", "الزقازيق", "العاشر من رمضان", "السادس من أكتوبر",
          "بنها", "أسيوط", "سوهاج", "الإسماعيلية", "بورسعيد", "السويس", "دمياط", "المنيا", "الفيوم", "الغردقة"]
PRODUCTS = [("كابل نحاس", ["2×1.5 مم", "3×2.5 مم", "3×4 مم", "4×6 مم", "4×10 مم", "4×16 مم", "4×25 مم", "4×35 مم",
                            "4×50 مم", "4×70 مم", "4×95 مم", "4×120 مم"], (40, 900)),
            ("سلك مرن", ["1 مم", "1.5 مم", "2.5 مم", "4 مم", "6 مم"], (300, 2500)),
            ("لمبة LED", ["9 وات", "12 وات", "18 وات", "24 وات", "36 وات"], (25, 180)),
            ("كشاف LED", ["50 وات", "100 وات", "150 وات", "200 وات"], (300, 2200)),
            ("قاطع", ["1×16 أمبير", "1×32 أمبير", "3×63 أمبير", "3×100 أمبير", "3×250 أمبير", "3×400 أمبير"], (90, 9000)),
            ("مفتاح", ["فردي", "مزدوج", "ثلاثي", "سلم"], (20, 120)),
            ("بريزة", ["عادية", "أرضي", "تليفون", "شبكة", "دش"], (25, 140)),
            ("لوحة توزيع", ["12 خط", "24 خط", "36 خط", "48 خط"], (600, 7000)),
            ("كونتاكتور", ["9 أمبير", "18 أمبير", "32 أمبير", "65 أمبير"], (350, 4500)),
            ("ماسورة PVC", ["16 مم", "20 مم", "25 مم", "32 مم"], (12, 70)),
            ("كاشف دخان", ["تقليدي", "عنواني", "حراري"], (250, 1800)),
            ("لوحة إنذار حريق", ["4 زون", "8 زون", "عنوانية"], (5000, 45000)),
            ("حساس حركة", ["سقف", "حائط"], (150, 650)),
            ("محول", ["220/24 فولت", "220/12 فولت", "380/220 فولت"], (400, 6000))]
BRANDS = ["السويدي", "شنايدر", "ABB", "سيمنز", "ليجراند", "فينوس", "أوسرام", "فيليبس", "هونيويل", "إلكتروستار",
          "مصر للكابلات", "جيوشا"]


def zipf_weights(n: int, s: float = 0.85) -> list[float]:
    return [1.0 / (i + 1) ** s for i in range(n)]


def inflation(day: dt.date) -> float:
    """الأسعار بتزيد ~2.2 مرة على 5 سنين."""
    t = (day - START).days / (END - START).days
    return math.exp(math.log(2.2) * t)


def money(x: float) -> str:
    return f"{x:.2f}"


# ---- البيانات الأساسية (العملية الرئيسية) -----------------------------------
def setup_master(db, stage: int, rng: random.Random) -> dict:
    from app.services.customer_service import CustomerService
    from app.services.item_service import ItemService
    from app.services.supplier_service import SupplierService

    cfg = STAGES[stage]
    for y in range(START.year, END.year + 1):
        db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES (%s, %s, %s) "
                   "ON CONFLICT DO NOTHING", [str(y), dt.date(y, 1, 1), dt.date(y, 12, 31)])
    for name in ("مخزن الفرع", "مخزن المشروعات"):
        if not db.fetch_value("SELECT 1 FROM inv.warehouses WHERE name_ar = %s", [name]):
            db.execute("INSERT INTO inv.warehouses (seq, name_ar) VALUES "
                       "((SELECT max(seq) + 1 FROM inv.warehouses), %s)", [name])

    cs, ss, its = CustomerService(db), SupplierService(db), ItemService(db)
    t0 = time.perf_counter()
    have = db.fetch_value("SELECT count(*) FROM party.customers WHERE NOT is_system")
    names = {r["name_ar"] for r in db.fetch_all("SELECT name_ar FROM party.customers")}
    for _ in range(max(0, cfg["customers"] - have)):
        while True:
            name = f"{rng.choice(PREFIX)} {rng.choice(FAMILY)} {rng.choice(ACTIVITY)}"
            if name in names:
                name = f"{name} — {rng.choice(CITIES)}"
            if name not in names:
                break
            name = f"{rng.choice(PREFIX)} {rng.choice(FIRST)} {rng.choice(FAMILY)} {rng.choice(ACTIVITY)}"
            if name not in names:
                break
        names.add(name)
        d = cs.new_defaults()
        d.update(name_ar=name, contact_person=f"{rng.choice(FIRST)} {rng.choice(FAMILY)}",
                 mobile="01" + rng.choice("0125") + "".join(rng.choice("0123456789") for _ in range(8)),
                 address=f"{rng.randint(1, 200)} ش {rng.choice(FAMILY)} — {rng.choice(CITIES)}",
                 payment_terms_days=rng.choice([0, 15, 30, 30, 45, 60, 90]))
        cs.save_customer(None, d)
    t1 = time.perf_counter()
    have = db.fetch_value("SELECT count(*) FROM party.suppliers WHERE seq > 0")
    names = {r["name_ar"] for r in db.fetch_all("SELECT name_ar FROM party.suppliers")}
    for _ in range(max(0, cfg["suppliers"] - have)):
        name = f"{rng.choice(PREFIX)} {rng.choice(FAMILY)} {rng.choice(SUP_ACTIVITY)}"
        n = 2
        while name in names:
            name = f"{rng.choice(PREFIX)} {rng.choice(FAMILY)} {rng.choice(SUP_ACTIVITY)} ({n})"
            n += 1
        names.add(name)
        d = ss.new_defaults()
        d.update(name_ar=name, contact_person=f"{rng.choice(FIRST)} {rng.choice(FAMILY)}",
                 mobile="01" + rng.choice("0125") + "".join(rng.choice("0123456789") for _ in range(8)),
                 address=rng.choice(CITIES), payment_terms_days=rng.choice([0, 30, 60]))
        ss.save_supplier(None, d)
    t2 = time.perf_counter()

    state_file = STATE / f"stage{stage}_items.json"
    if state_file.exists():          # تكملة نفس المرحلة: الأصناف موجودة
        print("أصناف المرحلة موجودة — تكملة بس", flush=True)
        return {"customers": (cfg["customers"], t1 - t0), "suppliers": (cfg["suppliers"], t2 - t1)}
    cats = [r["id"] for r in db.fetch_all(
        "SELECT id FROM inv.item_categories c WHERE NOT new_items_service AND NOT EXISTS "
        "(SELECT 1 FROM inv.item_categories k WHERE k.parent_id = c.id)")]
    names = {r["name"] for r in db.fetch_all("SELECT name FROM inv.items")}
    stage_items: list[dict] = []
    for _ in range(cfg["items"]):
        base, specs, (lo, hi) = rng.choice(PRODUCTS)
        name = f"{base} {rng.choice(specs)} — {rng.choice(BRANDS)}"
        n = 2
        while name in names:
            name = f"{base} {rng.choice(specs)} — {rng.choice(BRANDS)} موديل {rng.randint(100, 9999)}"
            n += 1
        names.add(name)
        cost = math.exp(rng.uniform(math.log(lo), math.log(hi)))
        markup = rng.uniform(1.18, 1.45)
        d = its.new_defaults(rng.choice(cats))
        d.update(name=name, sale_price=money(cost * markup * inflation(END)))
        iid = its.save_item(None, d)
        stage_items.append({"id": iid, "cost": cost, "markup": markup})
    t3 = time.perf_counter()
    STATE.mkdir(exist_ok=True)
    (STATE / f"stage{stage}_items.json").write_text(json.dumps(stage_items), encoding="utf-8")
    timing = {"customers": (cfg["customers"], t1 - t0), "suppliers": (cfg["suppliers"], t2 - t1),
              "items": (cfg["items"], t3 - t2)}
    print(f"البيانات الأساسية: عملاء {t1 - t0:.1f}ث · موردين {t2 - t1:.1f}ث · أصناف {t3 - t2:.1f}ث", flush=True)
    return timing


def ensure_branches(db, n: int) -> list[tuple[int, int]]:
    """خزنة وحساب بنكي لكل فرع (worker) — عشان العمليات المتوازية ماتقفش طابور على نفس صف الخزنة."""
    from app.services.bank_service import BankService
    from app.services.treasury_service import TreasuryService

    ts, bs = TreasuryService(db), BankService(db)
    out = []
    for i in range(1, n + 1):
        name = f"خزينة الفرع {i}"
        tid = db.fetch_value("SELECT id FROM cash.treasuries WHERE name_ar = %s", [name])
        if not tid:
            d = ts.new_defaults()
            d.update(name_ar=name)
            tid = ts.save_treasury(None, d)
        number = f"1001-77{i:04d}-01"
        bid = db.fetch_value("SELECT id FROM cash.bank_accounts WHERE account_number = %s", [number])
        if not bid:
            d = bs.new_defaults()
            d.update(account_number=number)
            bid = bs.save_account(None, d)
        out.append((int(tid), int(bid)))
    return out


def count_docs(db) -> int:
    return sum(int(db.fetch_value(f"SELECT count(*) FROM {t}")) for t in DOC_TABLES)


# ---- المحاكاة (worker) -------------------------------------------------------
class Sim:
    def __init__(self, db, wid: int, items: list[dict], n_docs: int, seed: int,
                 branch: tuple[int, int] | None = None, n_workers: int = 1) -> None:
        from app.services.expense_service import ExpenseService
        from app.services.purchase_invoice_service import PurchaseInvoiceService
        from app.services.purchase_return_service import PurchaseReturnService
        from app.services.sales_invoice_service import SalesInvoiceService
        from app.services.sales_return_service import SalesReturnService
        from app.services.stock_transfer_service import StockTransferService
        from app.services.voucher_service import VoucherService

        self.db, self.wid, self.n_docs = db, wid, n_docs
        self.rng = random.Random(seed)
        self.items = items
        self.svc = {"sale": SalesInvoiceService(db), "purchase": PurchaseInvoiceService(db),
                    "receipt": VoucherService("receipt", db), "payment": VoucherService("payment", db),
                    "expense": ExpenseService(db), "transfer": StockTransferService(db),
                    "sale_return": SalesReturnService(db), "purchase_return": PurchaseReturnService(db)}
        q = db.fetch_value
        self.vat14 = q("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
        self.whs = [r["id"] for r in db.fetch_all(
            "SELECT id FROM inv.warehouses WHERE NOT is_virtual AND is_active ORDER BY is_default DESC, seq")]
        self.wh_w = [6, 2.5, 1.5][:len(self.whs)] + [1] * max(0, len(self.whs) - 3)
        self.treasuries = [r["id"] for r in db.fetch_all("SELECT id FROM cash.treasuries ORDER BY seq")]
        self.banks = [r["id"] for r in db.fetch_all("SELECT id FROM cash.bank_accounts ORDER BY id")]
        if branch:                      # فرع لوحده: خزنته وبنكه
            self.treasuries, self.banks = [branch[0]], [branch[1]]
        self.cash_share = 0.08 if wid == 0 or n_workers == 1 else 0.0   # «عميل نقدي» صف واحد مشترك
        self.cash_customer = q("SELECT id FROM party.customers WHERE is_system")
        self.customers = [r["id"] for r in db.fetch_all(
            "SELECT id FROM party.customers WHERE NOT is_system ORDER BY id")][wid % n_workers::n_workers]
        self.rng.shuffle(self.customers)
        self.cust_w = zipf_weights(len(self.customers))
        self.suppliers = [r["id"] for r in db.fetch_all(
            "SELECT id FROM party.suppliers WHERE seq > 0 ORDER BY id")][wid % n_workers::n_workers]
        self.rng.shuffle(self.suppliers)
        self.sup_w = zipf_weights(len(self.suppliers))
        # الأنواع اللي حسابها بيطلب مركز تكلفة / أمر توريد بتتشال (البرنامج بيرفضها من غير تحميل — صح)
        self.exp_types = [r["id"] for r in db.fetch_all(
            "SELECT t.id FROM exp.expense_types t WHERE t.code <> 'EXT-004' ORDER BY t.id")]
        self.s_reasons = [r["id"] for r in db.fetch_all("SELECT id FROM sales.return_reasons")]
        self.p_reasons = [r["id"] for r in db.fetch_all("SELECT id FROM purch.return_reasons")]
        self.item_w = zipf_weights(len(items), 0.7)
        self.stock: dict[tuple[int, int], int] = collections.defaultdict(int)
        self.cust_due: dict[int, float] = collections.defaultdict(float)
        self.sup_due: dict[int, float] = collections.defaultdict(float)
        self.sale_lines: collections.deque = collections.deque(maxlen=400)
        self.buy_lines: collections.deque = collections.deque(maxlen=400)
        self.timings: list[tuple[str, float, int]] = []
        self.errors: collections.Counter = collections.Counter()
        self.samples: dict[str, str] = {}

    # ---- أدوات
    def wh(self) -> int:
        return self.rng.choices(self.whs, self.wh_w)[0]

    def source(self, bank_share: float) -> dict:
        if self.rng.random() < bank_share:
            return {"source_kind": "bank", "treasury_id": None, "bank_account_id": self.rng.choice(self.banks)}
        return {"source_kind": "treasury", "bank_account_id": None,
                "treasury_id": self.treasuries[0] if self.rng.random() < 0.85 else self.treasuries[-1]}

    def price(self, it: dict, day: dt.date, sale: bool) -> float:
        p = it["cost"] * inflation(day) * self.rng.uniform(0.97, 1.03)
        return p * it["markup"] if sale else p

    def save(self, kind: str, data: dict) -> int | None:
        import psycopg
        from app.services.errors import BusinessError

        svc = self.svc[kind]
        for attempt in range(4):
            t = time.perf_counter()
            try:
                doc_id = svc.save_draft(None, data, post=True)
                self.timings.append((kind, (time.perf_counter() - t) * 1000, len(data.get("lines") or [])))
                return doc_id
            except (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure,
                    psycopg.errors.LockNotAvailable) as exc:
                self.samples.setdefault(kind + "_lock", f"{type(exc).__name__}: {str(exc)[:150]}")
                time.sleep(0.05 * (attempt + 1))
            except BusinessError as exc:
                text = str(exc)
                if "جهاز تاني" in text and attempt < 3:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                self.errors[kind] += 1
                self.samples.setdefault(kind, text[:200])
                return None
        self.errors[kind] += 1
        return None

    # ---- المستندات
    def purchase(self, day: dt.date, wh: int | None = None, favour_low: bool = True) -> bool:
        wh = wh or self.wh()
        k = self.rng.choice([1, 2, 2, 3, 3, 4, 4, 5, 6, 8])
        if favour_low:
            pool = sorted(self.rng.sample(range(len(self.items)), min(len(self.items), k * 4)),
                          key=lambda i: self.stock[(self.items[i]["id"], wh)])[:k]
        else:
            pool = list({self.rng.choices(range(len(self.items)), self.item_w)[0] for _ in range(k)})
        sup = self.rng.choices(self.suppliers, self.sup_w)[0]
        lines, total = [], 0.0
        for i in pool:
            it = self.items[i]
            qty = self.rng.choice([10, 20, 25, 30, 50, 60, 100, 120, 150, 200])
            p = self.price(it, day, False)
            lines.append({"item_id": it["id"], "qty": str(qty), "unit_price": money(p), "tax_code_id": self.vat14})
            total += qty * p * 1.14
        doc = self.save("purchase", {"invoice_date": day, "supplier_id": sup, "warehouse_id": wh,
                                     "currency_code": "EGP", "due_date": day + dt.timedelta(days=30),
                                     "stock_kind": "invoice", "lines": lines,
                                     "description": f"توريد {day:%m/%Y}"})
        if doc is None:
            return False
        self.sup_due[sup] += total
        for r in self.db.fetch_all("SELECT id, item_id, qty FROM purch.purchase_invoice_lines "
                                   "WHERE invoice_id = %s ORDER BY id", [doc]):
            self.stock[(r["item_id"], wh)] += int(r["qty"])
            self.buy_lines.append({"line": r["id"], "item": r["item_id"], "qty": int(r["qty"]), "wh": wh,
                                   "sup": sup, "price": 0})
        return True

    def sale(self, day: dt.date) -> bool:
        wh = self.wh()
        avail = [i for i in range(len(self.items)) if self.stock[(self.items[i]["id"], wh)] > 0]
        if len(avail) < 3:
            return self.purchase(day, wh)
        k = min(len(avail), self.rng.choice([1, 1, 2, 2, 3, 3, 4, 5, 6]))
        weights = [self.item_w[i] for i in avail]
        chosen = set()
        while len(chosen) < k:
            chosen.add(self.rng.choices(avail, weights)[0])
        cash = self.rng.random() < self.cash_share
        cust = self.cash_customer if cash else self.rng.choices(self.customers, self.cust_w)[0]
        lines, total = [], 0.0
        for i in chosen:
            it = self.items[i]
            have = self.stock[(it["id"], wh)]
            qty = max(1, min(have, self.rng.choice([1, 2, 3, 5, 5, 8, 10, 12, 20, 25, 40])))
            p = self.price(it, day, True)
            lines.append({"item_id": it["id"], "qty": str(qty), "unit_price": money(p), "tax_code_id": self.vat14})
            total += qty * p * 1.14
        data = {"invoice_date": day, "customer_id": cust, "warehouse_id": wh, "currency_code": "EGP",
                "lines": lines}
        if cash:
            data.update(pay_kind="cash", **self.source(0.0))
        else:
            data.update(pay_kind="credit", due_date=day + dt.timedelta(days=self.rng.choice([0, 15, 30, 45, 60])))
        doc = self.save("sale", data)
        if doc is None:
            return False
        if not cash:
            self.cust_due[cust] += total
        for r in self.db.fetch_all("SELECT id, item_id, qty FROM sales.sales_invoice_lines "
                                   "WHERE invoice_id = %s ORDER BY id", [doc]):
            self.stock[(r["item_id"], wh)] -= int(r["qty"])
            if not cash:
                self.sale_lines.append({"line": r["id"], "item": r["item_id"], "qty": int(r["qty"]), "wh": wh,
                                        "cust": cust})
        return True

    def receipt(self, day: dt.date) -> bool:
        due = [(c, v) for c, v in self.cust_due.items() if v > 200]
        if not due:
            return self.expense(day)
        cust = self.rng.choices([c for c, _ in due], [v for _, v in due])[0]
        amount = round(self.cust_due[cust] * self.rng.uniform(0.3, 1.0), -1) or 100
        data = {"voucher_date": day, "party_id": cust, "amount": money(amount),
                "description": self.rng.choice(["تحصيل دفعة من الحساب", "تحصيل فواتير", "دفعة تحت الحساب",
                                                "تحصيل شيك مستحق"]), **self.source(0.45)}
        if self.save("receipt", data) is None:
            return False
        self.cust_due[cust] -= amount
        return True

    def payment(self, day: dt.date) -> bool:
        due = [(s, v) for s, v in self.sup_due.items() if v > 500]
        if not due:
            return self.expense(day)
        sup = self.rng.choices([s for s, _ in due], [v for _, v in due])[0]
        amount = round(self.sup_due[sup] * self.rng.uniform(0.4, 1.0), -1) or 100
        data = {"voucher_date": day, "party_id": sup, "amount": money(amount),
                "description": self.rng.choice(["سداد دفعة للمورد", "سداد فواتير توريد", "دفعة مقدمة"]),
                **self.source(0.7)}
        if self.save("payment", data) is None:
            return False
        self.sup_due[sup] -= amount
        return True

    def expense(self, day: dt.date) -> bool:
        et = self.rng.choice(self.exp_types)
        amount = math.exp(self.rng.uniform(math.log(50), math.log(25000))) * inflation(day) / 1.5
        data = {"expense_date": day, "expense_type_id": et, "amount": money(amount), "alloc_mode": "none",
                "description": self.rng.choice(["فاتورة شهرية", "مصروف تشغيل", "مصروف نثري", "صيانة",
                                                "مصاريف نقل", "مصروفات مكتب"]), **self.source(0.2)}
        return self.save("expense", data) is not None

    def transfer(self, day: dt.date) -> bool:
        frm = self.wh()
        to = self.rng.choice([w for w in self.whs if w != frm])
        avail = [it for it in self.items if self.stock[(it["id"], frm)] > 2]
        if not avail:
            return self.purchase(day, frm)
        picks = self.rng.sample(avail, min(len(avail), self.rng.choice([1, 2, 3, 4])))
        lines = []
        for it in picks:
            qty = max(1, self.stock[(it["id"], frm)] // self.rng.choice([2, 3, 4, 5]))
            lines.append({"item_id": it["id"], "qty": str(qty), "unit_id": None})
        data = {"transfer_date": day, "from_warehouse_id": frm, "to_warehouse_id": to, "from_kind": "invoice",
                "to_kind": "invoice", "description": "تحويل احتياج فرع", "lines": lines}
        if self.save("transfer", data) is None:
            return False
        for ln in lines:
            q = int(ln["qty"])
            self.stock[(ln["item_id"], frm)] -= q
            self.stock[(ln["item_id"], to)] += q
        return True

    def sale_return(self, day: dt.date) -> bool:
        cands = [s for s in self.sale_lines if s["qty"] > 0]
        if not cands:
            return self.sale(day)
        s = self.rng.choice(cands)
        qty = max(1, s["qty"] // self.rng.choice([1, 2, 3, 4]))
        data = {"return_date": day, "customer_id": s["cust"], "warehouse_id": s["wh"], "currency_code": "EGP",
                "reason_id": self.rng.choice(self.s_reasons) if self.s_reasons else None,
                "lines": [{"source_line_id": s["line"], "qty": str(qty)}]}
        if self.save("sale_return", data) is None:
            return False
        s["qty"] -= qty
        self.stock[(s["item"], s["wh"])] += qty
        return True

    def purchase_return(self, day: dt.date) -> bool:
        cands = [b for b in self.buy_lines if b["qty"] > 0 and self.stock[(b["item"], b["wh"])] > 0]
        if not cands:
            return self.purchase(day)
        b = self.rng.choice(cands)
        qty = max(1, min(b["qty"], self.stock[(b["item"], b["wh"])]) // self.rng.choice([2, 3, 5]))
        data = {"return_date": day, "supplier_id": b["sup"], "warehouse_id": b["wh"], "currency_code": "EGP",
                "reason_id": self.rng.choice(self.p_reasons) if self.p_reasons else None,
                "lines": [{"source_line_id": b["line"], "qty": str(qty)}]}
        if self.save("purchase_return", data) is None:
            return False
        b["qty"] -= qty
        self.stock[(b["item"], b["wh"])] -= qty
        return True

    # ---- الجدول الزمني
    def schedule(self) -> list[dt.date]:
        days = [START + dt.timedelta(d) for d in range((END - START).days + 1)]
        days = [d for d in days if d.weekday() != 4]                # من غير الجمعة
        w = [1.0 + 0.7 * (d - START).days / (END - START).days for d in days]  # الشغل بيكبر
        total = sum(w)
        out: list[dt.date] = []
        carry = 0.0
        for d, wi in zip(days, w):
            carry += self.n_docs * wi / total
            n = int(carry)
            carry -= n
            out += [d] * n
        while len(out) < self.n_docs:
            out.append(days[-1])
        return out

    def resume_state(self) -> dt.date:
        """تكملة بعد وقف: آخر يوم وصله الـ worker ده + الأرصدة والمستحقات من القاعدة (كلها قبل اليوم ده)."""
        ids = [it["id"] for it in self.items]
        day = self.db.fetch_value("SELECT max(movement_date) FROM inv.stock_movements WHERE item_id = ANY(%s)",
                                  [ids]) or START
        for r in self.db.fetch_all("SELECT item_id, warehouse_id, qty FROM inv.stock_balances "
                                   "WHERE stock_kind = 'invoice' AND item_id = ANY(%s)", [ids]):
            self.stock[(r["item_id"], r["warehouse_id"])] = int(r["qty"])
        for r in self.db.fetch_all("SELECT customer_id AS id, sum(debit - credit) AS bal FROM acc.journal_lines "
                                   "WHERE customer_id = ANY(%s) GROUP BY 1", [self.customers]):
            if r["bal"] > 0:
                self.cust_due[r["id"]] = float(r["bal"])
        for r in self.db.fetch_all("SELECT supplier_id AS id, sum(credit - debit) AS bal FROM acc.journal_lines "
                                   "WHERE supplier_id = ANY(%s) GROUP BY 1", [self.suppliers]):
            if r["bal"] > 0:
                self.sup_due[r["id"]] = float(r["bal"])
        for r in self.db.fetch_all(
                "SELECT l.id, l.item_id, l.qty, i.warehouse_id AS wh, i.customer_id FROM sales.sales_invoice_lines l "
                "JOIN sales.sales_invoices i ON i.id = l.invoice_id WHERE l.item_id = ANY(%s) AND i.pay_kind = 'credit' "
                "AND i.status = 'posted' ORDER BY l.id DESC LIMIT 300", [ids]):
            self.sale_lines.appendleft({"line": r["id"], "item": r["item_id"], "qty": 0, "wh": r["wh"],
                                        "cust": r["customer_id"]})          # qty 0: مانرجّعش من القديم
        return day

    def run(self, progress_every: int = 1000, resume: bool = False) -> None:
        kinds, weights = list(MIX), list(MIX.values())
        plan = self.schedule()
        # أول أيام: شراء عشان يبقى فيه بضاعة
        warm = max(5, len(self.items) // 15)
        if resume:
            day = self.resume_state()
            plan = [d for d in plan if d >= day]
            warm = 0
            print(f"  [w{self.wid}] تكملة من {day} · فاضل {len(plan):,} مستند", flush=True)
        t0 = time.perf_counter()
        for n, day in enumerate(plan, 1):
            kind = "purchase" if n <= warm else self.rng.choices(kinds, weights)[0]
            getattr(self, kind)(day) if kind != "purchase" else self.purchase(day, favour_low=n <= warm or
                                                                               self.rng.random() < 0.6)
            if n % progress_every == 0:
                rate = n / (time.perf_counter() - t0)
                print(f"  [w{self.wid}] {n:,}/{len(plan):,} · {day} · {rate:.0f} مستند/ث · أخطاء {sum(self.errors.values())}",
                      flush=True)


def worker(args: tuple) -> dict:
    stage, wid, items, n_docs, seed, branch, n_workers, resume, late = args
    db = common.open_db()
    if late:
        import fix_numbering

        fix_numbering.patch()
    common.login_admin(db)
    sim = Sim(db, wid, items, n_docs, seed, branch, n_workers)
    t = time.perf_counter()
    sim.run(resume=resume)
    elapsed = time.perf_counter() - t
    RESULTS.mkdir(exist_ok=True)
    with open(RESULTS / f"save_times_stage{stage}_w{wid}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["kind", "ms", "lines"])
        w.writerows((k, f"{ms:.2f}", n) for k, ms, n in sim.timings)
    db.close()
    return {"wid": wid, "elapsed": elapsed, "docs": len(sim.timings), "errors": dict(sim.errors),
            "samples": sim.samples}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", type=int, required=True, choices=sorted(STAGES))
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--resume", action="store_true", help="تكملة مرحلة اتوقفت من نفس التاريخ")
    ap.add_argument("--late-number", action="store_true", help="تجربة الحل: رقم الفاتورة آخر خطوة (fix_numbering.py)")
    a = ap.parse_args()

    common.banner()
    db = common.open_db()
    print("متصل بـ:", db.fetch_value("SELECT current_database()"), flush=True)
    common.login_admin(db)
    rng = random.Random(a.seed * 10 + a.stage)
    before = count_docs(db)
    to_add = STAGES[a.stage]["target"] - before
    print(f"المستندات الموجودة {before:,} ← هنضيف {to_add:,} (المرحلة {a.stage})", flush=True)
    if to_add <= 0:
        return
    plan_file = STATE / f"stage{a.stage}_plan.json"
    if a.resume and not plan_file.exists():
        sys.exit("مفيش خطة محفوظة للمرحلة دي — مش هينفع تكملة.")
    master = setup_master(db, a.stage, rng)
    items = json.loads((STATE / f"stage{a.stage}_items.json").read_text(encoding="utf-8"))
    db.close()

    parts = [items[w::a.workers] for w in range(a.workers)]
    db = common.open_db()
    common.login_admin(db)
    branches = ensure_branches(db, a.workers) if a.workers > 1 else [None]
    db.close()
    if a.resume:
        saved = json.loads(plan_file.read_text(encoding="utf-8"))
        if saved["workers"] != a.workers:
            sys.exit(f"التكملة لازم بنفس عدد العمليات ({saved['workers']}).")
        counts = saved["per_worker"]
    else:
        counts = [to_add // a.workers + (1 if w < to_add % a.workers else 0) for w in range(a.workers)]
        plan_file.write_text(json.dumps({"workers": a.workers, "per_worker": counts}), encoding="utf-8")
    jobs = [(a.stage, w, parts[w], counts[w], a.seed * 1000 + a.stage * 100 + w, branches[w], a.workers,
             a.resume, a.late_number) for w in range(a.workers)]
    t = time.perf_counter()
    if a.workers == 1:
        results = [worker(jobs[0])]
    else:
        with mp.get_context("spawn").Pool(a.workers) as pool:
            results = pool.map(worker, jobs)
    elapsed = time.perf_counter() - t

    db = common.open_db()
    after = count_docs(db)
    summary = {"stage": a.stage, "docs_before": before, "docs_after": after, "elapsed_s": elapsed,
               "workers": a.workers, "master": master, "results": results}
    (RESULTS / f"gen_stage{a.stage}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1, default=str),
                                                       encoding="utf-8")
    print(f"خلص: {after:,} مستند في القاعدة · الوقت {elapsed / 60:.1f} دقيقة", flush=True)
    for r in results:
        print(f"  w{r['wid']}: {r['docs']:,} مستند · أخطاء {r['errors']} {r['samples']}", flush=True)


if __name__ == "__main__":
    main()
