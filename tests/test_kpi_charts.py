"""رسوم لوحة المؤشرات: كل رسم = تقريره بكل فلتر · الصلاحيات · الإلغاء · الفترة الفاضية والسالب · المقاسات."""
import datetime as dt
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
from app.security.session import SESSION
from app.services import kpi_dashboard_service as service_mod
from app.services.customer_statement_service import CustomerStatementService
from app.services.errors import BusinessError, PermissionDenied
from app.services.kpi_dashboard_service import (
    BALANCES, CARDS, MONTHLY, TRADE_CHART, KpiDashboardService, KpiFilters, chart_months, month_end,
)
from app.services.project_profitability_service import ProjectProfitabilityService
from app.services.purchase_report_service import PurchaseReportService
from app.services.sales_report_service import SalesReportService
from app.services.supplier_statement_service import SupplierStatementService
from app.ui.common import kpi_feed
from app.ui.common.kpi_charts import (
    LOSS, NOT_COUNTED, WAITING, MonthColumns, MonthsPanel, Ring, SplitPanel, TopPanel, short, ticks,
)
from app.ui.common.theme import apply_app_theme
from tests.helpers import check_custom_plans
from tests.test_customer_receipt_allocations import D1, D2, D3, env as trade, qapp, sell
from tests.test_kpi_dashboard import END, START, cards, env
from tests.test_kpi_dashboard_screen import SLANG, VIEW, laid_out, make, settled, shown_number, texts, wait
from tests.test_kpi_detail import filter_sets, make_filters, number, ready



@pytest.fixture(autouse=True)
def quiet(qapp):
    """طلبات النافذة خلصت قبل ما القاعدة المؤقتة ترجع لأصلها."""
    yield
    for pool in ("details", "charts"):
        kpi_feed._pool(pool).waitForDone(5000)


def overview(db, f):
    return {r["key"]: r for r in KpiDashboardService(db).overview(f)}


def month_cards(db, f):
    """كل شهر في الرسم محسوب لوحده بكروت الشهر نفسه (والكروت متطابقة مع التقارير في اختبارها)."""
    service = KpiDashboardService(db)
    return [{c["key"]: c for c in service.cards(service_mod.replace(f, date_from=month, date_to=min(month_end(month), f.date_to)))}
            for month in chart_months(f.date_to, f.date_from)]


def test_chart_months():
    months = chart_months(dt.date(2026, 2, 10))
    assert len(months) == 12 and months[0] == dt.date(2025, 3, 1) and months[-1] == dt.date(2026, 2, 1)
    assert [month_end(m).day for m in months] == [31, 30, 31, 30, 31, 31, 30, 31, 30, 31, 31, 28]
    assert chart_months(dt.date(2026, 12, 31))[0] == dt.date(2026, 1, 1)
    assert chart_months(dt.date(2026, 12, 31), dt.date(2026, 11, 1)) == chart_months(dt.date(2026, 12, 31))
    longer = chart_months(dt.date(2026, 12, 31), dt.date(2024, 11, 20))
    assert len(longer) == 26 and longer[0] == dt.date(2024, 11, 1) and longer[-12:] == chart_months(dt.date(2026, 12, 31))


def test_every_month_equals_its_card_with_every_filter(env):
    """الشهر في الرسم = كارت بتاريخ الشهر ده بس، بكل فلتر، سواء شهور الفترة جت من الكارت أو من القاعدة."""
    db, service = env["db"], KpiDashboardService(env["db"])
    seen = set()
    for values in filter_sets(env):
        f = make_filters(values)
        got, months = overview(db, f), month_cards(db, f)
        chart = got["trade"]
        assert chart["months"] == chart_months(f.date_to)
        assert {s["key"] for s in chart["series"]} | set(chart["blocked"]) == set(TRADE_CHART)
        for one in chart["series"]:
            assert one["values"] == [m[one["key"]]["value"] for m in months], (values, one["key"])
        for key in MONTHLY:
            if key in TRADE_CHART and key in chart["blocked"] or service.blocked(key, f):
                with pytest.raises(BusinessError):
                    service.monthly(key, f)
                continue
            for known in (None, service.detail(key, f)["months"]):
                result = service.monthly(key, f, known)
                (only,) = result["series"]
                assert only["values"] == [m[key]["value"] for m in months], (values, key, known)
            if any(only["values"]):
                seen.add(key)
    assert seen == set(MONTHLY)


def test_the_marked_months_add_up_to_the_card_and_the_reports(env):
    db, f = env["db"], KpiFilters(START, END)
    got = overview(db, f)
    sales, purchases = got["trade"]["series"]
    assert sum(sales["values"]) == SalesReportService(db).report(START, END)["sale"]["total"] == got["sales"]["value"]
    assert sum(purchases["values"]) == PurchaseReportService(db).report(START, END)["purchase"]["total"]
    service = KpiDashboardService(db)
    for key, statement in (("customers", CustomerStatementService(db)), ("suppliers", SupplierStatementService(db))):
        values = service.monthly(key, f)["series"][0]["values"]
        for month, value in zip(chart_months(END), values):
            assert value == statement._statement(None, START, month_end(month))["end"], (key, month)
    values = service.monthly("profits", f)["series"][0]["values"]
    for month, value in zip(chart_months(END), values):
        assert value == ProjectProfitabilityService(db).report(month, month_end(month))["profit"], month


def test_period_that_starts_or_ends_inside_a_month(env):
    """شهر البداية بيتعرض كامل (مش الجزء اللي في الفترة)، وآخر شهر لحد تاريخ «إلى» بس."""
    db = env["db"]
    whole = overview(db, KpiFilters(START, END))["trade"]["series"][0]["values"]
    for start, end in ((D2, END), (D3, D3), (D1, D2), (D2, D2), (dt.date(2024, 1, 5), D2)):
        f = KpiFilters(start, end)
        months, values = chart_months(end, start), overview(db, f)["trade"]["series"][0]["values"]
        assert values == [m["sales"]["value"] for m in month_cards(db, f)], (start, end)
        if D2 == end:
            assert values[-1] == cards(db, start=D2.replace(day=1), end=D2)["sales"]["value"]
        assert len(months) == len(values) >= len(whole)


def test_chart_covers_the_whole_period(env):
    """بلاغ المستخدم 2026-12-23: الحركة كلها أقدم من آخر 12 شهر ← الكارت فيه رقم والرسم كان فاضي."""
    db, service, late = env["db"], KpiDashboardService(env["db"]), dt.date(2028, 2, 29)
    f = KpiFilters(START, late)                                                             # 26 شهر
    got = overview(db, f)
    assert len(got["trade"]["months"]) == 26 and not got["trade"]["yearly"]
    for one in got["trade"]["series"]:
        assert any(one["values"][:12]) and not any(one["values"][12:])
        assert sum(one["values"]) == got[one["key"]]["value"]
    for key in MONTHLY - set(BALANCES):
        chart = service.monthly(key, f, service.detail(key, f)["months"])
        assert sum(chart["series"][0]["values"]) == got[key]["value"] != 0, key
    for key in BALANCES:
        assert service.monthly(key, f)["series"][0]["values"][-1] == got[key]["value"] != 0, key


def test_very_long_period_is_yearly_or_without_its_empty_start(env):
    db, service = env["db"], KpiDashboardService(env["db"])
    f = KpiFilters(dt.date(2001, 5, 7), END)                                                # سنين فاضية ← بتتشال
    got = overview(db, f)
    chart = got["trade"]
    assert not chart["yearly"] and 12 <= len(chart["months"]) <= service_mod.LONGEST and chart["months"][-1] == END.replace(day=1)
    assert [sum(s["values"]) for s in chart["series"]] == [got[k]["value"] for k in TRADE_CHART]
    f = KpiFilters(dt.date(2025, 7, 10), dt.date(2031, 6, 30))                              # حركة من 2026 لـ 2031 ← بالسنة
    got = overview(db, f)
    chart = got["trade"]
    assert chart["yearly"] and chart["months"] == tuple(dt.date(y, 1, 1) for y in range(2026, 2032))
    assert chart["since"].year == 2026 and chart["since"].month > 1
    for one in chart["series"]:
        assert one["values"] == [got[one["key"]]["value"]] + [0] * 5
    for key in MONTHLY:
        values = service.monthly(key, f, service.detail(key, f)["months"])["series"][0]["values"]
        assert values == [got[key]["value"]] + [got[key]["value"] if key in BALANCES else 0] * 5, key
    empty = overview(db, KpiFilters(dt.date(1990, 1, 1), dt.date(2005, 12, 31)))["trade"]
    assert len(empty["months"]) == 12 and not any(v for s in empty["series"] for v in s["values"])


def test_nothing_is_counted_twice(env, monkeypatch):
    """السنة كلها في الكارت ← الرسم من غير استعلام · والفترة الأقصر بتجيب الشهور الأقدم بس."""
    asked, real = [], KpiDashboardRepository.trade_months
    monkeypatch.setattr(KpiDashboardRepository, "trade_months",
                        lambda self, tx, *a: asked.append(a[:4]) or real(self, tx, *a))
    overview(env["db"], KpiFilters(START, END))
    assert asked == []
    overview(env["db"], KpiFilters(dt.date(2026, 11, 1), END))
    assert asked == [(side, kind, START, dt.date(2026, 10, 31))
                     for side, kind in (("sales", "sale"), ("purchases", "purchase"))]


def test_top_balances_and_revenue_split_equal_the_details(env):
    db, service = env["db"], KpiDashboardService(env["db"])
    split = 0
    for values in filter_sets(env):
        f, got = make_filters(values), cards(env["db"], **values)
        for key in BALANCES:
            if got[key]["applies"]:
                rows = [(r["party"], r["balance"]) for r in service.detail(key, f)["rows"] if r["balance"]]
                assert got[key]["top"] == sorted(rows, key=lambda r: -r[1])[:5], (values, key)
        if got["profits"]["applies"]:
            parts = got["profits"]["parts"]
            report = ProjectProfitabilityService(db).report(f.date_from, f.date_to, customer_id=f.customer_id,
                                                            engineer=f.engineer)
            assert sum(parts.values()) == got["profits"]["net"], values
            assert parts["profit"] == got["profits"]["value"], values
            if f.project_id is None:
                assert parts["goods"] == report["cogs"] + report["buy"], values
                assert parts["expenses"] == report["direct"] + report["shared"] + report["commission"], values
                split += bool(parts["goods"] and parts["expenses"])
    assert split > 3


def test_charts_follow_the_permission_of_their_report(env):
    db, f = env["db"], KpiFilters(START, END)
    service = KpiDashboardService(db)
    SESSION.start({"id": 1}, {VIEW, "rep.sales_report.view"})
    got = overview(db, f)
    assert list(got) == ["sales", "sales_returns", "trade"] and [s["key"] for s in got["trade"]["series"]] == ["sales"]
    assert not got["trade"]["blocked"]                                       # ولا كلمة عن المشتريات
    assert service.monthly("sales", f)["series"][0]["values"] == got["trade"]["series"][0]["values"]
    for key in ("purchases", "customers", "profits"):
        with pytest.raises(PermissionDenied):
            service.monthly(key, f)
    SESSION.start({"id": 1}, {VIEW, "rep.expenses_report.view"})
    assert list(overview(db, f)) == ["expenses"]
    SESSION.start({"id": 1}, {"rep.sales_report.view"})                      # من غير صلاحية اللوحة نفسها
    with pytest.raises(PermissionDenied):
        service.monthly("sales", f)


def test_permission_removed_while_the_cards_are_counted(env):
    SESSION.start({"id": 1}, {VIEW, "rep.sales_report.view", "rep.purchases_report.view"})
    stream = KpiDashboardService(env["db"]).overview(KpiFilters(START, END))
    assert next(stream)["key"] == "sales"
    SESSION.start({"id": 1}, {VIEW, "rep.purchases_report.view"})
    assert [s["key"] for s in list(stream)[-1]["series"]] == ["purchases"]


def test_dates_stock_and_repeat(env):
    service = KpiDashboardService(env["db"])
    with pytest.raises(BusinessError):
        service.monthly("sales", KpiFilters(END, START))
    with pytest.raises(BusinessError):
        service.monthly("stock", KpiFilters(START, END))
    f = KpiFilters(dt.date(2026, 11, 1), END, customer_id=env["cust"], engineer=env["engineer"])
    check_custom_plans(env["db"], lambda: [service.monthly(k, f) for k in ("sales", "receipts", "customers", "profits")])


def test_chart_is_from_the_same_snapshot_as_the_cards(env):
    from app.database.db import Database
    db, f = env["db"], KpiFilters(dt.date(2026, 11, 1), END)
    before = overview(db, f)["trade"]
    stream = KpiDashboardService(Database(db.settings)).overview(f)
    next(stream)
    sell(env, [(env["item"], "3", "200")], d=D2, due=D3)
    assert list(stream)[-1] == before != overview(db, f)["trade"]


# ---- عناصر الرسم --------------------------------------------------------------------
D = Decimal
F = KpiFilters(dt.date(2026, 11, 1), END)
MONTHS = chart_months(END)


def result(*series, blocked=None, key="trade"):
    return dict(key=key, months=MONTHS, blocked=blocked or {},
                series=[dict(key=k, title=CARDS[k].title, values=[D(v) for v in values]) for k, values in series])


def test_axis_numbers():
    assert ticks([]) == ticks([0]) == [0, .25]                          # من غير قسمة على صفر
    for values in ([5], [-5], [3, -900], [9.9e15, -1.3e13], [0.02], [1e6, 1e6]):
        lines = ticks(values)
        assert lines[0] <= min(0, *values) and lines[-1] >= max(0, *values) and 0 in lines and 2 <= len(lines) <= 7, values
        assert len({short(v) for v in lines}) == len(lines), (values, [short(v) for v in lines])
    plain = [short(v).replace("\u2066", "").replace("\u2069", "") for v in (0, 950, 2500, -1.5e6, 3e9, 9.9e15)]
    assert plain == ["0", "950", "2.5 ألف", "-1.5 مليون", "3 مليار", "9,900 تريليون"]


def test_columns_places_marks_and_values(qapp):
    chart = MonthColumns(200)
    chart.resize(900, 200)
    sales, buys = [D(100 * (i + 1)) for i in range(12)], [D(-600), *[D(0)] * 10, D(300)]
    chart.set_data(MONTHS, [("المبيعات", "#137a38", sales), ("المشتريات", "#19569a", buys)], F.date_from, F.date_to)
    assert chart.marked == [False] * 10 + [True] * 2
    slots = [chart.slot(i) for i in range(12)]
    assert all(a.left() >= b.right() - .01 for a, b in zip(slots, slots[1:]))              # الأقدم على اليمين
    zero = chart._y(0)
    for i in range(12):
        bar = chart.bar(0, i)
        assert abs(bar.bottom() - zero) < .01 and bar.left() > chart.bar(1, i).left()       # المبيعات الأول من اليمين
        assert slots[i].contains(bar) and bar.top() >= 0
    heights = [chart.bar(0, i).height() for i in range(12)]
    assert abs(heights[11] / heights[0] - 12) < .01
    down = chart.bar(1, 0)
    assert abs(down.top() - zero) < .01 and down.bottom() < 200 and chart.bar(1, 3).height() == 0
    assert chart.hit(QPointF(slots[4].center())) == 4 and chart.hit(QPointF(899, 50)) is None
    assert "مايو 2026" in chart.tips[4] and "500.00" in chart.tips[4] and "المشتريات" in chart.tips[4]
    assert "-600.00" in chart.tips[0] and chart.accessibleDescription().count("\n") == 11
    QTest.keyClick(chart, Qt.Key_Left)
    assert chart.current == 0
    QTest.keyClick(chart, Qt.Key_Left)
    QTest.keyClick(chart, Qt.Key_Right)
    QTest.keyClick(chart, Qt.Key_Right)
    assert chart.current == 0
    chart.leaveEvent(None)
    assert chart.current is None


def test_long_charts_are_named_right(qapp):
    """26 شهر: من غير اسم شهر بيتكرر · بالسنة: السنين من غير تظليل والعنوان والسطر بيقولوا كده، وبيرجعوا مع فترة قصيرة."""
    panel = MonthsPanel("المبيعات بالشهر", {"sales": "#137a38"})
    long = KpiFilters(dt.date(2024, 11, 1), END)
    months = chart_months(END, long.date_from)
    one = lambda months, **extra: dict(result(("sales", range(1, len(months) + 1))), months=months, **extra)    # noqa: E731
    panel.show_result(one(months), long)
    panel.chart.resize(1200, 215)
    labels = [t for t in panel.chart.month_labels() if t]
    assert len(set(labels)) == len(labels) and "26" in labels[-1] and not any(panel.chart.marked)
    assert "من نوفمبر 2024 إلى ديسمبر 2026، وكل عمود شهر." in panel.hint.text() and "نوفمبر 2024" in panel.chart.tips[0]
    years = tuple(dt.date(y, 1, 1) for y in range(2022, 2027))
    panel.show_result(one(years, yearly=True, since=dt.date(2022, 11, 1)), KpiFilters(dt.date(2022, 11, 1), END))
    assert panel.chart.month_labels() == ["2022", "2023", "2024", "2025", "2026"] and not any(panel.chart.marked)
    assert panel.heading.text() == "المبيعات بالسنة" and "سنة 2024" in panel.chart.tips[2]
    assert "من نوفمبر 2022 إلى ديسمبر 2026، وكل عمود سنة" in panel.hint.text() and "مظللة" not in panel.hint.text()
    panel.show_result(result(("sales", [1] * 12)), F)
    assert panel.heading.text() == "المبيعات بالشهر" and panel.chart.marked == [False] * 10 + [True] * 2
    assert len(panel.chart.month_labels()) == 12


def test_ring_parts(qapp):
    ring = Ring()
    ring.set_data([("التكلفة", "#19569a", D(75)), ("المصروفات", "#d97706", D(0)), ("الربح", "#137a38", D(25))], "الهامش", "25%")
    assert ring.angles() == [(0, 270), (270, 90)] and len(ring.tips) == 2
    for index in range(2):
        assert ring.hit(QPointF(ring.spot(index))) == index
    assert ring.hit(QPointF(78, 78)) is None and ring.hit(QPointF(1, 1)) is None


def split(goods, expenses, profit):
    parts = dict(goods=D(goods), expenses=D(expenses), profit=D(profit))
    net = sum(parts.values())
    return dict(key="profits", applies=True, parts=parts, net=net, margin=parts["profit"] / net if net > 0 else None)


def test_split_draws_only_what_can_be_split(qapp):
    panel = SplitPanel("توزيع الإيراد")
    panel.show_result(split(70, 10, 20), F)
    assert not panel.ring.isHidden() and panel.why.isHidden() and "20.0%" in panel.ring.center
    assert "(\u206670.0%\u2069)" in panel.amounts["goods"].text() and "100.00" in panel.amounts["revenue"].text()
    for card, word in ((split(90, 30, -20), "لا يوجد ربح"), (split(90, 10, 0), "لا يوجد ربح"), (split(-10, 5, 2), "لا يوجد إيراد"),
                       (split(0, 50, -50), "لا يوجد إيراد"), (split(-10, 5, 25), "بالسالب")):
        panel.show_result(card, F)
        assert panel.ring.isHidden() and word in panel.why.text(), word
        assert "%" not in "".join(a.text() for a in panel.amounts.values())
        assert LOSS in panel.amounts["profit"].styleSheet() or card["parts"]["profit"] >= 0
    panel.show_result(split(0, 0, 0), F)
    assert panel.content.isHidden() and "لا توجد حركة" in panel.message.text()
    panel.show_result(dict(key="profits", applies=False, blocked=("supplier_id",)), F)
    assert "«المورد»" in panel.message.text() and "لأمر التوريد كاملًا" in panel.message.text()


def test_top_list_and_months_messages(qapp):
    panel = TopPanel("أكبر الأرصدة", "#137A38")
    panel.show_result(dict(key="customers", applies=True, top=[("أ", D(200)), ("ب", D(50)), ("ج", D(-100))]), F)
    assert [bar.share for _n, bar, _v in panel.bars.rows] == [1, .25, .5]
    assert [bar.color == LOSS for _n, bar, _v in panel.bars.rows] == [False, False, True]
    assert "-100.00" in panel.bars.rows[2][2].text()
    panel.show_result(dict(key="customers", applies=True, top=[]), F)
    assert panel.content.isHidden() and "لا توجد أرصدة" in panel.message.text()
    months = MonthsPanel("رسم", {"sales": "#137a38", "purchases": "#19569a"})
    months.show_result(result(("sales", [0] * 12), ("purchases", [0] * 12)), F)
    assert "لا توجد حركة" in months.message.text() and months.legend.isHidden() and not months.pending
    months.show_result(result(("sales", [1] * 12), blocked={"purchases": ("customer_id",)}), F)
    assert "لا تظهر «إجمالي المشتريات»" in months.hint.text() and months.legend.isHidden() and months.message.isHidden()
    months.show_result(result(("sales", [1] * 12), ("purchases", [1] * 12)), F)
    assert not months.legend.isHidden() and len(months.legend.findChildren(QLabel)) >= 2
    months.show_result(result(blocked={"sales": ("supplier_id",), "purchases": ("customer_id",)}), F)
    assert "«المورد»" in months.message.text() and "«العميل»" in months.message.text() and months.content.isHidden()


# ---- الشاشة ------------------------------------------------------------------------
def drawn(panel):
    return {title: values for title, _color, values in panel.chart.series}


def test_screen_charts_follow_the_filters(make, env):
    screen = make()
    screen._set_period(START, END)
    for name, value in ((None, None), ("customer_id", env["cust"]), ("supplier_id", env["sup"]),
                        ("project_id", env["orders"][0]), ("engineer", env["engineer"])):
        if name:
            screen.edits[name].set_value(value)
        settled(screen)
        got = overview(env["db"], screen.filters)
        panels = screen.panels
        assert not any(p.pending or p.isHidden() for p in panels.values())
        assert drawn(panels["trade"]) == {s["title"]: s["values"] for s in got["trade"]["series"]}, name
        for key in BALANCES:
            rows = [] if panels[key].content.isHidden() else [n.text() for n, _b, _v in panels[key].bars.rows]
            assert rows == [n for n, _v in got[key].get("top", ())], (name, key)
        assert not [t for t in texts(screen) if SLANG.search(t)]
        if name:
            screen.edits[name].set_value(None)


def test_screen_charts_by_permission(make, env):
    SESSION.start({"id": 1}, {VIEW, "rep.purchases_report.view", "rep.customer_statement.view"})
    screen = make()
    shown = {name for name, panel in screen.panels.items() if not panel.isHidden()}
    assert shown == {"trade"} | (set(screen.cards) & {"customers"})
    assert screen.panels["trade"].heading.text() == "المشتريات بالشهر"
    assert list(drawn(screen.panels["trade"])) == ["إجمالي المشتريات"]
    SESSION.start({"id": 1}, {VIEW, "rep.expenses_report.view"})
    screen.refresh_screen()
    settled(screen)
    assert all(panel.isHidden() for panel in screen.panels.values())


def test_cards_do_not_wait_for_the_chart_and_a_new_filter_cancels_it(make, env, monkeypatch):
    """استعلام الرسم واقف: كل الكروت ظهرت ← الفلتر اتغيّر أو الشاشة اتقفلت ← الاستعلام وقف على السيرفر."""
    screen, db, real = make(), env["db"], KpiDashboardRepository.trade_months
    slow = lambda self, tx, *a: tx.execute("SELECT pg_sleep(25)")                            # noqa: E731
    sleeping = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND query LIKE 'SELECT pg_sleep%%'"
    for close in (False, True):
        monkeypatch.setattr(KpiDashboardRepository, "trade_months", slow)
        screen.refresh_screen()
        wait(lambda: db.fetch_value(sleeping) == 1)
        wait(lambda: not any(card.pending for card in screen.cards.values()))
        assert screen.panels["trade"].pending and screen.panels["trade"].message.text() == WAITING
        assert not screen.panels["profits"].pending and "الرسوم" in screen.status.text()
        monkeypatch.setattr(KpiDashboardRepository, "trade_months", real)
        if close:
            screen.close()
        else:
            screen.edits["customer_id"].set_value(env["cust"])
            assert all(panel.pending for panel in screen.panels.values())
            settled(screen)
            assert list(drawn(screen.panels["trade"])) == ["إجمالي المبيعات"] and screen.notice.isHidden()
        wait(lambda: db.fetch_value(sleeping) == 0, 8)


def test_chart_error_keeps_the_cards(make, monkeypatch):
    screen = make()
    monkeypatch.setattr(KpiDashboardRepository, "trade_months", lambda *a: (_ for _ in ()).throw(
        psycopg.OperationalError("connection is lost")))
    screen.refresh_screen()
    settled(screen)
    assert screen.panels["trade"].message.text() == NOT_COUNTED and "تعذّر الاتصال" in screen.notice.text()
    assert all(shown_number(card) is not None for card in screen.cards.values())
    assert not screen.panels["customers"].pending


# ---- نافذة التفاصيل -------------------------------------------------------------------
def test_dialog_chart_is_the_card_by_month(make, env):
    screen = make()
    for key in screen.cards:
        screen.open_detail(key)
        dialog = screen.dialog
        ready(dialog)
        assert dialog.chart.isHidden() == (key == "stock")
        wait(lambda: not dialog.months.running)
        if key == "stock":
            assert "رسمًا شهريًا" in dialog.source.text()
        else:
            expected = KpiDashboardService(env["db"]).monthly(key, screen.filters)["series"][0]
            if any(expected["values"]):
                assert drawn(dialog.chart) == {expected["title"]: expected["values"]}, key
            else:
                assert "لا توجد حركة" in dialog.chart.message.text()
        assert not [t for t in texts(dialog) if SLANG.search(t)]
        dialog.close()


def test_dialog_rows_do_not_wait_for_the_chart_and_closing_cancels_it(make, env, monkeypatch):
    screen, db = make(), env["db"]
    screen._set_period(START, END)
    settled(screen)
    monkeypatch.setattr(KpiDashboardRepository, "voucher_months", lambda self, tx, *a: tx.execute("SELECT pg_sleep(25)"))
    sleeping = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND query LIKE 'SELECT pg_sleep%%'"
    screen.open_detail("receipts")
    dialog = screen.dialog
    ready(dialog)
    wait(lambda: db.fetch_value(sleeping) == 1)
    assert dialog.months.running and dialog.chart.pending and not dialog.table.isHidden()
    assert number(dialog) == shown_number(screen.cards["receipts"])
    QTest.keyClick(dialog, Qt.Key_Escape)
    wait(lambda: db.fetch_value(sleeping) == 0, 8)
    monkeypatch.setattr(KpiDashboardRepository, "voucher_months", lambda *a: (_ for _ in ()).throw(
        psycopg.OperationalError("connection is lost")))
    screen.open_detail("receipts")
    dialog = screen.dialog
    wait(lambda: not dialog.feed.running and not dialog.months.running)
    assert "تعذّر حساب الرسم" in dialog.chart.message.text() and not dialog.table.isHidden() and dialog.notice.isHidden()


def test_short_window_shows_the_table_or_the_chart(make, env):
    screen = make()
    screen._set_period(START, END)
    settled(screen)
    screen.open_detail("sales")
    dialog = screen.dialog
    ready(dialog)
    dialog.resize(1000, 700)
    assert dialog.chart_button.isHidden() and not dialog.chart.isHidden() and not dialog.table.isHidden()
    dialog.resize(600, 441)
    assert not dialog.chart_button.isHidden() and dialog.chart.isHidden() and not dialog.table.isHidden()
    dialog.chart_button.click()
    assert not dialog.chart.isHidden() and dialog.table.isHidden() and dialog.next.isHidden()
    dialog.resize(1000, 700)
    assert not dialog.chart.isHidden() and not dialog.table.isHidden() and not dialog.next.isHidden()


# ---- المقاسات ------------------------------------------------------------------------
def check_chart(chart, where):
    """كلام المحور والشهور جوه مكانه ومن غير ما يركب على بعضه، والأعمدة جوه الرسم."""
    font = QFont(chart.font())
    font.setPixelSize(12)
    font.setWeight(QFont.ExtraBold)
    bold, slot = QFontMetrics(font), chart.slot(0).width()
    labels = chart.month_labels()
    assert any(labels), where
    places = [i for i, text in enumerate(labels) if text]
    step = min((b - a for a, b in zip(places, places[1:])), default=len(labels))
    assert all(bold.horizontalAdvance(text) <= step * slot for text in labels), where
    room = chart.width() - chart._plot().right() - chart.AXIS_GAP
    assert all(chart._metrics().horizontalAdvance(short(v)) <= room for v in chart.lines), where
    boxes = [chart.label_box(i, bold.horizontalAdvance(text)) for i, text in enumerate(labels) if text]
    assert all(b.left() >= 0 and b.right() <= chart.width() for b in boxes), where
    assert not any(a.intersects(b) for a, b in zip(boxes, boxes[1:])), where
    picture = chart.grab().toImage()                                         # كل عمود مرسوم فعلًا (الرفيع كان بيطلع فاضي)
    ratio, tone = picture.devicePixelRatio(), chart.series[0][1].lower()
    for i, value in enumerate(chart.series[0][2]):
        middle = chart.bar(0, i).center()
        if chart.bar(0, i).height() >= 4 and (value > 0 or len(chart.series) > 1):
            assert picture.pixelColor(int(middle.x() * ratio), int(middle.y() * ratio)).name() == tone, (where, i)
    ys = [chart._y(v) for v in chart.lines]
    assert all(a - b >= 13 for a, b in zip(ys, ys[1:])), (where, ys)
    for s in range(len(chart.series)):
        for i in range(len(chart.months)):
            bar = chart.bar(s, i)
            if chart.series[s][2][i]:
                assert chart.slot(i).contains(bar) and 0 <= bar.top() and bar.bottom() <= chart.height(), (where, s, i)


def check_sizes():
    """عملية لوحدها بخطوط ويندوز الحقيقية: الرسوم بأرقام كبيرة وسالبة وفاضية (كلام اللوحات بيتفحص في اختبار الشاشة)."""
    from PySide6.QtWidgets import QApplication

    from app.ui.screens.kpi_dashboard_screen import KpiDashboardScreen
    app = QApplication([])
    apply_app_theme(app)
    SESSION.start({"id": 1, "is_admin": True}, set())
    screen = KpiDashboardScreen(KpiDashboardService(SimpleNamespace(settings=None)), today=dt.date(2026, 12, 23))
    screen.feed.start = lambda job: None
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.show()
    QTest.qWait(30)
    names = [f"C-00{i} — شركة الاختبار الوهمية للتوريدات العمومية والمقاولات الكهربائية" for i in range(5)]
    for scale in ("1", "-126193917713.69", "9876126193917713.69"):
        scale, f = D(scale), F
        screen._show_card(result(("sales", [scale * (i + 1) for i in range(12)]), ("purchases", [scale * (3 - i) for i in range(12)])))
        for key in BALANCES:
            screen.panels[key].show_result(dict(key=key, applies=True, top=[(n, scale / (i + 1)) for i, n in enumerate(names)]), f)
        screen.panels["profits"].show_result(split(abs(scale) * 7, abs(scale), abs(scale) * 2), f)
        for size in ((1920, 1010), (1366, 700), (1280, 650), (1024, 700), (640, 480)):
            screen.resize(*size)
            laid_out(screen)
            where, view = (size, str(scale)), screen.scroll.viewport()
            assert screen.scroll.widget().width() <= view.width(), where
            boxes = [p.geometry() for p in screen.panels.values()] + [c.geometry() for c in screen.cards.values()]
            assert not any(a.intersects(b) for i, a in enumerate(boxes) for b in boxes[i + 1:]), where
            side = screen.panels["trade"].y() == screen.panels["profits"].y()
            assert side == (size[0] >= 1024), where
            check_chart(screen.panels["trade"].chart, where)
            for panel in screen.panels.values():
                inner = [w for w in panel.findChildren(QLabel) if w.isVisible() and w.text()]
                rects = [w.rect().translated(w.mapTo(panel, w.rect().topLeft())) for w in inner]
                for i, (widget, rect) in enumerate(zip(inner, rects)):
                    note = (*where, widget.text())
                    assert panel.rect().contains(rect), note
                    assert widget.width() >= widget.minimumSizeHint().width(), note
                    if widget.wordWrap():
                        assert widget.height() >= widget.heightForWidth(widget.width()), note
                    assert not any(rect.intersects(other) for other in rects[i + 1:]), note
            split_panel = screen.panels["profits"]
            assert split_panel.ring.isVisible(), where
            ring = split_panel.ring.rect().translated(split_panel.ring.mapTo(split_panel, split_panel.ring.rect().topLeft()))
            assert split_panel.rect().contains(ring), where
            for months, yearly in ((chart_months(END, dt.date(2024, 1, 1)), False),
                                   (tuple(dt.date(y, 1, 1) for y in range(1995, 2027)), True)):
                values = [scale * (i + 1) for i in range(len(months))]
                long = result(("sales", values), ("purchases", values[::-1])) | dict(months=months, yearly=yearly)
                screen.panels["trade"].show_result(long, f)
                laid_out(screen)
                check_chart(screen.panels["trade"].chart, (*where, len(months)))
            screen._show_card(result(("sales", values[:12]), ("purchases", values[:12])))
            for amount in split_panel.amounts.values():
                spot = amount.rect().translated(amount.mapTo(split_panel, amount.rect().topLeft()))
                assert not ring.intersects(spot), where
    screen.close()


@pytest.mark.skipif(sys.platform != "win32", reason="خطوط ويندوز")
def test_charts_fit_every_size():
    code = "from tests.test_kpi_charts import check_sizes; check_sizes(); print('ok')"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=90,
                         cwd=Path(__file__).resolve().parents[1],
                         env={**os.environ, "QT_QPA_PLATFORM": "windows", "PYTHONUTF8": "1"})
    assert run.returncode == 0 and "ok" in run.stdout, run.stderr[-3000:]
