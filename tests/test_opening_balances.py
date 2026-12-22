"""اختبارات «الأرصدة الافتتاحية» (0033: مستند واحد · السطور وحمايتها · مايتكررش · الأقسام · الحفظ بالتعارض لكل سطر ·
الترحيل بقيد OB واحد والفرق على 34 · إلغاء الترحيل · خانة «رصيد أول المدة» في العملاء والموردين · التفريع ·
رد (ج) مركز التكلفة · الصلاحيات · جهازين · الشاشة)."""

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
from app.services.customer_service import CustomerService
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied
from app.services.opening_balance_service import OpeningBalanceService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.supplier_service import SupplierService
from app.ui.common import messages
from tests.helpers import raw_close_year

D = dt.date(2026, 1, 1)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def env(qapp, temp_db, monkeypatch):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2025', '2025-01-01', '2025-12-31'), ('2026', '2026-01-01', '2026-12-31')")
    temp_db.execute("UPDATE acc.opening_balances SET balance_date = %s", [D])
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    shown: list[str] = []
    monkeypatch.setattr(messages, "ask_save", lambda _p: True)
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, _text: True)
    monkeypatch.setattr(messages, "show_saved", lambda _p: shown.append("saved"))
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    yield {"db": temp_db, "shown": shown, "service": OpeningBalanceService(temp_db)}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def acc(db, code):
    return one(db, "SELECT id FROM acc.accounts WHERE code = %s", code)


def cash_customer(db):
    return one(db, "SELECT id FROM party.customers WHERE code = '0'")


def cash_supplier(db):
    return one(db, "SELECT id FROM party.suppliers ORDER BY seq LIMIT 1")


def header(db):
    return db.fetch_one("SELECT * FROM acc.opening_balances WHERE id = 1")


def row_of(rows, **kw):
    return next(r for r in rows if all(r.get(k) == v for k, v in kw.items()))


def change(row, debit="", credit="", **extra):
    """تغيير من صف قسم (زي ما الشاشة بتبعته)."""
    return {"line_id": row.get("line_id"), "account_id": row["account_id"], "party_kind": row.get("party_kind"),
            "party_id": row.get("party_id"), "debit": debit, "credit": credit, "old_debit": row["debit"],
            "old_credit": row["credit"], "label": row.get("name"), **extra}


def fill(env):
    """خزنة 24,300 مدين + العميل النقدي 5,000 مدين + المورد 1,800 دائن."""
    service = env["service"]
    trs = service.section_rows("trs")[0]
    cus = row_of(service.section_rows("cus"), code="0")
    sup = service.section_rows("sup")[0]
    return service.save(None, [change(trs, "24300"), change(cus, "5000"), change(sup, credit="1800")],
                        header(env["db"])["row_version"])


# ---- القاعدة ---------------------------------------------------------------
def test_database_rules(env):
    db = env["db"]
    h = header(db)
    assert h["status"] == "draft" and h["balance_date"] == D
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO acc.opening_balances (id) VALUES (2)")
    with pytest.raises(psycopg.errors.RaiseException, match="مايتمسحش"):
        db.execute("DELETE FROM acc.opening_balances")
    # رد (ج): المبيعات والخدمات والمردودات والتكلفة من غير «لازم مركز تكلفة»
    assert one(db, "SELECT count(*) FROM acc.accounts WHERE code IN ('4101','4102','42','51') "
                   "AND requires_cost_center") == 0

    def ins(code, debit=0, credit=0, **party):
        cols = ", ".join(["account_id", "debit", "credit", *party])
        marks = ", ".join(["%s"] * (3 + len(party)))
        return one(db, f"INSERT INTO acc.opening_balance_lines ({cols}) VALUES ({marks}) RETURNING id",
                   acc(db, code), debit, credit, *party.values())

    with pytest.raises(psycopg.errors.CheckViolation):
        ins("110101", 10, 10)
    with pytest.raises(psycopg.errors.RaiseException, match="رئيسي"):
        ins("11", 10)
    with pytest.raises(psycopg.errors.RaiseException, match="حساب الأرصدة الافتتاحية"):
        ins("34", credit=10)
    with pytest.raises(psycopg.errors.RaiseException, match="لازم تختار العميل"):
        ins("1103", 10)
    with pytest.raises(psycopg.errors.RaiseException, match="مالوش طرف"):
        ins("110101", 10, customer_id=cash_customer(db))
    ins("1103", 100, customer_id=cash_customer(db))
    with pytest.raises(psycopg.errors.UniqueViolation):                    # مايتكررش
        ins("1103", 50, customer_id=cash_customer(db))
    ins("110101", 100)
    with pytest.raises(psycopg.errors.UniqueViolation):                    # الخزنة مرتين
        ins("110101", credit=5)
    db.execute("UPDATE acc.accounts SET requires_cost_center = true WHERE code = '5203'")
    with pytest.raises(psycopg.errors.RaiseException, match="لازم يتكتب عليه مركز تكلفة"):
        ins("5203", 10)
    ins("1201", 30)
    # المرحّل: السطور مقفولة والرأس كمان
    db.execute("UPDATE acc.opening_balances SET status = 'posted', posted_at = now()")
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
        ins("110102", 10)
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
        db.execute("UPDATE acc.opening_balances SET balance_date = '2026-02-01'")
    # التفريع بينقل السطر للـ «— عام» حتى لو مرحّل
    general = one(db, "SELECT acc.split_account(%s)", acc(db, "1201"))
    assert one(db, "SELECT count(*) FROM acc.opening_balance_lines WHERE account_id = %s", general) == 1
    db.execute("UPDATE acc.opening_balances SET status = 'draft'")
    assert header(db)["posted_at"] is None
    # مسح العميل بيمسح سطره (CASCADE) — والعميل اللي عليه قيود القاعدة بتمنعه أصلاً
    other = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                    "VALUES ('99', 'عميل تجربة', (SELECT group_id FROM party.customers WHERE code = '0'), 'EGP') "
                    "RETURNING id")
    ins("1103", 70, customer_id=other)
    db.execute("DELETE FROM party.customers WHERE id = %s", [other])
    assert one(db, "SELECT count(*) FROM acc.opening_balance_lines WHERE customer_id = %s", other) == 0


# ---- الـ Service --------------------------------------------------------------
def test_sections_and_save(env):
    db, service = env["db"], env["service"]
    trs = service.section_rows("trs")
    assert [r["code"] for r in trs][:2] == ["TRS-001", "TRS-002"] and trs[0]["line_id"] is None
    cus = service.section_rows("cus")
    assert row_of(cus, code="0")["account_code"] == "1103"
    version = fill(env)
    doc = service.get_document()
    assert doc["row_version"] == version and doc["total_debit"] == Decimal("29300.00")
    assert doc["total_credit"] == Decimal("1800.00")
    assert doc["sections"]["trs"]["lines"] == 1 and doc["sections"]["cus"]["lines"] == 1
    assert doc["sections"]["sup"]["credit"] == Decimal("1800.00") and doc["opening_account"]["code"] == "34"
    # تعديل + مسح (الفاضي = مالوش رصيد)
    trs0 = service.section_rows("trs")[0]
    service.save(None, [change(trs0, "25000")], doc["row_version"])
    assert service.section_rows("trs")[0]["debit"] == Decimal("25000.00")
    service.save(None, [change(service.section_rows("trs")[0], "")], None)
    assert service.section_rows("trs")[0]["line_id"] is None
    # الرأس: التاريخ بيتعدّل · لازم في سنة موجودة ومفتوحة
    v = header(db)["row_version"]
    service.save({"balance_date": dt.date(2026, 3, 1), "notes": "أرصدة البداية"}, [], v)
    assert header(db)["balance_date"] == dt.date(2026, 3, 1) and header(db)["notes"] == "أرصدة البداية"
    with pytest.raises(BusinessError, match="مفيش سنة مالية"):
        service.save({"balance_date": dt.date(2030, 1, 1), "notes": ""}, [], header(db)["row_version"])
    # «حسابات تانية»: سطر جديد + مايتكررش مع قسم العملاء
    oth = {"line_id": None, "account_id": acc(db, "1201"), "debit": "65000", "credit": "", "old_debit": 0,
           "old_credit": 0, "label": "أجهزة", "new_row": True}
    service.save(None, [oth], None)
    assert [r["account_code"] for r in service.section_rows("oth")] == ["1201"]
    dup = {"line_id": None, "account_id": acc(db, "1103"), "party_kind": "customer", "party_id": cash_customer(db),
           "debit": "10", "credit": "", "old_debit": 0, "old_credit": 0, "label": "تكرار", "new_row": True}
    with pytest.raises(BusinessError, match="مايتكررش"):
        service.save(None, [dup], None)
    with pytest.raises(BusinessError, match="مش الاتنين"):
        service.save(None, [change(service.section_rows("trs")[0], "5", "5")], None)
    # سجل التعديلات بالسطور
    log = db.fetch_all("SELECT action, details FROM sec.audit_log WHERE entity = 'acc.opening_balances' ORDER BY id")
    assert log and all(r["action"] == "update" for r in log)
    assert len(log[0]["details"]["lines"]["acc.opening_balance_lines"]["after"]) == 3


def test_post_and_unpost(env):
    db, service = env["db"], env["service"]
    with pytest.raises(BusinessError, match="مفيش ولا رصيد"):
        service.post(header(db)["row_version"])
    fill(env)
    service.post(header(db)["row_version"])
    h = header(db)
    assert h["status"] == "posted" and h["posted_at"] is not None
    entry = db.fetch_one("SELECT * FROM acc.journal_entries WHERE source_type = 'opening_balance'")
    assert entry["status"] == "posted" and entry["source_no"] == "OB" and entry["entry_no"].startswith("JV-")
    assert entry["entry_date"] == D and entry["total_debit"] == Decimal("29300.00")
    plug = db.fetch_one("SELECT l.debit, l.credit FROM acc.journal_lines l JOIN acc.accounts a ON a.id = l.account_id "
                        "WHERE l.entry_id = %s AND a.code = '34'", [entry["id"]])
    assert plug["credit"] == Decimal("27500.00")                           # 29,300 − 1,800
    assert service.get_document()["entry_id"] == entry["id"]
    # المرحّل مقفول
    with pytest.raises(BusinessError, match="الغي ترحيله الأول"):
        service.save(None, [change(service.section_rows("trs")[0], "1")], None)
    # إلغاء الترحيل يحفظ القيد وعكسه
    service.unpost(header(db)["row_version"])
    assert header(db)["status"] == "draft"
    assert one(db, "SELECT count(*) FROM acc.journal_entries WHERE source_type = 'opening_balance'") == 2
    # حفظ + ترحيل مرة واحدة
    service.save(None, [change(service.section_rows("trs")[0], "30000")], header(db)["row_version"], post=True)
    assert header(db)["status"] == "posted"
    actions = [r["action"] for r in db.fetch_all(
        "SELECT action FROM sec.audit_log WHERE entity = 'acc.opening_balances' ORDER BY id")]
    assert actions == ["update", "post", "unpost", "update", "post"]
    # السنة المقفولة ← مايتلغيش ترحيله
    service.unpost(header(db)["row_version"])
    service.save({"balance_date": dt.date(2025, 12, 31), "notes": ""}, [], header(db)["row_version"], post=True)
    raw_close_year(db, '2025')
    with pytest.raises(BusinessError, match="مقفولة"):
        service.unpost(header(db)["row_version"])


@pytest.mark.parametrize("party", ["customer", "supplier"])
def test_party_screen_without_opening_document(env, party):
    from app.ui.screens.customers_screen import CustomersScreen
    from app.ui.screens.suppliers_screen import SuppliersScreen

    db, shown = env["db"], env["shown"]
    db.execute("TRUNCATE acc.opening_balances")
    screen = CustomersScreen(CustomerService(db)) if party == "customer" else SuppliersScreen(SupplierService(db))
    try:
        screen.new_record()
        screen.name_ar.setText("طرف بدون رصيد")
        screen.save()
        assert shown[-1] == "saved", shown
        assert screen.current_record["name_ar"] == "طرف بدون رصيد"
        screen.edit_record()
        screen.name_ar.setText("طرف برصيد صفر")
        screen.opening_field.amount.setText("0.00")
        screen.save()
        assert screen.current_record["name_ar"] == "طرف برصيد صفر"
        screen.new_record()
        screen.name_ar.setText("طرف برصيد فعلي")
        assert not header(db)
        screen.opening_field.amount.setText("5000")
        screen.save()
        assert shown[-1] == "saved" and screen.mode == "view", shown
        saved = screen.current_id
        assert screen.load(saved)
        side = "debit" if party == "customer" else "credit"
        assert screen.current_record["opening_" + side] == Decimal("5000.00")
        assert header(db)["status"] == "draft"
        from app.services.statement_service import StatementService
        from app.services.customer_statement_service import CustomerStatementService
        from app.services.supplier_statement_service import SupplierStatementService
        detailed = CustomerStatementService(db) if party == "customer" else SupplierStatementService(db)
        day = header(db)["balance_date"]
        for amount in (5000, 5500):
            if amount == 5500:
                screen.edit_record()
                screen.opening_field.amount.setText("5500")
                screen.save()
            entry = db.fetch_one("SELECT * FROM acc.journal_entries WHERE source_type='opening_balance'")
            assert entry["status"] == "posted" and entry["total_debit"] == entry["total_credit"] == amount
            plug = db.fetch_one("SELECT l.* FROM acc.journal_lines l JOIN acc.accounts a ON a.id=l.account_id "
                                "WHERE a.code='34' AND l.entry_id=%s", [entry["id"]])
            assert plug["credit" if side == "debit" else "debit"] == amount
            report = StatementService(db).statement(party, saved, day, day)
            assert detailed.statement(saved, day, day)["end"] == amount  # المورد دائن بالموجب في كشفه
            assert report[side] == amount and report["end"] == (amount if side == "debit" else -amount)

        assert screen.load(saved) and screen.current_record["opening_" + side] == Decimal("5500.00")
        assert db.fetch_value("SELECT count(*) FROM acc.opening_balance_lines") == 1
        assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type='opening_balance'") == 1
        screen.edit_record()
        screen.opening_field.side.setCurrentIndex(1 - screen.opening_field.side.currentIndex())
        screen.save()
        assert detailed.statement(saved, day, day)["end"] == -5500
        screen.edit_record()
        screen.opening_field.amount.clear()
        screen.save()
        assert detailed.statement(saved, day, day)["end"] == 0
        assert not db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type='opening_balance'")
    finally:
        screen.deleteLater()


def test_missing_header_with_existing_lines_is_not_recreated(env):
    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    with db.atomic() as tx:
        service.set_party_balance(tx, "customer", cid, "5000", "", 0, 0)
    db.execute("TRUNCATE acc.opening_balances")
    with pytest.raises(BusinessError, match="بيانات افتتاحية"):
        with db.atomic() as tx:
            service.set_party_balance(tx, "customer", cid, "9000", "", 5000, 0)
    assert not header(db)
    assert service.party_balance("customer", cid)["debit"] == 5000


def test_missing_draft_is_atomic_and_unique_across_devices(env):
    from tests.helpers import run_two_devices

    db, first = env["db"], env["service"]
    cid, sid = cash_customer(db), cash_supplier(db)
    db.execute("TRUNCATE acc.opening_balances")
    with pytest.raises(ConcurrentEditError):
        with db.atomic() as tx:
            first.set_party_balance(tx, "customer", cid, "5000", "", 20, 0)
    assert not header(db)
    second = OpeningBalanceService(Database(db.settings))

    def save(service, party, key, debit, credit):
        with service.db.atomic() as tx:
            service.set_party_balance(tx, party, key, debit, credit, 0, 0)

    try:
        assert run_two_devices(
            (lambda: save(first, "customer", cid, "5000", ""), first.repository, "header"),
            (lambda: save(second, "supplier", sid, "", "700"), second.repository, "header"),
        ) == ["ok", "ok"]
        assert db.fetch_value("SELECT count(*) FROM acc.opening_balances") == 1
        assert first.party_balance("customer", cid)["debit"] == 5000
        assert first.party_balance("supplier", sid)["credit"] == 700
    finally:
        second.db.close()


def test_zero_still_clears_existing_party_balance(env):
    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    with db.atomic() as tx:
        assert service.set_party_balance(tx, "customer", cid, "100", "", 0, 0)
    with db.atomic() as tx:
        assert service.set_party_balance(tx, "customer", cid, "", "", 100, 0)
    assert service.repository.party_line("customer", cid) is None
    assert not service.repository.direct_sources()


def test_party_screens(env):
    """خانة «رصيد أول المدة» في العملاء والموردين = نفس السطر في المستند (ومايتكررش)."""
    db, service = env["db"], env["service"]
    customers, suppliers = CustomerService(db), SupplierService(db)
    cid = cash_customer(db)
    cust = customers.get_customer(cid)
    assert cust["opening_debit"] == 0 and cust["opening_status"] == "draft"
    data = {k: cust[k] for k in ("name_ar", "group_id", "payment_terms_days", "credit_limit", "currency_code",
                                 "vat_tax_code_id", "wht_tax_code_id", "is_active")}
    customers.save_customer(cid, {**data, "opening": {"debit": "7500", "credit": "", "old_debit": 0,
                                                      "old_credit": 0}}, cust["row_version"])
    row = row_of(service.section_rows("cus"), code="0")
    assert row["debit"] == Decimal("7500.00")
    # من المستند ← بيبان في شاشة العميل
    service.save(None, [change(row, "8000")], None)
    cust = customers.get_customer(cid)
    assert cust["opening_debit"] == Decimal("8000.00")
    # الشاشة شايفة الرصيد القديم ← تعارض (الجهاز التاني غيّره)
    with pytest.raises(ConcurrentEditError, match="رصيد أول المدة"):
        customers.save_customer(cid, {**data, "opening": {"debit": "1", "credit": "", "old_debit": "7500",
                                                          "old_credit": 0}}, cust["row_version"])
    # المورد: دائن
    sid = cash_supplier(db)
    sup = suppliers.get_supplier(sid)
    sdata = {k: sup[k] for k in ("name_ar", "group_id", "payment_terms_days", "currency_code", "vat_tax_code_id",
                                 "wht_tax_code_id", "is_active") if k in sup}
    suppliers.save_supplier(sid, {**sdata, "opening": {"debit": "", "credit": "1800", "old_debit": 0,
                                                       "old_credit": 0}}, sup["row_version"])
    assert service.section_rows("sup")[0]["credit"] == Decimal("1800.00")
    # عميل جديد برصيده في نفس الحفظ
    new_id = customers.save_customer(None, {**data, "name_ar": "شركة تجربة الرصيد",
                                            "opening": {"debit": "", "credit": "300", "old_debit": 0,
                                                        "old_credit": 0}})
    assert row_of(service.section_rows("cus"), ref_id=new_id)["credit"] == Decimal("300.00")
    # بعد الترحيل الخانة مقفولة (التغيير بيترفض · نفس القيمة عادي)
    service.post(header(db)["row_version"])
    cust = customers.get_customer(cid)
    assert cust["opening_status"] == "posted"
    with pytest.raises(BusinessError, match="مرحّل — رصيد أول المدة مايتعدّلش"):
        customers.save_customer(cid, {**data, "opening": {"debit": "9000", "credit": "", "old_debit": "8000",
                                                          "old_credit": 0}}, cust["row_version"])
    customers.save_customer(cid, {**data, "notes": "x", "opening": {"debit": "8000", "credit": "",
                                                                    "old_debit": "8000", "old_credit": 0}},
                            cust["row_version"])


def test_permissions(env):
    db, service = env["db"], env["service"]
    admin_id = db.fetch_value("SELECT id FROM sec.app_users WHERE username = %s", [DEFAULT_ADMIN_USERNAME])
    perm = "acc.opening_balances"
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {f"{perm}.view", f"{perm}.edit", f"{perm}.save"})
    fill(env)
    for call in (lambda: service.post(), lambda: service.unpost(),
                 lambda: service.save(None, [], None, post=True)):
        with pytest.raises(PermissionDenied):
            call()
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'acc.opening_balances.%%'")}
    assert codes == {f"{perm}.{a}" for a in ("view", "edit", "save", "export", "post", "unpost",
                                                         "negative")}


def test_two_devices(env):
    """جهازين: كل واحد بيعدّل سطر مختلف ← الاتنين بيتحفظوا · نفس السطر ← التاني بيترفض · الرأس بالإصدار."""
    db = env["db"]
    s1, s2 = env["service"], OpeningBalanceService(Database(db.settings))
    try:
        seen_trs = s1.section_rows("trs")
        seen_cus = s2.section_rows("cus")
        v = header(db)["row_version"]
        s1.save(None, [change(seen_trs[0], "1000")], v)
        s2.save(None, [change(row_of(seen_cus, code="0"), "2000")], v)          # سطر تاني ← عادي
        assert s1.get_document()["total_debit"] == Decimal("3000.00")
        with pytest.raises(ConcurrentEditError, match="اتعدّل من جهاز تاني"):
            s2.save(None, [change(seen_trs[0], "5000")], None)                  # نفس السطر بقيمة قديمة
        with pytest.raises(ConcurrentEditError):
            s2.save({"balance_date": dt.date(2026, 2, 1), "notes": ""}, [], v)  # الرأس بإصدار قديم
    finally:
        s2.db.close()


# ---- الشاشة ----------------------------------------------------------------
def test_screen(env):
    from app.ui.screens.opening_balances_screen import OpeningBalancesScreen

    db, shown = env["db"], env["shown"]
    screen = OpeningBalancesScreen(OpeningBalanceService(db))
    assert screen.current_id == 1 and screen.mode == "view"
    assert not screen.new_button.isVisible() and not screen.delete_button.isVisible()
    screen.show_section("trs")
    assert screen.section_table.rowCount() >= 2
    screen.edit_record()
    assert screen.mode == "edit"
    screen.set_amount(0, "dr", "24300")
    screen.show_section("cus")
    r = next(i for i in range(screen.section_table.rowCount()) if screen.section_rows[i]["code"] == "0")
    screen.set_amount(r, "dr", "5000")
    screen.show_section("sup")
    screen.set_amount(0, "cr", "1800")
    assert "27,500.00" in screen.balance_label.text()                      # الفرق على 34
    screen.save()
    assert screen.mode == "view" and shown[-1] == "saved"
    assert header(db)["row_version"] == screen.current_version
    doc = OpeningBalanceService(db).get_document()
    assert doc["total_debit"] == Decimal("29300.00") and doc["sections"]["cus"]["lines"] == 1
    # «حسابات تانية» + التشيك بوكس
    screen.edit_record()
    screen.show_section("oth")
    assert not screen.all_accounts.isChecked()
    screen.add_other_line({"account_id": acc(db, "1201"), "debit": "65000"})
    screen.save()
    assert [r["account_code"] for r in OpeningBalanceService(db).section_rows("oth")] == ["1201"]
    # ترحيل من العرض ← القيد · وإلغاء الترحيل
    screen.post_document()
    assert header(db)["status"] == "posted" and screen.edit_button.isEnabled()
    assert screen.unpost_button.isEnabled()
    screen.unpost_document()
    assert header(db)["status"] == "draft"
    screen.close()


def test_other_lines_party_from_line_query(env, monkeypatch):
    """«حسابات تانية»: الطرف الموقوف بيظهر بعلامته من استعلام السطور، والسطر اللي مااتلمسش مابيتبعتش."""
    from app.ui.screens.opening_balances_screen import O_PARTY, OpeningBalancesScreen
    from tests.test_journal_entries import party_queries, plain_customer

    db, service = env["db"], env["service"]
    customer = plain_customer(db)
    account = one(db, "INSERT INTO acc.accounts (parent_id, code, name_ar, nature, classification, party_kind) "
                      "SELECT parent_id, '1199', 'أوراق قبض عملاء', nature, classification, 'customer' "
                      "FROM acc.accounts WHERE code = '1103' RETURNING id")
    service.save(None, [{"line_id": None, "account_id": account, "party_kind": "customer",
                         "party_id": customer, "debit": "700", "credit": "", "old_debit": 0,
                         "old_credit": 0, "label": "x", "new_row": True}], header(db)["row_version"])
    db.execute("UPDATE party.customers SET is_active = false WHERE id = %s", [customer])
    seen = party_queries(monkeypatch, db)
    screen = OpeningBalancesScreen(service)
    try:
        screen.show_section("oth")
        screen.edit_record()
        cell = screen.other_table.cellWidget(0, O_PARTY)
        assert cell.text() == "77 — شركة النور (موقوف)" and cell.isEnabled() and seen == []
        assert screen.collect()["changes"] == []
        cell.set_value(None)
        assert len(screen.collect()["changes"]) == 1
    finally:
        screen.close()


def test_first_opening_direct_from_screen(env, qapp):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit
    from PySide6.QtCore import Qt
    from app.ui.screens.opening_balances_screen import OpeningBalancesScreen, M_DR, M_CR

    db = env["db"]
    db.execute("TRUNCATE acc.opening_balances")
    screen = OpeningBalancesScreen(env["service"])
    try:
        screen.show()
        qapp.processEvents()
        assert screen.edit_button.isEnabled() and not screen.post_button.isEnabled()
        assert not header(db)
        screen.show_section("cus")
        screen.edit_button.click()
        assert screen.mode == "edit"
        assert screen.section_table.item(0, M_DR).flags() & Qt.ItemIsEditable
        screen.set_amount(0, "dr", "5000")
        screen.cancel()
        assert not header(db) and not screen.post_button.isEnabled()
        screen.edit_button.click()
        screen.date_edit.setDate(D)
        screen.show_section("cus")
        table = screen.section_table
        cell = table.visualItemRect(table.item(0, M_DR)).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=cell)
        editor = table.findChild(QLineEdit)
        assert editor is not None
        QTest.keyClicks(editor, "5000")
        QTest.keyClick(editor, Qt.Key_Return)
        qapp.processEvents()
        assert "5,000.00" in screen.balance_label.text()
        screen.show_section("sup")
        assert screen.section_table.item(0, M_CR).flags() & Qt.ItemIsEditable
        screen.set_amount(0, "cr", "700")
        screen.save_button.click()
        assert env["shown"][-1] == "saved" and screen.mode == "view"
        assert header(db)["balance_date"] == D and header(db)["status"] == "draft"
        assert screen.post_button.isEnabled()
        screen.refresh_screen()
        doc = env["service"].get_document()
        assert doc["total_debit"] == 5000 and doc["total_credit"] == 700
        screen.post_button.click()
        assert header(db)["status"] == "posted" and screen.edit_button.isEnabled()
    finally:
        screen.deleteLater()

def test_first_opening_rejects_stale_unsaved_screen(env):
    db, service = env["db"], env["service"]
    db.execute("TRUNCATE acc.opening_balances")
    service.save({"balance_date": D, "notes": "أول جهاز"}, [], expected_version=0)
    with pytest.raises(ConcurrentEditError):
        service.save({"balance_date": D, "notes": "تاني جهاز"}, [], expected_version=0)
    assert header(db)["notes"] == "أول جهاز"


def test_direct_isolation_and_consolidation(env):
    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    service.save(None, [change(service.section_rows("sup")[0], "", "700")])
    with db.atomic() as tx:
        assert service.set_party_balance(tx, "customer", cid, "", "5000", 0, 0)
        assert not service.set_party_balance(tx, "customer", cid, "", "5000", 0, 5000)
    assert len(service.repository.direct_sources()) == 1
    assert not db.fetch_value("SELECT count(*) FROM acc.journal_lines WHERE supplier_id IS NOT NULL")
    version = header(db)["row_version"]
    moved = dt.date(2026, 2, 1)
    service.save({"balance_date": moved}, [], version)
    assert db.fetch_value("SELECT entry_date FROM acc.journal_entries WHERE source_type='opening_balance'") == moved
    with pytest.raises(ConcurrentEditError):
        service.save(None, [], version, post=True)
    service.save(None, [change(row_of(service.section_rows("cus"), code="0"), "5100")])
    assert db.fetch_value("SELECT sum(debit-credit) FROM acc.journal_lines WHERE customer_id=%s", [cid]) == 5100
    service.post(header(db)["row_version"])
    assert not service.repository.direct_sources()
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type='opening_balance'") == 1
    assert db.fetch_value("SELECT sum(debit-credit) FROM acc.journal_lines WHERE customer_id=%s", [cid]) == 5100
    assert db.fetch_value("SELECT sum(credit-debit) FROM acc.journal_lines WHERE supplier_id IS NOT NULL") == 700
    service.unpost(header(db)["row_version"])
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type='opening_balance'") == 2
    assert db.fetch_value("SELECT sum(debit-credit) FROM acc.journal_lines WHERE customer_id=%s", [cid]) == 0


def test_direct_permission_rollback(env):
    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    user = {"id": SESSION.user_id, "username": "clerk", "is_admin": False, "full_access": False}
    codes = {"acc.opening_balances.edit", "acc.opening_balances.save"}
    SESSION.start(user, codes)
    with pytest.raises(PermissionDenied), db.atomic() as tx:
        service.set_party_balance(tx, "customer", cid, 5000, 0, 0, 0)
    assert not service.repository.party_line("customer", cid)
    SESSION.start(user, codes | {"acc.opening_balances.post"})
    with db.atomic() as tx:
        service.set_party_balance(tx, "customer", cid, 5000, 0, 0, 0)
    with pytest.raises(PermissionDenied), db.atomic() as tx:
        service.set_party_balance(tx, "customer", cid, 0, 0, 5000, 0)
    assert service.party_balance("customer", cid)["debit"] == 5000
    assert len(service.repository.direct_sources()) == 1


def test_direct_closed_year(env):
    from tests.helpers import raw_close_year
    db, service = env["db"], env["service"]
    raw_close_year(db, "2026")
    with pytest.raises(BusinessError, match="مقفولة"), db.atomic() as tx:
        service.set_party_balance(tx, "supplier", cash_supplier(db), 5000, 0, 0, 0)
    assert not service.repository.direct_sources()
    assert not service.repository.lines()


def test_direct_same_party_devices(env):
    from tests.helpers import run_two_devices
    db, first = env["db"], env["service"]
    cid = cash_customer(db)
    second = OpeningBalanceService(Database(db.settings))

    def save(service, amount):
        with service.db.atomic() as tx:
            service.set_party_balance(tx, "customer", cid, amount, 0, 0, 0)

    try:
        results = run_two_devices(
            (lambda: save(first, 5000), first.repository, "header"),
            (lambda: save(second, 6000), second.repository, "header"))
        assert results.count("ok") == 1 and any("ConcurrentEditError" in r for r in results)
        assert len(first.repository.direct_sources()) == 1
        assert first.party_balance("customer", cid)["debit"] == db.fetch_value(
            "SELECT sum(debit) FROM acc.journal_lines WHERE customer_id=%s", [cid])
    finally:
        second.db.close()


@pytest.mark.parametrize("kind", ["customer", "supplier"])
def test_new_party_after_posted_ob(env, kind):
    from app.ui.screens.customers_screen import CustomersScreen
    from app.ui.screens.suppliers_screen import SuppliersScreen
    from app.services.statement_service import StatementService
    from tests.helpers import raw_close_year

    db, service = env["db"], env["service"]
    fill(env)
    service.save({"balance_date": dt.date(2025, 1, 1)}, [], header(db)["row_version"], post=True)
    raw_close_year(db, "2025")
    original = header(db)
    journal = service.posting.entry_for("opening_balance", 1)
    screen = CustomersScreen(CustomerService(db)) if kind == "customer" else SuppliersScreen(SupplierService(db))
    try:
        screen.new_record()
        screen.name_ar.setText("طرف جديد بعد الترحيل")
        screen.opening_field.amount.setText("1650")
        screen.save()
        assert screen.mode == "view", env["shown"]
        key = screen.current_id
        today = db.fetch_value("SELECT CURRENT_DATE")
        for amount in (1650, 1650, 5000, 0):
            assert screen.load(key)
            screen.edit_record()
            assert screen.opening_field.amount.isEnabled()
            screen.opening_field.amount.setText(str(amount))
            screen.save()
            assert screen.mode == "view", env["shown"]
            assert screen.load(key)
            side = "debit" if kind == "customer" else "credit"
            assert screen.current_record["opening_" + side] == amount
            assert StatementService(db).statement(kind, key, today, today)[side] == amount
            entries = db.fetch_all("SELECT * FROM acc.journal_entries WHERE source_type='opening_balance' AND source_id<>1")
            assert len(entries) == int(bool(amount))
            if amount:
                assert entries[0]["status"] == "posted" and entries[0]["entry_date"] == today
                assert entries[0]["total_debit"] == entries[0]["total_credit"] == amount
            assert original == header(db)
            assert journal == service.posting.entry_for("opening_balance", 1)
    finally:
        screen.deleteLater()


def test_supplement_survives_ob_cycle(env):
    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    service.save(None, [change(service.section_rows("trs")[0], "100")], post=True)
    with db.atomic() as tx:
        service.set_party_balance(tx, "customer", cid, 1650, 0, 0, 0)
    with pytest.raises(ConcurrentEditError), db.atomic() as tx:
        service.set_party_balance(tx, "customer", cid, 2000, 0, 0, 0)
    service.unpost(header(db)["row_version"])
    with pytest.raises(BusinessError, match="مستقل"):
        service.save(None, [change(row_of(service.section_rows("cus"), code="0"), "1650")])
    service.post(header(db)["row_version"])
    assert db.fetch_value("SELECT sum(debit-credit) FROM acc.journal_lines WHERE customer_id=%s", [cid]) == 1650
    assert service.party_balance("customer", cid)["debit"] == 1650
    assert db.fetch_value("SELECT sum(l.credit-l.debit) FROM acc.journal_lines l JOIN acc.accounts a "
                          "ON a.id=l.account_id JOIN acc.journal_entries e ON e.id=l.entry_id "
                          "WHERE a.code='34' AND e.source_id<0") == 1650
    SESSION.start({"id": SESSION.user_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"acc.opening_balances.edit", "acc.opening_balances.save", "acc.opening_balances.post"})
    with pytest.raises(PermissionDenied), db.atomic() as tx:
        service.set_party_balance(tx, "customer", cid, 0, 0, 1650, 0)
    assert service.party_balance("customer", cid)["debit"] == 1650


@pytest.mark.parametrize("kind,section,code", [("customer", "cus", "1103"), ("supplier", "sup", "2101")])
@pytest.mark.parametrize("posted", [True, False])
def test_control_change_preserves_identity(env, kind, section, code, posted):
    from tests.test_customer_groups import sub_account as customer_accounts
    from tests.test_supplier_groups import sub_account as supplier_accounts
    from app.services.statement_service import StatementService

    db, service = env["db"], env["service"]
    customer = kind == "customer"
    setup = customer_accounts if customer else supplier_accounts
    old, new = setup(db, {code: acc(db, code)})
    key = cash_customer(db) if customer else cash_supplier(db)
    side = "debit" if customer else "credit"
    with db.atomic() as tx:
        service.set_party_balance(tx, kind, key, 5000 if customer else 0, 0 if customer else 5000, 0, 0)
    if posted:
        service.post(header(db)["row_version"])
    before = service.repository.party_line(kind, key)
    db.execute(f"UPDATE party.{kind}_groups SET control_account_id=%s WHERE control_account_id=%s", [new, old])
    card = CustomerService(db).get_customer(key) if customer else SupplierService(db).get_supplier(key)
    assert card["opening_" + side] == 5000
    assert card["opening_status"] == ("posted" if posted else "draft")
    row = row_of(service.section_rows(section), ref_id=key)
    assert row["account_id"] == old and row["line_id"] == before["id"] and row[side] == 5000
    assert service.get_document()["sections"][section][side] == 5000
    assert not service.section_rows("oth")
    with pytest.raises(BusinessError), db.atomic() as tx:
        service.set_party_balance(tx, kind, key, 1650, 0, 0, 0)
    assert StatementService(db).statement(kind, key, D, D)[side] == 5000
    if not posted:
        with pytest.raises(BusinessError, match="مايتكررش"):
            service.save(None, [{"account_id": new, "party_kind": kind, "party_id": key,
                                 "debit": 1650, "new_row": True}])
        with db.atomic() as tx:
            service.set_party_balance(tx, kind, key, 1650, 0, before["debit"], before["credit"])
        updated = service.repository.party_line(kind, key)
        assert updated["id"] == before["id"] and updated["account_id"] == new
        assert StatementService(db).statement(kind, key, D, D)["end"] == 1650
    assert len(service.repository.party_lines(kind, key)) == 1
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type='opening_balance'") == 1


def test_legacy_duplicate_control_rows_fail_closed(env):
    from tests.test_customer_groups import sub_account
    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    first, second = sub_account(db, {"1103": acc(db, "1103")})
    for account in (first, second):
        db.execute("INSERT INTO acc.opening_balance_lines (customer_id, account_id, debit) VALUES (%s,%s,5000)",
                   [cid, account])
    with pytest.raises(BusinessError, match="أكتر من رصيد"):
        service.party_balance("customer", cid)
    with pytest.raises(BusinessError, match="مكرر"):
        service.post(header(db)["row_version"])
    assert header(db)["status"] == "draft"
    assert not db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type='opening_balance'")


def test_numbered_screen_deltas_and_trial_balance(env):
    from app.services.trial_balance_service import TrialBalanceService
    from app.services.statement_service import StatementService
    from app.ui.screens.opening_balances_screen import OpeningBalancesScreen
    from tests.test_journal_entries import raw_entry, post_sql

    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    post_sql(db, raw_entry(db, D))
    service.save(None, [change(row_of(service.section_rows("cus"), code="0"), "5000")], post=True)
    original = service.posting.entry_for("opening_balance", 1)
    screen = OpeningBalancesScreen(service)
    try:
        numbers = [screen.number_edit.text()]
        assert original["entry_no"] == numbers[0]
        for amount, delta in [(6500, 1500), (6500, 0), (4200, -2300), (-300, -4500), (0, 300)]:
            screen.edit_button.click()
            assert screen.mode == "edit" and not screen.date_edit.isEnabled()
            screen.show_section("cus")
            i = next(i for i, row in enumerate(screen.section_rows) if row["ref_id"] == cid)
            screen.set_amount(i, "dr" if amount >= 0 else "cr", str(abs(amount)))
            screen.save_button.click()
            assert screen.mode == "view", env["shown"]
            if delta:
                number = screen.number_edit.text()
                assert number not in numbers and number.startswith("JV-")
                numbers.append(number)
                rows = db.fetch_all("SELECT a.code, l.debit-l.credit AS net FROM acc.journal_entries e "
                                    "JOIN acc.journal_lines l ON l.entry_id=e.id JOIN acc.accounts a ON a.id=l.account_id "
                                    "WHERE e.entry_no=%s AND e.status='posted'", [number])
                assert {r["code"]: r["net"] for r in rows} == {"1103": delta, "34": -delta}
            assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_no='OB'") == len(numbers)
            assert service.posting.entry_for("opening_balance", 1) == original
            assert StatementService(db).statement("customer", cid, D, D)["end"] == amount
            trial = TrialBalanceService(db).trial_balance(D, D, show_zero=True)
            assert trial["balanced"]
            account = row_of(trial["accounts"], code="1103")
            assert account["ed"] - account["ec"] == amount
        assert db.fetch_value("SELECT count(DISTINCT entry_no) FROM acc.journal_entries") == len(numbers) + 1
    finally:
        screen.deleteLater()


def test_numbered_adjustment_concurrency_and_reversal(env):
    from tests.helpers import run_two_devices
    db, first = env["db"], env["service"]
    first.post(fill(env))
    version = header(db)["row_version"]
    other = OpeningBalanceService(Database(db.settings))
    row = row_of(first.section_rows("cus"), code="0")
    try:
        results = run_two_devices(
            (lambda: first.adjust([change(row, "6500")], version), first.repository, "header"),
            (lambda: other.adjust([change(row, "7000")], version), other.repository, "header"))
        assert results.count("ok") == 1 and any("ConcurrentEditError" in r for r in results)
    finally:
        other.db.close()
    first.unpost(header(db)["row_version"])
    assert not db.fetch_all("SELECT account_id FROM acc.journal_lines GROUP BY account_id HAVING sum(debit-credit)<>0")
    first.post(header(db)["row_version"])
    assert db.fetch_value("SELECT count(DISTINCT entry_no) FROM acc.journal_entries") == 4
    assert db.fetch_value("SELECT sum(debit-credit) FROM acc.journal_lines WHERE customer_id=%s",
                          [cash_customer(db)]) == first.party_balance("customer", cash_customer(db))["debit"]


def test_numbered_manual_and_opening_simultaneous(env):
    from app.services.journal_service import JournalService
    from app.ui.screens.journal_entries_screen import JournalEntriesScreen
    from tests.helpers import run_two_devices
    from tests.test_journal_entries import raw_entry
    db, service = env["db"], env["service"]
    version = fill(env)
    manual_id = raw_entry(db, D)
    second = Database(db.settings)
    manual = JournalService(second)
    try:
        assert run_two_devices(
            (lambda: service.post(version), service.repository, "header"),
            (lambda: manual.post(manual_id), manual.repository, "get_entry")) == ["ok", "ok"]
    finally:
        second.close()
    entries = db.fetch_all("SELECT * FROM acc.journal_entries ORDER BY entry_no")
    assert [e["entry_no"] for e in entries] == ["JV-2026-00001", "JV-2026-00002"]
    entry = row_of(entries, source_no="OB")
    screen = JournalEntriesScreen(JournalService(db))
    try:
        assert screen.load(entry["id"])
        assert screen.number_edit.text() == entry["entry_no"]
        assert screen.format_cell("entry_no", entry["entry_no"], entry) == entry["entry_no"]
    finally:
        screen.deleteLater()


def test_adjustment_atomicity_permission_and_year(env):
    from tests.helpers import raw_close_year
    db, service = env["db"], env["service"]
    service.post(fill(env))
    before = header(db)
    changes = [change(service.section_rows("trs")[0], "100")]
    with pytest.raises(BusinessError):
        service.adjust(changes + [{"debit": 100}], before["row_version"])
    assert header(db) == before
    assert service.section_rows("trs")[0]["debit"] == 24300
    raw_close_year(db, "2026")
    with pytest.raises(BusinessError, match="مقفولة"):
        service.adjust(changes, before["row_version"])
    SESSION.start({"id": SESSION.user_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"acc.opening_balances.edit", "acc.opening_balances.save"})
    with pytest.raises(PermissionDenied):
        service.adjust(changes, before["row_version"])
    assert header(db) == before
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries") == 1


def test_adjust_rejects_missing_initial_journal(env):
    db, service = env["db"], env["service"]
    service.save(None, [change(row_of(service.section_rows("cus"), code="0"), "5000")])
    # An inconsistent imported document must never result in just the delta reaching the ledger.
    db.execute("UPDATE acc.opening_balances SET status='posted', posted_at=now()")
    head = header(db)
    row = row_of(service.section_rows("cus"), code="0")
    with pytest.raises(BusinessError, match="مطابق"):
        service.adjust([change(row, "6500")], head["row_version"])
    assert header(db) == head
    assert service.party_balance("customer", cash_customer(db))["debit"] == 5000
    assert not db.fetch_value("SELECT count(*) FROM acc.journal_entries")


def test_legacy_source_label_cannot_double_balance(env):
    from app.services.posting_service import PostingLine
    from app.services.trial_balance_service import TrialBalanceService
    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    service.save(None, [change(row_of(service.section_rows("cus"), code="0"), "5000")])
    with db.atomic() as tx:
        service.posting.post_document(
            tx, doc_type="opening_balance", source_id=1, source_no="OB-2026", entry_date=D,
            description="افتتاح", lines=[
                PostingLine("line", 5000, account_id=acc(db, "1103"), party=("customer", cid)),
                PostingLine("opening", 5000)])
        service.repository.set_status("posted", SESSION.user_id, tx)
    service.adjust([change(row_of(service.section_rows("cus"), code="0"), "6500")], header(db)["row_version"])
    service.unpost(header(db)["row_version"])
    service.post(header(db)["row_version"])
    trial = TrialBalanceService(db).trial_balance(D, D)
    assert trial["balanced"]
    assert row_of(trial["accounts"], code="1103")["ed"] == 6500
    assert row_of(trial["accounts"], code="34")["ec"] == 6500


def test_wrong_direct_party_same_amount_is_not_consolidated(env):
    from app.services.posting_service import PostingLine
    db, service = env["db"], env["service"]
    cid = cash_customer(db)
    service.save(None, [change(row_of(service.section_rows("cus"), code="0"), "5000")])
    line_id = service.repository.party_line("customer", cid)["id"]
    other = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                    "VALUES ('99', 'طرف آخر', (SELECT group_id FROM party.customers WHERE code='0'), 'EGP') "
                    "RETURNING id")
    with db.atomic() as tx:
        service.posting.post_document(tx, doc_type="opening_balance", source_id=line_id+1,
            source_no=f"OB-{line_id}", entry_date=D, description="افتتاح",
            lines=[PostingLine("line", 5000, account_id=acc(db, "1103"), party=("customer", other)),
                   PostingLine("opening", 5000)])
    with pytest.raises(BusinessError, match="مطابق"):
        service.post(header(db)["row_version"])
    assert header(db)["status"] == "draft"
    assert db.fetch_value("SELECT sum(debit-credit) FROM acc.journal_lines WHERE customer_id=%s", [other]) == 5000
    assert not db.fetch_value("SELECT count(*) FROM acc.journal_lines WHERE customer_id=%s", [cid])


def test_equal_totals_wrong_party_rejected_on_adjust_and_reverse(env):
    from app.services.posting_service import PostingLine
    db, service = env["db"], env["service"]
    service.save(None, [change(row_of(service.section_rows("cus"), code="0"), "5000")])
    with db.atomic() as tx:
        service.posting.post_document(tx, doc_type="opening_balance", source_id=1, source_no="OB",
            entry_date=D, description="افتتاح", lines=[
                PostingLine("line", 5000, account_id=acc(db, "110101")), PostingLine("opening", 5000)])
        service.repository.set_status("posted", SESSION.user_id, tx)
    original = header(db)
    with pytest.raises(BusinessError, match="مطابق"):
        service.adjust([change(row_of(service.section_rows("cus"), code="0"), "6500")], original["row_version"])
    with pytest.raises(BusinessError, match="مطابق"):
        service.unpost(original["row_version"])
    assert header(db) == original
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries") == 1


def test_mixed_opening_cycles_match_each_trial_account(env):
    """Equal opposing edits, fractions and sign changes must survive repeated reversals."""
    from app.services.trial_balance_service import TrialBalanceService
    from app.services.statement_service import StatementService
    db, service = env["db"], env["service"]
    ledger = StatementService(db)
    trial = TrialBalanceService(db)
    cid, sid = cash_customer(db), cash_supplier(db)
    service.post(fill(env))
    keys = ("1103", "2101", "110101")

    def check(values):
        result = trial.trial_balance(D, D, show_zero=True)
        assert result["balanced"]
        for code, expected in zip((*keys, "34"), (*values, -sum(values))):
            account = row_of(result["accounts"], code=code)
            assert account["ed"] - account["ec"] == expected, code
        assert ledger.statement("customer", cid, D, D)["end"] == values[0]
        assert ledger.statement("supplier", sid, D, D)["end"] == values[1]

    for raw in (("6500", "-3300", "24300"), ("6500.01", "-6500.01", "0"),
                ("-250.15", "250.15", "100"), ("0", "0", "0"), ("5000", "-1800", "24300")):
        values = tuple(map(Decimal, raw))
        rows = (row_of(service.section_rows("cus"), ref_id=cid), row_of(service.section_rows("sup"), ref_id=sid),
                row_of(service.section_rows("trs"), account_code=keys[2]))
        changes = [change(r, max(v, 0), max(-v, 0)) for r, v in zip(rows, values)]
        service.adjust(changes, header(db)["row_version"])
        check(values)
        if any(values):
            service.unpost(header(db)["row_version"])
            check((0, 0, 0))
            service.post(header(db)["row_version"])
            check(values)
    entries = db.fetch_all("SELECT entry_no, total_debit, total_credit FROM acc.journal_entries")
    assert all(e["entry_no"] and e["total_debit"] == e["total_credit"] > 0 for e in entries)
    assert len({e["entry_no"] for e in entries}) == len(entries)


@pytest.mark.parametrize("kind", ["customer", "supplier"])
@pytest.mark.parametrize("mode", ["draft", "direct", "supplement"])
def test_notes_do_not_post_or_move_opening_after_group_change(env, kind, mode):
    from tests.test_customer_groups import sub_account as customer_accounts
    from tests.test_supplier_groups import sub_account as supplier_accounts
    from app.services.trial_balance_service import TrialBalanceService

    db, service = env["db"], env["service"]
    if kind == "customer":
        setup, code, section, party = customer_accounts, "1103", "cus", cash_customer(db)
        cards = CustomerService(db)
        get, save = cards.get_customer, cards.save_customer
        d, c = 5000, 0
    else:
        setup, code, section, party = supplier_accounts, "2101", "sup", cash_supplier(db)
        cards = SupplierService(db)
        get, save = cards.get_supplier, cards.save_supplier
        d, c = 0, 5000
    old, new = setup(db, {code: acc(db, code)})
    if mode == "draft":
        service.save(None, [change(row_of(service.section_rows(section), ref_id=party), d, c)])
    else:
        if mode == "supplement":
            service.save(None, [change(service.section_rows("trs")[0], 100)], post=True)
        with db.atomic() as tx:
            service.set_party_balance(tx, kind, party, d, c, 0, 0)
    db.execute(f"UPDATE party.{kind}_groups SET control_account_id=%s WHERE control_account_id=%s", [new, old])
    card = get(party)
    def snapshot():
        return (db.fetch_all("SELECT * FROM acc.journal_entries ORDER BY id"),
                db.fetch_all("SELECT * FROM acc.journal_lines ORDER BY id"),
                service.repository.lines(), header(db))
    before = snapshot()
    save(party, {**card, "notes": "تعديل الملاحظات فقط",
                 "opening": {"debit": d, "credit": c, "old_debit": d, "old_credit": c}}, card["row_version"])
    assert snapshot() == before
    result = TrialBalanceService(db).trial_balance(D, db.fetch_value("SELECT CURRENT_DATE"), show_zero=True)
    assert result["balanced"]
    for account, expected in ((new, 0), (old, 0 if mode == "draft" else d - c)):
        line = row_of(result["accounts"], id=account)
        assert line["ed"] - line["ec"] == expected


def test_opposite_party_balances_match_ledger_across_ob_cycles(env):
    from app.services.trial_balance_service import TrialBalanceService
    from app.services.statement_service import StatementService

    db, service = env["db"], env["service"]
    first = cash_customer(db)
    second = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                     "VALUES ('99', 'عميل ثان', (SELECT group_id FROM party.customers WHERE code='0'), 'EGP') "
                     "RETURNING id")
    today = db.fetch_value("SELECT CURRENT_DATE")
    trial, ledger = TrialBalanceService(db), StatementService(db)

    def verify(date_from, date_to, first_net, second_net):
        report = trial.trial_balance(date_from, date_to, level="leaf", show_zero=True)
        assert report["balanced"]
        for party_id, net in ((first, first_net), (second, second_net)):
            assert ledger.statement("customer", party_id, date_from, date_to)["end"] == net
        assert row_of(report["accounts"], code="1103")["end"] == first_net + second_net
        assert row_of(report["accounts"], code="34")["end"] == -(first_net + second_net)

    service.save(None, [change(row_of(service.section_rows("cus"), ref_id=first), "5000")], post=True)
    with db.atomic() as tx:
        service.set_party_balance(tx, "customer", second, 0, 5000, 0, 0)
    if today > D:
        verify(D, today - dt.timedelta(days=1), 5000, 0)
    verify(D, today, 5000, -5000)
    service.adjust([change(row_of(service.section_rows("cus"), ref_id=first), "6500")], header(db)["row_version"])
    verify(today, today, 6500, -5000)
    service.unpost(header(db)["row_version"])
    verify(D, today, 0, -5000)
    service.post(header(db)["row_version"])
    verify(D, today, 6500, -5000)
    with db.atomic() as tx:
        service.set_party_balance(tx, "customer", second, 0, 0, 0, 5000)
    verify(D, today, 6500, 0)


@pytest.mark.parametrize("remove", [False, True])
def test_stale_opening_screen_keeps_other_devices_cost_center(env, remove):
    from app.ui.screens.opening_balances_screen import OpeningBalancesScreen, O_DEL, O_DR

    db, service = env["db"], env["service"]
    service.save(None, [{"account_id": acc(db, "1201"), "debit": 1000}])
    screen = OpeningBalancesScreen(service)
    try:
        screen.edit_record()
        screen.show_section("oth")
        if remove:
            screen.other_table.cellWidget(0, O_DEL).click()
        else:
            screen.other_table.cellWidget(0, O_DR).setText("1500")
        version = screen.current_version
        line = service.section_rows("oth")[0]
        cc = db.fetch_value("SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active LIMIT 1")
        assert cc
        service.save(None, [{"line_id": line["id"], "old_debit": 1000, "debit": 1000, "cost_center_id": cc}], version)
        payload = screen.collect()
        with pytest.raises(ConcurrentEditError):
            service.save(payload["header"], payload["changes"], version)
        assert service.section_rows("oth")[0]["cost_center_id"] == cc
    finally:
        screen.deleteLater()


@pytest.mark.parametrize("posted", [True, False])
def test_branch_cost_center_keeps_opening_dimensions(env, posted):
    from app.services.cost_center_service import CostCenterService
    db, ob = env["db"], env["service"]
    cc = db.fetch_value("SELECT id FROM acc.cost_centers WHERE code='11'")
    ob.save(None, [{"account_id": acc(db, "1201"), "debit": 1000, "cost_center_id": cc}], post=posted)
    version = header(db)["row_version"]
    centers = CostCenterService(db)
    plan = centers.branch_plan(cc)
    centers.branch_center(cc, {**plan["defaults"], "name_ar": "مركز اختبار"}, plan["expected_version"])
    child = db.fetch_value("SELECT id FROM acc.cost_centers WHERE code=%s", [plan["general"]["code"]])
    row = ob.section_rows("oth")[0]
    assert row["cost_center_id"] == child and header(db)["row_version"] > version
    if not posted:
        ob.post()
    ob.adjust([{"line_id": row["id"], "old_debit": 1000, "debit": 1400}], header(db)["row_version"])
    assert db.fetch_value("SELECT sum(debit-credit) FROM acc.journal_lines WHERE cost_center_id=%s", [child]) == 1400
    ob.unpost()
    assert ob.repository.screen_is_clear(db)


def test_inactive_party_unpost_is_atomic(env):
    db, ob = env["db"], env["service"]
    cid = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                  "VALUES ('99', 'طرف موقوف', (SELECT group_id FROM party.customers WHERE code='0'), 'EGP') "
                  "RETURNING id")
    ob.save(None, [change(row_of(ob.section_rows("cus"), ref_id=cid), "1000")], post=True)
    db.execute("UPDATE party.customers SET is_active=false WHERE id=%s", [cid])
    original = header(db)
    with pytest.raises(BusinessError, match="موقوف"):
        ob.unpost()
    assert header(db) == original and ob.repository.screen_matches(D, db)
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries") == 1


@pytest.mark.parametrize("kind", ["customer", "supplier"])
def test_card_and_opening_simultaneous(env, kind):
    from tests.helpers import run_two_devices
    db, ob = env["db"], env["service"]
    second = Database(db.settings)
    if kind == "customer":
        cards = CustomerService(second)
        get, save, section, key = cards.get_customer, cards.save_customer, "cus", cash_customer(db)
    else:
        cards = SupplierService(second)
        get, save, section, key = cards.get_supplier, cards.save_supplier, "sup", cash_supplier(db)
    card = get(key)
    opening = {"debit": 1000, "old_debit": 0, "old_credit": 0}
    row = row_of(ob.section_rows(section), ref_id=key)
    try:
        results = run_two_devices(
            (lambda: save(key, {**card, "opening": opening}, card["row_version"]),
             cards.repository, "update_" + kind),
            (lambda: ob.save(None, [change(row, "2000")]), ob.repository, "header"))
        assert results.count("ok") == 1 and any("ConcurrentEditError" in r for r in results), results
        ob.post()
        assert db.fetch_value(f"SELECT sum(debit-credit) FROM acc.journal_lines WHERE {kind}_id=%s", [key]) == (
            1000 if results[0] == "ok" else 2000)
    finally:
        second.close()


@pytest.mark.parametrize("kind,code", [("customer", "1103"), ("supplier", "2101")])
def test_posted_control_split_preserves_party_balance(env, kind, code):
    db, ob = env["db"], env["service"]
    key = cash_customer(db) if kind == "customer" else cash_supplier(db)
    ob.post(fill(env))
    original = ob.party_balance(kind, key)
    general = db.fetch_value("SELECT acc.split_account(%s)", [acc(db, code)])
    assert db.fetch_value("SELECT role_code FROM acc.accounts WHERE id=%s", [general]) == kind + "s"
    assert ob.party_balance(kind, key) == original
    assert ob.repository.screen_matches(D, db)
    ob.unpost()
    assert ob.repository.screen_is_clear(db)


def test_direct_party_cost_center_split(env):
    from app.services.cost_center_service import CostCenterService
    db, ob = env["db"], env["service"]
    key = cash_customer(db)
    with db.atomic() as tx:
        ob.set_party_balance(tx, "customer", key, 1000, 0, 0, 0)
    cc = db.fetch_value("SELECT id FROM acc.cost_centers WHERE code='11'")
    ob.save(None, [change(row_of(ob.section_rows("cus"), ref_id=key), "1000", cost_center_id=cc)])
    centers = CostCenterService(db)
    plan = centers.branch_plan(cc)
    centers.branch_center(cc, {**plan["defaults"], "name_ar": "مركز فرعي جديد"}, plan["expected_version"])
    ob.post()
    assert ob.repository.screen_matches(D, db)
    assert ob.repository.party_line("customer", key)["cost_center_id"] != cc
