"""لوحة المؤشرات مقابل كشوف الحسابات وتنبيهات الشيكات."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.security.session import SESSION
from app.services import navigation_service as nav
from app.services.bank_statement_service import BankStatementService
from app.services.cheque_service import ChequeService
from app.services.customer_statement_service import CustomerStatementService
from app.services.daily_summary_service import DailySummaryService
from app.services.errors import PermissionDenied
from app.services.supplier_statement_service import SupplierStatementService
from app.services.treasury_statement_service import TreasuryStatementService
from tests.test_cheques import cin, cout
from tests.test_customer_receipt_allocations import D1, D2, D3, env, qapp, receipt, sell
from tests.test_supplier_payment_allocations import buy, env as supplier_env, pay


def seed_cheques(db):
    incoming, outgoing = ChequeService("in", db), ChequeService("out", db)
    for i, delta in enumerate((-4, 0, 1, 3, 4)):
        incoming.save_draft(None, cin(db, str(100+i), due=D3+timedelta(days=delta)), post=True)
    incoming.save_draft(None, cin(db, "draft", due=D3))
    done = incoming.save_draft(None, cin(db, "done", due=D3), post=True)
    incoming.do_step(done, "return", D3)
    outgoing.save_draft(None, cout(db, "999", due=D3), post=True)


def test_matches_statements_and_updates_once(env):
    db = env["db"]
    svc = DailySummaryService(db)
    invoice, _ = sell(env, [(env["item"], "10", "100")], due=D3)
    sell(env, [(env["item"], "1", "200")], due=D3+timedelta(days=1))
    voucher = env["rv"]
    voucher.save_draft(None, receipt(env, "250", d=D2), post=True)
    voucher.save_draft(None, receipt(env, "500", d=D3, source_kind="bank",
                                      treasury_id=None, bank_account_id=env["bank"]), post=True)
    voucher.save_draft(None, receipt(env, "100", d=D3))
    voucher.save_draft(None, receipt(env, "350", d=D3+timedelta(days=1)), post=True)
    start = svc.summary(D3)
    assert start["change"] == 500 and start["liquidity"] == 750
    # الفاتورتين 1,140 و228 (اللي لسه ماستحقتش برضه عليه) ناقص 750 مقبوض من غير توزيع. المسودة واللي بعد اليوم برّه.
    assert start["totals"]["customer"] == 618
    vid = voucher.save_draft(None, receipt(env, "150.75", [(invoice, "150.75")]), post=True)
    for _ in range(2):
        result = svc.summary(D3)
        assert result["totals"]["customer"] == Decimal("467.25")
        assert result["liquidity"] == Decimal("900.75") and result["change"] == Decimal("650.75")
        for kind, service in (("treasury", TreasuryStatementService(db)), ("bank", BankStatementService(db))):
            assert result["totals"][kind] == service.statement(None, D3, D3)["end"]
            for a in result["rows"][kind]:
                ref = service.statement(a["id"], D3, D3)
                assert (a["opening"], a["received"], a["paid"], a["balance"]) == (
                    ref["prev"], ref["debit"], ref["credit"], ref["end"])
    voucher.unpost(vid)
    assert svc.summary(D3)["totals"] == start["totals"]


CASES = pytest.mark.parametrize("party,fixture,statement", [
    ("customer", "env", CustomerStatementService), ("supplier", "supplier_env", SupplierStatementService)])


def trade(e, party):
    """(الفاتورة، السند، بيانات السند، الطرف الأول، التاني) للعميل أو المورد."""
    return ((sell, e["rv"], receipt, e["cust"], e["cust2"]) if party == "customer"
            else (buy, e["pv"], pay, e["sup"], e["sup2"]))


@CASES
def test_general_payment_reduces_the_card(request, party, fixture, statement):
    """مثال القبول: 1,000 و2,000 ومدفوع 1,500 من غير توزيع ← 1,500، ولما يتقفل مايظهرش."""
    e = request.getfixturevalue(fixture)
    issue, voucher, payload, holder, _ = trade(e, party)
    svc = DailySummaryService(e["db"])
    vat0 = e["vat0"] if party == "customer" else e["exempt"]
    before = {r["id"]: r["balance"] for r in svc.summary(D3)["rows"][party]}.get(holder, 0)
    for price in ("1000", "2000"):
        issue(e, [(e["item"], "1", price)], due=D2, tax=vat0)
    voucher.save_draft(None, payload(e, "1500"), post=True)
    row, = svc.summary(D3)["rows"][party]
    assert before == 0 and row["id"] == holder and row["balance"] == 1500
    voucher.save_draft(None, payload(e, "1500"), post=True)
    done = svc.summary(D3)
    assert done["rows"][party] == [] and done["totals"][party] == 0


@CASES
def test_party_cards_match_statements(request, party, fixture, statement):
    e = request.getfixturevalue(fixture)
    issue, voucher, payload, first, second = trade(e, party)
    who = {"cust" if party == "customer" else "sup": second}
    iid, lines = issue(e, [(e["item"], "10", "100")], due=D2)
    e["ret"].save_draft(None, {"return_date": D2, party+"_id": first, "warehouse_id": e["main"],
                              "currency_code": "EGP", "lines": [{"source_line_id": lines[0]["id"], "qty": "2"}]},
                        post=True)
    voucher.save_draft(None, payload(e, "200", [(iid, "100.25")]), post=True)
    voucher.save_draft(None, payload(e, "300", d=D2, **who), post=True)          # دفعة مقدمة: رصيد بالعكس
    svc, ref = DailySummaryService(e["db"]), statement(e["db"])
    for day in (D1, D2, D3):
        r = svc.summary(day)
        assert r["totals"][party] == ref.statement(None, day, day)["end"]        # الصافي = كشف كل الأطراف
        for row in r["rows"][party]:
            one = ref.statement(row["id"], day, day)
            assert (row["opening"], row["received"], row["paid"], row["balance"]) == (
                one["prev"], one["debit"], one["credit"], one["end"])
    assert [(x["id"], x["balance"]) for x in r["rows"][party]] == [(first, 712), (second, -300)]
    assert r["totals"][party] == 412
    mine, theirs = r["sides"][party]
    assert [(s["title"], s["count"], s["amount"]) for s in (mine, theirs)] == (
        [("عليهم", 1, 712), ("لهم", 1, 300)] if party == "customer" else [("لهم", 1, 712), ("عليهم", 1, 300)])


def test_party_cards_need_their_statement_permission(env):
    from tests.helpers import check_custom_plans

    svc = DailySummaryService(env["db"])
    check_custom_plans(env["db"], lambda: svc.summary(D3))
    for grant, shown in (("rep.customer_statement.view", {"customer"}), ("rep.supplier_statement.view", {"supplier"}),
                         ("rep.debt_aging.view", set())):
        SESSION.start({"id": 1}, {svc.PERM, grant})
        r = svc.summary(D3)
        assert set(r["rows"]) == set(r["totals"]) == set(r["sides"]) == shown


def test_foreign_currency_counts_in_pounds(env):
    sell(env, [dict(item_id=env["item"], qty="2", unit_price="100", tax_code_id=env["vat0"],
                    currency_code="USD", fx_rate="50"),
               dict(item_id=env["item2"], qty="1", unit_price="300", tax_code_id=env["vat0"],
                    currency_code="EGP", fx_rate="1")], cust=env["usd_cust"], currency_mode="multi", due=D3)
    assert DailySummaryService(env["db"]).summary(D3)["totals"]["customer"] == 10300


def test_cheques_match_alerts_and_stay_out_of_liquidity(env):
    db = env["db"]
    seed_cheques(db)
    r = DailySummaryService(db).summary(D3)
    assert r["liquidity"] == r["change"] == 0
    # الشيك بيتخصم من رصيد الطرف عند ترحيله: 5 واردة (والمرتد رجع)، وصادر واحد من مشتريات 50,000.
    assert r["totals"]["customer"] == -50000 and r["totals"]["supplier"] == 46000
    assert len(r["cheques"]) == 5 and r["totals"]["in"] == 40000 and r["totals"]["out"] == 4000
    assert [c["bucket"] for c in r["rows"]["in"]] == ["overdue", "today", "tomorrow", "soon"]
    for direction in ("in", "out"):
        ref = ChequeService(direction, db).alerts(D3)
        assert [c["id"] for c in r["rows"][direction]] == [c["id"] for c in ref["rows"]]


def test_permissions_and_registry(env, monkeypatch):
    from app.repositories.cheque_repository import ChequeRepository
    from app.repositories.party_statement_repository import PartyStatementRepository
    from app.ui.screen_registry import SCREEN_FACTORIES

    svc = DailySummaryService(env["db"])
    assert "daily_summary" in SCREEN_FACTORIES
    SESSION.start({"id": 1}, {"rep.treasury_statement.view"})
    assert not nav.find_item(nav.menu_tree(SESSION.can), "daily_summary")
    with pytest.raises(PermissionDenied):
        svc.summary(D3)
    SESSION.reload_permissions({svc.PERM})
    section, = nav.menu_tree(SESSION.can)
    assert section["title"] == "لوحة المؤشرات" and section["count"] == 1
    assert not svc.summary(D3)["rows"]
    monkeypatch.setattr(PartyStatementRepository, "balances", lambda *a: pytest.fail("balances queried"))
    monkeypatch.setattr(ChequeRepository, "due_cheques", lambda *a: pytest.fail("cheques queried"))
    SESSION.reload_permissions({svc.PERM, "rep.treasury_statement.view"})
    result = svc.summary(D3)
    assert set(result["rows"]) == set(result["totals"]) == {"treasury"}
    assert all(a["kind"] == "treasury" for a in result["accounts"])


def test_screen_drill_filter_refresh_and_revocation(env, qapp, monkeypatch):
    from app.ui.screens import daily_summary_screen as ui
    svc = DailySummaryService(env["db"])
    seed_cheques(env["db"])
    sell(env, [(env["item"], "1", "100")], due=D3)
    original = svc.summary
    monkeypatch.setattr(svc, "summary", lambda: original(D3))
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    s = ui.DailySummaryScreen(svc)
    s.setAttribute(ui.Qt.WA_DontShowOnScreen)
    s.resize(1024, 650)
    s.show()
    qapp.processEvents()
    try:
        assert not env["shown"], env["shown"]
        assert len(s.cards) == 4 and len(s.cheques.records) == 5
        s.cheques.next.click()
        assert s.cheques.page == 1
        s.filters["out"].click()
        assert len(s.cheques.records) == 1 and "4,000.00" in s.check_total.text()
        seen = []
        monkeypatch.setattr(ui.QDialog, "exec", lambda d: seen.append(d.windowTitle()))
        s.cheques.table.cellClicked.emit(0, 0)
        s.cards["customer"].click()
        s.cards["treasury"].click()
        assert "CHP-" in seen[0] and "العملاء" in seen[1] and "الخزن" in seen[2]
        env["rv"].save_draft(None, receipt(env, "5000"), post=True)
        s.refresh_button.click()
        assert s.direction == "out" and s.result["liquidity"] == 5000
        SESSION.start({"id": 1}, {svc.PERM, "cash.customer_cheques.view"})
        s.filters["in"].click()
        assert not s.result and len(seen) == 3
        s.refresh_screen()
        assert not s.cards and list(s.filters) == ["in"] and len(s.cheques.records) == 4
        SESSION.reload_permissions({svc.PERM})
        s.refresh_screen()
        assert not s.cards and not s.filters and not s.result["rows"]
        SESSION.reload_permissions(set())
        s.refresh_screen()
        assert not s.result
        assert not env["shown"]
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_party_details_filter_and_totals(env, qapp, monkeypatch):
    from app.ui.screens import daily_summary_screen as ui
    svc = DailySummaryService(env["db"])
    sell(env, [(env["item"], "1", "1000")], due=D3)
    env["rv"].save_draft(None, receipt(env, "300", cust=env["cust2"]), post=True)
    original = svc.summary
    monkeypatch.setattr(svc, "summary", lambda: original(D3))
    s = ui.DailySummaryScreen(svc)
    try:
        card = " ".join(x.text() for x in s.cards["customer"].findChildren(ui.QLabel))
        for text in ("رصيد العملاء", "840.00", "عليهم", "1,140.00", "لهم", "300.00"):
            assert text in card, card
        seen = {}

        def look(dialog):
            listing = dialog.findChild(ui.PagedTable)
            chips = {b.text(): b for b in dialog.findChildren(ui.QPushButton) if b.isCheckable()}
            for name, chip in chips.items():
                chip.click()
                assert chip.isChecked() and sum(b.isChecked() for b in chips.values()) == 1
                seen[name] = [r["balance"] for r in listing.records]
            seen["foot"] = " ".join(x.text() for x in dialog.findChildren(ui.QLabel))

        monkeypatch.setattr(ui.QDialog, "exec", look)
        s.cards["customer"].click()
        assert seen["الكل"] == [1140, -300] and seen["عليهم"] == [1140] and seen["لهم"] == [-300]
        assert all(t in seen["foot"] for t in ("1,140.00", "300.00", "840.00", "الصافي"))
        assert not env["shown"], env["shown"]
        # كل عمليات الشراء في التجهيز على مورد واحد: مفيش «عليهم» ← زرارها مقفول
        monkeypatch.setattr(ui.QDialog, "exec", lambda d: seen.update(
            off=[b.text() for b in d.findChildren(ui.QPushButton) if b.isCheckable() and not b.isEnabled()]))
        s.cards["supplier"].click()
        assert seen["off"] == ["عليهم"]
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_dashboard_button_opens_registered_screen_and_clears_on_error(env, monkeypatch, qapp):
    from app.database import db
    from app.ui import main_window
    from app.ui.screens import daily_summary_screen as ui

    monkeypatch.setattr(db, "_default", env["db"])
    SESSION.start({"id": 1}, {DailySummaryService.PERM, "rep.bank_statement.view",
                             "cash.supplier_cheques.view"})
    w = main_window.MainWindow(photo_provider=lambda: None)
    w.setAttribute(ui.Qt.WA_DontShowOnScreen)
    w.show()
    try:
        w.show_popup("dashboard")
        assert list(w._popup_buttons) == ["daily_summary"]
        w._popup_buttons["daily_summary"].click()
        screen = w.open_windows["daily_summary"]
        assert w.active_rail() == "dashboard"
        assert w.home_page.logo_view is not None and screen.isVisible()
        assert list(screen.cards) == ["bank"] and screen.empty.isVisible()
        assert list(screen.filters) == ["out"]
        assert not env["shown"]

        def failed(*args):
            raise RuntimeError("تعذّر الاتصال")

        monkeypatch.setattr(screen.service.repository, "snapshot", failed)
        screen.refresh_button.click()
        assert env["shown"] and not screen.result and not screen.cards and not screen.filters
        assert not screen.timestamp.text() and "تعذّر" in screen.notice.text()
        screen.close()
    finally:
        w._quitting = True
        w.close()
        qapp.processEvents()
