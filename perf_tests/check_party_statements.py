"""المرحلة 9: كشف كل العملاء / كل الموردين (إجمالي وتفصيلي) قبل وبعد — نفس النتيجة بالظبط؟ وأسرع بقد إيه؟ (قراية بس).

    py -3.11 perf_tests/check_party_statements.py [full] [customer|supplier]

الأصلي = استعلامات آخر commit (``lines`` و``detail_totals`` و``by_type``) على نفس الخدمة. كل قياس على اتصال جديد
وذاكرة نضيفة (السبب في ``check_sales_purchases.py`` و``check_debt_reports.py``).
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_debt_reports import measured  # noqa: E402
from check_stock_docs import original  # noqa: E402

D = dt.date
TWO = dict(date_from=D(2026, 11, 1), date_to=D(2026, 12, 31))
ALL = dict(date_from=D(2022, 1, 1), date_to=D(2026, 12, 31))
YEAR = dict(date_from=D(2025, 1, 1), date_to=D(2025, 12, 31))
MONTH = dict(date_from=D(2025, 6, 1), date_to=D(2025, 6, 30))
NONE = dict(date_from=D(2020, 1, 1), date_to=D(2020, 12, 31))
PARTIES = {"customer": ("customer_statement", "Customer", "العملاء", "party.customers", "sales_invoice", "customer_receipt"),
           "supplier": ("supplier_statement", "Supplier", "الموردين", "party.suppliers", "purchase_invoice", "supplier_payment")}


def old_repository(db, new_cls):
    """Repository الطرف باستعلامات آخر commit."""
    from app.repositories.cash_statement_repository import CashStatementRepository

    old = original("app/repositories/party_statement_repository.py", "PartyStatementRepository")
    return type("Old" + new_cls.__name__, (new_cls,), {
        "lines": old.lines, "detail_totals": old.detail_totals, "by_type": CashStatementRepository.by_type})(db)


def cases(db, party, table, invoice, voucher, full):
    one = db.fetch_one(f"SELECT p.id, p.name_ar AS name, p.code FROM {table} p JOIN acc.journal_lines l ON l.{party}_id = p.id "
                       "GROUP BY p.id ORDER BY count(*) DESC, p.id LIMIT 1")
    no = db.fetch_value(f"SELECT e.entry_no FROM acc.journal_entries e JOIN acc.journal_lines l ON l.entry_id = e.id "
                        f"WHERE l.{party}_id IS NOT NULL AND e.entry_date >= '2026-11-20' AND e.status = 'posted' ORDER BY e.id LIMIT 1")
    project = db.fetch_value(f"SELECT project_id FROM acc.journal_lines WHERE {party}_id IS NOT NULL AND project_id IS NOT NULL "
                             "GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    out = {"الفتح العادي (آخر شهرين)": TWO, "5 سنين": ALL}
    more = {"5 سنين صفحة 300": {**ALL, "page": 300}, "5 سنين آخر صفحة": {**ALL, "page": "last"},
            "5 سنين صفحة مش موجودة": {**ALL, "page": 99999}, "5 سنين صفحات 37 سطر": {**ALL, "page": 4000, "page_size": 37},
            "5 سنين فواتير بس صفحة 50": {**ALL, "source_type": invoice, "page": 50},
            "5 سنين سندات بس آخر صفحة": {**ALL, "source_type": voucher, "page": "last"},
            "5 سنين بحث باسم طرف": {**ALL, "search": one["name"]}, "5 سنين بحث بكود طرف صفحة 2": {**ALL, "search": one["code"], "page": 2},
            "5 سنين بحث برقم قيد": {**ALL, "search": no}, "5 سنين بحث + نوع": {**ALL, "search": one["name"].split()[0], "source_type": invoice, "page": 3},
            "5 سنين بحث مالوش نتيجة": {**ALL, "search": "zzqq"}, "5 سنين جنيه": {**ALL, "currency": "EGP", "page": 7},
            "5 سنين دولار": {**ALL, "currency": "USD"}, "سنة مع المسودات": {**YEAR, "include_drafts": True, "page": "last"},
            "شهر": MONTH, "شهرين صفحة 5": {**TWO, "page": 5}, "قبل أي حركة": NONE,
            "طرف واحد 5 سنين (مااتغيّرش)": {**ALL, f"{party}_id": one["id"]}}
    if project:
        more["5 سنين أمر توريد"] = {**ALL, "project_id": project}
    return out | more if full else out


def main() -> int:
    common.banner()
    full = "full" in sys.argv
    wanted = [p for p in PARTIES if p in sys.argv] or list(PARTIES)
    db = common.open_db()
    common.login_admin(db)
    out, bad = [], 0
    for party in wanted:
        key, cls, title, table, invoice, voucher = PARTIES[party]
        module = __import__(f"app.services.{key}_service", fromlist=["x"])
        repo_cls = getattr(__import__(f"app.repositories.{key}_repository", fromlist=["x"]), cls + "StatementRepository")
        todo = cases(db, party, table, invoice, voucher, full)
        for detail in (False, True):
            service = getattr(module, cls + ("Detail" if detail else "") + "StatementService")
            new, old = service(db), service(db, repository=old_repository(db, repo_cls))
            print(f"== كشف كل {title} {'تفصيلي' if detail else 'إجمالي'}", flush=True)
            labels = list(todo) if not detail else [k for k in todo if k in (
                "الفتح العادي (آخر شهرين)", "5 سنين", "5 سنين صفحة 300", "5 سنين آخر صفحة", "5 سنين فواتير بس صفحة 50",
                "5 سنين بحث باسم طرف", "سنة مع المسودات", "طرف واحد 5 سنين (مااتغيّرش)")]
            for label in labels:
                kw = {f"{party}_id": None, **todo[label]}
                if kw.get("page") == "last":
                    kw["page"] = new.statement(**{**kw, "page": 1})["pages"]
                size = new.statement(**kw)["shown"]                  # تسخين: البيانات في الذاكرة للاتنين
                b, after = measured(db, new.statement, kw)
                a, before = measured(db, old.statement, kw)
                ok = a == b
                bad += not ok
                out.append({"party": party, "detail": detail, "case": label, "same": ok, "before": before, "after": after, "rows": size})
                print(f"  {'✅' if ok else '❌'} {label:32} قبل {before:7.2f}ث ← بعد {after:6.2f}ث · {size:,} سطر", flush=True)
    (HERE / "results" / f"party_statements_p9{'_full' if full else ''}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
