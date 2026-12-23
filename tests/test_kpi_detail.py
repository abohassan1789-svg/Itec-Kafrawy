"""تفاصيل كارت لوحة المؤشرات: مطابقة الكارت بكل فلتر · الصفحات · الكارت الرمادي · الصلاحيات · القفل · فتح التقرير · المقاسات."""
import datetime as dt
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import psycopg
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
from app.security.session import SESSION
from app.services import kpi_dashboard_service as service_mod
from app.services.customer_statement_service import CustomerStatementService
from app.services.errors import BusinessError, PermissionDenied
from app.services.kpi_dashboard_service import (
    BALANCES, CARDS, TRADE, VOUCHERS, KpiDashboardService, KpiFilters, chart_months,
)
from app.services.project_profitability_service import ProjectProfitabilityService
from app.services.stock_valuation_service import StockValuationService
from app.services.supplier_statement_service import SupplierStatementService
from app.ui.common import kpi_feed, kpi_report
from app.ui.common.base_screen import BaseScreen
from app.ui.common.theme import apply_app_theme
from app.ui.dialogs import kpi_detail_dialog as mod
from app.ui.screen_registry import SCREEN_FACTORIES
from app.ui.screens.kpi_dashboard_screen import KpiDashboardScreen
from tests.test_customer_receipt_allocations import D1, D2, D3, env as trade, qapp, sell
from tests.test_kpi_dashboard import END, START, cards, env
from tests.test_kpi_dashboard_screen import SLANG, VIEW, laid_out, make, settled, shown_number, texts, wait

ENGINEER = "أحمد اختبار"


def filter_sets(env):
    order, other, plain = env["orders"]
    return [{}, dict(start=D2, end=D2), dict(start=D3), dict(end=D1), dict(customer_id=env["cust"]),
            dict(supplier_id=env["sup"]), dict(project_id=order), dict(engineer=ENGINEER), dict(engineer=""),
            dict(customer_id=env["cust"], project_id=order), dict(supplier_id=env["sup"], engineer=ENGINEER),
            dict(customer_id=env["cust2"], engineer=ENGINEER, project_id=other),
            dict(engineer=ENGINEER, project_id=plain)]             # أمر مش بتاع المهندس ← صفر ومن غير سطور


def make_filters(values):
    values = dict(values)
    return KpiFilters(values.pop("start", START), values.pop("end", END), **values)


def every_page(service, detail):
    rows = list(detail["first"])
    for page in range(2, -(-detail["count"] // service_mod.PAGE_SIZE) + 1):
        rows += service.detail_page(detail, page)
    return rows


def test_every_card_equals_its_details_with_every_filter(env, monkeypatch):
    monkeypatch.setattr(service_mod, "PAGE_SIZE", 2)
    service = KpiDashboardService(env["db"])
    checked = 0
    for values in filter_sets(env):
        for key, card in cards(env["db"], **values).items():
            f = make_filters(values)
            if not card["applies"]:
                with pytest.raises(BusinessError):
                    service.detail(key, f)
                continue
            detail, where = service.detail(key, f), (key, values)
            rows = every_page(service, detail)
            assert detail["value"] == card["value"] and len(rows) == detail["count"], where
            if key != "stock" and card["count"] is not None:
                assert detail["count"] == card["count"], where
            for name, total in detail["totals"].items():
                if name != "margin" and total is not None:
                    assert sum((r[name] for r in rows), Decimal(0)) == total, (*where, name)
            main = "balance" if key in BALANCES else {"profits": "profit", "stock": "value"}.get(key, "total")
            assert detail["totals"][main] == card["value"], where
            if key in TRADE or key in VOUCHERS:
                assert len({r["doc"] for r in rows}) == len(rows), where
                assert [r["date"] for r in rows] == sorted((r["date"] for r in rows), reverse=True), where
                assert card["net"] is None or detail["totals"]["net"] == card["net"], where
            checked += detail["count"] > 0
    assert checked > 60


def test_rows_equal_the_reports_themselves(env):
    db, f = env["db"], KpiFilters(D2, END)
    service = KpiDashboardService(db)
    for key, statement, table, party in (("customers", CustomerStatementService(db), "customers", env["cust"]),
                                         ("suppliers", SupplierStatementService(db), "suppliers", env["sup"])):
        code = db.fetch_value(f"SELECT code FROM party.{table} WHERE id = %s", [party])
        row = next(r for r in service.detail(key, f)["rows"] if r["party"].startswith(f"{code} — "))
        report = statement._statement(party, D2, END)
        assert (row["opening"], row["debit"], row["credit"], row["balance"]) == (
            report["prev"], report["debit"], report["credit"], report["end"])
        assert row["debit"] or row["credit"]
    f = KpiFilters(START, END)
    report = ProjectProfitabilityService(db).report(START, END)
    rows = service.detail("profits", f)["rows"]
    assert [(r["order"], r["profit"], r["margin"]) for r in rows] == [
        (r["item"], r["profit"], r["margin"]) for r in report["rows"]]
    assert {r["order"][:8]: r["engineer"] for r in rows} == {
        "Itec-950": "أحمد اختبار", "Itec-951": "احمد اختبار", "Itec-952": None}
    stock = StockValuationService(db).report(END)["rows"]
    assert [(r["item"], r["kind"], r["qty"], r["value"]) for r in service.detail("stock", f)["rows"]] == [
        (r["item"], r["kind"], r["qty"], r["value"]) for r in stock]


def test_new_document_does_not_move_the_open_pages(env, monkeypatch):
    monkeypatch.setattr(service_mod, "PAGE_SIZE", 2)
    service, f = KpiDashboardService(env["db"]), KpiFilters(START, END)
    before = every_page(service, detail := service.detail("sales", f))
    sell(env, [(env["item"], "2", "90")], d=D3, due=D3)                     # الأحدث ← كان هيزحزح كل الصفحات
    assert detail["first"] + service.detail_page(detail, 2) == before
    assert service.detail("sales", f)["count"] == len(before) + 1
    real = KpiDashboardRepository.trade_rows
    for broken in (lambda rows: rows[1:], lambda rows: [r | {"status": "draft"} for r in rows]):
        monkeypatch.setattr(KpiDashboardRepository, "trade_rows", lambda *a, fix=broken: fix(real(*a)))
        with pytest.raises(BusinessError, match="من جهاز آخر"):              # مستند اتمسح أو رجع مسودة
            service.detail_page(detail, 2)


def test_permissions_are_checked_again_for_every_page(env):
    service, f = KpiDashboardService(env["db"]), KpiFilters(START, END)
    details = [service.detail(key, f) for key in ("sales", "customers")]
    SESSION.start({"id": 1}, {VIEW, "rep.purchases_report.view", "rep.stock_valuation.view"})
    for detail in details:
        with pytest.raises(PermissionDenied):
            service.detail_page(detail, 1)
    with pytest.raises(PermissionDenied):
        service.detail("stock", f)                                           # من غير «إظهار التكلفة والربح»
    SESSION.start({"id": 1}, {"rep.sales_report.view"})                      # من غير صلاحية اللوحة نفسها
    with pytest.raises(PermissionDenied):
        service.detail("sales", f)


# ---- النافذة ----------------------------------------------------------------------
@pytest.fixture
def screen(make):
    screen = make()
    screen._set_period(START, END)
    settled(screen)
    yield screen
    for pool in ("details", "charts"):
        kpi_feed._pool(pool).waitForDone(5000)


def ready(dialog):
    wait(lambda: not dialog.feed.running)


def number(dialog):
    text = "".join(ch for ch in dialog.number.text() if ch in "0123456789.-")
    return Decimal(text) if text else None


def test_click_or_enter_opens_the_same_number(screen, monkeypatch):
    monkeypatch.setattr(service_mod, "PAGE_SIZE", 2)
    monkeypatch.setattr(mod, "PAGE_SIZE", 2)
    for key, card in screen.cards.items():
        if key in ("sales", "stock"):
            QTest.mouseClick(card, Qt.LeftButton)
        else:
            QTest.keyClick(card, Qt.Key_Return if key != "profits" else Qt.Key_Space)
        dialog = screen.dialog
        assert dialog.key == key and dialog.isVisible()
        ready(dialog)
        assert number(dialog) == shown_number(card) == dialog.data["value"], key
        assert not dialog.table.isHidden() and dialog.notice.isHidden() and not dialog.report_button.isHidden()
        table, count, seen = dialog.table, dialog.data["count"], 0
        assert not dialog.previous.isEnabled()
        while True:
            seen += table.body.rowCount()
            foot = [table.foot.item(0, c).text() for c in range(table.foot.columnCount())]
            assert foot[0] == "الإجمالي" and any(str(shown_number(card)) in t.replace(",", "") for t in foot)
            if not dialog.next.isEnabled():
                break
            dialog.next.click()
            ready(dialog)
        assert seen == count and f"صفحة {dialog.page} من {dialog.page}" == dialog.page_label.text()
        found = [t for t in texts(dialog) if SLANG.search(t)]
        assert not found
        QTest.keyClick(dialog, Qt.Key_Escape)
        assert screen.dialog is None and not dialog.isVisible()


def test_grey_card_gives_the_reason_and_drops_only_its_filter(screen, env):
    screen.edits["supplier_id"].set_value(env["sup"])
    screen.edits["project_id"].set_value(env["orders"][0])
    settled(screen)
    QTest.mouseClick(screen.cards["sales"], Qt.LeftButton)
    dialog = screen.dialog
    assert not dialog.feed.running and dialog.table.isHidden() and dialog.report_button.isHidden()
    assert "«المورد»" in dialog.notice.text() and "مستندات البيع" in dialog.notice.text()
    assert dialog.drop_button.text() == "إزالة فلتر «المورد» وعرض الرقم"
    dialog.drop_button.click()
    ready(dialog)
    settled(screen)
    expected = cards(env["db"], project_id=env["orders"][0])["sales"]["value"]
    assert number(dialog) == expected == shown_number(screen.cards["sales"])
    assert screen.filters.supplier_id is None and screen.filters.project_id == env["orders"][0]
    assert dialog.drop_line.isHidden() and dialog.notice.isHidden()


def test_why_blocked_covers_every_card_and_filter():
    for key, card in CARDS.items():
        assert set(service_mod.WHY_BLOCKED[key]) == set(service_mod.FILTERS) - card.filters, key


def test_details_do_not_wait_for_the_cards(make, env, monkeypatch):
    """آخر كارت واقف في الحساب ← تفاصيل كارت تاني بتظهر، وتفاصيل كارت لسه ماظهرش كمان."""
    screen = make()
    release, real = Event(), KpiDashboardService.overview
    expected = cards(env["db"], start=dt.date(2026, 11, 1))

    def slow(self, f):
        for card in real(self, f):
            release.wait(15) if card["key"] == "receipts" else None
            yield card

    monkeypatch.setattr(KpiDashboardService, "overview", slow)
    screen.refresh_screen()
    wait(lambda: not screen.cards["sales"].pending)
    try:
        for key in ("sales", "customers"):
            assert screen.cards["customers"].pending
            screen.open_detail(key)
            ready(screen.dialog)
            assert screen.dialog.data["value"] == expected[key]["value"]
            screen.dialog.close()
    finally:
        release.set()
    settled(screen)


def test_closing_stops_the_query_on_the_server(screen, env, monkeypatch):
    db = env["db"]
    monkeypatch.setattr(KpiDashboardRepository, "voucher_ids", lambda self, tx, *a: tx.execute("SELECT pg_sleep(25)"))
    sleeping = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND query LIKE 'SELECT pg_sleep%%'"
    for close in (lambda: QTest.keyClick(screen.dialog, Qt.Key_Escape), lambda: screen.dialog.close_button.click(),
                  screen.close):
        screen.open_detail("receipts")
        wait(lambda: db.fetch_value(sleeping) == 1)
        assert "جارٍ تحميل" in screen.dialog.empty.text() and not screen.dialog.report_button.isVisible()
        close()
        assert screen.dialog is None
        wait(lambda: db.fetch_value(sleeping) == 0, 8)


def test_errors_and_changed_numbers_are_said_in_the_window(screen, env, monkeypatch):
    real = KpiDashboardRepository.trade
    monkeypatch.setattr(KpiDashboardRepository, "trade", lambda *a, **k: (_ for _ in ()).throw(
        psycopg.OperationalError("connection is lost")))
    screen.open_detail("sales")
    dialog = screen.dialog
    ready(dialog)
    assert "تعذّر الاتصال" in dialog.notice.text() and dialog.table.isHidden() and number(dialog) is None
    monkeypatch.setattr(KpiDashboardRepository, "trade", real)
    old = shown_number(screen.cards["sales"])
    sell(env, [(env["item"], "2", "90")], d=D3, due=D3)                     # جهاز تاني رحّل فاتورة
    QTest.keyClick(dialog, Qt.Key_F5)
    ready(dialog)
    assert number(dialog) > old and f"{old:,.2f}" in dialog.notice.text() and not SLANG.search(dialog.notice.text())


def test_empty_details(screen, env):
    screen.edits["engineer"].set_value(env["orders"][0])
    screen.edits["project_id"].set_value(env["orders"][2])
    settled(screen)
    screen.open_detail("sales")
    ready(screen.dialog)
    assert "لا توجد بيانات" in screen.dialog.empty.text() and number(screen.dialog) == 0
    assert screen.dialog.table.isHidden() and screen.dialog.report_button.isHidden()


# ---- فتح التقرير الكامل --------------------------------------------------------------
TOTALS = {"sales": lambda r: r["sale"]["total"], "sales_returns": lambda r: -r["return"]["total"],
          "purchases": lambda r: r["purchase"]["total"], "purchase_returns": lambda r: -r["return"]["total"],
          "receipts": lambda r: r["amount"], "payments": lambda r: r["amount"], "expenses": lambda r: r["amount"],
          "customers": lambda r: r["end"], "suppliers": lambda r: r["end"], "profits": lambda r: r["profit"],
          "stock": lambda r: r["value"]}


@pytest.fixture
def reports(env, qapp, monkeypatch):
    """شاشات التقارير الحقيقية: كل تقرير بيفضل مفتوح زي الواجهة الرئيسية."""
    from app.database import db as db_module
    monkeypatch.setattr(db_module, "_default", env["db"])
    windows = {}

    def opener(key):
        if key not in windows:
            windows[key] = SCREEN_FACTORIES[key]()
        return windows[key]

    yield SimpleNamespace(open=opener, windows=windows)
    for window in windows.values():
        window.close()
        window.deleteLater()


def test_every_report_opens_with_the_same_number(env, reports):
    db = env["db"]
    opened = 0
    for values in filter_sets(env):
        got = cards(db, **values)
        f = make_filters(values)
        for key, total in TOTALS.items():
            if not got[key]["applies"] or KpiDashboardService.report_gaps(key, f):
                continue
            if not KpiDashboardService(db).detail(key, f)["count"]:          # من غير سطور الزرار مابيظهرش
                continue
            window = kpi_report.open_report(key, f, reports.open)
            assert total(window.result) == got[key]["value"], (key, values)
            opened += 1
    assert opened > 50 and BaseScreen.SKIP_FIRST_LOAD is False


def test_old_filters_in_an_open_report_are_cleared(env, reports):
    f = KpiFilters(START, END)
    sales = kpi_report.open_report("sales", f, reports.open)
    sales.item_edit.set_value(env["item"])
    sales.customer_edit.set_value(env["cust2"])
    sales.project_edit.set_value(env["orders"][1])
    sales.pay_combo.setCurrentIndex(1)
    sales.stock_combo.setCurrentIndex(1)
    for check in (sales.noe_check, sales.fake_check, sales.drafts_check):
        check.setChecked(True)
    sales.find_edit.setText("كلام قديم")
    sales.run()
    assert not sales.result["sale"]["total"]
    assert kpi_report.open_report("sales_returns", f, reports.open) is sales
    assert -sales.result["return"]["total"] == cards(env["db"])["sales_returns"]["value"]
    statement = kpi_report.open_report("customers", KpiFilters(START, END, customer_id=env["cust"]), reports.open)
    statement.drafts_check.setChecked(True)
    statement.type_combo.addItem("نوع", "manual")
    statement.type_combo.setCurrentIndex(statement.type_combo.count() - 1)
    kpi_report.open_report("customers", f, reports.open)
    assert statement.filters() == dict(customer_id=None, currency=None, project_id=None, date_from=START, date_to=END,
                                       include_drafts=False, source_type=None, search="")
    # أمر توريد اتضاف بعد ما التقرير اتفتح ← قوايمه بتتحدّث لوحدها
    new = env["db"].fetch_value(
        "INSERT INTO acc.projects (code, name, cost_center_id, currency_code, customer_id) SELECT 'Itec-977', 'أمر جديد', "
        "cost_center_id, 'EGP', customer_id FROM acc.projects WHERE id = %s RETURNING id", [env["orders"][0]])
    assert kpi_report.open_report("sales", KpiFilters(START, END, project_id=new), reports.open).filters()["project_id"] == new
    with pytest.raises(BusinessError):                                       # اختيار مش موجود ← خطأ مش تقرير بالكل
        kpi_report.open_report("sales", KpiFilters(START, END, project_id=999999), reports.open)


def test_report_button_shows_only_when_the_report_can_match(screen, env, reports, monkeypatch):
    monkeypatch.setattr(mod.opening, "_main_window_opener", reports.open)
    screen.edits["engineer"].set_value(env["orders"][0])
    settled(screen)
    for key in ("sales", "profits"):
        screen.open_detail(key)
        ready(screen.dialog)
        shown = key == "profits"                                             # المهندس في تقرير الربحية بس
        assert screen.dialog.report_button.isHidden() != shown and screen.dialog.no_report.isHidden() == shown
        if shown:
            screen.dialog.report_button.click()
            window = reports.windows["project_profitability"]
            assert window.result["profit"] == shown_number(screen.cards[key]) and screen.dialog.notice.isHidden()
        else:
            assert "«تقرير المبيعات»" in screen.dialog.no_report.text() and "«مهندس المبيعات»" in screen.dialog.no_report.text()
        screen.dialog.close()
    screen.edits["engineer"].set_value(None)
    screen.edits["project_id"].set_value(env["orders"][0])
    settled(screen)
    screen.open_detail("profits")
    ready(screen.dialog)
    assert screen.dialog.report_button.isHidden() and "«أمر التوريد»" in screen.dialog.no_report.text()
    screen.dialog.close()
    screen.open_detail("sales")
    ready(screen.dialog)
    SESSION.start({"id": 1}, {VIEW})                                         # الصلاحية اتشالت والنافذة مفتوحة
    screen.dialog.report_button.click()
    assert "صلاحية" in screen.dialog.notice.text() and "sales_report" not in reports.windows


# ---- المقاسات ------------------------------------------------------------------------
def fake_detail(key, rows=40):
    """أطول كلام ممكن في كل عمود (بيانات وهمية)."""
    words = dict(party="C-0012 — شركة الاختبار الوهمية للتوريدات العمومية والمقاولات الكهربائية", doc="INV-2026-0012345",
                 date=END, order="Itec-9001 — أمر توريد وهمي لتجهيز محطة كهرباء اختبارية", unit="قطعة", kind="فاتورة",
                 place="حساب جارٍ اختبار — بنك وهمي طويل الاسم", engineer="مهندس اختبار باسم طويل جدًا للتجربة",
                 item="ITM-0001 — صنف اختبار بوصف طويل يكفي لكسر السطر مرتين", warehouse="مخزن اختبار الفرعي")
    row = {k: words.get(k, Decimal("-0.125") if k == "margin" else Decimal("-126193917713.69")) for k, _t in mod.COLUMNS[key]}
    totals = {k: v for k, v in row.items() if k not in words}
    value = Decimal("-9876126193917713.69")
    return dict(key=key, value=value, count=123456, totals=totals, first=[row] * rows, rows=[row], ids=None, months=None)


def check_sizes():
    """عملية لوحدها بخطوط ويندوز الحقيقية (زي اختبار الشاشة)."""
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    apply_app_theme(app)
    SESSION.start({"id": 1, "is_admin": True}, set())
    screen = KpiDashboardScreen(KpiDashboardService(SimpleNamespace(settings=None)), today=dt.date(2026, 12, 23))
    screen.feed.start = lambda job: None
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.show()
    names = {name: fake_detail("sales")["first"][0]["party"] for name in service_mod.FILTERS}
    for size in ((1920, 1010), (1366, 700), (1280, 650), (1024, 700), (640, 480)):
        screen.resize(*size)
        laid_out(screen)
        for key, card in screen.cards.items():
            for f in (KpiFilters(START, END), KpiFilters(START, END, 1, 1, "مهندس", 1)):
                dialog = mod.KpiDetailDialog(screen.service, card, f, names, screen)
                dialog.feed.stop()
                dialog.months.start = lambda job, d=dialog, key=key: d.chart.show_result(dict(
                    key=key, months=chart_months(END), blocked={}, series=[dict(
                        key=key, title=d.title, values=[Decimal("-9876126193917713.69") / (n + 1) for n in range(12)])]),
                    d.filters)
                dialog.setAttribute(Qt.WA_DontShowOnScreen)
                dialog.show()
                if not dialog.blocked:
                    dialog._show(fake_detail(key))
                for _view in range(1 + (not dialog.blocked and dialog.chart_button.isVisibleTo(dialog))):
                    check_dialog(dialog, size, key)
                    dialog.chart_button.click()
                dialog.close()
                dialog.deleteLater()
    screen.close()


def check_dialog(dialog, size, key):
    laid_out(dialog)
    assert dialog.width() <= size[0] and dialog.height() <= size[1], (size, key)
    for widget in dialog.findChildren(QLabel) + dialog.findChildren(QPushButton):
        if not widget.isVisible() or not widget.text():
            continue
        note = (size, key, widget.text())
        assert widget.width() >= widget.minimumSizeHint().width(), note
        if isinstance(widget, QLabel) and widget.wordWrap():
            assert widget.height() >= widget.heightForWidth(widget.width()), note
        left = widget.mapTo(dialog, widget.rect().topLeft()).x()
        assert left >= 0 and left + widget.width() <= dialog.width(), note
    if dialog.table.isVisible():
        body, foot = dialog.table.body, dialog.table.foot
        assert body.height() >= 90, (size, key, body.height())
        for c, (column, _title) in enumerate(dialog.table.columns):
            assert body.columnWidth(c) == foot.columnWidth(c), (size, key, column)
            assert body.columnViewportPosition(c) == foot.columnViewportPosition(c), (size, key, column)
            assert body.columnWidth(c) >= body.horizontalHeader().sectionSizeHint(c), (size, key, column)
            if column not in mod.WRAPS:                          # المبالغ والتواريخ عمرها ما بتتقص
                for table in (body, foot):
                    item = table.item(0, c)
                    need = table.fontMetrics().horizontalAdvance(item.text()) + 8
                    assert table.columnWidth(c) >= need, (size, key, column)
    if dialog.chart.isVisible() and not dialog.chart.content.isHidden():
        assert dialog.chart.chart.height() == mod.CHART_HEIGHT and dialog.chart.geometry().bottom() < dialog.height(), size


@pytest.mark.skipif(sys.platform != "win32", reason="خطوط ويندوز")
def test_window_fits_every_size():
    code = "from tests.test_kpi_detail import check_sizes; check_sizes(); print('ok')"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=90,
                         cwd=Path(__file__).resolve().parents[1],
                         env={**os.environ, "QT_QPA_PLATFORM": "windows", "PYTHONUTF8": "1"})
    assert run.returncode == 0 and "ok" in run.stdout, run.stderr[-3000:]
