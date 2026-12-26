"""كروت الأرصدة في الواجهة الرئيسية: الأرقام زي كشوف الحسابات · كل كارت بصلاحيته · النافذة والتحديث."""
import re
from datetime import timedelta
from decimal import Decimal
from time import monotonic

import psycopg
import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

from app.database import db as database
from app.security.session import SESSION
from app.services import permission_registry as registry
from app.services.custody_service import CustodyService
from app.services.customer_statement_service import CustomerStatementService
from app.services.daily_summary_service import DailySummaryService
from app.services.home_cards_service import CARDS, HomeCardsService
from app.services.navigation_service import menu_tree
from app.services.supplier_statement_service import SupplierStatementService
from tests.test_customer_receipt_allocations import D1, D3, env, qapp, receipt, sell
from tests.test_custody import disb, emp, expense, settle

VIEW = {key: HomeCardsService.perm(key) for key in CARDS}
SLANG = re.compile(r"\b(مش|مفيش|عشان|دلوقتي|لحد|بتاع|اللي|دي|ده|لسه|تاني|اختار|زي|كده|بس|تمام|دوس)\b")


def wait(until, seconds=15):
    limit = monotonic() + seconds
    while not until():
        assert monotonic() < limit, "الحساب مااكتملش"
        QTest.qWait(5)


def clerk(*codes):
    SESSION.start({"id": SESSION.user_id, "username": "clerk", "is_admin": False, "full_access": False}, set(codes))


def cards(env, day=D3):
    return {c["key"]: c for c in HomeCardsService(env["db"]).cards(day)}


@pytest.fixture
def staff(env):
    """موظفين بياخدوا عهدة: 5,000 اتسوّى منها 1,200 · والتاني 700 اتسوّى منها 900 (له 200)."""
    db = env["db"]
    db.execute("UPDATE party.employees SET takes_custody = true")
    codes = [r["code"] for r in db.fetch_all("SELECT code FROM party.employees ORDER BY code")]
    while len(codes) < 3:
        db.execute("INSERT INTO party.employees (seq, name_ar, takes_custody) "
                   "VALUES ((SELECT coalesce(max(seq), 0) + 1 FROM party.employees), %s, true)", [f"موظف {len(codes)}"])
        codes = [r["code"] for r in db.fetch_all("SELECT code FROM party.employees ORDER BY code")]
    custody = CustodyService(db)
    treasury = db.fetch_value("SELECT id FROM cash.treasuries WHERE is_active ORDER BY id LIMIT 1")
    for code, given, spent in zip(codes, ("5000", "700", "300"), ("1200", "900", "300")):
        doc = custody.save_disbursement(None, disb(db, given, d=D1, employee=code, treasury_id=treasury), post=True)
        custody.save_settlement(None, settle(db, [expense(db, spent)], [doc], d=D3, employee=code), post=True)
    custody.save_disbursement(None, disb(db, "999", d=D3, employee=codes[0], treasury_id=treasury))      # مسودة
    return codes


def test_numbers_match_the_statements(env, staff):
    sell(env, [(env["item"], "1", "1000")], due=D3)
    env["rv"].save_draft(None, receipt(env, "300", cust=env["cust2"]), post=True)
    found = cards(env)
    assert list(found) == ["suppliers_due", "customers_due", "employees_custody"]
    summary = DailySummaryService(env["db"]).summary(D3)
    for key, party, service in (("customers_due", "customer", CustomerStatementService),
                                ("suppliers_due", "supplier", SupplierStatementService)):
        assert found[key]["rows"] == summary["rows"][party] and found[key]["sides"] == summary["sides"][party]
        assert found[key]["total"] == summary["totals"][party] == service(env["db"]).statement(None, D3, D3)["end"]
    assert found["customers_due"]["total"] == 840
    custody = found["employees_custody"]
    assert [(r["code"], r["received"], r["paid"], r["balance"]) for r in custody["rows"]] == [
        (staff[0], 5000, 1200, 3800), (staff[1], 700, 900, -200)]              # المتسوّي كله مايظهرش
    assert custody["total"] == 3600 and [(s["title"], s["count"], s["amount"]) for s in custody["sides"]] == [
        ("لديهم", 1, 3800), ("لهم", 1, 200)]
    repo = CustodyService(env["db"]).repository
    assert all(repo.ledger_balance(r["id"]) == r["balance"] for r in custody["rows"])
    before = cards(env, D1)["employees_custody"]                                # التسويات بعد اليوم ده
    assert before["total"] == 6000
    assert cards(env, D1 - timedelta(days=1))["employees_custody"]["rows"] == []


def test_each_card_has_its_own_permission(env, staff, monkeypatch):
    from app.repositories import custody_repository, customer_statement_repository, supplier_statement_repository
    asked = []
    for name, cls in (("employees_custody", custody_repository.CustodyRepository),
                      ("customers_due", customer_statement_repository.CustomerStatementRepository),
                      ("suppliers_due", supplier_statement_repository.SupplierStatementRepository)):
        real = cls.balances
        monkeypatch.setattr(cls, "balances",
                            lambda self, *a, _r=real, _n=name, **k: asked.append(_n) or _r(self, *a, **k))
    for key, code in VIEW.items():
        clerk(code)
        asked.clear()
        assert list(cards(env)) == [key] and asked == [key]                     # الممنوع مابيتحسبش أصلًا
    clerk("rep.customer_statement.view", "dashboard.daily_summary.view")
    asked.clear()
    assert cards(env) == {} and asked == []


def test_permissions_are_in_the_matrix_but_not_in_the_menu(env):
    rows = env["db"].fetch_all("SELECT permission_code, target_name_ar FROM sec.permissions "
                               "WHERE module_code = 'home' AND is_active ORDER BY sort_order")
    assert [r["permission_code"] for r in rows] == list(VIEW.values())
    assert [r["target_name_ar"] for r in rows] == ["مستحقات الموردين", "مستحقاتنا لدى العملاء", "عهد الموظفين"]
    granted = sum(env["db"].fetch_value(
        f"SELECT count(*) FROM sec.{table} g JOIN sec.permissions p ON p.id = g.permission_id "
        "WHERE p.module_code = 'home'") for table in ("role_permissions", "user_permissions"))
    assert granted == 0                                                          # مقفولة لحد ما المدير يفتحها
    assert "home" not in [s["id"] for s in menu_tree(lambda _c: True)]
    from app.services.permission_service import group_like_sidebar
    keys = [{"key": f"{s.id}.{t.code}"} for s in registry.SECTIONS for t in s.targets()]
    heads = [e["title"] for e in group_like_sidebar(keys) if e["kind"] == "header"]
    assert "🏠  الرئيسية" in heads and "أخرى" not in heads


# ---- الشاشة -------------------------------------------------------------------------------------
@pytest.fixture
def make(env, qapp, monkeypatch):
    from app.ui import main_window as mw
    from app.ui.common import kpi_feed

    windows = []
    monkeypatch.setattr(mw, "_info", lambda _p, _t, text, *_a: env["shown"].append(text))
    monkeypatch.setattr(database, "_default", env["db"])                         # الشاشات بتتفتح على قاعدة الاختبار

    def build(size=(1366, 700), wait_for=True):
        service = HomeCardsService(env["db"])
        real = HomeCardsService.cards
        monkeypatch.setattr(HomeCardsService, "cards", lambda self, today=None: real(self, today or D3))
        w = mw.MainWindow(photo_provider=lambda: None, cards_service=service)
        windows.append(w)
        w.resize(*size)
        w.show()
        if wait_for:
            wait(lambda: not w.home_page.cards.feed.running)
            qapp.processEvents()
        return w

    yield build
    for w in windows:
        w._quitting = True
        for screen in list(w.open_windows.values()):
            screen.close()
        w.close()
        w.deleteLater()
    kpi_feed._pool("home").waitForDone(5000)
    qapp.processEvents()


def texts(widget):
    return " ".join(re.sub("[⁦⁩]", "", x.text()) for x in widget.findChildren(QLabel) if not x.isHidden())


def test_cards_show_the_net_and_open_details(env, staff, make, qapp):
    sell(env, [(env["item"], "1", "1000")], due=D3)
    env["rv"].save_draft(None, receipt(env, "300", cust=env["cust2"]), post=True)
    w = make()
    panel = w.home_page.cards
    assert list(panel.cards) == list(CARDS) and w.home_page.logo_view.isVisible()
    shown = texts(panel.cards["customers_due"])
    for text in ("مستحقاتنا لدى العملاء", "840.00", "عليهم", "1,140.00", "لهم", "300.00"):
        assert text in shown, shown
    panel.cards["customers_due"].click()
    d = panel.dialog
    assert d.isVisible() and d.width() >= 0.85 * d.screen().availableGeometry().width()
    assert d.height() >= 0.85 * d.screen().availableGeometry().height()
    chips = {b.text(): b for b in d.findChildren(QPushButton) if b.isCheckable()}
    for name, wanted, total in (("عليهم", [1140], "1,140.00"), ("لهم", [-300], "-300.00"), ("الكل", [1140, -300], "840.00")):
        chips[name].click()
        assert [r["balance"] for r in d.listing.records] == wanted and total in d.total.text()
    code = d.listing.records[1]["code"]
    d.search.setText(code.lower())
    assert [r["code"] for r in d.listing.records] == [code] and "-300.00" in d.total.text()
    d.search.setText("غير موجود إطلاقًا")
    assert d.listing.records == [] and not d.empty.isHidden() and d.listing.isHidden()
    d.search.clear()
    assert len(d.listing.records) == 2 and d.empty.isHidden()
    for widget in (panel, d):
        assert not SLANG.search(texts(widget)), texts(widget)
    d.close()
    panel.cards["employees_custody"].click()
    heads = [panel.dialog.listing.table.horizontalHeaderItem(i).text() for i in range(5)]
    assert heads == ["الكود", "الموظف", "المصروف", "تمت تسويته", "المتبقي"]
    panel.dialog.close()
    assert not env["shown"], env["shown"]


@pytest.mark.parametrize("key,perm,target", [
    ("customers_due", "rep.customer_statement.view", "customer_statement"),
    ("employees_custody", "acc.account_statement.view", "account_statement")])
def test_row_opens_its_statement(env, staff, make, key, perm, target):
    sell(env, [(env["item"], "1", "1000")], due=D3)
    clerk(VIEW[key], perm)
    w = make()
    w.home_page.cards.cards[key].click()
    d = w.home_page.cards.dialog
    row = d.listing.records[0]
    d.listing.table.cellDoubleClicked.emit(0, 0)
    screen = w.open_windows[target]
    f = screen.filters()
    assert (f.get("customer_id") or f.get("target_id")) == row["id"] and f["date_to"] == D3
    assert abs(Decimal(screen.result["end"])) == abs(row["balance"])
    assert not env["shown"], env["shown"]
    screen.close()
    clerk(VIEW[key])                                                             # الكارت من غير كشف الحساب
    d.listing.table.cellDoubleClicked.emit(0, 0)
    assert len(env["shown"]) == 1 and "صلاحية" in env["shown"][0]


def test_without_permission_the_home_page_stays_as_it_was(env, make):
    clerk("sys.users.view")
    w = make()
    assert not w.home_page.cards.cards and w.home_page.cards.isHidden()
    clerk("sys.users.view", VIEW["suppliers_due"])                               # المدير فتحها والبرنامج مفتوح
    w._rail_buttons["home"].click()
    wait(lambda: not w.home_page.cards.feed.running)
    assert list(w.home_page.cards.cards) == ["suppliers_due"] and w.home_page.cards.isVisible()
    clerk("sys.users.view")                                                      # واتشالت
    w.home_page.cards.cards["suppliers_due"].click()
    assert w.home_page.cards.dialog is None and w.home_page.cards.isHidden()


def test_refresh_after_return_and_after_failure(env, make, monkeypatch):
    w = make()
    panel = w.home_page.cards
    first = texts(panel.cards["customers_due"])
    sell(env, [(env["item"], "1", "1000")], due=D3)
    panel.refresh_if_stale()                                                     # لسه محسوبة حالًا
    assert not panel.feed.running
    w._screen_closed("sales_invoices")                                           # رجع من شاشة ← الرقم الجديد
    wait(lambda: not panel.feed.running)
    assert texts(panel.cards["customers_due"]) != first and "1,140.00" in texts(panel.cards["customers_due"])

    def down(self, today=None):
        raise psycopg.OperationalError("down")
        yield

    good = HomeCardsService.cards
    monkeypatch.setattr(HomeCardsService, "cards", down)
    panel.refresh()
    wait(lambda: not panel.feed.running)
    failed = texts(panel.cards["customers_due"])
    assert "1,140.00" not in failed and "تعذّر" in failed and len(panel.cards) == 3   # مايسيبش رقم قديم كأنه حالي
    monkeypatch.setattr(HomeCardsService, "cards", good)
    panel.cards["customers_due"].click()                                         # الضغط = محاولة تانية
    wait(lambda: not panel.feed.running)
    assert "1,140.00" in texts(panel.cards["customers_due"]) and panel.dialog is None
    assert not env["shown"], env["shown"]


@pytest.mark.parametrize("width", [1000, 1366, 1920])
def test_nothing_is_cut(env, make, qapp, width):
    env["db"].execute("SELECT 1")
    w = make((width, 700))
    panel = w.home_page.cards
    big = dict(key="customers_due", day=D3, rows=[], total=Decimal("123456789.12"), sides=[
        dict(title="عليهم", side=1, count=12345, amount=Decimal("223456789.12")),
        dict(title="لهم", side=-1, count=2345, amount=Decimal("100000000.00"))])
    panel._show(big)
    qapp.processEvents()
    qapp.processEvents()
    for card in panel.cards.values():
        for text in card.findChildren(QLabel):
            assert text.width() >= text.sizeHint().width() and text.height() >= text.sizeHint().height(), text.text()
            assert card.rect().contains(text.geometry()), text.text()
