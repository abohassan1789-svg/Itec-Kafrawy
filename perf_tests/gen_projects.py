"""أوامر توريد وهمية مربوطة بحركات على erp_perf_test (القاعدة كانت من غير ولا أمر) — بيضيف بس، مايمسحش ولا يغيّر الموجود.

    py -3.11 perf_tests/gen_projects.py --try      # تجربة صغيرة وبترجع كلها (rollback)
    py -3.11 perf_tests/gen_projects.py            # 800 أمر و32 ألف مستند (8 عمليات)

* كل حاجة بخدمات البرنامج (save_draft(post=True)): بيع · مرتجع بيع · مصروف على أمر · مصروف موزّع على أوامر · شراء خدمات.
* بأصناف جديدة وبضاعة متشتراة أول يوم ← التواريخ القديمة مابتعيدش حساب تكلفة أصناف قاعدة الاختبار.
"""

from __future__ import annotations

import collections
import datetime as dt
import multiprocessing as mp
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
from gen_data import (ACTIVITY, CITIES, END, START, Sim, ensure_branches, inflation, money,  # noqa: E402
                      zipf_weights)

WORKERS, PROJECTS, DOCS, ITEMS = 8, 800, 32_000, 40            # الأصناف لكل عملية
MIX = {"sale": 62, "single": 16, "multi": 8, "service": 9, "sale_return": 5}


class Orders(Sim):
    """مستندات أوامر توريد عملية واحدة (أوامرها وأصنافها لوحدها)."""

    def prepare(self, projects: int, items: int) -> None:
        from app.services.item_service import ItemService
        from app.services.project_service import ProjectService

        rng, its, ps = self.rng, ItemService(self.db), ProjectService(self.db)
        centers = [r["id"] for r in self.db.fetch_all("SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active")]
        category = self.db.fetch_value("SELECT id FROM inv.item_categories c WHERE NOT new_items_service AND NOT EXISTS "
                                       "(SELECT 1 FROM inv.item_categories k WHERE k.parent_id = c.id) LIMIT 1")

        def item(name: str, service: bool) -> int:
            return its.save_item(None, its.new_defaults(category) | {"name": name, "is_service": service})

        tag = f"{dt.datetime.now():%m%d%H%M%S}-{self.wid + 1}"                  # الاسم مايتكررش مع تشغيلة قبلها
        self.items = [{"id": item(f"صنف أوامر توريد {tag}-{n + 1}", False), "cost": rng.uniform(40, 3000),
                       "markup": rng.uniform(1.1, 1.6)} for n in range(items)]
        self.service_item = item(f"خدمات مقاول باطن {tag}", True)
        self.orders = []
        for n in range(projects):
            customer = None if n % 20 == 0 else rng.choices(self.customers, self.cust_w)[0]
            day = START + dt.timedelta(rng.randrange((END - START).days - 60))
            data = ps.new_defaults() | {"code": "", "auto_code": True, "customer_id": customer, "order_date": day,
                                        "name": f"مشروع وهمي {rng.choice(ACTIVITY)} — {rng.choice(CITIES)}",
                                        "cost_center_id": rng.choice(centers)}
            self.orders.append({"id": ps.save_project(None, data), "customer": customer, "day": day})
        self.orders.sort(key=lambda o: o["day"])
        self.sold: collections.deque = collections.deque(maxlen=200)
        for start in range(0, items, 20):
            self.save("purchase", {
                "invoice_date": START, "supplier_id": self.suppliers[0], "warehouse_id": self.whs[0],
                "currency_code": "EGP", "due_date": START, "stock_kind": "invoice", "description": "بضاعة أوامر التوريد",
                "lines": [{"item_id": i["id"], "qty": "4000", "unit_price": money(i["cost"]), "tax_code_id": self.vat14}
                          for i in self.items[start:start + 20]]})

    def order(self, day: dt.date) -> dict:
        """أمر اتفتح قبل اليوم ده — الأحدث شغله أكتر."""
        ready = [o for o in self.orders if o["day"] <= day] or self.orders[:1]
        return self.rng.choices(ready[::-1], zipf_weights(len(ready), 0.5))[0]

    def document(self, kind: str, day: dt.date) -> None:
        rng = self.rng
        if kind == "sale_return" and self.sold:
            s = self.sold.popleft()
            self.save(kind, {"return_date": day, "customer_id": s["customer"], "warehouse_id": self.whs[0],
                             "project_id": s["order"], "currency_code": "EGP", "reason_id": rng.choice(self.s_reasons),
                             "lines": [{"source_line_id": s["line"], "qty": "1"}]})
            return
        order = self.order(day)
        base = {"project_id": order["id"], "currency_code": "EGP"}
        if kind == "service":
            self.save("purchase", base | {
                "invoice_date": day, "supplier_id": rng.choices(self.suppliers, self.sup_w)[0], "due_date": day,
                "warehouse_id": self.whs[0], "stock_kind": "invoice", "description": "أعمال مقاول باطن",
                "lines": [{"item_id": self.service_item, "qty": "1", "tax_code_id": self.vat14,
                           "unit_price": money(rng.uniform(500, 40000) * inflation(day))}]})
        elif kind in ("single", "multi"):
            data = {"expense_date": day, "expense_type_id": rng.choice(self.exp_types), "alloc_mode": kind,
                    "description": "مصروف موقع", **self.source(0.3)}
            if kind == "single":
                data |= {"amount": money(rng.uniform(100, 20000)), "project_id": order["id"]}
            else:
                parts = {self.order(day)["id"]: rng.randrange(100, 9000) for _ in range(5)}
                data |= {"amount": str(sum(parts.values())), "split_method": "manual",
                         "allocations": [{"project_id": p, "amount": str(a)} for p, a in parts.items()]}
                if len(parts) < 2:
                    data |= {"alloc_mode": "single", "project_id": order["id"], "allocations": []}
            self.save("expense", data)
        else:
            customer = order["customer"] or rng.choices(self.customers, self.cust_w)[0]
            doc = self.save("sale", base | {
                "invoice_date": day, "customer_id": customer, "warehouse_id": self.whs[0], "pay_kind": "credit",
                "due_date": day + dt.timedelta(30),
                "lines": [{"item_id": i["id"], "qty": str(rng.randint(2, 15)), "tax_code_id": self.vat14,
                           "unit_price": money(self.price(i, day, True) * rng.uniform(0.75, 1.2))}
                          for i in rng.sample(self.items, rng.choice([1, 2, 2, 3, 4]))]})
            if doc:
                line = self.db.fetch_value("SELECT id FROM sales.sales_invoice_lines WHERE invoice_id = %s LIMIT 1", [doc])
                self.sold.append({"line": line, "customer": customer, "order": order["id"]})

    def run_orders(self) -> None:
        plan, start = self.schedule(), time.perf_counter()
        for n, day in enumerate(plan, 1):
            self.document(self.rng.choices(list(MIX), list(MIX.values()))[0], day)
            if n % 1000 == 0:
                print(f"  [w{self.wid}] {n:,}/{len(plan):,} · {n / (time.perf_counter() - start):.0f} مستند/ث · "
                      f"أخطاء {dict(self.errors)}", flush=True)


def worker(args: tuple, db=None) -> dict:
    wid, projects, docs, items, branch = args
    db = db or common.open_db()
    common.login_admin(db)
    sim = Orders(db, wid, [], docs, 7_000 + wid, branch, WORKERS)
    sim.prepare(projects, items)
    sim.run_orders()
    return {"docs": len(sim.timings), "errors": dict(sim.errors), "samples": sim.samples}


class Undo(Exception):
    pass


def main() -> None:
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    if "--try" in sys.argv:
        try:
            with db.transaction():
                print(worker((0, 6, 150, 6, ensure_branches(db, 1)[0]), db))
                print(db.fetch_all("SELECT e.source_type, a.code, count(*), count(DISTINCT l.project_id) AS orders "
                                   "FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id JOIN "
                                   "acc.accounts a ON a.id = l.account_id WHERE l.project_id IS NOT NULL GROUP BY 1, 2 "
                                   "ORDER BY 1, 2"))
                raise Undo
        except Undo:
            print("رجعت كلها — أوامر في القاعدة:", db.fetch_value("SELECT count(*) FROM acc.projects"))
        return
    if db.fetch_value("SELECT count(*) FROM acc.projects") >= PROJECTS:
        sys.exit("الأوامر الوهمية موجودة قبل كده — مفيش إضافة.")
    branches = ensure_branches(db, WORKERS)
    start = time.perf_counter()
    with mp.get_context("spawn").Pool(WORKERS) as pool:
        for r in pool.map(worker, [(w, PROJECTS // WORKERS, DOCS // WORKERS, ITEMS, branches[w])
                                   for w in range(WORKERS)]):
            print(r, flush=True)
    print(f"{time.perf_counter() - start:.0f} ثانية · {db.fetch_value('SELECT count(*) FROM acc.projects')} أمر")
    db.execute("ANALYZE")


if __name__ == "__main__":
    main()
