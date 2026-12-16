"""معاينة كشوف الحساب. لا يتعامل عامل الخلفية مع أي عنصر Qt مرئي."""

from concurrent.futures import CancelledError
from functools import lru_cache
from threading import Event

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import QApplication

from app.printing.statement_job import StatementRequest
from app.services.errors import PermissionDenied
from app.ui.common import messages
from app.ui.common.report_preview import ReportPreview


@lru_cache(maxsize=1)
def _pool():
    # عامل واحد لتوليد ملفات ReportLab حتى لو أُغلق الكشف وأعيد فتحه بسرعة.
    pool = QThreadPool(QApplication.instance())
    pool.setMaxThreadCount(1)
    return pool


class _Signals(QObject):
    page = Signal(bytes, bool)
    failed = Signal(object)


class _Job(QRunnable):
    def __init__(self, request):
        super().__init__()
        self.request = request
        self.signals = _Signals()
        self.cancelled = Event()

    def run(self):
        try:
            data = self.request.build(self._first_page, self.cancelled.is_set)
            if not self.cancelled.is_set():
                self.signals.page.emit(data, True)
        except CancelledError:
            return
        except Exception as exc:
            if not self.cancelled.is_set():
                self.signals.failed.emit(exc.with_traceback(None))

    def _first_page(self, data):
        if self.cancelled.is_set():
            raise CancelledError
        self.signals.page.emit(data, False)


class StatementPreview(ReportPreview):
    """كل نافذة تستقبل إشارات طلبها فقط، وتتجاهل أي نتيجة بعد إغلاقها."""

    ready = Signal()

    def __init__(self, parent, title: str, request: StatementRequest):
        super().__init__(parent, title)
        self.request = request
        job = _Job(request)
        self.cancelled = job.cancelled
        self.finished.connect(lambda _result, token=self.cancelled: token.set())
        self.destroyed.connect(self.cancelled.set)
        job.signals.page.connect(self._receive, Qt.QueuedConnection)
        job.signals.failed.connect(self._fail, Qt.QueuedConnection)
        _pool().start(job)

    @Slot(bytes, bool)
    def _receive(self, data, complete):
        if self.cancelled.is_set():
            return
        try:
            self.request.authorize()
            self.set_pdf(data, complete=complete)
            if complete:
                self.ready.emit()
        except Exception as exc:
            self._fail(exc)

    @Slot(object)
    def _fail(self, exc):
        if not self.cancelled.is_set():
            self.reject()
            messages.show_error(self.parentWidget(), "تعذّرت معاينة الكشف", exc)

    def output_allowed(self):
        if self.cancelled.is_set() or not super().output_allowed():
            return False
        try:
            self.request.authorize()
        except PermissionDenied as exc:
            self._fail(exc)
            return False
        return True
