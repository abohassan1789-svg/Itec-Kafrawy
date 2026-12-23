"""شغل لوحة المؤشرات في الخلفية (الكروت كارت كارت · تفاصيل كارت) من غير ما الشاشة تقف — مشترك لشاشات الداشبورد.

* كل طلب ليه **اتصال لوحده** بيتقفل معاه: اتصال الشاشات مايستناش، والاتصال الجديد أسرع من المفتوح من شوية.
* طلب جديد أو ``stop`` بيلغي اللي قبله: الاستعلام الشغال بيقف على السيرفر، والـ transaction بترجع، والاتصال يتقفل.
* نتيجة طلب اتلغى عمرها ما بتوصل للشاشة، حتى لو كانت خرجت من الخيط قبل الإلغاء.
* ``pool`` = الطابور: خيط واحد لكل طابور، فالتفاصيل (``details``) مابتستناش الكروت (``cards``) اللي لسه بتتحسب،
  ولا شاشة بتستنى حساب شاشة تانية (``map`` · ``orders``).
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from contextlib import closing
from functools import lru_cache
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QApplication

from app.database.db import Database
from app.services.kpi_dashboard_service import KpiDashboardService

logger = logging.getLogger(__name__)
Job = Callable[[KpiDashboardService], Iterable]


@lru_cache(maxsize=None)
def _pool(name: str = "cards") -> QThreadPool:
    pool = QThreadPool(QApplication.instance())
    pool.setMaxThreadCount(1)            # الملغي بيقف في لحظتها ← الجديد مابيستناش، ومفيش حسابين فوق بعض على السيرفر
    return pool


class _Signals(QObject):
    event = Signal(object, str, object)      # (الطلب، النوع، البيانات)


class _Run:
    """طلب واحد. مابيلمسش أي عنصر ظاهر — كله بالإشارات."""

    def __init__(self, service: KpiDashboardService, job: Job) -> None:
        self.db, self.job, self.service = Database(service.db.settings), job, type(service)
        self.signals = _Signals()
        self.cancelled = Event()

    def _results(self):  # noqa: ANN202
        yield from self.job(self.service(self.db))

    def work(self) -> None:
        kind, payload = "done", None
        try:
            if self.cancelled.is_set():
                return
            with closing(self._results()) as results:
                for result in results:
                    if self.cancelled.is_set():
                        return
                    self.signals.event.emit(self, "result", result)
        except Exception as exc:  # noqa: BLE001 - الشاشة هي اللي بتعرضه
            kind, payload = "failed", exc.with_traceback(None)
        finally:
            self.db.close()
        if not self.cancelled.is_set():
            self.signals.event.emit(self, kind, payload)

    def cancel(self) -> None:
        self.cancelled.set()
        Thread(target=self._cancel_query, daemon=True).start()       # أمر الإلغاء بيروح على الشبكة ← مش من خيط الشاشة

    def _cancel_query(self) -> None:
        try:
            self.db.cancel()
        except Exception:  # noqa: BLE001 - الاتصال اتقفل قبلها أو الشبكة وقعت: الطلب ملغي في كل الأحوال
            logger.debug("تعذّر إلغاء استعلام لوحة المؤشرات", exc_info=True)


class KpiFeed(QObject):
    result = Signal(object)
    done = Signal()
    failed = Signal(object)

    def __init__(self, service: KpiDashboardService, parent: QObject | None = None, pool: str = "cards") -> None:
        super().__init__(parent)
        self.service, self.pool = service, pool
        self._run: _Run | None = None

    @property
    def running(self) -> bool:
        return self._run is not None

    def start(self, job: Job) -> None:
        """``job`` بتاخد service من نفس النوع (= نفس صلاحية الشاشة) باتصال الطلب نفسه، وبترجع النتايج واحدة ورا التانية."""
        self.stop()
        self._run = run = _Run(self.service, job)
        run.signals.event.connect(self._receive, Qt.QueuedConnection)
        _pool(self.pool).start(run.work)

    def stop(self) -> None:
        run, self._run = self._run, None
        if run is not None:
            run.cancel()

    @Slot(object, str, object)
    def _receive(self, run: _Run, kind: str, payload: object) -> None:
        if run is not self._run:                 # طلب قديم اتلغى
            return
        if kind == "result":
            self.result.emit(payload)
            return
        self._run = None
        if kind == "done":
            self.done.emit()
        else:
            self.failed.emit(payload)
