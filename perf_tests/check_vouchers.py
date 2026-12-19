"""المرحلة 11: تقارير سندات القبض والصرف والمصروفات قبل وبعد — نفس النتيجة بالظبط؟ وأسرع بقد إيه؟ (قراية بس).

    py -3.11 perf_tests/check_vouchers.py [receipts|payments|expenses] [full]      # full = ومعاها 5 سنين

كل قياس على اتصال جديد (العملية بتبطأ بعد ~3 ث شغل متواصل على الجهاز ده)، والأصلي من ``git show HEAD``.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_sales_purchases import timed  # noqa: E402
from check_stock_docs import original  # noqa: E402

D = dt.date
TWO = dict(date_from=D(2026, 11, 1), date_to=D(2026, 12, 31))
MONTH = dict(date_from=D(2025, 6, 1), date_to=D(2025, 6, 30))
YEAR = dict(date_from=D(2025, 1, 1), date_to=D(2025, 12, 31))
ALL = dict(date_from=D(2022, 1, 1), date_to=D(2026, 12, 31))
REPORTS = {"receipts": ("receipt", "ReceiptReport", "تقرير سندات القبض"),
           "payments": ("payment", "PaymentReport", "تقرير سندات الصرف"),
           "expenses": ("expense", "ExpenseReport", "تقرير المصروفات")}


def cases(db, key: str, full: bool):
    one = db.fetch_value
    tre = one("SELECT id FROM cash.treasuries ORDER BY seq LIMIT 1")
    bank = one("SELECT id FROM cash.bank_accounts ORDER BY id LIMIT 1")
    project = one("SELECT id FROM acc.projects ORDER BY id LIMIT 1")
    out = {"آخر شهرين": TWO, "آخر شهرين صفحة 2": {**TWO, "page": 2}, "آخر شهرين آخر صفحة": {**TWO, "page": "last"},
           "آخر شهرين كله (طباعة وإكسل)": {**TWO, "page_size": None}, "شهر مع المسودات": {**MONTH, "include_drafts": True},
           "شهر صفحات 37 سطر": {**MONTH, "page": 5, "page_size": 37}, "صفحة مش موجودة": {**MONTH, "page": 9999},
           "شهر خزائن": {**MONTH, "source_kind": "treasury"}, "سنة بنوك آخر صفحة": {**YEAR, "source_kind": "bank", "page": "last"},
           "سنة خزنة": {**YEAR, "treasury_id": tre}, "سنة حساب بنكي": {**YEAR, "bank_account_id": bank},
           "سنة جنيه": {**YEAR, "currency_code": "EGP", "page": 3}, "سنة دولار": {**YEAR, "currency_code": "USD"},
           "سنة أمر توريد": {**YEAR, "project_id": project}, "قبل أي حركة": dict(date_from=D(2020, 1, 1), date_to=D(2020, 12, 31)),
           "بحث مسودة": {**MONTH, "search": "مسودة 1", "include_drafts": True}, "بحث مالوش نتيجة": {**TWO, "search": "zzqq"},
           "بحث % لوحدها": {**MONTH, "search": "%"}, "بحث بعلامة _": {**MONTH, "search": "_"}}
    if key == "expenses":
        table, date_col, no_col = "exp.expenses", "expense_date", "expense_no"
        top = db.fetch_one("SELECT t.id, t.name_ar AS name, t.parent_id FROM exp.expenses e JOIN exp.expense_types t "
                           "ON t.id = e.expense_type_id GROUP BY t.id ORDER BY count(*) DESC, t.id LIMIT 1")
        payee = one("SELECT payee FROM exp.expenses WHERE payee <> '' ORDER BY id DESC LIMIT 1")
        out |= {"سنة نوع": {**YEAR, "expense_type_id": top["id"]}, "شهر عليها ضريبة": {**MONTH, "with_vat": True},
                "سنة نوع وضريبة وخزائن": {**YEAR, "expense_type_id": top["id"], "with_vat": True, "source_kind": "treasury"},
                "بحث اسم النوع": {**TWO, "search": top["name"]}, "بحث المستلم": {**TWO, "search": payee or "شركة"}}
        if top["parent_id"]:
            out["سنة نوع رئيسي (بفروعه)"] = {**YEAR, "expense_type_id": top["parent_id"], "page": 2}
        big = {"5 سنين نوع": {**ALL, "expense_type_id": top["id"]}, "5 سنين عليها ضريبة": {**ALL, "with_vat": True},
               "5 سنين بحث اسم النوع": {**ALL, "search": top["name"]}}
    else:
        party = "customer" if key == "receipts" else "supplier"
        table = f"cash.{party}_{'receipts' if key == 'receipts' else 'payments'}"
        date_col, no_col = "voucher_date", "voucher_no"
        top = db.fetch_one(f"SELECT p.id, p.name_ar AS name FROM {table} v JOIN party.{party}s p ON p.id = v.{party}_id "
                           "GROUP BY p.id ORDER BY count(*) DESC, p.id LIMIT 1")
        out |= {"سنة طرف": {**YEAR, f"{party}_id": top["id"]}, "شهر فيها دفعة مقدمة": {**MONTH, "with_advance": True},
                "سنة طرف ودفعة مقدمة وبنوك": {**YEAR, f"{party}_id": top["id"], "with_advance": True, "source_kind": "bank"},
                "بحث اسم الطرف": {**TWO, "search": top["name"]}}
        big = {"5 سنين طرف": {**ALL, f"{party}_id": top["id"]}, "5 سنين فيها دفعة مقدمة": {**ALL, "with_advance": True},
               "5 سنين بحث اسم الطرف": {**ALL, "search": top["name"]}}
    no = one(f"SELECT {no_col} FROM {table} WHERE {date_col} >= '2026-11-20' AND status = 'posted' ORDER BY {date_col}, id LIMIT 1")
    out |= {"بحث رقم مستند": {**TWO, "search": no}, "بحث رقم ناقص حرف": {**TWO, "search": (no or "x")[:-1]}}
    if full:
        out |= {"سنة صفحة 20": {**YEAR, "page": 20}, "5 سنين": ALL, "5 سنين صفحة 100": {**ALL, "page": 100},
                "5 سنين آخر صفحة": {**ALL, "page": "last"}, "5 سنين مع المسودات": {**ALL, "include_drafts": True},
                "5 سنين خزائن": {**ALL, "source_kind": "treasury"}, "5 سنين دولار": {**ALL, "currency_code": "USD"},
                "5 سنين أمر توريد": {**ALL, "project_id": project}, "5 سنين بحث رقم مستند": {**ALL, "search": no},
                "5 سنين بحث مالوش نتيجة": {**ALL, "search": "zzqq"}, **big}
    return out


def main() -> int:
    common.banner()
    bad, out, full = 0, [], "full" in sys.argv
    picked = [k for k in REPORTS if k in sys.argv] or list(REPORTS)
    for key in picked:
        name, cls, title = REPORTS[key]
        db = common.open_db()
        common.login_admin(db)
        module = __import__(f"app.services.{name}_report_service", fromlist=["x"])
        old = original(f"app/services/{name}_report_service.py", cls + "Service")(
            db, repository=original(f"app/repositories/{name}_report_repository.py", cls + "Repository")(db))
        new = getattr(module, cls + "Service")(db)
        print("== " + title, flush=True)
        for label, kw in cases(db, key, full).items():
            if kw.get("page") == "last":
                kw = {**kw, "page": new.report(**{**kw, "page": 1})["pages"]}
            new.report(**kw)                                         # تسخين: البيانات في الذاكرة للاتنين
            b, after = timed(db, new.report, kw)
            a, before = timed(db, old.report, kw)
            same = a == b and [repr(r) for r in a["rows"]] == [repr(r) for r in b["rows"]]
            bad += not same
            out.append({"report": key, "case": label, "same": same, "before": before, "after": after, "docs": a["docs"]})
            print(f"  {'✅' if same else '❌'} {label:30} قبل {before:7.2f}ث ← بعد {after:6.2f}ث · {a['docs']:,} مستند · صفحة "
                  f"{a['page']} من {a['pages']} · {len(a['rows'])} صف", flush=True)
            if not same:
                print("     ", {k: (a[k], b[k]) for k in a if k != "rows" and a[k] != b[k]}, len(a["rows"]), len(b["rows"]))
                print("     ", next(((x, y) for x, y in zip(a["rows"], b["rows"]) if repr(x) != repr(y)), None))
        db.close()
    (HERE / "results" / f"vouchers_p11{'_full' if full else ''}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
