"""فاتورة الشراء والمرتجعات والتحويل والبيع بعد تعديل القفل بيكتبوا نفس اللي الأصلي بيكتبه؟ (erp_perf_test بس).

    py -3.11 perf_tests/check_stock_docs.py

كل مستند بيتعمل بالنسخة الأصلية (git show HEAD) وبالجديدة **من نفس حالة القاعدة بالظبط**: جوه transaction بترجع بعد القراية،
فالمقارنة على كل القيم (الأرقام والمتوسطات والأرصدة والقيود والسجل) من غير الأرقام التعريفية والأوقات بس. مابيسيبش أثر.
"""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

KINDS = {"purchase": ("purchase_invoice", "PurchaseInvoice", "purch.purchase_invoices", "purch.purchase_invoice_lines", "invoice_id"),
         "purchase_return": ("purchase_return", "PurchaseReturn", "purch.purchase_returns", "purch.purchase_return_lines", "return_id"),
         "sale_return": ("sales_return", "SalesReturn", "sales.sales_returns", "sales.sales_return_lines", "return_id"),
         "transfer": ("stock_transfer", "StockTransfer", "inv.stock_transfers", "inv.stock_transfer_lines", "transfer_id"),
         "sale": ("sales_invoice", "SalesInvoice", "sales.sales_invoices", "sales.sales_invoice_lines", "invoice_id")}
DROP = {"id", "created_at", "updated_at", "posted_at", "draft_no", "entry_id", "invoice_id", "return_id", "transfer_id",
        "source_id", "entity_id", "at", "pair_id", "logged_at"}


def original(rel: str, name: str, ref: str = "HEAD"):
    """الملف زي ما هو في آخر commit (أو في ``ref``)، متحمّل في الذاكرة."""
    source = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=common.ROOT, capture_output=True, check=True).stdout
    module = types.ModuleType("original_" + Path(rel).stem)
    sys.modules[module.__name__] = module
    exec(compile(source.decode("utf-8"), "original:" + rel, "exec"), module.__dict__)
    return getattr(module, name)


def with_average(ref: str) -> None:
    """ملفات المتوسط القديمة من ``ref`` بتنده ``average_costs`` اللي اتشالت من البرنامج: بترجع لحد آخر السكريبت."""
    from app.repositories.stock_count_repository import StockCountRepository

    old = original("app/repositories/stock_count_repository.py", "StockCountRepository", ref)
    if hasattr(old, "average_costs"):
        StockCountRepository.average_costs = old.average_costs


def clean(rows):
    def value(v):
        text = re.sub(r"مسودة \d+", "مسودة #", str(v))
        return re.sub(r"'(id|draft_no|row_id|invoice_id|return_id|transfer_id|created_at|updated_at|posted_at)': [^,}]+(\([^)]*\))?", "", text)
    return [{k: value(v) for k, v in r.items() if k not in DROP} for r in rows]


def written(db, kind, doc, audit_from, items):
    _f, _c, table, lines, key = KINDS[kind]
    f = db.fetch_all
    entries = f("SELECT * FROM acc.journal_entries WHERE source_id = %s AND created_at >= now() ORDER BY id", [doc])
    return {"المستند": clean(f(f"SELECT * FROM {table} WHERE id = %s", [doc])),
            "السطور": clean(f(f"SELECT * FROM {lines} WHERE {key} = %s ORDER BY line_no", [doc])),
            "حركات المخزن": clean(f("SELECT * FROM inv.stock_movements WHERE source_id = %s AND item_id = ANY(%s) AND "
                                    "created_at >= now() ORDER BY line_no", [doc, items])),
            "القيود": clean(entries),
            "سطور القيود": clean(f("SELECT * FROM acc.journal_lines WHERE entry_id = ANY(%s) ORDER BY entry_id, line_no",
                                   [[e["id"] for e in entries]])),
            "أرصدة الأصناف": clean(f("SELECT * FROM inv.stock_balances WHERE item_id = ANY(%s) ORDER BY item_id, "
                                     "warehouse_id, stock_kind", [items])),
            "السجل": clean(f("SELECT action, entity, record_label FROM sec.audit_log WHERE id > %s ORDER BY id", [audit_from]))}


def main() -> int:
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    import psycopg
    import concurrency_docs as docs

    svc = docs.services(db)
    wh = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
    ctx = {"wh": wh, "wh2": db.fetch_value("SELECT id FROM inv.warehouses WHERE NOT is_default AND NOT is_virtual AND "
                                           "is_active ORDER BY id LIMIT 1"),
           "vat": db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'"),
           "p_reason": db.fetch_value("SELECT id FROM purch.return_reasons ORDER BY id LIMIT 1"),
           "s_reason": db.fetch_value("SELECT id FROM sales.return_reasons ORDER BY id LIMIT 1"),
           "customers": [r["id"] for r in db.fetch_all("SELECT id FROM party.customers WHERE NOT is_system ORDER BY id LIMIT 2")],
           "suppliers": [r["id"] for r in db.fetch_all("SELECT id FROM party.suppliers WHERE seq > 0 AND is_active ORDER BY id LIMIT 2")],
           "items": [r["item_id"] for r in db.fetch_all("SELECT item_id FROM inv.stock_balances WHERE warehouse_id = %s AND "
                                                          "stock_kind = 'invoice' ORDER BY qty DESC LIMIT 3", [wh])]}
    bad = parts = 0
    for kind, (file, cls, *_rest) in KINDS.items():
        if kind == "sale":
            body = [{"item_id": i, "qty": "2", "unit_price": "100", "tax_code_id": ctx["vat"]} for i in reversed(ctx["items"])]
            data = {"invoice_date": docs.DAY, "customer_id": ctx["customers"][0], "warehouse_id": wh, "currency_code": "EGP",
                    "pay_kind": "credit", "due_date": docs.DAY, "lines": body}
        else:
            jobs = docs.prepare(db, svc, ctx, kind, 1, 3)[0]
            data = {**jobs[0][4], "lines": [ln for j in jobs for ln in j[4]["lines"]][::-1]}        # 3 أصناف بالعكس
        new_service = getattr(importlib.import_module(f"app.services.{file}_service"), cls + "Service")
        old_service = original(f"app/services/{file}_service.py", cls + "Service")
        old_repo = original(f"app/repositories/{file}_repository.py", cls + "Repository")
        for path in ("حفظ + ترحيل", "مسودة ← تعديل ← ترحيل"):
            got = []
            for service in (old_service(db, repository=old_repo(db)), new_service(db)):
                with db.transaction():
                    audit_from = db.fetch_value("SELECT coalesce(max(id), 0) FROM sec.audit_log")
                    if path == "حفظ + ترحيل":
                        doc = service.save_draft(None, data, post=True)
                    else:
                        doc = service.save_draft(None, {**data, "lines": data["lines"][:1]})
                        service.save_draft(doc, data)
                        service.post(doc)
                    got.append(written(db, kind, doc, audit_from, ctx["items"]))
                    raise psycopg.Rollback
            for part in got[0]:
                a, b = got[0][part], got[1][part]
                no_entry = kind == "transfer" and "القيود" in part          # بين مخزنين حقيقيين مالوش قيد أصلاً
                ok = a == b and (bool(a) or no_entry)
                parts += 1
                bad += not ok
                if not ok:
                    print(f"  ❌ {docs.NAMES.get(kind, 'فاتورة بيع')} · {path} · {part}: {len(a)} / {len(b)} صف")
                    for x, y in zip(a, b):
                        print("     ", {k: (x[k], y.get(k)) for k in x if x[k] != y.get(k)})
            print(f"  {docs.NAMES.get(kind, 'فاتورة بيع'):16} {path}: " + " · ".join(f"{k} {len(v)}" for k, v in got[0].items()), flush=True)
    print(f"كله مطابق ✅ ({parts} مقارنة)" if not bad else f"فيه {bad} فرق من {parts} ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
