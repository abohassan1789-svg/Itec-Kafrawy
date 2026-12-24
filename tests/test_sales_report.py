"""اختبارات «📊 تقرير المبيعات والمرتجعات والصرف الوهمي» (المرحلة 12 — نفس تصميم «🧾 تقرير المشتريات»).

البيانات (وهمية — 2026): مشتريات 2025 (كابل وَلمبة في الرئيسي بـ 60 و 20 · لمبة «بيان» في مخزن الموقع) وتحويل كابل
للمخزن الوهمي ← فاتورة الأمل (كابل بخصم 10% + لمبة · رقم إلكتروني · PRJ-S · مرجع PO-1) · بيان الفجر (نقدي من الخزنة
· مخزن الموقع · من غير ضريبة) · فاتورة الأمل بالدولار (من غير رقم إلكتروني) · فاتورة خدمة تركيب · مرتجع كابل من الفاتورة
الأولى (تالف) · صرف وهمي **مأثّر على الحسابات** للفجر · صرف وهمي **كمية بس** للأمل · مسودة · وفاتورة 2025 برة الفترة.
"""

from __future__ import annotations

import datetime as dt
import gc
from decimal import Decimal

import pytest
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError, PermissionDenied
from app.services.fake_dispatch_service import FakeDispatchService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.sales_invoice_service import SalesInvoiceService
from app.services.sales_report_service import SalesReportService
from app.services.sales_return_service import SalesReturnService
from app.services.stock_transfer_service import StockTransferService
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from tests.helpers import check_custom_plans, check_lines_report, with_costs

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
    cgroup = one(db, "SELECT id FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
    cust = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                   "VALUES ('1', 'شركة الأمل للمقاولات', %s, 'EGP') RETURNING id", cgroup)
    other = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                    "VALUES ('2', 'مؤسسة الفجر التجارية', %s, 'EGP') RETURNING id", cgroup)
    sgroup = one(db, "SELECT group_id FROM party.suppliers WHERE seq = 0")
    sup = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                  "VALUES (1, 'شركة النور للتوريدات', %s, 'EGP') RETURNING id", sgroup)
    center = one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    prj = one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code, customer_id) "
                  "VALUES ('PRJ-S', 'توريدات مشروع البرج', %s, 'EGP', %s) RETURNING id", center, cust)
    vat14 = one(db, "SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
    main = one(db, "SELECT id FROM inv.warehouses WHERE is_default")
    virtual = one(db, "SELECT id FROM inv.warehouses WHERE is_virtual ORDER BY seq LIMIT 1")
    site = one(db, "INSERT INTO inv.warehouses (seq, name_ar) VALUES (3, 'مخزن الموقع') RETURNING id")
    panel, abb = (one(db, "SELECT id FROM inv.item_categories WHERE seq = %s", s) for s in (5, 6))
    bms, install = (one(db, "SELECT id FROM inv.item_categories WHERE seq = %s", s) for s in (1, 2))
    cable = item(db, "كابل نحاس 4×16", abb)
    lamp = item(db, "لمبة LED 18 وات", bms)
    service = item(db, "خدمة تركيب ومعايرة", install, is_service=True)
    box = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")
    damaged = one(db, "SELECT id FROM sales.return_reasons WHERE name_ar = 'تالف / عيب صناعة'")
    # المخزون: شراء 2025 + تحويل كابل للوهمي
    purch = PurchaseInvoiceService(db)
    d0 = D(2025, 11, 1)
    purch.save_draft(None, {"invoice_date": d0, "supplier_id": sup, "warehouse_id": main, "currency_code": "EGP",
                            "due_date": d0, "lines": [{"item_id": cable, "qty": "100", "unit_price": "60"},
                                                      {"item_id": lamp, "qty": "100", "unit_price": "20"}]}, post=True)
    purch.save_draft(None, {"invoice_date": d0, "supplier_id": sup, "warehouse_id": site, "currency_code": "EGP",
                            "due_date": d0, "stock_kind": "statement",
                            "lines": [{"item_id": lamp, "qty": "20", "unit_price": "20"}]}, post=True)
    transfer = StockTransferService(db)
    tid = transfer.save_draft(None, {"transfer_date": D(2026, 1, 5), "from_warehouse_id": main,
                                     "to_warehouse_id": virtual, "from_kind": "invoice", "to_kind": "invoice",
                                     "lines": [{"item_id": cable, "qty": "10", "layer_cost": "60"}]})
    transfer.post(tid)
    sales = SalesInvoiceService(db)

    def line(it, qty, price, **kw):
        return {"item_id": it, "qty": qty, "unit_price": price, "tax_code_id": vat14} | kw

    def invoice(day, customer, lines, post=True, **extra):
        return sales.save_draft(None, with_costs(sales, {
            "invoice_date": day, "customer_id": customer, "warehouse_id": main, "currency_code": "EGP",
            "due_date": day + dt.timedelta(days=30), "lines": lines} | extra), post=post)

    inv = {}
    inv["OLD"] = invoice(D(2025, 12, 20), cust, [line(lamp, "1", "10")])
    inv["A"] = invoice(D(2026, 2, 1), cust, [line(cable, "10", "100", discount_pct="10"), line(lamp, "5", "40")],
                       project_id=prj, customer_ref="PO-1", e_invoice_no="EG-26020101")
    inv["B"] = invoice(D(2026, 2, 5), other, [{"item_id": lamp, "qty": "20", "unit_price": "50", "warehouse_id": site}],
                       stock_kind="statement", pay_kind="cash", source_kind="treasury", treasury_id=box,
                       warehouse_id=site, due_date=None)
    inv["C"] = invoice(D(2026, 2, 10), cust, [line(cable, "2", "10")], currency_code="USD", fx_rate="50")
    inv["S"] = invoice(D(2026, 3, 1), cust, [line(service, "1", "500")])
    a_lines = sales.get_invoice(inv["A"])["lines"]
    ret = SalesReturnService(db).save_draft(None, {
        "return_date": D(2026, 2, 15), "customer_id": cust, "warehouse_id": main, "currency_code": "EGP",
        "project_id": prj, "reason_id": damaged, "lines": [{"source_line_id": a_lines[0]["id"], "qty": "2"}]},
        post=True)
    fake = FakeDispatchService(db)
    fd = {}
    fd["IN"] = fake.save_draft(None, {"invoice_date": D(2026, 2, 12), "customer_id": other, "warehouse_id": virtual,
                                      "currency_code": "EGP", "affects_accounts": True,
                                      "lines": [line(cable, "1", "150")]})
    fd["OUT"] = fake.save_draft(None, {"invoice_date": D(2026, 2, 20), "customer_id": cust, "warehouse_id": virtual,
                                       "currency_code": "EGP", "lines": [line(cable, "3", "120")]})
    for fid in fd.values():
        fake.post(fid)
    inv["DRAFT"] = invoice(D(2026, 2, 20), cust, [line(lamp, "1", "999")], post=False)
    no = {k: one(db, "SELECT coalesce(invoice_no, 'مسودة ' || draft_no) FROM sales.sales_invoices WHERE id = %s", v)
          for k, v in inv.items()}
    no["RET"] = one(db, "SELECT return_no FROM sales.sales_returns WHERE id = %s", ret)
    for k, v in fd.items():
        no[k] = one(db, "SELECT dispatch_no FROM sales.fake_dispatches WHERE id = %s", v)
    yield {"db": db, "shown": shown, "service": SalesReportService(db), "prefs": UserPrefsService(db),
           "cust": cust, "other": other, "prj": prj, "main": main, "site": site, "virtual": virtual, "cable": cable,
           "lamp": lamp, "service_item": service, "panel": panel, "abb": abb, "install": install, "inv": inv,
           "ret": ret, "fd": fd, "no": no}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def item(db, name, category, is_service=False):
    return one(db, "INSERT INTO inv.items (seq, name, unit_id, tax_code_id, is_service, sale_price, category_id) "
                   "VALUES ((SELECT coalesce(max(seq), 0) + 1 FROM inv.items), %s, "
                   "(SELECT id FROM inv.units WHERE is_default LIMIT 1), "
                   "(SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), %s, 100, %s) RETURNING id",
               name, is_service, category)


def lines_of(res):
    return [r for r in res["rows"] if r["kind"] == "line"]


def docs_of(res):
    return list(dict.fromkeys(r["doc_no"] for r in lines_of(res)))


# ---- التقرير -------------------------------------------------------------------
# المبيعات: 1,100 (A) + 1,000 (بيان) + 1,000 (دولار) + 500 (خدمة) + 150 (الوهمي المأثّر)
NET_S, VAT_S = D_("3750"), D_("385")
NET_R, VAT_R = D_("-180"), D_("-25.20")                 # 2 كابل × 90 (بعد خصم الفاتورة) + 14%
# التكلفة: كابل 10 × 60 + لمبة 5 × 20 + لمبة بيان 20 × 20 + كابل 2 × 60 (الخدمي صفر · الوهمي من غير تكلفة)
COST_S, COST_R = D_("1220"), D_("-120")


def test_report_lines_and_totals(env):
    res = env["service"].report(Y0, Y1)
    no = env["no"]
    assert res["is_all"] and res["customer"] is None
    # بالتاريخ · من غير 2025 · الوهمي المأثّر داخل والوهمي اللي «كمية بس» برّه (من غير ☑)
    assert docs_of(res) == [no["A"], no["B"], no["C"], no["IN"], no["RET"], no["S"]]
    assert res["sale"]["docs"] == 5 and res["sale"]["lines"] == 6 and res["return"]["docs"] == 1
    assert res["fake"]["lines"] == 0
    assert (res["sale"]["net"], res["sale"]["vat"]) == (NET_S, VAT_S)
    assert (res["return"]["net"], res["return"]["vat"], res["return"]["total"]) == (NET_R, VAT_R, D_("-205.20"))
    assert res["net"] == NET_S + NET_R and res["vat"] == VAT_S + VAT_R and res["total"] == D_("3929.80")
    assert res["discount"] == 100 and res["lines"] == 7 and res["docs"] == 6
    # التكلفة والربح (السطور اللي ليها تكلفة بس — الوهمي برّه الربح)
    assert (res["sale"]["cost"], res["return"]["cost"], res["cost"]) == (COST_S, COST_R, COST_S + COST_R)
    assert res["sale"]["profit"] == D_("3600") - COST_S and res["return"]["profit"] == D_("-60")
    assert res["profit"] == D_("2320")
    ls = lines_of(res)
    cable = ls[0]
    assert cable["item_name"] == "كابل نحاس 4×16" and cable["qty"] == 10 and cable["price"] == 100
    assert (cable["discount"], cable["net"], cable["vat"], cable["total"]) == (100, 900, 126, 1026)
    assert (cable["cost"], cable["profit"]) == (600, 300)
    assert cable["e_invoice_no"] == "EG-26020101" and cable["project"] == "PRJ-S" and cable["ref_no"] == "PO-1"
    assert cable["stock_kind"] == "فاتورة" and cable["pay_kind"] == "آجل" and cable["source_type"] == "sales_invoice"
    statement = ls[2]
    assert statement["stock_kind"] == "بيان" and statement["pay_kind"] == "نقدي" and statement["vat"] == 0
    assert statement["warehouse"] == "مخزن الموقع" and statement["customer"] == "مؤسسة الفجر التجارية"
    assert statement["cost"] == 400
    usd = ls[3]
    assert usd["price"] == 500 and usd["net"] == 1000 and usd["total"] == 1140 and usd["fc"] == "22.80 USD × 50"
    fake_in = ls[4]                                              # الوهمي المأثّر: داخل ومن غير تكلفة
    assert fake_in["is_fake"] and fake_in["counted"] and fake_in["net"] == 150 and fake_in["total"] == 171
    assert fake_in["cost"] is None and fake_in["profit"] is None and "مأثّر" in fake_in["item"]
    assert fake_in["source_type"] == "fake_dispatch"
    back = ls[5]                                                 # المرتجع بالسالب وجنبه سببه والفاتورة الأصلية
    assert back["is_return"] and back["qty"] == -2 and back["net"] == -180 and back["total"] == D_("-205.20")
    assert back["cost"] == -120 and back["profit"] == -60
    assert back["reason"] == "تالف / عيب صناعة" and back["source_no"] == no["A"] and "تالف" in back["item"]
    assert no["A"] in back["item"] and back["source_type"] == "sales_return"
    assert ls[6]["is_service"] and ls[6]["warehouse"] == "" and ls[6]["cost"] == 0 and ls[6]["profit"] == 500
    # صفوف الإجمالي في الآخر
    tails = [r for r in res["rows"] if r["kind"] != "line"]
    assert [r["kind"] for r in tails] == ["total_sale", "total_return", "grand"]
    assert tails[0]["net"] == NET_S and tails[1]["total"] == D_("-205.20") and tails[2]["total"] == D_("3929.80")
    assert tails[2]["profit"] == D_("2320")
    assert "5 مستند" in tails[0]["label"] and "صافي المبيعات" in tails[2]["label"]


def test_fake_dispatches(env):
    """قرار المستخدم: المأثّر على الحسابات داخل · اللي «كمية بس» بـ ☑ وبإجمالي لوحده ومش داخل في الصافي."""
    s, no = env["service"], env["no"]
    res = s.report(Y0, Y1, include_fake=True)
    assert no["OUT"] in docs_of(res) and res["include_fake"]
    out = next(r for r in lines_of(res) if r["doc_no"] == no["OUT"])
    assert out["is_fake"] and not out["counted"] and "كمية بس" in out["item"] and out["cost"] is None
    assert (res["fake"]["docs"], res["fake"]["lines"], res["fake"]["net"], res["fake"]["total"]) == \
        (1, 1, D_("360"), D_("410.40"))
    assert res["total"] == D_("3929.80") and res["fake"]["cost"] is None           # الصافي ماتغيّرش
    tails = [r for r in res["rows"] if r["kind"] != "line"]
    assert [r["kind"] for r in tails] == ["total_sale", "total_return", "grand", "total_fake"]
    assert "مش داخل في الصافي" in tails[-1]["label"] and tails[-1]["total"] == D_("410.40")
    # النوع «صرف وهمي» = كل الأذون (المأثّر في المبيعات واللي «كمية بس» لوحده)
    res = s.report(Y0, Y1, doc_kind="fake")
    assert docs_of(res) == [no["IN"], no["OUT"]] and res["total"] == D_("171")
    assert [r["kind"] for r in res["rows"] if r["kind"] != "line"] == ["grand", "total_fake"]
    # النوع «مبيعات» = الفواتير + الوهمي المأثّر
    assert docs_of(s.report(Y0, Y1, doc_kind="sale")) == [no["A"], no["B"], no["C"], no["IN"], no["S"]]
    # المتحوّل لفاتورة بيع: رقم الفاتورة جنبه
    result = FakeDispatchService(env["db"]).convert_to_invoice(env["fd"]["OUT"])
    draft = one(env["db"], "SELECT 'مسودة ' || draft_no FROM sales.sales_invoices WHERE id = %s", result["invoice_id"])
    out = next(r for r in lines_of(s.report(Y0, Y1, include_fake=True)) if r["doc_no"] == no["OUT"])
    assert out["source_no"] == draft and f"اتحوّل لـ {draft}" in out["item"]
    assert s.report(Y0, Y1, include_fake=True, search=draft)["fake"]["lines"] == 1    # البحث برقم الفاتورة


def test_filters(env):
    s, no = env["service"], env["no"]
    assert docs_of(s.report(Y0, Y1, customer_id=env["other"])) == [no["B"], no["IN"]]
    res = s.report(Y0, Y1, customer_id=env["cust"])
    assert not res["is_all"] and res["customer"]["name"] == "شركة الأمل للمقاولات"
    assert docs_of(s.report(Y0, Y1, item_id=env["cable"])) == [no["A"], no["C"], no["IN"], no["RET"]]
    # فئة الصنف = الفئة وكل اللي تحتها («Panel» ← «ABB»)
    assert docs_of(s.report(Y0, Y1, category_id=env["panel"])) == [no["A"], no["C"], no["IN"], no["RET"]]
    assert docs_of(s.report(Y0, Y1, category_id=env["install"])) == [no["S"]]
    # المخزن · أمر التوريد
    assert docs_of(s.report(Y0, Y1, warehouse_id=env["site"])) == [no["B"]]
    assert docs_of(s.report(Y0, Y1, warehouse_id=env["virtual"], include_fake=True)) == [no["IN"], no["OUT"]]
    assert no["B"] not in docs_of(s.report(Y0, Y1, warehouse_id=env["main"]))
    assert docs_of(s.report(Y0, Y1, project_id=env["prj"])) == [no["A"], no["RET"]]
    # النوع · فاتورة / بيان · نقدي / آجل
    res = s.report(Y0, Y1, doc_kind="return")
    assert docs_of(res) == [no["RET"]] and [r["kind"] for r in res["rows"]][-1] == "grand"
    assert "إجمالي المرتجعات" in res["rows"][-1]["label"] and res["total"] == D_("-205.20")
    assert docs_of(s.report(Y0, Y1, stock_kind="statement")) == [no["B"]]
    assert docs_of(s.report(Y0, Y1, pay_kind="cash")) == [no["B"]]
    assert no["IN"] in docs_of(s.report(Y0, Y1, pay_kind="credit"))
    # من غير رقم إلكتروني = فواتير البيع بس (مش البيان ولا المرتجع ولا الوهمي)
    assert docs_of(s.report(Y0, Y1, no_e_invoice=True, include_fake=True)) == [no["C"], no["S"]]
    # المسودات · البحث (رقم المستند / العميل / مرجع العميل / الصنف / الفاتورة الأصلية للمرتجع)
    res = s.report(Y0, Y1, include_drafts=True)
    draft = next(r for r in lines_of(res) if r["is_draft"])
    assert no["DRAFT"] in docs_of(res) and draft["net"] == 999 and draft["cost"] is None
    assert docs_of(s.report(Y0, Y1, search="PO-1")) == [no["A"]]
    assert docs_of(s.report(Y0, Y1, search=no["A"])) == [no["A"], no["RET"]]
    assert docs_of(s.report(Y0, Y1, search="تركيب")) == [no["S"]]
    assert docs_of(s.report(Y0, Y1, search="الفجر")) == [no["B"], no["IN"]]
    assert s.report(Y0, Y1, search="مفيش حاجة كده")["rows"] == []
    # الفترة: 2025 بس ← الفاتورة القديمة
    assert docs_of(s.report(D(2025, 1, 1), D(2025, 12, 31))) == [no["OLD"]]
    with pytest.raises(BusinessError):
        s.report(Y0, Y1, doc_kind="purchase")


def test_paging(env):
    s = env["service"]
    first = s.report(Y0, Y1, page=1, page_size=4)
    assert first["pages"] == 2 and len(first["rows"]) == 4 and all(r["kind"] == "line" for r in first["rows"])
    last = s.report(Y0, Y1, page=2, page_size=4)
    assert [r["kind"] for r in last["rows"]] == ["line"] * 3 + ["total_sale", "total_return", "grand"]
    assert last["total"] == first["total"] == D_("3929.80")
    assert s.report(Y0, Y1, page=9, page_size=4, customer_id=env["other"])["page"] == 1
    assert len(lines_of(s.report(Y0, Y1, page_size=None))) == 7



def test_pages_and_totals_equal_the_lines(env):
    e = env
    check_lines_report(env["service"], [
        {}, {"include_fake": True}, {"include_drafts": True, "include_fake": True}, {"doc_kind": "sale"},
        {"doc_kind": "return"}, {"customer_id": e["other"]}, {"item_id": e["cable"]}, {"category_id": e["panel"]},
        {"warehouse_id": e["main"]}, {"project_id": e["prj"]}, {"stock_kind": "statement"}, {"no_e_invoice": True},
        {"pay_kind": "credit"}, {"search": "لمبة"}, {"search": "الأمل للمقاولات", "include_fake": True}],
        date_from=Y0, date_to=Y1)


def test_search_across_fields(env):
    """البحث على النص كله ورا بعض (رقم المستند · العميل وكوده · مرجعه · الصنف وكوده …) — حتى لو الكلام عدّى من خانة للتانية."""
    s, no = env["service"], env["no"]
    code = one(env["db"], "SELECT code FROM inv.items WHERE id = %s", env["cable"])
    find = lambda text, **kw: docs_of(s.report(Y0, Y1, search=text, **kw))  # noqa: E731
    assert find("للمقاولات 1 PO-1 كابل") == [no["A"]]                # آخر الاسم + الكود + المرجع + أول الصنف
    assert find(f"4×16 {code}") == [no["A"], no["C"], no["IN"], no["RET"]]
    assert find(f"{code} EG-2602") == [no["A"]] and find("po-1") == [no["A"]]
    assert find(f"{code} {no['A']}") == [no["RET"]]                  # كود الصنف + الفاتورة الأصلية
    assert find("المقاولات الأمل") == [] and find("كابل  نحاس") == []   # الترتيب والمسافات زي ما هي مكتوبة
    assert find("ك%نحاس") == [no["A"], no["C"], no["IN"], no["RET"]] and find("PO_1") == [no["A"]]
    assert find("%") == docs_of(s.report(Y0, Y1))
    assert find("999", include_drafts=True) == [] and find("مسودة", include_drafts=True) == docs_of(
        s.report(Y0, Y1, include_drafts=True))


def test_repeated_use_keeps_planning_for_the_filters(env):
    check_custom_plans(env["db"], lambda: env["service"].report(Y0, Y1))


def test_default_period(env):
    service = env["service"]
    assert service.default_period(D(2026, 12, 11)) == (D(2026, 11, 1), D(2026, 12, 31))
    assert service.default_period(D(2027, 1, 5)) == (D(2026, 12, 1), D(2027, 1, 31))
    assert service.report()["date_from"] == service.default_period()[0]


def test_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False}, set())
    with pytest.raises(PermissionDenied):
        env["service"].report(Y0, Y1)
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.sales_report.%%'")}
    assert codes == {"rep.sales_report.view", "rep.sales_report.export"}


# ---- الشاشة ----------------------------------------------------------------
def make_screen(env, opened=None):
    from app.ui.screens.sales_report_screen import SalesReportScreen

    opened = opened if opened is not None else []

    class FakeWindow:
        class table:  # noqa: N801
            @staticmethod
            def select_id(_i):
                return True

            @staticmethod
            def clearSelection():  # noqa: N802
                pass

        def load(self, doc_id):
            opened.append(("load", doc_id))
            return True

    def opener(key):
        opened.append((key, None))
        return FakeWindow()

    return SalesReportScreen(env["service"], opener=opener, prefs=env["prefs"])


def set_year(screen):
    screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
    screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))


def shown(screen):
    return [screen.COLUMNS[c][0] for c in range(screen.table.columnCount()) if not screen.table.isColumnHidden(c)]


def test_screen(env, monkeypatch, tmp_path):
    from app.ui.screens import sales_report_screen as mod

    no = env["no"]
    opened: list = []
    screen = make_screen(env, opened)
    try:
        # بيفتح على كل العملاء وآخر شهرين · الأعمدة الافتراضية (التكلفة والربح مقفولين)
        f = screen.filters()
        assert f["customer_id"] is None and (f["date_from"], f["date_to"]) == env["service"].default_period()
        assert screen.period_buttons.checkedButton().text() == "آخر شهرين" and screen.result["is_all"]
        assert shown(screen) == list(mod.DEFAULT_COLUMNS) and "cost" not in shown(screen)
        assert not f["include_fake"] and not screen.new_button.isVisible()
        set_year(screen)
        t, rows = screen.table, screen.table.rows
        assert [r["kind"] for r in rows] == ["line"] * 7 + ["total_sale", "total_return", "grand"]
        assert screen.cards["docs"][0].text() == "6" and screen.cards["sale"][0].text() == "3,750.00"
        assert screen.cards["return"][0].text() == "180.00" and screen.cards["total"][0].text() == "3,929.80"
        assert screen.cards["vat"][0].text() == "359.80" and "5 بيع · 1 مرتجع" in screen.cards["docs"][1].text()
        col = {k: c for c, (k, _t) in enumerate(screen.COLUMNS)}
        assert t.item(0, col["doc_no"]).text() == no["A"] and t.item(0, col["qty"]).text() == "10"
        assert t.item(0, col["net"]).text() == "900.00" and t.item(0, col["total"]).text() == "1,026.00"
        back = next(r for r, row in enumerate(rows) if row.get("is_return"))
        assert t.item(back, col["total"]).text().endswith("-205.20") and "تالف" in t.item(back, col["item"]).text()
        grand = len(rows) - 1
        assert "صافي المبيعات" in t.item(grand, 0).text() and t.columnSpan(grand, 0) == screen.MONEY_START
        assert t.item(grand, col["total"]).text() == "3,929.80"
        assert "7 سطر في 6 مستند" in screen.count_label.text()
        # ☑ الصرف الوهمي ← سطر رمادي + إجمالي لوحده بعد الصافي (والصافي زي ما هو)
        screen.fake_check.setChecked(True)
        kinds = [r["kind"] for r in screen.table.rows]
        assert kinds[-2:] == ["grand", "total_fake"] and screen.cards["total"][0].text() == "3,929.80"
        assert "شامل الصرف الوهمي" in screen.summary_label.text()
        out = next(r for r, row in enumerate(screen.table.rows) if row.get("is_fake") and not row["counted"])
        assert t.item(out, col["doc_no"]).background().color().name().upper() == mod.FAKE_BG.upper()
        screen.fake_check.setChecked(False)
        # الفلاتر: العميل (وعمود العميل بيستخبى) · المخزن · النوع · من غير رقم إلكتروني · المسودات · البحث
        screen.customer_edit.set_value(env["other"])
        assert "customer" not in shown(screen) and "مؤسسة الفجر" in screen.title_label.text()
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["B"], no["IN"]]
        screen.customer_edit.set_value(mod.ALL_ID)
        screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["site"]))
        assert {r["doc_no"] for r in screen.table.rows if r["kind"] == "line"} == {no["B"]}
        assert "مخزن الموقع" in screen.title_label.text()
        screen.warehouse_combo.setCurrentIndex(0)
        screen.kind_combo.setCurrentIndex(screen.kind_combo.findData("return"))
        assert [r["kind"] for r in screen.table.rows] == ["line", "grand"]
        screen.kind_combo.setCurrentIndex(0)
        screen.noe_check.setChecked(True)
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["C"], no["S"]]
        screen.noe_check.setChecked(False)
        screen.drafts_check.setChecked(True)
        assert any(r.get("is_draft") for r in screen.table.rows) and "شامل المسودات" in screen.summary_label.text()
        screen.drafts_check.setChecked(False)
        screen.category_edit.set_value(env["install"])
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["S"]]
        screen.category_edit.set_value(mod.ALL_ID)
        screen.find_edit.setText("PO-1")
        screen.run()
        assert {r["doc_no"] for r in screen.table.rows if r["kind"] == "line"} == {no["A"]}
        screen.find_edit.clear()
        # دبل كليك ← الفاتورة / المرتجع / الإذن في شاشته
        rows = screen.table.rows
        back = next(r for r, row in enumerate(rows) if row.get("is_return"))
        screen._on_double_click(back, 0)
        assert opened == [("sales_returns", None), ("load", env["ret"])]
        screen._on_double_click(0, 0)
        assert opened[-2:] == [("sales_invoices", None), ("load", env["inv"]["A"])]
        fake_row = next(r for r, row in enumerate(rows) if row.get("is_fake"))
        screen._on_double_click(fake_row, 0)
        assert opened[-2:] == [("fake_dispatches", None), ("load", env["fd"]["IN"])]
        # ⚙ الأعمدة: إظهار التكلفة والربح والمخزن · إخفاء التاريخ ← الكلام بيتنقل · بيتحفظ · الإكسل بالظاهر بس
        assert "في «كل العملاء» بس" in screen.column_actions["customer"].text()
        assert not screen.column_actions["item"].isEnabled()
        for key in ("warehouse", "cost", "profit"):
            screen.column_actions[key].setChecked(True)
        screen.column_actions["doc_date"].setChecked(False)
        assert {"warehouse", "cost", "profit"} <= set(shown(screen)) and "doc_date" not in shown(screen)
        assert screen._anchor == "doc_no"
        grand = len(screen.table.rows) - 1
        assert "صافي المبيعات" in t.item(grand, col["doc_no"]).text()
        assert t.columnSpan(grand, col["doc_no"]) == screen.MONEY_START - col["doc_no"]
        assert t.item(grand, col["profit"]).text() == "2,320.00" and t.item(grand, col["cost"]).text() == "1,100.00"
        fake_row = next(r for r, row in enumerate(screen.table.rows) if row.get("is_fake"))
        assert t.item(fake_row, col["cost"]).text() == "" and t.item(fake_row, col["profit"]).text() == ""
        saved = env["prefs"].get("sales_report.columns")
        assert "cost" in saved and "doc_date" not in saved
        again = make_screen(env)
        try:
            assert again.visible_keys == saved
        finally:
            again.close()
            again.deleteLater()
        target = tmp_path / "sal.xlsx"
        monkeypatch.setattr("app.ui.screens.sales_report_screen.QFileDialog.getSaveFileName",
                            lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        assert target.exists() and "اتصدّر" in env["shown"][-1]
        from openpyxl import load_workbook

        ws = load_workbook(target).active
        assert [c.value for c in ws[1]] == [dict(screen.COLUMNS)[k] for k in shown(screen)]
        assert ws.cell(ws.max_row, 1).value.startswith("صافي المبيعات")
        screen.reset_columns()
        assert shown(screen) == list(mod.DEFAULT_COLUMNS)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_pages_and_export_have_everything(env, monkeypatch, tmp_path):
    """200 في الصفحة (2026-12-22)، والإجماليات والتصدير من أي صفحة على التقرير كله."""
    from app.services import sales_report_service
    from app.ui.screens import sales_report_screen
    from tests.helpers import check_screen_pages

    assert sales_report_screen.PAGE_SIZE == sales_report_service.PAGE_SIZE == 200
    screen = make_screen(env)
    try:
        set_year(screen)
        check_screen_pages(screen, sales_report_screen, monkeypatch, tmp_path, size=2)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.sales_report.view"})
    screen = make_screen(env)
    try:
        assert screen.result is not None and not screen.export_button.isEnabled()
    finally:
        screen.close()
        screen.deleteLater()


def test_menu_and_registry(env):
    from app.services import navigation_service as nav
    from app.services import permission_registry as reg
    from app.ui.screen_registry import SCREEN_FACTORIES

    target = reg.find_target("rep", "sales_report")
    assert target.kind == "report" and target.action_codes() == ("view", "export") and target.icon == "📊"
    assert "sales_report" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "sales_report")
    assert item is not None and item["module"] == "rep" and item["title"] == "تقرير المبيعات"


def test_sec01_sales_report_redacts_and_invalidates_cost_preview(env):
    from app.database.db import Database
    from app.repositories.security_repository import SecurityRepository
    from app.services.user_service import UserService

    db = env["db"]
    uid = UserService(db).create_user({"username": "reporter"}, "pw")
    repo = SecurityRepository(db)
    ids = {p["permission_code"]: p["id"] for p in repo.list_permissions()}
    cost = ids["sales.sales_invoices.show_cost"]
    for pid in (ids["rep.sales_report.view"], ids["rep.sales_report.export"], cost):
        repo.set_user_permission(uid, pid, True)
    assert AuthService(db).login("reporter", "pw").ok
    screen = make_screen(env)
    other = Database(db.settings)
    try:
        screen.set_column_visible("profit", True)
        request = screen._make_print_request()
        request.authorize()
        SecurityRepository(other).set_user_permission(uid, cost, False)
        with pytest.raises(PermissionDenied):
            request.authorize()
        report = env["service"].report(Y0, Y1)
        assert report["rows"] and report["cost"] is report["profit"] is None
        assert all(row["cost"] is row["profit"] is None for row in report["rows"])
        assert "profit" not in screen.shown_keys()
    finally:
        other.close()
        screen.close()
        screen.deleteLater()


def test_bug01_invalid_trade_filter_cannot_refresh_or_export(env, monkeypatch):
    from PySide6.QtTest import QTest
    from unittest.mock import Mock

    screen = make_screen(env)
    try:
        set_year(screen)
        query = Mock(wraps=screen.service.report)
        monkeypatch.setattr(screen.service, "report", query)
        edit = screen.from_edit
        previous = edit.date()
        edit.setCurrentSection(edit.Section.DaySection)
        QTest.keyClicks(edit, "31/04/2026")
        screen.run()
        screen.refresh_list()
        assert not query.called and screen.result is None
        screen.preview_report()
        screen.export_excel()
        assert not query.called and screen.result is None and not screen.table.rows
        assert not screen.export_button.isEnabled() and not screen.print_button.isEnabled()
        edit.setDate(previous)
        assert screen.result and query.called and screen.export_button.isEnabled()
    finally:
        screen.deleteLater()


def test_goods_kind_is_the_line_stock_not_the_invoice(env, monkeypatch, tmp_path):
    """عمود «نوع البضاعة»: كل سطر من أنهي رصيد، حتى لو نوع الفاتورة غيره — ومخفي في «⚙ الأعمدة»."""
    from openpyxl import load_workbook

    from app.ui.screens import sales_report_screen as mod

    day = D(2026, 4, 1)
    supplier = env["db"].fetch_value("SELECT id FROM party.suppliers WHERE seq = 1")
    PurchaseInvoiceService(env["db"]).save_draft(None, {
        "invoice_date": day, "supplier_id": supplier, "warehouse_id": env["site"], "currency_code": "EGP",
        "due_date": day, "stock_kind": "statement",
        "lines": [{"item_id": env["lamp"], "qty": "5", "unit_price": "20"}]}, post=True)
    sales = SalesInvoiceService(env["db"])
    sid = sales.save_draft(None, with_costs(sales, {
        "invoice_date": day, "customer_id": env["cust"], "warehouse_id": env["main"], "currency_code": "EGP",
        "due_date": day, "lines": [
            {"item_id": env["lamp"], "qty": "2", "unit_price": "40"},
            {"item_id": env["lamp"], "qty": "1", "unit_price": "40", "warehouse_id": env["site"],
             "stock_kind": "statement"},
            {"item_id": env["service_item"], "qty": "1", "unit_price": "10"}]}), post=True)
    r = env["service"].report(day, day)
    assert [(x["stock_kind"], x["goods_kind"]) for x in r["rows"] if x["kind"] == "line"] == [
        ("فاتورة", "فاتورة"), ("فاتورة", "بيان"), ("فاتورة", "")]                 # الخدمة مالهاش بضاعة
    rows = [x for x in env["service"].report(Y0, Y1, include_fake=True)["rows"] if x["kind"] == "line"]
    assert all(x["goods_kind"] == x["stock_kind"] for x in rows if x["doc_kind"] in ("return", "fake"))
    screen = make_screen(env)
    try:
        assert "goods_kind" not in shown(screen) and shown(screen) == list(mod.DEFAULT_COLUMNS)
        set_year(screen)
        screen.set_column_visible("goods_kind", True)
        col = [k for k, _t in screen.COLUMNS].index("goods_kind")
        texts = [screen.table.item(i, col).text() for i, x in enumerate(screen.table.rows)
                 if x["kind"] == "line" and x["doc_id"] == sid and x["doc_kind"] == "sale"]
        assert texts == ["فاتورة", "بيان", ""]
        assert ("goods_kind", "نوع البضاعة") in screen._make_print_request().columns
        target = tmp_path / "goods.xlsx"
        monkeypatch.setattr(mod.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        sheet = list(load_workbook(target).active.values)
        at = sheet[0].index("نوع البضاعة")
        assert {"فاتورة", "بيان"} <= {x[at] for x in sheet[1:]}
    finally:
        screen.close()
        screen.deleteLater()
