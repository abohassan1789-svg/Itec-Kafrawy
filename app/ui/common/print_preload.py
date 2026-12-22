"""قراية مكتبة الطباعة بعد ما الواجهة الرئيسية تظهر (المرحلة 6 من تسريع فتح الشاشات — 2026-12-22).

أول شاشة فيها طباعة (فاتورة · كشف) كانت بتستنى قراية reportlab والخط العربي وعارض الـ PDF. هنا بيتقروا وقت ما
الواجهة فاضية، خطوة خطوة، وبين كل خطوة والتانية الواجهة بترد على المستخدم. لو فتح شاشة قبل ما نخلص، الشاشة بتقرا
اللي ناقصها زي الأول. ولو مكتبة فيها مشكلة بتتكتب في اللوج، والخطأ يظهر وقت الطباعة نفسها.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from PySide6.QtCore import QObject, QTimer

logger = logging.getLogger(__name__)

DELAY_MS = 300                  # بعد ظهور الواجهة
GAP_MS = 30                     # بين الخطوات


def _pdf() -> None:
    import reportlab.pdfgen.canvas  # noqa: F401


def _arabic() -> None:
    import arabic_reshaper  # noqa: F401
    import bidi.algorithm  # noqa: F401


def _reports() -> None:
    import app.printing.party_statement  # noqa: F401
    import app.ui.common.batch_preview  # noqa: F401
    import app.ui.common.report_preview  # noqa: F401


STEPS = (_pdf, _arabic, _reports)


def start(owner: QObject, steps: Sequence[Callable[[], None]] = STEPS, *, delay: int = DELAY_MS, gap: int = GAP_MS,
          done: Callable[[], None] | None = None) -> None:
    """بيرجع على طول، والخطوات بتشتغل من الـ event loop. قفل ``owner`` (الواجهة) بيوقف الباقي."""
    left = list(steps)

    def tick() -> None:
        if left:
            step = left.pop(0)
            try:
                step()
            except Exception:  # noqa: BLE001 — تجهيز بس: البرنامج يكمّل
                logger.warning("تعذّر تجهيز مكتبة الطباعة", exc_info=True)
        if left:
            QTimer.singleShot(gap, owner, tick)
        elif done is not None:
            done()

    QTimer.singleShot(delay, owner, tick)
