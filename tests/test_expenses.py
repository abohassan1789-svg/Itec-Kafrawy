"""اختبارات «المصروفات» (المرحلة 9 — سكريبت 0057): الحماية في القاعدة · الترقيم EXP من أول ترحيل · القيد بمحرك
الترحيل (النوع / ض.ق.م / الخزنة أو البنك) · التحميل على أمر توريد والتوزيع على أكتر من أمر (بالتساوي / بالنسبة /
يدوي — المجموع = المصروف بالظبط) · العملة = عملة الخزنة · الرصيد جوه قفل الخزنة وصلاحية «من غير رصيد» ·
إلغاء الترحيل · الصلاحيات · جهازين · الشاشة."""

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
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied
from app.services.expense_service import ExpenseService, split_amount
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.trial_balance_service import TrialBalanceService
from app.services.voucher_service import VoucherService
from app.ui.common import messages
from tests.helpers import raw_close_year

D = dt.date(2026, 3, 10)
D_ = Decimal
PERM = "acc.expenses"
ALL = ("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative")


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
    asked: list[str] = []
    monkeypatch.setattr(messages, "ask_save", lambda _p: True)
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, text: asked.append(text) or True)
    monkeypatch.setattr(messages, "show_saved", lambda _p: shown.append("saved"))
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    center = one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    projects = [one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code, amount) "
                        "VALUES (%s, %s, %s, 'EGP', %s) RETURNING id", code, name, center, amount)
                for code, name, amount in (("Itec-901", "لوحات توزيع", 480000), ("Itec-902", "إنذار حريق", 260000),
                                           ("Itec-903", "نظام BMS", 760000))]
    yield {"db": db, "shown": shown, "asked": asked, "svc": ExpenseService(db), "p": projects, "center": center}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def etype(db, code="EXT-001"):
    return one(db, "SELECT id FROM exp.expense_types WHERE code = %s", code)


def treasury(db, code="TRS-001"):
    return one(db, "SELECT id FROM cash.treasuries WHERE code = %s", code)


def bank(db, code="BNK-001-01"):
    return one(db, "SELECT id FROM cash.bank_accounts WHERE code = %s", code)


def fund(db, amount="50000", source="treasury", d=dt.date(2026, 1, 5)):
    """فلوس في الخزنة / البنك (سند قبض من العميل النقدي)."""
    customer = one(db, "SELECT id FROM party.customers WHERE code = '0'")
    VoucherService("receipt", db).save_draft(None, {
        "voucher_date": d, "party_id": customer, "source_kind": source,
        "treasury_id": treasury(db) if source == "treasury" else None,
        "bank_account_id": bank(db) if source == "bank" else None, "amount": amount,
        "description": "رصيد للتجربة"}, post=True)


def data(db, amount="2350", type_code="EXT-001", source="treasury", d=D, **extra):
    out = {"expense_date": d, "expense_type_id": etype(db, type_code), "source_kind": source,
           "treasury_id": treasury(db) if source == "treasury" else None,
           "bank_account_id": bank(db) if source == "bank" else None, "amount": amount,
           "description": "فاتورة كهرباء المقر", "alloc_mode": "none"}
    out.update(extra)
    return out


def multi(env, amount, parts, method="manual", **extra):
    """مصروف موزّع: parts = [(رقم الأمر في env['p'], المبلغ)]."""
    return data(env["db"], amount, alloc_mode="multi", split_method=method,
                allocations=[{"project_id": env["p"][i], "amount": a} for i, a in parts], **extra)


def row(db, eid):
    return db.fetch_one("SELECT * FROM exp.expenses WHERE id = %s", [eid])


def entry_lines(db, eid):
    return db.fetch_all(
        "SELECT a.code, l.debit, l.credit, l.project_id, l.cost_center_id, l.currency_code, l.amount_fc "
        "FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
        "JOIN acc.accounts a ON a.id = l.account_id WHERE e.source_type = 'expense' AND e.source_id = %s "
        "ORDER BY l.line_no", [eid])


def clerk(db, *actions):
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {f"{PERM}.{a}" for a in actions})


# ---- القاعدة ------------------------------------------------------------------
def test_split_amount():
    assert split_amount(D_("1000"), 3) == [D_("333.33"), D_("333.33"), D_("333.34")]
    assert split_amount(D_("0.05"), 3) == [D_("0.01"), D_("0.01"), D_("0.03")]
    parts = split_amount(D_("1000"), 3, [D_("480000"), D_("260000"), D_("760000")])
    assert parts == [D_("320.00"), D_("173.33"), D_("506.67")] and sum(parts) == D_("1000")
    assert split_amount(D_("10"), 0) == []


def test_database_rules(env):
    db, svc = env["db"], env["svc"]
    fund(db)
    eid = svc.save_draft(None, data(db))
    r = row(db, eid)
    assert r["status"] == "draft" and r["expense_no"] is None and r["currency_code"] == "EGP"
    assert r["total_amount"] == D_("2350.00") and r["total_base"] == D_("2350.00") and r["vat_amount"] == 0
    # مرحّل من غير قيد ← القاعدة بترفض آخر الـ transaction
    with pytest.raises(psycopg.errors.RaiseException, match="من غير قيد"):
        db.execute("UPDATE exp.expenses SET status = 'posted' WHERE id = %s", [eid])
    # جديد مرحّل على طول ممنوع
    with pytest.raises(psycopg.errors.RaiseException, match="مسودة الأول"):
        db.execute("INSERT INTO exp.expenses (expense_date, fiscal_year_id, expense_type_id, source_kind, treasury_id, "
                   "currency_code, amount, total_amount, total_base, description, status) "
                   "SELECT expense_date, fiscal_year_id, expense_type_id, source_kind, treasury_id, currency_code, "
                   "amount, total_amount, total_base, description, 'posted' FROM exp.expenses WHERE id = %s", [eid])
    # العملة لازم = عملة الخزنة
    with pytest.raises(psycopg.errors.RaiseException, match="بعملة الخزنة"):
        db.execute("UPDATE exp.expenses SET currency_code = 'USD', fx_rate = 48 WHERE id = %s", [eid])
    # النوع المتفرّع ممنوع (الفرعي بس) · والموقوف ممنوع
    parent = etype(db, "EXT-003")
    child = one(db, "INSERT INTO exp.expense_types (seq, name_ar, parent_id, account_id) "
                    "SELECT 50, 'أدوات مكتبية', id, account_id FROM exp.expense_types WHERE id = %s RETURNING id", parent)
    with pytest.raises(psycopg.errors.RaiseException, match="النوع الفرعي بس"):
        db.execute("UPDATE exp.expenses SET expense_type_id = %s WHERE id = %s", [parent, eid])
    with pytest.raises(BusinessError, match="النوع الفرعي بس"):
        svc.save_draft(None, data(db, type_code="EXT-003"))
    db.execute("UPDATE exp.expenses SET expense_type_id = %s WHERE id = %s", [child, eid])
    db.execute("UPDATE exp.expense_types SET is_active = false WHERE id = %s", [child])
    with pytest.raises(BusinessError, match="موقوف"):
        svc.post(eid)
    db.execute("UPDATE exp.expense_types SET is_active = true WHERE id = %s", [child])
    # النوع اللي عليه مصروف مايتمسحش
    with pytest.raises(psycopg.errors.IntegrityError):
        db.execute("DELETE FROM exp.expense_types WHERE id = %s", [child])
    # التحميل: «عام» مايبقاش عليه أوامر · الزيادة عن المصروف ممنوعة · الملغي ممنوع
    with pytest.raises(psycopg.errors.RaiseException, match="مصروف عام"):
        db.execute("INSERT INTO exp.expense_allocations (expense_id, line_no, project_id, amount) "
                   "VALUES (%s, 1, %s, 100)", [eid, env["p"][0]])
    db.execute("UPDATE acc.projects SET status = 'cancelled' WHERE id = %s", [env["p"][2]])
    with pytest.raises(BusinessError, match="ملغي"):
        svc.save_draft(eid, data(db, alloc_mode="single", project_id=env["p"][2]), row(db, eid)["row_version"])
    db.execute("UPDATE exp.expenses SET alloc_mode = 'single' WHERE id = %s", [eid])
    with pytest.raises(psycopg.errors.RaiseException, match="جاري بس"):
        db.execute("INSERT INTO exp.expense_allocations (expense_id, line_no, project_id, amount) "
                   "VALUES (%s, 1, %s, 2350)", [eid, env["p"][2]])
    db.execute("UPDATE exp.expenses SET alloc_mode = 'none' WHERE id = %s", [eid])
    # المرحّل مايتعدّلش ولا يتمسح ولا تحميله يتغيّر
    no = svc.post(eid)
    assert no == "EXP-2026-00001"
    with pytest.raises(psycopg.errors.RaiseException, match="مايتعدّلش"):
        db.execute("UPDATE exp.expenses SET amount = 5 WHERE id = %s", [eid])
    with pytest.raises(psycopg.errors.RaiseException, match="مايتمسحش"):
        db.execute("DELETE FROM exp.expenses WHERE id = %s", [eid])
    with pytest.raises(psycopg.errors.RaiseException, match="مايتغيّرش"):
        db.execute("INSERT INTO exp.expense_allocations (expense_id, line_no, project_id, amount) "
                   "VALUES (%s, 1, %s, 100)", [eid, env["p"][0]])
    # السنة ماتتقفلش وفيها مصروف مسودة
    svc.save_draft(None, data(db, amount="10"))
    with pytest.raises(psycopg.errors.RaiseException, match="مسودة"):
        raw_close_year(db, '2026')


def test_flow_vat_and_unpost(env):
    db, svc = env["db"], env["svc"]
    fund(db)
    with pytest.raises(BusinessError, match="اختار نوع المصروف"):
        svc.save_draft(None, data(db, expense_type_id=None))
    with pytest.raises(BusinessError, match="اكتب مبلغ"):
        svc.save_draft(None, data(db, amount="0"))
    with pytest.raises(BusinessError, match="البيان مطلوب"):
        svc.save_draft(None, data(db, description="  "))
    # ض.ق.م: 1,000 + 14% — القيد: المصروف + ض.ق.م مدخلات / الخزنة
    preview = svc.preview(data(db, amount="1000", type_code="EXT-005", has_vat=True))
    assert [(p["account_code"], p["debit"], p["credit"]) for p in preview] == [
        ("5207", D_("1000.00"), D_("0.00")), ("110601", D_("140.00"), D_("0.00")),
        ("110101", D_("0.00"), D_("1140.00"))]
    eid = svc.save_draft(None, data(db, amount="1000", type_code="EXT-005", has_vat=True, payee=" شركة  الاتصالات ",
                                    receipt_no="TE-88214"), post=True)
    e = svc.get_expense(eid)
    assert e["expense_no"] == "EXP-2026-00001" and e["status"] == "posted" and e["has_vat"]
    assert e["vat_amount"] == D_("140.00") and e["total_amount"] == D_("1140.00") and e["payee"] == "شركة الاتصالات"
    assert [(ln["code"], ln["debit"], ln["credit"]) for ln in entry_lines(db, eid)] == [
        ("5207", D_("1000.00"), D_("0.00")), ("110601", D_("140.00"), D_("0.00")),
        ("110101", D_("0.00"), D_("1140.00"))]
    assert svc.entry_for(eid)["source_no"] == "EXP-2026-00001"
    # الكروت: رصيد الخزنة (جوّاه المصروف) · مصروفات النوع في الشهر
    info = svc.side_info(svc.record_data(e), posted=True, expense_id=eid)
    assert info["source"] == D_("48860.00") and info["month"] == D_("1000.00") and not info["short"]
    info = svc.side_info(data(db, amount="500", type_code="EXT-005"))
    assert info["source_after"] == D_("48360.00") and info["month_after"] == D_("1500.00")
    # تحذير المتكرر (نفس النوع والمبلغ والتاريخ)
    assert any("متكرر" in w for w in svc.warnings(data(db, amount="1000", type_code="EXT-005")))
    assert svc.warnings(data(db, amount="1000", type_code="EXT-005"), expense_id=eid) == []
    # القائمة والعدّ والبحث
    assert svc.count_expenses(None, None) == {"total": 1, "drafts": 0, "posted": 1, "posted_amount": D_("1140.00")}
    assert [r["expense_no"] for r in svc.list_expenses(None, None, keyword="exp-2026-00001")] == ["EXP-2026-00001"]
    assert len(svc.list_expenses(None, None, keyword="الاتصالات")) == 1
    assert svc.list_expenses(None, None, status="draft") == []
    assert "شركة الاتصالات" in svc.choices()["payees"]
    # إلغاء الترحيل: القيد بيتمسح والرقم بيفضل · المسودة اللي خدت رقم ماتتمسحش
    svc.unpost(eid)
    e = svc.get_expense(eid)
    assert e["status"] == "draft" and e["expense_no"] == "EXP-2026-00001" and entry_lines(db, eid) == []
    with pytest.raises(BusinessError, match="رقم رسمي"):
        svc.delete_expense(eid)
    svc.save_draft(eid, data(db, amount="900", type_code="EXT-005"), e["row_version"])
    assert svc.post(eid) == "EXP-2026-00001" and row(db, eid)["vat_amount"] == 0
    # الترقيم بيكمّل · والمسودة من غير رقم بتتمسح
    assert svc.get_expense(svc.save_draft(None, data(db, amount="5"), post=True))["expense_no"] == "EXP-2026-00002"
    draft = svc.save_draft(None, data(db, amount="7"))
    svc.delete_expense(draft)
    assert row(db, draft) is None
    assert TrialBalanceService(db).trial_balance(dt.date(2026, 1, 1), dt.date(2026, 12, 31))["balanced"]


def test_allocations(env):
    db, svc, p = env["db"], env["svc"], env["p"]
    fund(db)
    # أمر توريد واحد: المصروف كله عليه + مركز تكلفته
    with pytest.raises(BusinessError, match="اختار أمر التوريد"):
        svc.save_draft(None, data(db, alloc_mode="single"))
    eid = svc.save_draft(None, data(db, amount="3600", type_code="EXT-004", alloc_mode="single", project_id=p[0]),
                         post=True)
    lines = entry_lines(db, eid)
    assert [(ln["code"], ln["debit"], ln["project_id"], ln["cost_center_id"]) for ln in lines[:1]] == [
        ("5301", D_("3600.00"), p[0], env["center"])]
    assert lines[1]["code"] == "110101" and lines[1]["project_id"] is None
    # 5301 «نقل ومشال» لازم عليه مركز تكلفة ← المصروف العام مايترحّلش
    with pytest.raises(BusinessError, match="مركز تكلفة"):
        svc.save_draft(None, data(db, amount="100", type_code="EXT-004"), post=True)
    # التوزيع: بالتساوي · بالنسبة · والمجموع = المصروف بالظبط
    assert svc.split("1000", p) == [D_("333.33"), D_("333.33"), D_("333.34")]
    assert svc.split("1000", p, "ratio") == [D_("320.00"), D_("173.33"), D_("506.67")]
    db.execute("UPDATE acc.projects SET amount = 0 WHERE id = %s", [p[1]])
    with pytest.raises(BusinessError, match="قيمته صفر"):
        svc.split("1000", p, "ratio")
    # المسودة بتتحفظ ناقصة · الترحيل لأ
    mid = svc.save_draft(None, multi(env, "1000", [(0, "333.33"), (1, "333.33")], "equal", type_code="EXT-008"))
    assert [a["amount"] for a in svc.get_expense(mid)["allocations"]] == [D_("333.33"), D_("333.33")]
    with pytest.raises(BusinessError, match="فاضل 333.34"):
        svc.post(mid)
    with pytest.raises(BusinessError, match="زايد"):
        svc.save_draft(None, multi(env, "1000", [(0, "600"), (1, "500")]))
    with pytest.raises(BusinessError, match="متكرر"):
        svc.save_draft(None, multi(env, "1000", [(0, "500"), (0, "500")]))
    with pytest.raises(BusinessError, match="أمرين توريد على الأقل"):
        svc.save_draft(None, multi(env, "1000", [(0, "1000")]), post=True)
    # المعاينة: الباقي اللي مااتوزّعش بيظهر سطر من غير أمر
    preview = svc.preview(multi(env, "1000", [(0, "400"), (1, "350")], type_code="EXT-008"))
    assert [(x["project_code"], x["debit"]) for x in preview[:3]] == [
        ("Itec-901", D_("400.00")), ("Itec-902", D_("350.00")), (None, D_("250.00"))]
    e = svc.get_expense(mid)
    svc.save_draft(mid, multi(env, "1000", [(0, "333.33"), (1, "333.33"), (2, "333.34")], "equal", type_code="EXT-008"),
                   e["row_version"], post=True)
    lines = entry_lines(db, mid)
    assert [(ln["code"], ln["debit"], ln["project_id"]) for ln in lines[:3]] == [
        ("5304", D_("333.33"), p[0]), ("5304", D_("333.33"), p[1]), ("5304", D_("333.34"), p[2])]
    assert lines[3]["credit"] == D_("1000.00") and all(ln["cost_center_id"] == env["center"] for ln in lines[:3])
    assert svc.get_expense(mid)["split_method"] == "equal"
    # تغيير الطريقة: من موزّع لعام ← السطور بتتمسح
    svc.unpost(mid)
    svc.save_draft(mid, data(db, amount="1000", type_code="EXT-008"), svc.get_expense(mid)["row_version"])
    assert svc.get_expense(mid)["allocations"] == [] and row(db, mid)["split_method"] is None
    # أمر التوريد المقفول مايتحمّلش عليه (زي باقي المستندات)
    db.execute("UPDATE acc.projects SET status = 'closed' WHERE id = %s", [p[0]])
    with pytest.raises(BusinessError, match="مقفول"):
        svc.save_draft(None, data(db, amount="50", alloc_mode="single", project_id=p[0]))
    assert TrialBalanceService(db).trial_balance(dt.date(2026, 1, 1), dt.date(2026, 12, 31))["balanced"]


def test_funds_and_negative_permission(env):
    """المصروف أكبر من الرصيد ← ممنوع إلا بصلاحية «من غير رصيد» · البنك بحد الجاري المدين."""
    db, svc = env["db"], env["svc"]
    fund(db, "1000")
    assert svc.funds_state(data(db, amount="1000")) is None
    state = svc.funds_state(data(db, amount="1500"))
    assert state["blocked"] is False and "1,000.00" in state["message"] and "-500.00" in state["message"]
    clerk(db, "view", "create", "edit", "save", "post", "unpost")
    assert svc.funds_state(data(db, amount="1500"))["blocked"] is True
    with pytest.raises(BusinessError, match="من غير رصيد"):
        svc.save_draft(None, data(db, amount="1500"), post=True)
    assert one(db, "SELECT count(*) FROM exp.expenses") == 0                   # الحفظ والترحيل رجعوا مع بعض
    eid = svc.save_draft(None, data(db, amount="1500"))                        # المسودة عادي
    with pytest.raises(BusinessError, match="من غير رصيد"):
        svc.post(eid)
    assert svc.save_draft(None, data(db, amount="1000"), post=True)            # في حدود الرصيد
    with pytest.raises(BusinessError, match="من غير رصيد"):
        svc.save_draft(None, data(db, amount="0.01"), post=True)
    clerk(db, *ALL)
    assert svc.post(eid) == "EXP-2026-00002"
    assert svc.side_info(data(db, amount="1"))["source"] == D_("-1500.00")
    # البنك: حد التسهيلات بيدخل في المتاح
    clerk(db, "view", "create", "edit", "save", "post")
    db.execute("UPDATE cash.bank_accounts SET account_type = 'overdraft', overdraft_limit = 10000 WHERE code = 'BNK-001-01'")
    assert svc.funds_state(data(db, amount="9000", source="bank")) is None
    assert "حد الجاري المدين" in svc.funds_state(data(db, amount="12000", source="bank"))["message"]
    assert svc.save_draft(None, data(db, amount="9000", source="bank"), post=True)
    with pytest.raises(BusinessError, match="من غير رصيد"):
        svc.save_draft(None, data(db, amount="1500", source="bank"), post=True)


def test_foreign_currency(env):
    """العملة = عملة الخزنة: مصروف بالدولار بسعره — القيد بالجنيه ومعاه المبلغ بالعملة."""
    db, svc, p = env["db"], env["svc"], env["p"]
    db.execute("UPDATE core.currencies SET is_active = true WHERE code = 'USD'")
    db.execute("INSERT INTO core.exchange_rates (currency_id, rate_date, rate) "
               "SELECT id, '2026-01-01', 48.5 FROM core.currencies WHERE code = 'USD'")
    db.execute("UPDATE cash.treasuries SET currency_code = 'USD' WHERE code = 'TRS-002'")
    usd = treasury(db, "TRS-002")
    assert svc.rate_for("USD", D) == D_("48.5") and svc.rate_for("EGP", D) == D_("1")
    d = multi(env, "100", [(0, "33.33"), (1, "33.33"), (2, "33.34")], "equal", treasury_id=usd, has_vat=True)
    eid = svc.save_draft(None, d, post=True)                                   # الأدمن: من غير رصيد مسموح
    r = row(db, eid)
    assert r["currency_code"] == "USD" and r["fx_rate"] == D_("48.5") and r["total_amount"] == D_("114.00")
    assert r["total_base"] == D_("5529.00")
    lines = entry_lines(db, eid)
    assert [(ln["code"], ln["debit"], ln["credit"], ln["amount_fc"]) for ln in lines] == [
        ("5203", D_("1616.51"), D_("0.00"), D_("33.33")), ("5203", D_("1616.51"), D_("0.00"), D_("33.33")),
        ("5203", D_("1616.98"), D_("0.00"), D_("33.34")), ("110601", D_("679.00"), D_("0.00"), D_("14.00")),
        ("110102", D_("0.00"), D_("5529.00"), D_("114.00"))]
    assert {ln["currency_code"] for ln in lines} == {"USD"} and lines[0]["project_id"] == p[0]
    # السعر بيتعدّل · والرصيد بيتفحص بالدولار
    eid2 = svc.save_draft(None, data(db, amount="10", treasury_id=usd, fx_rate="50"), post=True)
    assert row(db, eid2)["total_base"] == D_("500.00")
    info = svc.side_info(data(db, amount="10", treasury_id=usd, fx_rate="50"))
    assert info["foreign"] and info["source_fc"] == D_("-124.00") and info["source_fc_after"] == D_("-134.00")
    assert info["total_base"] == D_("500.00") and info["short"]
    with pytest.raises(BusinessError, match="سعر صرف"):
        svc.save_draft(None, data(db, amount="10", treasury_id=usd, fx_rate="0"))
    assert TrialBalanceService(db).trial_balance(dt.date(2026, 1, 1), dt.date(2026, 12, 31))["balanced"]


def test_permissions(env):
    db, svc = env["db"], env["svc"]
    fund(db)
    clerk(db, "view", "create", "edit", "save")
    eid = svc.save_draft(None, data(db))
    for call in (lambda: svc.post(eid), lambda: svc.save_draft(eid, data(db), post=True), lambda: svc.unpost(eid),
                 lambda: svc.delete_expense(eid)):
        with pytest.raises(PermissionDenied):
            call()
    clerk(db, "view", "post", "unpost")
    svc.post(eid)
    svc.unpost(eid)
    with pytest.raises(PermissionDenied):
        svc.save_draft(None, data(db))
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE %s AND is_active", [f"{PERM}.%"])}
    assert codes == {f"{PERM}.{a}" for a in ALL}


def test_two_devices(env):
    """جهازين: تعديل نفس المسودة ← التاني بيترفض · ترحيل مرة واحدة بس · جهازين بيصرفوا من نفس الخزنة ← التاني
    بيستنى قفل الخزنة ويشوف الرصيد الجديد ويترفض (مالوش «من غير رصيد»)."""
    db = env["db"]
    fund(db, "1000")
    s1, s2 = ExpenseService(db), ExpenseService(Database(db.settings))
    try:
        eid = s1.save_draft(None, data(db, amount="100"))
        seen1, seen2 = s1.get_expense(eid), s2.get_expense(eid)
        s2.save_draft(eid, data(db, amount="110"), seen2["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.save_draft(eid, data(db, amount="120"), seen1["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.post(eid, seen1["row_version"])
        fresh = s1.get_expense(eid)
        s2.post(eid, fresh["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.post(eid, fresh["row_version"])
        assert one(db, "SELECT count(*) FROM acc.journal_entries WHERE source_type = 'expense'") == 1
        # الخزنة فيها 890: جهاز بيرحّل 600 (ماسك القفل) والتاني 500 في نفس اللحظة
        clerk(db, "view", "create", "edit", "save", "post")
        a, b = s1.save_draft(None, data(db, amount="600")), s2.save_draft(None, data(db, amount="500"))
        results: dict[str, object] = {}

        def worker():
            try:
                results["no"] = s2.post(b)
            except Exception as exc:  # noqa: BLE001
                results["error"] = exc

        thread = threading.Thread(target=worker)
        with db.atomic() as tx:
            before = s1._lock(tx, a, None, draft_only=True)
            s1._post(tx, a, before)                                # الجهاز الأول جوه الـ transaction
            thread.start()
            thread.join(0.7)
            assert thread.is_alive()                               # التاني مستني قفل الخزنة
        thread.join(10)
        assert isinstance(results.get("error"), BusinessError) and "من غير رصيد" in str(results["error"])
        assert "290.00" in str(results["error"])                   # شاف الرصيد بعد مصروف الجهاز الأول
        assert s1.get_expense(a)["status"] == "posted" and s1.get_expense(b)["status"] == "draft"
        # حفظ + ترحيل من جهازين في نفس اللحظة على نفس الخزنة ← من غير deadlock، كل واحد برقمه
        clerk(db, *ALL)
        done: dict[str, object] = {}

        def saver(name, service, amount):
            try:
                done[name] = service.get_expense(service.save_draft(None, data(db, amount=amount), post=True))
            except Exception as exc:  # noqa: BLE001
                done[name] = exc

        threads = [threading.Thread(target=saver, args=(n, s, amt)) for n, s, amt in (("x", s1, "10"), ("y", s2, "20"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        assert all(isinstance(v, dict) for v in done.values()), done
        assert {v["expense_no"] for v in done.values()} == {"EXP-2026-00003", "EXP-2026-00004"}
    finally:
        s2.db.close()

# ---- الشاشة ------------------------------------------------------------------
def make_screen(db):
    from app.ui.screens.expenses_screen import ExpensesScreen

    return ExpensesScreen(ExpenseService(db))


def pick(edit, text):
    edit.setText(text)
    edit.editingFinished.emit()


def plain(text):
    return text.replace("⁦", "").replace("⁩", "")


def test_screen(env):
    db, shown, asked, p = env["db"], env["shown"], env["asked"], env["p"]
    fund(db, "5000")
    one(db, "INSERT INTO exp.expense_types (seq, name_ar, parent_id, account_id) "
            "SELECT 50, 'أدوات مكتبية', id, account_id FROM exp.expense_types WHERE code = 'EXT-003' RETURNING id")
    screen = make_screen(db)
    try:
        assert screen.windowTitle().endswith("المصروفات") and screen.save_button.text() == "حفظ مسودة"
        codes = [r[1] for r in screen._type_rows()]
        assert "EXT-003" not in codes and "EXT-050" in codes and "EXT-001" in codes       # الفرعي بس
        assert "14" in screen.vat_check.text()
        screen.new_record()
        assert screen.mode == "new" and screen.source_edit.currentData() == treasury(db)
        assert not screen.rate_edit.isEnabled() and not screen.project_edit.isEnabled()
        screen.date_edit.setDate(screen.date_edit.date().fromString("2026-03-10", "yyyy-MM-dd"))
        pick(screen.type_edit, "كهرباء")
        assert screen.type_edit.currentData() == etype(db) and "5203" in screen.type_note.text()
        screen.amount_edit.setText("1,000")
        screen.vat_check.setChecked(True)
        screen.description.setText("فاتورة كهرباء المقر")
        screen.payee_edit.setText("شركة الكهرباء")
        screen._refresh_side()
        assert "1,140.00" in screen.kpi_values["amount"].text() and "ض.ق.م 140.00" in screen.kpi_values["amount"].text()
        assert plain(screen.kpi_values["source"].text()) == "5,000.00 مدين  ←  3,860.00 مدين"
        assert plain(screen.kpi_values["month"].text()) == "0.00  ←  1,000.00"
        assert screen.entry_table.rowCount() == 3 and "متوازن" in screen.entry_label.text()
        assert screen.entry_table.item(0, 0).text().startswith("5203")
        assert screen.entry_table.item(2, 0).text().startswith("110101")
        assert "مصروف عام" in screen.alloc_summary.text() and screen.funds_label.isHidden()
        screen.save()
        assert shown[-1] == "saved" and screen.current_record["status"] == "draft"
        assert screen.post_button.isEnabled() and screen.delete_button.isEnabled()
        screen.post_expense()
        assert screen.current_record["expense_no"] == "EXP-2026-00001" and "EXP-2026-00001" in shown[-1]
        assert not screen.edit_button.isEnabled() and screen.unpost_button.isEnabled()
        screen._refresh_side()
        assert screen.entry_box.title() == "القيد المرحّل" and screen.entry_table.rowCount() == 3
        assert screen.currency_edit.text().startswith("EGP")       # عملة الخزنة جنبها على طول
        assert screen.vat_check.isChecked() and screen.payee_edit.text() == "شركة الكهرباء"
        # إلغاء الترحيل ← تعديل ← أمر توريد واحد ← ترحيل (وانت بتعدّل = حفظ + ترحيل)
        screen.unpost_expense()
        assert screen.current_record["status"] == "draft" and not screen.delete_button.isEnabled()
        screen.edit_record()
        screen.vat_check.setChecked(False)
        screen.mode_combo.setCurrentIndex(1)
        assert screen.project_edit.isEnabled() and "اختار أمر التوريد" in screen.alloc_summary.text()
        pick(screen.project_edit, "Itec-901")
        assert screen.project_edit.currentData() == p[0] and screen.alloc_table.rowCount() == 1
        screen._refresh_side()
        assert screen.entry_table.item(0, 1).text() == "Itec-901"
        screen.post_expense()
        assert screen.mode == "view" and screen.current_record["alloc_mode"] == "single"
        assert [a["project_id"] for a in screen.current_record["allocations"]] == [p[0]]
        assert screen.project_edit.currentData() == p[0]

        # مصروف جديد موزّع على 3 أوامر: بالتساوي ← بالنسبة ← يدوي
        screen.new_record()
        screen.date_edit.setDate(screen.date_edit.date().fromString("2026-03-12", "yyyy-MM-dd"))
        pick(screen.type_edit, "سولار")
        screen.amount_edit.setText("1000")
        screen.description.setText("سولار عربية التوريد — 3 مواقع")
        screen.mode_combo.setCurrentIndex(2)
        assert screen.alloc_add_button.isEnabled() and not screen.project_edit.isEnabled()
        screen._allocs = [screen._alloc_row(screen._project(i), Decimal("0")) for i in p]
        screen.apply_split("equal")
        assert [a["amount"] for a in screen._allocs] == [D_("333.33"), D_("333.33"), D_("333.34")]
        assert "✔ الباقي 0.00" in plain(screen.alloc_summary.text()) and screen.alloc_table.rowCount() == 3
        screen.apply_split("ratio")
        assert [a["amount"] for a in screen._allocs] == [D_("320.00"), D_("173.33"), D_("506.67")]
        screen.amount_edit.setText("2000")                          # المبلغ اتغيّر ← التوزيع بيتحسب من جديد
        screen._refresh_side()
        assert [a["amount"] for a in screen._allocs] == [D_("640.00"), D_("346.67"), D_("1013.33")]
        screen.alloc_table.item(0, 5).setText("600")                # تعديل بالإيد ← يدوي
        assert screen._split == "manual" and "فاضل 40.00" in plain(screen.alloc_summary.text())
        screen._refresh_side()
        assert screen.entry_table.rowCount() == 5                   # 3 أوامر + الباقي من غير أمر + الخزنة
        screen.post_expense()                                       # ناقص ← مايترحّلش
        assert "فاضل 40.00" in shown[-1] and screen.mode == "new"
        screen._on_alloc_click(2, 6)                                # ✕ آخر أمر
        assert len(screen._allocs) == 2
        screen.apply_split("equal")
        screen.post_expense()
        rec = screen.current_record
        assert rec["expense_no"] == "EXP-2026-00002" and rec["split_method"] == "equal"
        assert [a["amount"] for a in rec["allocations"]] == [D_("1000.00"), D_("1000.00")]
        assert screen.alloc_table.rowCount() == 2 and "(2)" in screen.tabs.tabText(0)

        # الرصيد مش مكفي: الأدمن بيتسأل ويكمّل · من غير الصلاحية ممنوع
        screen.new_record()
        pick(screen.type_edit, "إيجارات")
        screen.amount_edit.setText("9000")
        screen.description.setText("إيجار المقر")
        screen._refresh_side()
        assert not screen.funds_label.isHidden() and "هتتسأل" in screen.funds_label.text()
        asked.clear()
        screen.post_expense()
        assert any("الرصيد" in a and "تكمّل الترحيل" in a for a in asked)
        assert screen.current_record["expense_no"] == "EXP-2026-00003"
        screen.close()
        clerk(db, "view", "create", "edit", "save", "post")
        screen = make_screen(db)
        screen.new_record()
        pick(screen.type_edit, "مياه")
        screen.amount_edit.setText("50")
        screen.description.setText("فاتورة مياه")
        screen._refresh_side()
        assert "ممنوع" in screen.funds_label.text()
        screen.post_expense()
        assert "مالكش صلاحية «من غير رصيد»" in shown[-1] and screen.mode == "new"
    finally:
        screen.close()


def test_screen_search_and_currency(env):
    """تعديلات المستخدم 2026-12-01: مفيش قايمة جنب الفورم · «🔍 بحث» = نافذة بكل المصروفات و«اختيار» ·
    والعملة جنب الخزنة / البنك على طول."""
    from app.ui.screens.expenses_screen import ExpenseSearchDialog

    db, svc = env["db"], env["svc"]
    db.execute("UPDATE core.currencies SET is_active = true WHERE code = 'USD'")
    db.execute("INSERT INTO core.exchange_rates (currency_id, rate_date, rate) "
               "SELECT id, '2025-01-01', 48.5 FROM core.currencies WHERE code = 'USD'")
    db.execute("UPDATE cash.treasuries SET currency_code = 'USD' WHERE code = 'TRS-002'")
    old = svc.save_draft(None, data(db, amount="70", d=dt.date(2025, 3, 1), description="مصروف السنة اللي فاتت"))
    new = svc.save_draft(None, data(db, amount="90", description="مصروف جديد"))
    screen = make_screen(db)
    try:
        assert screen.table.parentWidget().isHidden() and screen.find_button.text() == "🔍 بحث"
        assert screen.current_id == new                                   # بتفتح على آخر مصروف
        # النافذة: كل المصروفات (حتى السنة اللي فاتت) و«اختيار» مقفول لحد ما تدوس على صف
        dialog = ExpenseSearchDialog(svc, screen.format_cell, screen)
        assert dialog.all_dates.isChecked() and dialog.table.rowCount() == 2
        assert not dialog.choose_button.isEnabled()
        dialog.keyword.setText("السنة اللي فاتت")
        assert dialog.table.rowCount() == 1
        dialog.table.select_index(0)
        assert dialog.choose_button.isEnabled()
        dialog._choose()
        assert dialog.selected_id == old
        dialog.all_dates.setChecked(False)                                # فترة السنة دي بس
        dialog.keyword.clear()
        assert dialog.table.rowCount() == 1 and dialog.table.rows[0]["id"] == new
        dialog.close()
        screen.load(old)                                                  # «اختيار» بينزّله في الشاشة
        assert screen.description.text() == "مصروف السنة اللي فاتت" and screen.delete_button.isEnabled()
        screen.delete()                                                   # وتقدر تحذفه
        assert screen.current_id is None and svc.get_expense(old) is None
        # العملة جنب الخزنة على طول
        screen.new_record()
        assert screen.currency_edit.text() == "EGP — جنيه مصري" and screen.rate_edit.isHidden()
        assert not screen.find_button.isEnabled()                         # البحث مقفول وانت بتعدّل
        screen.source_edit.set_value(treasury(db, "TRS-002"))
        assert screen.currency_edit.text().startswith("USD") and not screen.rate_edit.isHidden()
        screen.source_kind.setCurrentIndex(1)                             # بنك ← عملته
        assert screen.currency_edit.text().startswith("EGP")
        screen.cancel()
        assert screen.find_button.isEnabled()
    finally:
        screen.close()


def test_menu_and_registry():
    from app.services import permission_registry as reg
    from app.ui.screen_registry import SCREEN_FACTORIES

    t = reg.find_target("acc", "expenses")
    assert t.name_ar == "المصروفات" and t.actions == ALL
    assert "expenses" in SCREEN_FACTORIES


def test_sec01_confirm_after_disable(env, remote_reader, monkeypatch):
    from app.services.errors import PermissionDenied

    payload = data(env["db"])
    revoke = remote_reader("acc.expenses.view", "acc.expenses.create", "acc.expenses.post")
    screen = make_screen(env["db"])
    try:
        assert screen.service.funds_state(payload)
        revoke()
        env["shown"].clear()
        monkeypatch.setattr(screen.service, "_funds", lambda *a: pytest.fail("new balance"))
        assert not screen._confirm_post(payload)
        assert not any("2,350" in message for message in env["shown"])
        for read in (screen.service.funds_state, screen.service.warnings):
            with pytest.raises(PermissionDenied):
                read(payload)
    finally:
        screen.deleteLater()


def test_bug01_direct_post_rejected_date_no_writes(env):
    from PySide6.QtCore import QDate
    from PySide6.QtTest import QTest

    db = env["db"]
    fund(db, "5000")
    screen = make_screen(db)

    def counts():
        return db.fetch_one("SELECT (SELECT count(*) FROM exp.expenses) AS docs, "
                            "(SELECT count(*) FROM acc.journal_entries) AS entries, "
                            "(SELECT count(*) FROM acc.journal_lines) AS lines, "
                            "(SELECT count(*) FROM inv.stock_movements) AS stock")

    try:
        screen.new_record()
        edit = screen.date_edit
        edit.setDate(QDate(2026, 3, 10))
        pick(screen.type_edit, "كهرباء")
        screen.amount_edit.setText("1000")
        screen.description.setText("كهرباء")
        screen._refresh_side()
        assert screen.post_button.isEnabled()
        before = counts()
        edit.setCurrentSection(edit.Section.DaySection)
        QTest.keyClicks(edit, "31/02/2026")
        assert edit.date_error
        env["asked"].clear()
        screen.save()
        screen.post_expense()
        assert not env["asked"] and screen.mode == "new" and counts() == before
        assert "31/02/2026" in env["shown"][-1]
        edit.setCurrentSection(edit.Section.DaySection)
        QTest.keyClicks(edit, "11/03/2026")
        screen.post_expense()
        assert screen.current_record["status"] == "posted"
        assert screen.current_record["expense_date"] == QDate(2026, 3, 11).toPython()
        assert counts()["entries"] == before["entries"] + 1
    finally:
        screen.deleteLater()


def test_bug01_search_modal_only_checks_active_date_filters(env):
    from PySide6.QtTest import QTest
    from app.ui.screens.expenses_screen import ExpenseSearchDialog

    db, svc = env["db"], env["svc"]
    doc = svc.save_draft(None, data(db, amount="90", d=dt.date(2026, 3, 10)))
    screen = make_screen(db)
    dialog = ExpenseSearchDialog(svc, screen.format_cell, screen)
    try:
        dialog.all_dates.setChecked(False)
        dialog.date_from.setDate(dialog.date_from.date().fromString("2026-01-01", "yyyy-MM-dd"))
        edit = dialog.date_to
        edit.setDate(edit.date().fromString("2026-04-11", "yyyy-MM-dd"))
        dialog.table.select_index(0)
        edit.setCurrentSection(edit.Section.DaySection)
        QTest.keyClicks(edit, "31/04/2026")
        dialog._choose()
        assert edit.date_error and not dialog.result() and not dialog.selected_id
        dialog._go(1)
        assert not dialog.table.rows
        dialog.all_dates.setChecked(True)
        assert not edit.isEnabled() and dialog.table.rows
        dialog.table.select_index(0)
        dialog._choose()
        assert dialog.result() and dialog.selected_id == doc
    finally:
        screen.close()
