"""صورة كل شاشة وأماكن خاناتها وأزرارها لدليل الاستخدام.

التشغيل (من جذر المشروع):  py -3.11 docs/guide/capture.py [مفتاح_شاشة ...]
بيطلّع لكل شاشة: shots/<key>.png و shots/<key>.json (العناصر: المفتاح · النوع · النص · الاسم جنبها · المكان).
المفتاح = اسم الـ attribute في كلاس الشاشة (زي save_button) عشان الشرح يتربط بيه ثابت حتى لو الصورة اتغيّرت.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "windows"   # offscreen مالوش خطوط عربي
os.environ.setdefault("PYTHONUTF8", "1")

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)]

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDialog, QFrame,
    QGroupBox, QLabel, QLineEdit, QPlainTextEdit, QRadioButton, QTabBar, QTabWidget, QTextEdit, QWidget,
)

from guide_env import guide_db  # noqa: E402
from prepare import PREPARE  # noqa: E402

OUT = Path(__file__).resolve().parent / "shots"
SIZE = (1366, 768)


def screens():
    """(المفتاح، العنوان، القسم، الجروب، factory) بنفس ترتيب القائمة، وقبلهم الدخول والواجهة الرئيسية."""
    from app.services.permission_registry import SECTIONS
    from app.ui.screen_registry import SCREEN_FACTORIES

    yield "login", "تسجيل الدخول", "البداية", None, _login
    yield "main_window", "الواجهة الرئيسية", "البداية", None, _main_window
    for section in SECTIONS:
        for group in section.groups:
            for target in group.targets:
                factory = SCREEN_FACTORIES.get(target.code)
                if factory:
                    yield target.code, target.name_ar, section.title, group.title, factory


def _login():
    from app.ui.screens.login_screen import LoginWindow
    return LoginWindow()


def _main_window():
    from app.ui.main_window import MainWindow
    return MainWindow(photo_provider=lambda: None)


KINDS = (
    (QTabBar, "tabs"), (QComboBox, "combo"), (QAbstractSpinBox, "spin"), (QLineEdit, "input"),
    (QTextEdit, "text"), (QPlainTextEdit, "text"), (QCheckBox, "check"), (QRadioButton, "radio"),
    (QAbstractButton, "button"), (QAbstractItemView, "table"),
)


def _kind(w):
    for cls, name in KINDS:
        if isinstance(w, cls):
            return name
    return None


def _inside_composite(w):
    """الـ QLineEdit جوه combo أو تاريخ، أو أزرار الهيدر جوه الجدول — جزء من عنصر أكبر."""
    p = w.parentWidget()
    while p is not None:
        if isinstance(p, (QComboBox, QAbstractSpinBox, QAbstractItemView, QTabBar)):
            return True
        p = p.parentWidget()
    return False


def _names(root):
    """اسم الـ attribute لكل widget في الشاشة (وفي الـ objects اللي جواها زي delegates مش مهم)."""
    names = {}
    stack = [(root, "")]
    seen = set()
    while stack:
        obj, prefix = stack.pop()
        if id(obj) in seen:
            continue
        seen.add(id(obj))
        for attr, value in list(vars(obj).items()):
            if isinstance(value, QWidget) and id(value) not in names:
                names[id(value)] = prefix + attr
            elif isinstance(value, dict):
                for k, v in value.items():
                    if isinstance(v, QWidget) and id(v) not in names:
                        names[id(v)] = f"{prefix}{attr}[{k}]"
            elif isinstance(value, (list, tuple)):
                for i, v in enumerate(value):
                    if isinstance(v, QWidget) and id(v) not in names:
                        names[id(v)] = f"{prefix}{attr}[{i}]"
    return names


def _rect(w, root, ratio):
    top_left = w.mapTo(root, QPoint(0, 0))
    r = QRect(top_left, w.size())
    return [round(r.x() * ratio), round(r.y() * ratio), round(r.width() * ratio), round(r.height() * ratio)]


def _visible(w, root):
    if not w.isVisibleTo(root) or w.width() < 4 or w.height() < 4:
        return False
    top_left = w.mapTo(root, QPoint(0, 0))
    return QRect(top_left, w.size()).intersects(root.rect())


def _label_near(w, root, labels):
    """أقرب QLabel على يمين الخانة في نفس السطر (البرنامج عربي)، أو فوقها."""
    pos = w.mapTo(root, QPoint(0, 0))
    box = QRect(pos, w.size())
    best, score = None, 1e9
    for lab, lrect in labels:
        if lrect.center().y() < box.top() - 30 or lrect.center().y() > box.bottom() + 4:
            continue
        same_row = box.top() - 4 <= lrect.center().y() <= box.bottom() + 4
        if same_row and lrect.left() >= box.right() - 4:
            d = lrect.left() - box.right()
        elif not same_row and lrect.bottom() <= box.top() + 2 and abs(lrect.right() - box.right()) < 60:
            d = 200 + box.top() - lrect.bottom()
        else:
            continue
        if d < score and d < 260:
            best, score = lab.text(), d
    return best


def elements(root, ratio):
    names = _names(root)
    labels = [(lab, QRect(lab.mapTo(root, QPoint(0, 0)), lab.size())) for lab in root.findChildren(QLabel)
              if _visible(lab, root) and lab.text().strip() and not lab.pixmap()]
    out, used = [], set()
    for w in root.findChildren(QWidget):
        kind = _kind(w)
        if kind is None or not _visible(w, root) or _inside_composite(w):
            continue
        key = names.get(id(w)) or w.objectName() or None
        text = ""
        if kind in ("button", "check", "radio"):
            text = w.text()
        elif kind == "combo":
            text = w.currentText()
        elif kind in ("input", "spin"):
            text = w.text() if hasattr(w, "text") else ""
        elif kind == "tabs":
            for i in range(w.count()):
                r = w.tabRect(i)
                tl = w.mapTo(root, r.topLeft())
                out.append(dict(key=f"{key or 'tabs'}[{i}]", kind="tab", text=w.tabText(i), label=None,
                                rect=[round(v * ratio) for v in (tl.x(), tl.y(), r.width(), r.height())],
                                enabled=w.isTabEnabled(i)))
            continue
        if not key:
            key = f"{kind}:{text.strip() or w.accessibleName() or len(out)}"
        base, n = key, 2
        while key in used:
            key, n = f"{base}#{n}", n + 1
        used.add(key)
        label = None if kind in ("button", "check", "radio", "table") else _label_near(w, root, labels)
        out.append(dict(key=key, kind=kind, text=text, label=label, tooltip=w.toolTip()[:200] or None,
                        placeholder=(w.placeholderText() if hasattr(w, "placeholderText") else "") or None,
                        rect=_rect(w, root, ratio), enabled=w.isEnabled()))
    # ترتيب القراءة: من فوق لتحت ومن اليمين للشمال.
    out.sort(key=lambda e: (round(e["rect"][1] / (14 * ratio)), -e["rect"][0]))
    display = [dict(text=lab.text()[:200], rect=_rect(lab, root, ratio)) for lab, _ in labels]
    return out, display


def settle(app, seconds=0.6):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def capture(only=()):
    from app.ui.common import messages
    from app.ui.common.theme import apply_app_theme

    OUT.mkdir(exist_ok=True)
    app = QApplication.instance() or QApplication([])
    apply_app_theme(app)
    errors = []
    for name in ("show_error", "warn", "info"):
        setattr(messages, name, lambda *a, _n=name: errors.append((_n, str(a[-1])[:200])))
    messages.confirm = lambda *a, **k: False
    index = []
    with guide_db():
        for key, title, section, group, factory in screens():
            if only and key not in only:
                continue
            errors.clear()
            try:
                w = factory()
                if not isinstance(w, QDialog):
                    w.resize(*SIZE)
                w.show()
                settle(app)
                if key in PREPARE:                  # سجل / اختيار معبّر قبل الصورة
                    try:
                        PREPARE[key](w)
                    except Exception as exc:  # noqa: BLE001
                        print(f"WARN prepare {key}: {type(exc).__name__}: {exc}", flush=True)
                    settle(app)
                pix = w.grab()
                ratio = pix.width() / max(1, w.width())
                pix.save(str(OUT / f"{key}.png"))
                elems, display = elements(w, ratio)
                info = dict(key=key, title=title, section=section, group=group, cls=type(w).__name__,
                            module=type(w).__module__, size=[pix.width(), pix.height()], ratio=ratio,
                            elements=elems, labels=display, messages=list(errors))
                (OUT / f"{key}.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), "utf-8")
                index.append(dict(key=key, title=title, section=section, group=group, module=info["module"]))
                print(f"OK {key}: {len(elems)} عنصر {'⚠ ' + str(errors) if errors else ''}", flush=True)
                w.close()
                w.deleteLater()
                settle(app, 0.1)
            except Exception as exc:  # noqa: BLE001
                print(f"FAIL {key}: {type(exc).__name__}: {exc}", flush=True)
    if not only:
        (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    capture(tuple(sys.argv[1:]))
