"""اختبارات «فروق التكلفة» (0056 + cost_difference_service + الشاشة — النموذج 1 والتفاصيل منبثقة):
قرش تقريب اتحرّك بعد مستند بتاريخ قديم (أو فرق متوسط قديم) ← فرق مستني · المطابقة (حسابات المخزون ↔ دفتر المخزون) قبل وبعد القيد · **قيد لكل مستند**
(تكلفة المبيعات للبيع · «فروق تكلفة المخزون» للباقي) · الفرق الجديد بس بعد القيد · إلغاء القيد بالصلاحية · إلغاء ترحيل
المستند الأصلي بيلغي قيد فروقه · الفاتورة المرحّلة بتتعدّل عادي بعد القيد (booked_value مابيتغيّرش) · المرتجع بياخد
التكلفة الصح بعد القيد · الشاشة اتغيّرت (تحديث) · صافيه صفر · التاريخ والسنة المقفولة · الصلاحيات · **جهازين**."""

from __future__ import annotations

import datetime as dt
import gc
import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decimal import Decimal

import psycopg
import pytest
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.database.db import Database
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.cost_difference_service import CostDifferenceService
from app.services.errors import BusinessError, PermissionDenied
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.sales_invoice_service import SalesInvoiceService
from app.services.stock_ledger_service import StockLedgerService
from app.services.stock_ledger_service import StockLine as S
from app.ui.common import messages
from tests.helpers import raw_close_year

D_ = Decimal
D0, D1, D2, D3, D4 = (dt.date(2026, 3, d) for d in (1, 2, 3, 4, 5))
PERM = "inv.cost_differences"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def env(qapp, temp_db, monkeypatch):
    migrator.migrate(temp_db)
    db = temp_db
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2025', '2025-01-01', '2025-12-31'), ('2026', '2026-01-01', '2026-12-31')")
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    shown: list[str] = []
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, _text: True)
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    cgroup = db.fetch_value("SELECT id FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
    sgroup = db.fetch_value("SELECT group_id FROM party.suppliers WHERE seq = 0")
    env = {"db": db, "shown": shown, "service": CostDifferenceService(db), "ledger": StockLedgerService(db),
           "sales": SalesInvoiceService(db), "purchase": PurchaseInvoiceService(db),
           "main": db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default"),
           "virtual": db.fetch_value("SELECT id FROM inv.warehouses WHERE is_virtual ORDER BY seq LIMIT 1"),
           "item": item(db, "كابل نحاس"), "item2": item(db, "مفتاح"),
           "vat14": db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'"),
           "cust": db.fetch_value("INSERT INTO party.customers (code, name_ar, group_id, currency_code, "
                                  "payment_terms_days) VALUES ('1', 'شركة الأمل', %s, 'EGP', 30) RETURNING id",
                                  [cgroup]),
           "sup": db.fetch_value("INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                                 "VALUES (1, 'شركة النور', %s, 'EGP') RETURNING id", [sgroup])}
    env["branch"] = db.fetch_value("INSERT INTO inv.warehouses (seq, name_ar) VALUES "
                                   "((SELECT max(seq) + 1 FROM inv.warehouses), 'مخزن الفرع') RETURNING id")
    yield env
    SESSION.clear()
    gc.collect()


def item(db, name):
    return db.fetch_value(
        "INSERT INTO inv.items (seq, name, unit_id, tax_code_id, sale_price) VALUES "
        "((SELECT coalesce(max(seq), 0) + 1 FROM inv.items), %s, "
        "(SELECT id FROM inv.units WHERE is_default LIMIT 1), (SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), 200) "
        "RETURNING id", [name])


# ---- مستندات حقيقية (فاتورة شراء / بيع) ---------------------------------------------------
def buy(env, qty, price, d, it=None):
    return env["purchase"].save_draft(None, {
        "invoice_date": d, "supplier_id": env["sup"], "warehouse_id": env["main"], "currency_code": "EGP",
        "due_date": d, "lines": [{"item_id": it or env["item"], "qty": qty, "unit_price": price}]}, post=True)


def sell(env, qty, d, it=None, cost="100"):
    return env["sales"].save_draft(None, {
        "invoice_date": d, "customer_id": env["cust"], "warehouse_id": env["main"], "currency_code": "EGP",
        "due_date": d + dt.timedelta(days=30),
        "lines": [{"item_id": it or env["item"], "qty": qty, "unit_price": "200", "tax_code_id": env["vat14"],
                   "layer_cost": cost}]},
        post=True)


# ---- حركات مباشرة في الدفتر (أنواع تانية) -------------------------------------------------
def move(env, doc, doc_id, lines, d, allow=False):
    with env["db"].atomic() as tx:
        return env["ledger"].post(tx, doc_type=doc, source_id=doc_id, source_no=f"{doc}-{doc_id}", movement_date=d,
                                  lines=lines, allow_negative=allow)


def drift(env, doc, doc_id, *booked):
    """فرق مستني: القيمة اللي اتقيّدت غير قيمة الحركة دلوقتي (زي فروق المتوسط القديمة) — رقم لكل سطر."""
    for line_no, value in enumerate(booked, start=1):
        env["db"].execute("UPDATE inv.stock_movements SET booked_value = %s WHERE source_type = %s AND source_id = %s "
                          "AND line_no = %s", [value, doc, doc_id, line_no])


def average_gap(env) -> int:
    """بيانات من أيام المتوسط: 5 اتباعوا واتقيّدوا بـ 500 (متوسط 100)، وبعدها شراء بتاريخ قديم خلّى المتوسط 130
    والبيع 650 ← فرق 150 مستني. (بالتكلفة المختارة الشراء القديم مابيغيّرش البيع، فالقيم بتتكتب زي ما كانت بتبقى.)"""
    buy(env, "10", "100", D0)
    inv = sell(env, "5", D2)
    buy(env, "10", "160", D1)
    assert pending(env) == {}
    env["db"].execute("UPDATE inv.stock_movements SET value = -650, unit_cost = 130, kind_value_after = 1950, "
                      "avg_cost_after = 130 WHERE source_type = 'sales_invoice' AND source_id = %s", [inv])
    env["db"].execute("UPDATE inv.item_costs SET value = 1950, avg_cost = 130 WHERE item_id = %s", [env["item"]])
    return inv


def pending(env, **kw):
    return {(r["source_type"], r["source_no"]): r["diff"] for r in env["service"].pending(**kw)}


def sel(row):
    return {"source_type": row["source_type"], "source_id": row["source_id"], "diff": row["diff"]}


def book_all(env, d=D4, **kw):
    return env["service"].book([sel(r) for r in env["service"].pending(**kw)], d)


def entry_lines(env, adj_id):
    return {(r["code"], r["debit"], r["credit"]) for r in env["db"].fetch_all(
        "SELECT a.code, l.debit, l.credit FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
        "JOIN acc.accounts a ON a.id = l.account_id WHERE e.source_type = 'cost_adjustment' AND e.source_id = %s "
        "AND e.status = 'posted'", [adj_id])}


def account(env, key):
    return env["db"].fetch_value("SELECT a.code FROM acc.default_accounts d JOIN acc.accounts a ON a.id = d.account_id "
                                 "WHERE d.key = %s", [key])


# ---- الحكاية كاملة بفواتير حقيقية -----------------------------------------------------------
def test_backdated_purchase_book_and_reconcile(env):
    inv = average_gap(env)
    no = env["db"].fetch_value("SELECT invoice_no FROM sales.sales_invoices WHERE id = %s", [inv])
    rows = env["service"].pending()
    assert [(r["source_no"], r["booked"], r["current"], r["diff"], r["party"]) for r in rows] == [
        (no, D_("500.00"), D_("650.00"), D_("150.00"), "شركة الأمل")]
    assert rows[0]["account"] == "تكلفة المبيعات"
    s = env["service"].summary()
    assert (s["accounts"], s["ledger"], s["gap"], s["pending"]) == (D_("2100.00"), D_("1950.00"), D_("150.00"),
                                                                     D_("150.00"))
    detail = env["service"].detail("sales_invoice", inv)
    assert [(l["posted_unit"], l["current_unit"], l["diff"]) for l in detail["lines"]] == [
        (D_("100.0000"), D_("130.0000"), D_("150.00"))]
    assert [c["type_name"] for c in detail["causes"]] == ["فاتورة شراء"]  # الشراء اللي اتسجّل بعدها بتاريخ قبلها

    made = env["service"].book([sel(rows[0])], D3)
    assert [(m["adj_no"], m["source_no"], m["amount"]) for m in made] == [("CV-2026-00001", no, D_("150.00"))]
    assert entry_lines(env, made[0]["id"]) == {(account(env, "cogs"), D_("150.00"), D_("0.00")),
                                               (account(env, "inventory"), D_("0.00"), D_("150.00"))}
    assert env["service"].pending() == []
    s = env["service"].summary()
    assert (s["accounts"], s["ledger"], s["gap"]) == (D_("1950.00"), D_("1950.00"), D_("0.00"))
    # قيد الفاتورة نفسه مااتغيّرش (booked_value زي ما هو) ← الفاتورة المرحّلة بتتعدّل عادي
    env["sales"].set_e_invoice_no(inv, "EG-123")
    # إلغاء ترحيل الفاتورة ← قيد فروقها بيتلغي ويتمسح معاها
    env["sales"].unpost(inv)
    adj = env["db"].fetch_one("SELECT status, cancel_reason FROM inv.cost_adjustments WHERE id = %s", [made[0]["id"]])
    assert (adj["status"], adj["cancel_reason"]) == ("cancelled", "source")
    assert entry_lines(env, made[0]["id"]) == set()
    s = env["service"].summary()
    assert (s["accounts"], s["ledger"], s["gap"]) == (D_("2600.00"), D_("2600.00"), D_("0.00"))
    assert env["service"].pending() == []


def test_sales_return_takes_corrected_cost_after_booking(env):
    from app.repositories.sales_return_repository import _SOURCE_COST

    inv = average_gap(env)
    cost_sql = f"SELECT {_SOURCE_COST} FROM sales.sales_invoice_lines sl WHERE sl.invoice_id = %s"
    assert env["db"].fetch_value(cost_sql, [inv]) == D_("100")          # قبل القيد: تكلفة قيد الفاتورة
    book_all(env, D3)
    assert env["db"].fetch_value(cost_sql, [inv]) == D_("130")          # بعد القيد: التكلفة الصح


def test_rounding_cent_moved_by_backdated_purchase(env):
    """الفرق الوحيد اللي التكلفة المختارة بتطلّعه: اللي صفّر الرصيد خد قرش التقريب، ومابقاش الأخير بعد شراء قديم."""
    cost = "33.333333"
    move(env, "purchase_invoice", 1, [S(env["item"], env["main"], 3, unit_cost=cost)], D0)
    for n in range(3):
        move(env, "sales_invoice", 10 + n, [S(env["item"], env["main"], -1, unit_cost=cost)], D2)
    assert pending(env) == {}
    move(env, "purchase_invoice", 2, [S(env["item"], env["main"], 1, unit_cost=cost)], D1)
    assert pending(env) == {("sales_invoice", "sales_invoice-12"): D_("-0.01")}
    assert [m["amount"] for m in book_all(env, D4)] == [D_("-0.01")]
    assert pending(env) == {}


# ---- الفرق الجديد بس · إلغاء القيد ------------------------------------------------------------
def test_only_new_difference_after_booking_and_cancel(env):
    move(env, "purchase_invoice", 1, [S(env["item"], env["main"], 10, unit_cost="100")], D0)
    move(env, "sales_invoice", 10, [S(env["item"], env["main"], -5, unit_cost="100")], D3)     # 500
    drift(env, "sales_invoice", 10, "-350.00")
    first = book_all(env, D4)
    assert [m["amount"] for m in first] == [D_("150.00")]
    drift(env, "sales_invoice", 10, "-150.00")
    assert pending(env) == {("sales_invoice", "sales_invoice-10"): D_("200.00")}              # الجديد بس (350 − 150)
    assert env["db"].fetch_value("SELECT booked_value FROM inv.stock_movements WHERE source_type = 'sales_invoice'") \
        == D_("-150.00")                                                                       # قيد المستند زي ما هو
    adj = env["db"].fetch_one("SELECT id, row_version FROM inv.cost_adjustments WHERE adj_no = 'CV-2026-00001'")
    env["service"].cancel(adj["id"], adj["row_version"])
    assert pending(env) == {("sales_invoice", "sales_invoice-10"): D_("350.00")}              # رجع يستنى كله
    assert entry_lines(env, adj["id"]) == set()
    with pytest.raises(BusinessError, match="ملغي قبل كده"):
        env["service"].cancel(adj["id"])
    with pytest.raises(psycopg.errors.RaiseException, match="مايتمسحش"):
        env["db"].execute("DELETE FROM inv.cost_adjustments WHERE id = %s", [adj["id"]])
    second = book_all(env, D4)
    assert [(m["adj_no"], m["amount"]) for m in second] == [("CV-2026-00002", D_("350.00"))]   # الرقم مابيتكررش


def test_cost_decrease_and_variance_account(env):
    move(env, "purchase_invoice", 1, [S(env["item"], env["main"], 4, unit_cost="5050")], D0)
    move(env, "sales_invoice", 10, [S(env["item"], env["main"], -1, unit_cost="5050")], D2)
    move(env, "stock_adjustment", 20, [S(env["item"], env["main"], -1, unit_cost="5050")], D2)      # عجز جرد
    drift(env, "sales_invoice", 10, "-5200.00")
    drift(env, "stock_adjustment", 20, "-5200.00")
    assert pending(env) == {("sales_invoice", "sales_invoice-10"): D_("-150.00"),
                            ("stock_adjustment", "stock_adjustment-20"): D_("-150.00")}
    made = {m["source_no"]: m["id"] for m in book_all(env, D4)}
    inv, cogs, var = account(env, "inventory"), account(env, "cogs"), account(env, "cost_var")
    assert var == "5206"
    assert entry_lines(env, made["sales_invoice-10"]) == {(inv, D_("150.00"), D_("0.00")),
                                                          (cogs, D_("0.00"), D_("150.00"))}
    assert entry_lines(env, made["stock_adjustment-20"]) == {(inv, D_("150.00"), D_("0.00")),
                                                             (var, D_("0.00"), D_("150.00"))}


def test_negative_sale_is_not_corrected_by_purchase(env):
    """اللي اتباع من غير رصيد بتكلفته المختارة، والشراء اللي بعده (بنفس السعر أو غيره) مابيغيّرهاش."""
    move(env, "purchase_invoice", 1, [S(env["item"], env["main"], 10, unit_cost="100")], D0)
    move(env, "sales_invoice", 10, [S(env["item"], env["main"], -10, unit_cost="100")], D1)
    move(env, "sales_invoice", 11, [S(env["item"], env["main"], -2, unit_cost="100")], D2, allow=True)
    move(env, "purchase_invoice", 2, [S(env["item"], env["main"], 5, unit_cost="120")], D3)
    move(env, "purchase_invoice", 3, [S(env["item"], env["main"], 5, unit_cost="100")], D3)
    assert pending(env) == {}


def test_zero_net_transfer_is_hidden_and_not_booked(env):
    move(env, "purchase_invoice", 1, [S(env["item"], env["main"], 10, unit_cost="100")], D0)
    move(env, "transfer", 30, [S(env["item"], env["main"], -4, unit_cost="100"),
                              S(env["item"], env["branch"], 4, transfer_of=0)], D2)
    drift(env, "transfer", 30, "-300.00", "300.00")
    assert pending(env) == {}
    rows = env["service"].pending(show_zero=True)
    assert [(r["source_type"], r["diff"], r["account"]) for r in rows] == [
        ("transfer", D_("0.00"), "من غير قيد (صافيه صفر)")]
    with pytest.raises(BusinessError, match="صافي فرقها صفر"):
        env["service"].book([sel(rows[0])], D4)


# ---- الحماية ---------------------------------------------------------------------------------
def _diff_setup(env):
    move(env, "purchase_invoice", 1, [S(env["item"], env["main"], 10, unit_cost="100")], D0)
    move(env, "sales_invoice", 10, [S(env["item"], env["main"], -5, unit_cost="100")], D3)
    drift(env, "sales_invoice", 10, "-350.00")
    return env["service"].pending()[0]


def test_stale_screen_is_rejected(env):
    row = _diff_setup(env)
    drift(env, "sales_invoice", 10, "-150.00")                                                  # بعد ما الشاشة اتفتحت
    with pytest.raises(BusinessError, match="تحديث"):
        env["service"].book([sel(row)], D4)
    assert env["db"].fetch_value("SELECT count(*) FROM inv.cost_adjustments") == 0


def test_dates_and_closed_year(env):
    row = _diff_setup(env)
    with pytest.raises(BusinessError, match="قبل تاريخ"):
        env["service"].book([sel(row)], D2)
    with pytest.raises(BusinessError, match="مفيش سنة مالية"):
        env["service"].book([sel(row)], dt.date(2027, 1, 5))
    # السنة ماتتقفلش وفيها فروق مستنية
    with pytest.raises(psycopg.errors.RaiseException, match="فروق التكلفة"):
        raw_close_year(env["db"], '2026')


def test_permissions(env, monkeypatch):
    row = _diff_setup(env)
    real = SESSION.can
    monkeypatch.setattr(SESSION, "can", lambda code: code != f"{PERM}.post" and real(code))
    with pytest.raises(PermissionDenied):
        env["service"].book([sel(row)], D4)
    monkeypatch.setattr(SESSION, "can", real)
    made = env["service"].book([sel(row)], D4)
    monkeypatch.setattr(SESSION, "can", lambda code: code != f"{PERM}.unpost" and real(code))
    with pytest.raises(PermissionDenied):
        env["service"].cancel(made[0]["id"])


def test_two_devices_book_same_document(env):
    row = _diff_setup(env)
    other = Database(env["db"].settings)
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def run(db):
        try:
            barrier.wait()
            CostDifferenceService(db).book([sel(row)], D4)
        except BusinessError as exc:
            errors.append(exc)

    try:
        threads = [threading.Thread(target=run, args=(env["db"],)), threading.Thread(target=run, args=(other,))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
    finally:
        other.close()
    assert len(errors) == 1 and "تحديث" in str(errors[0])
    assert env["db"].fetch_value("SELECT count(*) FROM inv.cost_adjustments") == 1
    assert pending(env) == {}


# ---- الشاشة ----------------------------------------------------------------------------------
def test_screen_lists_books_and_shows_detail_popup(env, monkeypatch):
    from app.ui.screens.cost_differences_screen import CostDetailDialog, CostDifferencesScreen

    _diff_setup(env)
    opened: list[str] = []
    monkeypatch.setattr(CostDetailDialog, "exec", lambda self: opened.append(self.windowTitle()) or 0)
    screen = CostDifferencesScreen(service=env["service"])
    assert screen.grid.rowCount() == 1 and "150.00" in screen.net_value.text()
    screen.grid.setCurrentCell(0, 1)   # RTL من غير ما الشاشة تتعرض: selectRow مابيلاقيش عمود
    screen.open_detail(0)
    assert opened and "sales_invoice-10" in opened[0]
    screen.date_edit.setDate(screen.date_edit.date().fromString("05/03/2026", "dd/MM/yyyy"))
    screen.book_selected()
    assert env["db"].fetch_value("SELECT count(*) FROM inv.cost_adjustments WHERE status = 'posted'") == 1
    assert screen.grid.rowCount() == 0
    screen.view_combo.setCurrentIndex(1)                       # «قيود الفروق»
    assert screen.grid.rowCount() == 1
    screen.grid.setCurrentCell(0, 1)   # RTL من غير ما الشاشة تتعرض: selectRow مابيلاقيش عمود
    screen.cancel_selected()
    assert env["db"].fetch_value("SELECT count(*) FROM inv.cost_adjustments WHERE status = 'cancelled'") == 1
    screen.close()
