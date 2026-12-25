"""الترقيم المتأخر بيكتب نفس اللي الكود القديم كان بيكتبه؟ — نفس المستندات بالكودين على النسخة المؤقتة، ومقارنة كل صف.

    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_same_written.py dump old.json    # من فولدر الكود القديم
    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_same_written.py dump new.json    # من الكود الجديد
    PYTHONUTF8=1 py -3.11 perf_tests/check_same_written.py diff old.json new.json

كل نوع مرتين: حفظ وترحيل مرة واحدة (آجل ونقدي)، ومسودة ← ترحيل ← إلغاء ← ترحيل. اللي بيتقارن: المستند وسطوره وتوزيعه وحركاته
وقيوده وسطورها والسجل كامل. ``dump`` بيرجّع كل حاجة (ROLLBACK) فالكودين بيبدأوا من نفس الأرصدة والأرقام بالظبط."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

# أرقام تعريفية وأوقات لازم تختلف بين تشغيلتين.
SKIP = {"id", "created_at", "updated_at", "posted_at", "at", "entry_id", "source_id", "source_line_id", "entity_id", "pair_id",
        "draft_no", "session_id", "request_id", "invoice_id", "return_id", "transfer_id", "expense_id", "voucher_id",
        "supplier_payment_id", "customer_receipt_id", "purchase_invoice_id", "sales_invoice_id", "source_invoice_id",
        "movement_id", "line_id"}


class Undo(Exception):
    pass


def clean(value):                                     # noqa: ANN001, ANN201
    """من غير الأرقام التعريفية، والأوقات و«مسودة رقم» جوه النصوص بعلامة ثابتة."""
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items() if k not in SKIP}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r"مسودة \d+", "مسودة #", value)
        return re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d\S*", "<وقت>", value)
    return value


def written(tx, doc, doc_id: int) -> dict:            # noqa: ANN001
    """كل صف المستند كتبه، بترتيب الكتابة."""
    def rows(sql: str, params: list) -> list:
        return [clean(r["row"]) for r in tx.fetch_all(sql, params)]
    kinds = {"sales_invoice": ["sales_receipt"], "purchase_invoice": ["purchase_payment"], "sales_return": ["sales_refund"],
             "purchase_return": ["purchase_refund"], "stock_transfer": ["transfer"]}.get(doc.counter, [])
    source = [[doc.counter, *kinds], doc_id]
    entries = [r["id"] for r in tx.fetch_all("SELECT id FROM acc.journal_entries WHERE source_type = ANY(%s) AND "
                                             "source_id = %s ORDER BY id", source)]
    out = {"المستند": rows(f"SELECT to_jsonb(t) AS row FROM {doc.table} t WHERE id = %s", [doc_id])}
    if "voucher" in doc.no:
        key = "supplier_payment_id" if doc.counter == "supplier_payment" else "customer_receipt_id"
        table = "cash.voucher_allocations" if doc.counter == "supplier_payment" else "cash.receipt_allocations"
        out["التوزيع"] = rows(f"SELECT to_jsonb(t) AS row FROM {table} t WHERE {key} = %s ORDER BY id", [doc_id])
    elif doc.counter != "expense":
        key = doc.no.replace("_no", "_id")
        out["السطور"] = rows(f"SELECT to_jsonb(t) AS row FROM {doc.table[:-1]}_lines t WHERE {key} = %s ORDER BY line_no", [doc_id])
    out["الحركات"] = rows("SELECT to_jsonb(t) AS row FROM inv.stock_movements t WHERE source_type = ANY(%s) AND "
                          "source_id = %s ORDER BY line_no", source)
    out["القيود"] = rows("SELECT to_jsonb(t) AS row FROM acc.journal_entries t WHERE id = ANY(%s) ORDER BY id", [entries])
    out["سطور القيود"] = rows("SELECT to_jsonb(t) AS row FROM acc.journal_lines t WHERE entry_id = ANY(%s) "
                              "ORDER BY entry_id, line_no", [entries])
    return out


def dump(path: Path) -> None:
    import check_network as net
    from app.database import db as db_module

    db = common.open_db()
    net.session(db)
    ctx = net.context(db)
    result: dict[str, dict] = {}
    supplier, customer = ctx["suppliers"][3], ctx["customers"][3]
    cash = {"pay_kind": "cash", "source_kind": "treasury", "treasury_id": ctx["treasury"], "bank_account_id": None}
    virtual = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_virtual ORDER BY seq LIMIT 1")
    try:
        with db.atomic() as tx:
            first_log = tx.fetch_value("SELECT max(id) FROM sec.audit_log")
            jobs = []
            for kind in ("sale", "purchase", "transfer", "receipt", "payment", "expense"):
                data = net.job(ctx, kind, 3, 1)
                jobs.append((kind, "آجل", data))
                if kind in ("sale", "purchase"):
                    jobs.append((kind, "نقدي", {**data, **cash}))
                if kind == "transfer":
                    jobs.append((kind, "للوهمي", {**data, "to_warehouse_id": virtual}))
            for kind in ("sale_return", "purchase_return"):
                for data in net.device_jobs(db, ctx, kind, 7, 2):
                    jobs.append((kind, "نقدي" if any(j[0] == kind for j in jobs) else "آجل",
                                 {**data, **cash} if any(j[0] == kind for j in jobs) else data))
            for kind, invoice, party in (("payment", "purchase", supplier), ("receipt", "sale", customer)):
                source = net.DOCS[invoice].open(db).save_draft(None, net.job(ctx, invoice, 3, 1), post=True)
                key = "purchase_invoice_id" if kind == "payment" else "sales_invoice_id"
                jobs.append((kind, "موزّع على فاتورة", {**net.job(ctx, kind, 3, 1), "party_id": party,
                                                         "allocations": [{key: source, "amount": "100"}]}))
            for kind, label, data in jobs:
                doc = net.DOCS[kind]
                service = doc.open(db)
                once = service.save_draft(None, data, post=True)
                result[f"{doc.name} · {label} · مرة واحدة"] = written(tx, doc, once)
                if kind.endswith("return") or label.startswith("موزّع"):
                    service.unpost(once)              # الكمية / المتبقي اتستهلكوا ← نفس المستند بيتلغى ويترحّل
                    again = once
                else:
                    again = service.save_draft(None, data)
                    service.post(again)
                    service.unpost(again)
                service.post(again)
                result[f"{doc.name} · {label} · إلغاء وترحيل"] = written(tx, doc, again)
            result["السجل"] = {"السجل": [clean(r["row"]) for r in tx.fetch_all(
                "SELECT to_jsonb(a) AS row FROM sec.audit_log a WHERE id > %s ORDER BY id", [first_log])]}
            tx.execute("SET CONSTRAINTS ALL IMMEDIATE")          # فحوصات آخر العملية بتشتغل قبل الرجوع
            raise Undo
    except Undo:
        pass
    assert db_module._default is db
    db.close()
    path.write_text(json.dumps(result, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"{len(result) - 1} مستند · {len(result['السجل']['السجل'])} سطر سجل ← {path}")


def differences(a, b, where: str = "") -> list[str]:  # noqa: ANN001
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in sorted({*a, *b}) for x in differences(a.get(k), b.get(k), f"{where}.{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [x for n, (p, q) in enumerate(zip(a, b)) for x in differences(p, q, f"{where}[{n}]")]
    return [] if a == b else [f"{where}: {str(a)[:120]} ≠ {str(b)[:120]}"]


def diff(old: Path, new: Path) -> None:
    a, b = (clean(json.loads(p.read_text(encoding="utf-8"))) for p in (old, new))
    bad = 0
    for name in sorted({*a, *b}, key=list(a).index):
        found = differences(a.get(name), b.get(name))
        bad += len(found)
        rows = " · ".join(f"{k} {len(v)}" for k, v in a[name].items())
        print(f"{'❌' if found else '✅'} {name} ({rows})")
        for line in found[:6]:
            print("     ", line)
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")


if __name__ == "__main__":
    if sys.argv[1:2] == ["dump"] and len(sys.argv) == 3 and common.TEST_DB != "erp_perf_test":
        common.banner()
        dump(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["diff"] and len(sys.argv) == 4:
        diff(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        sys.exit(__doc__)
