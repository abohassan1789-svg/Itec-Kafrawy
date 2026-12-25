"""تجربة حل «طابور عدّاد ترقيم فواتير البيع» — على erp_perf_test بس، ومن غير أي تعديل في app/.

    اتنفّذ في البرنامج بطريقة أأمن (0086 — القيد مسودة لحد الرقم) ← ماتشغّلش install ولا patch تاني، والباقي للمقارنة.

    py -3.11 perf_tests/fix_numbering.py install     # الاستثناء في دالتين الحماية (قاعدة الاختبار بس)
    py -3.11 perf_tests/fix_numbering.py restore     # يرجّع الدالتين لأصلهم بالظبط
    py -3.11 perf_tests/fix_numbering.py check       # فاتورتين زي بعض (الأصلي / الحل) ومقارنة كل اللي اتكتب

الأصل: رقم الفاتورة بيتاخد أول الترحيل ← صف العدّاد مقفول طول (المخزن + التكلفة + القيد + السجل) لحد COMMIT.
الحل: المخزن والقيد يتعملوا برقم مؤقت «~id» ← الرقم الرسمي آخر خطوة ← يتكتب مكان المؤقت ← COMMIT.
من غير فجوات: الرقم لسه بيتاخد جوه نفس الـ transaction.
الدالتين بيسمحوا بتغيير الرقم في حالة واحدة بس: القديم مؤقت (بيبدأ بـ ~).
"""

from __future__ import annotations

import json
import re
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

ORIGINALS = HERE / "state" / "fix_numbering_originals.json"
MARK = "/* perf: provisional number */"
FUNCS = {
    "inv.stock_movements_guard()": (
        "IF TG_OP = 'UPDATE' THEN\n        IF (NEW.source_type",
        "IF TG_OP = 'UPDATE' THEN " + MARK + """
        IF OLD.source_no LIKE '~%' AND NEW.source_no NOT LIKE '~%'
           AND (to_jsonb(NEW) - 'source_no') = (to_jsonb(OLD) - 'source_no') THEN
            RETURN NEW;
        END IF;
        IF (NEW.source_type"""),
    "acc.journal_entries_guard()": (
        "IF OLD.status = 'posted' THEN\n        IF NEW.status = 'posted' THEN",
        "IF OLD.status = 'posted' THEN " + MARK + """
        IF NEW.status = 'posted' AND OLD.source_no LIKE '~%' AND NEW.source_no NOT LIKE '~%'
           AND (to_jsonb(NEW) - 'source_no' - 'description' - 'row_version' - 'updated_at') =
               (to_jsonb(OLD) - 'source_no' - 'description' - 'row_version' - 'updated_at') THEN
            RETURN NEW;
        END IF;
        IF NEW.status = 'posted' THEN"""),
}


def _def(db, func: str) -> str:
    return db.fetch_value("SELECT pg_get_functiondef(%s::regprocedure)", [func])


def install(db) -> None:
    current = {f: _def(db, f) for f in FUNCS}
    if all(MARK in d for d in current.values()):
        print("متركّب بالفعل.")
        return
    if any(MARK in d for d in current.values()):
        sys.exit("متركّب نصه — اعمل restore الأول.")
    ORIGINALS.write_text(json.dumps(current, ensure_ascii=False, indent=1), encoding="utf-8")
    with db.atomic() as tx:
        for func, (anchor, new) in FUNCS.items():
            if current[func].count(anchor) != 1:
                raise RuntimeError(f"{func}: مكان التعديل مش واضح ({current[func].count(anchor)})")
            tx.execute(current[func].replace(anchor, new).replace("%", "%%"), [])
    print("اتركّب على قاعدة الاختبار:", all(MARK in _def(db, f) for f in FUNCS))


def restore(db) -> None:
    saved = json.loads(ORIGINALS.read_text(encoding="utf-8"))
    with db.atomic() as tx:
        for func in FUNCS:
            tx.execute(saved[func].replace("%", "%%"), [])
    print("رجع للأصل بالظبط:", all(_def(db, f) == saved[f] for f in FUNCS))


def patch() -> None:
    """يبدّل ``SalesInvoiceService._post`` في الذاكرة بس (نفس الخطوات — الرقم في الآخر)."""
    from app.security.session import SESSION
    from app.services import sales_invoice_service as m
    from app.services.posting_service import PostingLine  # noqa: F401  (نفس الوحدة الأصلية)

    cls = m.SalesInvoiceService
    if getattr(cls, "_late_number", False):
        return
    original = cls._post

    def _post(self, tx, invoice_id, before, expected_version=None):
        if before.get("invoice_no"):                 # واخدة رقم قبل كده ← مفيش عدّاد أصلاً
            return original(self, tx, invoice_id, before, expected_version)
        self._check_credit(tx, before)
        temp = f"~{invoice_id}"
        v = self._snapshot(tx, invoice_id)
        stock_lines = [ln for ln in v["lines"] if not ln["is_service"]]
        costs = []
        records = []                                  # سجل القيود يتكتب بالرقم الرسمي
        self.posting._record = lambda _tx, *a: records.append(a)
        try:
            if stock_lines:
                moved = self.ledger.post(
                    tx, doc_type=self.DOC_TYPE, source_id=invoice_id, source_no=temp, movement_date=v["invoice_date"],
                    lines=[m.StockLine(ln["item_id"], ln["warehouse_id"], -Decimal(ln["base_qty"]), v["stock_kind"])
                           for ln in stock_lines], allow_negative=self.can_negative())
                by_no = {int(x["line_no"]): -Decimal(x["booked_value"]) for x in moved}
                costs = [(ln["category_id"], by_no.get(n, m.ZERO)) for n, ln in enumerate(stock_lines, start=1)]
            if Decimal(v["total_base"]) or any(c for _k, c in costs):
                note = v["description"] or "فاتورة بيع"
                ref = v["customer_ref"] or v["e_invoice_no"]
                self.posting.post_document(
                    tx, doc_type=self.DOC_TYPE, source_id=invoice_id, source_no=temp, entry_date=v["invoice_date"],
                    description=f"{note} — {v['customer_name']}", reference=ref,
                    lines=self._posting_lines(v, v["lines"], costs), cost_center_id=v["project_cost_center_id"],
                    project_id=v["project_id"])
                if v["pay_kind"] == "cash" and Decimal(v["total_base"]):
                    self.posting.post_document(
                        tx, doc_type=m.RECEIPT_DOC, source_id=invoice_id, source_no=temp,
                        entry_date=v["invoice_date"],
                        description=f"قبض نقدي لفاتورة البيع {temp} — {v['customer_name']}", reference=ref,
                        lines=self._receipt_lines(v, v["lines"]), project_id=v["project_id"])
        finally:
            del self.posting._record                  # يرجع لدالة الكلاس
        # ---- من هنا بس العدّاد مقفول ----
        updated = self.repository.set_status(invoice_id, "posted", SESSION.user_id, ex=tx,
                                             expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=self.ENTITY, entity_id=invoice_id)
        v = self._snapshot(tx, invoice_id)
        no = v["invoice_no"]
        if stock_lines:
            tx.execute("UPDATE inv.stock_movements SET source_no = %s WHERE source_type = %s AND source_id = %s",
                       [no, self.DOC_TYPE, invoice_id])
        for action, entry_id, b, a in records:
            tx.execute("UPDATE acc.journal_entries SET source_no = %s, description = replace(description, %s, %s) "
                       "WHERE id = %s", [no, temp, no, entry_id])
            a = {**a, "source_no": no, "description": (a.get("description") or "").replace(temp, no)}
            self.posting._record(tx, action, entry_id, b, a)
        self._record(tx, "post", invoice_id, before, v)
        return v

    cls._post, cls._late_number = _post, True

    # منع الـ deadlock: الأصلي بياخد FOR SHARE على العميل والصنف وهو بيكتب المسودة (triggers) وبعدين يرقّيهم وقت
    # الترحيل ← جهازين على نفس الصنف / العميل بيقفوا لبعض. الحل: القفل القوي من الأول وبترتيب ثابت
    # (العميل ← الأصناف بالترتيب ← العدّاد).
    from app.repositories.sales_invoice_repository import SalesInvoiceRepository as Repo

    insert_invoice, replace_lines = Repo.insert_invoice, Repo.replace_lines

    def locked_insert(self, data, ex):
        self.customer(int(data["customer_id"]), ex=ex, for_update=True)
        return insert_invoice(self, data, ex=ex)

    def locked_lines(self, invoice_id, lines, ex):
        ex.fetch_all("SELECT id FROM inv.items WHERE id = ANY(%s) ORDER BY id FOR NO KEY UPDATE",
                     [sorted({int(ln["item_id"]) for ln in lines})])
        return replace_lines(self, invoice_id, lines, ex=ex)

    Repo.insert_invoice, Repo.replace_lines = locked_insert, locked_lines


# ---- التأكد إن الحل بيكتب نفس اللي الأصلي بيكتبه ---------------------------------
def _written(db, inv: int) -> dict:
    """كل اللي الفاتورة كتبته — من غير الأرقام التعريفية والأوقات اللي لازم تختلف."""
    no = db.fetch_value("SELECT invoice_no FROM sales.sales_invoices WHERE id = %s", [inv])
    drop = {"id", "created_at", "updated_at", "posted_at", "draft_no", "row_version", "entry_id", "invoice_id",
            "source_id", "kind_qty_after", "kind_value_after", "wh_qty_after", "day_seq", "at", "entity_id"}

    def clean(rows):
        return [{k: (re.sub(r"مسودة \d+", "مسودة #", str(x)).replace(no, "<NO>") if isinstance(x, str) else str(x)) for k, x in r.items()
                 if k not in drop} for r in rows]
    f = db.fetch_all
    src = "source_type IN ('sales_invoice', 'sales_receipt', 'sales_invoice_receipt') AND source_id = %s"
    entries = f(f"SELECT * FROM acc.journal_entries WHERE {src} ORDER BY id", [inv])
    ids = [e["id"] for e in entries]
    audit = f("SELECT action, entity, record_label FROM sec.audit_log WHERE (entity_id = %s AND entity ILIKE "
              "'%%sales_invoice%%') OR (entity_id = ANY(%s) AND entity ILIKE '%%journal%%') ORDER BY id",
              [str(inv), [str(i) for i in ids]])
    return {"invoice": clean(f("SELECT * FROM sales.sales_invoices WHERE id = %s", [inv])),
            "lines": clean(f("SELECT * FROM sales.sales_invoice_lines WHERE invoice_id = %s ORDER BY id", [inv])),
            "moves": clean(f("SELECT * FROM inv.stock_movements WHERE source_type = 'sales_invoice' AND "
                             "source_id = %s ORDER BY line_no", [inv])),
            "entries": clean(entries),
            "journal": clean(f("SELECT * FROM acc.journal_lines WHERE entry_id = ANY(%s) ORDER BY entry_id, line_no",
                               [ids])),
            "audit": clean(audit)}


def check(db) -> None:
    import datetime as dt

    from app.services.sales_invoice_service import SalesInvoiceService

    common.login_admin(db)
    svc = SalesInvoiceService(db)
    day = dt.date(2026, 12, 17)
    ids = [i["id"] for i in json.loads((HERE / "state" / "stage2_items.json").read_text(encoding="utf-8"))]
    wh = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
    items = [r["item_id"] for r in db.fetch_all(
        "SELECT item_id FROM inv.stock_balances WHERE warehouse_id = %s AND stock_kind = 'invoice' AND qty > 40 "
        "AND item_id = ANY(%s) ORDER BY item_id LIMIT 3", [wh, ids])]
    vat = db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
    tr = db.fetch_value("SELECT id FROM cash.treasuries ORDER BY seq LIMIT 1")
    cust = db.fetch_value("SELECT id FROM party.customers WHERE NOT is_system ORDER BY id LIMIT 1")
    cash = db.fetch_value("SELECT id FROM party.customers WHERE is_system")
    lines = [{"item_id": i, "qty": "2", "unit_price": "100", "tax_code_id": vat} for i in items]
    base = {"invoice_date": day, "warehouse_id": wh, "currency_code": "EGP", "lines": lines}
    docs = {"آجل": {**base, "customer_id": cust, "pay_kind": "credit", "due_date": day},
            "كاش": {**base, "customer_id": cash, "pay_kind": "cash", "source_kind": "treasury", "treasury_id": tr,
                    "bank_account_id": None}}
    made = {}
    for label, data in docs.items():
        made[label, "old"] = svc.save_draft(None, data, post=True)
    patch()
    for label, data in docs.items():
        made[label, "new"] = svc.save_draft(None, data, post=True)
    bad = 0
    for label in docs:
        a, b = _written(db, made[label, "old"]), _written(db, made[label, "new"])
        for part in a:
            ok = a[part] == b[part] and bool(a[part])
            bad += not ok
            print(f"  {'✅' if ok else '❌'} {label} · {part}: {len(a[part])} صف")
            if not ok:
                for x, y in zip(a[part], b[part]):
                    print("     ", {k: (x[k], y[k]) for k in x if x[k] != y.get(k)})
                if len(a[part]) != len(b[part]):
                    print("      العدد مختلف", len(a[part]), len(b[part]))
    left = db.fetch_value("SELECT (SELECT count(*) FROM acc.journal_entries WHERE source_type LIKE 'sales%%' AND "
                          "source_id = ANY(%s) AND (source_no LIKE '~%%' OR description LIKE '%%~%%')) + "
                          "(SELECT count(*) FROM inv.stock_movements WHERE source_type = 'sales_invoice' AND "
                          "source_id = ANY(%s) AND source_no LIKE '~%%')", [list(made.values())] * 2)
    print("  أرقام مؤقتة متبقية:", left)
    # الحماية لسه شغالة: تغيير رقم رسمي مرفوض
    for sql in ("UPDATE inv.stock_movements SET source_no = 'X' WHERE source_type = 'sales_invoice' AND source_id = %s",
                "UPDATE acc.journal_entries SET source_no = 'X' WHERE source_type = 'sales_invoice' AND source_id = %s"):
        try:
            with db.atomic() as tx:
                tx.execute(sql, [made["آجل", "new"]])
                raise AssertionError("اتقبل!")
        except AssertionError:
            bad += 1
            print("  ❌ الحماية سمحت بتغيير رقم رسمي")
        except Exception as exc:  # noqa: BLE001
            print("  ✅ تغيير رقم رسمي مرفوض:", str(exc).splitlines()[0][:70])
    print("كله مطابق ✅" if not bad and not left else "فيه فرق ❌")


if __name__ == "__main__":
    common.banner()
    database = common.open_db()
    {"install": install, "restore": restore, "check": check}[sys.argv[1]](database)
    database.close()
