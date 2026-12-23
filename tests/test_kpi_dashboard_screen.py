"""شاشة «المؤشرات الإجمالية»: الصلاحيات · الفلاتر · الكارت اللي ماينطبقش · تغيير الفلتر والقفل وقت الحساب · المقاسات."""
import datetime as dt
import os
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from threading import Event
from time import monotonic

import psycopg
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton, QWidget

from app.security.session import SESSION
from app.services import navigation_service as nav
from app.services.errors import PermissionDenied
from app.services.kpi_dashboard_service import CARDS, TRADE_CHART, KpiDashboardService, KpiFilters, chart_months
from app.ui.common import kpi_feed
from app.ui.common.theme import apply_app_theme
from app.ui.dialogs.kpi_detail_dialog import error_text
from app.ui.screens import kpi_screen_base as mod
from app.ui.screens.kpi_dashboard_screen import KpiDashboardScreen, columns_for
from app.ui.screens.kpi_screen_base import detail, periods
from tests.test_customer_receipt_allocations import env as trade, qapp
from tests.test_kpi_dashboard import cards, env

TODAY = dt.date(2026, 12, 23)
START, END = dt.date(2026, 1, 1), dt.date(2026, 12, 31)
VIEW = KpiDashboardService.PERM + ".view"
# كلمات عامية ماتظهرش في شاشة نصوصها بالفصحى
SLANG = re.compile(r"\b(مش|مفيش|عشان|دلوقتي|لحد|بتاع|اللي|دي|ده|لسه|تاني|مالوش|مالهاش|اختار|القايمة|زي|كده|بس|تمام)\b")


def wait(until, seconds=15):
    limit = monotonic() + seconds
    while not until():
        assert monotonic() < limit, "الحساب مااكتملش"
        QTest.qWait(5)


def settled(screen):
    wait(lambda: not screen.timer.isActive() and not screen.feed.running)


@pytest.fixture
def make(env, qapp):
    screens = []

    def build(wait_for=True, **kw):
        screen = KpiDashboardScreen(KpiDashboardService(env["db"]), today=TODAY, **kw)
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
    kpi_feed._pool().waitForDone(5000)


def shown_number(card):
    text = re.sub(r"<[^>]+>|[⁦⁩,]", "", card.number.text())
    return None if text == "—" else Decimal(text)


def matches(screen, expected):
    assert set(screen.cards) == set(expected)
    for key, card in expected.items():
        assert shown_number(screen.cards[key]) == card["value"], key


def texts(screen):
    out = []
    for w in [screen, *screen.findChildren(QWidget)]:
        out += [w.toolTip(), w.accessibleName(), w.accessibleDescription()]
        if isinstance(w, (QLabel, QPushButton, QLineEdit)):
            out.append(w.text())
        if isinstance(w, QLineEdit):
            out.append(w.placeholderText())
    return [t for t in out if t]


def test_opens_on_last_two_months_without_loading_names(make, env, monkeypatch):
    monkeypatch.setattr(KpiDashboardService, "options", lambda *a: pytest.fail("الأسماء اتحمّلت مع فتح الشاشة"))
    screen = make()
    f = screen.filters
    assert (f.date_from, f.date_to) == (dt.date(2026, 11, 1), END) and f.active == ()
    assert screen.chips["آخر شهرين"].isChecked() and screen.from_edit.text() == "01/11/2026"
    matches(screen, cards(env["db"], start=f.date_from, end=f.date_to))
    assert "آخر تحديث" in screen.status.text() and screen.notice.isHidden()


def test_filters_change_numbers_and_f5_repeats(make, env):
    screen = make()
    screen._set_period(START, END)
    settled(screen)
    matches(screen, cards(env["db"]))
    for name, value, choice in (("customer_id", env["cust"], env["cust"]), ("supplier_id", env["sup"], env["sup"]),
                                ("project_id", env["orders"][0], env["orders"][0]),
                                ("engineer", env["orders"][0], None), ("engineer", mod.NO_ENGINEER, "")):
        edit = screen.edits[name]
        edit.set_value(value)
        settled(screen)
        choice = edit.row()["name"] if choice is None else choice
        assert getattr(screen.filters, name) == choice
        expected = cards(env["db"], **{name: choice})
        matches(screen, expected)
        for key, card in screen.cards.items():
            assert card.off == (not expected[key]["applies"])
            assert card.via.isHidden() == (not expected[key]["via_order"])
        QTest.keyClick(screen, Qt.Key_F5)
        assert screen.timer.isActive()
        settled(screen)
        matches(screen, expected)
        edit.set_value(None)
    screen.edits["customer_id"].set_value(env["cust"])
    screen.reset()
    settled(screen)
    assert screen.filters == KpiFilters(dt.date(2026, 11, 1), END)


def test_blocked_card_is_grey_with_reason_and_no_number(make, env):
    screen = make()
    screen.edits["supplier_id"].set_value(env["sup"])
    settled(screen)
    card = screen.cards["sales"]
    assert card.off and shown_number(card) is None and card.via.isHidden()
    assert card.detail.text() == "لا ينطبق «المورد» على هذا المؤشر"
    assert not screen.cards["purchases"].off


def test_unknown_text_stops_the_numbers_until_cleared(make, env):
    screen = make()
    edit = screen.edits["customer_id"]
    edit.setFocus()
    edit.setText("كلام غير موجود")
    screen.refresh_screen()                                     # F5 قبل ما الخانة تتساب
    assert edit.bad and "«العميل»" in screen.notice.text() and not screen.timer.isActive() and not screen.feed.running
    assert all(shown_number(c) is None for c in screen.cards.values())
    assert not SLANG.search(edit.toolTip())
    edit.selectAll()
    QTest.keyClick(edit, Qt.Key_Delete)
    assert not edit.bad and screen.notice.isHidden()
    settled(screen)
    assert screen.filters.customer_id is None and shown_number(screen.cards["sales"]) is not None


def test_dates_in_wrong_order_and_errors_show_inside_the_screen(make, monkeypatch):
    screen = make()
    screen.to_edit.setDate(screen.from_edit.date().addDays(-1))
    settled(screen)
    assert "تاريخ البداية" in screen.notice.text() and not screen.notice.isHidden()
    assert all(shown_number(c) is None and "لم يُحسب" in c.detail.text() for c in screen.cards.values())
    screen.reset()
    settled(screen)
    assert screen.notice.isHidden()

    real = KpiDashboardService.overview

    def broken(self, filters):
        stream = real(self, filters)
        yield next(stream)
        raise psycopg.OperationalError("connection is lost")

    monkeypatch.setattr(KpiDashboardService, "overview", broken)
    screen.refresh_screen()
    settled(screen)
    assert "تعذّر الاتصال" in screen.notice.text()
    assert sum(shown_number(c) is not None for c in screen.cards.values()) == 1      # اللي طلع من اللقطة بيفضل
    monkeypatch.setattr(KpiDashboardService, "options", lambda *a: 1 / 0)
    screen.edits["project_id"].open_search()
    assert "قائمة الاختيارات" in screen.notice.text() and not SLANG.search(screen.notice.text())


def test_new_filter_while_counting_drops_the_old_result(make, env, monkeypatch):
    """الحساب القديم واقف على كارته التاني ← الفلتر اتغيّر ← ولا كارت منه يظهر، واتصاله يتقفل."""
    screen = make()
    runs, stuck, release = [], Event(), Event()
    real_run, real_cards = kpi_feed._Run, KpiDashboardService.overview

    class Run(real_run):
        def __init__(self, *args):
            super().__init__(*args)
            runs.append(self)

    def slow(self, filters):
        for i, card in enumerate(real_cards(self, filters)):
            if filters.customer_id is None:
                card["value"] = Decimal("123456.78")
                if i == 1:
                    stuck.set()
                    release.wait(10)
            yield card

    monkeypatch.setattr(kpi_feed, "_Run", Run)
    monkeypatch.setattr(KpiDashboardService, "overview", slow)
    screen.refresh_screen()
    wait(stuck.is_set)
    wait(lambda: shown_number(screen.cards["sales"]) == Decimal("123456.78"))     # أول كارت ظهر والباقي لسه
    assert screen.cards["stock"].pending and "1 من 11" in screen.status.text()
    screen.edits["customer_id"].set_value(env["cust"])
    assert all(c.pending and shown_number(c) is None for c in screen.cards.values())       # القديم اختفى فوراً
    release.set()
    settled(screen)
    monkeypatch.undo()
    matches(screen, cards(env["db"], customer_id=env["cust"], start=dt.date(2026, 11, 1)))
    assert len(runs) == 2 and all(r.db._conn is None for r in runs)


@pytest.mark.parametrize("action", ["filter", "close"])
def test_cancel_stops_the_query_on_the_server(make, env, monkeypatch, action):
    """استعلام طويل شغال: الإلغاء بيوقفه على السيرفر نفسه والاتصال بيتقفل، من غير رسالة."""
    from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
    screen = make()
    db = env["db"]
    monkeypatch.setattr(KpiDashboardRepository, "stock", lambda self, tx, day: tx.execute("SELECT pg_sleep(25)"))
    sleeping = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND query LIKE 'SELECT pg_sleep%%'"
    screen.refresh_screen()
    wait(lambda: db.fetch_value(sleeping) == 1)
    started = monotonic()
    if action == "close":
        screen.close()
    else:
        screen.edits["customer_id"].set_value(env["cust"])       # المخزون ماينطبقش ← مابيتحسبش
        settled(screen)
        assert screen.notice.isHidden() and shown_number(screen.cards["sales"]) is not None
    wait(lambda: db.fetch_value(sleeping) == 0)
    assert kpi_feed._pool().waitForDone(5000) and monotonic() - started < 10
    if action == "close":
        QTest.qWait(30)
        assert screen.cards["stock"].pending and not screen.feed.running


def test_permissions_show_only_allowed_cards_and_their_filters(make, env):
    assert "kpi_dashboard" in {t.code for s in nav.reg.SECTIONS for g in s.groups for t in g.targets}
    SESSION.start({"id": 1}, {VIEW, "rep.sales_report.view", "rep.stock_valuation.view"})
    screen = make()
    assert list(screen.cards) == ["sales", "sales_returns"]               # المخزون محتاج «إظهار التكلفة والربح» كمان
    hidden = [name for name in screen.edits if screen.fields[name].isHidden()]
    assert hidden == ["supplier_id"]
    service = screen.service
    assert service.options("customer_id") and service.options("engineer") and service.options("project_id")
    with pytest.raises(PermissionDenied):
        service.options("supplier_id")                                    # مفيش كارت موردين ← أسماؤهم مابتتعرضش
    SESSION.start({"id": 1}, {VIEW})
    screen.refresh_screen()
    settled(screen)
    assert not screen.cards and "لا توجد مؤشرات متاحة" in screen.notice.text()
    SESSION.start({"id": 1}, {"rep.sales_report.view"})                   # من غير صلاحية الشاشة نفسها
    with pytest.raises(PermissionDenied):
        service.options("customer_id")
    assert not make().cards


def test_options_rows(env):
    service = KpiDashboardService(env["db"])
    assert [r["id"] for r in service.options("customer_id", env["cust"])] == [env["cust"]]
    assert [r["id"] for r in service.options("supplier_id", env["sup"])] == [env["sup"]]
    assert set(env["orders"]) <= {r["id"] for r in service.options("project_id")}
    assert [r["code"] for r in service.options("project_id", env["orders"][1])] == ["Itec-951"]
    assert [r["orders"] for r in service.options("engineer")] == [2]


LONG_NAME = "C-0012 — شركة الاختبار الوهمية للتوريدات العمومية والمقاولات الكهربائية"
SIZES = {(1920, 1010): 6, (1366, 700): 4, (1280, 650): 4, (1024, 700): 3, (640, 480): 2}


def laid_out(screen):
    """يستنى التخطيط يثبت بعد تغيير المقاس (وقت ثابت مابيكفّيش لو الجهاز مضغوط)."""
    last, same = None, 0
    for _ in range(200):
        QTest.qWait(10)
        now = [w.geometry().getRect() for w in screen.findChildren(QWidget)]
        same = same + 1 if now == last else 0
        last = now
        if same == 2:
            return
    raise AssertionError("التخطيط ماثبتش")


def check_texts(screen, where):
    """مفيش كلام مقصوص ولا خارج من الشاشة."""
    view = screen.scroll.viewport()
    for widget in screen.findChildren(QLabel) + screen.findChildren(QPushButton):
        if not widget.isVisible() or not widget.text():
            continue
        note = (*where, widget.text())
        assert widget.width() >= widget.minimumSizeHint().width(), note
        if isinstance(widget, QLabel) and widget.wordWrap():
            assert widget.height() >= widget.heightForWidth(widget.width()), note
        if view.isAncestorOf(widget):
            left = widget.mapTo(view, widget.rect().topLeft()).x()
            assert left >= 0 and left + widget.width() <= view.width(), note


def not_clipped(label, where):
    """الكلام المكسور على سطور مابيلمسش حافته الشمال (Qt بيزحزحه بمسافة آخر السطر)."""
    picture = label.grab().toImage()
    back = picture.pixelColor(picture.width() - 1, 0).lightness()
    assert all(abs(picture.pixelColor(0, y).lightness() - back) < 25 for y in range(picture.height())), (*where, label.text())


def check_sizes():
    """بيشتغل في عملية لوحده بخطوط ويندوز الحقيقية (offscreen مافيهوش خطوط ← المقاسات فيه مالهاش معنى)."""
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    apply_app_theme(app)
    SESSION.start({"id": 1, "is_admin": True}, set())
    screen = KpiDashboardScreen(KpiDashboardService(SimpleNamespace(settings=None)), today=TODAY)
    screen.feed.start = lambda f: None
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.show()
    QTest.qWait(30)
    for value in ("3266536596.40", "-126193917713.69", "-9876126193917713.69"):         # الأخير أطول من أي كارت عادي
        value = Decimal(value)
        for key, card in screen.cards.items():
            screen._show_card(dict(key=key, applies=key != "stock", value=value, net=value, via_order=True, count=1234567,
                                   margin=Decimal("-12.345"), top=[(LONG_NAME, value / n) for n in range(1, 6)],
                                   parts=dict(goods=-value, expenses=value, profit=value),
                                   note="لا ينطبق «العميل» و«المورد» و«مهندس المبيعات» على هذا المؤشر"))
        months = chart_months(END)
        screen._show_card(dict(key="trade", months=months, blocked={}, series=[
            dict(key=key, title=CARDS[key].title, values=[value / (n + 1) for n in range(12)]) for key in TRADE_CHART]))
        for size, columns in SIZES.items():
            screen.resize(*size)
            laid_out(screen)
            where = (size, str(value))
            view = screen.scroll.viewport()
            assert (screen.width(), screen.height()) == size, where
            assert screen.scroll.widget().width() <= view.width(), where
            placed = list(screen.cards.values())
            tops = [c.y() for c in placed]
            if value > Decimal("-1e12"):
                assert tops.count(min(tops)) == columns, where
            widths = [c.width() for c in placed[:-1]]
            assert max(widths) - min(widths) <= 2, where                                       # أعمدة متساوية
            assert placed[-1].x() == min(c.x() for c in placed), where                         # الأخير بيكمّل صفّه
            check_texts(screen, where)
    check_filter_rows(screen)
    screen.close()


def check_filter_rows(screen):
    """الفلاتر صفّين من 1024 وفوق، ومفيش خانة فوق خانة، والاسم الطويل بينتهي بـ «…» ومكتوب كامل تحت."""
    long = LONG_NAME
    for filled in (False, True):
        for name, edit in screen.edits.items():
            edit.set_party(7, dict(id=7, code="C-0012", name=long if name == "engineer" else long.partition(" — ")[2])
                           ) if filled else edit.set_party(None)
        for size in SIZES:
            screen.resize(*size)
            laid_out(screen)
            boxes = [screen.from_edit, screen.to_edit, *screen.chips.values(), screen.clear_button, *screen.edits.values(),
                     *(b for b in screen.scroll.widget().findChildren(QPushButton) if b.text() == "🔍")]
            rects = [w.rect().translated(w.mapTo(screen, w.rect().topLeft())) for w in boxes]
            for i, one in enumerate(rects):
                assert not any(one.intersects(other) for other in rects[i + 1:]), (size, filled, i)
            dates, searches = rects[:8], rects[8:12]
            if size[0] >= 1024:
                assert max(r.top() for r in dates) < min(r.bottom() for r in dates), size       # صف واحد
                assert len({r.top() for r in searches}) == 1 and searches[0].top() > dates[0].bottom(), size
                assert max(r.width() for r in searches) - min(r.width() for r in searches) <= 2, size
            for name, edit in screen.edits.items():
                if filled and edit.is_cut():
                    assert edit._shown_text().endswith("…") and edit.text() in screen.scope.text(), (size, name)
            assert screen.scope.height() >= screen.scope.heightForWidth(screen.scope.width()), size
            assert filled or "العميل:" not in screen.scope.text()


@pytest.mark.skipif(sys.platform != "win32", reason="خطوط ويندوز")
def test_every_size_fits():
    code = "from tests.test_kpi_dashboard_screen import check_sizes; check_sizes(); print('ok')"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=60,
                         cwd=Path(__file__).resolve().parents[1],
                         env={**os.environ, "QT_QPA_PLATFORM": "windows", "PYTHONUTF8": "1"})
    assert run.returncode == 0 and "ok" in run.stdout, run.stderr[-3000:]


def test_column_steps():
    assert [columns_for(w) for w in (1920, 1700, 1366, 1100, 1024, 830, 640)] == [6, 6, 4, 4, 3, 3, 2]


def test_everything_shown_is_formal_arabic(make, env):
    screen = make()
    screen.edits["engineer"].set_value(env["orders"][0])
    settled(screen)
    found = [t for t in texts(screen) if SLANG.search(t)]
    assert not found
    for exc in (psycopg.errors.QueryCanceled("x"), psycopg.OperationalError("x"), ValueError("x"), PermissionDenied()):
        assert error_text(exc) and not SLANG.search(error_text(exc)) and "x" not in error_text(exc)


def test_stock_units_and_quick_periods():
    units = [dict(unit=f"وحدة {i}", qty=Decimal(1000 * i + 1) / 2) for i in range(1, 7)]
    text, tip = detail(dict(key="stock", applies=True, units=units), KpiFilters(START, END))
    assert "31/12/2026" in text and "500.5" in text and "وحدات\u00a0أخرى:\u00a02" in text and tip.count("\n") == 5
    got = periods(dt.date(2026, 1, 15))
    assert got["آخر شهرين"] == (dt.date(2025, 12, 1), dt.date(2026, 1, 31))
    assert got["آخر 3 أشهر"] == (dt.date(2025, 11, 1), dt.date(2026, 1, 31))
    assert got["السنة الماضية"] == (dt.date(2025, 1, 1), dt.date(2025, 12, 31))
