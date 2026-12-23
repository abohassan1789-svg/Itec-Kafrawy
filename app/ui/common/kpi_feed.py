"""حساب كروت لوحة المؤشرات في الخلفية: كارت كارت، من غير ما الشاشة تقف (مشترك لشاشات الداشبورد).

* كل طلب ليه **اتصال لوحده** بيتقفل معاه: اتصال الشاشات مايستناش، والاتصال الجديد أسرع من المفتوح من شوية.
* طلب جديد أو ``stop`` بيلغي اللي قبله: الاستعلام الشغال بيقف على السيرفر، والـ transaction بترجع، والاتصال يتقفل.
* نتيجة طلب اتلغى عمرها ما بتوصل للشاشة، حتى لو كانت خرجت من الخيط قبل الإلغاء.
"""
from __future__ import annotations

import logging
from contextlib import closing
from functools import lru_cache
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QApplication

from app.config.settings import Settings
from app.database.db import Database
from app.services.kpi_dashboard_service import KpiDashboardService, KpiFilters

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _pool() -> QThreadPool:
    pool = QThreadPool(QApplication.instance())
    pool.setMaxThreadCount(1)            # الملغي بيقف في لحظتها ← الجديد مابيستناش، ومفيش حسابين فوق بعض على السيرفر
    return pool


class _Signals(QObject):
    event = Signal(object, str, object)      # (الطلب، النوع، البيانات)


class _Run:
    """طلب واحد. مابيلمسش أي عنصر ظاهر — كله بالإشارات."""

    def __init__(self, settings: Settings, filters: KpiFilters) -> None:
        self.db, self.filters = Database(settings), filters
        self.signals = _Signals()
        self.cancelled = Event()

    def work(self) -> None:
        kind, payload = "done", None
        try:
            if self.cancelled.is_set():
                return
            with closing(KpiDashboardService(self.db).cards(self.filters)) as cards:
                for card in cards:
                    if self.cancelled.is_set():
                        return
                    self.signals.event.emit(self, "card", card)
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
            logger.debug("تعذّر إلغاء استعلام الكروت", exc_info=True)


class KpiFeed(QObject):
    card = Signal(object)
    done = Signal()
    failed = Signal(object)

    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._run: _Run | None = None

    @property
    def running(self) -> bool:
        return self._run is not None

    def start(self, filters: KpiFilters) -> None:
        self.stop()
        self._run = run = _Run(self.settings, filters)
        run.signals.event.connect(self._receive, Qt.QueuedConnection)
        _pool().start(run.work)

    def stop(self) -> None:
        run, self._run = self._run, None
        if run is not None:
            run.cancel()

    @Slot(object, str, object)
    def _receive(self, run: _Run, kind: str, payload: object) -> None:
        if run is not self._run:                 # طلب قديم اتلغى
            return
        if kind == "card":
            self.card.emit(payload)
            return
        self._run = None
        if kind == "done":
            self.done.emit()
        else:
            self.failed.emit(payload)
