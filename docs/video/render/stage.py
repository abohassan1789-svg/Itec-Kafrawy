"""«المخرج»: يشغّل شاشات البرنامج الحقيقية ويصوّر كل خطوة ومكان الماوس فيها.

كل خطوة = كلمة في السكريبت + عنصر على الشاشة + اللي بيحصل عليه. الناتج shots/<فصل>_<رقم>.jpg و steps/<فصل>.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "windows"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "docs" / "guide")]

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QPainter  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QComboBox, QDialog, QHeaderView, QLineEdit, QTabBar, QTableView, QWidget,
)

SIZE = (1536, 864)
BAR = 32


def settle(seconds: float = .25) -> None:
    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(.01)


class Stage:
    def __init__(self, chapter: str) -> None:
        self.no, self.steps, self.shots, self.win, self.title = chapter, [], {}, None, ""
        self.problems: list[str] = []
        for name in ("shots", "steps"):
            (HERE / name).mkdir(exist_ok=True)
        for old in (HERE / "shots").glob(f"{chapter}_*.jpg"):
            old.unlink()
        self._patch()

    # ---- الرسائل: أي تأكيد بيتقبل لوحده، إلا اللي الخطوة عايزة تعرضه
    def _patch(self) -> None:
        from app.ui.common import messages
        self.show_questions = False
        real = messages.ask_yes_no
        messages.ask_yes_no = lambda *a, **k: real(*a, **k) if self.show_questions else True
        for name in ("info", "show_saved"):
            setattr(messages, name, lambda *a, **k: None)
        for name in ("warn", "show_error"):
            setattr(messages, name, lambda *a, _n=name, **k: self.problems.append(f"{_n}: {str(a[-1])[:200]}"))

    # ---- الشاشات
    def open(self, factory, title: str, size=SIZE) -> QWidget:
        if self.win is not None:
            self.finish()
            self.win.hide()
            self.win.deleteLater()
        self.win, self.title = factory(), title
        if not isinstance(self.win, QDialog):
            self.win.resize(*size)
        self.win.move(20, 20)
        self.win.show()
        settle(.7)
        return self.win

    def finish(self) -> None:
        """آخر حالة للشاشة اللي مفتوحة."""
        if self.steps and self.steps[-1].get("after") is None:
            self.steps[-1]["after"] = self.snap()

    def snap(self) -> str:
        settle(.18)
        pix = self.win.grab()
        ratio = pix.devicePixelRatio()
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        origin = self.win.mapToGlobal(QPoint(0, 0))
        extra = [w for w in QApplication.topLevelWidgets() if w.isVisible() and w is not self.win and w.width() > 8
                 and not w.windowFlags() & Qt.ToolTip == Qt.ToolTip and (isinstance(w, QDialog) or w.windowType() == Qt.Popup)]
        for w in extra:
            at = w.mapToGlobal(QPoint(0, 0)) - origin
            if isinstance(w, QDialog):
                p.fillRect(QRect(0, 0, *self.win.size().toTuple()), QColor(15, 23, 42, 70))
                bar = QRectF(at.x() - 1, at.y() - BAR, w.width() + 2, BAR)
                for i in range(12, 0, -2):
                    p.fillRect(bar.adjusted(-i, -i, i, w.height() + i), QColor(0, 0, 0, 9))
                p.fillRect(bar, QColor("#E8F1EB"))
                p.setPen(QColor("#111827"))
                p.setFont(QFont("Segoe UI", 10, QFont.Bold))
                p.drawText(bar.adjusted(12, 0, -12, 0), Qt.AlignRight | Qt.AlignVCenter, w.windowTitle())
                p.fillRect(QRect(at, w.size()).adjusted(-1, 0, 1, 1), QColor("#FFFFFF"))
            p.drawPixmap(at, w.grab())
        p.end()
        image = pix.toImage()
        key = hashlib.md5(bytes(image.constBits())).hexdigest()
        if key not in self.shots:
            name = f"{self.no}_{len(self.shots):03d}"
            pix.save(str(HERE / "shots" / f"{name}.jpg"), "JPG", 92)
            self.shots[key] = name
            self.size = [round(pix.width() / ratio), round(pix.height() / ratio)]
        return self.shots[key]

    def rect(self, target) -> list[float]:
        """مكان العنصر كنسبة من الشاشة. (ويدجت) · (جدول، صف، عمود) · (تبويبات، رقم) · قايمة = اللي يضمهم · QRect جاهز."""
        if isinstance(target, list):
            r = [self.rect(t) for t in target]
            x, y = min(q[0] for q in r), min(q[1] for q in r)
            return [x, y, max(q[0] + q[2] for q in r) - x, max(q[1] + q[3] for q in r) - y]
        w, box = target if isinstance(target, tuple) and len(target) == 2 and isinstance(target[1], QRect) else (target, None)
        if box is None and isinstance(target, tuple):
            w = target[0]
            if isinstance(w, QTabBar):
                box = w.tabRect(target[1])
            elif isinstance(w, QHeaderView):
                box = QRect(w.sectionViewportPosition(target[1]), 0, w.sectionSize(target[1]), w.height())
            elif isinstance(w, QTableView):
                row, col = target[1], target[2]
                box = w.visualRect(w.model().index(row, col if col is not None else 0))
                if col is None:
                    box = QRect(0, box.y(), w.viewport().width(), box.height())
                w = w.viewport()
        box = box or w.rect()
        at = w.mapToGlobal(box.topLeft()) - self.win.mapToGlobal(QPoint(0, 0))
        width, height = self.win.width(), self.win.height()
        if not w.isVisible():
            raise RuntimeError(f"العنصر مش ظاهر: {w}")
        return [round(at.x() / width, 5), round(at.y() / height, 5), round(box.width() / width, 5), round(box.height() / height, 5)]

    # ---- الخطوات
    def step(self, line: int, word: str | None, target, do=None, label: str = "", kind: str = "click", nth: int = 0,
             zoom: float | None = None, shift: float = 0, focus=None) -> None:
        """focus = الكاميرا تتوسّط على ده بدل العنصر (نافذة كاملة مثلاً) · line = رقم الجملة في الفصل · word = الكلمة اللي الماوس يوصل عندها · do = اللي بيحصل بعد الضغطة."""
        shot = self.snap()
        if self.steps and self.steps[-1].get("after") is None:
            self.steps[-1]["after"] = shot if self.steps[-1]["win"] == self.title else self.steps[-1]["shot"]
        self.steps.append({"p": line, "w": word, "n": nth, "shift": shift, "win": self.title, "size": list(self.win.size().toTuple()),
                           "shot": shot, "rect": self.rect(target), "label": label, "kind": kind, "zoom": zoom,
                           "focus": self.rect(focus) if focus is not None else None, "after": None})
        if do:
            do()
            settle(.12)

    def point(self, line: int, word: str | None, target, label: str = "", **k) -> None:
        self.step(line, word, target, None, label, "point", **k)

    def type(self, line: int, word: str | None, edit, text: str, label: str = "", **k) -> None:
        def do():
            field = edit.lineEdit() if hasattr(edit, "lineEdit") and edit.lineEdit() else edit
            field.setFocus()
            field.setText(text)
            field.textEdited.emit(text)
        self.step(line, word, edit, do, label, "type", **k)

    def choose(self, line: int, word: str | None, combo: QComboBox, text: str, label: str = "", **k) -> None:
        index = next(i for i in range(combo.count()) if text in combo.itemText(i))
        self.step(line, word, combo, lambda: (combo.setCurrentIndex(index), combo.activated.emit(index)), label, **k)

    def modal(self, do, *handlers) -> None:
        """do بيفتح نافذة بتوقف الكود ← كل handler بياخد نافذة بالدور ويقفلها."""
        queue, seen = list(handlers), []
        busy = [False]

        def look():
            box = QApplication.activeModalWidget()
            if busy[0] or box is None or box in seen or not queue:
                return
            busy[0] = True
            seen.append(box)
            settle(.35)
            try:
                queue.pop(0)(box)
            except Exception as exc:  # noqa: BLE001
                self.problems.append(f"نافذة: {type(exc).__name__}: {exc}")
                box.reject()
            busy[0] = False
        timer = QTimer()
        timer.timeout.connect(look)
        timer.start(60)
        was, self.show_questions = self.show_questions, True
        try:
            do()
        finally:
            timer.stop()
            self.show_questions = was
        if queue:
            self.problems.append(f"نافذة مافتحتش ({len(queue)})")

    def _times(self) -> None:
        """وقت كل خطوة من كلمتها في الصوت، وبالترتيب."""
        from align import norm
        cues = json.loads((HERE / "time" / f"{self.no}.json").read_text(encoding="utf-8"))["cues"]
        last = -9.0
        for s in self.steps:
            line = cues[s["p"] - 1]
            hits = [c for c in line if s["w"] is None or norm(c[0]).startswith(norm(s["w"]))]
            if len(hits) <= s["n"]:
                self.problems.append(f"كلمة «{s['w']}» مش في الجملة {s['p']}")
                hits = line[:1] * 9
            s["t"] = round(hits[s["n"]][1] + s["shift"], 2)
            if s["t"] < last + .35:
                self.problems.append(f"زحمة عند {s['t']}ث: {s['label'] or s['w']} (الجملة {s['p']})")
                s["t"] = round(last + .35, 2)
            last = s["t"]

    def save(self) -> None:
        self.finish()
        self._times()
        (HERE / "steps" / f"{self.no}.json").write_text(json.dumps(self.steps, ensure_ascii=False, indent=0), encoding="utf-8")
        print(f"{self.no}: {len(self.steps)} خطوة · {len(self.shots)} صورة", self.problems or "")


def pick(edit, text: str) -> None:
    """يكتب في خانة بحث ويدوس Enter (نفس اللي المستخدم بيعمله)."""
    from PySide6.QtTest import QTest
    edit.setFocus()
    edit.setText(text)
    edit.textEdited.emit(text)
    QTest.keyClick(edit, Qt.Key_Return)
    settle(.2)


def button(root: QWidget, text: str):
    from PySide6.QtWidgets import QAbstractButton
    return next(b for b in root.findChildren(QAbstractButton) if b.isVisible() and text in b.text())


def line_edit(widget) -> QLineEdit:
    return widget.lineEdit() if hasattr(widget, "lineEdit") else widget
