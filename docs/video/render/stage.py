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

from paths import NO_LOGO, WORK  # noqa: E402

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QPainter  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QDialog, QHeaderView, QLabel, QLineEdit, QListView, QScrollArea, QTabBar, QTableView,
    QWidget,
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
            (WORK / name).mkdir(parents=True, exist_ok=True)
        for old in (WORK / "shots").glob(f"{chapter}_*.jpg"):
            old.unlink()
        self._patch()
        self.expecting, self._stuck = False, [None, 0]
        self._watch = QTimer()
        self._watch.timeout.connect(self._close_unexpected)
        self._watch.start(500)

    def _close_unexpected(self) -> None:
        """نافذة محدش مستنيها بتوقف الكود ← تتقفل وتتكتب في المشاكل."""
        box = QApplication.activeModalWidget()
        self._stuck = [box, self._stuck[1] + 1 if box is self._stuck[0] else 0]
        if box is not None and not self.expecting and self._stuck[1] > 4:
            self.problems.append(f"نافذة مش متوقعة: {box.windowTitle()} {getattr(box, 'text', str)()[:120]}")
            box.reject()

    # ---- الرسائل: أي تأكيد بيتقبل لوحده، إلا اللي الخطوة عايزة تعرضه
    def _patch(self) -> None:
        from app.ui.common import messages
        self.show_questions = False
        real = messages.video_real = getattr(messages, "video_real", messages.ask_yes_no)      # كام فصل في نفس التشغيل ← السؤال الأصلي مش بتاع الفصل اللي قبله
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
        if NO_LOGO:                                  # كلمة ITEC تتفضّى مكانها ← باقي العناصر ماتتحركش
            for label in self.win.findChildren(QLabel):
                if label.text().strip().upper() == "ITEC":
                    label.setText("")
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
            if NO_LOGO:
                self._no_name([self.win, *extra])
            name = f"{self.no}_{len(self.shots):03d}"
            pix.save(str(WORK / "shots" / f"{name}.jpg"), "JPG", 92)
            self.shots[key] = name
            self.size = [round(pix.width() / ratio), round(pix.height() / ratio)]
        return self.shots[key]

    def _no_name(self, windows: list[QWidget]) -> None:
        """نسخة من غير شعار: أي نص ظاهر فيه اسم ITEC بيتكتب في المشاكل."""
        texts = []
        for w in (w for win in windows for w in win.findChildren(QWidget) if w.isVisible()):
            for name in ("text", "currentText", "toPlainText", "placeholderText", "title"):
                if callable(getattr(w, name, None)):
                    texts.append(str(getattr(w, name)()))
            if isinstance(w, QAbstractItemView) and w.model():
                m = w.model()
                texts += [str(m.index(r, c).data() or "") for r in range(min(m.rowCount(), 200)) for c in range(1 if isinstance(w, QListView) else m.columnCount())]
        found = {t[:60] for t in texts if "itec" in t.lower() or "آي تيك" in t}
        if found:
            self.problems.append(f"اسم ITEC ظاهر في «{self.title}»: {sorted(found)}")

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
                box = w.visualRect(w.model().index(row, col or 0)) if col is not None else \
                    QRect(0, w.rowViewportPosition(row), w.viewport().width(), w.rowHeight(row))
                w = w.viewport()
        box = box or w.rect()
        at = w.mapToGlobal(box.topLeft()) - self.win.mapToGlobal(QPoint(0, 0))
        width, height = self.win.width(), self.win.height()
        if not w.isVisible():
            raise RuntimeError(f"العنصر مش ظاهر: {w}")
        return [round(at.x() / width, 5), round(at.y() / height, 5), round(box.width() / width, 5), round(box.height() / height, 5)]

    @staticmethod
    def _widgets(target) -> list[QWidget]:
        return [t[0] if isinstance(t, tuple) else t for t in (target if isinstance(target, list) else [target])]

    @staticmethod
    def _areas(w: QWidget) -> list[QScrollArea]:
        out, p = [], w.parentWidget()
        while p is not None:
            if isinstance(p, QScrollArea):
                out.append(p)
            p = p.parentWidget()
        return out

    @staticmethod
    def _inside(area: QScrollArea, w: QWidget) -> bool:
        top = w.mapTo(area.widget(), QPoint(0, 0)).y() - area.verticalScrollBar().value()
        return top >= 0 and top + min(w.height(), 60) <= area.viewport().height()

    # ---- الخطوات
    def step(self, line: int, word: str | None, target, do=None, label: str = "", kind: str = "click", nth: int = 0,
             zoom: float | None = None, shift: float = 0, focus=None) -> None:
        """focus = الكاميرا تتوسّط على ده بدل العنصر (نافذة كاملة مثلاً) · line = رقم الجملة في الفصل · word = الكلمة اللي الماوس يوصل عندها · do = اللي بيحصل بعد الضغطة."""
        scroll = [(a, w) for w in self._widgets(target) for a in self._areas(w) if not self._inside(a, w)]
        if scroll:                                   # العنصر تحت في الفورم: الصورة اللي قبلها تفضل مكانها، والنزول قبل الضغطة بشوية
            self.finish()
            for area, w in scroll:
                area.ensureWidgetVisible(w, 20, 150)
        if os.environ.get("STAGE_LOG"):
            print(len(self.steps), line, word, label, flush=True)
        shot = self.snap()
        if self.steps and self.steps[-1].get("after") is None:
            self.steps[-1]["after"] = shot if self.steps[-1]["win"] == self.title else self.steps[-1]["shot"]
        self.steps.append({"p": line, "w": word, "n": nth, "shift": shift, "win": self.title, "size": list(self.win.size().toTuple()),
                           "shot": shot, "rect": self.rect(target), "label": label, "kind": kind, "zoom": zoom,
                           "focus": self.rect(focus) if focus is not None else None, "early": .8 if scroll else .05, "after": None})
        if do:
            do()
            settle(.12)

    def point(self, line: int, word: str | None, target, label: str = "", **k) -> None:
        self.step(line, word, target, None, label, "point", **k)

    def type(self, line: int, word: str | None, edit, text: str, label: str = "", **k) -> None:
        def do():
            if isinstance(edit, QAbstractSpinBox) and hasattr(edit, "setValue"):
                edit.setValue(type(edit.value())(float(text)))
                return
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
        busy, waiting = [False], [0]

        def look():
            box = QApplication.activeModalWidget()
            if busy[0] or box is None or box in seen or not queue:
                waiting[0] = 0 if busy[0] or box is None or queue else waiting[0] + 1
                if waiting[0] > 80:                                # كل الخطوات خلصت والنافذة لسه مفتوحة
                    self.problems.append(f"نافذة ماتقفلتش: {box.windowTitle()} {getattr(box, 'text', str)()[:160]}")
                    waiting[0] = 0
                    box.reject()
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
        nested, self.expecting = self.expecting, True
        try:
            do()
        finally:
            timer.stop()
            self.show_questions, self.expecting = was, nested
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
        (WORK / "steps" / f"{self.no}.json").write_text(json.dumps(self.steps, ensure_ascii=False, indent=0), encoding="utf-8")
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
