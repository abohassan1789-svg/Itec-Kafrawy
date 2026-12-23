"""شاشة «أوامر التوريد والمهندسون»: المطابقة بكل فلتر · الصلاحيات · الاختيار من الجدول · الصفحات · الإلغاء · المقاسات."""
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
from PySide6.QtWidgets import QLabel

from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
from app.security.session import SESSION
from app.services.errors import PermissionDenied
from app.services.kpi_dashboard_service import CARDS, KpiDashboardService, KpiFilters, KpiMapService, KpiOrdersService
from app.services.project_profitability_service import ProjectProfitabilityService, profit_margin
from app.ui.common import kpi_feed
from app.ui.common.kpi_charts import LOSS, NOT_COUNTED, WAITING
from app.ui.common.theme import GREEN, apply_app_theme
from app.ui.dialogs.kpi_detail_dialog import WRAPS
from app.ui.screens import kpi_orders_screen as mod
from app.ui.screens.kpi_map_screen import KpiMapScreen
from app.ui.screens.kpi_orders_screen import MARK, NARROW, WIDE, KpiOrdersScreen
from app.ui.screens.kpi_screen_base import NO_ENGINEER, WITHOUT_ENGINEER
from tests.helpers import check_custom_plans
from tests.test_customer_receipt_allocations import env as trade, qapp
from tests.test_kpi_dashboard import END, START, cards, env
from tests.test_kpi_dashboard_screen import (
    LONG_NAME, SLANG, TODAY, check_filter_rows, check_texts, laid_out, matches, settled, shown_number, texts, wait,
)
from tests.test_kpi_detail import ENGINEER, filter_sets, make_filters, number, ready
from tests.test_kpi_map import SLEEPING, place

VIEW = KpiOrdersService.PERM + ".view"
PROFITS = "rep.project_profitability.view"


@pytest.fixture
def make(env, qapp):
    screens = []

    def build(cls=KpiOrdersScreen, wait_for=True):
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
    for pool in ("orders", "map", "details", "charts"):
        kpi_feed._pool(pool).waitForDone(5000)


@pytest.fixture
def year(make):
    screen = make()
    screen._set_period(START, END)
    settled(screen)
    return screen


def overview(db, f):
    return {r["key"]: r for r in KpiOrdersService(db).overview(f)}


# ---- الأرقام --------------------------------------------------------------------------
def test_cards_engineers_and_orders_equal_the_report_with_every_filter(env):
    """الكروت = كروت التقارير، والجدول والمهندسون = تقرير الربحية نفسه، بكل فلتر."""
    db, report, seen = env["db"], ProjectProfitabilityService(env["db"]).report, 0
    for values in filter_sets(env):
        f = make_filters(values)
        got, card = overview(db, f), None
        assert list(got)[0] == "profits" and len(got) == len(CARDS)
        if got["profits"]["applies"]:
            card = got["profits"]
            engineers, orders = card.pop("engineers"), card.pop("orders")
        assert got == cards(db, **values), values
        if card is None:
            assert f.supplier_id and "orders" not in got["profits"]
            continue
        dates = f.date_from, f.date_to
        table = report(*dates, customer_id=f.customer_id, engineer=f.engineer)       # أمر التوريد المختار مابيفلترش الجدول
        assert [(r["project_id"], r["order"], r["revenue"], r["cost"], r["profit"], r["margin"]) for r in orders["rows"]] == [
            (r["id"], r["item"], r["revenue"], r["cost"], r["profit"], r["margin"]) for r in table["rows"]], values
        assert orders["totals"] == {k: table[k] for k in ("revenue", "cost", "profit", "margin")}, values
        everyone = report(*dates, customer_id=f.customer_id)
        assert sum((e["profit"] for e in engineers), Decimal(0)) == everyone["profit"], values
        assert sum(e["count"] for e in engineers) == len(everyone["rows"])
        for one in engineers:
            own = report(*dates, customer_id=f.customer_id, engineer=one["name"] or "")
            assert (one["profit"], one["count"]) == (own["profit"], len(own["rows"])), (values, one)
        assert engineers == sorted(engineers, key=lambda e: -e["profit"])
        seen += len(engineers) == 2 and len(orders["rows"]) == 3
    assert seen >= 2


def test_engineer_written_two_ways_is_one_and_opens_the_same_choice(env):
    service = KpiOrdersService(env["db"])
    engineers = overview(env["db"], KpiFilters(START, END))["profits"]["engineers"]
    assert len(engineers) == 2 and {e["count"] for e in engineers} == {1, 2}
    (his,) = [e for e in engineers if e["id"] is not None]
    (option,) = service.options("engineer")
    assert (his["id"], his["name"]) == (option["id"], option["name"])
    (none,) = [e for e in engineers if e["id"] is None]
    assert none["name"] is None and none["profit"] == cards(env["db"], engineer="")["profits"]["value"]


def test_one_profit_query_and_no_slow_plan(env, monkeypatch):
    asked, real = [], KpiDashboardRepository.profits
    monkeypatch.setattr(KpiDashboardRepository, "profits", lambda self, tx, *a: asked.append(a) or real(self, tx, *a))
    f = KpiFilters(START, END, engineer=ENGINEER, project_id=env["orders"][0])
    overview(env["db"], f)
    assert len(asked) == 1
    check_custom_plans(env["db"], lambda: overview(env["db"], f))


def test_table_is_from_the_same_snapshot_as_the_cards(env):
    from app.database.db import Database
    db, f = env["db"], KpiFilters(START, END)
    before = overview(db, f)
    stream = KpiOrdersService(Database(db.settings)).overview(f)
    first = next(stream)
    db.execute("UPDATE acc.projects SET sales_engineer = 'اسم جديد' WHERE id = %s", [env["orders"][2]])
    assert first == before["profits"] and {r["key"]: r for r in stream} == {k: v for k, v in before.items() if k != "profits"}
    assert len(overview(db, f)["profits"]["engineers"]) == 2


# ---- الصلاحيات ------------------------------------------------------------------------
def test_screen_has_its_own_permission_and_tables_follow_their_report(make, env):
    db, f = env["db"], KpiFilters(START, END)
    SESSION.start({"id": 1}, {VIEW, PROFITS})
    assert list(overview(db, f)) == ["profits"]
    assert KpiOrdersService(db).detail("profits", f)["count"] == 3
    for other in (KpiDashboardService(db), KpiMapService(db)):
        for call in (lambda: other.overview(f), lambda: other.detail("profits", f), lambda: other.options("engineer")):
            with pytest.raises(PermissionDenied):
                call()
    screen = make()
    assert list(screen.cards) == ["profits"] and not any(p.isHidden() for p in screen.panels.values())
    screen._set_period(START, END)
    settled(screen)
    screen.open_detail("profits")
    ready(screen.dialog)
    assert number(screen.dialog) == shown_number(screen.cards["profits"])
    screen.dialog.close()
    SESSION.start({"id": 1}, {VIEW, "rep.sales_report.view"})               # من غير الربحية: ولا رقم ولا اسم
    assert all("engineers" not in r and "orders" not in r for r in overview(db, f).values())
    screen.refresh_screen()
    settled(screen)
    assert list(screen.cards) == ["sales", "sales_returns"] and all(p.isHidden() for p in screen.panels.values())
    SESSION.start({"id": 1}, {VIEW})
    screen.refresh_screen()
    settled(screen)
    assert not screen.cards and "لا توجد مؤشرات متاحة" in screen.notice.text()
    SESSION.start({"id": 1}, {PROFITS, KpiMapService.PERM + ".view"})
    with pytest.raises(PermissionDenied):
        overview(db, f)


# ---- الاختيار ----------------------------------------------------------------------------
def names(panel):
    return [title.text() for title, _bar, _amount in panel.bars.rows]


def total_profit(panel):
    return panel.table.foot.item(0, [key for key, _title in panel.table.columns].index("profit")).text()


def order_cells(screen):
    table = screen.panels["orders"].table.body
    return [table.item(r, 0).text().split("\n")[0] for r in range(table.rowCount())]      # السطر التاني في الشكل الضيق


def click_order(screen, row):
    table = screen.panels["orders"].table.body
    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualItemRect(table.item(row, 1)).center())


def test_picking_an_order_filters_the_cards_and_keeps_the_table(year, env):
    screen, panel = year, year.panels["orders"]
    before = order_cells(screen)
    assert len(before) == 3 and total_profit(panel) == mod.money(screen.cards["profits"].value)
    row = panel.rows[1]
    click_order(screen, 1)
    assert screen.edits["project_id"].currentData() == row["project_id"]
    assert screen.edits["project_id"].text() == row["order"]
    assert panel.pending and not panel.content.isHidden() and order_cells(screen)[1] == MARK + before[1]   # فورًا
    settled(screen)
    matches(screen, cards(env["db"], project_id=row["project_id"]))
    assert not panel.pending and order_cells(screen) == [before[0], MARK + before[1], before[2]]
    assert len(names(screen.panels["engineers"])) == 2
    assert not [t for t in texts(screen) if SLANG.search(t)]
    click_order(screen, 1)                                                   # تاني مرة ← الكل
    assert screen.edits["project_id"].currentData() is None
    settled(screen)
    matches(screen, cards(env["db"]))
    assert order_cells(screen) == before


def test_picking_an_engineer_filters_the_table_and_clears_the_order(year, env):
    screen, panel = year, year.panels["engineers"]
    screen.edits["project_id"].set_value(env["orders"][2])
    settled(screen)
    line = next(i for i, e in enumerate(panel.rows) if e["id"] is not None)
    QTest.mouseClick(panel.bars.rows[line][1], Qt.LeftButton)                # على الشريط نفسه
    assert screen.edits["project_id"].currentData() is None and screen.panels["orders"].message.text() == WAITING
    settled(screen)
    matches(screen, cards(env["db"], engineer=ENGINEER))
    assert names(panel)[line].startswith(MARK) and len(panel.rows) == 2 and len(order_cells(screen)) == 2
    other = 1 - line
    panel.bars.rows[other][0].setFocus()
    QTest.keyClick(panel.bars.rows[other][0], Qt.Key_Return)                 # بلا مهندس مبيعات
    settled(screen)
    assert screen.filters.engineer == "" and screen.edits["engineer"].currentData() == NO_ENGINEER
    assert names(panel)[other] == MARK + WITHOUT_ENGINEER
    matches(screen, cards(env["db"], engineer=""))
    assert [r["project_id"] for r in screen.panels["orders"].rows] == [env["orders"][2]]
    QTest.keyClick(panel.bars.rows[other][0], Qt.Key_Space)
    settled(screen)
    assert screen.filters.active == () and len(order_cells(screen)) == 3


def test_order_by_keyboard_and_by_the_filter_field(year, env):
    screen, table = year, year.panels["orders"].table.body
    table.setFocus()
    table.setCurrentCell(2, 0)
    QTest.keyClick(table, Qt.Key_Return)
    settled(screen)
    assert screen.filters.project_id == screen.panels["orders"].rows[2]["project_id"]
    screen.edits["project_id"].set_value(env["orders"][0])                   # من خانة البحث ← الجدول بيعلّم عليه
    settled(screen)
    (marked,) = [t for t in order_cells(screen) if t.startswith(MARK)]
    assert "Itec-950" in marked
    screen.edits["engineer"].set_value(NO_ENGINEER)                          # أمر مش بتاع المهندس ← أصفار وسطر بيقول ليه
    settled(screen)
    assert shown_number(screen.cards["profits"]) == 0 and "غير موجود في الجدول" in screen.panels["orders"].hint.text()
    screen.edits["supplier_id"].set_value(env["sup"])
    settled(screen)
    for name in ("engineers", "orders", "profits"):
        assert "«المورد»" in screen.panels[name].message.text() and screen.panels[name].content.isHidden(), name
    assert not [t for t in texts(screen) if SLANG.search(t)]


def test_empty_period_and_error(year, monkeypatch):
    screen, real = year, KpiDashboardRepository.profits
    monkeypatch.setattr(KpiDashboardRepository, "profits", lambda *a: (_ for _ in ()).throw(
        psycopg.OperationalError("connection is lost")))
    screen.refresh_screen()
    settled(screen)                                                          # الأرقام القديمة مابتفضلش بعد الخطأ
    assert "تعذّر الاتصال" in screen.notice.text()
    for panel in screen.panels.values():
        assert panel.message.text() == NOT_COUNTED and panel.content.isHidden()
    monkeypatch.setattr(KpiDashboardRepository, "profits", real)
    screen._set_period(START.replace(year=2020), END.replace(year=2020))
    settled(screen)
    assert all("لا توجد حركة" in panel.message.text() for panel in screen.panels.values())
    screen.refresh_screen()                                                  # تحديث ومفيش سطور معروضة
    settled(screen)
    assert all("لا توجد حركة" in panel.message.text() for panel in screen.panels.values())


# ---- الصفحات -----------------------------------------------------------------------------
def fake(count, engineers=3, value=Decimal("8424310.55"), name="أمر اختبار"):
    """كارت أرباح وهمي بنفس شكل الـ service: نص الأوامر خسارة، وأول مهندس فاضي."""
    rows = []
    for i in range(count):
        profit = value * (count - 2 * i) / max(count, 1)
        who = i % engineers or None
        rows.append(dict(project_id=i + 1, code=f"Itec-{i + 1}", name=name, order=f"Itec-{i + 1} — {name}",
                         engineer=who and f"مهندس اختبار {who}", engineer_name=who and f"مهندس اختبار {who}", engineer_id=who,
                         party=LONG_NAME, revenue=value, cost=value - profit, profit=profit, margin=Decimal("-12.345")))
    totals = {k: sum((r[k] for r in rows), Decimal(0)) for k in ("revenue", "cost", "profit")}
    return dict(key="profits", applies=True, value=totals["profit"], net=totals["revenue"], margin=Decimal("0.1"), count=count,
                parts=dict(goods=abs(value) * 7, expenses=abs(value), profit=abs(value) * 2), via_order=False, note="",
                engineers=KpiOrdersService._engineers(rows),
                orders=dict(rows=rows, totals=totals | dict(margin=profit_margin(totals["profit"], totals["revenue"]))))


def test_many_orders_and_engineers_are_paged(make):
    screen = make()
    orders, engineers = screen.panels["orders"], screen.panels["engineers"]
    card = fake(100, 20)
    screen._show_card(card)
    assert orders.pager.pages == 9 and orders.table.body.rowCount() == 12 and engineers.pager.pages == 3
    assert "عدد الأوامر: 100" in orders.pager.total.text() and "عدد المهندسين: 19" in engineers.pager.total.text()
    seen, people = [], []
    for page in range(9):
        assert orders.pager.previous.isEnabled() == (page > 0) and orders.pager.next.isEnabled() == (page < 8)
        assert total_profit(orders) == mod.money(card["orders"]["totals"]["profit"])
        seen += order_cells(screen)
        orders.pager.next.click()
    assert seen == [r["order"] for r in card["orders"]["rows"]]
    for _page in range(3):
        people += names(engineers)
        assert max(bar.share for _t, bar, _a in engineers.bars.rows) <= 1
        engineers.pager.next.click()
    assert people == [e["name"] or WITHOUT_ENGINEER for e in card["engineers"]]
    most = max(abs(e["profit"]) for e in card["engineers"])
    assert engineers.bars.rows[-1][1].share == pytest.approx(float(abs(card["engineers"][-1]["profit"]) / most))
    screen._show_card(card)                                                  # تحديث بنفس الفلاتر ← نفس الصفحة
    assert orders.pager.page == 9
    orders.chosen = 30                                                       # اختيار جديد ← صفحته
    screen._show_card(card)
    assert orders.pager.page == 3 and [t for t in order_cells(screen) if t.startswith(MARK)] == [MARK + seen[29]]
    orders.pager.go(1)
    screen._show_card(card)
    assert orders.pager.page == 1                                            # نفس الاختيار ← مابيرجّعوش غصب عنه
    screen._show_card(fake(5))
    assert orders.pager.pages == orders.pager.page == 1 and orders.pager.next.isHidden()


def test_loss_is_not_told_by_color_only(make):
    screen = make()
    screen.resize(1920, 1000)
    laid_out(screen)
    screen._show_card(fake(4))
    laid_out(screen)
    table = screen.panels["orders"].table.body
    bar = [c for c, _t in WIDE].index("bar")
    picture = table.grab().toImage()
    ratio = picture.devicePixelRatio()
    for r, row in enumerate(screen.panels["orders"].page_rows):
        share, text = table.item(r, bar).data(Qt.UserRole), table.item(r, 5).text()
        assert (share < 0) == (row["profit"] < 0) == ("-" in text)
        box = table.visualItemRect(table.item(r, bar)).translated(table.viewport().pos())
        for side, tone in ((1, GREEN), (-1, LOSS)):                          # الربح يمين الخط والخسارة شماله
            at = box.center().x() + side * 5
            drawn = picture.pixelColor(int(at * ratio), int(box.center().y() * ratio)).name().upper() == tone.upper()
            assert drawn == (share * side > 0), (r, side)


# ---- الإلغاء والتفاصيل -------------------------------------------------------------------
@pytest.mark.parametrize("action", ["pick", "close"])
def test_table_does_not_wait_for_the_cards_and_picking_cancels_them(year, env, monkeypatch, action):
    screen, db, real = year, env["db"], KpiDashboardRepository.vouchers
    monkeypatch.setattr(KpiDashboardRepository, "vouchers", lambda self, tx, *a: tx.execute("SELECT pg_sleep(25)"))
    screen.refresh_screen()
    wait(lambda: db.fetch_value(SLEEPING) == 1)
    wait(lambda: not any(panel.pending for panel in screen.panels.values()))
    assert screen.cards["receipts"].pending and not screen.cards["profits"].pending
    monkeypatch.setattr(KpiDashboardRepository, "vouchers", real)
    if action == "close":
        screen.close()
    else:
        click_order(screen, 0)
        settled(screen)
        matches(screen, cards(db, project_id=screen.panels["orders"].rows[0]["project_id"]))
    wait(lambda: db.fetch_value(SLEEPING) == 0, 8)


def test_other_screens_do_not_wait_for_it(make, env, monkeypatch):
    first, second = make(), make(KpiMapScreen)
    real = KpiDashboardRepository.profits
    monkeypatch.setattr(KpiDashboardRepository, "profits", lambda self, tx, *a: tx.execute("SELECT pg_sleep(25)"))
    first.refresh_screen()
    wait(lambda: env["db"].fetch_value(SLEEPING) == 1)
    monkeypatch.setattr(KpiDashboardRepository, "profits", real)
    second.refresh_screen()
    settled(second)
    assert first.feed.running and not second.panels["cash"].pending
    first.close()
    wait(lambda: env["db"].fetch_value(SLEEPING) == 0, 8)


def test_every_card_opens_its_details(year):
    for key, card in year.cards.items():
        QTest.keyClick(card, Qt.Key_Return)
        ready(year.dialog)
        assert year.dialog.key == key and number(year.dialog) == shown_number(card)
        year.dialog.close()


# ---- المقاسات ------------------------------------------------------------------------------
# المقاس: (أعمدة الكروت، الجدول جنب الباقي، المهندسين جنب الحلقة لو الجدول تحتهم)
SIZES = {(1920, 1010): (6, True), (1707, 912): (6, True), (1366, 700): (6, True), (1280, 650): (6, True),
         (1024, 700): (4, False), (640, 480): (2, False)}


def not_clipped(label, where):
    """الكلام المكسور على سطور مابيلمسش حافته الشمال (Qt بيزحزحه بمسافة آخر السطر)."""
    picture = label.grab().toImage()
    back = picture.pixelColor(picture.width() - 1, 0).lightness()
    assert all(abs(picture.pixelColor(0, y).lightness() - back) < 25 for y in range(picture.height())), (*where, label.text())


def check_layout(screen, where, side):
    boxes = {**{k: place(screen, c) for k, c in screen.cards.items()}, **{k: place(screen, p) for k, p in screen.panels.items()}
             | {"card": place(screen, screen.cards["profits"])}}
    boxes = {k: v for k, v in boxes.items() if k != "profits"} | {"split": place(screen, screen.panels["profits"])}
    for (a, one), (b, two) in combinations(boxes.items(), 2):
        assert not one.intersects(two), (*where, a, b)
    engineers, split, orders = boxes["engineers"], boxes["split"], boxes["orders"]
    if side:
        assert engineers.left() > orders.right() and split.top() > engineers.bottom() and orders.top() == engineers.top(), where
    else:
        assert orders.top() > max(engineers.bottom(), split.bottom()), where
        assert (engineers.top() == split.top()) == (screen.width() >= 1024), where
    tops = [c.y() for c in screen.cards.values()]
    lead, last = screen.cards["profits"], list(screen.cards.values())[-1]
    assert lead.y() == min(tops) and place(screen, last).left() == place(screen, screen.panels["orders"]).left(), where


def check_table(screen, where):
    """المبالغ من غير قص، والجدول وإجماليه بنفس الأعمدة ومن غير فراغ جنبهم ولا بينهم."""
    panel = screen.panels["orders"]
    body, foot, columns = panel.table.body, panel.table.foot, panel.table.columns
    total = sum(body.columnWidth(c) for c in range(len(columns)))
    assert total >= body.viewport().width(), where
    scrolls = total > body.viewport().width()
    assert body.rowViewportPosition(body.rowCount() - 1) + body.rowHeight(body.rowCount() - 1) == body.viewport().height(), where
    assert body.horizontalScrollBar().isVisible() == scrolls, where
    for c, (key, _title) in enumerate(columns):
        assert body.columnWidth(c) == foot.columnWidth(c) and body.columnWidth(c) >= body.horizontalHeader().sectionSizeHint(c)
        for table in (body, foot):
            if key not in WRAPS and key != "bar":
                need = max(table.fontMetrics().horizontalAdvance(table.item(r, c).text()) for r in range(table.rowCount()))
                assert table.columnWidth(c) >= need + 8, (*where, key)
    return scrolls


def check_sizes():
    """عملية لوحدها بخطوط ويندوز الحقيقية: الأرقام بتوصل والمقاس ثابت، وبعدها نفس الأرقام مع تغيير المقاس."""
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    apply_app_theme(app)
    SESSION.start({"id": 1, "is_admin": True}, set())
    screen = KpiOrdersScreen(KpiOrdersService(SimpleNamespace(settings=None)), today=TODAY)
    screen.feed.start = lambda job: None
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.show()
    units = [dict(unit=f"وحدة {i}", qty=Decimal("15230.5")) for i in range(5)]
    name = "أمر توريد وهمي لتجهيز محطة كهرباء اختبارية بالمنطقة الصناعية"
    for text in ("361710.88", "8424310.55", "-126193917713.69", "-9876126193917713.69"):
        value = Decimal(text)
        results = [fake(40, 11, value, name), *(dict(
            key=key, applies=key != "stock" or value > 0, value=value, net=value, via_order=value < 0, count=1234, units=units,
            note="لا ينطبق «العميل» و«المورد» و«مهندس المبيعات» على هذا المؤشر") for key in screen.cards if key != "profits")]
        for size, (columns, side) in SIZES.items():
            screen.resize(*size)
            where = (size, text)
            for chosen in (None, 3):
                screen._waiting()
                laid_out(screen)
                screen.panels["orders"].chosen = screen.panels["engineers"].chosen = chosen
                for result in results:
                    screen._show_card(result)
                laid_out(screen)
                assert (screen.width(), screen.height()) == size, where
                assert screen.scroll.widget().width() <= screen.scroll.viewport().width(), where
                check_texts(screen, where)
                check_layout(screen, where, side)
                scrolls = check_table(screen, where)
                if value > -10 ** 9:                                         # السكرول بالعرض للأرقام الخيالية بس
                    assert not scrolls, where
                    assert (screen.panels["orders"].table.columns is WIDE) == (size[0] >= 1024), where
                for label in (*(c.detail for c in screen.cards.values()), *(p.hint for p in screen.panels.values())):
                    if label.isVisible() and label.text():
                        not_clipped(label, where)
            if value > 0:
                assert screen._layout_key[0][:2] == (columns, side), where
    for size in SIZES:                                                       # تغيير المقاس والأرقام معروضة
        screen.resize(*size)
        laid_out(screen)
        check_table(screen, (size, "resize"))
    check_filter_rows(screen)
    screen.close()


@pytest.mark.skipif(sys.platform != "win32", reason="خطوط ويندوز")
def test_every_size_fits():
    code = "from tests.test_kpi_orders import check_sizes; check_sizes(); print('ok')"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=120,
                         cwd=Path(__file__).resolve().parents[1],
                         env={**os.environ, "QT_QPA_PLATFORM": "windows", "PYTHONUTF8": "1"})
    assert run.returncode == 0 and "ok" in run.stdout, run.stderr[-3000:]
