"""معاينة كشوف الحساب. لا يتعامل عامل الخلفية مع أي عنصر Qt مرئي."""

from concurrent.futures import CancelledError
from functools import lru_cache
from threading import Event

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import QApplication

from app.printing.statement_job import StatementRequest
from app.services.errors import PermissionDenied
from app.ui.common import messages
from app.printing.batches import BatchStore, active
from app.ui.common.batch_preview import BatchPreview


@lru_cache(maxsize=1)
def _pool():
    # عامل واحد لتوليد ملفات ReportLab حتى لو أُغلق الكشف وأعيد فتحه بسرعة.
    pool = QThreadPool(QApplication.instance())
    pool.setMaxThreadCount(1)
    return pool


class _Signals(QObject):
    part = Signal(object, int, int, int)
    page = Signal(bytes, bool)
    failed = Signal(object)


class _Job(QRunnable):
    def __init__(self, request):
        super().__init__()
        self.request = request
        self.signals = _Signals()
        self.cancelled = Event()
        self.store = BatchStore(self.signals.part.emit, self.cancelled.is_set)

    def run(self):
        token = active.set(self.store)
        try:
            data = self.request.build(self._first_page, self.cancelled.is_set)
            if not self.cancelled.is_set():
                self.signals.page.emit(data, True)
        except CancelledError:
            return
        except Exception as exc:
            if not self.cancelled.is_set():
                self.signals.failed.emit(exc.with_traceback(None))

        finally:
            active.reset(token)

    def _first_page(self, data):
        if self.cancelled.is_set():
            raise CancelledError
        self.signals.page.emit(data, False)


class StatementPreview(BatchPreview):
    """كل نافذة تستقبل إشارات طلبها فقط، وتتجاهل أي نتيجة بعد إغلاقها."""

    ready = Signal()

    def __init__(self, parent, title: str, request: StatementRequest):
        super().__init__(parent, title)
        self.request = request
        job = _Job(request)
        self.cancelled = job.cancelled
        self.store = job.store
        job.signals.part.connect(self.add_part, Qt.QueuedConnection)
        self.finished.connect(lambda _result, token=self.cancelled: token.set())
        self.destroyed.connect(self.cancelled.set)
        job.signals.page.connect(self._receive, Qt.QueuedConnection)
        job.signals.failed.connect(self._fail, Qt.QueuedConnection)
        self.pool = _pool()
        self.output_buttons[0].setEnabled(True)
        self.pool.start(job)

    @Slot(bytes, bool)
    def _receive(self, data, complete):
        if self.cancelled.is_set():
            return
        try:
            self.request.authorize()
            self.accept_pdf(data, complete)
            if complete:
                self.ready.emit()
        except Exception as exc:
            self._fail(exc)

    @Slot(object)
    def _fail(self, exc):
        if not self.cancelled.is_set():
            sent = self.sent
            self.reject()
            if sent:
                exc = RuntimeError(f"{exc} — أُرسلت {sent} صفحة قبل التوقف. راجع قائمة الطباعة قبل التكرار.")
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
