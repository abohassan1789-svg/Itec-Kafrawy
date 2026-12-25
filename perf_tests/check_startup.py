"""وقت فتح البرنامج من أول ما البروسيس يبدأ لحد ما الواجهة الرئيسية تظهر، بنفس خطوات ``app/main.py``.

    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_startup.py [جولات=3] [زمن الشبكة بالمللي=0]

من غير وقت كتابة الاسم وكلمة السر، ومن غير النسخة الاحتياطية وقت الفتح (اختيارية). كل جولة بروسيس جديد."""
from __future__ import annotations

import subprocess
import sys
import time

if sys.argv[1:2] != ["--one"]:
    rounds, rtt = int(sys.argv[1]) if len(sys.argv) > 1 else 3, sys.argv[2] if len(sys.argv) > 2 else "0"
    got = []
    for _ in range(rounds):
        out = subprocess.run([sys.executable, __file__, "--one", str(time.time()), rtt], capture_output=True, text=True,
                             timeout=120, encoding="utf-8")
        if out.returncode:
            sys.exit(out.stderr[-1500:])
        got.append(out.stdout.strip().splitlines()[-1])
    print("\n".join(got))
    sys.exit()

began, rtt = float(sys.argv[2]), float(sys.argv[3])
import common  # noqa: E402
import psycopg  # noqa: E402

real, count = psycopg.Cursor.execute, [0]


def counted(self, *args, **kw):                       # noqa: ANN001, ANN002, ANN003, ANN201
    count[0] += 1
    if rtt:
        time.sleep(rtt / 1000)
    return real(self, *args, **kw)


psycopg.Cursor.execute = counted
marks, last = [], [began, 0]


def mark(name: str) -> None:
    now = time.time()
    marks.append(f"{name} {now - last[0]:.2f}ث/{count[0] - last[1]}")
    last[:] = [now, count[0]]


from PySide6.QtWidgets import QApplication  # noqa: E402

qt = QApplication([])
from app.ui.common.theme import apply_app_theme  # noqa: E402

apply_app_theme(qt)
mark("المكتبات")
db = common.open_db()
from app.services.startup_service import prepare_database  # noqa: E402

result = prepare_database(db)
assert result.ok, result.message
mark("القاعدة")
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService  # noqa: E402
from app.ui.screens.login_screen import LoginWindow  # noqa: E402

auth = AuthService(db)
login = LoginWindow(auth)
login.show()
qt.processEvents()
mark("شاشة الدخول")
assert auth.login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
login.close()
mark("الدخول")
from app.ui.main_window import MainWindow, year_closing_alert  # noqa: E402

window = MainWindow(auth, alert_provider=year_closing_alert)
window.showMaximized()
qt.processEvents()
mark("الواجهة")
print(f"المجموع {time.time() - began:.2f}ث · {count[0]} أمر (ث/أوامر) ← " + " · ".join(marks), flush=True)
import os  # noqa: E402

os._exit(0)
