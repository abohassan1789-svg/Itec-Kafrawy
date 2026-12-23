"""اختبارات «💸 تقرير سندات الصرف» (المرحلة 12 — النموذج 1 «سطر لكل سند»).

البيانات (وهمية — 2026): فاتورتين للدلتا (1,140 و 570) وفاتورة دولار لجلوبال (100$ بسعر 48) ← سند الدلتا من الخزنة
(سدّد الفاتورة الأولى · دفتر 3301 · PRJ-T) · سند الدلتا من البنك (1,000: سدّد التانية والباقي 430 دفعة مقدمة) · سند النيل
من الخزنة (300 دفعة مقدمة كلها) · سند جلوبال من خزنة الدولار (100$ بسعر 49 ← فرق عملة 100) · مسودة · وسند 2025 برة
الفترة.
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
from app.services.payment_report_service import PaymentReportService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.user_prefs_service import UserPrefsService
from app.services.voucher_service import VoucherService
from app.ui.common import messages
from tests.helpers import check_paged_report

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
    db.execute("UPDATE core.currencies SET is_active = true WHERE code = 'USD'")
    db.execute("INSERT INTO core.exchange_rates (currency_id, rate_date, rate) "
               "SELECT id, '2025-01-01', 48 FROM core.currencies WHERE code = 'USD'")
    db.execute("UPDATE cash.treasuries SET currency_code = 'USD' WHERE code = 'TRS-002'")   # خزنة بالدولار
    group = one(db, "SELECT group_id FROM party.suppliers WHERE seq = 0")
    sup = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                  "VALUES (1, 'شركة الدلتا للكابلات', %s, 'EGP') RETURNING id", group)
    other = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                    "VALUES (2, 'مؤسسة النيل للتوريدات', %s, 'EGP') RETURNING id", group)
    usd_sup = one(db, "INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                      "VALUES (3, 'شركة جلوبال للتحكم', %s, 'USD') RETURNING id", group)
    center = one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    prj = one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code) "
                  "VALUES ('PRJ-T', 'توريدات مشروع البرج', %s, 'EGP') RETURNING id", center)
    vat14 = one(db, "SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
    exempt = one(db, "SELECT id FROM acc.tax_codes WHERE code = 'EXEMPT'")
    main = one(db, "SELECT id FROM inv.warehouses WHERE is_default")
    box = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")
    usd_box = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-002'")
    bank = one(db, "SELECT id FROM cash.bank_accounts WHERE code = 'BNK-001-01'")
    cable = one(db, "INSERT INTO inv.items (seq, name, unit_id, tax_code_id) VALUES (1, 'كابل نحاس 4×16', "
                    "(SELECT id FROM inv.units WHERE is_default LIMIT 1), %s) RETURNING id", vat14)
    purch = PurchaseInvoiceService(db)

    def invoice(day, supplier, qty, price, tax=vat14, **extra):
        return purch.save_draft(None, {"invoice_date": day, "supplier_id": supplier, "warehouse_id": main,
                                       "currency_code": "EGP", "due_date": day + dt.timedelta(days=30),
                                       "lines": [{"item_id": cable, "qty": qty, "unit_price": price,
                                                  "tax_code_id": tax}]} | extra, post=True)

    inv = {"A": invoice(D(2026, 2, 1), sup, "10", "100"), "B": invoice(D(2026, 2, 3), sup, "1", "500"),
           "U": invoice(D(2026, 2, 4), usd_sup, "10", "10", tax=exempt, currency_code="USD", fx_rate="48"),
           "OLD": invoice(D(2025, 12, 1), sup, "1", "50", tax=exempt)}
    pv = VoucherService("payment", db)

    def pay(day, supplier, amount, allocations=(), post=True, **kw):
        data = {"voucher_date": day, "party_id": supplier, "source_kind": "treasury", "treasury_id": box,
                "bank_account_id": None, "amount": amount, "description": "سداد فواتير", "currency_code": "EGP",
                "allocations": [{"purchase_invoice_id": i, "amount": a} for i, a in allocations]} | kw
        return pv.save_draft(None, data, post=post)

    v = {"OLD": pay(D(2025, 12, 20), sup, "50", [(inv["OLD"], "50")]),
         "T": pay(D(2026, 2, 5), sup, "1140", [(inv["A"], "1140")], paper_no="3301", project_id=prj,
                  description="سداد فاتورة الكابلات"),
         "B": pay(D(2026, 2, 10), sup, "1000", [(inv["B"], "570")], source_kind="bank", treasury_id=None,
                  bank_account_id=bank, description="تحويل بنكي — فاتورة فبراير"),
         "N": pay(D(2026, 2, 12), other, "300", description="دفعة مقدمة — توريدات مارس"),
         "U": pay(D(2026, 2, 15), usd_sup, "100", [(inv["U"], "100")], currency_code="USD", fx_rate="49",
                  treasury_id=usd_box, description="تحويل دولار — لوحة MCC"),
         "DRAFT": pay(D(2026, 2, 20), other, "77", post=False)}
    no = {k: one(db, "SELECT coalesce(voucher_no, 'مسودة ' || draft_no) FROM cash.supplier_payments WHERE id = %s",
                 x) for k, x in v.items()}
    no.update({f"inv_{k}": one(db, "SELECT invoice_no FROM purch.purchase_invoices WHERE id = %s", x)
               for k, x in inv.items()})
    bank_name = one(db, "SELECT a.name_ar FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id "
                        "WHERE b.id = %s", bank)
    yield {"db": db, "shown": shown, "service": PaymentReportService(db), "prefs": UserPrefsService(db),
           "sup": sup, "other": other, "usd_sup": usd_sup, "prj": prj, "box": box, "usd_box": usd_box,
           "bank": bank, "bank_name": bank_name, "v": v, "no": no}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def lines_of(res):
    return [r for r in res["rows"] if r["kind"] == "line"]


def docs_of(res):
    return [r["doc_no"] for r in lines_of(res)]


# ---- التقرير -------------------------------------------------------------------
def test_report_lines_and_totals(env):
    res = env["service"].report(Y0, Y1)
    no = env["no"]
    assert res["is_all"] and res["supplier"] is None
    assert docs_of(res) == [no["T"], no["B"], no["N"], no["U"]]                 # بالتاريخ · من غير 2025 والمسودة
    assert (res["treasury"]["docs"], res["treasury"]["amount"]) == (3, D_("6340"))   # 1,140 + 300 + 4,900
    assert (res["bank"]["docs"], res["bank"]["amount"]) == (1, D_("1000"))
    assert (res["docs"], res["amount"], res["advance"], res["fx_diff"]) == (4, D_("7340"), D_("730"), D_("100"))
    ls = lines_of(res)
    t = ls[0]
    assert t["supplier"] == "شركة الدلتا للكابلات" and t["source"].startswith("💵") and t["amount"] == 1140
    assert t["invoices"] == no["inv_A"] and t["advance"] == 0 and t["fx_diff"] == 0
    assert (t["paper_no"], t["project"], t["description"]) == ("3301", "PRJ-T", "سداد فاتورة الكابلات")
    assert t["amount_fc"] is None and t["fc"] == "" and t["currency"] == "EGP"
    b = ls[1]                                                     # بنك: سدّد فاتورة والباقي دفعة مقدمة
    assert b["source_kind"] == "bank" and b["source"] == f"🏦 {env['bank_name']}"
    assert (b["amount"], b["invoices"], b["advance"]) == (1000, no["inv_B"], 430)
    n = ls[2]
    assert n["invoices"] == "" and n["advance"] == 300
    u = ls[3]                                                     # دولار بسعر 49 والفاتورة بسعر 48
    assert (u["amount"], u["amount_fc"], u["fx_rate"], u["currency"]) == (4900, 100, "49", "USD")
    assert u["fx_diff"] == 100 and u["advance"] == 0 and u["fc"] == "100.00 USD × 49"
    tails = [r for r in res["rows"] if r["kind"] != "line"]
    assert [r["kind"] for r in tails] == ["total_treasury", "total_bank", "grand"]
    assert tails[0]["amount"] == 6340 and tails[1]["amount"] == 1000 and tails[2]["amount"] == 7340
    assert "3 سند" in tails[0]["label"] and "إجمالي المصروف" in tails[2]["label"] and tails[2]["advance"] == 730


def test_filters(env):
    s, no = env["service"], env["no"]
    res = s.report(Y0, Y1, supplier_id=env["sup"])
    assert not res["is_all"] and res["supplier"]["name"] == "شركة الدلتا للكابلات"
    assert docs_of(res) == [no["T"], no["B"]]
    # صرف من · الخزنة / البنك · العملة
    res = s.report(Y0, Y1, source_kind="bank")
    assert docs_of(res) == [no["B"]] and [r["kind"] for r in res["rows"]] == ["line", "grand"]
    assert docs_of(s.report(Y0, Y1, source_kind="treasury")) == [no["T"], no["N"], no["U"]]
    assert docs_of(s.report(Y0, Y1, treasury_id=env["usd_box"])) == [no["U"]]
    assert docs_of(s.report(Y0, Y1, bank_account_id=env["bank"])) == [no["B"]]
    assert docs_of(s.report(Y0, Y1, currency_code="USD")) == [no["U"]]
    # أمر التوريد · فيها دفعة مقدمة · المسودات
    assert docs_of(s.report(Y0, Y1, project_id=env["prj"])) == [no["T"]]
    assert docs_of(s.report(Y0, Y1, with_advance=True)) == [no["B"], no["N"]]
    res = s.report(Y0, Y1, include_drafts=True)
    assert no["DRAFT"] in docs_of(res) and next(r for r in lines_of(res) if r["is_draft"])["amount"] == 77
    # البحث: رقم السند / المورد / البيان / رقم الدفتر / رقم الفاتورة
    assert docs_of(s.report(Y0, Y1, search="3301")) == [no["T"]]
    assert docs_of(s.report(Y0, Y1, search="النيل")) == [no["N"]]
    assert docs_of(s.report(Y0, Y1, search="MCC")) == [no["U"]]
    assert docs_of(s.report(Y0, Y1, search=no["inv_B"])) == [no["B"]]
    assert docs_of(s.report(Y0, Y1, search=no["T"])) == [no["T"]]
    assert s.report(Y0, Y1, search="مفيش حاجة كده")["rows"] == []
    # الفترة: 2025 بس
    assert docs_of(s.report(D(2025, 1, 1), D(2025, 12, 31))) == [no["OLD"]]
    with pytest.raises(BusinessError):
        s.report(Y0, Y1, source_kind="cheque")


def test_paging(env):
    s = env["service"]
    first = s.report(Y0, Y1, page=1, page_size=3)
    assert first["pages"] == 2 and len(first["rows"]) == 3 and all(r["kind"] == "line" for r in first["rows"])
    last = s.report(Y0, Y1, page=2, page_size=3)
    assert [r["kind"] for r in last["rows"]] == ["line", "total_treasury", "total_bank", "grand"]
    assert last["amount"] == first["amount"] == D_("7340")
    assert s.report(Y0, Y1, page=9, page_size=3, supplier_id=env["other"])["page"] == 1
    assert len(lines_of(s.report(Y0, Y1, page_size=None))) == 4


def test_pages_are_the_full_report_cut_in_pages(env):
    """المرحلة 11 من إصلاح الأداء: سندات الصفحة بتتحدّد الأول وتفاصيلها هي بس — والنتيجة هي هي."""
    s = env["service"]
    period = {"date_from": D(2025, 1, 1), "date_to": Y1}
    cases = [period, {**period, "include_drafts": True}, {**period, "with_advance": True},
             {**period, "source_kind": "treasury"}, {**period, "supplier_id": env["other"]},
             {**period, "search": "فاتورة"}, {**period, "search": "3301"},
             {**period, "search": "دفعة", "with_advance": True, "include_drafts": True}]
    check_paged_report(env["db"], s.report, cases, ("docs", "amount", "advance", "fx_diff", "treasury", "bank"),
                       "string_agg")


def test_default_period_and_choices(env):
    service = env["service"]
    assert service.default_period(D(2026, 12, 11)) == (D(2026, 11, 1), D(2026, 12, 31))
    assert service.report()["date_from"] == service.default_period()[0]
    kinds = {s["kind"] for s in service.sources()}
    assert kinds == {"treasury", "bank"} and service.currencies() == ["EGP", "EUR", "USD"]


def test_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False}, set())
    with pytest.raises(PermissionDenied):
        env["service"].report(Y0, Y1)
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.payment_vouchers_report.%%'")}
    assert codes == {"rep.payment_vouchers_report.view", "rep.payment_vouchers_report.export"}


# ---- الشاشة ----------------------------------------------------------------
def make_screen(env, opened=None):
    from app.ui.screens.payment_report_screen import PaymentReportScreen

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

    return PaymentReportScreen(env["service"], opener=opener, prefs=env["prefs"])


def set_year(screen):
    screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
    screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))


def shown(screen):
    return [screen.COLUMNS[c][0] for c in range(screen.table.columnCount()) if not screen.table.isColumnHidden(c)]


def test_screen(env, monkeypatch, tmp_path):
    from app.ui.screens import payment_report_screen as mod

    no = env["no"]
    opened: list = []
    screen = make_screen(env, opened)
    try:
        # بيفتح على كل الموردين وآخر شهرين · الأعمدة الافتراضية (الفواتير مقفولة — رد المستخدم)
        f = screen.filters()
        assert f["supplier_id"] is None and (f["date_from"], f["date_to"]) == env["service"].default_period()
        assert screen.period_buttons.checkedButton().text() == "آخر شهرين" and screen.result["is_all"]
        assert shown(screen) == list(mod.DEFAULT_COLUMNS) and "invoices" not in shown(screen)
        assert not screen.new_button.isVisible() and not screen.search.isVisibleTo(screen)
        set_year(screen)
        t, rows = screen.table, screen.table.rows
        assert [r["kind"] for r in rows] == ["line"] * 4 + ["total_treasury", "total_bank", "grand"]
        assert screen.cards["docs"][0].text() == "4" and screen.cards["treasury"][0].text() == "6,340.00"
        assert screen.cards["bank"][0].text() == "1,000.00" and screen.cards["advance"][0].text() == "730.00"
        assert screen.cards["total"][0].text() == "7,340.00" and "فرق عملة 100.00" in screen.cards["total"][1].text()
        assert "3 من خزائن · 1 من بنوك" in screen.cards["docs"][1].text()
        col = {k: c for c, (k, _t) in enumerate(screen.COLUMNS)}
        assert t.item(0, col["doc_no"]).text() == no["T"] and t.item(0, col["amount"]).text() == "1,140.00"
        assert t.item(3, col["amount"]).text() == "4,900.00" and t.item(3, col["amount"]).toolTip() == "100.00 USD × 49"
        grand = len(rows) - 1
        assert "إجمالي المصروف" in t.item(grand, 0).text() and t.columnSpan(grand, 0) == screen.MONEY_START
        assert t.item(grand, col["amount"]).text() == "7,340.00"
        assert "4 سند" in screen.count_label.text()
        # الفلاتر: المورد (وعمود المورد بيستخبى) · صرف من ← قايمة الخزائن / البنوك · العملة · فيها دفعة مقدمة
        screen.supplier_edit.set_value(env["other"])
        assert "supplier" not in shown(screen) and "مؤسسة النيل" in screen.title_label.text()
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["N"]]
        screen.supplier_edit.set_value(mod.ALL_ID)
        # خانة المورد: الموقوف بيتختار في التقرير بعلامته، و«تحديث» بيسيبه مختار
        env["db"].execute("UPDATE party.suppliers SET is_active = false WHERE id = %s", [env["other"]])
        screen.supplier_edit.setText("مؤسسة النيل")
        screen.supplier_edit.editingFinished.emit()
        assert screen.supplier_edit.currentData() == env["other"] and screen.supplier_edit.completer() is None
        screen.refresh_screen()
        assert screen.filters()["supplier_id"] == env["other"] and screen.supplier_edit.text().endswith("(موقوف)")
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["N"]]
        screen.supplier_edit.set_value(mod.ALL_ID)
        screen.kind_combo.setCurrentIndex(screen.kind_combo.findData("bank"))
        assert all(str(screen.source_combo.itemData(i)).startswith("bank:")
                   for i in range(1, screen.source_combo.count()))
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["B"]]
        screen.kind_combo.setCurrentIndex(0)
        screen.source_combo.setCurrentIndex(screen.source_combo.findData(f"treasury:{env['usd_box']}"))
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["U"]]
        screen.source_combo.setCurrentIndex(0)
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("USD"))
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["U"]]
        screen.currency_combo.setCurrentIndex(0)
        screen.adv_check.setChecked(True)
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["B"], no["N"]]
        assert "فيها دفعة مقدمة" in screen.title_label.text()
        screen.adv_check.setChecked(False)
        screen.drafts_check.setChecked(True)
        assert any(r.get("is_draft") for r in screen.table.rows) and "شامل المسودات" in screen.summary_label.text()
        screen.drafts_check.setChecked(False)
        screen.find_edit.setText("3301")
        screen.run()
        assert [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"] == [no["T"]]
        screen.find_edit.clear()
        # دبل كليك ← السند في شاشته
        screen._on_double_click(1, 0)
        assert opened == [("supplier_payments", None), ("load", env["v"]["B"])]
        # ⚙ الأعمدة: إظهار الفواتير والدفعة المقدمة · إخفاء التاريخ ← الكلام بيتنقل · بيتحفظ · الإكسل بالظاهر بس
        assert "في «كل الموردين» بس" in screen.column_actions["supplier"].text()
        assert not screen.column_actions["doc_no"].isEnabled()
        for key in ("invoices", "advance", "fx_diff"):
            screen.column_actions[key].setChecked(True)
        screen.column_actions["doc_date"].setChecked(False)
        assert {"invoices", "advance", "fx_diff"} <= set(shown(screen)) and "doc_date" not in shown(screen)
        assert screen._anchor == "doc_no"
        grand = len(screen.table.rows) - 1
        assert "إجمالي المصروف" in t.item(grand, col["doc_no"]).text()
        assert t.columnSpan(grand, col["doc_no"]) == screen.MONEY_START - col["doc_no"]
        assert t.item(grand, col["advance"]).text() == "730.00" and t.item(grand, col["fx_diff"]).text() == "100.00"
        assert t.item(1, col["invoices"]).text() == no["inv_B"]
        saved = env["prefs"].get("payment_vouchers_report.columns")
        assert "invoices" in saved and "doc_date" not in saved
        again = make_screen(env)
        try:
            assert again.visible_keys == saved
        finally:
            again.close()
            again.deleteLater()
        target = tmp_path / "pv.xlsx"
        monkeypatch.setattr("app.ui.screens.payment_report_screen.QFileDialog.getSaveFileName",
                            lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        assert target.exists() and "اتصدّر" in env["shown"][-1]
        from openpyxl import load_workbook

        ws = load_workbook(target).active
        assert [c.value for c in ws[1]] == [dict(screen.COLUMNS)[k] for k in shown(screen)]
        assert ws.cell(ws.max_row, 1).value.startswith("إجمالي المصروف")
        screen.reset_columns()
        assert shown(screen) == list(mod.DEFAULT_COLUMNS)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_pages_and_export_have_everything(env, monkeypatch, tmp_path):
    """200 في الصفحة (2026-12-23)، والإجماليات والتصدير من أي صفحة على التقرير كله."""
    from app.services import payment_report_service
    from app.ui.screens import payment_report_screen
    from tests.helpers import check_screen_pages

    assert payment_report_screen.PAGE_SIZE == payment_report_service.PAGE_SIZE == 200
    screen = make_screen(env)
    try:
        set_year(screen)
        check_screen_pages(screen, payment_report_screen, monkeypatch, tmp_path, size=2)
    finally:
        screen.close()
        screen.deleteLater()


def test_currency_filter_lists_registered_currencies(env):
    """فلتر العملة = العملات المتسجّلة من غير مسح السندات (الأساسية الأول) — واللي مالهاش سندات رسالة فاضية."""
    screen = make_screen(env)
    try:
        set_year(screen)
        combo = screen.currency_combo
        assert [combo.itemData(i) for i in range(combo.count())] == [None, "EGP", "EUR", "USD"]
        combo.setCurrentIndex(combo.findData("EUR"))
        assert screen.result["docs"] == 0 and "مفيش سندات" in screen.count_label.text()
        screen.refresh_screen()
        assert combo.currentData() == "EUR" and env["shown"] == []
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.payment_vouchers_report.view"})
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

    target = reg.find_target("rep", "payment_vouchers_report")
    assert target.kind == "report" and target.action_codes() == ("view", "export") and target.icon == "💸"
    assert "payment_vouchers_report" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "payment_vouchers_report")
    assert item is not None and item["module"] == "rep" and item["title"] == "تقرير سندات الصرف"
    group = next(g for g in reg.section("rep").groups if any(t.code == "payment_vouchers_report" for t in g.targets))
    assert group.title == "الخزينة والسندات" and group.icon == "🏦"                  # جروب جديد (رد المستخدم)
