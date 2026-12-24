"""المعاينة والحفظ والطباعة لنفس صفحات التقرير بالعرض."""

from PySide6.QtCore import QBuffer, QIODevice, QRect, QSaveFile, Qt
from PySide6.QtGui import QPageLayout, QPageSize, QPainter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from app.services.errors import BusinessError
from app.ui.common import messages
from app.ui.common.theme import toolbar_button_style


def configure_report_printer(printer):
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageOrientation(QPageLayout.Orientation.Landscape)
    if (printer.pageLayout().orientation() != QPageLayout.Orientation.Landscape
            or printer.pageLayout().pageSize().id() != QPageSize.PageSizeId.A4):
        raise BusinessError("الطابعة لا تدعم ورق A4 بالعرض.")


def paint_page(document, page, printer, painter, viewport):
    size = document.pagePointSize(page)
    rect = QRect(viewport.topLeft(), size.toSize().scaled(viewport.size(), Qt.KeepAspectRatio))
    rect.moveCenter(viewport.center())
    # الدقة محدودة لكل صفحة عشان تعريفات الطابعات ذات الدقة العالية.
    raster = size * (min(300, printer.resolution()) / 72)
    image = document.render(page, raster.toSize())
    if image.isNull():
        raise BusinessError("تعذّر تجهيز صفحة للطباعة.")
    painter.drawImage(rect, image)


def print_document(document, printer):
    """طباعة داخل المساحة المتاحة للطابعة مع الحفاظ على نسب الصفحة."""
    configure_report_printer(printer)
    ranges = printer.pageRanges()
    pages = [i for i in range(document.pageCount()) if ranges.isEmpty() or ranges.contains(i + 1)]
    if not pages:
        raise BusinessError("لا توجد صفحات في النطاق المطلوب.")
    painter = QPainter()
    if not painter.begin(printer):
        raise BusinessError("تعذّر بدء الطباعة.")
    try:
        viewport = painter.viewport()
        for index, page in enumerate(pages):
            if index and not printer.newPage():
                raise BusinessError("تعذّر طباعة الصفحة التالية.")
            paint_page(document, page, printer, painter, viewport)
    except Exception:
        if isinstance(printer, QPrinter):
            printer.abort()
        raise
    finally:
        painter.end()


class ReportPreview(QDialog):
    def __init__(self, parent, title: str, data: bytes | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"معاينة الطباعة — {title}")
        self.resize(1100, 770)
        self.title = title
        self.data = None
        self.document = QPdfDocument(self)
        self.is_building = True
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.output_buttons = []
        for label, kind, slot in (("طباعة", "primary", self.print_report), ("حفظ PDF", "export", self.save_pdf),
                                  ("إغلاق", "exit", self.close)):
            button = QPushButton(label)
            button.setStyleSheet(toolbar_button_style(kind))
            button.clicked.connect(slot)
            button.setAutoDefault(False)
            if kind != "exit":
                button.setEnabled(False)
                self.output_buttons.append(button)
            bar.addWidget(button)
        self.status = QLabel("جاري تجهيز المعاينة…")
        self.status.setVisible(data is None)
        bar.addWidget(self.status)
        bar.addStretch()
        layout.addLayout(bar)
        self.view = QPdfView(self)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        layout.addWidget(self.view)
        if data is not None:
            self.set_pdf(data)

    def set_pdf(self, data: bytes, *, complete=True):
        """عرض الصفحة الأولية لا يسمح بحفظها أو إرسالها للطابعة."""
        document = QPdfDocument(self)
        buffer = QBuffer(document)
        buffer.setData(data)
        buffer.open(QIODevice.ReadOnly)
        document.load(buffer)
        if document.status() != QPdfDocument.Status.Ready or not document.pageCount():
            document.deleteLater()
            raise BusinessError("تعذّر فتح معاينة التقرير.")
        old = self.document
        self.document = document
        self.view.setDocument(document)
        old.deleteLater()
        self.is_building = not complete
        self.data = data if complete else None
        self.status.setText(f"عدد الصفحات {document.pageCount()}" if complete else "جاري تجهيز باقي الصفحات…")
        for button in self.output_buttons:
            button.setEnabled(complete)

    def output_allowed(self):
        return not self.is_building and bool(self.data)

    def save_pdf(self):
        if not self.output_allowed():
            return
        path, _ = QFileDialog.getSaveFileName(self, "حفظ PDF", self.title + ".pdf", "PDF (*.pdf)")
        if not path or not self.output_allowed():
            return
        output = QSaveFile(path if path.lower().endswith(".pdf") else path + ".pdf")
        if not output.open(QIODevice.WriteOnly) or output.write(self.data) != len(self.data):
            messages.warn(self, "تعذّر حفظ PDF", output.errorString())
            return
        if not self.output_allowed():
            output.cancelWriting()
            return
        if not output.commit():
            messages.warn(self, "تعذّر حفظ PDF", output.errorString())

    def print_report(self):
        if not self.output_allowed():
            return
        try:
            printer = QPrinter(QPrinter.HighResolution)
            configure_report_printer(printer)
            dialog = QPrintDialog(printer, self)
            dialog.setMinMax(1, self.document.pageCount())
            if dialog.exec() == QDialog.Accepted and self.output_allowed():
                print_document(self.document, printer)
        except Exception as exc:
            messages.show_error(self, "تعذّرت الطباعة", exc)
