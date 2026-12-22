"""أول فتح لشاشة بعد تشغيل البرنامج، من غير تجهيز مكتبة الطباعة وبيه، على erp_perf_test (قراءة بس).

    py -3.11 perf_tests/check_first_open.py [sales_invoices,sales_returns,customer_statement] [جولات = 3]

كل قياس في بروسيس جديد، بالتبادل. ``block`` = أطول وقت الواجهة واقفة فيه وقت التجهيز.
"""

from __future__ import annotations

import subprocess
import sys
import time

if sys.argv[1:2] != ["--one"]:
    keys = (sys.argv[1] if len(sys.argv) > 1 else "sales_invoices,sales_returns,customer_statement").split(",")
    rows: dict[tuple[str, str], list[list[float]]] = {}
    for _ in range(int(sys.argv[2]) if len(sys.argv) > 2 else 3):
        for key in keys:
            for mode in ("off", "on"):
                out = subprocess.run([sys.executable, __file__, "--one", key, mode], capture_output=True, text=True,
                                     timeout=30)
                if out.returncode:
                    sys.exit(out.stderr)
                rows.setdefault((key, mode), []).append([float(v) for v in out.stdout.split()])
    for (key, mode), got in rows.items():
        first, again, block = ([round(r[i]) for r in got] for i in range(3))
        print(f"{key:20} preload {mode:3} · first {first} · again {again} · block {block} ms")
    sys.exit()

import common  # noqa: E402

db = common.open_db()
common.login_admin(db)

from PySide6.QtCore import QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

qt = QApplication([])
from app.ui.common.theme import apply_app_theme  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.screen_registry import SCREEN_FACTORIES  # noqa: E402

apply_app_theme(qt)
window = MainWindow()
window.showMaximized()
qt.processEvents()
block = [0.0]
if sys.argv[3] == "on":
    from app.ui.common import print_preload

    def timed(step):
        def run():
            start = time.perf_counter()
            step()
            block.append((time.perf_counter() - start) * 1000)
        return run

    loop = QEventLoop()
    print_preload.start(window, [timed(s) for s in print_preload.STEPS], done=loop.quit)       # (qt.quit بيقفل الواجهة فبتسأل)
    loop.exec()
times = []
for _ in range(2):
    begin = time.perf_counter()
    screen = SCREEN_FACTORIES[sys.argv[2]]()
    screen.show()
    qt.processEvents()
    times.append((time.perf_counter() - begin) * 1000)
print(*times, max(block), flush=True)
screen.close()
db.close()
