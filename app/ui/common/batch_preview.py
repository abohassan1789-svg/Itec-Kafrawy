"""معاينة الدفعات الجاهزة وإرسالها بالترتيب من غير فتح حوار لكل دفعة."""
from time import monotonic

from PySide6.QtCore import QObject, QRunnable, QIODevice, QSaveFile, QTimer, Signal, Slot, Qt
from PySide6.QtGui import QPainter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPrintSupport import QPrinter, QPrintDialog, QAbstractPrintDialog
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton

from app.services.errors import BusinessError
from app.ui.common import messages
from app.ui.common.theme import toolbar_button_style
from app.ui.common.report_preview import ReportPreview, configure_report_printer, paint_page


def duration(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m // 60:02}:{m % 60:02}:{s:02}"


class _SaveSignals(QObject):
    saved = Signal(object)


class _Save(QRunnable):
    def __init__(self, store, request, path):
        super().__init__()
        self.store, self.request, self.path = store, request, path
        self.signals = _SaveSignals()

    def run(self):
        target = self.store.parts[0][0].parent / "combined.pdf"
        output = QSaveFile(self.path if self.path.lower().endswith(".pdf") else self.path + ".pdf")
        try:
            self.request.authorize()
            self.store.combine(str(target))
            if not output.open(QIODevice.WriteOnly):
                raise OSError(output.errorString())
            with target.open("rb") as f:
                while block := f.read(1024 * 1024):
                    if self.store.cancelled():
                        output.cancelWriting()
                        return
                    if output.write(block) != len(block):
                        raise OSError(output.errorString())
            self.request.authorize()
            if self.store.cancelled():
                output.cancelWriting()
                return
            if not output.commit():
                raise OSError(output.errorString())
        except Exception as exc:
            output.cancelWriting()
            self.signals.saved.emit(exc.with_traceback(None))
        else:
            self.signals.saved.emit(None)
        finally:
            target.unlink(missing_ok=True)


class BatchPreview(ReportPreview):
    def __init__(self, parent, title):
        super().__init__(parent, title)
        self.parts = []
        self.current = self.pages = self.done_rows = self.total_rows = self.sent = 0
        self.started = monotonic()
        self.completed = None
        self.saving = False
        self.factory = self.writer = self.painter = self.source = None
        self.progress = QProgressBar()
        self.progress.setMinimumHeight(20)
        self.progress.setStyleSheet("QProgressBar{border:1px solid #9fb9ac;border-radius:4px;"
                                    "background:#edf5ef;} QProgressBar::chunk{background:#137a38;}")
        self.progress.setTextVisible(False)
        self.setLayoutDirection(Qt.RightToLeft)
        self.progress.setRange(0, 0)
        self.layout().insertWidget(1, self.progress)
        row = QHBoxLayout()
        self.details = QLabel()
        self.details.setStyleSheet("color:#203d5c; font-weight:600; font-size:14px")
        self.details.setWordWrap(True)
        row.addWidget(self.details, 1)
        self.back = QPushButton("الدفعة السابقة")
        self.forward = QPushButton("الدفعة التالية")
        self.position = QLabel()
        self.stop = QPushButton("إلغاء التجهيز والطباعة")
        self.back.setStyleSheet(toolbar_button_style("refresh"))
        self.forward.setStyleSheet(toolbar_button_style("refresh"))
        self.stop.setStyleSheet(toolbar_button_style("exit"))
        self.layout().itemAt(0).layout().addWidget(self.stop)
        self.stop.clicked.connect(self.reject)
        self.back.clicked.connect(lambda: self.browse(-1))
        self.forward.clicked.connect(lambda: self.browse(1))
        for w in (self.back, self.position, self.forward):
            row.addWidget(w)
        self.layout().insertLayout(2, row)
        self.clock = QTimer(self, interval=500)
        self.clock.timeout.connect(self.refresh_progress)
        self.clock.start()
        self.pump = QTimer(self, singleShot=True)
        self.pump.timeout.connect(self.send_page)
        self.finished.connect(self.shutdown)
        self.refresh_progress()

    def shutdown(self):
        self.clock.stop()
        self.pump.stop()
        if self.painter:
            if isinstance(self.writer, QPrinter):
                self.writer.abort()
            self.painter.end()
        self.painter = self.writer = self.factory = None
        if self.source:
            self.source.close()
            self.source = None

    def refresh_progress(self):
        elapsed = (self.completed or monotonic()) - self.started
        text = f"جاهز {self.pages:,} صفحة  •  الزمن {duration(elapsed)}"
        if self.total_rows:
            fraction = self.done_rows / self.total_rows
            pct = min(99.99, 100 * fraction) if self.is_building else 100
            self.progress.setRange(0, 100)
            self.progress.setValue(int(pct))
            percent = f"{pct:.4f}" if 0 < pct < 0.01 else f"{pct:.2f}"
            text = f"التجهيز  {self.done_rows:,} من {self.total_rows:,} سطر  •  {percent}%  •  " + text
            if self.is_building and 0 < fraction < 1 and self.pages > 1:
                text += "  •  متبقي تقريباً " + duration(elapsed * (1 - fraction) / fraction)
        if self.sent:
            text += (f"  •  أُرسل {self.sent:,} صفحة" if self.is_building else
                     f"  •  أُرسل {self.sent:,} من {self.pages:,} صفحة")
        self.details.setText(text)
        browse = len(self.parts) > 1 and not self.data
        for w in (self.back, self.position, self.forward):
            w.setVisible(browse)
        self.back.setEnabled(self.current > 0)
        self.forward.setEnabled(self.current + 1 < len(self.parts))
        if browse:
            _, count, start = self.parts[self.current]
            self.position.setText(f"{start+1:,} – {start+count:,}")
        self.stop.setVisible(self.is_building or self.factory is not None)

    @Slot(object, int, int, int)
    def add_part(self, path, count, done, total):
        if self.cancelled.is_set():
            return
        try:
            self.request.authorize()
            self.parts.append((path, count, self.pages))
            self.pages += count
            self.done_rows, self.total_rows = done, total
            self.refresh_progress()
            if self.factory and not self.pump.isActive():
                self.pump.start(0)
        except Exception as exc:
            self._fail(exc)

    def accept_pdf(self, data, complete):
        if data:
            self.set_pdf(data, complete=complete)
        if complete:
            self.is_building = False
            self.completed = monotonic()
            self.progress.setRange(0, 100)
            self.progress.setValue(100)
            self.output_buttons[1].setEnabled(not self.saving)
            self.status.setText(f"اكتمل تجهيز {self.pages:,} صفحة")
        self.output_buttons[0].setEnabled(not self.factory)
        self.refresh_progress()
        if self.factory:
            self.pump.start(0)

    def browse(self, step):
        try:
            self.request.authorize()
            index = self.current + step
            if not 0 <= index < len(self.parts) or self.data:
                return
            self.set_pdf(self.parts[index][0].read_bytes(), complete=False)
            self.current = index
            self.accept_pdf(None, self.completed is not None)
        except Exception as exc:
            self._fail(exc)

    def output_allowed(self):
        return not self.is_building and bool(self.data or self.parts)

    def save_pdf(self):
        if self.saving:
            return
        if self.data or not self.output_allowed():
            return super().save_pdf()
        path, _ = QFileDialog.getSaveFileName(self, "حفظ PDF", self.title + ".pdf", "PDF (*.pdf)")
        if not path or not self.output_allowed():
            return
        self.saving = True
        self.output_buttons[1].setEnabled(False)
        self.status.setText("جاري حفظ كل الدفعات…")
        task = _Save(self.store, self.request, path)
        task.signals.saved.connect(self.saved, Qt.QueuedConnection)
        self.pool.start(task)

    @Slot(object)
    def saved(self, error):
        if self.cancelled.is_set():
            return
        self.saving = False
        self.output_buttons[1].setEnabled(True)
        self.status.setText("تعذّر الحفظ" if error else "تم حفظ كل الدفعات")
        if error:
            messages.show_error(self, "تعذّر الحفظ", error)

    def print_report(self):
        if self.factory or self.cancelled.is_set():
            return
        try:
            self.request.authorize()
            printer = QPrinter(QPrinter.HighResolution)
            configure_report_printer(printer)
            dialog = QPrintDialog(printer, self)
            dialog.setOption(QAbstractPrintDialog.PrintPageRange, not self.is_building)
            if not self.is_building:
                dialog.setMinMax(1, self.pages)
            if dialog.exec() != QDialog.Accepted or self.cancelled.is_set():
                return
            if (printer.outputFileName() or printer.outputFormat() == QPrinter.PdfFormat
                    or printer.printerName().lower() in ("microsoft print to pdf", "microsoft xps document writer")):
                raise BusinessError("لملف واحد استخدم حفظ PDF بعد اكتمال التجهيز.")
            ranges = printer.pageRanges()
            printer.setFromTo(0, 0)
            self.start_print(lambda _: printer, ranges)
        except Exception as exc:
            messages.show_error(self, "تعذّرت الطباعة", exc)

    def start_print(self, factory, ranges=None):
        self.request.authorize()
        if self.factory or self.cancelled.is_set():
            return
        self.factory, self.ranges = factory, ranges
        self.sent = self.part_index = 0
        self.output_buttons[0].setEnabled(False)
        self.status.setText("جاري الإرسال للطابعة" if self.parts else "في انتظار أول صفحة")
        self.refresh_progress()
        self.pump.start(0)

    def send_page(self):
        if self.cancelled.is_set() or not self.factory:
            return
        try:
            self.request.authorize()
            if self.part_index == len(self.parts):
                if self.is_building:
                    self.status.setText("في انتظار الدفعة التالية")
                else:
                    self.factory = None
                    self.output_buttons[0].setEnabled(True)
                    self.status.setText(f"تم إرسال {self.sent:,} صفحة للطابعة")
                    self.refresh_progress()
                return
            if not self.painter:
                path, count, base = self.parts[self.part_index]
                self.selected = [i for i in range(count) if not self.ranges or self.ranges.isEmpty()
                                 or self.ranges.contains(base + i + 1)]
                if not self.selected:
                    self.part_index += 1
                    self.pump.start(0)
                    return
                self.source = QPdfDocument(self)
                self.source.load(str(path))
                if self.source.pageCount() != count:
                    raise BusinessError("تعذّر فتح دفعة الطباعة")
                self.writer = self.factory(self.part_index)
                configure_report_printer(self.writer)
                self.painter = QPainter()
                if not self.painter.begin(self.writer):
                    raise BusinessError("تعذّر بدء دفعة الطباعة")
                self.status.setText(f"إرسال الدفعة {self.part_index+1:,}")
                self.at = 0
            if self.at and not self.writer.newPage():
                raise BusinessError("تعذّر بدء الصفحة التالية")
            paint_page(self.source, self.selected[self.at], self.writer, self.painter, self.painter.viewport())
            self.at += 1
            if self.at == len(self.selected):
                if not self.painter.end():
                    raise BusinessError("تعذّر إنهاء دفعة الطباعة")
                self.painter = self.writer = None
                self.source.close()
                self.source.deleteLater()
                self.source = None
                self.sent += self.at
                self.part_index += 1
                self.refresh_progress()
            # Queue one page per Qt turn without a Windows timer delay.
            self.pump.start(0)
        except Exception as exc:
            self._fail(exc)
