"""قياس شاشات لوحة المؤشرات («المؤشرات الإجمالية»، ومع ``map`` «خريطة البضاعة والنقدية»، ومع ``orders``
«أوامر التوريد والمهندسون») على قاعدة الاختبار (قراية بس): أول كارت وكل الكروت والرسوم، وأطول وقفة، والإلغاء.

    PYTHONUTF8=1 py -3.11 perf_tests/check_kpi_screen.py [map | orders]

«أول فتح» = أول شاشة في البروسيس · «تكرار» = نفس الشاشة بـ F5. مابيطبعش أي أسماء.
"""
import common  # noqa: I001  (لازم الأول: بيحوّل أي اتصال لقاعدة الاختبار)

import sys
from datetime import date
from time import perf_counter

common.banner()
db = common.open_db()
common.need_version(db, 76)               # المهندس رقم على الأمر
common.login_admin(db)

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ui.common import kpi_feed  # noqa: E402
from app.ui.common.theme import apply_app_theme  # noqa: E402
from app.ui.screens.kpi_dashboard_screen import KpiDashboardScreen  # noqa: E402
from app.ui.screens.kpi_map_screen import KpiMapScreen  # noqa: E402
from app.ui.screens.kpi_orders_screen import KpiOrdersScreen  # noqa: E402

qt = QApplication([])
apply_app_theme(qt)
TODAY = date(2026, 12, 23)


def measure(screen, begin):
    """(أول كارت، كل الكروت، الرسوم، أطول وقفة للواجهة) بالثواني من ``begin``.

    بـ event loop حقيقي زي البرنامج: ``QTest.qSleep`` بيمسك الـ GIL وهو نايم فبيبطّأ خيط الحساب 3 أضعاف (قياس غلط)."""
    loop, times, beats = QEventLoop(), [], [perf_counter()]
    pulse = QTimer(interval=5)
    pulse.timeout.connect(lambda: beats.append(perf_counter()))
    screen.feed.result.connect(on_card := lambda _c: times.append(perf_counter() - begin))
    for signal in (screen.feed.done, screen.feed.failed):
        signal.connect(loop.quit)
    pulse.start()
    loop.exec()
    end = perf_counter()
    screen.feed.result.disconnect(on_card)
    assert screen.notice.isHidden(), screen.notice.text()
    return times[0], times[len(screen.cards) - 1], end - begin, max(b - a for a, b in zip(beats, [*beats[1:], end]))


def show(name, got):
    print(f"{name:32} أول كارت {got[0]:.2f} ث · كل الكروت {got[1]:.2f} ث · والرسوم {got[2]:.2f} ث · "
          f"أطول وقفة {got[3] * 1000:.0f} مللي", flush=True)


start = perf_counter()
SCREENS = {"map": KpiMapScreen, "orders": KpiOrdersScreen}
screen = SCREENS.get(sys.argv[-1], KpiDashboardScreen)(today=TODAY)
screen.resize(1366, 700)
screen.show()
qt.processEvents()
print(f"الشاشة ظهرت بعد {(perf_counter() - start) * 1000:.0f} مللي")
show("أول فتح · آخر شهرين", measure(screen, start))


def repeat(name, times=3):
    for i in range(times):
        begin = perf_counter()
        screen.refresh_screen()
        show(f"{name} · تكرار {i + 1}", measure(screen, begin))


repeat("آخر شهرين")
start = perf_counter()
screen.chips["السنة الحالية"].click()
show("السنة الحالية · أول مرة", measure(screen, start))
repeat("السنة الحالية")
if screen.POOL == "orders":                      # الضغط على أول مهندس وأول أمر في الجدول
    for name in ("engineers", "orders"):
        panel, start = screen.panels[name], perf_counter()
        print(f"{name}: {len(panel.rows):,} سطر")
        panel.picked.emit(panel.page_rows[0])
        show(f"السنة + ضغطة {name}", measure(screen, start))
    for name in ("engineer", "project_id"):
        screen.edits[name].set_party(None)
for name, edit in screen.edits.items():
    start = perf_counter()
    rows = screen.service.options(name)
    loaded = perf_counter() - start
    pick = rows[len(rows) // 2]
    start = perf_counter()
    edit.set_value(pick["id"])
    show(f"السنة + {name}", measure(screen, start))
    print(f"    تحميل {len(rows):,} اختيار وقت البحث: {loaded * 1000:.0f} مللي")
    edit.set_party(None)
screen.refresh_screen()
while not any(not c.pending for c in screen.cards.values()):       # القفل بعد أول كارت والباقي شغال
    qt.processEvents()
start = perf_counter()
screen.close()
closed = perf_counter() - start
assert kpi_feed._pool(screen.POOL).waitForDone(10000)
left = db.fetch_value("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid() "
                      "AND state <> 'idle' AND application_name LIKE '%%Accounting'")
print(f"القفل وقت الحساب: الشاشة {closed * 1000:.0f} مللي · الحساب وقف بعد {(perf_counter() - start) * 1000:.0f} مللي · "
      f"استعلامات باقية على السيرفر {left}")
