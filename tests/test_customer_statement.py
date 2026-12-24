"""اختبارات «👤 كشف حساب عميل إجمالي» و«👤 كشف حساب عميل تفصيلي» (المرحلة 12 — قرارات المستخدم 2026-12-10):
الرصيد السابق · الرصيد الجاري · عليه / له · أمر التوريد (عمود وفلتر) · العملة (حركات العميل بالعملة دي بس +
إعادة التقييم) · المسودات · نوع المستند والبحث · الصفحات · الشيكات اللي في الحافظة · بيانات العميل وحد الائتمان ·
التفصيلي (أصناف الفاتورة و«ض.ق.م» و«خصم» · المرتجع في «تحصيل نقدي» · البنك والشيكات والراجع بالسالب · الخصم
المسموح به) · **الرصيد في الإجمالي = التفصيلي = دفتر الأستاذ** · الصلاحيات · جهاز تاني بيرحّل · الشاشتين والقايمة.

البيانات (كلها وهمية) — العميل «1» شركة النور للمقاولات (حد ائتمان 5,000):
* 2025-12-20 قيد يدوي عليه 1,000 (رصيد سابق).
* 02-01 فاتورة بيع INV (أمر التوريد PRJ-A): كابل 10 × 100 خصم 10% + لمبة 5 × 40 · ض.ق.م 14% = 1,254.
* 02-10 سند قبض نقدي 500 · 02-15 مرتجع 2 كابل (90 + 14%) = 205.20.
* 03-01 شيك 300 ← إيداع ← 03-10 رجع من البنك · 03-15 سند قبض بنكي 300 · 03-20 خصم مسموح به (يدوي) 4.
* 04-01 شيك 200 (لسه في الحافظة) · 04-15 مسودة 7,777 · 04-20 قيد يدوي بالدولار 10 × 48.5 = 485 ·
  04-30 إعادة تقييم الدولار بسعر 50 (+15) ← 05-01 العكسي (−15).
"""

from __future__ import annotations

import datetime as dt
import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decimal import Decimal

import pytest
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.database.db import Database
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.cheque_service import ChequeService
from app.services.customer_statement_service import CustomerDetailStatementService, CustomerStatementService
from app.services.errors import BusinessError, PermissionDenied
from app.services.fx_revaluation_service import FxRevaluationService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.sales_invoice_service import SalesInvoiceService
from app.services.sales_return_service import SalesReturnService
from app.services.statement_service import StatementService
from app.services.voucher_service import VoucherService
from app.ui.common import messages

Y0, Y1 = dt.date(2026, 1, 1), dt.date(2026, 12, 31)
D_ = Decimal
D = dt.date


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
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    group = one(db, "SELECT id FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
    cus = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code, payment_terms_days, "
                  "credit_limit, mobile) VALUES ('1', 'شركة النور للمقاولات', %s, 'EGP', 30, 5000, '0100 000 0001') "
                  "RETURNING id", group)
    other = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                    "VALUES ('2', 'مؤسسة الرواد', %s, 'EGP') RETURNING id", group)
    center = one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    prj = one(db, "INSERT INTO acc.projects (code, name, customer_id, cost_center_id, currency_code) "
                  "VALUES ('PRJ-A', 'توريد كابلات البرج', %s, %s, 'EGP') RETURNING id", cus, center)
    vat14 = one(db, "SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
    main = one(db, "SELECT id FROM inv.warehouses WHERE is_default")
    cable, lamp = item(db, "كابل نحاس 4×16"), item(db, "لمبة LED 18 وات")
    sup = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) VALUES (1, 'مورد الكابلات', "
                  "(SELECT group_id FROM party.suppliers WHERE seq = 0), 'EGP') RETURNING id")
    PurchaseInvoiceService(db).save_draft(None, {
        "invoice_date": D(2026, 1, 5), "supplier_id": sup, "warehouse_id": main, "currency_code": "EGP",
        "due_date": D(2026, 1, 5), "lines": [{"item_id": cable, "qty": "50", "unit_price": "60"},
                                             {"item_id": lamp, "qty": "50", "unit_price": "20"}]}, post=True)
    e: dict[str, int] = {}
    e["OLD"] = entry(db, "2025-12-20", "رصيد قديم", [("1103", 1000, 0, cus), ("4101", 0, 1000)])
    sales = SalesInvoiceService(db)
    inv = sales.save_draft(None, {
        "invoice_date": D(2026, 2, 1), "customer_id": cus, "warehouse_id": main, "currency_code": "EGP",
        "due_date": D(2026, 3, 3), "project_id": prj,
        "lines": [{"item_id": cable, "qty": "10", "unit_price": "100", "discount_pct": "10", "tax_code_id": vat14,
                   "layer_cost": "60"},
                  {"item_id": lamp, "qty": "5", "unit_price": "40", "tax_code_id": vat14, "layer_cost": "20"}]}, post=True)
    inv_lines = sales.get_invoice(inv)["lines"]
    rv = VoucherService("receipt", db)
    rv.save_draft(None, {"voucher_date": D(2026, 2, 10), "party_id": cus, "source_kind": "treasury",
                         "treasury_id": one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-001'"),
                         "amount": "500", "description": "تحصيل نقدي"}, post=True)
    ret = SalesReturnService(db).save_draft(None, {
        "return_date": D(2026, 2, 15), "customer_id": cus, "warehouse_id": main, "currency_code": "EGP",
        "lines": [{"source_line_id": inv_lines[0]["id"], "qty": "2"}]}, post=True)
    cin = ChequeService("in", db)
    bank_acc = one(db, "SELECT id FROM cash.bank_accounts WHERE code = 'BNK-001-01'")
    chq = cin.save_draft(None, cheque(db, cus, "10234", "300", D(2026, 3, 1)), post=True)
    cin.do_step(chq, "deposit", D(2026, 3, 5), bank_account_id=bank_acc)
    cin.do_step(chq, "bounce", D(2026, 3, 10))
    rv.save_draft(None, {"voucher_date": D(2026, 3, 15), "party_id": cus, "source_kind": "bank",
                         "bank_account_id": bank_acc, "amount": "300", "description": "تحويل بنكي بدل الشيك"},
                  post=True)
    e["DISC"] = entry(db, "2026-03-20", "خصم مسموح به — تسوية فرق", [("5303", 4, 0), ("1103", 0, 4, cus)])
    chq2 = cin.save_draft(None, cheque(db, cus, "10377", "200", D(2026, 4, 1), due=D(2026, 8, 20)), post=True)
    e["DRAFT"] = entry(db, "2026-04-15", "مسودة على العميل", [("1103", 7777, 0, cus), ("4101", 0, 7777)],
                       post=False)
    e["USD"] = entry(db, "2026-04-20", "بيع بالدولار", [("1103", 485, 0, cus, ("USD", "48.5", 10)),
                                                         ("4101", 0, 485)])
    entry(db, "2026-04-25", "عميل تاني", [("1103", 999, 0, other), ("4101", 0, 999)])
    fx = FxRevaluationService(db)
    run = fx.save_draft(D(2026, 4, 1), {"USD": "50"})
    fx.post(run, fx.get_run(run)["row_version"])
    yield {"db": db, "shown": shown, "service": CustomerStatementService(db),
           "detail": CustomerDetailStatementService(db), "cus": cus, "other": other, "prj": prj, "e": e,
           "inv": inv, "ret": ret, "chq2": chq2}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def item(db, name):
    return one(db, "INSERT INTO inv.items (seq, name, unit_id, tax_code_id, is_service, sale_price) VALUES "
                   "((SELECT coalesce(max(seq), 0) + 1 FROM inv.items), %s, "
                   "(SELECT id FROM inv.units WHERE is_default LIMIT 1), "
                   "(SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), false, 100) RETURNING id", name)


def cheque(db, cus, no, amount, d, due=None):
    return {"cheque_date": d, "due_date": due or d + dt.timedelta(days=30), "party_id": cus, "cheque_no": no,
            "drawer_bank_id": one(db, "SELECT id FROM cash.banks WHERE code = 'BNK-001'"), "amount": amount,
            "description": f"شيك {no}"}


def entry(db, d, desc, lines, post=True):
    """قيد يدوي بالـ SQL — السطر: (حساب، مدين، دائن، [العميل]، [(عملة، سعر، مبلغ)])."""
    year = one(db, "SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date", d)
    eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, %s, %s) "
                  "RETURNING id", d, year, desc)
    for n, line in enumerate(lines, start=1):
        code, dr, cr, *rest = line
        party = rest[0] if rest else None
        cur, rate, fc = rest[1] if len(rest) > 1 else (None, None, None)
        db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, customer_id, "
                   "currency_code, fx_rate, amount_fc) VALUES (%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), "
                   "%s, %s, %s, %s, %s, %s)", [eid, n, code, dr, cr, party, cur, rate, fc])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def lines_of(res):
    return [r for r in res["rows"] if r["kind"] == "line"]


def ledger_end(db, cus, date_to=Y1):
    """رصيد العميل في دفتر الأستاذ (من الكشف العادي «كشف الحساب ودفتر الأستاذ»)."""
    return StatementService(db).statement("customer", cus, Y0, date_to)["end"]


# ---- الإجمالي ------------------------------------------------------------------
END = D_("1000") + D_("1254") - 500 - D_("205.20") - 300 + 300 - 300 - 4 - 200 + 485 + 15 - 15   # 1,529.80


def test_statement_prev_running_debit_credit(env):
    db, service, cus = env["db"], env["service"], env["cus"]
    res = service.statement(cus, Y0, Y1)
    assert res["prev"] == 1000 and res["end"] == END
    assert res["debit"] == D_("1254") + 300 + 485 + 15 and res["credit"] == D_("500") + D_("205.20") + 300 + 300 + 4 \
        + 200 + 15
    ls = lines_of(res)
    assert [r["source_type"] for r in ls] == ["sales_invoice", "customer_receipt", "sales_return", "cheque_in",
                                             "cheque_in", "customer_receipt", "manual", "cheque_in", "manual",
                                             "fx_revaluation", "fx_revaluation_rev"]
    assert ls[0]["debit"] == D_("1254") and ls[0]["balance"] == D_("2254") and ls[0]["project_code"] == "PRJ-A"
    assert ls[0]["doc_no"].startswith("INV-2026") and ls[0]["doc_type_name"] == "فاتورة بيع"
    assert ls[-1]["balance"] == END and ls[1]["project_code"] == ""
    assert "10.00 USD × 48.5" in ls[8]["description"]
    assert [r["kind"] for r in res["rows"]] == ["prev"] + ["line"] * 11 + ["total", "end"]
    # بيانات العميل وحد الائتمان والشيكات اللي في الحافظة
    assert res["customer"]["code"] == "1" and res["customer"]["group_name"] and res["customer_id"] == cus
    assert res["credit_limit"] == 5000 and round(res["credit_used"], 2) == D_("30.60")
    assert [c["cheque_no"] for c in res["cheques"]] == ["10377"] and res["cheques_total"] == 200
    assert res["cheques"][0]["status_name"] == "في الحافظة"
    # من مارس ← الرصيد السابق = كل اللي قبله
    mar = service.statement(cus, D(2026, 3, 1), Y1)
    assert mar["prev"] == D_("1000") + D_("1254") - 500 - D_("205.20") and mar["end"] == END
    with pytest.raises(BusinessError, match="مش موجود"):
        service.statement(99999, Y0, Y1)
    # عميل تاني مالوش دعوة
    assert service.statement(env["other"], Y0, Y1)["end"] == 999


def test_project_and_currency_filters(env):
    service, cus = env["service"], env["cus"]
    assert service.currencies(cus) == ["EGP", "USD"]
    assert [p["code"] for p in service.projects(cus)] == ["PRJ-A"]
    # أمر التوريد: الفاتورة والمرتجع (والقيود اللي عليها نفس الأمر)
    prj = service.statement(cus, Y0, Y1, project_id=env["prj"])
    assert {r["project_code"] for r in lines_of(prj)} == {"PRJ-A"} and prj["prev"] == 0
    assert prj["project_id"] == env["prj"]
    # العملة: الدولار بس (القيد بالدولار + إعادة التقييم وعكسها) — الأرقام بالجنيه
    usd = service.statement(cus, Y0, Y1, currency="USD")
    assert [r["source_type"] for r in lines_of(usd)] == ["manual", "fx_revaluation", "fx_revaluation_rev"]
    assert usd["prev"] == 0 and usd["end"] == 485 and usd["currency"] == "USD"
    egp = service.statement(cus, Y0, Y1, currency="EGP")
    assert egp["end"] + usd["end"] == END and egp["prev"] == 1000


def test_drafts_types_search_paging(env):
    service, cus = env["service"], env["cus"]
    res = service.statement(cus, Y0, Y1, include_drafts=True)
    draft = [r for r in lines_of(res) if r["is_draft"]]
    assert len(draft) == 1 and draft[0]["debit"] == 7777 and res["end"] == END + 7777
    types = {t["source_type"]: t for t in service.statement(cus, Y0, Y1)["by_type"]}
    assert types["cheque_in"]["lines"] == 3 and types["cheque_in"]["debit"] == 300
    found = service.statement(cus, Y0, Y1, search="خصم مسموح")
    assert len(lines_of(found)) == 1 and lines_of(found)[0]["credit"] == 4 and found["end"] == END
    assert len(lines_of(service.statement(cus, Y0, Y1, search="PRJ-A"))) == 1            # بأمر التوريد (الفاتورة)
    assert len(lines_of(service.statement(cus, Y0, Y1, source_type="cheque_in"))) == 3
    p2 = service.statement(cus, Y0, Y1, page=2, page_size=5)
    assert p2["pages"] == 3 and p2["rows"][0]["kind"] == "carry"
    assert p2["rows"][0]["balance"] == lines_of(service.statement(cus, Y0, Y1))[4]["balance"]


# ---- التفصيلي ------------------------------------------------------------------
def test_detail_columns_items_and_balance(env):
    db, detail, cus = env["db"], env["detail"], env["cus"]
    res = detail.statement(cus, Y0, Y1)
    rows = lines_of(res)
    inv = [r for r in rows if r["source_type"] == "sales_invoice"]
    assert [(r["description"], r["qty"], r["price"], r["value"]) for r in inv] == [
        ("كابل نحاس 4×16", 10, 100, 1000), ("لمبة LED 18 وات", 5, 40, 200), ("ض.ق.م", None, None, D_("154")),
        ("خصم", None, None, -100)]
    assert inv[0]["balance"] == 2000 and inv[-1]["balance"] == D_("2254") and inv[0]["first"] and not inv[1]["first"]
    ret = [r for r in rows if r["source_type"] == "sales_return"]
    assert [(r["description"], r["qty"], r["price"], r["cash"], r["value"]) for r in ret] == [
        ("كابل نحاس 4×16", 2, 90, 180, 0), ("ض.ق.م", None, None, D_("25.20"), 0)]
    rv = [r for r in rows if r["source_type"] == "customer_receipt"]
    assert [(r["cash"], r["bank"]) for r in rv] == [(500, 0), (0, 300)]                 # نقدي · تحويل بنكي
    chq = [r["bank"] for r in rows if r["source_type"] == "cheque_in"]
    assert chq == [300, -300, 200]                                                       # الراجع بالسالب
    disc = next(r for r in rows if r["entry_id"] == env["e"]["DISC"])
    assert disc["cash"] == 4 and disc["value"] == 0                                       # الخصم المسموح به
    assert res["value"] == D_("1254") + 485 + 15 - 15 and res["cash"] == D_("500") + D_("205.20") + 4
    assert res["bank"] == 300 - 300 + 300 + 200
    assert res["prev"] + res["value"] - res["cash"] - res["bank"] == res["end"] == END
    assert rows[-1]["balance"] == END and res["rows"][-1]["balance"] == END
    total = res["rows"][-2]
    assert total["kind"] == "total" and (total["value"], total["cash"], total["bank"]) == (
        res["value"], res["cash"], res["bank"])


@pytest.mark.parametrize("filters", [
    {}, {"currency": "USD"}, {"currency": "EGP"}, {"include_drafts": True}, {"date_from": D(2026, 3, 1)},
    {"date_to": D(2026, 2, 28)}, {"search": "PRJ"}, {"source_type": "cheque_in"}])
def test_balance_same_in_both_and_ledger(env, filters):
    """الشرط الأساسي: رصيد العميل في الإجمالي = في التفصيلي (بنفس الفلاتر) = دفتر الأستاذ."""
    db, cus = env["db"], env["cus"]
    kw = dict(filters)
    f, t = kw.pop("date_from", Y0), kw.pop("date_to", Y1)
    agg = env["service"].statement(cus, f, t, **kw)
    det = env["detail"].statement(cus, f, t, **kw)
    assert (agg["prev"], agg["end"]) == (det["prev"], det["end"])
    assert det["prev"] + det["value"] - det["cash"] - det["bank"] == det["end"]
    # الرصيد التراكمي على آخر سطر من كل مستند = الرصيد بعد نفس السطر في الإجمالي
    agg_bal = {r["entry_id"]: r["balance"] for r in lines_of(agg)}
    det_bal = {r["entry_id"]: r["balance"] for r in lines_of(det)}
    assert agg_bal == det_bal
    if not kw:
        assert agg["end"] == ledger_end(db, cus, t)
        assert agg["prev"] == (ledger_end(db, cus, f - dt.timedelta(days=1)) if f > Y0 else 1000)


def test_detail_paging_and_reconcile_row(env):
    db, detail, cus = env["db"], env["detail"], env["cus"]
    p1 = detail.statement(cus, Y0, Y1, page=1, page_size=3)
    p2 = detail.statement(cus, Y0, Y1, page=2, page_size=3)
    assert p1["pages"] == 4 and p2["rows"][0]["kind"] == "carry"
    assert p2["rows"][0]["balance"] == lines_of(p1)[-1]["balance"]
    assert all(r["description"] != "فرق (مش في الأصناف)" for r in lines_of(detail.statement(cus, Y0, Y1)))


def test_detail_reconcile_row(env, monkeypatch):
    """أصناف المستند مش مكمّلة مبلغه (مثلاً منقول من الأكسس من غير أصناف) ← سطر «فرق» والرصيد زي ما هو."""
    detail, cus = env["detail"], env["cus"]
    real = detail.repository.invoice_items
    monkeypatch.setattr(detail.repository, "invoice_items",
                        lambda ids, cur=None, ex=None: [r for r in real(ids, cur, ex) if r["line_no"] == 1])
    inv = [r for r in lines_of(detail.statement(cus, Y0, Y1)) if r["source_type"] == "sales_invoice"]
    assert [(r["description"], r["value"]) for r in inv] == [
        ("كابل نحاس 4×16", 1000), ("ض.ق.م", 126), ("خصم", -100), ("فرق (مش في الأصناف)", 228)]
    assert inv[-1]["balance"] == D_("2254")
    # من غير أصناف خالص ← سطر واحد ببيان المستند
    monkeypatch.setattr(detail.repository, "invoice_items", lambda ids, cur=None, ex=None: [])
    inv = [r for r in lines_of(detail.statement(cus, Y0, Y1)) if r["source_type"] == "sales_invoice"]
    assert len(inv) == 1 and inv[0]["value"] == D_("1254") and inv[0]["balance"] == D_("2254")


def test_permissions(env):
    db, cus = env["db"], env["cus"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)

    def as_user(perms):
        SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False}, set(perms))

    as_user({"rep.treasury_statement.view", "party.customers.view", "acc.account_statement.view"})
    for call in (lambda: env["service"].statement(cus, Y0, Y1), lambda: env["service"].customers(),
                 lambda: env["detail"].statement(cus, Y0, Y1)):
        with pytest.raises(PermissionDenied):
            call()
    as_user({"rep.customer_statement.view"})
    assert env["service"].statement(cus, Y0, Y1)["end"] == END
    with pytest.raises(PermissionDenied):                         # التفصيلي بصلاحيته لوحده
        env["detail"].statement(cus, Y0, Y1)
    as_user({"rep.customer_statement_detail.view"})
    assert env["detail"].statement(cus, Y0, Y1)["end"] == END
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.customer_statement%%'")}
    assert codes == {"rep.customer_statement.view", "rep.customer_statement.export",
                     "rep.customer_statement_detail.view", "rep.customer_statement_detail.export"}


def test_other_device_posts_meanwhile(env, monkeypatch):
    """جهاز تاني بيرحّل وإحنا بنقرا: الكشف متطابق مع نفسه (لقطة واحدة) ومابيقفلش على التاني."""
    db, cus = env["db"], env["cus"]
    other = Database(db.settings)
    try:
        service = CustomerDetailStatementService(db)
        real = service.repository.previous_balance
        posted: list[int] = []

        def prev_then_post(*args, **kwargs):
            value = real(*args, **kwargs)
            if not posted:
                posted.append(entry(other, "2026-05-10", "من جهاز تاني", [("1103", 250, 0, cus), ("4101", 0, 250)]))
            return value

        monkeypatch.setattr(service.repository, "previous_balance", prev_then_post)
        res = service.statement(cus, Y0, Y1)
        assert posted and res["end"] == END and res["value"] == D_("1254") + 485
        monkeypatch.setattr(service.repository, "previous_balance", real)
        assert service.statement(cus, Y0, Y1)["end"] == END + 250
    finally:
        other.close()


def test_default_period(env):
    """آخر شهرين: من أول الشهر اللي فات لحد آخر الشهر ده (قرار المستخدم)."""
    assert env["service"].default_period(D(2026, 5, 3)) == (D(2026, 4, 1), D(2026, 5, 31))
    assert env["detail"].default_period(D(2027, 1, 15)) == (D(2026, 12, 1), D(2027, 1, 31))
    assert env["service"].default_period(D(2026, 12, 10)) == (D(2026, 11, 1), D(2026, 12, 31))


# ---- كل العملاء (العميل مش شرط) ---------------------------------------------------
ALL_END = END + 999                                       # + العميل التاني


def test_all_customers(env):
    db, service, detail, cus, other = env["db"], env["service"], env["detail"], env["cus"], env["other"]
    res = service.statement(None, Y0, Y1)
    assert res["is_all"] and res["customer"] is None and res["customer_id"] is None and res["credit_used"] is None
    assert res["prev"] == 1000 and res["end"] == ALL_END
    assert res["end"] == service.statement(cus, Y0, Y1)["end"] + service.statement(other, Y0, Y1)["end"]
    assert res["end"] == ledger_end(db, cus) + ledger_end(db, other)
    ls = lines_of(res)
    assert len(ls) == 12 and {r["customer_name"] for r in ls} == {"شركة النور للمقاولات", "مؤسسة الرواد"}
    assert ls[-1]["balance"] == ALL_END and res["cheques_total"] == 200
    assert res["cheques"][0]["customer_name"] == "شركة النور للمقاولات"
    assert len(lines_of(service.statement(None, Y0, Y1, search="الرواد"))) == 1        # البحث باسم العميل
    # الكل = كل العملات المتسجّلة ولو مالهاش حركة (قرار المستخدم 2026-12-22) — الأساسية الأول
    assert service.currencies() == ["EGP", "EUR", "USD"] and [p["code"] for p in service.projects()] == ["PRJ-A"]
    det = detail.statement(None, Y0, Y1)
    assert (det["prev"], det["end"]) == (res["prev"], res["end"])
    assert det["prev"] + det["value"] - det["cash"] - det["bank"] == det["end"]
    assert {r["customer_name"] for r in lines_of(det)} == {"شركة النور للمقاولات", "مؤسسة الرواد"}
    # التحويل من عميل لعميل (صافيه صفر) مابيظهرش في «الكل» وبيظهر في كشف كل عميل
    move = entry(db, "2026-06-01", "تحويل رصيد من عميل لعميل", [("1103", 100, 0, other), ("1103", 0, 100, cus)])
    assert all(r["entry_id"] != move for r in lines_of(service.statement(None, Y0, Y1)))
    assert all(r["entry_id"] != move for r in lines_of(detail.statement(None, Y0, Y1)))
    assert any(r["entry_id"] == move for r in lines_of(service.statement(cus, Y0, Y1)))
    assert service.statement(None, Y0, Y1)["end"] == ALL_END and detail.statement(None, Y0, Y1)["end"] == ALL_END
    # مفيش حركة في الفترة ← تاريخ آخر حركة
    empty = service.statement(None, D(2026, 11, 1), D(2026, 11, 30))
    assert empty["lines"] == 0 and empty["last_move"] == D(2026, 6, 1) and empty["end"] == ALL_END


def test_all_customers_pages_are_the_full_statement_cut_in_pages(env, monkeypatch):
    """صفحة «كل العملاء» بتحسب الرصيد الجاري لأيامها بس — ولازم تطلع نفس الكشف الكامل (اللي بيتحسب مرة واحدة)."""
    from app.repositories import party_statement_repository as repository
    from tests.helpers import check_custom_plans

    db, service, detail, cus, other = env["db"], env["service"], env["detail"], env["cus"], env["other"]
    entry(db, "2026-02-10", "تحويل رصيد كامل", [("1103", 100, 0, other), ("1103", 0, 100, cus)])       # مابيظهرش
    entry(db, "2026-02-10", "تحويل ناقص", [("1103", 90, 0, other), ("1103", 0, 80, cus), ("4101", 0, 10)])
    entry(db, "2026-02-10", "تلاتة صافيهم صفر", [("1103", 30, 0, cus), ("1103", 30, 0, other), ("1103", 0, 60, cus)])
    # بفلتر الدولار بيفضل منه سطر واحد فبيظهر؛ من غير فلتر صافيه صفر ومابيظهرش
    entry(db, "2026-04-20", "تحويل بالدولار", [("1103", 500, 0, other, ("USD", "50", 10)), ("1103", 0, 500, cus)])
    entry(db, "2026-04-20", "نفس اليوم", [("1103", 12, 0, other), ("4101", 0, 12)])
    entry(db, "2026-04-20", "مسودة تانية", [("1103", 5, 0, other), ("4101", 0, 5)], post=False)

    def rows(res):
        return [{k: v for k, v in r.items() if k != "id"} for r in lines_of(res)]

    filters = [{}, {"source_type": "manual"}, {"search": "تحويل"}, {"search": "الرواد", "source_type": "manual"},
               {"currency": "USD"}, {"currency": "EGP"}, {"include_drafts": True}, {"project_id": env["prj"]},
               {"search": "zzqq"}, {"source_type": "sales_invoice"}]
    for extra in filters:
        full = service.statement(None, Y0, Y1, page_size=None, **extra)          # الكشف الكامل: الطريقة الأصلية
        got, pages = [], service.statement(None, Y0, Y1, page_size=3, **extra)["pages"]
        for page in range(1, pages + 1):
            res = service.statement(None, Y0, Y1, page=page, page_size=3, **extra)
            got += rows(res)
            for key in ("prev", "debit", "credit", "end", "lines", "in_count", "out_count", "by_type", "shown"):
                assert repr(res[key]) == repr(full[key]), (extra, key)
        assert repr(got) == repr(rows(full)), extra
        whole, first = (detail.statement(None, Y0, Y1, page_size=size, **extra) for size in (None, 3))
        for key in ("prev", "end", "value", "cash", "bank", "value_count", "cash_count", "bank_count", "lines", "shown"):
            assert repr(first[key]) == repr(whole[key]), (extra, key)
    assert not any("تحويل رصيد كامل" in r["description"] for r in rows(service.statement(None, Y0, Y1, page_size=None)))
    assert any("تحويل بالدولار" in r["description"] for r in rows(service.statement(None, Y0, Y1, currency="USD")))

    scopes, real = [], repository._moves
    monkeypatch.setattr(repository, "_moves", lambda net, scope: scopes.append(scope) or real(net, scope))
    service.statement(None, Y0, Y1)
    detail.statement(None, Y0, Y1, search="تحويل")
    assert scopes and all("e.entry_date = ANY(%(days)s::date[])" in scope for scope in scopes)   # أيام الصفحة بس
    check_custom_plans(db, lambda: detail.statement(None, Y0, Y1))


# ---- الشاشتين -----------------------------------------------------------------
def make_screen(env, detail=False, opened=None):
    from app.ui.screens.customer_statement_screen import CustomerDetailStatementScreen, CustomerStatementScreen

    opened = opened if opened is not None else []

    class FakeWindow:
        def load(self, entry_id):
            opened.append(("load", entry_id))
            return False

    def opener(key):
        opened.append((key, None))
        return FakeWindow()

    cls = CustomerDetailStatementScreen if detail else CustomerStatementScreen
    return cls(env["detail"] if detail else env["service"], opener=opener)


def test_screen(env, monkeypatch, tmp_path):
    db, e, cus = env["db"], env["e"], env["cus"]
    opened: list = []
    screen = make_screen(env, opened=opened)
    try:
        # بتفتح على «كل العملاء» وآخر شهرين (العميل مش شرط)
        f = screen.filters()
        assert f["customer_id"] is None and screen.result and screen.result["is_all"]
        assert (f["date_from"], f["date_to"]) == env["service"].default_period()
        assert screen.period_buttons.checkedButton().text() == "آخر شهرين"
        assert screen.customer_edit.currentData() == 0 and "كل العملاء" in screen.title_label.text()
        headers = [screen.table.horizontalHeaderItem(c).text() for c in range(screen.table.columnCount())]
        assert headers == ["التاريخ", "العميل", "نوع المستند", "رقم المستند", "البيان", "أمر التوريد",
                           "عليه (مدين)", "له (دائن)", "الرصيد"]
        assert not screen.table.isColumnHidden(1)
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        assert screen.result["end"] == ALL_END and screen.cards["end"][0].text() == "2,528.80"
        assert screen.table.item(1, 1).text() == "شركة النور للمقاولات" and "على العملاء" in screen.cards["end"][1].text()
        assert "العملاء" in screen.cheques_label.text()
        # عميل مالوش حركة في الفترة ← سطر بيقول كده وتاريخ آخر حركة
        screen.customer_edit.set_value(env["other"])
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 3, 31))
        assert screen.result["lines"] == 0 and screen.result["last_move"] == D(2026, 4, 25)
        assert "مفيش حركة" in screen.count_label.text() and "25-04-2026" in screen.count_label.text()
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        screen.customer_edit.set_value(cus)
        assert screen.table.isColumnHidden(1)                          # عميل واحد ← من غير عمود «العميل»
        headers = [h for h in headers if h != "العميل"]
        res = screen.result
        assert res["end"] == END and screen.cards["end"][0].text() == "1,529.80"
        assert screen.cards["prev"][0].text() == "1,000.00" and "عليه" in screen.cards["end"][1].text()
        assert "1" in screen.title_label.text() and "شركة النور للمقاولات" in screen.title_label.text()
        assert "حد الائتمان" in screen.info_label.text() and "31%" in screen.info_label.text()
        assert screen.cheques_label.isVisibleTo(screen) and "200.00" in screen.cheques_label.text()
        assert [screen.currency_combo.itemData(i) for i in range(screen.currency_combo.count())] == [None, "EGP",
                                                                                                      "USD"]
        assert [screen.project_combo.itemText(i) for i in range(screen.project_combo.count())] == [
            "كل الأوامر", "PRJ-A — توريد كابلات البرج"]
        rows = screen.table.rows
        assert [r["kind"] for r in rows] == ["prev"] + ["line"] * 11 + ["total", "end"]
        assert screen.table.item(1, 5).text() == "PRJ-A" and screen.table.item(1, 6).text() == "1,254.00"
        assert screen.table.item(1, 8).text() == "2,254.00" and screen.table.columnSpan(0, 0) == 6
        assert screen.type_table.horizontalHeaderItem(2).text() == "عليه"
        # أمر التوريد · العملة
        screen.project_combo.setCurrentIndex(1)
        assert screen.filters()["project_id"] == env["prj"] and "PRJ-A" in screen.title_label.text()
        screen.project_combo.setCurrentIndex(0)
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("USD"))
        assert screen.cards["end"][0].text() == "485.00" and "USD" in screen.title_label.text()
        screen.currency_combo.setCurrentIndex(0)
        # المسودات · البحث
        screen.drafts_check.setChecked(True)
        assert screen.result["end"] == END + 7777 and "شامل المسودات" in screen.summary_label.text()
        screen.drafts_check.setChecked(False)
        screen.find_edit.setText("خصم مسموح")
        screen.run()
        assert len([r for r in screen.table.rows if r["kind"] == "line"]) == 1 and "(فلتر)" in screen.count_label.text()
        screen.find_edit.clear()
        # دبل كليك ← القيد اليدوي
        line = next(r for r, row in enumerate(screen.table.rows) if row.get("entry_id") == e["DISC"])
        screen._on_double_click(line, 0)
        assert opened == [("journal_entries", None), ("load", e["DISC"])]
        # التصدير
        target = tmp_path / "customer.xlsx"
        monkeypatch.setattr("app.ui.screens.cash_statement_screen.QFileDialog.getSaveFileName",
                            lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        assert target.exists() and "اتصدّر" in env["shown"][-1]
        from openpyxl import load_workbook

        ws = load_workbook(target).active
        assert [c.value for c in ws[1]] == headers
    finally:
        screen.close()
        screen.deleteLater()


def test_detail_screen(env, monkeypatch, tmp_path):
    cus = env["cus"]
    screen = make_screen(env, detail=True)
    try:
        headers = [screen.table.horizontalHeaderItem(c).text().replace("\n", " ")
                   for c in range(screen.table.columnCount())]
        assert headers == ["التاريخ", "العميل", "نوع العملية", "البيان", "الكمية", "السعر", "القيمة",
                           "تحصيل نقدي", "تحصيل بشيك / بنك", "الرصيد التراكمي"]
        assert screen.result["is_all"] and not screen.table.isColumnHidden(1)          # بتفتح على كل العملاء
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        assert screen.cards["end"][0].text() == "2,528.80"
        screen.customer_edit.set_value(cus)
        headers.remove("العميل")
        assert [k for k in screen.cards] == ["prev", "value", "cash", "bank", "end"]
        assert screen.cards["end"][0].text() == "1,529.80" and screen.cards["cash"][0].text() == "709.20"
        assert screen.cards["bank"][0].text() == "500.00" and screen.cards["value"][0].text() == "1,739.00"
        t = screen.table
        assert [t.item(1, c).text() for c in (3, 4, 5, 6, 9)] == ["كابل نحاس 4×16", "10", "100.00", "1,000.00",
                                                                 "2,000.00"]
        assert t.item(4, 3).text() == "خصم" and t.item(4, 6).text().endswith("-100.00")
        bounced = next(r for r, row in enumerate(t.rows) if row.get("bank") == -300)
        assert t.item(bounced, 8).text().endswith("-300.00")
        total = next(r for r, row in enumerate(t.rows) if row["kind"] == "total")
        assert [t.item(total, c).text() for c in (6, 7, 8)] == ["1,739.00", "709.20", "500.00"]
        assert t.item(t.rowCount() - 1, 9).text() == "1,529.80"
        target = tmp_path / "detail.xlsx"
        monkeypatch.setattr("app.ui.screens.cash_statement_screen.QFileDialog.getSaveFileName",
                            lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        from openpyxl import load_workbook

        assert [c.value for c in load_workbook(target).active[1]] == headers
    finally:
        screen.close()
        screen.deleteLater()



@pytest.mark.parametrize("detail", [False, True])
def test_screen_columns(env, monkeypatch, tmp_path, detail):
    """«⚙ الأعمدة» في الإجمالي والتفصيلي — وكل تقرير ليه اختياره لوحده (مفتاح حفظ مختلف)."""
    from tests.helpers import check_column_chooser

    screen = make_screen(env, detail=detail)
    try:
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))

        def again():
            s = make_screen(env, detail=detail)
            s.from_edit.setDate(s.from_edit.date().__class__(2026, 1, 1))
            s.to_edit.setDate(s.to_edit.date().__class__(2026, 12, 31))
            return s

        check_column_chooser(screen, again, env["cus"], "customer_name", tmp_path, monkeypatch)
        screen.column_actions["doc_type_name"].setChecked(False)
        other = make_screen(env, detail=not detail)                     # التقرير التاني مالوش دعوة
        try:
            assert other.pref_key == ("customer_statement_detail" if not detail else "customer_statement") + ".columns"
            assert other.visible_keys == [k for k, _t in other.COLUMNS]
        finally:
            other.close()
            other.deleteLater()
    finally:
        screen.close()
        screen.deleteLater()

def test_currency_without_moves_says_so(env):
    """فلتر «الكل» فيه كل العملات المتسجّلة ← اللي مالهاش حركة رسالتها عن العملة دي بس."""
    screen = make_screen(env)
    try:
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("EUR"))
        assert screen.currency_combo.currentData() == "EUR" and screen.result["lines"] == 0
        assert "مفيش حركات مترحّلة بعملة EUR" in screen.count_label.text()
        assert screen.result["end"] == 0 and env["shown"] == []
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("detail", [False, True])
def test_screen_shows_200_lines_a_page(env, monkeypatch, tmp_path, detail):
    """الشاشة 200 سطر في الصفحة، والإجماليات والتصدير على كل السطور (2026-12-22) — لطرف واحد وللكل."""
    from app.ui.screens import cash_statement_screen
    from tests.helpers import check_screen_pages

    entry(env["db"], "2026-08-01", "قيد بسطور كتير", [("1103", 1, 0, env["cus"])] * 205 + [("4101", 0, 205)])
    screen = make_screen(env, detail)
    try:
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        for target in (env["cus"], 0):
            screen.customer_edit.set_value(target)
            check_screen_pages(screen, cash_statement_screen, monkeypatch, tmp_path)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.customer_statement.view"})
    screen = make_screen(env)
    try:
        screen.customer_edit.set_value(env["cus"])
        assert screen.result is not None and not screen.export_button.isEnabled()
    finally:
        screen.close()
        screen.deleteLater()


def test_menu_and_registry(env):
    from app.services import navigation_service as nav
    from app.services import permission_registry as reg
    from app.ui.screen_registry import SCREEN_FACTORIES

    for code, title in (("customer_statement", "كشف حساب عميل إجمالي"),
                        ("customer_statement_detail", "كشف حساب عميل تفصيلي")):
        target = reg.find_target("rep", code)
        assert target.kind == "report" and target.action_codes() == ("view", "export")
        assert code in SCREEN_FACTORIES
        item = nav.find_item(nav.menu_tree(SESSION.can), code)
        assert item is not None and item["module"] == "rep" and item["title"] == title


@pytest.mark.parametrize("detail", [False, True])
def test_customer_print_preview_filters_and_save(env, monkeypatch, tmp_path, detail):
    from PySide6.QtWidgets import QFileDialog
    from app.printing import party_statement
    from app.services.company_service import CompanyService
    from tests.helpers import intercept_statement_preview

    CompanyService(env["db"]).seed_logo()
    monkeypatch.setattr("app.ui.screens.cash_statement_screen.PAGE_SIZE", 2)
    path = tmp_path / "customer.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_kw: (str(path), ""))
    calls, previews = [], []
    original = party_statement.text

    def trace(pdf, x, y, value, *args, **kwargs):
        calls.append(value)
        return original(pdf, x, y, value, *args, **kwargs)

    def save(dialog):
        previews.append(dialog.data)
        dialog.save_pdf()

    intercept_statement_preview(monkeypatch, save)
    monkeypatch.setattr(party_statement, "text", trace)
    screen = make_screen(env, detail)

    def issue():
        calls.clear()
        before = len(previews)
        screen.print_button.click()
        assert len(previews) == before + 1, env["shown"]
        assert path.read_bytes() == previews[-1] and previews[-1].startswith(b"%PDF-")
        assert screen.TITLE in calls and "البيان" in calls
        assert f"{screen.result['end']:,.2f}" in calls
        return " ".join(calls)

    try:
        assert screen.print_button.isVisibleTo(screen) and screen.print_button.isEnabled()
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        issue()
        assert "العميل" in calls and "2,528.80" in calls
        screen.customer_edit.set_value(env["cus"])
        assert screen.result["pages"] > 1
        screen._go_page(2)
        output = issue()
        assert "العميل" not in calls and "1,529.80" in calls
        assert "حد الائتمان" in screen.info_label.text() and "31%" in screen.info_label.text()
        assert "10377" in screen.cheques_label.text()
        # رقم الشيك بيظهر في بيان الحركة في الكشفين، والملاحظة بعد الإجمالي تخص الإجمالي فقط.
        assert "10377" in output
        notes = " ".join(calls[next(i for i, s in enumerate(calls) if s.startswith("إجمالي")) + 1:])
        assert ("10377" in notes) == (not detail)
        assert ("205.20" in notes) == detail
        assert "1,729.80" not in output and "5,000.00" not in output and "31%" not in output
        assert not any("حد الائتمان" in v or "الرصيد + الشيكات" in v for v in calls)
        assert "رقم المستند" in calls and "INV-2026" in output
        assert "USD" in output
        if detail:
            assert all(x in calls for x in ("-300.00", "-100.00", "154.00", "25.20",
                                             "709.20", "500.00", "1,739.00", "2,254.00", "180.00", "10"))
            assert "تحصيل بشيك / بنك" in calls
        else:
            assert all(x in calls for x in ("1,254.00", "205.20", "2,254.00", "عليه (مدين)", "له (دائن)"))
        screen.project_combo.setCurrentIndex(1)
        output = issue()
        assert "PRJ-A" in output and "USD" not in output
        screen.project_combo.setCurrentIndex(0)
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("USD"))
        output = issue()
        assert "USD" in output and "485.00" in calls and "INV-2026" not in output
        screen.currency_combo.setCurrentIndex(0)
        screen.set_column_visible("doc_type_name", False)
        screen.drafts_check.setChecked(True)
        output = issue()
        assert "7,777.00" in calls and "9,306.80" in calls
        assert ("رقم المستند" in calls) == (not detail)
        screen.drafts_check.setChecked(False)
        screen.type_combo.setCurrentIndex(screen.type_combo.findData("manual"))
        screen.find_edit.setText("خصم مسموح")
        screen.run()
        output = issue()
        assert "4.00" in calls and "1,529.80" in calls and "INV-2026" not in output
        screen.find_edit.setText("لا توجد هذه الحركة")
        screen.run()
        issue()
        assert "لا توجد حركات مطابقة" in calls and "1,529.80" in calls
        assert not env["shown"]
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("detail", [False, True])
def test_customer_print_permissions_are_independent(env, detail):
    uid = one(env["db"], "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    prefix = "rep.customer_statement"
    current, other = (prefix + "_detail", prefix) if detail else (prefix, prefix + "_detail")
    SESSION.start({"id": uid, "username": "clerk", "is_admin": False, "full_access": False},
                  {current + ".view", other + ".view", other + ".export"})
    screen = make_screen(env, detail)
    try:
        assert not screen.print_button.isEnabled()
        screen._make_preview = lambda *_a: pytest.fail("Missing export permission")
        screen.preview_report()
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("detail", [False, True])
def test_customer_print_split_and_carry(env, detail, monkeypatch, tmp_path):
    from PySide6.QtGui import QPdfWriter
    from PySide6.QtPdf import QPdfDocument
    from app.printing import party_statement
    from app.printing.header import CompanyLogo
    from app.services.company_service import CompanyService
    from app.ui.common.report_preview import ReportPreview, print_document

    company = CompanyService(env["db"])
    company.seed_logo()
    service = env["detail" if detail else "service"]
    result = service.statement(env["cus"], Y0, Y1, page_size=None)
    data_rows = lines_of(result)
    payment = next(r for r in data_rows if r["source_type"] == "customer_receipt")
    payment["description"] = " ".join(f"تسوية حركة رقم REF-{i:03d}" for i in range(120)) + " " + "XYZ" * 150
    calls, logos = {}, []
    render_text, draw = party_statement.text, CompanyLogo.draw

    def capture(pdf, x, y, value, *args, **kwargs):
        calls.setdefault(pdf.getPageNumber(), []).append((x, y, value))
        return render_text(pdf, x, y, value, *args, **kwargs)

    def logo(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        return draw(self, pdf, *args)

    monkeypatch.setattr(party_statement, "text", capture)
    monkeypatch.setattr(CompanyLogo, "draw", logo)
    screen = make_screen(env, detail)
    screen.customer_edit.set_value(env["cus"])
    pdf_bytes = screen.render_pdf(result, company, screen.shown_columns(), detail=detail, cards=screen.CARDS)
    dialog = ReportPreview(screen, screen.TITLE, pdf_bytes)
    try:
        document = dialog.document
        assert document.pageCount() >= 3
        assert logos == list(range(1, document.pageCount() + 1))
        assert b"ArialMT" in pdf_bytes and b"Arial-BoldMT" in pdf_bytes
        assert b"Tahoma" not in pdf_bytes and b"Helvetica" not in pdf_bytes
        expected = [f"{r['balance']:,.2f}" for r in data_rows] + [f"{result['end']:,.2f}"]
        printed_balances = []
        carry = f"{result['prev']:,.2f}"
        for page, cells in calls.items():
            size = document.pagePointSize(page - 1)
            assert size.width() > size.height()
            assert all(10 < y < party_statement.H - 10 for _, y, _ in cells)
            assert all(any(s == label for _, _, s in cells) for label in (screen.TITLE, "رقم المستند", "البيان"))
            label = "رصيد أول المدة" if page == 1 else "رصيد منقول من الصفحة السابقة"
            row_y = min(y for x, y, s in cells if s == label)
            assert any(y == row_y and value == carry for x, y, value in cells)
            for x, y, value in cells:
                if x < 140 and 32 < y < row_y and value[-1:].isdigit():
                    printed_balances.append(value)
                    carry = value
        assert printed_balances == expected
        strings = [s for cells in calls.values() for x, y, s in cells]
        assert all(" ".join(strings).count(f"REF-{i:03d}") == 1 for i in range(120))
        # إعادة تركيب الكلمة من خلايا البيان فقط، من غير عناوين الصفحات المتكررة.
        assert "".join(s for s in strings if set(s) <= set("XYZ")) == "XYZ" * 150
        assert strings.count(payment["doc_no"]) == 1
        assert sum(s.startswith("إجمالي") for s in strings) == 1
        assert not any("توقيع" in s or "تجريبية" in s for s in strings)
        target = tmp_path / "printed.pdf"
        writer = QPdfWriter(str(target))
        writer.setResolution(144)
        print_document(document, writer)
        del writer
        printed = QPdfDocument(screen)
        printed.load(str(target))
        assert printed.pageCount() == document.pageCount()
        assert all(printed.pagePointSize(i).width() > printed.pagePointSize(i).height()
                   for i in range(printed.pageCount()))
        printed.close()
    finally:
        dialog.close()
        screen.close()
        screen.deleteLater()
