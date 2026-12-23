"""حماية عناصر الـ layout من المسح مرتين (قفلة 0xc0000374 جوه ``gc.collect()``).

PySide6 بيعمل wrapper لكل ``QWidgetItem``/``QSpacerItem`` جوه layout مليان بيتضاف بـ ``addLayout``. الـ item مش
``QObject``: لو الـ GC مسحه قبل الشاشة، الـ layout مابيعرفش وبيمسحه تاني. ``app.ui.common.layout_guard`` بيبطّل
الـ wrappers دي — والاختبارات هنا بتتأكد إن مفيش واحد منهم صالح في أي شاشة."""

from __future__ import annotations

import gc
import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

import app.ui  # noqa: F401 — بيركّب الحماية
from app.database import db as db_module
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService
from app.ui.common import messages
from app.ui.screen_registry import SCREEN_FACTORIES

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def item_wrappers() -> dict[int, QLayoutItem]:
    """الـ wrappers الصالحة لعناصر الـ layout (من غير الـ layouts نفسها — دي QObject وآمنة)."""
    return {id(o): o for o in gc.get_objects()
            if isinstance(o, QLayoutItem) and not isinstance(o, QLayout) and isValid(o)}


def filled() -> QHBoxLayout:
    inner, deep = QHBoxLayout(), QVBoxLayout()
    inner.addWidget(QLabel("أ"))
    inner.addStretch(1)
    deep.addWidget(QLabel("ب"))
    inner.addLayout(deep)
    return inner


ATTACH = {
    "box.addLayout": lambda w: QVBoxLayout(w).addLayout(filled()),
    "box.addLayout+stretch": lambda w: QVBoxLayout(w).addLayout(filled(), 1),
    "box.insertLayout": lambda w: QVBoxLayout(w).insertLayout(0, filled()),
    "grid.addLayout": lambda w: QGridLayout(w).addLayout(filled(), 0, 0),
    "grid.addLayout+span": lambda w: QGridLayout(w).addLayout(filled(), 0, 0, 1, 2),
}


@pytest.mark.parametrize("how", ATTACH)
def test_attaching_filled_layout_leaves_no_item_wrappers(qapp, how):
    before = item_wrappers()
    parent = QWidget()
    ATTACH[how](parent)
    assert not [o for key, o in item_wrappers().items() if key not in before]
    assert {label.text() for label in parent.findChildren(QLabel)} == {"أ", "ب"}      # الشاشة نفسها ما اتغيّرتش
    assert all(label.parentWidget() is parent for label in parent.findChildren(QLabel))
    row = parent.layout().itemAt(0).layout()
    assert row.count() == 3 and row.itemAt(0).widget().text() == "أ"


_FORCED_ORDER = """
import ctypes, gc
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget
import app.ui
app_ = QApplication([])
gc.disable()
api = ctypes.pythonapi
for f in (api.PyObject_GC_UnTrack, api.PyObject_GC_Track):
    f.argtypes, f.restype = [ctypes.py_object], None
for _ in range(20):
    screen = QWidget()
    outer, inner = QVBoxLayout(screen), QHBoxLayout()
    inner.addWidget(QLabel("a")); inner.addStretch(1); inner.addWidget(QLabel("b"))
    outer.addLayout(inner)
    screen.me = screen                       # دايرة زي أي شاشة ← الـ GC هو اللي بيلمّها
    gc.collect()
    objects = [screen, *screen.children()]
    for o in objects:                        # الشاشة في آخر قايمة الـ GC ← العناصر بتتلم قبلها
        api.PyObject_GC_UnTrack(o); api.PyObject_GC_Track(o)
    del o, objects, screen, outer, inner
    gc.collect()
print("ok")
"""


def test_gc_reaching_items_before_the_screen_does_not_crash():
    """نفس القفلة الأصلية بالترتيب اللي بيعملها كل مرة — في عملية لوحدها عشان لو رجعت ماتقفلش الـ worker."""
    done = subprocess.run([sys.executable, "-c", _FORCED_ORDER], cwd=ROOT, capture_output=True, text=True,
                          timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0 and done.stdout.strip() == "ok", done.stderr[-1500:]


def test_every_screen_has_no_item_wrappers(qapp, temp_db, monkeypatch):
    """كل شاشات البرنامج (أي شاشة جديدة في ``SCREEN_FACTORIES`` بتدخل لوحدها)، ومفيش event بيوصل لشاشة بعد مسحها."""
    monkeypatch.setattr(db_module, "_default", temp_db)              # get_db() = القاعدة المؤقتة مش DBITEC
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2026', '2026-01-01', '2026-12-31')")
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    for name in ("show_error", "warn", "info"):
        monkeypatch.setattr(messages, name, lambda *_a: None)
    bad: dict[str, int] = {}
    try:
        for key, factory in SCREEN_FACTORIES.items():
            before = item_wrappers()
            screen = factory()
            found = [o for k, o in item_wrappers().items() if k not in before]
            if found:
                bad[key] = len(found)
            del found
            screen.deleteLater()
            qapp.sendPostedEvents(None, 52)                          # DeferredDelete: زي WA_DeleteOnClose
            qapp.processEvents()                                     # event متأخر على شاشة اتمسحت ← RuntimeError هنا
    finally:
        SESSION.clear()
    assert bad == {}
