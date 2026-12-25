"""رقم فاتورة البيع آخر خطوة في الترحيل (0086): الأجهزة ماتستناش بعضها · المكتوب كله بالرقم الرسمي · من غير فجوات ·
والرقم المؤقت عمره ما يتسجل."""

from __future__ import annotations

from dataclasses import replace

import psycopg
import pytest

from app.database.db import Database
from app.services.errors import BusinessError
from app.services.sales_invoice_service import SalesInvoiceService
from tests.test_sales_invoices import D1, buy, data, env, line, qapp  # noqa: F401


def number(env, invoice_id):  # noqa: F811
    return env["db"].fetch_value("SELECT invoice_no FROM sales.sales_invoices WHERE id = %s", [invoice_id])


def cash(env, *lines):  # noqa: F811
    return data(env, list(lines), customer_id=env["cash_cust"], pay_kind="cash", source_kind="treasury",
                treasury_id=env["treasury"], bank_account_id=None, due_date=None)


def test_other_device_posts_while_first_is_writing(env, base_settings):  # noqa: F811
    """جهاز لسه بيكتب قيد فاتورته، والتاني (عميل وصنف تانيين) يرحّل ويخلص من غير ما يستناه."""
    buy(env, qty="10")
    buy(env, it=env["item2"], qty="10", price="20")
    other = Database(replace(base_settings, db_name=env["db"].settings.db_name))
    first, second = env["service"], SalesInvoiceService(other)
    made = {}
    real = first.posting.journal.replace_lines

    def while_writing(*args, **kwargs):
        if "second" not in made:
            made["second"] = None
            made["second"] = second.save_draft(None, cash(env, line(env, env["item2"], price="40", cost="20")), post=True)
        return real(*args, **kwargs)

    first.posting.journal.replace_lines = while_writing
    try:
        made["first"] = first.save_draft(None, data(env, [line(env)]), post=True)
    finally:
        other.close()
    assert number(env, made["second"]).endswith("1") and number(env, made["first"]).endswith("2")


def test_everything_carries_the_official_number(env):  # noqa: F811
    db = env["db"]
    buy(env, qty="10")
    inv = env["service"].save_draft(None, cash(env, line(env, qty="2")), post=True)
    no = number(env, inv)
    entries = db.fetch_all("SELECT id, source_type, source_no, description, status FROM acc.journal_entries "
                           "WHERE source_id = %s AND source_type LIKE 'sales_%%' ORDER BY id", [inv])
    assert [(e["source_type"], e["source_no"], e["status"]) for e in entries] == [
        ("sales_invoice", no, "posted"), ("sales_receipt", no, "posted")]
    assert entries[1]["description"].startswith(f"قبض نقدي لفاتورة البيع {no} — ")
    assert db.fetch_value("SELECT array_agg(source_no) FROM inv.stock_movements WHERE source_type = 'sales_invoice' "
                          "AND source_id = %s", [inv]) == [no]
    logs = db.fetch_all("SELECT record_label, a::text AS body FROM sec.audit_log a WHERE entity = 'acc.journal_entries' "
                        "AND entity_id = ANY(%s) ORDER BY id", [[str(e["id"]) for e in entries]])
    assert len(logs) == 2 and all(r["record_label"].startswith(f"{no} — ") and "~" not in r["body"] for r in logs)


def test_failed_post_leaves_no_gap_and_repost_keeps_number(env, monkeypatch):  # noqa: F811
    buy(env, qty="10")
    service = env["service"]
    monkeypatch.setattr(service, "_receipt_lines", lambda *_a: (_ for _ in ()).throw(BusinessError("وقفة")))
    with pytest.raises(BusinessError, match="وقفة"):
        service.save_draft(None, cash(env, line(env)), post=True)
    monkeypatch.undo()
    first = service.save_draft(None, cash(env, line(env)), post=True)
    no = number(env, first)
    assert no.endswith("1")
    service.unpost(first)
    assert service.post(first) == no
    assert env["db"].fetch_value("SELECT count(*) FROM inv.stock_movements WHERE source_type = 'sales_invoice' "
                                 "AND source_id = %s AND source_no = %s", [first, no]) == 1
    assert number(env, service.save_draft(None, cash(env, line(env)), post=True)).endswith("2")


def test_guards_allow_only_own_provisional_number(env, monkeypatch):  # noqa: F811
    db, service = env["db"], env["service"]
    buy(env, qty="10")
    inv = service.save_draft(None, data(env, [line(env)]), post=True)
    rename = "UPDATE inv.stock_movements SET source_no = %s WHERE source_type = 'sales_invoice' AND source_id = %s"
    for value in ("X", f"~{inv}"):
        with pytest.raises(psycopg.errors.RaiseException, match="مابتتعدّلش"):
            db.execute(rename, [value, inv])
    # مؤقت مستند تاني، أو المؤقت مع تغيير تاني ← مرفوض
    copy = ("INSERT INTO inv.stock_movements (source_type, source_id, source_no, line_no, movement_date, item_id, "
            "warehouse_id, stock_kind, qty, cost_mode, given_cost, is_virtual) SELECT source_type, 999, %s, line_no, "
            "movement_date, item_id, warehouse_id, stock_kind, qty, cost_mode, given_cost, is_virtual "
            "FROM inv.stock_movements WHERE source_type = 'sales_invoice' AND source_id = %s")
    for temp, change in (("~5", "source_no = 'X'"), ("~999", "source_no = 'X', qty = qty - 1"), ("~999", "source_no = '~1'")):
        with pytest.raises(psycopg.errors.RaiseException, match="مابتتعدّلش"), db.atomic() as tx:
            tx.execute(copy, [temp, inv])
            tx.execute(f"UPDATE inv.stock_movements SET {change} WHERE source_id = 999")
    with pytest.raises(psycopg.errors.RaiseException, match="برقم مؤقت"):
        db.execute(copy, ["~999", inv])
    assert db.fetch_value("SELECT count(*) FROM inv.stock_movements WHERE source_id = 999") == 0
    # الكود نسي يكتب الرقم الرسمي ← الفاتورة كلها بترجع، والقيد مايترحّلش بالمؤقت
    monkeypatch.setattr(service.ledger, "rename_source", lambda *_a, **_k: None)
    with pytest.raises((BusinessError, psycopg.Error), match="برقم مؤقت"):
        service.save_draft(None, data(env, [line(env)]), post=True)
    with pytest.raises(psycopg.errors.CheckViolation), db.atomic() as tx:
        service.posting.post_document(tx, doc_type="sales_invoice", source_id=998, source_no="~998", entry_date=D1,
                                      description="x", lines=service._posting_lines(
                                          service._snapshot(tx, inv), service._snapshot(tx, inv)["lines"], []))
