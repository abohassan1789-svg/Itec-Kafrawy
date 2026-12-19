"""المرحلة 1: الفاتورة بعد تعديل القفل بتكتب **نفس** اللي النسخة الأصلية بتكتبه؟ (erp_perf_test بس).

    py -3.11 perf_tests/check_sale_lock.py

النسخة الأصلية = ``sales_invoice_repository.py`` من آخر commit (git show HEAD) — بتتحمّل في الذاكرة جنب النسخة الحالية،
وكل حالة بتتعمل مرة بكل نسخة، وبعدين مقارنة الفاتورة والسطور والمخزن والقيد والسجل (من غير الأرقام التعريفية والأوقات).
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

REL = "app/repositories/sales_invoice_repository.py"
DAY = dt.date(2026, 12, 17)


def original_repo():
    source = subprocess.run(["git", "show", f"HEAD:{REL}"], cwd=common.ROOT, capture_output=True, check=True).stdout
    module = types.ModuleType("sales_invoice_repository_original")
    exec(compile(source.decode("utf-8"), "original:" + REL, "exec"), module.__dict__)
    return module.SalesInvoiceRepository


def main() -> int:
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    import fix_numbering
    from app.repositories.sales_invoice_repository import SalesInvoiceRepository
    from app.services.sales_invoice_service import SalesInvoiceService

    same_file = (common.ROOT / REL).read_bytes().replace(b"\r\n", b"\n") == subprocess.run(
        ["git", "show", f"HEAD:{REL}"], cwd=common.ROOT, capture_output=True, check=True).stdout.replace(b"\r\n", b"\n")
    print("النسخة الحالية مختلفة عن الأصلية:", "لأ — مفيش تعديل لسه" if same_file else "أيوه")
    old, new = SalesInvoiceService(db, repository=original_repo()(db)), SalesInvoiceService(
        db, repository=SalesInvoiceRepository(db))
    ids = [i["id"] for i in json.loads((HERE / "state" / "stage2_items.json").read_text(encoding="utf-8"))]
    wh = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
    items = [r["item_id"] for r in db.fetch_all(
        "SELECT item_id FROM inv.stock_balances WHERE warehouse_id = %s AND stock_kind = 'invoice' AND qty > 60 "
        "AND item_id = ANY(%s) ORDER BY item_id LIMIT 4", [wh, ids])]
    vat = db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
    tr = db.fetch_value("SELECT id FROM cash.treasuries ORDER BY seq LIMIT 1")
    cust = db.fetch_value("SELECT id FROM party.customers WHERE NOT is_system ORDER BY id LIMIT 1")
    cash = db.fetch_value("SELECT id FROM party.customers WHERE is_system")
    service = db.fetch_value("SELECT id FROM inv.items WHERE is_service AND is_active ORDER BY id LIMIT 1")

    def ln(item, qty="2", price="100", **kw):
        return {"item_id": item, "qty": qty, "unit_price": price, "tax_code_id": vat, **kw}
    base = {"invoice_date": DAY, "warehouse_id": wh, "currency_code": "EGP"}
    credit = {**base, "customer_id": cust, "pay_kind": "credit", "due_date": DAY}
    backwards = [ln(i) for i in reversed(items)]                     # الترتيب العكسي + صنف متكرر + خصم سطر
    cases = {"آجل (3 أصناف)": {**credit, "lines": [ln(i) for i in items[:3]]},
             "كاش": {**base, "customer_id": cash, "pay_kind": "cash", "source_kind": "treasury", "treasury_id": tr,
                     "bank_account_id": None, "lines": [ln(i) for i in items[:2]]},
             "ترتيب عكسي + صنف مرتين + خصم": {**credit, "discount_amount": "15",
                                              "lines": backwards + [ln(items[0], "1", "90", discount_pct="5")]}}
    if service:
        cases["صنف خدمي مع مخزني"] = {**credit, "lines": [ln(service, "1", "500"), ln(items[0])]}
    bad = 0

    def compare(label, a, b):
        nonlocal bad
        x, y = fix_numbering._written(db, a), fix_numbering._written(db, b)
        for part in x:
            ok = x[part] == y[part] and bool(x[part])
            bad += not ok
            print(f"  {'✅' if ok else '❌'} {label} · {part}: {len(x[part])} صف")
            if not ok:
                for p, q in zip(x[part], y[part]):
                    print("     ", {k: (p[k], q.get(k)) for k in p if p[k] != q.get(k)})

    for label, data in cases.items():
        compare(label, old.save_draft(None, data, post=True), new.save_draft(None, data, post=True))
    made = []                                                        # مسودة ← تعديل ← ترحيل من القايمة
    for svc in (old, new):
        inv = svc.save_draft(None, cases["آجل (3 أصناف)"])
        svc.save_draft(inv, {**credit, "lines": [ln(i, "3") for i in items[1:4]]},
                       expected_version=svc.get_invoice(inv)["row_version"])
        svc.post(inv, expected_version=svc.get_invoice(inv)["row_version"])
        made.append(inv)
    compare("مسودة ← تعديل ← ترحيل", *made)
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
