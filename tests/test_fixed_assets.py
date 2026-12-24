"""اختبارات «سجل الأصول الثابتة» (المرحلة 10ب — سكريبت 0060): الحسابات والفئات · الحماية في القاعدة · الترقيم."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import psycopg
import pytest

from app.database import migrator

D_ = Decimal


@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2026', '2026-01-01', '2026-12-31')")
    return temp_db


def _acc(db, code):
    return db.fetch_one("SELECT id, code, name_ar, is_leaf, role_code FROM acc.accounts WHERE code = %s", [code])


def test_accounts_and_categories_seeded(db):
    assert _acc(db, "1203")["is_leaf"] and _acc(db, "1204")["is_leaf"] and _acc(db, "5211")["is_leaf"] and _acc(db, "5211")["name_ar"] == "إهلاك الأصول الثابتة"
    assert not _acc(db, "1209")["is_leaf"]                       # اتفرّع
    general = _acc(db, "120901")
    assert general["is_leaf"] and general["role_code"] == "depr"  # «— عام» خد الدور
    cats = db.fetch_all("SELECT c.code, c.name_ar, a.code AS asset, d.code AS accum, e.code AS exp, c.default_life_years "
                        "FROM acc.asset_categories c JOIN acc.accounts a ON a.id = c.asset_account_id "
                        "JOIN acc.accounts d ON d.id = c.accum_account_id JOIN acc.accounts e ON e.id = c.expense_account_id "
                        "ORDER BY c.seq")
    assert [(c["code"], c["asset"], c["accum"], c["exp"]) for c in cats] == [
        ("FAC-01", "1201", "120902", "5211"), ("FAC-02", "1202", "120903", "5211"),
        ("FAC-03", "1203", "120904", "5211"), ("FAC-04", "1204", "120905", "5211")]
    d = db.fetch_one("SELECT a.code FROM acc.default_accounts k JOIN acc.accounts a ON a.id = k.account_id "
                     "WHERE k.key = 'depr_exp'")
    assert d["code"] == "5211"


def _insert(db, **kw):
    cat = db.fetch_one("SELECT id FROM acc.asset_categories WHERE seq = 1")["id"]
    row = dict(seq=1, name_ar="لابتوب", category_id=cat, acquisition_kind="opening", purchase_date=dt.date(2025, 1, 10),
               depreciation_start=dt.date(2025, 1, 10), cost=D_("42000"), salvage_value=D_("2000"), life_years=D_("3"),
               opening_accum=D_("13333.33"), total_amount=D_("42000"))
    row.update(kw)
    cols = ", ".join(row)
    return db.fetch_one(f"INSERT INTO acc.fixed_assets ({cols}) VALUES ({', '.join(['%s'] * len(row))}) "
                        "RETURNING id, code, entry_date, fiscal_year_id", list(row.values()))


def test_opening_asset_insert_and_rules(db):
    r = _insert(db)
    assert r["code"] == "AST-001" and r["entry_date"] == dt.date(2026, 1, 1)
    with pytest.raises(psycopg.errors.RaiseException, match="لازم يكون اتشرى قبل"):
        _insert(db, seq=2, purchase_date=dt.date(2026, 2, 1), depreciation_start=dt.date(2026, 2, 1))
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert(db, seq=3, salvage_value=D_("42000"))           # الخردة = التكلفة
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert(db, seq=4, method="declining")                   # المتناقص من غير نسبة
    # مسودة من غير رقم ← تتمسح · مرحّلة «متسجّلة في الأرصدة الافتتاحية» من غير قيد ← ماتتمسحش
    db.execute("UPDATE acc.fixed_assets SET opening_registered = true, status = 'posted' WHERE id = %s", [r["id"]])
    row = db.fetch_one("SELECT status, entry_no FROM acc.fixed_assets WHERE id = %s", [r["id"]])
    assert row["status"] == "posted" and row["entry_no"] == "FA-2026-00001"
    db.execute("UPDATE acc.fixed_assets SET location = 'المقر', notes = 'شغال' WHERE id = %s", [r["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="بياناته المالية"):
        db.execute("UPDATE acc.fixed_assets SET cost = 50000, total_amount = 50000 WHERE id = %s", [r["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
        db.execute("DELETE FROM acc.fixed_assets WHERE id = %s", [r["id"]])


def test_posted_without_entry_rejected(db):
    r = _insert(db)
    with pytest.raises(psycopg.errors.RaiseException, match="من غير قيد"):
        db.execute("UPDATE acc.fixed_assets SET status = 'posted' WHERE id = %s", [r["id"]])


# ---- الـ Service ------------------------------------------------------------------------------------
import threading  # noqa: E402

from app.database.db import Database  # noqa: E402
from app.security.session import SESSION  # noqa: E402
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService  # noqa: E402
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied  # noqa: E402
from app.services.fixed_asset_service import (FixedAssetService, default_declining_rate,  # noqa: E402
                                              depreciation_schedule, yearly_schedule)
from app.services.permissions_sync_service import PermissionsSyncService  # noqa: E402
from app.services.voucher_service import VoucherService  # noqa: E402

PERM = "acc.fixed_assets"
ALL = ("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative", "edit_posted")


@pytest.fixture()
def env(temp_db):
    migrator.migrate(temp_db)
    db = temp_db
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2026', '2026-01-01', '2026-12-31')")
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    group = db.fetch_value("SELECT id FROM party.supplier_groups ORDER BY id LIMIT 1")
    sup = db.fetch_value("INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                         "VALUES (1, 'شركة الحاسب', %s, 'EGP') RETURNING id", [group])
    emp = db.fetch_value("INSERT INTO party.employees (seq, name_ar) VALUES (1, 'كريم سامي') RETURNING id")
    yield {"db": db, "svc": FixedAssetService(db), "sup": sup, "emp": emp}
    SESSION.clear()


def cat_id(db, seq=1):
    return db.fetch_value("SELECT id FROM acc.asset_categories WHERE seq = %s", [seq])


def treasury(db):
    return db.fetch_value("SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")


def fund(db, amount):
    customer = db.fetch_value("SELECT id FROM party.customers WHERE code = '0'")
    VoucherService("receipt", db).save_draft(None, {
        "voucher_date": dt.date(2026, 1, 5), "party_id": customer, "source_kind": "treasury",
        "treasury_id": treasury(db), "amount": amount, "description": "رصيد للتجربة"}, post=True)


def data(env, kind="credit", **kw):
    db = env["db"]
    out = {"name_ar": "لابتوب Lenovo", "category_id": cat_id(db), "acquisition_kind": kind,
           "purchase_date": dt.date(2026, 3, 15), "depreciation_start": dt.date(2026, 3, 15), "cost": "38000",
           "salvage_value": "2000", "life_years": "3", "method": "straight", "supplier_id": env["sup"],
           "source_kind": "treasury", "treasury_id": treasury(db), "custodian_employee_id": env["emp"],
           "location": "المقر", "serial_no": "LN-1"}
    if kind == "opening":
        out.update(purchase_date=dt.date(2025, 1, 10), depreciation_start=dt.date(2025, 1, 10), cost="42000")
    out.update(kw)
    return out


def lines(db, asset_id):
    return [(r["code"], r["debit"], r["credit"]) for r in db.fetch_all(
        "SELECT a.code, l.debit, l.credit FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
        "JOIN acc.accounts a ON a.id = l.account_id WHERE e.source_type = 'fixed_asset' AND e.source_id = %s "
        "ORDER BY l.line_no", [asset_id])]


def clerk(db, *actions):
    admin_id = db.fetch_value("SELECT id FROM sec.app_users WHERE username = %s", [DEFAULT_ADMIN_USERNAME])
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {f"{PERM}.{a}" for a in actions})


def test_schedule_straight_and_declining():
    rows = depreciation_schedule(D_("38000"), D_("2000"), D_("3"), "straight", None, dt.date(2026, 12, 25))
    assert len(rows) == 36 and rows[0]["period"] == dt.date(2026, 12, 1)          # الشهر كامل حتى لو يوم 25
    assert rows[0]["amount"] == D_("1000.00") and rows[-1]["book_value"] == D_("2000")
    odd = depreciation_schedule(D_("1000"), D_("0"), D_("0.25"), "straight", None, dt.date(2026, 1, 1))
    assert [r["amount"] for r in odd] == [D_("333.33"), D_("333.33"), D_("333.34")]
    assert default_declining_rate("5") == D_("40.00")
    dec = depreciation_schedule(D_("100000"), D_("10000"), D_("5"), "declining", D_("40"), dt.date(2026, 1, 1))
    years = yearly_schedule(dec)
    assert [y["amount"] for y in years[:2]] == [D_("40000.00"), D_("24000.00")]     # 40% من 100,000 ثم من 60,000
    assert years[-1]["book_value"] == D_("10000") and dec[-1]["book_value"] == D_("10000")
    assert all(r["book_value"] >= D_("10000") for r in dec)
    # القديم: المجمع لحد 12/2025 في صف واحد والباقي على الشهور الفاضلة
    op = depreciation_schedule(D_("42000"), D_("2000"), D_("3"), "straight", None, dt.date(2025, 1, 10),
                               opening_until=dt.date(2025, 12, 1))
    assert op[0]["opening"] and op[0]["months"] == 12 and op[0]["accumulated"] == D_("13333.32")
    assert len(op) == 25 and op[-1]["book_value"] == D_("2000")
    manual = depreciation_schedule(D_("42000"), D_("2000"), D_("3"), "straight", None, dt.date(2025, 1, 10),
                                   opening_until=dt.date(2025, 12, 1), opening_accum=D_("16000"))
    assert manual[1]["amount"] == D_("1000.00") and manual[-1]["book_value"] == D_("2000")


def test_flow_credit_cash_and_entries(env):
    db, svc = env["db"], env["svc"]
    aid = svc.save_draft(None, data(env, has_vat=True))
    a = svc.get_asset(aid)
    assert a["code"] == "AST-001" and a["status"] == "draft" and a["entry_no"] is None
    assert a["vat_amount"] == D_("5320.00") and a["total_amount"] == D_("43320.00")
    assert [(ln["account_code"], ln["debit"], ln["credit"]) for ln in svc.preview(data(env, has_vat=True))] == [
        ("1201", D_("38000.00"), D_("0")), ("110601", D_("5320.00"), D_("0")), ("2101", D_("0"), D_("43320.00"))]
    assert svc.post(aid, a["row_version"]) == "FA-2026-00001"
    assert lines(db, aid) == [("1201", D_("38000.00"), D_("0.00")), ("110601", D_("5320.00"), D_("0.00")),
                              ("2101", D_("0.00"), D_("43320.00"))]
    # نقدي أكبر من رصيد الخزنة ← ممنوع إلا بصلاحية «من غير رصيد»
    fund(db, "10000")
    clerk(db, "view", "create", "edit", "save", "post")
    with pytest.raises(BusinessError, match="من غير رصيد"):
        svc.save_draft(None, data(env, kind="cash", cost="12500", salvage_value="500"), post=True)
    assert svc.count_assets()["total"] == 1                     # الحفظ + الترحيل يا الاتنين يا ولا حاجة
    cid = svc.save_draft(None, data(env, kind="cash", cost="9000", salvage_value="0", serial_no="P-2"), post=True)
    assert lines(db, cid) == [("1201", D_("9000.00"), D_("0.00")), ("110101", D_("0.00"), D_("9000.00"))]
    # إلغاء الترحيل بالصلاحية بس ← مسودة برقمها · مايتمسحش
    with pytest.raises(PermissionDenied):
        svc.unpost(cid)
    clerk(db, *ALL)
    svc.unpost(cid)
    row = svc.get_asset(cid)
    assert row["status"] == "draft" and row["entry_no"] == "FA-2026-00002" and lines(db, cid) == []
    with pytest.raises(BusinessError, match="مايتمسحش"):
        svc.delete_asset(cid)


def test_opening_entry_and_registered(env):
    db, svc = env["db"], env["svc"]
    d = data(env, kind="opening")
    assert svc.suggested_opening_accum(d) == D_("13333.32")
    aid = svc.save_draft(None, d, post=True)
    a = svc.get_asset(aid)
    assert a["entry_date"] == dt.date(2026, 1, 1) and a["opening_accum"] == D_("13333.32")
    assert lines(db, aid) == [("1201", D_("42000.00"), D_("0.00")), ("120902", D_("0.00"), D_("13333.32")),
                              ("34", D_("0.00"), D_("28666.68"))]
    # «متسجّل في الأرصدة الافتتاحية» ← من غير قيد + تنبيه المقارنة برصيد الحساب
    d2 = data(env, kind="opening", opening_registered=True, name_ar="سيرفر", serial_no="S-1", opening_accum="5000")
    assert svc.preview(d2) == []
    warn = svc.warnings(d2)
    assert any("الأرصدة الافتتاحية" in w and "فرق" in w for w in warn)
    rid = svc.save_draft(None, d2, post=True)
    assert svc.get_asset(rid)["status"] == "posted" and lines(db, rid) == []
    with pytest.raises(BusinessError, match="اتشرى قبل"):
        svc.save_draft(None, data(env, kind="opening", purchase_date=dt.date(2026, 2, 1),
                                  depreciation_start=dt.date(2026, 2, 1)))


def test_admin_edit_after_posting(env):
    db, svc = env["db"], env["svc"]
    aid = svc.save_draft(None, data(env), post=True)
    a = svc.get_asset(aid)
    with pytest.raises(BusinessError, match="الغي ترحيله"):
        svc.save_draft(aid, data(env, cost="40000"), a["row_version"])
    clerk(db, "view", "edit", "save")
    with pytest.raises(PermissionDenied):
        svc.save_admin(aid, {**svc.record_data(a), "location": "المخزن"}, a["row_version"])
    clerk(db, *ALL)
    svc.save_admin(aid, {**svc.record_data(a), "location": "المخزن", "depreciation_frozen": True}, a["row_version"])
    b = svc.get_asset(aid)
    assert b["location"] == "المخزن" and b["depreciation_frozen"] and b["cost"] == D_("38000")
    assert svc.warnings(data(env, serial_no="LN-1")) and "LN-1" in svc.warnings(data(env, serial_no="LN-1"))[0]


def test_declining_method_saved(env):
    svc = env["svc"]
    with pytest.raises(BusinessError, match="نسبة القسط المتناقص"):
        svc.save_draft(None, data(env, method="declining"))
    aid = svc.save_draft(None, data(env, method="declining", declining_rate="66.67"))
    a = svc.get_asset(aid)
    assert a["method"] == "declining" and a["declining_rate"] == D_("66.6700")
    info = svc.side_info(svc.record_data(a))
    assert info["monthly"] == D_("2111.22")                         # 38,000 × 66.67% ÷ 12


def test_two_devices(env):
    db = env["db"]
    s1, s2 = FixedAssetService(db), FixedAssetService(Database(db.settings))
    try:
        aid = s1.save_draft(None, data(env))
        seen1, seen2 = s1.get_asset(aid), s2.get_asset(aid)
        s2.save_draft(aid, data(env, name_ar="لابتوب — معدّل"), seen2["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.save_draft(aid, data(env, name_ar="تعديل قديم"), seen1["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.post(aid, seen1["row_version"])
        fresh = s1.get_asset(aid)
        s2.post(aid, fresh["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.post(aid, fresh["row_version"])
        # جهازين بيضيفوا في نفس اللحظة ← كودين مختلفين ورقمين قيد مختلفين
        done: dict[str, object] = {}

        def saver(name, service):
            try:
                done[name] = service.get_asset(service.save_draft(None, data(env, name_ar=name), post=True))
            except Exception as exc:  # noqa: BLE001
                done[name] = exc

        threads = [threading.Thread(target=saver, args=(n, s)) for n, s in (("x", s1), ("y", s2))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        assert all(isinstance(v, dict) for v in done.values()), done
        assert {v["code"] for v in done.values()} == {"AST-002", "AST-003"}
        assert {v["entry_no"] for v in done.values()} == {"FA-2026-00002", "FA-2026-00003"}
    finally:
        s2.db.close()


def test_registry():
    from app.services import permission_registry as reg

    t = reg.find_target("acc", "fixed_assets")
    assert t.name_ar == "سجل الأصول الثابتة" and t.actions == ALL


# ---- الشاشة ------------------------------------------------------------------------------------------
import os  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture()
def ui(env, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from app.ui.common import messages

    app = QApplication.instance() or QApplication([])
    shown: list[str] = []
    monkeypatch.setattr(messages, "ask_save", lambda _p: True)
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, text: True)
    monkeypatch.setattr(messages, "show_saved", lambda _p: shown.append("saved"))
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    env.update(app=app, shown=shown)
    return env


def make_screen(db):
    from app.ui.screens.fixed_assets_screen import FixedAssetsScreen

    return FixedAssetsScreen(FixedAssetService(db))


def test_screen_flow(ui):
    db, shown = ui["db"], ui["shown"]
    screen = make_screen(db)
    assert screen.current_id is None
    screen.new_record()
    assert screen.mode == "new" and screen.code_edit.text().startswith("AST-001")
    screen.name_edit.setText("لابتوب Lenovo")
    screen.category_edit.set_value(cat_id(db))
    assert screen.life_edit.text() == "3"                                  # العمر الافتراضي للفئة
    screen.kind_combo.setCurrentIndex(1)                                    # آجل على مورد
    screen.supplier_edit.set_value(ui["sup"])
    screen.cost_edit.setText("38000")
    screen.salvage_edit.setText("2000")
    screen._refresh_side()
    assert screen.kpi_values["monthly"].text().replace("⁦", "").replace("⁩", "") == "1,000.00"
    assert screen.entry_table.rowCount() == 2 and "متوازن" in screen.entry_label.text()
    assert screen.sched_table.rowCount() >= 3
    screen.save()
    assert shown[-1] == "saved" and screen.current_record["status"] == "draft"
    screen.post_asset()
    rec = screen.current_record
    assert rec["status"] == "posted" and rec["entry_no"] == "FA-2026-00001"
    assert not screen.delete_button.isEnabled() and screen.unpost_button.isEnabled()
    # تعديل أصل مرحّل ← البيانات الإدارية بس
    screen.edit_record()
    assert screen.mode == "edit" and screen._admin_edit
    assert not screen.cost_edit.isEnabled() and screen.location_edit.isEnabled()
    assert screen.save_button.text() == "حفظ البيانات الإدارية"
    screen.location_edit.setText("المخزن الرئيسي")
    screen.save()
    assert screen.current_record["location"] == "المخزن الرئيسي" and screen.current_record["status"] == "posted"
    assert not screen._admin_edit and not screen.cost_edit.isEnabled()
    # أصل قديم: المجمع المقترح بيتحسب لوحده
    screen.new_record()
    screen.name_edit.setText("سيرفر")
    screen.category_edit.set_value(cat_id(db))
    screen.kind_combo.setCurrentIndex(2)
    assert screen.purchase_date.date().year() == 2025
    screen.cost_edit.setText("42000")
    screen.salvage_edit.setText("2000")
    screen._refresh_side()
    assert screen.accum_edit.text() == "13,333.32" and screen.entry_table.rowCount() == 3
    screen.registered_check.setChecked(True)
    screen._refresh_side()
    assert screen.entry_table.rowCount() == 0 and "الأرصدة الافتتاحية" in screen.entry_label.text()
    screen.cancel()
    screen.deleteLater()


def test_supplier_searched_on_demand(ui, monkeypatch):
    """خانة المورد: Enter على الكود · الموقوف بيظهر على أصله القديم بس · مورد جديد من جهاز تاني."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    import app.ui.dialogs.lookup_dialog as lookup

    def enter(text):
        screen.supplier_edit.setText(text)
        QTest.keyClick(screen.supplier_edit, Qt.Key_Return)

    db = ui["db"]
    code = db.fetch_value("SELECT code FROM party.suppliers WHERE id = %s", [ui["sup"]])
    asset = ui["svc"].save_draft(None, data(ui))
    windows = []
    monkeypatch.setattr(lookup.LookupDialog, "exec", lambda self: windows.append([r["id"] for r in self.table.rows]))
    screen = make_screen(db)
    screen.new_record()
    screen.kind_combo.setCurrentIndex(1)                                    # آجل على مورد
    enter(code)
    assert screen.supplier_edit.currentData() == ui["sup"] and not windows
    screen.cancel()
    db.execute("UPDATE party.suppliers SET is_active = false WHERE id = %s", [ui["sup"]])
    screen.load(asset)
    assert screen.supplier_edit.currentData() == ui["sup"] and screen.supplier_edit.text().endswith("(موقوف)")
    screen.supplier_find.click()                                            # عرض بس ← 🔍 مقفول
    assert not windows
    screen.new_record()
    screen.kind_combo.setCurrentIndex(1)
    enter(code)
    assert screen.supplier_edit.currentData() is None and windows and ui["sup"] not in windows[-1]
    fresh = db.fetch_value("INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) SELECT 9, "
                           "'مورد من جهاز تاني', group_id, 'EGP' FROM party.suppliers WHERE seq = 0 RETURNING id")
    enter("جهاز تاني")
    assert screen.supplier_edit.currentData() == fresh
    screen.cancel()
    screen.close()
    screen.deleteLater()


def test_screen_registry():
    from app.ui.screen_registry import SCREEN_FACTORIES

    assert "fixed_assets" in SCREEN_FACTORIES


# ---- نافذة «📂 الفئات» (المرحلة 10ب «د» — سكريبت 0061) ---------------------------------------------------
from app.services.asset_category_service import AssetCategoryService  # noqa: E402


def _cat(db, cid):
    return db.fetch_one("SELECT c.*, a.code AS asset_code, a.name_ar AS asset_name, d.code AS accum_code, "
                        "d.name_ar AS accum_name, e.code AS exp_code FROM acc.asset_categories c "
                        "JOIN acc.accounts a ON a.id = c.asset_account_id JOIN acc.accounts d ON d.id = c.accum_account_id "
                        "JOIN acc.accounts e ON e.id = c.expense_account_id WHERE c.id = %s", [cid])


def cat_data(db, name="معدات مطبخ", **kw):
    out = {"name_ar": name, "default_life_years": "4", "default_method": "straight",
           "expense_account_id": _acc(db, "5211")["id"], "is_active": True,
           "asset_mode": "auto", "asset_parent_id": _acc(db, "12")["id"],
           "accum_mode": "auto", "accum_parent_id": _acc(db, "1209")["id"]}
    out.update(kw)
    return out


def test_categories_db_guard(db):
    one = db.fetch_one("SELECT id, asset_account_id, accum_account_id FROM acc.asset_categories WHERE seq = 1")
    # الحسابات بتتغيّر لو مفيش أصول بس
    db.execute("UPDATE acc.asset_categories SET accum_account_id = %s WHERE id = %s", [_acc(db, "120901")["id"], one["id"]])
    db.execute("UPDATE acc.asset_categories SET accum_account_id = %s WHERE id = %s", [one["accum_account_id"], one["id"]])
    _insert(db)
    with pytest.raises(psycopg.errors.RaiseException, match="ثابتين"):
        db.execute("UPDATE acc.asset_categories SET asset_account_id = %s WHERE id = %s", [_acc(db, "1202")["id"], one["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="وقت الإضافة"):
        db.execute("UPDATE acc.asset_categories SET owns_asset_account = true WHERE id = %s", [one["id"]])
    with pytest.raises(psycopg.errors.UniqueViolation):                 # نفس الاسم بمسافات زيادة
        db.execute("INSERT INTO acc.asset_categories (seq, name_ar, asset_account_id, accum_account_id, "
                   "expense_account_id, default_life_years) VALUES (9, ' سيارات ', %s, %s, %s, 5)",
                   [one["asset_account_id"], one["accum_account_id"], _acc(db, "5211")["id"]])
    # مصروف الإهلاك بيتغيّر عادي حتى لو عليها أصول
    db.execute("UPDATE acc.asset_categories SET expense_account_id = %s, default_life_years = 4 WHERE id = %s",
               [_acc(db, "5211")["id"], one["id"]])


def test_category_service_auto_accounts(env):
    db = env["db"]
    svc = AssetCategoryService(db)
    d = svc.new_defaults()
    assert d["code"] == "FAC-05" and d["expense_account_id"] == _acc(db, "5211")["id"]
    assert d["asset_parent_id"] == _acc(db, "12")["id"] and d["accum_parent_id"] == _acc(db, "1209")["id"]
    assert svc.suggested_account(d["asset_parent_id"])["code"] == "1210"
    assert svc.suggested_account(d["accum_parent_id"])["code"] == "120906"
    cid = svc.save_category(None, cat_data(db, "  معدات   مطبخ "))
    c = _cat(db, cid)
    assert (c["code"], c["name_ar"], c["asset_code"], c["accum_code"], c["exp_code"]) == (
        "FAC-05", "معدات مطبخ", "1210", "120906", "5211")
    assert c["asset_name"] == "معدات مطبخ" and c["accum_name"] == "مجمع إهلاك معدات مطبخ"
    assert c["owns_asset_account"] and c["owns_accum_account"] and c["default_life_years"] == D_("4")
    # الحسابات الجديدة بتظهر في الدليل بطبيعتها الصح
    acc = db.fetch_one("SELECT nature, classification, is_leaf FROM acc.accounts WHERE code = '1210'")
    assert acc["nature"] == "dr" and acc["classification"] == "noncurrent" and acc["is_leaf"]
    assert db.fetch_value("SELECT nature FROM acc.accounts WHERE code = '120906'") == "cr"
    # تغيير الاسم ← الحسابات اللي اتعملت معاها بتتغيّر معاها
    svc.save_category(cid, cat_data(db, "معدات المطبخ", default_method="declining"), c["row_version"])
    c = _cat(db, cid)
    assert c["asset_name"] == "معدات المطبخ" and c["accum_name"] == "مجمع إهلاك معدات المطبخ"
    assert c["default_method"] == "declining" and c["asset_code"] == "1210"     # الحساب ثابت
    with pytest.raises(BusinessError, match="بنفس الاسم"):
        svc.save_category(None, cat_data(db, "سيارات"))
    with pytest.raises(BusinessError, match="العمر"):
        svc.save_category(None, cat_data(db, "تجربة", default_life_years="0"))
    # التسجيل في السجل (الفئة + الحسابين)
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity = 'acc.asset_categories'") == 2
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity = 'acc.accounts' "
                          "AND record_label LIKE '%%مطبخ%%'") >= 4
    # فئة جديدة بتظهر في اختيارات شاشة الأصول
    assert any(x["id"] == cid for x in FixedAssetService(db).choices()["categories"])


def test_category_service_pick_accounts_and_delete(env):
    db = env["db"]
    svc = AssetCategoryService(db)
    cid = svc.save_category(None, cat_data(db, "لابتوبات", asset_mode="pick", asset_account_id=_acc(db, "1201")["id"],
                                           accum_mode="pick", accum_account_id=_acc(db, "120901")["id"]))
    c = _cat(db, cid)
    assert (c["asset_code"], c["accum_code"]) == ("1201", "120901")
    assert not c["owns_asset_account"] and not c["owns_accum_account"]
    with pytest.raises(BusinessError, match="الأصول غير المتداولة"):          # حساب مجمع مكان حساب الأصل
        svc.save_category(None, cat_data(db, "غلط", asset_mode="pick", asset_account_id=_acc(db, "120902")["id"]))
    with pytest.raises(BusinessError, match="مجمع"):
        svc.save_category(None, cat_data(db, "غلط", accum_mode="pick", accum_account_id=_acc(db, "1201")["id"]))
    with pytest.raises(BusinessError, match="رئيسي"):
        svc.save_category(None, cat_data(db, "غلط", accum_mode="pick", accum_account_id=_acc(db, "1209")["id"]))
    with pytest.raises(BusinessError, match="المصروفات"):
        svc.save_category(None, cat_data(db, "غلط", expense_account_id=_acc(db, "1201")["id"]))
    assert db.fetch_value("SELECT count(*) FROM acc.accounts WHERE code IN ('1210', '120906')") == 0   # اتلغى كله
    # المسح: من غير أصول ← الفئة تتمسح (والحسابات الموجودة تفضل)
    svc.delete_category(cid, _cat(db, cid)["row_version"])
    assert _cat(db, cid) is None and _acc(db, "1201") is not None
    # فئة بحسابات جديدة ← المسح بيمسح الحسابات معاها
    cid = svc.save_category(None, cat_data(db, "مولدات"))
    svc.delete_category(cid, _cat(db, cid)["row_version"])
    assert db.fetch_value("SELECT count(*) FROM acc.accounts WHERE name_ar LIKE '%%مولدات%%'") == 0
    # الفئة اللي عليها أصول ماتتمسحش — توقف بس
    one = cat_id(db)
    env["svc"].save_draft(None, data(env))
    with pytest.raises(BusinessError, match="عليها 1 أصل"):
        svc.delete_category(one, _cat(db, one)["row_version"])
    svc.set_active(one, False, _cat(db, one)["row_version"])
    assert not _cat(db, one)["is_active"]
    assert all(x["id"] != one for x in svc.list_categories("active"))
    svc.set_active(one, True, _cat(db, one)["row_version"])
    # الصلاحيات: من غير create ← ممنوع
    clerk(db, "view", "edit", "save")
    with pytest.raises(PermissionDenied):
        svc.save_category(None, cat_data(db, "ممنوع"))
    with pytest.raises(PermissionDenied):
        svc.delete_category(one)


def test_categories_shared_account_registered_check(env):
    """كذا فئة على نفس الحساب ← مقارنة «المتسجّل في الأرصدة الافتتاحية» بتجمعهم كلهم."""
    db = env["db"]
    svc = AssetCategoryService(db)
    cid = svc.save_category(None, cat_data(db, "طابعات", asset_mode="pick", asset_account_id=_acc(db, "1201")["id"],
                                           accum_mode="pick", accum_account_id=_acc(db, "120902")["id"]))
    fa = env["svc"]
    for cat in (cat_id(db), cid):
        aid = fa.save_draft(None, data(env, "opening", category_id=cat, opening_registered=True))
        fa.post(aid, fa.get_asset(aid)["row_version"])
    totals = fa.repository.registered_totals(cat_id(db))
    assert totals["cost"] == D_("84000") and totals["n"] == 2


def test_categories_two_devices(env):
    db = env["db"]
    s1, s2 = AssetCategoryService(db), AssetCategoryService(Database(db.settings))
    try:
        cid = s1.save_category(None, cat_data(db, "مكيفات"))
        seen1, seen2 = s1.get_category(cid), s2.get_category(cid)
        s2.save_category(cid, cat_data(db, "مكيفات الفرع"), seen2["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.save_category(cid, cat_data(db, "مكيفات قديم"), seen1["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.set_active(cid, False, seen1["row_version"])
        with pytest.raises(ConcurrentEditError):
            s1.delete_category(cid, seen1["row_version"])
        # جهازين بيضيفوا فئة في نفس اللحظة ← كودين مختلفين وحسابات مختلفة
        done: dict[str, object] = {}

        def saver(name, service):
            try:
                done[name] = _cat(service.db, service.save_category(None, cat_data(db, name)))
            except Exception as exc:  # noqa: BLE001
                done[name] = exc

        threads = [threading.Thread(target=saver, args=(n, s)) for n, s in (("شاشات", s1), ("كاميرات", s2))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        assert all(isinstance(v, dict) for v in done.values()), done
        assert {v["code"] for v in done.values()} == {"FAC-06", "FAC-07"}
        assert {v["asset_code"] for v in done.values()} == {"1211", "1212"}
        assert {v["accum_code"] for v in done.values()} == {"120907", "120908"}
        # نفس الاسم من جهازين في نفس اللحظة ← واحد بس يعدّي
        done.clear()
        threads = [threading.Thread(target=saver, args=("خزن حديد", s)) for s in (s1, s2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        assert db.fetch_value("SELECT count(*) FROM acc.asset_categories WHERE name_ar = 'خزن حديد'") == 1
    finally:
        s2.db.close()


def test_categories_dialog(ui):
    from app.ui.screens.asset_categories_dialog import AssetCategoriesDialog

    db, shown = ui["db"], ui["shown"]
    screen = make_screen(db)
    assert screen.categories_button.text() == "📂 الفئات"
    screen.new_record()
    dialog = AssetCategoriesDialog(AssetCategoryService(db), parent=screen)
    dialog.changed.connect(screen._categories_changed)
    assert dialog.table.rowCount() == 4 and dialog.current["code"] == "FAC-01"
    assert not dialog.name_edit.isEnabled() and dialog.asset_chooser.page() == 1
    dialog.new_category()
    assert dialog.mode == "new" and dialog.code_edit.text() == "FAC-05"
    assert dialog.asset_chooser.auto.isChecked() and dialog.asset_chooser.page() == 0
    dialog.name_edit.setText("معدات مطبخ")
    assert "1210" in dialog.asset_chooser.suggest.text() and "120906" in dialog.accum_chooser.suggest.text()
    assert dialog.expense_edit.currentData() == _acc(db, "5211")["id"]
    dialog.save()
    assert shown[-1] == "saved" and dialog.mode == "view" and dialog.current["code"] == "FAC-05"
    assert dialog.table.rowCount() == 5
    # الشاشة اتحدّثت: الفئة الجديدة في الاختيار
    assert any(c["code"] == "FAC-05" for c in screen._choices["categories"])
    screen.category_edit.set_value(dialog.current["id"])
    assert screen.category_note.text().startswith("الحساب: 1210")
    # فئة بحساب موجود
    dialog.new_category()
    dialog.name_edit.setText("لابتوبات")
    dialog.asset_chooser.pick.setChecked(True)
    dialog.asset_chooser.account_edit.set_value(_acc(db, "1201")["id"])
    dialog.accum_chooser.pick.setChecked(True)
    dialog.accum_chooser.account_edit.set_value(_acc(db, "120902")["id"])
    dialog.life_edit.setText("3")
    dialog.save()
    assert dialog.current["asset_account_code"] == "1201" and dialog.current["accum_account_code"] == "120902"
    # تعديل ← الحسابات للعرض بس · إيقاف · مسح
    dialog.edit_category()
    assert dialog.mode == "edit" and dialog.asset_chooser.page() == 1
    dialog.life_edit.setText("4")
    dialog.save()
    assert dialog.current["default_life_years"] == D_("4")
    dialog.toggle_active()
    assert not dialog.current["is_active"] and dialog.toggle_button.text() == "▶ تفعيل"
    assert all(c[0] != dialog.current["id"] for c in screen._category_rows())
    dialog.delete_category()
    assert dialog.table.rowCount() == 5
    # الفئة اللي عليها أصول: زرار الحذف مقفول
    ui["svc"].save_draft(None, data(ui))
    dialog.reload(cat_id(db))
    assert dialog.current["asset_count"] == 1 and not dialog.delete_button.isEnabled()
    dialog.deleteLater()
    screen.cancel()
    screen.deleteLater()


# ---- «مرفقات الأصل» (المرحلة 10ب «هـ» — سكريبت 0062) ----------------------------------------------------
import hashlib  # noqa: E402

from app.services.fixed_asset_attachment_service import (MAX_FILE_SIZE,  # noqa: E402
                                                         FixedAssetAttachmentService)

PDF = b"%PDF-1.4 invoice " + b"x" * 500
PNG = b"\x89PNG\r\n\x1a\n" + b"p" * 300


def _file(tmp_path, name, content):
    path = tmp_path / name
    path.write_bytes(content)
    return path


def _att_row(db, asset_id, content, **kw):
    out = {"asset_id": asset_id, "title": "فاتورة", "category": "invoice", "file_name": "a.pdf", "file_ext": "pdf",
           "file_size": len(content), "file_hash": hashlib.sha256(content).hexdigest(), "file_data": content}
    out.update(kw)
    cols = ", ".join(out)
    return db.fetch_value(f"INSERT INTO acc.fixed_asset_attachments ({cols}) VALUES "
                          f"({', '.join(['%s'] * len(out))}) RETURNING id", list(out.values()))


def test_attachments_db_guard(db):
    asset = _insert(db)["id"]
    att = _att_row(db, asset, PDF)
    with pytest.raises(psycopg.errors.UniqueViolation):                     # نفس الملف على نفس الأصل
        _att_row(db, asset, PDF, title="تاني")
    for bad in ({"file_ext": "exe", "file_name": "a.exe"}, {"category": "zzz"}, {"title": "  "},
                {"file_size": 5}, {"file_hash": "abc"}):
        with pytest.raises(psycopg.errors.CheckViolation):
            _att_row(db, asset, PNG, **bad)
    big = b"0" * (20 * 1024 * 1024 + 1)
    with pytest.raises(psycopg.errors.CheckViolation):
        _att_row(db, asset, big)
    with pytest.raises(psycopg.errors.RaiseException, match="الملف نفسه"):
        db.execute("UPDATE acc.fixed_asset_attachments SET file_name = 'b.pdf' WHERE id = %s", [att])
    db.execute("UPDATE acc.fixed_asset_attachments SET title = 'فاتورة الشراء' WHERE id = %s", [att])
    assert db.fetch_value("SELECT row_version FROM acc.fixed_asset_attachments WHERE id = %s", [att]) == 2
    # مسح الأصل (مسودة) بيمسح مرفقاته
    db.execute("DELETE FROM acc.fixed_assets WHERE id = %s", [asset])
    assert db.fetch_value("SELECT count(*) FROM acc.fixed_asset_attachments") == 0
    idx = {r["indexdef"] for r in db.fetch_all(
        "SELECT indexdef FROM pg_indexes WHERE tablename = 'fixed_asset_attachments'")}
    assert any("(asset_id, file_hash)" in i for i in idx) and any("(created_by)" in i for i in idx)


@pytest.fixture
def preview_home(tmp_path, monkeypatch):
    root = tmp_path / "preview"
    root.mkdir(mode=0o700)
    monkeypatch.setattr("app.services.attachment_previews._root", lambda: root)


def test_attachments_service(env, tmp_path, preview_home):
    db, svc = env["db"], env["svc"]
    att = FixedAssetAttachmentService(db)
    aid = svc.save_draft(None, data(env), post=True)                       # أصل مرحّل — المرفقات عادي
    pdf = _file(tmp_path, "فاتورة INV-1.pdf", PDF)
    a1 = att.add(aid, pdf, category="invoice")
    a2 = att.add(aid, _file(tmp_path, "car.PNG", PNG), title="صورة السيارة")
    rows = att.list_for_asset(aid)
    assert [r["title"] for r in rows] == ["فاتورة INV-1", "صورة السيارة"]
    assert rows[0]["category_name"] == "فاتورة الشراء" and rows[1]["category"] == "photo"    # الصور ← «صورة»
    assert rows[1]["file_ext"] == "png" and rows[0]["created_by_name"] == DEFAULT_ADMIN_USERNAME
    assert "file_data" not in rows[0]                                       # القايمة من غير الملف نفسه
    # نفس الملف تاني (حتى باسم تاني) ← ممنوع برسالة فيها اسم القديم
    with pytest.raises(BusinessError, match="فاتورة INV-1"):
        att.add(aid, _file(tmp_path, "copy.pdf", PDF))
    # نوع / حجم ممنوع
    with pytest.raises(BusinessError, match="مش مسموح"):
        att.add(aid, _file(tmp_path, "setup.exe", b"MZ"))
    with pytest.raises(BusinessError, match="20 ميجا"):
        att.add(aid, _file(tmp_path, "big.pdf", b"0" * (MAX_FILE_SIZE + 1)))
    with pytest.raises(BusinessError, match="العنوان"):
        att.add(aid, _file(tmp_path, "x.txt", b"hello"), title="   ")
    # حفظ نسخة وفتح (نسخة مؤقتة) من القاعدة
    assert att.save_copy(a1, tmp_path / "out.pdf").read_bytes() == PDF
    temp = att.temp_copy(a2)
    assert temp.name == "car.PNG" and temp.read_bytes() == PNG
    # تعديل البيانات ومسح
    seen = att.repository.get(a1)
    att.update_meta(a1, "فاتورة الشراء", "invoice", "الأصلية", expected_version=seen["row_version"])
    assert att.repository.get(a1)["notes"] == "الأصلية"
    att.delete(a2, expected_version=att.repository.get(a2)["row_version"])
    assert [r["id"] for r in att.list_for_asset(aid)] == [a1]
    with pytest.raises(BusinessError, match="اتمسح"):
        att.payload(a2)
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity = 'acc.fixed_asset_attachments'") == 4
    # الصلاحيات: عرض بس ← مايضيفش ولا يمسح · تعديل = إضافة · حذف = مسح
    clerk(db, "view")
    att = FixedAssetAttachmentService(db)
    assert att.list_for_asset(aid) and att.payload(a1)["file_data"] == PDF
    with pytest.raises(PermissionDenied):
        att.add(aid, _file(tmp_path, "y.txt", b"y"))
    with pytest.raises(PermissionDenied):
        att.delete(a1)
    clerk(db, "edit")
    att = FixedAssetAttachmentService(db)
    with pytest.raises(PermissionDenied):
        att.list_for_asset(aid)
    att.add(aid, _file(tmp_path, "y.txt", b"y"))
    clerk(db, "view", "delete")
    att = FixedAssetAttachmentService(db)
    att.delete(a1)
    # أصل مش موجود
    clerk(db, *ALL)
    att = FixedAssetAttachmentService(db)
    with pytest.raises(BusinessError, match="مش موجود"):
        att.add(999999, _file(tmp_path, "z.txt", b"z"))


def test_attachments_two_devices(env, tmp_path, preview_home):
    db = env["db"]
    aid = env["svc"].save_draft(None, data(env))
    s1, s2 = FixedAssetAttachmentService(db), FixedAssetAttachmentService(Database(db.settings))
    try:
        a1 = s1.add(aid, _file(tmp_path, "a.pdf", PDF))
        seen1, seen2 = s1.repository.get(a1), s2.repository.get(a1)
        s2.update_meta(a1, "فاتورة — معدّلة", "invoice", None, expected_version=seen2["row_version"])
        with pytest.raises(ConcurrentEditError):                             # جهاز تاني عدّل قبلك
            s1.delete(a1, expected_version=seen1["row_version"])
        fresh = s1.repository.get(a1)
        s2.delete(a1, expected_version=fresh["row_version"])
        with pytest.raises(ConcurrentEditError, match="اتمسح"):              # جهاز تاني مسحه قبلك
            s1.delete(a1, expected_version=fresh["row_version"])
        with pytest.raises(BusinessError, match="اتمسح"):
            s1.temp_copy(a1)
        # جهازين بيضيفوا نفس الملف في نفس اللحظة ← واحد بس يعدّي
        info = s1.read_file(_file(tmp_path, "same.png", PNG))
        done: dict[str, object] = {}

        def adder(name, service):
            try:
                done[name] = service.add(aid, dict(info))
            except Exception as exc:  # noqa: BLE001
                done[name] = exc

        threads = [threading.Thread(target=adder, args=(n, s)) for n, s in (("x", s1), ("y", s2))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        assert sorted(type(v).__name__ for v in done.values()) == ["BusinessError", "int"], done
        assert db.fetch_value("SELECT count(*) FROM acc.fixed_asset_attachments WHERE asset_id = %s", [aid]) == 1
    finally:
        s2.db.close()


def test_attachments_tab(ui, tmp_path, monkeypatch, preview_home):
    from PySide6.QtWidgets import QFileDialog

    from app.ui.screens import fixed_asset_attachments_panel as panel_mod

    db, shown = ui["db"], ui["shown"]
    opened: list = []
    asked: list = []
    monkeypatch.setattr(panel_mod, "open_path", lambda p: opened.append(p) or True)

    def fake_ask(_parent, file_name, size, title, category, notes="", editing=False):
        asked.append((file_name, title, category, editing))
        return {"title": title + (" — معدّل" if editing else ""), "category": category, "notes": notes}

    monkeypatch.setattr(panel_mod.AttachmentDetailsDialog, "ask", staticmethod(fake_ask))
    screen = make_screen(db)
    panel = screen.attachments
    assert screen.tabs.tabText(screen.attachments_index) == "📎 المرفقات"
    screen.new_record()
    assert panel.asset_id is None and not panel.add_button.isEnabled() and "احفظ الأصل الأول" in panel.empty_label.text()
    screen.name_edit.setText("سيارة")
    screen.category_edit.set_value(cat_id(db, 2))
    screen.kind_combo.setCurrentIndex(1)
    screen.supplier_edit.set_value(ui["sup"])
    screen.cost_edit.setText("100000")
    screen.save()
    screen.post_asset()
    assert screen.current_record["status"] == "posted"
    assert panel.asset_id == screen.current_id and panel.add_button.isEnabled()      # المرحّل: إضافة عادي
    files = [str(_file(tmp_path, "فاتورة.pdf", PDF)), str(_file(tmp_path, "رخصة.jpg", PNG)),
             str(_file(tmp_path, "setup.exe", b"MZ"))]
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: (files, "")))
    assert panel.add_files() == 2 and "مش مسموح" in shown[-1]                         # الـ exe اترفض
    assert [a[2] for a in asked] == ["other", "photo"]                                 # الصورة ← «صورة»
    assert screen.tabs.tabText(screen.attachments_index) == "📎 المرفقات (2)"
    assert panel.tree.topLevelItemCount() == 2                                         # مجموعتين: صورة · أخرى
    assert panel.tree.topLevelItem(0).text(0).startswith("صورة")
    assert panel.selected()["title"] == "رخصة" and panel.footer.text().startswith("2 مرفق")
    # فتح · حفظ نسخة · تعديل البيانات
    panel.open_selected()
    assert opened and opened[-1].read_bytes() == PNG
    target = tmp_path / "copy.jpg"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(target), "")))
    panel.save_copy()
    assert target.read_bytes() == PNG
    panel.edit_meta()
    assert panel.selected()["title"] == "رخصة — معدّل"
    # نفس الملف تاني ← رسالة
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([files[0]], "")))
    assert panel.add_files() == 0 and "متضاف قبل كده" in shown[-1]
    # جهاز تاني مسح المرفق المختار ← «مسح» بيقول وبيحدّث القايمة
    other = FixedAssetAttachmentService(Database(db.settings))
    try:
        sel = panel.selected()
        other.delete(sel["id"], expected_version=other.repository.get(sel["id"])["row_version"])
    finally:
        other.db.close()
    panel.delete_selected()
    assert "جهاز تاني" in shown[-1] and len(panel.rows) == 1
    panel.delete_selected()
    assert panel.rows == [] and panel.empty_label.isVisibleTo(panel)
    assert screen.tabs.tabText(screen.attachments_index) == "📎 المرفقات"
    # صلاحية «عرض» بس ← أزرار الإضافة والمسح مستخبية
    panel.add_files([files[0]])
    clerk(db, "view")
    panel.reload()
    assert not panel.rows and not panel.open_button.isEnabled()
    fresh = panel_mod.AssetAttachmentsPanel(FixedAssetAttachmentService(db), screen)
    fresh.set_asset(panel.asset)
    panel = fresh
    assert not panel.add_button.isVisibleTo(panel) and not panel.delete_button.isVisibleTo(panel)
    assert panel.open_button.isEnabled()
    screen.deleteLater()


def test_sec01_cash_warning_disabled(ui, remote_reader, monkeypatch):
    from app.services.errors import PermissionDenied

    payload = data(ui, "cash")
    revoke = remote_reader("acc.fixed_assets.view", "acc.fixed_assets.create")
    screen = make_screen(ui["db"])
    try:
        screen.new_record()
        screen._refresh_alerts(payload, True)
        assert not screen.alert_label.isHidden()
        revoke()
        monkeypatch.setattr(screen.service, "_funds", lambda *a: pytest.fail("new balance"))
        screen._refresh_alerts(payload, True)
        assert screen.alert_label.isHidden()
        for read in (screen.service.funds_state, screen.service.warnings):
            with pytest.raises(PermissionDenied):
                read(payload)
    finally:
        screen.deleteLater()


def test_attachment_database_and_login_boundary(ui, tmp_path, monkeypatch, preview_home):
    import os
    from dataclasses import replace
    from tests.conftest import _create, _drop, _new_name
    from app.ui.screens import fixed_asset_attachments_panel as panels

    a = ui["db"]
    settings = a.settings
    if not os.getenv("ITEC_TEST_RUNTIME_SOCKET"):
        pytest.skip("requires an isolated socket-only cluster")
    assert settings.db_host.startswith("/") and settings.db_host == os.environ["ITEC_TEST_RUNTIME_SOCKET"]
    assert settings.db_name.startswith("itec_test_") and a.fetch_value("SHOW listen_addresses") == ""
    asset = _insert(a)
    attachment = _att_row(a, asset["id"], PDF)
    old = FixedAssetAttachmentService(a)
    panel = panels.AssetAttachmentsPanel(old)
    panel.set_asset(asset)
    panel.reload(attachment)
    opened = []
    monkeypatch.setattr(panels, "open_path", lambda p: opened.append(p.read_bytes()) or True)
    panel.open_selected()
    assert opened == [PDF]
    target = tmp_path / "keep.pdf"
    target.write_bytes(b"original")
    name = _new_name()
    b = Database(replace(settings, db_name=name))
    _create(settings, name)
    try:
        migrator.migrate(b)
        AuthService(b).seed_admin()
        PermissionsSyncService(b).sync()
        b.execute("UPDATE sec.app_users SET username='only_in_b' WHERE username=%s", [DEFAULT_ADMIN_USERNAME])
        assert not a.fetch_value("SELECT 1 FROM sec.app_users WHERE username='only_in_b'")
        AuthService(a).logout()
        assert AuthService(b).login("only_in_b", DEFAULT_ADMIN_PASSWORD).ok
        panel.open_selected()
        assert len(opened) == 1
        panel.reload()
        assert not panel.rows
        for stale in (old, FixedAssetAttachmentService(a), FixedAssetAttachmentService(b, old.repository)):
            with pytest.raises(PermissionDenied):
                stale.list_for_asset(asset["id"])
            with pytest.raises(PermissionDenied):
                stale.payload(attachment)
            with pytest.raises(PermissionDenied):
                stale.temp_copy(attachment)
            with pytest.raises(PermissionDenied):
                stale.save_copy(attachment, target)
            with pytest.raises(PermissionDenied):
                stale.delete(attachment)
        assert target.read_bytes() == b"original"
        assert FixedAssetAttachmentService(b).list_for_asset(asset["id"]) == []
        AuthService(b).logout()
        assert AuthService(a).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
        with pytest.raises(PermissionDenied):
            old.payload(attachment)
        assert FixedAssetAttachmentService(a).payload(attachment)["file_data"] == PDF
    finally:
        panel.deleteLater()
        SESSION.clear()
        b.close()
        _drop(settings, name)


@pytest.mark.parametrize("action", ["save_copy", "temp_copy"])
def test_attachment_final_login_and_integrity(env, tmp_path, monkeypatch, preview_home, action):
    db = env["db"]
    aid = _att_row(db, _insert(db)["id"], PDF)
    service = FixedAssetAttachmentService(db)
    target = tmp_path / "keep.pdf"
    target.write_bytes(b"original")
    args = (aid, target) if action == "save_copy" else (aid,)
    read = service.repository.file_payload
    with monkeypatch.context() as patch:
        patch.setattr(service.repository, "file_payload", lambda i: dict(read(i), file_data=b"!" + PDF[1:]))
        with pytest.raises(BusinessError):
            getattr(service, action)(*args)
    assert target.read_bytes() == b"original"

    def switch(i):
        row = read(i)
        AuthService(db).logout()
        assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
        return row

    monkeypatch.setattr(service.repository, "file_payload", switch)
    with pytest.raises(PermissionDenied):
        getattr(service, action)(*args)
    assert target.read_bytes() == b"original"
    assert not list((tmp_path / "preview").glob("view-*"))
