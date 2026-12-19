"""المرحلة 4: تقرير المبيعات وتقرير المشتريات قبل وبعد — نفس النتيجة بالظبط؟ وأسرع بقد إيه؟ (قراية بس).

    py -3.11 perf_tests/check_sales_purchases.py [sales|purchases] [full]      # full = ومعاها 5 سنين

كل قياس على اتصال جديد: على الجهاز ده ويندوز بينقل عملية القاعدة للأنوية البطيئة بعد حوالي 3 ثواني شغل متواصل (استعلام حسابي بسيط
0.18 ← 1 ث) فاللي بيتقاس بعد التاني في نفس الاتصال بيطلع أبطأ من غير ذنب.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_stock_docs import original  # noqa: E402

D = dt.date
TWO = dict(date_from=D(2026, 11, 1), date_to=D(2026, 12, 31))
MONTH = dict(date_from=D(2025, 6, 1), date_to=D(2025, 6, 30))
YEAR = dict(date_from=D(2025, 1, 1), date_to=D(2025, 12, 31))
ALL = dict(date_from=D(2022, 1, 1), date_to=D(2026, 12, 31))


def cases(db, sales: bool, full: bool):
    one = db.fetch_value
    head, lines, party, table = (("sales.sales_invoices", "sales.sales_invoice_lines", "customer", "party.customers") if sales
                                 else ("purch.purchase_invoices", "purch.purchase_invoice_lines", "supplier", "party.suppliers"))
    top = db.fetch_one(f"SELECT h.{party}_id AS id, p.name_ar AS name, p.code FROM {head} h JOIN {table} p ON p.id = h.{party}_id "
                       "GROUP BY 1, 2, 3 ORDER BY count(*) DESC, 1 LIMIT 1")
    item = db.fetch_one(f"SELECT l.item_id AS id, i.name, i.code, i.category_id FROM {lines} l JOIN inv.items i ON i.id = l.item_id "
                        "GROUP BY 1, 2, 3, 4 ORDER BY count(*) DESC, 1 LIMIT 1")
    wh = one("SELECT id FROM inv.warehouses WHERE is_default")
    no = one(f"SELECT invoice_no FROM {head} WHERE invoice_date >= '2026-11-20' AND status = 'posted' ORDER BY invoice_date, id LIMIT 1")
    kind = "sale" if sales else "purchase"
    src = one(f"SELECT i.invoice_no FROM {head.replace('invoices', 'returns')} r JOIN {lines.replace('invoice', 'return')} rl ON "
              f"rl.return_id = r.id JOIN {lines} sl ON sl.id = rl.source_line_id JOIN {head} i ON i.id = sl.invoice_id "
              "WHERE r.return_date BETWEEN '2026-11-01' AND '2026-12-31' ORDER BY r.id LIMIT 1")
    words = item["name"].split()
    last_word = f"{top['name']} {top['code']}"
    out = {"آخر شهرين": TWO, "آخر شهرين صفحة 7": {**TWO, "page": 7}, "آخر شهرين آخر صفحة": {**TWO, "page": "last"},
           "آخر شهرين كله (طباعة وإكسل)": {**TWO, "page_size": None}, "شهر مع المسودات": {**MONTH, "include_drafts": True},
           "شهر صفحات 37 سطر": {**MONTH, "page": 5, "page_size": 37}, "صفحة مش موجودة": {**MONTH, "page": 9999},
           "شهر فواتير بس": {**MONTH, "doc_kind": kind}, "سنة مرتجعات بس": {**YEAR, "doc_kind": "return", "page": "last"},
           "شهر بيان": {**MONTH, "stock_kind": "statement"}, "شهر نقدي": {**MONTH, "pay_kind": "cash"},
           "شهر من غير رقم إلكتروني": {**MONTH, "no_e_invoice": True}, "شهر مخزن": {**MONTH, "warehouse_id": wh, "page": 2},
           "طرف سنة": {**YEAR, f"{party}_id": top["id"]}, "صنف سنة": {**YEAR, "item_id": item["id"]},
           "فئة شهر": {**MONTH, "category_id": item["category_id"]}, "قبل أي حركة": dict(date_from=D(2020, 1, 1), date_to=D(2020, 12, 31)),
           "بحث رقم مستند": {**TWO, "search": no}, "بحث الفاتورة الأصلية": {**TWO, "search": src},
           "بحث اسم الطرف": {**TWO, "search": top["name"]}, "بحث اسم الطرف وكوده": {**TWO, "search": last_word},
           "بحث كلمة من صنف": {**TWO, "search": words[0], "page": 2}, "بحث صنف كامل": {**MONTH, "search": item["name"]},
           "بحث كود صنف": {**TWO, "search": item["code"]}, "بحث كلمتين بمسافة زيادة": {**MONTH, "search": "  ".join(words[:2])},
           "بحث بعلامة %": {**MONTH, "search": f"{words[0][:3]}%{item['code'][-2:]}"}, "بحث بعلامة _": {**MONTH, "search": no[:-1] + "_"},
           "بحث % لوحدها": {**MONTH, "search": "%"}, "بحث مسودة": {**MONTH, "search": "مسودة 12", "page": "last"},
           "بحث مالوش نتيجة": {**TWO, "search": "zzqq"}}
    if sales:
        out["شهر وهمي"] = {**MONTH, "include_fake": True, "doc_kind": "fake"}
    if full:
        out |= {"سنة صفحة 50": {**YEAR, "page": 50}, "5 سنين": ALL, "5 سنين صفحة 400": {**ALL, "page": 400},
                "5 سنين آخر صفحة": {**ALL, "page": "last"}, "5 سنين طرف": {**ALL, f"{party}_id": top["id"]},
                "5 سنين صنف": {**ALL, "item_id": item["id"]}, "5 سنين بحث اسم الطرف": {**ALL, "search": top["name"]},
                "5 سنين بحث كلمة من صنف": {**ALL, "search": words[0]}, "5 سنين بحث صنف كامل": {**ALL, "search": item["name"]},
                "5 سنين بحث رقم مستند": {**ALL, "search": no}, "5 سنين بحث مالوش نتيجة": {**ALL, "search": "zzqq"}}
    return out


def timed(db, run, kw):
    db.close()
    db.execute("SET statement_timeout = 0")
    db.execute("SET plan_cache_mode = force_custom_plan")        # الأصلي والجديد بنفس ظروف أول استخدام
    start = time.perf_counter()
    return run(**kw), time.perf_counter() - start


def main() -> int:
    common.banner()
    bad, out, full = 0, [], "full" in sys.argv
    for sales in (True, False):
        key, cls = ("sales", "SalesReport") if sales else ("purchase", "PurchaseReport")
        if {"sales", "purchases"} & set(sys.argv) and ("sales" if sales else "purchases") not in sys.argv:
            continue
        db = common.open_db()
        common.login_admin(db)
        module = __import__(f"app.services.{key}_report_service", fromlist=["x"])
        old = original(f"app/services/{key}_report_service.py", cls + "Service")(
            db, repository=original(f"app/repositories/{key}_report_repository.py", cls + "Repository")(db))
        new = getattr(module, cls + "Service")(db)
        print("== تقرير المبيعات" if sales else "== تقرير المشتريات", flush=True)
        for label, kw in cases(db, sales, full).items():
            if kw.get("page") == "last":
                kw = {**kw, "page": new.report(**{**kw, "page": 1})["pages"]}
            new.report(**kw)                                         # تسخين: البيانات في الذاكرة للاتنين
            b, after = timed(db, new.report, kw)
            a, before = timed(db, old.report, kw)
            same = a == b and [repr(r) for r in a["rows"]] == [repr(r) for r in b["rows"]]
            bad += not same
            out.append({"report": key, "case": label, "same": same, "before": before, "after": after, "lines": a["lines"]})
            print(f"  {'✅' if same else '❌'} {label:28} قبل {before:7.2f}ث ← بعد {after:6.2f}ث · {a['lines']:,} سطر · صفحة "
                  f"{a['page']} من {a['pages']}", flush=True)
            if not same:
                print("     ", {k: (a[k], b[k]) for k in a if k != "rows" and a[k] != b[k]}, len(a["rows"]), len(b["rows"]))
                print("     ", next(((x, y) for x, y in zip(a["rows"], b["rows"]) if repr(x) != repr(y)), None))
        db.close()
    (HERE / "results" / f"sales_purchases_p4{'_full' if full else ''}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
