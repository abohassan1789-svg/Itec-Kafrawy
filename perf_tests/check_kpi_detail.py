"""قياس تفاصيل كروت «المؤشرات الإجمالية» على قاعدة الاختبار (قراية بس)، بنافذة التفاصيل نفسها.

    PYTHONUTF8=1 py -3.11 perf_tests/check_kpi_detail.py            # التفاصيل: شهرين وسنة
    PYTHONUTF8=1 py -3.11 perf_tests/check_kpi_detail.py reports    # «فتح التقرير الكامل» بنفس الرقم

لكل كارت: الفتح أول مرة، وتكراره (F5)، والصفحة التانية والأخيرة، والمطابقة لرقم الكارت. مابيطبعش أي أسماء.
"""
import common  # noqa: I001  (لازم الأول: بيحوّل أي اتصال لقاعدة الاختبار)

import sys
from datetime import date
from time import perf_counter

common.banner()
db = common.open_db()
common.need_version(db, 76)               # المهندس رقم على الأمر
common.login_admin(db)

from PySide6.QtCore import QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.services.kpi_dashboard_service import CARDS  # noqa: E402
from app.ui.common.theme import apply_app_theme  # noqa: E402
from app.ui.screens.kpi_dashboard_screen import KpiDashboardScreen  # noqa: E402

qt = QApplication([])
apply_app_theme(qt)
screen = KpiDashboardScreen(today=date(2026, 12, 23))
screen.resize(1366, 700)
screen.show()


def until(feed):
    """بـ event loop حقيقي زي البرنامج (``QTest.qSleep`` بيمسك الـ GIL ← قياس غلط)."""
    loop = QEventLoop()
    for signal in (feed.done, feed.failed):
        signal.connect(loop.quit)
    loop.exec()


def seconds(feed, act):
    start = perf_counter()
    act()
    if feed().running:
        until(feed())
    qt.processEvents()
    return perf_counter() - start


def details():
    for key in CARDS:
        card = screen.cards[key]
        opened = seconds(lambda: screen.dialog.feed, lambda: card.clicked.emit(key))
        dialog = screen.dialog
        assert dialog.data is not None and dialog.notice.isHidden(), dialog.notice.text()
        assert dialog.data["value"] == card.value, key
        chart = seconds(lambda: dialog.months, lambda: None)                 # من بعد ظهور السطور
        again = seconds(lambda: dialog.feed, dialog.refresh)
        chart_again = seconds(lambda: dialog.months, lambda: None)
        second = seconds(lambda: dialog.feed, lambda: dialog.go(2))
        last = seconds(lambda: dialog.feed, lambda: dialog.go(dialog.pages))
        print(f"{key:17} {dialog.data['count']:>8,} سطر · الفتح {opened:.2f} ث + الرسم {chart:.2f} · تكرار {again:.2f} + {chart_again:.2f} · "
              f"الصفحة 2 {second * 1000:4.0f} مللي · الأخيرة {last * 1000:4.0f} · الرقم مطابق", flush=True)
        dialog.close()


def reports():
    totals = {"sales": lambda r: r["sale"]["total"], "sales_returns": lambda r: -r["return"]["total"],
              "purchases": lambda r: r["purchase"]["total"], "purchase_returns": lambda r: -r["return"]["total"],
              "receipts": lambda r: r["amount"], "payments": lambda r: r["amount"], "expenses": lambda r: r["amount"],
              "customers": lambda r: r["end"], "suppliers": lambda r: r["end"], "profits": lambda r: r["profit"],
              "stock": lambda r: r["value"]}
    from app.ui.common import kpi_report
    from app.ui.screens.account_statement_screen import _main_window_opener
    for key, total in totals.items():
        times, windows = [], []

        def opener(target):
            windows.append(windows[0] if windows else _main_window_opener(target))
            return windows[0]

        for _ in range(2):                                   # شاشة جديدة، وبعدها شاشة مفتوحة
            start = perf_counter()
            window = kpi_report.open_report(key, screen.filters, opener)
            qt.processEvents()
            times.append(perf_counter() - start)
            assert total(window.result) == screen.cards[key].value, key
        print(f"{key:17} التقرير: أول فتح {times[0]:.2f} ث · وهو مفتوح {times[1]:.2f} · الرقم مطابق", flush=True)
        window.close()
        qt.processEvents()


until(screen.feed)
for name in ("آخر شهرين", "السنة الحالية"):
    if not screen.chips[name].isChecked():
        screen.chips[name].click()
        until(screen.feed)
    print(name)
    reports() if "reports" in sys.argv else details()
screen.close()
