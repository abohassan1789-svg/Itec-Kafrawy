"""اختبارات «🧾 تقرير المشتريات والمرتجعات» (المرحلة 12 — النموذج 1 «سطر لكل صنف»).

البيانات (وهمية — 2026): فاتورة الدلتا (كابل بخصم 10% + لمبة · رقم إلكتروني · PRJ-P) · بيان النيل (نقدي من الخزنة ·
مخزن الموقع · من غير ضريبة) · فاتورة الدلتا بالدولار (من غير رقم إلكتروني) · فاتورة خدمة تركيب · مرتجع كابل من
الفاتورة الأولى (تالف) · مسودة · وفاتورة 2025 برة الفترة.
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
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.purchase_report_service import PurchaseReportService
from app.services.purchase_return_service import PurchaseReturnService
from app.services.user_prefs_service import UserPrefsService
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
    sup = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                  "VALUES (1, 'شركة الدلتا للكابلات', %s, 'EGP') RETURNING id", group)
    other = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                    "VALUES (2, 'مؤسسة النيل للتوريدات', %s, 'EGP') RETURNING id", group)
    center = one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    prj = one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code) "
                  "VALUES ('PRJ-P', 'توريدات مشروع البرج', %s, 'EGP') RETURNING id", center)
    vat14 = one(db, "SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
    main = one(db, "SELECT id FROM inv.warehouses WHERE is_default")
    site = one(db, "INSERT INTO inv.warehouses (seq, name_ar) VALUES (3, 'مخزن الموقع') RETURNING id")
    panel, abb = (one(db, "SELECT id FROM inv.item_categories WHERE seq = %s", s) for s in (5, 6))
    bms, install = (one(db, "SELECT id FROM inv.item_categories WHERE seq = %s", s) for s in (1, 2))
    cable = item(db, "كابل نحاس 4×16", abb)
    lamp = item(db, "لمبة LED 18 وات", bms)
    service = item(db, "خدمة تركيب ومعايرة", install, is_service=True)
    box = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")
    damaged = one(db, "SELECT id FROM purch.return_reasons WHERE name_ar = 'تالف / مكسور'")
    purch = PurchaseInvoiceService(db)

    def invoice(day, supplier, lines, **extra):
        return purch.save_draft(None, {"invoice_date": day, "supplier_id": supplier, "warehouse_id": main,
                                       "currency_code": "EGP", "due_date": day, "lines": lines} | extra, post=True)

    inv = {}
    inv["OLD"] = invoice(D(2025, 12, 20), sup, [{"item_id": lamp, "qty": "1", "unit_price": "10",
                                                  "tax_code_id": vat14}])
    inv["A"] = invoice(D(2026, 2, 1), sup, [
        {"item_id": cable, "qty": "10", "unit_price": "100", "discount_pct": "10", "tax_code_id": vat14},
        {"item_id": lamp, "qty": "5", "unit_price": "40", "tax_code_id": vat14}],
        project_id=prj, supplier_invoice_no="DL-1", e_invoice_no="EG-24020101")
    inv["B"] = invoice(D(2026, 2, 5), other, [{"item_id": lamp, "qty": "20", "unit_price": "50",
                                                "warehouse_id": site}],
                       stock_kind="statement", pay_kind="cash", source_kind="treasury", treasury_id=box,
                       warehouse_id=site)
    inv["C"] = invoice(D(2026, 2, 10), sup, [{"item_id": cable, "qty": "2", "unit_price": "10",
                                               "tax_code_id": vat14}], currency_code="USD", fx_rate="50")
    inv["S"] = invoice(D(2026, 3, 1), sup, [{"item_id": service, "qty": "1", "unit_price": "500",
                                              "tax_code_id": vat14}])
    a_lines = purch.get_invoice(inv["A"])["lines"]
    ret = PurchaseReturnService(db).save_draft(None, {
        "return_date": D(2026, 2, 15), "supplier_id": sup, "warehouse_id": main, "currency_code": "EGP",
        "project_id": prj, "reason_id": damaged, "lines": [{"source_line_id": a_lines[0]["id"], "qty": "2"}]},
        post=True)
    inv["DRAFT"] = purch.save_draft(None, {"invoice_date": D(2026, 2, 20), "supplier_id": sup,
                                           "warehouse_id": main, "currency_code": "EGP", "due_date": D(2026, 2, 20),
                                           "lines": [{"item_id": lamp, "qty": "1", "unit_price": "999",
                                                      "tax_code_id": vat14}]}, post=False)
    no = {k: one(db, "SELECT coalesce(invoice_no, 'مسودة ' || draft_no) FROM purch.purchase_invoices "
                     "WHERE id = %s", v) for k, v in inv.items()}
    no["RET"] = one(db, "SELECT return_no FROM purch.purchase_returns WHERE id = %s", ret)
    yield {"db": db, "shown": shown, "service": PurchaseReportService(db), "prefs": UserPrefsService(db),
           "sup": sup, "other": other, "prj": prj, "main": main, "site": site, "cable": cable, "lamp": lamp,
           "service_item": service, "panel": panel, "abb": abb, "install": install, "inv": inv, "ret": ret,
           "no": no}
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
NET_P, VAT_P = D_("3600"), D_("364")                    # 1,100 + 1,000 (بيان) + 1,000 (دولار) + 500 (خدمة)
NET_R, VAT_R = D_("-180"), D_("-25.20")                 # 2 كابل × 90 (بعد خصم الفاتورة) + 14%


def test_report_lines_and_totals(env):
    res = env["service"].report(Y0, Y1)
    no = env["no"]
    assert res["is_all"] and res["supplier"] is None
    assert docs_of(res) == [no["A"], no["B"], no["C"], no["RET"], no["S"]]          # بالتاريخ · من غير 2025
    assert res["purchase"]["docs"] == 4 and res["purchase"]["lines"] == 5 and res["return"]["docs"] == 1
    assert (res["purchase"]["net"], res["purchase"]["vat"]) == (NET_P, VAT_P)
    assert (res["return"]["net"], res["return"]["vat"], res["return"]["total"]) == (NET_R, VAT_R, D_("-205.20"))
    assert res["net"] == NET_P + NET_R and res["vat"] == VAT_P + VAT_R and res["total"] == D_("3758.80")
    assert res["discount"] == 100 and res["lines"] == 6 and res["docs"] == 5
    ls = lines_of(res)
    cable = ls[0]
    assert cable["item_name"] == "كابل نحاس 4×16" and cable["qty"] == 10 and cable["price"] == 100
    assert (cable["discount"], cable["net"], cable["vat"], cable["total"]) == (100, 900, 126, 1026)
    assert cable["e_invoice_no"] == "EG-24020101" and cable["project"] == "PRJ-P" and cable["ref_no"] == "DL-1"
    assert cable["stock_kind"] == "فاتورة" and cable["pay_kind"] == "آجل" and cable["source_type"] == "purchase_invoice"
    statement = ls[2]
    assert statement["stock_kind"] == "بيان" and statement["pay_kind"] == "نقدي" and statement["vat"] == 0
    assert statement["warehouse"] == "مخزن الموقع" and statement["supplier"] == "مؤسسة النيل للتوريدات"
    usd = ls[3]
    assert usd["price"] == 500 and usd["net"] == 1000 and usd["total"] == 1140 and usd["fc"] == "22.80 USD × 50"
    back = ls[4]                                                 # المرتجع بالسالب وجنبه سببه والفاتورة الأصلية
    assert back["is_return"] and back["qty"] == -2 and back["net"] == -180 and back["total"] == D_("-205.20")
    assert back["reason"] == "تالف / مكسور" and back["source_no"] == no["A"] and "تالف" in back["item"]
    assert no["A"] in back["item"] and back["source_type"] == "purchase_return"
    assert ls[5]["is_service"] and ls[5]["warehouse"] == ""
    # صفوف الإجمالي في الآخر
    tails = [r for r in res["rows"] if r["kind"] != "line"]
    assert [r["kind"] for r in tails] == ["total_purchase", "total_return", "grand"]
    assert tails[0]["net"] == NET_P and tails[1]["total"] == D_("-205.20") and tails[2]["total"] == D_("3758.80")
    assert "4 فاتورة" in tails[0]["label"] and "صافي المشتريات" in tails[2]["label"]


def test_filters(env):
    s, no = env["service"], env["no"]
    assert docs_of(s.report(Y0, Y1, supplier_id=env["other"])) == [no["B"]]
    res = s.report(Y0, Y1, supplier_id=env["sup"])
    assert not res["is_all"] and res["supplier"]["name"] == "شركة الدلتا للكابلات"
    assert docs_of(s.report(Y0, Y1, item_id=env["cable"])) == [no["A"], no["C"], no["RET"]]
    # فئة الصنف = الفئة وكل اللي تحتها («Panel» ← «ABB»)
    assert docs_of(s.report(Y0, Y1, category_id=env["panel"])) == [no["A"], no["C"], no["RET"]]
    assert docs_of(s.report(Y0, Y1, category_id=env["install"])) == [no["S"]]
    # المخزن (طلب المستخدم) · أمر التوريد
    assert docs_of(s.report(Y0, Y1, warehouse_id=env["site"])) == [no["B"]]
    assert no["B"] not in docs_of(s.report(Y0, Y1, warehouse_id=env["main"]))
    assert docs_of(s.report(Y0, Y1, project_id=env["prj"])) == [no["A"], no["RET"]]
    # النوع · فاتورة / بيان · نقدي / آجل
    res = s.report(Y0, Y1, doc_kind="return")
    assert docs_of(res) == [no["RET"]] and [r["kind"] for r in res["rows"]][-1] == "grand"
    assert "إجمالي المرتجعات" in res["rows"][-1]["label"] and res["total"] == D_("-205.20")
    assert no["RET"] not in docs_of(s.report(Y0, Y1, doc_kind="purchase"))
    assert docs_of(s.report(Y0, Y1, stock_kind="statement")) == [no["B"]]
    assert docs_of(s.report(Y0, Y1, pay_kind="cash")) == [no["B"]]
    # من غير رقم إلكتروني = فواتير الشراء بس (مش البيان ولا المرتجع)
    assert docs_of(s.report(Y0, Y1, no_e_invoice=True)) == [no["C"], no["S"]]
    # المسودات · البحث (رقم المستند / المورد / رقم المورد / الصنف / الفاتورة الأصلية للمرتجع)
    res = s.report(Y0, Y1, include_drafts=True)
    assert no["DRAFT"] in docs_of(res) and next(r for r in lines_of(res) if r["is_draft"])["net"] == 999
    assert docs_of(s.report(Y0, Y1, search="DL-1")) == [no["A"]]
    assert docs_of(s.report(Y0, Y1, search=no["A"])) == [no["A"], no["RET"]]
    assert docs_of(s.report(Y0, Y1, search="تركيب")) == [no["S"]]
    assert s.report(Y0, Y1, search="مفيش حاجة كده")["rows"] == []
    # الفترة: 2025 بس ← الفاتورة القديمة
    assert docs_of(s.report(D(2025, 1, 1), D(2025, 12, 31))) == [no["OLD"]]
    with pytest.raises(BusinessError):
        s.report(Y0, Y1, doc_kind="sale")


def test_paging(env):
    s = env["service"]
    first = s.report(Y0, Y1, page=1, page_size=4)
    assert first["pages"] == 2 and len(first["rows"]) == 4 and all(r["kind"] == "line" for r in first["rows"])
    last = s.report(Y0, Y1, page=2, page_size=4)
    assert [r["kind"] for r in last["rows"]] == ["line", "line", "total_purchase", "total_return", "grand"]
    assert last["total"] == first["total"] == D_("3758.80")
    assert s.report(Y0, Y1, page=9, page_size=4, supplier_id=env["other"])["page"] == 1
    assert len(lines_of(s.report(Y0, Y1, page_size=None))) == 6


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
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.purchases_report.%%'")}
    assert codes == {"rep.purchases_report.view", "rep.purchases_report.export"}
