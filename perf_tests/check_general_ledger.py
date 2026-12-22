"""المرحلة 3: دفتر الأستاذ قبل وبعد — نفس الصفوف والأرصدة بالظبط؟ وأسرع بقد إيه؟ (قراية بس).

    py -3.11 perf_tests/check_general_ledger.py          # فترات قصيرة (الأصلي بيخلص فيها)
    py -3.11 perf_tests/check_general_ledger.py full     # ومعاها 5 سنين (الأصلي بياخد دقايق)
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


def main() -> int:
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    from app.services.general_ledger_service import GeneralLedgerService

    db.execute("SET statement_timeout = 0")
    db.execute("SET plan_cache_mode = force_custom_plan")        # الأصلي والجديد بنفس ظروف أول استخدام
    old = original("app/services/general_ledger_service.py", "GeneralLedgerService")(
        db, repository=original("app/repositories/general_ledger_repository.py", "GeneralLedgerRepository")(db))
    new = GeneralLedgerService(db)
    acc = {a["code"]: a["id"] for a in new.accounts()}
    cust = db.fetch_one("SELECT customer_id AS id, c.name_ar AS name FROM sales.sales_invoices s JOIN party.customers c ON "
                        "c.id = s.customer_id WHERE NOT c.is_system GROUP BY 1, 2 ORDER BY count(*) DESC LIMIT 1")
    inv = db.fetch_value("SELECT source_no FROM acc.journal_entries WHERE source_type = 'sales_invoice' AND "
                         "entry_date = '2026-11-20' ORDER BY id LIMIT 1")
    two, month = dict(date_from=D(2026, 11, 1), date_to=D(2026, 12, 31)), dict(date_from=D(2025, 6, 1), date_to=D(2025, 6, 30))
    cases = {"آخر شهرين": two, "آخر شهرين صفحة 2": {**two, "page": 2}, "آخر شهرين صفحة 70 شهري": {**two, "page": 70, "monthly": True},
             "آخر شهرين آخر صفحة": {**two, "page": "last"}, "آخر شهرين كله من غير صفحات": {**two, "page_size": None, "monthly": True},
             "شهر مستوى 1": {**month, "level": 1, "page": 3}, "شهر مستوى 3 شهري": {**month, "level": 3, "monthly": True},
             "حساب العملاء سنة": dict(account_ids=[acc["1103"]], date_from=D(2025, 1, 1), date_to=D(2025, 12, 31), page=9, monthly=True),
             "شهر كل الحسابات الفاضية": {**month, "show_empty": True, "page": "last"},
             "عميل واحد 5 سنين": dict(date_from=D(2022, 1, 1), date_to=D(2026, 12, 31), party_kind="customer", party_id=cust["id"], monthly=True),
             "قبل أي حركة": dict(date_from=D(2021, 1, 1), date_to=D(2021, 12, 31), show_empty=True),
             "بحث باسم عميل": {**two, "search": cust["name"][:12]}, "بحث برقم فاتورة": {**two, "search": inv},
             "بحث كلمة صفحة 2 شهري": {**two, "search": "فاتورة", "page": 2, "monthly": True},
             "بحث اسم مورد مستوى 2": {**month, "search": "كابل", "level": 2}, "بحث مالوش نتيجة": {**two, "search": "zzqq"}}
    # أوامر التوريد ومراكزها من gen_projects.py
    order = db.fetch_one("SELECT p.id, p.cost_center_id AS cc FROM acc.projects p JOIN acc.journal_lines l ON "
                         "l.project_id = p.id GROUP BY 1, 2 ORDER BY count(*) DESC, 1 LIMIT 1")
    if order:
        five = dict(date_from=D(2022, 1, 1), date_to=D(2026, 12, 31))
        cases |= {"أمر توريد 5 سنين": {**five, "project_id": order["id"], "monthly": True},
                  "أمر توريد آخر شهرين": {**two, "project_id": order["id"], "show_empty": True},
                  "مركز تكلفة سنة مستوى 2": dict(date_from=D(2026, 1, 1), date_to=D(2026, 12, 31),
                                                  cost_center_id=order["cc"], level=2, page=2),
                  "بالمسودات 3 شهور": dict(date_from=D(2026, 10, 1), date_to=D(2026, 12, 31), include_drafts=True, page=40)}
    if "full" in sys.argv:
        cases["5 سنين"] = dict(date_from=D(2022, 1, 1), date_to=D(2026, 12, 31))
        cases["سنة صفحة 400 شهري"] = dict(date_from=D(2025, 1, 1), date_to=D(2025, 12, 31), page=400, monthly=True)
    out, bad = [], 0
    for label, kw in cases.items():
        if kw.get("page") == "last":
            kw = {**kw, "page": new.statement(**{**kw, "page": 1})["pages"]}
        if kw.get("date_from") != D(2022, 1, 1):
            old.statement(**{**kw, "page": 1})                         # تسخين: البيانات في الذاكرة للاتنين
        t = time.perf_counter()
        b = new.statement(**kw)
        t1 = time.perf_counter()
        a = old.statement(**kw)
        t2 = time.perf_counter()
        same = a == b
        bad += not same
        out.append({"case": label, "same": same, "before": t2 - t1, "after": t1 - t, "lines": a["lines"], "rows": len(a["rows"])})
        print(f"  {'✅' if same else '❌'} {label:28} قبل {t2 - t1:7.2f}ث ← بعد {t1 - t:6.2f}ث · {a['lines']:,} حركة · "
              f"{len(a['rows']):,} صف · صفحة {a['page']} من {a['pages']}", flush=True)
        if not same:
            print("     ", {k: (a[k], b[k]) for k in a if k != "rows" and a[k] != b[k]}, len(b["rows"]))
            print("     ", next(((x, y) for x, y in zip(a["rows"], b["rows"]) if x != y), None))
    (HERE / "results" / "general_ledger_p3.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
