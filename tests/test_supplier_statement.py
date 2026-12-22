"""اختبارات «🏭 كشف حساب مورد إجمالي» و«🏭 كشف حساب مورد تفصيلي» (المرحلة 12 — «زي تصميم كشف حساب عميل»):
الرصيد السابق · الرصيد الجاري · له / عليه (حساب الموردين دائن ← الرصيد المستحق للمورد موجب) · أمر التوريد (عمود
وفلتر) · العملة (حركات المورد بالعملة دي بس + إعادة التقييم) · المسودات · نوع المستند والبحث · الصفحات · الشيكات
الصادرة اللي لسه ماتصرفتش · بيانات المورد · التفصيلي (أصناف فاتورة الشراء و«ض.ق.م» و«خصم» · المرتجع في «سداد
نقدي» · سند الصرف نقدي / بنك · الشيكات الصادرة والملغي بالسالب · شيك عميل متظهّر للمورد · الخصم المكتسب) ·
**الرصيد في الإجمالي = التفصيلي = دفتر الأستاذ** · كل الموردين = مجموع الموردين · الصلاحيات · جهاز تاني بيرحّل ·
الشاشتين والقايمة.

البيانات (كلها وهمية) — المورد «SUB-001» شركة الدلتا للكابلات:
* 2025-12-20 قيد يدوي له 1,000 (رصيد سابق — علينا).
* 02-01 فاتورة شراء PUR (أمر التوريد PRJ-S): كابل 10 × 100 خصم 10% + لمبة 5 × 40 · ض.ق.م 14% = 1,254.
* 02-10 سند صرف نقدي 500 · 02-15 مرتجع 2 كابل (90 + 14%) = 205.20 (نفس أمر التوريد).
* 03-01 شيك صادر 300 ← 03-10 اتلغى · 03-15 سند صرف بنكي 300 · 03-20 خصم مكتسب (يدوي) 4 ·
  03-28 شيك عميل 150 متظهّر للمورد.
* 04-01 شيك صادر 200 (لسه ماتصرفش) · 04-15 مسودة 7,777 · 04-20 قيد يدوي بالدولار 10 × 48.5 = 485 ·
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
from app.services.errors import BusinessError, PermissionDenied
from app.services.fx_revaluation_service import FxRevaluationService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.purchase_return_service import PurchaseReturnService
from app.services.statement_service import StatementService
from app.services.supplier_statement_service import SupplierDetailStatementService, SupplierStatementService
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
    group = one(db, "SELECT group_id FROM party.suppliers WHERE seq = 0")
    sup = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code, payment_terms_days, mobile) "
                  "VALUES (1, 'شركة الدلتا للكابلات', %s, 'EGP', 45, '0100 000 0009') RETURNING id", group)
    other = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                    "VALUES (2, 'مؤسسة النيل للتوريدات', %s, 'EGP') RETURNING id", group)
    cgroup = one(db, "SELECT id FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
    cus = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                  "VALUES ('1', 'عميل الشيك المتظهّر', %s, 'EGP') RETURNING id", cgroup)
    center = one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    prj = one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code) "
                  "VALUES ('PRJ-S', 'توريدات مشروع البرج', %s, 'EGP') RETURNING id", center)
    vat14 = one(db, "SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
    main = one(db, "SELECT id FROM inv.warehouses WHERE is_default")
    cable, lamp = item(db, "كابل نحاس 4×16"), item(db, "لمبة LED 18 وات")
    box = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")
    bank_acc = one(db, "SELECT id FROM cash.bank_accounts WHERE code = 'BNK-001-01'")
    box_code = one(db, "SELECT a.code FROM cash.treasuries t JOIN acc.accounts a ON a.id = t.account_id "
                       "WHERE t.id = %s", box)
    bank_code = one(db, "SELECT a.code FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id "
                        "WHERE b.id = %s", bank_acc)
    e: dict[str, int] = {}
    entry(db, "2025-12-01", "رأس مال في الخزنة والبنك", [(box_code, 50000, 0), (bank_code, 50000, 0),
                                                        ("4101", 0, 100000)])
    e["OLD"] = entry(db, "2025-12-20", "رصيد قديم", [("1105", 1000, 0), ("2101", 0, 1000, sup)])
    purch = PurchaseInvoiceService(db)
    inv = purch.save_draft(None, {
        "invoice_date": D(2026, 2, 1), "supplier_id": sup, "warehouse_id": main, "currency_code": "EGP",
        "due_date": D(2026, 3, 18), "project_id": prj,
        "lines": [{"item_id": cable, "qty": "10", "unit_price": "100", "discount_pct": "10", "tax_code_id": vat14},
                  {"item_id": lamp, "qty": "5", "unit_price": "40", "tax_code_id": vat14}]}, post=True)
    inv_lines = purch.get_invoice(inv)["lines"]
    pv = VoucherService("payment", db)
    pv.save_draft(None, {"voucher_date": D(2026, 2, 10), "party_id": sup, "source_kind": "treasury",
                         "treasury_id": box, "amount": "500", "description": "سداد نقدي"}, post=True)
    ret = PurchaseReturnService(db).save_draft(None, {
        "return_date": D(2026, 2, 15), "supplier_id": sup, "warehouse_id": main, "currency_code": "EGP",
        "project_id": prj, "lines": [{"source_line_id": inv_lines[0]["id"], "qty": "2"}]}, post=True)
    cout = ChequeService("out", db)
    chq = cout.save_draft(None, cheque(sup, bank_acc, "0012001", "300", D(2026, 3, 1)), post=True)
    cout.do_step(chq, "cancel", D(2026, 3, 10))
    pv.save_draft(None, {"voucher_date": D(2026, 3, 15), "party_id": sup, "source_kind": "bank",
                         "bank_account_id": bank_acc, "amount": "300", "description": "تحويل بنكي بدل الشيك"},
                  post=True)
    e["DISC"] = entry(db, "2026-03-20", "خصم مكتسب — تسوية فرق", [("2101", 4, 0, sup), ("4302", 0, 4)])
    cin = ChequeService("in", db)
    chq_in = cin.save_draft(None, {"cheque_date": D(2026, 3, 25), "due_date": D(2026, 5, 25), "party_id": cus,
                                   "cheque_no": "55501",
                                   "drawer_bank_id": one(db, "SELECT id FROM cash.banks WHERE code = 'BNK-001'"),
                                   "amount": "150", "description": "شيك عميل"}, post=True)
    cin.do_step(chq_in, "endorse", D(2026, 3, 28), supplier_id=sup)
    chq2 = cout.save_draft(None, cheque(sup, bank_acc, "0012002", "200", D(2026, 4, 1), due=D(2026, 8, 20)),
                           post=True)
    e["DRAFT"] = entry(db, "2026-04-15", "مسودة على المورد", [("1105", 7777, 0), ("2101", 0, 7777, sup)],
                       post=False)
    e["USD"] = entry(db, "2026-04-20", "شراء بالدولار", [("1105", 485, 0), ("2101", 0, 485, sup, ("USD", "48.5", 10))])
    entry(db, "2026-04-25", "مورد تاني", [("1105", 999, 0), ("2101", 0, 999, other)])
    fx = FxRevaluationService(db)
    run = fx.save_draft(D(2026, 4, 1), {"USD": "50"})
    fx.post(run, fx.get_run(run)["row_version"])
    yield {"db": db, "shown": shown, "service": SupplierStatementService(db),
           "detail": SupplierDetailStatementService(db), "sup": sup, "other": other, "prj": prj, "e": e,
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


def cheque(sup, bank_acc, no, amount, d, due=None):
    return {"cheque_date": d, "due_date": due or d + dt.timedelta(days=30), "party_id": sup, "cheque_no": no,
            "bank_account_id": bank_acc, "amount": amount, "description": f"شيك {no}"}


def entry(db, d, desc, lines, post=True):
    """قيد يدوي بالـ SQL — السطر: (حساب، مدين، دائن، [المورد]، [(عملة، سعر، مبلغ)])."""
    year = one(db, "SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date", d)
    eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, %s, %s) "
                  "RETURNING id", d, year, desc)
    for n, line in enumerate(lines, start=1):
        code, dr, cr, *rest = line
        party = rest[0] if rest else None
        cur, rate, fc = rest[1] if len(rest) > 1 else (None, None, None)
        db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, supplier_id, "
                   "currency_code, fx_rate, amount_fc) VALUES (%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), "
                   "%s, %s, %s, %s, %s, %s)", [eid, n, code, dr, cr, party, cur, rate, fc])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def lines_of(res):
    return [r for r in res["rows"] if r["kind"] == "line"]


def ledger_end(db, sup, date_to=Y1):
    """رصيد المورد في دفتر الأستاذ (من «كشف الحساب ودفتر الأستاذ» — المدين − الدائن: السالب = «دائن» = علينا)."""
    return StatementService(db).statement("supplier", sup, Y0, date_to)["end"]


# ---- الإجمالي ------------------------------------------------------------------
END = D_("1000") + D_("1254") - 500 - D_("205.20") - 300 + 300 - 300 - 4 - 150 - 200 + 485 + 15 - 15   # 1,379.80
CREDIT = D_("1254") + 300 + 485 + 15                                    # له: فاتورة · إلغاء الشيك · دولار · تقييم
DEBIT = D_("500") + D_("205.20") + 300 + 300 + 4 + 150 + 200 + 15       # عليه: سداد · مرتجع · شيكات · خصم · عكس


def test_statement_prev_running_credit_debit(env):
    db, service, sup = env["db"], env["service"], env["sup"]
    res = service.statement(sup, Y0, Y1)
    assert res["prev"] == 1000 and res["end"] == END == D_("1379.80")
    assert res["credit"] == CREDIT and res["debit"] == DEBIT
    assert res["end"] == -ledger_end(db, sup)                     # = «1,379.80 دائن» في دفتر الأستاذ
    ls = lines_of(res)
    assert [r["source_type"] for r in ls] == ["purchase_invoice", "supplier_payment", "purchase_return", "cheque_out",
                                             "cheque_out", "supplier_payment", "manual", "cheque_in", "cheque_out",
                                             "manual", "fx_revaluation", "fx_revaluation_rev"]
    assert ls[0]["credit"] == D_("1254") and ls[0]["balance"] == D_("2254") and ls[0]["project_code"] == "PRJ-S"
    assert ls[0]["doc_no"].startswith("PUR-2026") and ls[0]["doc_type_name"] == "فاتورة شراء"
    assert ls[1]["debit"] == 500 and ls[1]["balance"] == D_("1754") and ls[1]["project_code"] == ""
    assert ls[-1]["balance"] == END and ls[0]["supplier_name"] == "شركة الدلتا للكابلات"
    assert "10.00 USD × 48.5" in ls[9]["description"]
    assert [r["kind"] for r in res["rows"]] == ["prev"] + ["line"] * 12 + ["total", "end"]
    # بيانات المورد والشيكات الصادرة اللي لسه ماتصرفتش
    assert res["supplier"]["code"] == "SUB-001" and res["supplier"]["group_name"] and res["supplier_id"] == sup
    assert res["holder"]["payment_terms_days"] == 45 and res["credit_used"] is None
    assert [c["cheque_no"] for c in res["cheques"]] == ["0012002"] and res["cheques_total"] == 200
    assert res["cheques"][0]["status_name"] == "لسه ماتصرفش" and res["cheques"][0]["bank_name"]
    # من مارس ← الرصيد السابق = كل اللي قبله
    mar = service.statement(sup, D(2026, 3, 1), Y1)
    assert mar["prev"] == D_("1000") + D_("1254") - 500 - D_("205.20") and mar["end"] == END
    assert mar["prev"] == -ledger_end(db, sup, D(2026, 2, 28))
    with pytest.raises(BusinessError, match="مش موجود"):
        service.statement(99999, Y0, Y1)
    # مورد تاني مالوش دعوة
    assert service.statement(env["other"], Y0, Y1)["end"] == 999


def test_project_and_currency_filters(env):
    service, sup = env["service"], env["sup"]
    assert service.currencies(sup) == ["EGP", "USD"]
    assert [p["code"] for p in service.projects(sup)] == ["PRJ-S"]
    # أمر التوريد: الفاتورة والمرتجع
    prj = service.statement(sup, Y0, Y1, project_id=env["prj"])
    assert [r["source_type"] for r in lines_of(prj)] == ["purchase_invoice", "purchase_return"]
    assert {r["project_code"] for r in lines_of(prj)} == {"PRJ-S"} and prj["prev"] == 0
    assert prj["end"] == D_("1254") - D_("205.20") and prj["project_id"] == env["prj"]
    # العملة: الدولار بس (القيد بالدولار + إعادة التقييم وعكسها) — الأرقام بالجنيه
    usd = service.statement(sup, Y0, Y1, currency="USD")
    assert [r["source_type"] for r in lines_of(usd)] == ["manual", "fx_revaluation", "fx_revaluation_rev"]
    assert usd["prev"] == 0 and usd["end"] == 485 and usd["currency"] == "USD"
    egp = service.statement(sup, Y0, Y1, currency="EGP")
    assert egp["end"] + usd["end"] == END and egp["prev"] == 1000


def test_drafts_types_search_paging(env):
    service, sup = env["service"], env["sup"]
    res = service.statement(sup, Y0, Y1, include_drafts=True)
    draft = [r for r in lines_of(res) if r["is_draft"]]
    assert len(draft) == 1 and draft[0]["credit"] == 7777 and res["end"] == END + 7777
    types = {t["source_type"]: t for t in service.statement(sup, Y0, Y1)["by_type"]}
    assert types["cheque_out"]["lines"] == 3 and types["cheque_out"]["debit"] == 500
    assert types["cheque_out"]["credit"] == 300
    found = service.statement(sup, Y0, Y1, search="خصم مكتسب")
    assert len(lines_of(found)) == 1 and lines_of(found)[0]["debit"] == 4 and found["end"] == END
    assert len(lines_of(service.statement(sup, Y0, Y1, search="PRJ-S"))) == 2            # بأمر التوريد
    assert len(lines_of(service.statement(sup, Y0, Y1, source_type="cheque_out"))) == 3
    p2 = service.statement(sup, Y0, Y1, page=2, page_size=5)
    assert p2["pages"] == 3 and p2["rows"][0]["kind"] == "carry"
    assert p2["rows"][0]["balance"] == lines_of(service.statement(sup, Y0, Y1))[4]["balance"]


# ---- التفصيلي ------------------------------------------------------------------
def test_detail_columns_items_and_balance(env):
    detail, sup = env["detail"], env["sup"]
    res = detail.statement(sup, Y0, Y1)
    rows = lines_of(res)
    inv = [r for r in rows if r["source_type"] == "purchase_invoice"]
    assert [(r["description"], r["qty"], r["price"], r["value"]) for r in inv] == [
        ("كابل نحاس 4×16", 10, 100, 1000), ("لمبة LED 18 وات", 5, 40, 200), ("ض.ق.م", None, None, D_("154")),
        ("خصم", None, None, -100)]
    assert inv[0]["balance"] == 2000 and inv[-1]["balance"] == D_("2254") and inv[0]["first"] and not inv[1]["first"]
    ret = [r for r in rows if r["source_type"] == "purchase_return"]
    assert [(r["description"], r["qty"], r["price"], r["cash"], r["value"]) for r in ret] == [
        ("كابل نحاس 4×16", 2, 90, 180, 0), ("ض.ق.م", None, None, D_("25.20"), 0)]
    pv = [r for r in rows if r["source_type"] == "supplier_payment"]
    assert [(r["cash"], r["bank"]) for r in pv] == [(500, 0), (0, 300)]                  # نقدي · تحويل بنكي
    chq = [r["bank"] for r in rows if r["source_type"] in ("cheque_out", "cheque_in")]
    assert chq == [300, -300, 150, 200]                            # الملغي بالسالب · شيك العميل المتظهّر
    disc = next(r for r in rows if r["entry_id"] == env["e"]["DISC"])
    assert disc["cash"] == 4 and disc["value"] == 0                                       # الخصم المكتسب
    assert res["value"] == D_("1254") + 485 + 15 - 15 and res["cash"] == D_("500") + D_("205.20") + 4
    assert res["bank"] == 300 - 300 + 300 + 150 + 200
    assert res["prev"] + res["value"] - res["cash"] - res["bank"] == res["end"] == END
    assert rows[-1]["balance"] == END and res["rows"][-1]["balance"] == END
    total = res["rows"][-2]
    assert total["kind"] == "total" and (total["value"], total["cash"], total["bank"]) == (
        res["value"], res["cash"], res["bank"])


@pytest.mark.parametrize("filters", [
    {}, {"currency": "USD"}, {"currency": "EGP"}, {"include_drafts": True}, {"date_from": D(2026, 3, 1)},
    {"date_to": D(2026, 2, 28)}, {"search": "PRJ"}, {"source_type": "cheque_out"}, {"project_id": "prj"}])
@pytest.mark.parametrize("who", ["sup", None])
def test_balance_same_in_both_and_ledger(env, filters, who):
    """الشرط الأساسي: رصيد المورد (أو كل الموردين) في الإجمالي = في التفصيلي (بنفس الفلاتر) = دفتر الأستاذ."""
    db = env["db"]
    sid = env[who] if who else None
    kw = dict(filters)
    if kw.get("project_id") == "prj":
        kw["project_id"] = env["prj"]
    f, t = kw.pop("date_from", Y0), kw.pop("date_to", Y1)
    agg = env["service"].statement(sid, f, t, **kw)
    det = env["detail"].statement(sid, f, t, **kw)
    assert (agg["prev"], agg["end"]) == (det["prev"], det["end"])
    assert det["prev"] + det["value"] - det["cash"] - det["bank"] == det["end"]
    assert agg["prev"] + agg["credit"] - agg["debit"] == agg["end"]
    # الرصيد التراكمي على آخر سطر من كل مستند = الرصيد بعد نفس السطر في الإجمالي
    agg_bal = {r["entry_id"]: r["balance"] for r in lines_of(agg)}
    det_bal = {r["entry_id"]: r["balance"] for r in lines_of(det)}
    assert agg_bal == det_bal
    if not kw:
        ids = [sid] if sid else [env["sup"], env["other"]]
        assert agg["end"] == -sum(ledger_end(db, s, t) for s in ids)
        assert agg["prev"] == (-sum(ledger_end(db, s, f - dt.timedelta(days=1)) for s in ids) if f > Y0 else 1000)
        if sid is None:                                          # كل الموردين = مجموع الموردين
            assert agg["end"] == sum(env["service"].statement(s, f, t)["end"] for s in ids)


def test_detail_paging_and_reconcile_row(env):
    detail, sup = env["detail"], env["sup"]
    p1 = detail.statement(sup, Y0, Y1, page=1, page_size=3)
    p2 = detail.statement(sup, Y0, Y1, page=2, page_size=3)
    assert p1["pages"] == 4 and p2["rows"][0]["kind"] == "carry"
    assert p2["rows"][0]["balance"] == lines_of(p1)[-1]["balance"]
    assert all(r["description"] != "فرق (مش في الأصناف)" for r in lines_of(detail.statement(sup, Y0, Y1)))


def test_detail_reconcile_row(env, monkeypatch):
    """أصناف المستند مش مكمّلة مبلغه (مثلاً منقول من الأكسس من غير أصناف) ← سطر «فرق» والرصيد زي ما هو."""
    detail, sup = env["detail"], env["sup"]
    real = detail.repository.invoice_items
    monkeypatch.setattr(detail.repository, "invoice_items",
                        lambda ids, cur=None, ex=None: [r for r in real(ids, cur, ex) if r["line_no"] == 1])
    inv = [r for r in lines_of(detail.statement(sup, Y0, Y1)) if r["source_type"] == "purchase_invoice"]
    assert [(r["description"], r["value"]) for r in inv] == [
        ("كابل نحاس 4×16", 1000), ("ض.ق.م", 126), ("خصم", -100), ("فرق (مش في الأصناف)", 228)]
    assert inv[-1]["balance"] == D_("2254")
    monkeypatch.setattr(detail.repository, "invoice_items", lambda ids, cur=None, ex=None: [])
    inv = [r for r in lines_of(detail.statement(sup, Y0, Y1)) if r["source_type"] == "purchase_invoice"]
    assert len(inv) == 1 and inv[0]["value"] == D_("1254") and inv[0]["balance"] == D_("2254")


def test_permissions(env):
    db, sup = env["db"], env["sup"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)

    def as_user(perms):
        SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False}, set(perms))

    as_user({"rep.customer_statement.view", "rep.customer_statement_detail.view", "party.suppliers.view",
             "acc.account_statement.view"})
    for call in (lambda: env["service"].statement(sup, Y0, Y1), lambda: env["service"].suppliers(),
                 lambda: env["detail"].statement(sup, Y0, Y1)):
        with pytest.raises(PermissionDenied):
            call()
    as_user({"rep.supplier_statement.view"})
    assert env["service"].statement(sup, Y0, Y1)["end"] == END
    with pytest.raises(PermissionDenied):                         # التفصيلي بصلاحيته لوحده
        env["detail"].statement(sup, Y0, Y1)
    as_user({"rep.supplier_statement_detail.view"})
    assert env["detail"].statement(sup, Y0, Y1)["end"] == END
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.supplier_statement%%'")}
    assert codes == {"rep.supplier_statement.view", "rep.supplier_statement.export",
                     "rep.supplier_statement_detail.view", "rep.supplier_statement_detail.export"}


def test_other_device_posts_meanwhile(env, monkeypatch):
    """جهاز تاني بيرحّل وإحنا بنقرا: الكشف متطابق مع نفسه (لقطة واحدة) ومابيقفلش على التاني."""
    db, sup = env["db"], env["sup"]
    other = Database(db.settings)
    try:
        service = SupplierDetailStatementService(db)
        real = service.repository.previous_balance
        posted: list[int] = []

        def prev_then_post(*args, **kwargs):
            value = real(*args, **kwargs)
            if not posted:
                posted.append(entry(other, "2026-05-10", "من جهاز تاني", [("1105", 250, 0), ("2101", 0, 250, sup)]))
            return value

        monkeypatch.setattr(service.repository, "previous_balance", prev_then_post)
        res = service.statement(sup, Y0, Y1)
        assert posted and res["end"] == END and res["value"] == D_("1254") + 485
        monkeypatch.setattr(service.repository, "previous_balance", real)
        assert service.statement(sup, Y0, Y1)["end"] == END + 250
    finally:
        other.close()


def test_default_period(env):
    """آخر شهرين: من أول الشهر اللي فات لحد آخر الشهر ده (زي كشف العميل)."""
    assert env["service"].default_period(D(2026, 5, 3)) == (D(2026, 4, 1), D(2026, 5, 31))
    assert env["detail"].default_period(D(2027, 1, 15)) == (D(2026, 12, 1), D(2027, 1, 31))


# ---- كل الموردين (المورد مش شرط) ---------------------------------------------------
ALL_END = END + 999                                       # + المورد التاني


def test_all_suppliers(env):
    db, service, detail, sup, other = env["db"], env["service"], env["detail"], env["sup"], env["other"]
    res = service.statement(None, Y0, Y1)
    assert res["is_all"] and res["supplier"] is None and res["supplier_id"] is None
    assert res["prev"] == 1000 and res["end"] == ALL_END
    assert res["end"] == service.statement(sup, Y0, Y1)["end"] + service.statement(other, Y0, Y1)["end"]
    assert res["end"] == -(ledger_end(db, sup) + ledger_end(db, other))
    ls = lines_of(res)
    assert len(ls) == 13 and {r["supplier_name"] for r in ls} == {"شركة الدلتا للكابلات", "مؤسسة النيل للتوريدات"}
    assert ls[-1]["balance"] == ALL_END and res["cheques_total"] == 200
    assert res["cheques"][0]["supplier_name"] == "شركة الدلتا للكابلات"
    assert len(lines_of(service.statement(None, Y0, Y1, search="النيل"))) == 1          # البحث باسم المورد
    # الكل = كل العملات المتسجّلة ولو مالهاش حركة (قرار المستخدم 2026-12-22) — الأساسية الأول
    assert service.currencies() == ["EGP", "EUR", "USD"] and [p["code"] for p in service.projects()] == ["PRJ-S"]
    det = detail.statement(None, Y0, Y1)
    assert (det["prev"], det["end"]) == (res["prev"], res["end"])
    assert det["prev"] + det["value"] - det["cash"] - det["bank"] == det["end"]
    assert {r["supplier_name"] for r in lines_of(det)} == {"شركة الدلتا للكابلات", "مؤسسة النيل للتوريدات"}
    # التحويل من مورد لمورد (صافيه صفر) مابيظهرش في «الكل» وبيظهر في كشف كل مورد
    move = entry(db, "2026-06-01", "تحويل رصيد من مورد لمورد", [("2101", 100, 0, sup), ("2101", 0, 100, other)])
    assert all(r["entry_id"] != move for r in lines_of(service.statement(None, Y0, Y1)))
    assert all(r["entry_id"] != move for r in lines_of(detail.statement(None, Y0, Y1)))
    assert any(r["entry_id"] == move for r in lines_of(service.statement(sup, Y0, Y1)))
    assert service.statement(None, Y0, Y1)["end"] == ALL_END and detail.statement(None, Y0, Y1)["end"] == ALL_END
    assert service.statement(sup, Y0, Y1)["end"] == END - 100
    # مفيش حركة في الفترة ← تاريخ آخر حركة
    empty = service.statement(None, D(2026, 11, 1), D(2026, 11, 30))
    assert empty["lines"] == 0 and empty["last_move"] == D(2026, 6, 1) and empty["end"] == ALL_END


# ---- الشاشتين -----------------------------------------------------------------
def make_screen(env, detail=False, opened=None):
    from app.ui.screens.supplier_statement_screen import SupplierDetailStatementScreen, SupplierStatementScreen

    opened = opened if opened is not None else []

    class FakeWindow:
        def load(self, entry_id):
            opened.append(("load", entry_id))
            return False

    def opener(key):
        opened.append((key, None))
        return FakeWindow()

    cls = SupplierDetailStatementScreen if detail else SupplierStatementScreen
    return cls(env["detail"] if detail else env["service"], opener=opener)


def test_screen(env, monkeypatch, tmp_path):
    e, sup = env["e"], env["sup"]
    opened: list = []
    screen = make_screen(env, opened=opened)
    try:
        # بتفتح على «كل الموردين» وآخر شهرين
        f = screen.filters()
        assert f["supplier_id"] is None and screen.result and screen.result["is_all"]
        assert (f["date_from"], f["date_to"]) == env["service"].default_period()
        assert screen.period_buttons.checkedButton().text() == "آخر شهرين"
        assert screen.supplier_edit.currentData() == 0 and "كل الموردين" in screen.title_label.text()
        headers = [screen.table.horizontalHeaderItem(c).text() for c in range(screen.table.columnCount())]
        assert headers == ["التاريخ", "المورد", "نوع المستند", "رقم المستند", "البيان", "أمر التوريد",
                           "له (دائن)", "عليه (مدين)", "الرصيد"]
        assert not screen.table.isColumnHidden(1)
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        assert screen.result["end"] == ALL_END and screen.cards["end"][0].text() == "2,378.80"
        assert [k for k in screen.cards] == ["prev", "credit", "debit", "end"]
        assert screen.table.item(1, 1).text() == "شركة الدلتا للكابلات"
        assert "للموردين" in screen.cards["end"][1].text() and "للموردين" in screen.cheques_label.text()
        # مورد مالوش حركة في الفترة ← سطر بيقول كده وتاريخ آخر حركة
        screen.supplier_edit.set_value(env["other"])
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 3, 31))
        assert screen.result["lines"] == 0 and screen.result["last_move"] == D(2026, 4, 25)
        assert "مفيش حركة للمورد" in screen.count_label.text() and "25-04-2026" in screen.count_label.text()
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        screen.supplier_edit.set_value(sup)
        assert screen.table.isColumnHidden(1)                          # مورد واحد ← من غير عمود «المورد»
        headers = [h for h in headers if h != "المورد"]
        res = screen.result
        assert res["end"] == END and screen.cards["end"][0].text() == "1,379.80"
        assert screen.cards["prev"][0].text() == "1,000.00" and "له" in screen.cards["end"][1].text()
        assert screen.cards["credit"][0].text() == "2,054.00" and screen.cards["debit"][0].text() == "1,674.20"
        assert "SUB-001" in screen.title_label.text() and "شركة الدلتا للكابلات" in screen.title_label.text()
        assert "45 يوم" in screen.info_label.text() and "حد الائتمان" not in screen.info_label.text()
        assert screen.cheques_label.isVisibleTo(screen) and "200.00" in screen.cheques_label.text()
        assert [screen.currency_combo.itemData(i) for i in range(screen.currency_combo.count())] == [None, "EGP",
                                                                                                      "USD"]
        assert [screen.project_combo.itemText(i) for i in range(screen.project_combo.count())] == [
            "كل الأوامر", "PRJ-S — توريدات مشروع البرج"]
        rows = screen.table.rows
        assert [r["kind"] for r in rows] == ["prev"] + ["line"] * 12 + ["total", "end"]
        assert screen.table.item(1, 5).text() == "PRJ-S" and screen.table.item(1, 6).text() == "1,254.00"
        assert screen.table.item(1, 7).text() == "" and screen.table.item(2, 7).text() == "500.00"
        assert screen.table.item(1, 8).text() == "2,254.00" and screen.table.columnSpan(0, 0) == 6
        total = next(r for r, row in enumerate(rows) if row["kind"] == "total")
        assert [screen.table.item(total, c).text() for c in (6, 7)] == ["2,054.00", "1,674.20"]
        assert [screen.type_table.horizontalHeaderItem(c).text() for c in (2, 3)] == ["له", "عليه"]
        r0 = next(r for r in range(screen.type_table.rowCount())
                  if screen.type_table.item(r, 0).data(0x0100) == "purchase_invoice")
        assert [screen.type_table.item(r0, c).text() for c in (2, 3)] == ["1,254.00", ""]
        # أمر التوريد · العملة
        screen.project_combo.setCurrentIndex(1)
        assert screen.filters()["project_id"] == env["prj"] and "PRJ-S" in screen.title_label.text()
        screen.project_combo.setCurrentIndex(0)
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("USD"))
        assert screen.cards["end"][0].text() == "485.00" and "USD" in screen.title_label.text()
        screen.currency_combo.setCurrentIndex(0)
        # المسودات · البحث
        screen.drafts_check.setChecked(True)
        assert screen.result["end"] == END + 7777 and "شامل المسودات" in screen.summary_label.text()
        screen.drafts_check.setChecked(False)
        screen.find_edit.setText("خصم مكتسب")
        screen.run()
        assert len([r for r in screen.table.rows if r["kind"] == "line"]) == 1 and "(فلتر)" in screen.count_label.text()
        screen.find_edit.clear()
        # دبل كليك ← القيد اليدوي
        line = next(r for r, row in enumerate(screen.table.rows) if row.get("entry_id") == e["DISC"])
        screen._on_double_click(line, 0)
        assert opened == [("journal_entries", None), ("load", e["DISC"])]
        # التصدير
        target = tmp_path / "supplier.xlsx"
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
    sup = env["sup"]
    screen = make_screen(env, detail=True)
    try:
        headers = [screen.table.horizontalHeaderItem(c).text().replace("\n", " ")
                   for c in range(screen.table.columnCount())]
        assert headers == ["التاريخ", "المورد", "نوع العملية", "البيان", "الكمية", "السعر", "القيمة",
                           "سداد نقدي", "سداد بشيك / بنك", "الرصيد التراكمي"]
        assert screen.result["is_all"] and not screen.table.isColumnHidden(1)          # بتفتح على كل الموردين
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        assert screen.cards["end"][0].text() == "2,378.80"
        screen.supplier_edit.set_value(sup)
        headers.remove("المورد")
        assert [k for k in screen.cards] == ["prev", "value", "cash", "bank", "end"]
        assert screen.cards["end"][0].text() == "1,379.80" and screen.cards["cash"][0].text() == "709.20"
        assert screen.cards["bank"][0].text() == "650.00" and screen.cards["value"][0].text() == "1,739.00"
        t = screen.table
        assert [t.item(1, c).text() for c in (3, 4, 5, 6, 9)] == ["كابل نحاس 4×16", "10", "100.00", "1,000.00",
                                                                 "2,000.00"]
        assert t.item(4, 3).text() == "خصم" and t.item(4, 6).text().endswith("-100.00")
        cancelled = next(r for r, row in enumerate(t.rows) if row.get("bank") == -300)
        assert t.item(cancelled, 8).text().endswith("-300.00")
        total = next(r for r, row in enumerate(t.rows) if row["kind"] == "total")
        assert [t.item(total, c).text() for c in (6, 7, 8)] == ["1,739.00", "709.20", "650.00"]
        assert t.item(t.rowCount() - 1, 9).text() == "1,379.80"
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

        check_column_chooser(screen, again, env["sup"], "supplier_name", tmp_path, monkeypatch)
        screen.column_actions["doc_type_name"].setChecked(False)
        other = make_screen(env, detail=not detail)                     # التقرير التاني مالوش دعوة
        try:
            assert other.pref_key == ("supplier_statement_detail" if not detail else "supplier_statement") + ".columns"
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

    entry(env["db"], "2026-08-01", "قيد بسطور كتير", [("5202", 205, 0)] + [("2101", 0, 1, env["sup"])] * 205)
    screen = make_screen(env, detail)
    try:
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        for target in (env["sup"], 0):
            screen.supplier_edit.set_value(target)
            check_screen_pages(screen, cash_statement_screen, monkeypatch, tmp_path)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.supplier_statement.view"})
    screen = make_screen(env)
    try:
        screen.supplier_edit.set_value(env["sup"])
        assert screen.result is not None and not screen.export_button.isEnabled()
    finally:
        screen.close()
        screen.deleteLater()


def test_menu_and_registry(env):
    from app.services import navigation_service as nav
    from app.services import permission_registry as reg
    from app.ui.screen_registry import SCREEN_FACTORIES

    for code, title in (("supplier_statement", "كشف حساب مورد إجمالي"),
                        ("supplier_statement_detail", "كشف حساب مورد تفصيلي")):
        target = reg.find_target("rep", code)
        assert target.kind == "report" and target.action_codes() == ("view", "export") and target.icon == "🏭"
        assert code in SCREEN_FACTORIES
        item = nav.find_item(nav.menu_tree(SESSION.can), code)
        assert item is not None and item["module"] == "rep" and item["title"] == title


@pytest.fixture
def supplier_print(env, monkeypatch, tmp_path):
    """مراقبة ما رسمه مسار الشاشة فعلاً، مع الحفظ من نافذة المعاينة نفسها."""
    from PySide6.QtWidgets import QFileDialog
    from app.printing import party_statement
    from app.services.company_service import CompanyService
    from tests.helpers import intercept_statement_preview

    CompanyService(env["db"]).seed_logo()
    target = tmp_path / "supplier.pdf"
    snapshots, calls = [], []
    original = party_statement.text

    def trace(pdf, x, y, value, size=9, color=None, *args, **kwargs):
        calls.append((pdf.getPageNumber(), x, y, value, color))
        return original(pdf, x, y, value, size, color, *args, **kwargs)

    def save(dialog):
        snapshots.append(dialog.data)
        dialog.save_pdf()

    monkeypatch.setattr(party_statement, "text", trace)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
    intercept_statement_preview(monkeypatch, save)

    def issue(screen):
        count = len(snapshots)
        calls.clear()
        screen.print_button.click()
        assert len(snapshots) == count + 1, env["shown"]
        assert target.read_bytes() == snapshots[-1]
        # MuPDF can compress PDF object streams, so inspect the actual page font resources.
        import pymupdf
        with pymupdf.open(stream=snapshots[-1]) as doc:
            fonts = {f[3].split("+")[-1] for page in doc for f in page.get_fonts()}
            assert {"ArialMT", "Arial-BoldMT"} <= fonts
            assert not any(f.startswith(("Tahoma", "Helvetica")) for f in fonts)
        labels = [s for _, _, _, s, _ in calls]
        assert screen.TITLE in labels and "البيان" in labels
        assert f"{screen.result['end']:,.2f}" in labels
        assert not any("تجريبية" in s or "التحصيل" in s or "توقيع" in s for s in labels)
        return labels, [(s, color) for _, _, _, s, color in calls]

    return issue


@pytest.mark.parametrize("detail", [False, True])
def test_print_supplier_filters_and_all_pages(env, supplier_print, monkeypatch, detail):
    monkeypatch.setattr("app.ui.screens.cash_statement_screen.PAGE_SIZE", 2)
    screen = make_screen(env, detail)
    try:
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        assert screen.print_button.isEnabled() and screen.print_button.isVisibleTo(screen)
        texts, _ = supplier_print(screen)
        assert "المورد" in texts and "2,378.80" in texts
        screen.supplier_edit.set_value(env["sup"])
        assert screen.result["pages"] == 6
        screen._go_page(2)
        texts, colors = supplier_print(screen)
        out = " ".join(texts)
        assert "المورد" not in texts and "SUB-001" in out and "USD" in out
        assert "PUR-2026" in out and "رقم المستند" in texts and "1,379.80" in texts
        assert "1,579.80" not in texts
        note = " ".join(texts[next(i for i, v in enumerate(texts) if v.startswith("إجمالي"))+1:])
        if detail:
            assert "0012002" not in note and "205.20" in note and "4.00" in note
            assert all(v in texts for v in ("سداد نقدي", "سداد بشيك / بنك", "1,739.00", "709.20", "650.00",
                                            "-100.00", "154.00", "180.00", "25.20", "150.00", "2,254.00"))
            assert ("-300.00", "#B91C1C") in colors and ("150.00", "#087443") in colors
        else:
            assert "0012002" in note and "200.00" in note
            assert texts.index("له (دائن)") < texts.index("عليه (مدين)")
            assert ("1,254.00", "#B91C1C") in colors and ("205.20", "#087443") in colors
            assert "2,054.00" in texts and "1,674.20" in texts
        screen.project_combo.setCurrentIndex(1)
        texts, _ = supplier_print(screen)
        assert "PRJ-S" in " ".join(texts) and "1,048.80" in texts
        screen.project_combo.setCurrentIndex(0)
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("USD"))
        texts, _ = supplier_print(screen)
        assert "485.00" in texts and "PUR-2026" not in " ".join(texts)
        screen.currency_combo.setCurrentIndex(0)
        screen.set_column_visible("doc_type_name", False)
        screen.drafts_check.setChecked(True)
        texts, _ = supplier_print(screen)
        assert "9,156.80" in texts and "7,777.00" in texts
        assert ("رقم المستند" in texts) == (not detail)
        screen.drafts_check.setChecked(False)
        screen.type_combo.setCurrentIndex(screen.type_combo.findData("manual"))
        screen.find_edit.setText("خصم مكتسب")
        screen.run()
        texts, _ = supplier_print(screen)
        assert "4.00" in texts and "1,379.80" in texts and "PUR-2026" not in " ".join(texts)
        screen.find_edit.setText("لا يوجد هذا الوصف")
        screen.run()
        texts, _ = supplier_print(screen)
        assert "لا توجد حركات مطابقة" in texts and "1,379.80" in texts
        assert not env["shown"]
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("detail", [False, True])
def test_print_supplier_zero_and_advance(env, supplier_print, detail):
    db, sup = env["db"], env["other"]
    screen = make_screen(env, detail)
    try:
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        screen.supplier_edit.set_value(sup)
        for payment, expected in [(0, 999), (999, 0), (250, -250)]:
            if payment:
                entry(db, "2026-08-01", "تسوية حساب المورد", [("2101", payment, 0, sup), ("1105", 0, payment)])
            screen.run()
            assert screen.result["end"] == expected == -ledger_end(db, sup)
            texts, colors = supplier_print(screen)
            assert ("الرصيد على المورد" in texts) == (expected < 0)
            if expected < 0:
                assert ("-250.00", "#B91C1C") in colors
                assert "إجمالي الفترة والرصيد الختامي" in texts
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("detail", [False, True])
def test_supplier_print_separate_export_permissions(env, detail):
    uid = one(env["db"], "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    prefix = "rep.supplier_statement"
    current, other = (prefix + "_detail", prefix) if detail else (prefix, prefix + "_detail")
    SESSION.start({"id": uid, "username": "clerk", "is_admin": False, "full_access": False},
                  {current + ".view", other + ".view", other + ".export", "rep.customer_statement.export"})
    screen = make_screen(env, detail)
    try:
        assert not screen.print_button.isEnabled()
        screen._make_preview = lambda *_a: pytest.fail("Supplier printing requires this report's export permission")
        screen.preview_report()
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("detail", [False, True])
def test_supplier_continuation_from_database(env, detail, monkeypatch, tmp_path):
    """بيان متعدد الأسطر فعلي على قاعدة الاختبار، مع أعمدة مرجع ظاهرة ثم مخفية."""
    from PySide6.QtGui import QPdfWriter
    from PySide6.QtPdf import QPdfDocument
    from app.printing import party_statement
    from app.printing.reports import visual
    from app.services.company_service import CompanyService
    from app.ui.common.report_preview import print_document
    from tests.helpers import intercept_statement_preview

    db, supplier = env["db"], env["other"]
    CompanyService(db).seed_logo()
    parts = [f"بند R{i:03d}" for i in range(48)]
    note = "\n".join(parts)
    assert len(note) <= 500
    movement = entry(db, "2026-08-06", note, [("2101", 271, 0, supplier), ("1105", 0, 271)])
    saved = []
    observed = {}
    original = party_statement.text

    def capture(pdf, x, y, value, *args, **kwargs):
        observed.setdefault(pdf.getPageNumber(), []).append(value)
        return original(pdf, x, y, value, *args, **kwargs)

    def print_dialog(dialog):
        target = tmp_path / f"page-test-{len(saved)}.pdf"
        writer = QPdfWriter(str(target))
        writer.setResolution(144)
        print_document(dialog.document, writer)
        del writer
        proof = QPdfDocument(dialog)
        proof.load(str(target))
        assert dialog.document.pageCount() == proof.pageCount() >= 2
        assert all(proof.pagePointSize(i).width() > proof.pagePointSize(i).height() for i in range(proof.pageCount()))
        proof.close()
        saved.append(target)

    monkeypatch.setattr(party_statement, "text", capture)
    intercept_statement_preview(monkeypatch, print_dialog)
    screen = make_screen(env, detail)
    try:
        screen.supplier_edit.set_value(supplier)
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 8, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 8, 31))
        row, = lines_of(screen.result)
        assert row["entry_id"] == movement and row["description"] == note
        assert row["doc_no"] and row["balance"] == 728
        for hidden in (False, True):
            if hidden:
                for key in ("doc_type_name", "doc_no", "entry_date"):
                    screen.set_column_visible(key, False)
            observed.clear()
            screen.print_button.click()
            assert len(saved) == 1 + int(hidden), env["shown"]
            body = []
            for page, values in observed.items():
                header = [v for v in values if v.startswith("تابع")]
                if page == 1:
                    assert not header
                else:
                    assert len(header) == 1 and "رصيد منقول من الصفحة السابقة" in values
                    pos = values.index("رصيد منقول من الصفحة السابقة")
                    assert values[pos + 2] == "728.00"
                    if hidden:
                        assert header == ["تابع البيان"] and row["doc_no"] not in " ".join(values)
                    else:
                        assert row["doc_no"] in header[0] and "06/08/2026" in header[0]
                body.extend(values)
            assert [s for s in body if visual("بند") in s] == [visual(s) for s in parts]
            assert body.count("271.00") == len(observed) + 2  # بطاقة كل صفحة، سطر واحد، إجمالي واحد
            assert sum(v.startswith("إجمالي") for v in body) == 1
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("detail", [False, True])
def test_print_supplier_minimal_columns_from_ui(env, supplier_print, monkeypatch, detail):
    from app.printing import party_statement as renderer
    from reportlab.pdfbase import pdfmetrics

    entry(env["db"], "2026-08-06", "\n".join(f"تسوية {i:02}" for i in range(48)),
          [("2101", 271, 0, env["sup"]), ("1105", 0, 271)])
    screen = make_screen(env, detail)
    shaded, labels, grid = [], [], []
    paint, draw_grid, draw_text = renderer.box, renderer._grid, renderer.text

    def observe_box(pdf, left, y, width, height, color):
        if color == "#ECFDF3":
            shaded.append(width)
        paint(pdf, left, y, width, height, color)

    def observe_grid(pdf, top, height, widths, *args):
        assert all(w > 0 for w in widths) and sum(widths) == pytest.approx(renderer.WIDTH)
        grid.append((pdf.getPageNumber(), top, height, widths))
        draw_grid(pdf, top, height, widths, *args)

    def observe_text(pdf, x, y, s, size, color, bold=False, *args, **kwargs):
        if grid and grid[-1][0] == pdf.getPageNumber() and grid[-1][1] - grid[-1][2] < y < grid[-1][1]:
            left = x - min(pdfmetrics.stringWidth(s, renderer.FONTS[int(bold)], size), kwargs.get("max_width", 1000))
            assert left >= renderer.LEFT - .01 and x <= renderer.RIGHT
            labels.append((pdf.getPageNumber(), y, left, x, s))
        draw_text(pdf, x, y, s, size, color, bold, *args, **kwargs)

    try:
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))
        screen.supplier_edit.set_value(env["sup"])
        assert not screen.column_actions["description"].isEnabled()
        assert screen.column_actions["entry_date"].isEnabled()
        monkeypatch.setattr(renderer, "box", observe_box)
        monkeypatch.setattr(renderer, "_grid", observe_grid)
        # supplier_print already observes text. Wrap that observer for geometric checks.
        monkeypatch.setattr(renderer, "text", observe_text)
        money = {"value", "cash", "bank"} if detail else {"debit", "credit"}
        for keys in (money | {"balance"}, {"balance"}, set(), {"entry_date", "balance"}):
            for key, action in screen.column_actions.items():
                if action.isEnabled():
                    action.setChecked(key in keys)
            assert set(dict(screen.shown_columns())) == keys | {"description"}
            labels.clear()
            grid.clear()
            shaded.clear()
            values, _ = supplier_print(screen)
            assert "رصيد أول المدة" in values and "رصيد منقول من الصفحة السابقة" in values
            assert sum(v.startswith("إجمالي") for v in values) == 1
            for page, y, left, right, label in labels:
                for pg, yy, a, b, other in labels:
                    if page == pg and abs(y - yy) < .1 and right > b:
                        assert left >= b, (label, other, page)
            assert bool(shaded) == ("entry_date" in keys), (keys, shaded[:2])
    finally:
        screen.close()
        screen.deleteLater()
