"""اختبارات «الصرف الوهمي» (0055 + fake_dispatch_service + الشاشة — «زي فاتورة البيع في التصميم»):
مسودة ← ترحيل برقم FD والكمية بتطلع **من المخزن الوهمي بس** (كمية من غير قيمة) · **مفيش قيد** ورصيد العميل والمتوسط
مابيتأثروش · المخزن الحقيقي والخدمي ممنوعين · أكتر من رصيد الوهمي إلا بـ «من غير رصيد» · إلغاء الترحيل والمسح ·
**«حوّل لفاتورة بيع»** (مسودة بنفس الأصناف والأسعار · مرة واحدة · الإذن المتحوّل مايتلغيش ترحيله · مسح المسودة بيشيل العلامة) ·
حماية القاعدة · **جهازين** بيصرفوا آخر رصيد في الوهمي · الشاشة."""

from __future__ import annotations

import datetime as dt
import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decimal import Decimal

import psycopg
import pytest
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.database.db import Database
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError, ConcurrentEditError
from app.services.fake_dispatch_service import FakeDispatchService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.sales_invoice_service import SalesInvoiceService
from app.services.stock_ledger_service import StockLedgerService
from app.services.stock_transfer_service import StockTransferService
from app.ui.common import messages
from tests.helpers import raw_close_year

D0, D1, D2, D3 = dt.date(2026, 2, 1), dt.date(2026, 3, 1), dt.date(2026, 3, 2), dt.date(2026, 3, 3)
D_ = Decimal
PERM = "sales.fake_dispatches"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def env(qapp, temp_db, monkeypatch):
    migrator.migrate(temp_db)
    db = temp_db
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2026', '2026-01-01', '2026-12-31')")
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    shown: list[str] = []
    monkeypatch.setattr(messages, "ask_save", lambda _p: True)
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, _text: True)
    monkeypatch.setattr(messages, "show_saved", lambda _p: shown.append("saved"))
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    cgroup = db.fetch_value("SELECT id FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
    sgroup = db.fetch_value("SELECT group_id FROM party.suppliers WHERE seq = 0")
    env = {"db": db, "shown": shown, "service": FakeDispatchService(db), "sales": SalesInvoiceService(db),
           "purchase": PurchaseInvoiceService(db), "transfer": StockTransferService(db),
           "ledger": StockLedgerService(db),
           "main": db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default"),
           "virtual": db.fetch_value("SELECT id FROM inv.warehouses WHERE is_virtual ORDER BY seq LIMIT 1"),
           "item": item(db, "كابل نحاس", price="150"), "item2": item(db, "لمبة LED", price="40"),
           "svc": item(db, "تركيب ومعايرة", True, price="500"),
           "vat14": db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'"),
           "cash_cust": db.fetch_value("SELECT id FROM party.customers WHERE is_system"),
           "cust": db.fetch_value("INSERT INTO party.customers (code, name_ar, group_id, currency_code, "
                                  "payment_terms_days) VALUES ('1', 'شركة الأمل', %s, 'EGP', 30) RETURNING id",
                                  [cgroup]),
           "sup": db.fetch_value("INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                                 "VALUES (1, 'شركة النور', %s, 'EGP') RETURNING id", [sgroup])}
    yield env
    SESSION.clear()
    gc.collect()


def item(db, name, service=False, price=None):
    return db.fetch_value(
        "INSERT INTO inv.items (seq, name, unit_id, tax_code_id, is_service, sale_price) VALUES "
        "((SELECT coalesce(max(seq), 0) + 1 FROM inv.items), %s, "
        "(SELECT id FROM inv.units WHERE is_default LIMIT 1), (SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), "
        "%s, %s) RETURNING id", [name, service, price])


def to_virtual(env, it=None, qty="10", price="100"):
    """شراء في الرئيسي ← تحويل للوهمي (عشان يبقى فيه رصيد في الوهمي)."""
    it = it or env["item"]
    env["purchase"].save_draft(None, {"invoice_date": D0, "supplier_id": env["sup"], "warehouse_id": env["main"],
                                      "currency_code": "EGP", "due_date": D0,
                                      "lines": [{"item_id": it, "qty": qty, "unit_price": price}]}, post=True)
    tid = env["transfer"].save_draft(None, {"transfer_date": D0, "from_warehouse_id": env["main"],
                                            "to_warehouse_id": env["virtual"], "from_kind": "invoice",
                                            "to_kind": "invoice",
                                            "lines": [{"item_id": it, "qty": qty, "layer_cost": price}]})
    env["transfer"].post(tid)


def line(env, it=None, qty="1", price="150", **kw):
    return {"item_id": it or env["item"], "qty": qty, "unit_price": price, "tax_code_id": env["vat14"], **kw}


def data(env, lines, cust=None, d=D1, **kw):
    return {"invoice_date": d, "customer_id": cust or env["cust"], "warehouse_id": env["virtual"],
            "currency_code": "EGP", "lines": lines, **kw}


def deny(monkeypatch, *codes):
    real = SESSION.can
    monkeypatch.setattr(SESSION, "can", lambda code: code not in codes and real(code))


def stock(env, it=None, wh=None):
    return env["ledger"].available(it or env["item"], wh or env["virtual"], "invoice")


def customer_balance(env, cust=None):
    return env["sales"].customer_balance(cust or env["cust"])["base"]


def entry(db, doc, sid):
    return db.fetch_all(
        "SELECT a.code, a.role_code, l.debit, l.credit, l.customer_id, l.project_id FROM acc.journal_lines l "
        "JOIN acc.journal_entries e ON e.id = l.entry_id JOIN acc.accounts a ON a.id = l.account_id "
        "WHERE e.source_type = %s AND e.source_id = %s AND e.status = 'posted' ORDER BY l.line_no", [doc, sid])


def by_role(lines):
    return {(r["role_code"] or r["code"]): (r["debit"], r["credit"]) for r in lines}


def treasury(env):
    return env["db"].fetch_value("SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")


# ---- السكريبت --------------------------------------------------------------------
def test_migration_numbering_and_permissions(env):
    db = env["db"]
    assert db.fetch_value("SELECT prefix FROM core.document_types WHERE code = 'fake_dispatch'") == "FD"
    assert db.fetch_value("SELECT name_ar FROM inv.stock_doc_types WHERE code = 'fake_dispatch'") == "إذن صرف وهمي"
    perms = {r["action_code"] for r in db.fetch_all(
        "SELECT action_code FROM sec.permissions WHERE module_code = 'sales' AND target_code = 'fake_dispatches'")}
    assert perms == {"view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative",
                     "over_credit"}
    missing = db.fetch_all("""
        SELECT c.conrelid::regclass::text AS tbl, a.attname FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
        WHERE c.contype = 'f' AND c.conrelid::regclass::text LIKE 'sales.fake%%'
          AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1])""")
    assert missing == []


# ---- الترحيل: من الوهمي كمية بس ومن غير قيد ------------------------------------------------
def test_post_takes_from_virtual_only_without_entry(env):
    s, db = env["service"], env["db"]
    to_virtual(env, qty="10", price="100")
    avg_before = env["ledger"].average_cost(env["item"], "invoice")
    main_before = stock(env, wh=env["main"])
    bal_before = customer_balance(env)
    fid = s.save_draft(None, data(env, [line(env, qty="4", price="150", discount_pct="10")]))
    rec = s.get_invoice(fid)
    assert rec["status"] == "draft" and rec["invoice_no"] is None and rec["total_amount"] == D_("615.60")
    assert stock(env) == 10                                                    # المسودة مالهاش حركة
    no = s.post(fid, expected_version=rec["row_version"])
    assert no == "FD-2026-00001"
    assert stock(env) == 6 and stock(env, wh=env["main"]) == main_before      # من الوهمي بس
    mv = db.fetch_one("SELECT qty, is_virtual, cost_mode, value FROM inv.stock_movements "
                      "WHERE source_type = 'fake_dispatch' AND source_id = %s", [fid])
    assert (mv["qty"], mv["is_virtual"], mv["cost_mode"], mv["value"]) == (-4, True, "none", 0)
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type = 'fake_dispatch' "
                          "AND source_id = %s", [fid]) == 0                     # مفيش قيد
    assert customer_balance(env) == bal_before
    assert env["ledger"].average_cost(env["item"], "invoice") == avg_before
    r = s.review(data(env, [line(env, qty="1")]))
    assert r["entry"] is None and r["profit"] is None and r["ready"]
    assert s.item_info(env["item"], env["virtual"])["available"] == 6 and s.item_info(env["item"], env["virtual"])["avg"] is None


def test_real_warehouse_service_item_and_shortage(env, monkeypatch):
    s = env["service"]
    to_virtual(env, qty="5")
    with pytest.raises(BusinessError, match="مش وهمي"):
        s.save_draft(None, data(env, [line(env)], warehouse_id=env["main"]))
    with pytest.raises(BusinessError, match="مش وهمي"):
        s.save_draft(None, data(env, [line(env, warehouse_id=env["main"])]))
    with pytest.raises(BusinessError, match="خدمي"):
        s.save_draft(None, data(env, [line(env, it=env["svc"])]))
    deny(monkeypatch, f"{PERM}.negative")
    fid = s.save_draft(None, data(env, [line(env, qty="7")]))
    r = s.review(data(env, [line(env, qty="7")]), fid)
    assert not r["ready"] and any("من غير رصيد" in c[1] for c in r["checks"] if c[0] == "no")
    with pytest.raises(BusinessError, match="بالسالب"):
        s.post(fid)
    monkeypatch.undo()
    s.post(fid)                                                                # بالصلاحية ← يعدّي
    assert env["db"].fetch_value("SELECT status FROM sales.fake_dispatches WHERE id = %s", [fid]) == "posted"


def test_unpost_delete_and_numbering(env):
    s, db = env["service"], env["db"]
    to_virtual(env, qty="10")
    fid = s.save_draft(None, data(env, [line(env, qty="3")]), post=True)
    assert stock(env) == 7
    s.unpost(fid)
    rec = s.get_invoice(fid)
    assert rec["status"] == "draft" and rec["invoice_no"] == "FD-2026-00001" and stock(env) == 10
    with pytest.raises(BusinessError, match="رقم رسمي"):
        s.delete_invoice(fid)
    s.post(fid)
    assert s.get_invoice(fid)["invoice_no"] == "FD-2026-00001"                 # نفس الرقم
    other = s.save_draft(None, data(env, [line(env)]))
    s.delete_invoice(other)
    assert db.fetch_value("SELECT count(*) FROM sales.fake_dispatches WHERE id = %s", [other]) == 0
    assert [r["invoice_no"] for r in s.list_invoices(D1, D3, keyword="FD-2026-00001")] == ["FD-2026-00001"]
    assert s.count_invoices(D1, D3)["posted"] == 1 and len(s.list_invoices(D1, D3, keyword="كابل")) == 1


# ---- «حوّل لفاتورة بيع» -----------------------------------------------------------
def test_convert_to_sales_invoice(env):
    s, sales = env["service"], env["sales"]
    to_virtual(env, qty="10")
    env["purchase"].save_draft(None, {"invoice_date": D0, "supplier_id": env["sup"], "warehouse_id": env["main"],
                                  "currency_code": "EGP", "due_date": D0,
                                  "lines": [{"item_id": env["item2"], "qty": "20", "unit_price": "10"}]}, post=True)
    fid = s.save_draft(None, data(env, [line(env, qty="2", price="160", discount_pct="5"),
                                        line(env, it=env["item2"], qty="3", price="45")],
                                  customer_ref="PO-9", description="تسليم موقع"), post=True)
    result = s.convert_to_invoice(fid)
    inv = sales.get_invoice(result["invoice_id"])
    assert inv["status"] == "draft" and inv["customer_id"] == env["cust"] and inv["customer_ref"] == "PO-9"
    assert inv["warehouse_id"] == env["main"] and inv["pay_kind"] == "credit"
    assert inv["due_date"] == dt.date.today() + dt.timedelta(days=30)
    assert [(ln["item_id"], ln["qty"], ln["unit_price"], ln["discount_pct"], ln["warehouse_id"]) for ln in inv["lines"]] == [
        (env["item"], 2, 160, 5, env["main"]), (env["item2"], 3, 45, 0, env["main"])]
    assert inv["total_amount"] == s.get_invoice(fid)["total_amount"] and "FD-2026-00001" in inv["description"]
    rec = s.get_invoice(fid)
    assert rec["converted_invoice_id"] == result["invoice_id"] and rec["converted_draft_no"] == result["draft_no"]
    with pytest.raises(BusinessError, match="اتحوّل قبل كده"):
        s.convert_to_invoice(fid)
    with pytest.raises(BusinessError, match="مايتلغيش ترحيله"):
        s.unpost(fid)
    sales.delete_invoice(result["invoice_id"])                                 # مسح المسودة ← العلامة بتتشال
    rec = s.get_invoice(fid)
    assert rec["converted_invoice_id"] is None and rec["converted_at"] is None
    s.unpost(fid)
    with pytest.raises(BusinessError, match="مش مرحّلة"):
        s.convert_to_invoice(fid)                                              # المسودة ماتتحوّلش


def test_convert_cash_customer_and_permission(env, monkeypatch):
    s, sales = env["service"], env["sales"]
    to_virtual(env, qty="5")
    fid = s.save_draft(None, data(env, [line(env, qty="1")], cust=env["cash_cust"]), post=True)
    deny(monkeypatch, "sales.sales_invoices.create")
    assert not s.can_convert()
    with pytest.raises(Exception, match="صلاحية"):
        s.convert_to_invoice(fid)
    assert s.get_invoice(fid)["converted_invoice_id"] is None
    monkeypatch.undo()
    inv = sales.get_invoice(s.convert_to_invoice(fid)["invoice_id"])
    assert inv["pay_kind"] == "cash" and inv["source_kind"] == "treasury" and inv["treasury_id"]


# ---- حماية القاعدة -----------------------------------------------------------------
def test_database_guards(env):
    s, db = env["service"], env["db"]
    to_virtual(env, qty="5")
    fid = s.save_draft(None, data(env, [line(env)]))
    with pytest.raises(psycopg.errors.RaiseException, match="مش وهمي"):
        db.execute("UPDATE sales.fake_dispatch_lines SET warehouse_id = %s WHERE dispatch_id = %s",
                   [env["main"], fid])
    with pytest.raises(psycopg.errors.RaiseException, match="مش وهمي"):
        db.execute("UPDATE sales.fake_dispatches SET warehouse_id = %s WHERE id = %s", [env["main"], fid])
    with pytest.raises(psycopg.errors.RaiseException, match="من غير حركات"):
        db.execute("UPDATE sales.fake_dispatches SET status = 'posted' WHERE id = %s", [fid])
    inv = env["sales"].save_draft(None, {"invoice_date": D1, "customer_id": env["cust"], "currency_code": "EGP",
                                         "due_date": D1, "lines": [{"item_id": env["svc"], "qty": "1",
                                                                    "unit_price": "5"}]})
    with pytest.raises(psycopg.errors.RaiseException, match="يترحّل الأول"):
        db.execute("UPDATE sales.fake_dispatches SET converted_invoice_id = %s, converted_at = now() WHERE id = %s",
                   [inv, fid])
    s.post(fid)
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
        db.execute("UPDATE sales.fake_dispatch_lines SET qty = 1 WHERE dispatch_id = %s", [fid])
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
        db.execute("UPDATE sales.fake_dispatches SET description = 'x' WHERE id = %s", [fid])
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
        db.execute("DELETE FROM sales.fake_dispatches WHERE id = %s", [fid])
    with pytest.raises(psycopg.errors.RaiseException, match="سند مسودة"):
        s.save_draft(None, data(env, [line(env)]))
        raw_close_year(db, '2026')


# ---- جهازين ----------------------------------------------------------------------
def test_two_devices_last_virtual_stock_and_same_dispatch(env, base_settings, monkeypatch):
    """جهازين بيصرفوا من الوهمي (الرصيد 10 والاتنين 6) من غير «من غير رصيد» ← واحد بس يعدّي ·
    جهازين بيرحّلوا / بيحوّلوا نفس الإذن ← واحد بس."""
    from dataclasses import replace
    import threading

    s, db = env["service"], env["db"]
    to_virtual(env, qty="10")
    deny(monkeypatch, f"{PERM}.negative")
    a = s.save_draft(None, data(env, [line(env, qty="6")]))
    b = s.save_draft(None, data(env, [line(env, qty="6")]))
    other = Database(replace(base_settings, db_name=db.settings.db_name))
    results: list[str] = []

    def run(fn, *args):
        try:
            fn(*args)
            results.append("ok")
        except ConcurrentEditError:
            results.append("conflict")
        except BusinessError as exc:
            results.append(f"err:{exc}")

    def both(first, second):
        results.clear()
        threads = [threading.Thread(target=run, args=first), threading.Thread(target=run, args=second)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)

    try:
        s2 = FakeDispatchService(other)
        both((s.post, a), (s2.post, b))
        assert sorted(r[:3] for r in results) == ["err", "ok"] and any("بالسالب" in r for r in results)
        assert stock(env) == 4
        monkeypatch.undo()
        done = a if s.get_invoice(a)["status"] == "posted" else b
        v = s.get_invoice(done)["row_version"]
        both((s.convert_to_invoice, done, v), (s2.convert_to_invoice, done, v))
        assert results.count("ok") == 1
        assert db.fetch_value("SELECT count(*) FROM sales.sales_invoices") == 1
    finally:
        other.close()


# ---- «التأثير على الحسابات» (0059): قيد على العميل والمبيعات والضريبة · الكمية من الوهمي من غير تكلفة ----------
def test_affects_accounts_credit_entry_and_customer_balance(env):
    s, db = env["service"], env["db"]
    to_virtual(env, qty="10", price="100")
    avg_before = env["ledger"].average_cost(env["item"], "invoice")
    main_before = stock(env, wh=env["main"])
    payload = data(env, [line(env, qty="4", price="150", discount_pct="10")], affects_accounts=True)
    fid = s.save_draft(None, payload)
    rec = s.get_invoice(fid)
    assert rec["affects_accounts"] and rec["pay_kind"] == "credit" and rec["due_date"] == D1
    r = s.review(payload, fid)                                   # 600 − 60 = 540 + 14% = 615.60
    assert r["ready"] and r["receipt"] is None and r["customer"]["after"] == D_("615.60")
    assert {e["role_name"] for e in r["entry"]} == {"العملاء", "خصم مسموح به", "المبيعات", "ض.ق.م مخرجات"}
    assert s.post(fid) == "FD-2026-00001"
    assert stock(env) == 6 and stock(env, wh=env["main"]) == main_before      # الكمية من الوهمي بس
    mv = db.fetch_one("SELECT cost_mode, value FROM inv.stock_movements WHERE source_type = 'fake_dispatch' "
                      "AND source_id = %s", [fid])
    assert (mv["cost_mode"], mv["value"]) == ("none", 0)                      # من غير تكلفة
    assert env["ledger"].average_cost(env["item"], "invoice") == avg_before
    lines = entry(db, "fake_dispatch", fid)
    assert by_role(lines) == {"customers": (D_("615.60"), 0), "disc_allowed": (D_("60.00"), 0),
                              "sales": (0, D_("600.00")), "vat_out": (0, D_("75.60"))}
    assert lines[0]["customer_id"] == env["cust"] and customer_balance(env) == D_("615.60")
    assert s.entry_for(fid)["source_no"] == "FD-2026-00001" and s.receipt_entry_for(fid) is None
    with pytest.raises(BusinessError, match="مأثّر على الحسابات"):
        s.convert_to_invoice(fid)                                             # مايتحسبش مرتين
    s.unpost(fid)
    assert entry(db, "fake_dispatch", fid) == [] and customer_balance(env) == 0 and stock(env) == 10
    # العلامة بتتشال في المسودة ← يرجع مستند متابعة من غير قيد
    s.save_draft(fid, data(env, [line(env, qty="4")]), expected_version=s.get_invoice(fid)["row_version"])
    rec = s.get_invoice(fid)
    assert not rec["affects_accounts"] and rec["pay_kind"] is None and rec["due_date"] is None
    s.post(fid)
    assert entry(db, "fake_dispatch", fid) == [] and customer_balance(env) == 0 and stock(env) == 6


def test_affects_accounts_cash_receipt_and_cash_customer(env):
    s, db = env["service"], env["db"]
    to_virtual(env, qty="10")
    with pytest.raises(BusinessError, match="نقدي بس"):
        s.save_draft(None, data(env, [line(env)], cust=env["cash_cust"], affects_accounts=True))
    with pytest.raises(BusinessError, match="الخزنة"):
        s.save_draft(None, data(env, [line(env)], affects_accounts=True, pay_kind="cash"))
    fid = s.save_draft(None, data(env, [line(env, qty="2", price="500")], cust=env["cash_cust"],
                                  affects_accounts=True, pay_kind="cash", source_kind="treasury",
                                  treasury_id=treasury(env)), post=True)
    rec = s.get_invoice(fid)
    assert rec["pay_kind"] == "cash" and rec["due_date"] is None and rec["treasury_name"]
    rc = entry(db, "fake_dispatch_receipt", fid)
    assert [(r["debit"], r["credit"]) for r in rc] == [(D_("1140.00"), 0), (0, D_("1140.00"))]
    assert rc[1]["customer_id"] == env["cash_cust"] and customer_balance(env, env["cash_cust"]) == 0
    assert sum(r["credit"] for r in entry(db, "fake_dispatch", fid)) == D_("1140.00")
    assert s.receipt_entry_for(fid) is not None
    s.unpost(fid)
    assert entry(db, "fake_dispatch_receipt", fid) == [] and entry(db, "fake_dispatch", fid) == []
    assert stock(env) == 10 and s.get_invoice(fid)["invoice_no"] == "FD-2026-00001"


def test_affects_accounts_credit_limit_needs_permission(env, monkeypatch):
    s, db = env["service"], env["db"]
    to_virtual(env, qty="50")
    db.execute("UPDATE party.customers SET credit_limit = 2000 WHERE id = %s", [env["cust"]])
    s.save_draft(None, data(env, [line(env, qty="10", price="150")], affects_accounts=True), post=True)   # 1,710
    assert customer_balance(env) == D_("1710.00")
    deny(monkeypatch, f"{PERM}.over_credit")
    payload = data(env, [line(env, qty="2", price="150")], affects_accounts=True)                         # 342
    second = s.save_draft(None, payload)
    r = s.review(payload, second)
    assert not r["ready"] and r["customer"]["limit"] == 2000
    assert any("حد الائتمان" in c[1] for c in r["checks"] if c[0] == "no")
    with pytest.raises(BusinessError, match="تجاوز حد الائتمان"):
        s.post(second)
    assert s.get_invoice(second)["status"] == "draft" and stock(env) == 40
    s.save_draft(None, data(env, [line(env, qty="2", price="150")]), post=True)   # من غير تأثير ← مفيش حد ائتمان
    assert customer_balance(env) == D_("1710.00")
    monkeypatch.undo()
    s.post(second)                                                                # بالصلاحية بيعدّي
    assert customer_balance(env) == D_("2052.00")


def test_affects_accounts_database_guards(env, monkeypatch):
    s, db = env["service"], env["db"]
    to_virtual(env, qty="5")
    fid = s.save_draft(None, data(env, [line(env)], affects_accounts=True))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE sales.fake_dispatches SET pay_kind = NULL, due_date = NULL WHERE id = %s", [fid])
    plain = s.save_draft(None, data(env, [line(env)]))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE sales.fake_dispatches SET pay_kind = 'credit', due_date = dispatch_date WHERE id = %s",
                   [plain])
    with pytest.raises(psycopg.errors.RaiseException, match="نقدي بس"):
        db.execute("UPDATE sales.fake_dispatches SET customer_id = %s WHERE id = %s", [env["cash_cust"], fid])
    # الترحيل من غير القيد ← القاعدة بترفض (والكمية بترجع)
    monkeypatch.setattr(s.posting, "post_document", lambda *_a, **_k: 0)
    with pytest.raises(BusinessError, match="من غير قيده"):
        s.post(fid)
    monkeypatch.undo()
    assert s.get_invoice(fid)["status"] == "draft" and stock(env) == 5
    s.post(fid)
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
        db.execute("UPDATE sales.fake_dispatches SET affects_accounts = false, pay_kind = NULL, due_date = NULL "
                   "WHERE id = %s", [fid])
    inv = env["sales"].save_draft(None, {"invoice_date": D1, "customer_id": env["cust"], "currency_code": "EGP",
                                         "due_date": D1, "lines": [{"item_id": env["svc"], "qty": "1",
                                                                    "unit_price": "5"}]})
    with pytest.raises(psycopg.errors.RaiseException, match="مأثّر على الحسابات"):
        db.execute("UPDATE sales.fake_dispatches SET converted_invoice_id = %s, converted_at = now() WHERE id = %s",
                   [inv, fid])
    missing = db.fetch_all("""
        SELECT a.attname FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
        WHERE c.contype = 'f' AND c.conrelid = 'sales.fake_dispatches'::regclass
          AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1])""")
    assert missing == []


def test_two_devices_affects_accounts_same_customer_credit_limit(env, base_settings, monkeypatch):
    """جهازين بيرحّلوا إذنين مأثّرين على الحسابات لنفس العميل (الحد 1,500 وكل إذن 1,026) ← واحد بس يعدّي."""
    from dataclasses import replace
    import threading

    s, db = env["service"], env["db"]
    to_virtual(env, qty="20")
    db.execute("UPDATE party.customers SET credit_limit = 1500 WHERE id = %s", [env["cust"]])
    deny(monkeypatch, f"{PERM}.over_credit")
    a = s.save_draft(None, data(env, [line(env, qty="6", price="150")], affects_accounts=True))
    b = s.save_draft(None, data(env, [line(env, qty="6", price="150")], affects_accounts=True))
    other = Database(replace(base_settings, db_name=db.settings.db_name))
    results: list[str] = []

    def run(fn, *args):
        try:
            fn(*args)
            results.append("ok")
        except BusinessError as exc:
            results.append(f"err:{exc}")

    try:
        s2 = FakeDispatchService(other)
        threads = [threading.Thread(target=run, args=(s.post, a)), threading.Thread(target=run, args=(s2.post, b))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert sorted(r[:3] for r in results) == ["err", "ok"] and any("حد الائتمان" in r for r in results)
        assert customer_balance(env) == D_("1026.00") and stock(env) == 14
        assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type = 'fake_dispatch'") == 1
    finally:
        other.close()


# ---- الشاشة (نفس فاتورة البيع) ---------------------------------------------------------
def _screen(env):
    from app.ui.screens.fake_dispatches_screen import FakeDispatchesScreen

    return FakeDispatchesScreen(service=env["service"])


def test_screen_virtual_only_post_and_convert(env):
    from app.ui.screens.sales_invoices_screen import C_COST, C_QTY, C_TOTAL

    to_virtual(env, qty="10")
    screen = _screen(env)
    screen.new_record()
    whs = [screen.wh_combo.itemData(i) for i in range(screen.wh_combo.count())]
    assert whs == [env["virtual"]] and screen.wh_combo.currentData() == env["virtual"]
    assert not screen.pay_combo.isVisibleTo(screen) and not screen.einv_edit.isVisibleTo(screen)
    assert not screen.einv_button.isVisibleTo(screen) and screen.convert_button.isVisibleTo(screen)
    assert not screen.profit_row.isVisibleTo(screen) and screen.lines_table.isColumnHidden(C_COST)
    screen.customer_edit.set_value(env["cust"])
    assert screen.add_items([env["item"], env["svc"]]) == 1                   # الخدمي مالوش مكان هنا
    assert screen._lines[0]["warehouse_id"] == env["virtual"] and screen._lines[0]["unit_price"] == D_("150.00")
    screen.lines_table.item(0, C_QTY).setText("4")
    screen._refresh_review()
    assert screen.lines_table.item(0, C_TOTAL).text() == "684.00"
    screen.save()
    assert screen.mode == "view" and screen.current_record["status"] == "draft"
    assert not screen.convert_button.isEnabled()
    screen.post_invoice()
    rec = screen.current_record
    assert rec["status"] == "posted" and rec["invoice_no"] == "FD-2026-00001" and stock(env) == 6
    assert "المخزن الوهمي" in screen.review_label.text() and screen.convert_button.isEnabled()
    screen.convert_to_invoice()
    assert screen.current_record["converted_invoice_id"] and not screen.convert_button.isEnabled()
    assert "اتحوّل لفاتورة البيع مسودة" in screen.review_label.text()
    assert any("اتعملت مسودة فاتورة البيع" in t for t in env["shown"])
    screen.close()


def test_screen_affects_accounts_checkbox(env):
    from app.ui.screens.sales_invoices_screen import C_QTY

    to_virtual(env, qty="10")
    screen = _screen(env)
    screen.new_record()
    assert screen.affect_check.isVisibleTo(screen) and screen.affect_check.isEnabled()
    assert not screen.affect_check.isChecked() and not screen.collect()["affects_accounts"]
    screen.affect_check.setChecked(True)                                      # ← نوع الدفع والاستحقاق بيظهروا
    assert screen.pay_combo.isVisibleTo(screen) and screen.due_box.isVisibleTo(screen)
    assert not screen.source_box.isVisibleTo(screen) and screen.collect()["affects_accounts"]
    screen.affect_check.setChecked(False)
    assert not screen.pay_combo.isVisibleTo(screen) and not screen.due_box.isVisibleTo(screen)
    screen.affect_check.setChecked(True)
    screen.customer_edit.set_value(env["cust"])
    assert screen.add_items([env["item"]]) == 1
    screen.lines_table.item(0, C_QTY).setText("4")
    screen._refresh_review()
    screen.post_invoice()
    rec = screen.current_record
    assert rec["status"] == "posted" and rec["affects_accounts"] and rec["pay_kind"] == "credit"
    assert customer_balance(env) == D_("684.00") and stock(env) == 6
    assert "القيد" in screen.review_label.text() and "المخزن الوهمي" in screen.review_label.text()
    assert screen.affect_check.isChecked() and not screen.affect_check.isEnabled()
    assert not screen.convert_button.isEnabled() and "مأثّر على الحسابات" in screen.convert_button.toolTip()
    screen.new_record()                                                       # إذن جديد ← العلامة بتتشال
    assert not screen.affect_check.isChecked() and not screen.pay_combo.isVisibleTo(screen)
    screen.close()
