"""رقم المستند آخر خطوة في الترحيل (زي فاتورة البيع في ``test_late_invoice_number.py``) لباقي المستندات: الأجهزة ماتستناش
بعضها على عدّاد الترقيم · الحركات والقيود والبيان والسجل بالرقم الرسمي · من غير فجوات · وإعادة الترحيل بنفس الرقم."""

from __future__ import annotations

from dataclasses import dataclass, replace

import pytest

from app.database.db import Database
from app.services.errors import BusinessError
from app.services.expense_service import ExpenseService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.purchase_return_service import PurchaseReturnService
from app.services.sales_return_service import SalesReturnService
from app.services.stock_transfer_service import StockTransferService
from app.services.voucher_service import VoucherService
from tests.test_sales_invoices import D1, buy, data, env, line, qapp  # noqa: F401


@dataclass(frozen=True)
class Doc:
    service: object                                   # db ← الـ service
    table: str
    no: str
    entries: tuple[str, ...]                          # قيوده بالترتيب
    moves: str | None = None                          # نوعه في دفتر المخزون
    cash_text: str = ""                               # بيان القيد النقدي (لازم يبقى فيه الرقم)


DOCS = {
    "purchase": Doc(PurchaseInvoiceService, "purch.purchase_invoices", "invoice_no",
                    ("purchase_invoice", "purchase_payment"), "purchase_invoice", "صرف نقدي لفاتورة الشراء {} — "),
    "sale_return": Doc(SalesReturnService, "sales.sales_returns", "return_no", ("sales_return", "sales_refund"),
                       "sales_return", "صرف نقدي لمرتجع المبيعات {} — "),
    "purchase_return": Doc(PurchaseReturnService, "purch.purchase_returns", "return_no",
                           ("purchase_return", "purchase_refund"), "purchase_return", "قبض نقدي لمرتجع المشتريات {} — "),
    "transfer": Doc(StockTransferService, "inv.stock_transfers", "transfer_no", ("stock_transfer",), "transfer"),
    "receipt": Doc(lambda db: VoucherService("receipt", db), "cash.customer_receipts", "voucher_no", ("customer_receipt",)),
    "payment": Doc(lambda db: VoucherService("payment", db), "cash.supplier_payments", "voucher_no", ("supplier_payment",)),
    "expense": Doc(ExpenseService, "exp.expenses", "expense_no", ("expense",)),
}
KINDS = list(DOCS)


def number(env, kind, doc_id):  # noqa: F811
    return env["db"].fetch_value(f"SELECT {DOCS[kind].no} FROM {DOCS[kind].table} WHERE id = %s", [doc_id])


def serial(no):
    return int(no.rsplit("-", 1)[1])


def second(env, table):  # noqa: F811
    """طرف / خزنة تانية ← الجهازين مابيتقابلوش غير على عدّاد الترقيم."""
    db = env["db"]
    if table == "supplier":
        return db.fetch_value("INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) SELECT 2, 'مورد تاني', "
                              "group_id, 'EGP' FROM party.suppliers WHERE id = %s RETURNING id", [env["sup"]])
    if table == "customer":
        return db.fetch_value("INSERT INTO party.customers (code, name_ar, group_id, currency_code) SELECT '9', 'عميل تاني', "
                              "group_id, 'EGP' FROM party.customers WHERE id = %s RETURNING id", [env["cust"]])
    return db.fetch_value("SELECT id FROM cash.bank_accounts WHERE is_active AND currency_code = 'EGP' ORDER BY id LIMIT 1")


def document(env, kind, *, other=False, cash=False):  # noqa: F811
    """بيانات مستند (``other`` = صنف وطرف وخزنة تانيين) — المرتجع من فاتورة أصلية جديدة، والتحويل النقدي = للمخزن الوهمي."""
    db, item = env["db"], env["item2" if other else "item"]
    paid = ({"pay_kind": "cash", "source_kind": "treasury", "treasury_id": env["treasury"], "bank_account_id": None}
            if cash else {})
    if kind == "expense":
        source = {"source_kind": "bank", "bank_account_id": second(env, "bank")} if other else {
            "source_kind": "treasury", "treasury_id": env["treasury"]}
        kind_id = db.fetch_value("SELECT id FROM exp.expense_types t WHERE is_active AND NOT EXISTS (SELECT 1 FROM "
                                 "exp.expense_types c WHERE c.parent_id = t.id) ORDER BY id LIMIT 1")
        return {"expense_date": D1, "expense_type_id": kind_id, "alloc_mode": "none", "amount": "50",
                "description": "مصروف", **source}
    if kind in ("receipt", "payment"):
        party = ("customer", "cust") if kind == "receipt" else ("supplier", "sup")
        return {"voucher_date": D1, "party_id": second(env, party[0]) if other else env[party[1]], "source_kind": "treasury",
                "treasury_id": env["treasury"], "bank_account_id": None, "amount": "50", "description": "سند"}
    if kind == "transfer":
        return {"transfer_date": D1, "from_warehouse_id": env["main"], "from_kind": "invoice", "to_kind": "invoice",
                "to_warehouse_id": env["virtual" if cash else "branch"], "description": "",
                "lines": [{"item_id": item, "qty": "1", "unit_id": None, "layer_cost": "100"}]}
    if kind == "purchase":
        return {"invoice_date": D1, "supplier_id": env["sup"], "warehouse_id": env["main"], "currency_code": "EGP",
                "due_date": D1, "stock_kind": "invoice", "lines": [{"item_id": item, "qty": "1", "unit_price": "100"}], **paid}
    buying = kind == "purchase_return"
    source = buy(env, it=item, qty="5") if buying else env["service"].save_draft(
        None, data(env, [line(env, item)]), post=True)
    table = "purch.purchase_invoice_lines" if buying else "sales.sales_invoice_lines"
    return {"return_date": D1, "warehouse_id": env["main"], "currency_code": "EGP",
            "supplier_id" if buying else "customer_id": env["sup" if buying else "cust"],
            "reason_id": db.fetch_value(f"SELECT id FROM {'purch' if buying else 'sales'}.return_reasons ORDER BY id LIMIT 1"),
            "lines": [{"source_line_id": db.fetch_value(f"SELECT id FROM {table} WHERE invoice_id = %s", [source]),
                       "qty": "1"}], **paid}


@pytest.fixture()
def stocked(env):  # noqa: F811
    for item in ("item", "item2"):
        buy(env, it=env[item], qty="10")
    return env


@pytest.mark.parametrize("kind", KINDS)
def test_other_device_posts_while_first_is_writing(stocked, base_settings, kind):
    """جهاز لسه بيكتب حركاته وقيده، والتاني (صنف وطرف وخزنة تانيين) يرحّل ويخلص من غير ما يستناه."""
    env, doc = stocked, DOCS[kind]  # noqa: F811
    docs = [document(env, kind), document(env, kind, other=True)]
    db = Database(replace(base_settings, db_name=env["db"].settings.db_name))
    first, other = doc.service(env["db"]), doc.service(db)
    owner, step = (first.ledger, "post") if kind == "transfer" else (first.posting.journal, "replace_lines")
    real, made = getattr(owner, step), {}

    def while_writing(*args, **kwargs):
        written = real(*args, **kwargs)
        if not made:
            made["second"] = None
            made["second"] = other.save_draft(None, docs[1], post=True)
        return written

    setattr(owner, step, while_writing)
    try:
        made["first"] = first.save_draft(None, docs[0], post=True)
    finally:
        db.close()
    numbers = {k: serial(number(env, kind, v)) for k, v in made.items()}
    assert numbers["first"] == numbers["second"] + 1


@pytest.mark.parametrize("kind", KINDS)
def test_everything_carries_the_official_number(stocked, kind):
    env, doc = stocked, DOCS[kind]  # noqa: F811
    db = env["db"]
    doc_id = doc.service(db).save_draft(None, document(env, kind, cash=True), post=True)
    no = number(env, kind, doc_id)
    entries = db.fetch_all("SELECT id, source_type, source_no, description, status FROM acc.journal_entries "
                           "WHERE source_id = %s AND source_type = ANY(%s) ORDER BY id", [doc_id, list(doc.entries)])
    assert [(e["source_type"], e["source_no"], e["status"]) for e in entries] == [(t, no, "posted") for t in doc.entries]
    assert not any("~" in e["description"] for e in entries)
    if doc.cash_text:
        assert entries[1]["description"].startswith(doc.cash_text.format(no))
    if doc.moves:
        moves = db.fetch_all("SELECT source_no FROM inv.stock_movements WHERE source_type = %s AND source_id = %s",
                             [doc.moves, doc_id])
        assert moves and {m["source_no"] for m in moves} == {no}
    logs = db.fetch_all("SELECT record_label, a::text AS body FROM sec.audit_log a WHERE entity = 'acc.journal_entries' "
                        "AND entity_id = ANY(%s) ORDER BY id", [[str(e["id"]) for e in entries]])
    assert len(logs) == len(entries)
    assert all(r["record_label"].startswith(f"{no} — ") and "~" not in r["body"] for r in logs)


@pytest.mark.parametrize("kind", KINDS)
def test_failed_post_leaves_no_gap_and_repost_keeps_number(stocked, monkeypatch, kind):
    env, doc = stocked, DOCS[kind]  # noqa: F811
    service, docs = doc.service(env["db"]), [document(env, kind, cash=True) for _ in range(3)]
    first = service.save_draft(None, docs[0], post=True)
    no = number(env, kind, first)
    real = service._record

    def stop(tx, action, *args):
        if action == "post":                          # آخر خطوة — بعد ما الرقم اتصرف
            raise BusinessError("وقفة")
        return real(tx, action, *args)

    monkeypatch.setattr(service, "_record", stop)
    with pytest.raises(BusinessError, match="وقفة"):
        service.save_draft(None, docs[1], post=True)
    monkeypatch.undo()
    service.unpost(first)
    assert service.post(first) == no
    entries = env["db"].fetch_all("SELECT source_no, status FROM acc.journal_entries WHERE source_id = %s "
                                  "AND source_type = ANY(%s)", [first, list(doc.entries)])
    assert [tuple(e.values()) for e in entries] == [(no, "posted")] * len(doc.entries)
    after = number(env, kind, service.save_draft(None, docs[2], post=True))
    assert serial(after) == serial(no) + 1
