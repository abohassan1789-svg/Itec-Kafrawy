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
from app.repositories.report_pages import page_days
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError, PermissionDenied
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.purchase_report_service import PurchaseReportService
from app.services.purchase_return_service import PurchaseReturnService
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from tests.helpers import check_custom_plans, check_lines_report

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



def test_pages_and_totals_equal_the_lines(env):
    e = env
    check_lines_report(env["service"], [
        {}, {"include_drafts": True}, {"doc_kind": "purchase"}, {"doc_kind": "return"}, {"supplier_id": e["sup"]},
        {"item_id": e["cable"]}, {"category_id": e["panel"]}, {"warehouse_id": e["main"]}, {"project_id": e["prj"]},
        {"stock_kind": "statement"}, {"no_e_invoice": True}, {"search": "لمبة"}, {"search": "الدلتا للكابلات"}],
        date_from=Y0, date_to=Y1)


def test_search_across_fields(env):
    """البحث على النص كله ورا بعض (رقم المستند · المورد ورقمه · الصنف وكوده …) — حتى لو الكلام عدّى من خانة للتانية."""
    s, no = env["service"], env["no"]
    code = one(env["db"], "SELECT code FROM inv.items WHERE id = %s", env["cable"])
    find = lambda text: docs_of(s.report(Y0, Y1, search=text))  # noqa: E731
    assert find("للكابلات DL-1 كابل") == [no["A"]] and find(f"{code} EG-24") == [no["A"]]
    assert find(f"{code} {no['A']}") == [no["RET"]] and find("ك%نحاس") == [no["A"], no["C"], no["RET"]]
    assert find("للكابلات الدلتا") == [] and find("%") == docs_of(s.report(Y0, Y1))


def test_repeated_use_keeps_planning_for_the_filters(env):
    check_custom_plans(env["db"], lambda: env["service"].report(Y0, Y1))


def test_page_reads_its_days_only():
    """الصفحة بتعرف أيامها من عدد سطور كل يوم — من غير ما تقرا باقي الفترة."""
    a, b, c = D(2026, 1, 1), D(2026, 1, 2), D(2026, 1, 5)
    days = {c: 4, a: 3, b: 2}                                  # مش مترتبة
    assert page_days(days, 3, 0) == ([a], 0) and page_days(days, 3, 3) == ([b, c], 0)
    assert page_days(days, 2, 2) == ([a, b], 2) and page_days(days, 3, 6) == ([c], 1)
    assert page_days(days, 100, 0) == ([a, b, c], 0) and page_days(days, 3, 9) == ([], 0)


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


# ---- الشاشة ----------------------------------------------------------------
def make_screen(env, opened=None):
    from app.ui.screens.purchases_report_screen import PurchasesReportScreen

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

    return PurchasesReportScreen(env["service"], opener=opener, prefs=env["prefs"])


def set_year(screen):
    screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
    screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))


def shown(screen):
    return [screen.COLUMNS[c][0] for c in range(screen.table.columnCount()) if not screen.table.isColumnHidden(c)]


def test_screen(env, monkeypatch, tmp_path):
    from app.ui.screens import purchases_report_screen as mod

    no = env["no"]
    opened: list = []
    screen = make_screen(env, opened)
    try:
        # بيفتح على كل الموردين وآخر شهرين · الأعمدة الافتراضية
        f = screen.filters()
        assert f["supplier_id"] is None and (f["date_from"], f["date_to"]) == env["service"].default_period()
        assert screen.period_buttons.checkedButton().text() == "آخر شهرين" and screen.result["is_all"]
        assert shown(screen) == list(mod.DEFAULT_COLUMNS)
        assert not screen.new_button.isVisible() and not screen.search.isVisibleTo(screen)
        set_year(screen)
        t, rows = screen.table, screen.table.rows
        assert [r["kind"] for r in rows] == ["line"] * 6 + ["total_purchase", "total_return", "grand"]
        assert screen.cards["docs"][0].text() == "5" and screen.cards["purchase"][0].text() == "3,600.00"
        assert screen.cards["return"][0].text() == "180.00" and screen.cards["total"][0].text() == "3,758.80"
        assert screen.cards["vat"][0].text() == "338.80" and "4 فاتورة · 1 مرتجع" in screen.cards["docs"][1].text()
        col = {k: c for c, (k, _t) in enumerate(screen.COLUMNS)}
        assert t.item(0, col["doc_no"]).text() == no["A"] and t.item(0, col["qty"]).text() == "10"
        assert t.item(0, col["net"]).text() == "900.00" and t.item(0, col["total"]).text() == "1,026.00"
        back = next(r for r, row in enumerate(rows) if row.get("is_return"))
        assert t.item(back, col["total"]).text().endswith("-205.20") and "تالف" in t.item(back, col["item"]).text()
        grand = len(rows) - 1
        assert "صافي المشتريات" in t.item(grand, 0).text() and t.columnSpan(grand, 0) == screen.MONEY_START
        assert t.item(grand, col["total"]).text() == "3,758.80"
        assert "6 سطر في 5 مستند" in screen.count_label.text()
        # الفلاتر: المورد (وعمود المورد بيستخبى) · المخزن · النوع · من غير رقم إلكتروني · المسودات · البحث
        screen.supplier_edit.set_value(env["other"])
        assert "supplier" not in shown(screen) and "مؤسسة النيل" in screen.title_label.text()
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["B"]]
        screen.supplier_edit.set_value(mod.ALL_ID)
        # خانة المورد: الموقوف بيتختار في التقرير بعلامته، و«تحديث» بيسيبه مختار
        env["db"].execute("UPDATE party.suppliers SET is_active = false WHERE id = %s", [env["other"]])
        screen.supplier_edit.setText("مؤسسة النيل")
        screen.supplier_edit.editingFinished.emit()
        assert screen.supplier_edit.currentData() == env["other"] and screen.supplier_edit.completer() is None
        screen.refresh_screen()
        assert screen.filters()["supplier_id"] == env["other"] and screen.supplier_edit.text().endswith("(موقوف)")
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["B"]]
        screen.supplier_edit.set_value(mod.ALL_ID)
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
        screen.find_edit.setText("DL-1")
        screen.run()
        assert {r["doc_no"] for r in screen.table.rows if r["kind"] == "line"} == {no["A"]}
        screen.find_edit.clear()
        # دبل كليك ← الفاتورة / المرتجع في شاشتها
        screen._on_double_click(back, 0)
        assert opened == [("purchase_returns", None), ("load", env["ret"])]
        screen._on_double_click(0, 0)
        assert opened[-2:] == [("purchase_invoices", None), ("load", env["inv"]["A"])]
        # ⚙ الأعمدة: إظهار المخزن وأمر التوريد · إخفاء التاريخ ← الكلام بيتنقل · بيتحفظ · الإكسل بالظاهر بس
        assert "في «كل الموردين» بس" in screen.column_actions["supplier"].text()
        assert not screen.column_actions["item"].isEnabled()
        screen.column_actions["warehouse"].setChecked(True)
        screen.column_actions["e_invoice_no"].setChecked(True)
        screen.column_actions["doc_date"].setChecked(False)
        assert "warehouse" in shown(screen) and "doc_date" not in shown(screen) and screen._anchor == "doc_no"
        grand = len(screen.table.rows) - 1
        assert "صافي المشتريات" in t.item(grand, col["doc_no"]).text()
        assert t.columnSpan(grand, col["doc_no"]) == screen.MONEY_START - col["doc_no"]
        saved = env["prefs"].get("purchases_report.columns")
        assert "warehouse" in saved and "doc_date" not in saved
        again = make_screen(env)
        try:
            assert again.visible_keys == saved
        finally:
            again.close()
            again.deleteLater()
        target = tmp_path / "pur.xlsx"
        monkeypatch.setattr("app.ui.screens.purchases_report_screen.QFileDialog.getSaveFileName",
                            lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        assert target.exists() and "اتصدّر" in env["shown"][-1]
        from openpyxl import load_workbook

        ws = load_workbook(target).active
        assert [c.value for c in ws[1]] == [dict(screen.COLUMNS)[k] for k in shown(screen)]
        assert ws.cell(ws.max_row, 1).value.startswith("صافي المشتريات")
        screen.reset_columns()
        assert shown(screen) == list(mod.DEFAULT_COLUMNS)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_pages_and_export_have_everything(env, monkeypatch, tmp_path):
    """200 في الصفحة (2026-12-23)، والإجماليات والتصدير من أي صفحة على التقرير كله."""
    from app.services import purchase_report_service
    from app.ui.screens import purchases_report_screen
    from tests.helpers import check_screen_pages

    assert purchases_report_screen.PAGE_SIZE == purchase_report_service.PAGE_SIZE == 200
    screen = make_screen(env)
    try:
        set_year(screen)
        check_screen_pages(screen, purchases_report_screen, monkeypatch, tmp_path, size=2)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.purchases_report.view"})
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

    target = reg.find_target("rep", "purchases_report")
    assert target.kind == "report" and target.action_codes() == ("view", "export") and target.icon == "🧾"
    assert "purchases_report" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "purchases_report")
    assert item is not None and item["module"] == "rep" and item["title"] == "تقرير المشتريات"
