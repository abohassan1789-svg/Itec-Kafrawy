"""شاشة «خريطة البضاعة والنقدية»: المطابقة بكل فلتر · الصلاحيات · الأسهم وأماكنها · الإلغاء · التفاصيل · المقاسات."""
import datetime as dt
import os
import subprocess
import sys
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
from app.security.session import SESSION
from app.services.errors import PermissionDenied
from app.services.expense_report_service import ExpenseReportService
from app.services.kpi_dashboard_service import (
    CARDS, VOUCHERS, KpiDashboardService, KpiFilters, KpiMapService, chart_months, month_end,
)
from app.services.payment_report_service import PaymentReportService
from app.services.receipt_report_service import ReceiptReportService
from app.services.stock_valuation_service import StockValuationService
from app.ui.common import kpi_feed
from app.ui.common.kpi_charts import COST, NOT_COUNTED, PATTERNS, WAITING
from app.ui.common.theme import apply_app_theme
from app.ui.screens.kpi_dashboard_screen import KpiDashboardScreen
from app.ui.screens.kpi_map_screen import DOWN, FLOWS, LANES, LEFT, RIGHT, UP, KpiMapScreen
from tests.test_customer_receipt_allocations import env as trade, qapp
from tests.test_kpi_charts import check_chart, drawn, month_cards, overview as first_screen
from tests.test_kpi_dashboard import END, START, cards, env
from tests.test_kpi_dashboard_screen import (
    SLANG, TODAY, VIEW as FIRST_VIEW, check_filter_rows, check_texts, laid_out, matches, not_clipped, settled,
    shown_number, texts, wait,
)
from tests.test_kpi_detail import filter_sets, make_filters, number, ready

VIEW = KpiMapService.PERM + ".view"
SLEEPING = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND query LIKE 'SELECT pg_sleep%%'"


@pytest.fixture
def make(env, qapp):
    screens = []

    def build(cls=KpiMapScreen, wait_for=True):
        screen = cls(cls.SERVICE(env["db"]), today=TODAY)
        screens.append(screen)
        screen.resize(1366, 700)
        screen.show()
        if wait_for:
            settled(screen)
        return screen

    yield build
    for screen in screens:
        screen.close()
        screen.deleteLater()
    for pool in ("cards", "map", "details", "charts"):
        kpi_feed._pool(pool).waitForDone(5000)


def overview(db, f):
    return {r["key"]: r for r in KpiMapService(db).overview(f)}


# ---- الأرقام --------------------------------------------------------------------------
def test_cards_and_cash_months_with_every_filter(env):
    """الكروت = كروت التقارير، وكل شهر في رسم النقدية = كارت الشهر ده لوحده، بكل فلتر."""
    db, seen = env["db"], set()
    for values in filter_sets(env):
        f = make_filters(values)
        got, months = overview(db, f), month_cards(db, f)
        chart = got.pop("cash")
        assert got == cards(db, **values), values
        assert chart["months"] == chart_months(f.date_to)
        assert {s["key"] for s in chart["series"]} | set(chart["blocked"]) == set(VOUCHERS)
        for one in chart["series"]:
            assert one["values"] == [m[one["key"]]["value"] for m in months], (values, one["key"])
            if any(one["values"]):
                seen.add(one["key"])
    assert seen == set(VOUCHERS)


def test_cash_chart_equals_the_reports(env):
    db, order = env["db"], env["orders"][0]
    for own in ({}, dict(project_id=order), dict(customer_id=env["cust"]), dict(supplier_id=env["sup"])):
        chart = overview(db, KpiFilters(START, END, **own))["cash"]
        for one in chart["series"]:
            report = {"receipts": ReceiptReportService, "payments": PaymentReportService,
                      "expenses": ExpenseReportService}[one["key"]](db).report
            for month, value in zip(chart["months"], one["values"]):
                assert value == report(month, month_end(month), **own)["amount"], (own, one["key"], month)
        assert set(chart["blocked"]) == {key for key in VOUCHERS if not set(own) <= CARDS[key].filters}


def test_screen_follows_the_filters(make, env):
    screen = make()
    matches(screen, cards(env["db"], start=dt.date(2026, 11, 1)))
    screen._set_period(START, END)
    for name, value in ((None, None), ("customer_id", env["cust"]), ("supplier_id", env["sup"]),
                        ("project_id", env["orders"][0]), ("engineer", env["engineer"])):
        if name:
            screen.edits[name].set_value(value)
        settled(screen)
        got = overview(env["db"], screen.filters)
        chart, panel = got.pop("cash"), screen.panels["cash"]
        matches(screen, got)
        for key, card in screen.cards.items():
            assert card.off == (not got[key]["applies"]), (name, key)
        if chart["series"]:
            assert drawn(panel) == {s["title"]: s["values"] for s in chart["series"]}, name
            assert all(f"«{CARDS[key].title}»" in panel.hint.text() for key in chart["blocked"])
        assert not [t for t in texts(screen) if SLANG.search(t)]
        if name:
            screen.edits[name].set_value(None)
    screen.edits["customer_id"].set_party(env["cust"], dict(id=env["cust"], code="1", name="أ"))
    screen.edits["supplier_id"].set_value(env["sup"])
    settled(screen)                                                        # الاتنين مع بعض ← الرسم كله بيقول السبب
    assert screen.panels["cash"].content.isHidden()
    assert all(word in screen.panels["cash"].message.text() for word in ("«العميل»", "«المورد»"))


def test_empty_period_and_errors(make, monkeypatch):
    screen = make()
    screen._set_period(dt.date(2020, 1, 1), dt.date(2020, 2, 29))
    settled(screen)
    assert all(shown_number(card) == 0 for card in screen.cards.values())
    assert "لا توجد حركة" in screen.panels["cash"].message.text() and screen.panels["cash"].content.isHidden()
    monkeypatch.setattr(KpiDashboardRepository, "voucher_months", lambda *a: (_ for _ in ()).throw(
        psycopg.OperationalError("connection is lost")))
    screen.refresh_screen()
    settled(screen)
    assert screen.panels["cash"].message.text() == NOT_COUNTED and "تعذّر الاتصال" in screen.notice.text()
    assert all(shown_number(card) is not None for card in screen.cards.values())


# ---- الصلاحيات ------------------------------------------------------------------------
def test_each_screen_has_its_own_permission(make, env):
    f = KpiFilters(START, END)
    sales = "rep.sales_report.view"
    for perm, service, other in ((VIEW, KpiMapService, KpiDashboardService), (FIRST_VIEW, KpiDashboardService, KpiMapService)):
        SESSION.start({"id": 1}, {perm, sales})
        service, other = service(env["db"]), other(env["db"])
        assert [r["key"] for r in service.overview(f)][:2] == ["sales", "sales_returns"]
        assert service.detail("sales", f)["count"] and service.monthly("sales", f) and service.options("customer_id")
        for call in (lambda: other.overview(f), lambda: other.detail("sales", f), lambda: other.monthly("sales", f),
                     lambda: other.options("customer_id")):
            with pytest.raises(PermissionDenied):
                call()
    SESSION.start({"id": 1}, {FIRST_VIEW, sales})
    assert not make().cards
    SESSION.start({"id": 1}, {VIEW, sales})                                 # التفاصيل بصلاحية الخريطة لوحدها
    screen = make()
    screen.open_detail("sales")
    ready(screen.dialog)
    wait(lambda: not screen.dialog.months.running)
    assert number(screen.dialog) == shown_number(screen.cards["sales"]) and screen.dialog.notice.isHidden()
    assert not screen.dialog.chart.pending and "تعذّر" not in screen.dialog.chart.message.text()


REPORTS = {"purchases": "purchases_report", "sales": "sales_report", "receipts": "receipt_vouchers_report",
           "payments": "payment_vouchers_report", "expenses": "expenses_report", "customers": "customer_statement",
           "suppliers": "supplier_statement", "stock": "stock_valuation", "profits": "project_profitability"}


def allow(*keys):
    extra = {StockValuationService.SHOW_COST} if "stock" in keys else set()
    SESSION.start({"id": 1}, {VIEW, *extra, *(f"rep.{REPORTS[key]}.view" for key in keys)})


def visible(widgets):
    return {name for name, widget in widgets.items() if not widget.isHidden()}


def test_map_and_chart_by_permission(make):
    allow("sales", "stock", "receipts")
    screen = make()
    assert list(screen.cards) == ["stock", "sales", "sales_returns", "receipts"]
    assert visible(screen.heads) == {"own", "customer"} and visible(screen.marks) == {"goods_out"}
    assert screen.panels["cash"].heading.text() == "النقدية الداخلة بالشهر"
    assert "المصروفات" not in screen.panels["cash"].hint.text() + screen.panels["cash"].message.text()
    for keys, heads, marks, title in (
            (("payments", "expenses", "suppliers"), {"supplier", "own"}, {"cash_out", "supplier_paid"}, "النقدية الخارجة بالشهر"),
            (("receipts", "expenses"), {"own", "customer"}, {"cash_in"}, "النقدية الداخلة والخارجة بالشهر"),
            (("customers", "sales"), {"customer"}, {"customer_due"}, None), (("purchases", "customers"), {"supplier", "customer"},
                                                                            set(), None)):
        allow(*keys)
        screen.refresh_screen()
        settled(screen)
        assert not screen.cards and not visible(screen.heads) and not visible(screen.marks)
        screen = make()  # fresh screen for the replacement login
        assert (visible(screen.heads), visible(screen.marks)) == (heads, marks), keys
        assert screen.panels["cash"].isHidden() == (title is None)
        if title:
            assert screen.panels["cash"].heading.text() == title
    SESSION.reload_permissions({VIEW})
    screen.refresh_screen()
    settled(screen)
    assert not screen.cards and not visible(screen.heads) and not visible(screen.marks)
    assert "لا توجد مؤشرات متاحة" in screen.notice.text()


# ---- الإلغاء والتفاصيل -------------------------------------------------------------------
@pytest.mark.parametrize("action", ["filter", "close"])
def test_cards_do_not_wait_for_the_chart_and_it_is_cancelled(make, env, monkeypatch, action):
    screen, db, real = make(), env["db"], KpiDashboardRepository.voucher_months
    monkeypatch.setattr(KpiDashboardRepository, "voucher_months", lambda self, tx, *a: tx.execute("SELECT pg_sleep(25)"))
    screen.refresh_screen()
    wait(lambda: db.fetch_value(SLEEPING) == 1)
    wait(lambda: not any(card.pending for card in screen.cards.values()))
    assert screen.panels["cash"].pending and screen.panels["cash"].message.text() == WAITING
    monkeypatch.setattr(KpiDashboardRepository, "voucher_months", real)
    if action == "close":
        screen.close()
    else:
        screen.edits["customer_id"].set_value(env["cust"])
        assert screen.panels["cash"].pending and all(card.pending for card in screen.cards.values())
        settled(screen)
        assert list(drawn(screen.panels["cash"])) == ["سندات القبض من العملاء"] and screen.notice.isHidden()
    wait(lambda: db.fetch_value(SLEEPING) == 0, 8)


def test_the_two_screens_do_not_wait_for_each_other(make, env, monkeypatch):
    first, second = make(KpiDashboardScreen), make()
    monkeypatch.setattr(KpiDashboardRepository, "trade_months", lambda self, tx, *a: tx.execute("SELECT pg_sleep(25)"))
    first.refresh_screen()
    wait(lambda: env["db"].fetch_value(SLEEPING) == 1)
    second._set_period(START, END)
    settled(second)
    assert first.feed.running and not second.panels["cash"].pending
    first.close()
    wait(lambda: env["db"].fetch_value(SLEEPING) == 0, 8)
    assert list(drawn(second.panels["cash"]))[0] == "سندات القبض من العملاء"
    assert set(first_screen(env["db"], KpiFilters(START, END))) == {*CARDS, "trade"}


def test_every_card_opens_its_details(make):
    screen = make()
    screen._set_period(START, END)
    settled(screen)
    for key, card in screen.cards.items():
        QTest.keyClick(card, Qt.Key_Return)
        ready(screen.dialog)
        assert screen.dialog.key == key and number(screen.dialog) == shown_number(card)
        screen.dialog.close()


# ---- الترتيب -----------------------------------------------------------------------------
def test_every_card_has_one_place_and_arrows_join_neighbours():
    placed = [key for lane in LANES.values() for step in lane.steps for key in step]
    assert sorted(placed) == sorted(CARDS) and tuple(placed) == KpiMapScreen.KEYS
    for name, flow in FLOWS.items():
        lanes = [LANES[lane].steps for lane in flow.lanes]
        near = {key for steps in lanes for key in steps[flow.step]} if len(lanes) == 2 else {
            *lanes[0][flow.step], *lanes[0][flow.step + 1]}
        assert {*flow.start, *flow.end} == near, name
        assert flow.tip and flow.text and flow.cash == name.startswith("cash")


def test_third_series_is_not_told_by_color_only(make):
    assert len(set(map(str, PATTERNS))) == len(PATTERNS) == len(VOUCHERS)
    screen = make()
    screen._set_period(START, END)
    settled(screen)
    panel = screen.panels["cash"]
    from app.ui.common.kpi_charts import Swatch
    marks = [w for w in panel.legend.findChildren(Swatch) if not w.isHidden()]
    assert sorted(m.series for m in marks) == [0, 1, 2]
    assert [color for _t, color, _v in panel.chart.series][2] == COST == next(m.color for m in marks if m.series == 2)


def place(screen, widget):
    return widget.rect().translated(widget.mapTo(screen.scroll.widget(), widget.rect().topLeft()))


def check_map(screen, where, side):
    """كل كارت في عموده وترتيبه، وكل سهم بين طرفيه وباتجاهه، ومفيش حاجة فوق حاجة."""
    boxes = {**{k: place(screen, c) for k, c in screen.cards.items()},
             **{f"head {k}": place(screen, h) for k, h in screen.heads.items() if h.isVisible()},
             **{f"mark {k}": place(screen, m) for k, m in screen.marks.items() if m.isVisible()},
             "cash": place(screen, screen.panels["cash"])}
    for (a, one), (b, two) in combinations(boxes.items(), 2):
        assert not one.intersects(two), (*where, a, b)
    heads = [boxes[f"head {name}"] for name in LANES]
    if side:
        assert heads[0].left() > heads[1].right() and heads[1].left() > heads[2].right(), where
        assert max(h.width() for h in heads) - min(h.width() for h in heads) <= 2, where
    else:
        assert heads[0].bottom() < heads[1].top() and heads[1].bottom() < heads[2].top(), where
    for head, lane in zip(heads, LANES.values()):
        steps = [[boxes[key] for key in step] for step in lane.steps]
        assert head.bottom() < min(b.top() for b in steps[0]), where
        for step in steps:
            assert min(b.left() for b in step) == head.left() and max(b.right() for b in step) == head.right(), where
        for above, below in zip(steps, steps[1:]):
            assert max(b.bottom() for b in above) < min(b.top() for b in below), where
    for name, flow in FLOWS.items():
        mark, note = boxes[f"mark {name}"], (*where, name)
        start = [boxes[key] for key in flow.start]
        end = [boxes[key] for key in flow.end]
        direction = screen.marks[name].arrow.direction
        assert direction == (flow.side if side else flow.stacked), note
        if direction == LEFT:
            assert min(b.left() for b in start) > mark.right() and mark.left() > max(b.right() for b in end), note
        elif direction == RIGHT:
            assert max(b.right() for b in start) < mark.left() and mark.right() < min(b.left() for b in end), note
        elif direction == DOWN:
            assert max(b.bottom() for b in start) < mark.top() and mark.bottom() < min(b.top() for b in end), note
        else:
            assert direction == UP
            assert min(b.top() for b in start) > mark.bottom() and mark.top() > max(b.bottom() for b in end), note


# المقاس: (الأعمدة جنب بعض، الفاتورة ومرتجعها جنب بعض)
SIZES = {(1920, 1010): (True, True), (1366, 700): (True, True), (1280, 650): (True, False), (1024, 700): (True, False),
         (640, 480): (False, True)}


def check_sizes():
    """عملية لوحدها بخطوط ويندوز الحقيقية: أرقام عادية وسالبة وأطول من الكارت، وفترة فاضية، وكل الكروت رمادي."""
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    apply_app_theme(app)
    SESSION.start({"id": 1, "is_admin": True}, set())
    screen = KpiMapScreen(KpiMapService(SimpleNamespace(settings=None)), today=TODAY)
    screen.feed.start = lambda job: None
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.show()
    QTest.qWait(30)
    units = [dict(unit=f"وحدة {i}", qty=Decimal("123456.789")) for i in range(7)]
    for text in ("8424310.55", "3266536596.40", "0.00", "-126193917713.69", "-9876126193917713.69"):
        value = Decimal(text)
        for key in screen.cards:
            screen._show_card(dict(key=key, applies=key != "stock" or value > 0, value=value, net=value, via_order=value < 0,
                                   count=1234567, margin=Decimal("-12.345"), units=units,
                                   note="لا ينطبق «العميل» و«المورد» و«مهندس المبيعات» على هذا المؤشر"))
        screen._show_card(dict(key="cash", months=chart_months(END), blocked={}, series=[
            dict(key=key, title=CARDS[key].title, values=[value * (3 - n - i) for n in range(12)])
            for i, key in enumerate(VOUCHERS)]))
        for size, plan in SIZES.items():
            screen.resize(*size)
            laid_out(screen)
            where = (size, text)
            assert (screen.width(), screen.height()) == size, where
            assert screen.scroll.widget().width() <= screen.scroll.viewport().width(), where
            got = screen._layout_key[0]
            if 0 <= value < 10 ** 9:
                assert got == plan, (where, got)
            check_texts(screen, where)
            check_map(screen, where, got[0])
            if value:
                check_chart(screen.panels["cash"].chart, where)
    months = chart_months(END, dt.date(2024, 1, 1))                          # 3 سلاسل و36 شهر = أزحم رسم
    screen._show_card(dict(key="cash", months=months, blocked={}, series=[
        dict(key=key, title=CARDS[key].title, values=[value * (i - n) for n in range(36)]) for i, key in enumerate(VOUCHERS)]))
    for size in SIZES:
        screen.resize(*size)
        laid_out(screen)
        check_chart(screen.panels["cash"].chart, (size, "36"))
    check_filter_rows(screen)
    screen.close()


def check_arrival():
    """الأرقام بتوصل والشاشة مفتوحة على مقاس ثابت (زي البرنامج) ← الكارت لازم يطول مع كلامه من غير تغيير مقاس."""
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    apply_app_theme(app)
    SESSION.start({"id": 1, "is_admin": True}, set())
    value, units = Decimal("8424310.55"), [dict(unit=f"وحدة {i}", qty=Decimal("15230.5")) for i in range(5)]
    for kind, service, chart, keys in ((KpiMapScreen, KpiMapService, "cash", VOUCHERS),
                                       (KpiDashboardScreen, KpiDashboardService, "trade", ("sales", "purchases"))):
        screen = kind(service(SimpleNamespace(settings=None)), today=TODAY)
        screen.feed.start = lambda job: None
        screen.setAttribute(Qt.WA_DontShowOnScreen)
        screen.show()
        for size in ((1707, 912), *SIZES):                   # 1707 = شاشة 2560 بتكبير 150%
            screen.resize(*size)
            screen._waiting()
            laid_out(screen)
            for via in (False, True):
                for key in screen.cards:
                    screen._show_card(dict(key=key, applies=True, value=value, net=value, via_order=via, count=1234,
                                           margin=Decimal("0.363"), units=units, top=[("طرف اختبار", value)],
                                           parts=dict(goods=value, expenses=value, profit=value), note=""))
                screen._show_card(dict(key=chart, months=chart_months(END), blocked={}, series=[
                    dict(key=key, title=CARDS[key].title, values=[value] * 12) for key in keys]))
                laid_out(screen)
                check_texts(screen, (kind.__name__, size, via))
        screen.close()


def check_card_lines():
    """سطر الكارت الصغير مابيتقصش أوله عند العروض اللي كلامه بيتكسر فيها على قد الكارت بالظبط."""
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    apply_app_theme(app)
    SESSION.start({"id": 1, "is_admin": True}, set())
    value = Decimal("8424310.55")
    units = [dict(unit=unit, qty=Decimal(qty)) for unit, qty in (("قطعة", "15230"), ("متر", "8420.5"), ("كيلو", "960"))]
    for kind, service, widths in ((KpiDashboardScreen, KpiDashboardService, (709, 835, 853, 1380, 1707)),
                                  (KpiMapScreen, KpiMapService, (905, 915, 948, 1383, 1658, 1707, 1737))):
        screen = kind(service(SimpleNamespace(settings=None)), today=TODAY)
        screen.feed.start = lambda job: None
        screen.setAttribute(Qt.WA_DontShowOnScreen)
        screen.show()
        settled(screen)
        for key in screen.cards:
            screen._show_card(dict(key=key, applies=True, value=value, net=value, via_order=False, count=1234,
                                   margin=Decimal("0.363"), units=units, top=[("طرف اختبار", value)],
                                   parts=dict(goods=value, expenses=value, profit=value), note=""))
        for width in widths:
            screen.resize(width, 900)
            laid_out(screen)
            for card in screen.cards.values():
                not_clipped(card.detail, (kind.__name__, width, card.key))
        screen.close()


@pytest.mark.skipif(sys.platform != "win32", reason="خطوط ويندوز")
@pytest.mark.parametrize("check", ["check_sizes", "check_arrival", "check_card_lines"])
def test_every_size_fits(check):
    code = f"from tests.test_kpi_map import {check}; {check}(); print('ok')"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=90,
                         cwd=Path(__file__).resolve().parents[1],
                         env={**os.environ, "QT_QPA_PLATFORM": "windows", "PYTHONUTF8": "1"})
    assert run.returncode == 0 and "ok" in run.stdout, run.stderr[-3000:]
