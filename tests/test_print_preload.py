"""مكتبة الطباعة بتتقري من الجهاز بعد ما الواجهة تظهر (2026-12-22) — مش قبلها، ولا مع أول شاشة."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEventLoop, QObject, QTimer
from PySide6.QtWidgets import QApplication

FRESH = """
import sys
from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication
qt = QApplication([])
import app.ui.main_window
from app.ui.common import print_preload
HEAVY = ("reportlab", "arabic_reshaper", "bidi", "PIL", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtPrintSupport")
loaded = lambda: {m for m in HEAVY if m in sys.modules}
assert not loaded(), loaded()                       # الواجهة من غيرها
owner = QObject()
print_preload.start(owner, done=qt.quit)
assert not loaded(), loaded()                       # البداية مابتوقّفش الواجهة
QTimer.singleShot(20000, lambda: qt.exit(9))
assert qt.exec() == 0
before = loaded()
assert before == set(HEAVY), before
known = {m.split(".")[0] for m in sys.modules}
import app.ui.screens.sales_invoices_screen, app.ui.screens.customer_statement_screen
new = {m.split(".")[0] for m in sys.modules} - known
assert not new, new                                  # أول شاشة مابتقراش مكتبات تانية
print("ok")
"""


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def spin(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_loads_after_the_window_not_before():
    """بروسيس جديد: المكتبات متحمّلة أصلاً في بروسيس الاختبارات."""
    root = Path(__file__).resolve().parents[1]
    run = subprocess.run([sys.executable, "-c", FRESH], cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=45, env=os.environ | {"PYTHONUTF8": "1"})
    assert run.returncode == 0 and run.stdout.strip() == "ok", run.stderr


def test_failed_step_is_logged_and_the_rest_continue(qapp, caplog):
    from app.ui.common import print_preload

    ran = []

    def broken():
        raise ImportError("مكتبة ناقصة")

    owner = QObject()
    print_preload.start(owner, (lambda: ran.append(1), broken, lambda: ran.append(3)), delay=0, gap=0,
                        done=lambda: ran.append("done"))
    assert ran == []
    spin(60)
    assert ran == [1, 3, "done"] and "مكتبة ناقصة" in caplog.text


def test_closing_the_window_stops_it(qapp):
    from app.ui.common import print_preload

    ran, owner = [], QObject()

    def first():
        ran.append(1)
        owner.deleteLater()

    print_preload.start(owner, (first, lambda: ran.append(2)), delay=0, gap=20)
    spin(80)
    assert ran == [1]
