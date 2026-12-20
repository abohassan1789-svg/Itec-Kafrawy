"""Independent PDF chunks for the active background preview, never shared between jobs."""
from concurrent.futures import CancelledError
from contextvars import ContextVar
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase.ttfonts import TTFont

from app.printing.pdf_resources import compact_resources

active = ContextVar("print_batches", default=None)


def tracked(rows, total=None):
    """Count a logical row once, only after its last fragment has been drawn."""
    store = active.get()
    if store is None:
        yield from rows
        return
    if total is not None:
        store.total = total
    for row in rows:
        yield row
        store.done += 1


class BatchStore:
    # First page immediately, then small chunks to bound memory and printer jobs.
    size = 16
    combine_limit = 64

    def __init__(self, notify, cancelled):
        self.temp = TemporaryDirectory(prefix="itec-print-", ignore_cleanup_errors=True)
        self.notify = notify
        self.cancelled = cancelled
        self.pages = 0
        self.parts = []
        self.done = self.total = 0

    def publish(self, data, count, first_page, final):
        if self.cancelled():
            raise CancelledError
        path = Path(self.temp.name) / f"{self.pages + 1}.pdf"
        path.write_bytes(data)
        self.parts.append((path, count))
        self.pages += count
        self.notify(path, count, self.done, self.total)
        if len(self.parts) == 1 and not final:
            first_page(data)

    def combine(self, target=None):
        import pymupdf
        with pymupdf.open() as result:
            for path, count in self.parts:
                if self.cancelled():
                    raise CancelledError
                with pymupdf.open(path) as src:
                    if len(src) != count:
                        raise ValueError("عدد صفحات الدفعة غير مطابق")
                    if not len(result):
                        result.set_metadata(src.metadata)
                    result.insert_pdf(src)
            compact_resources(result, self.cancelled)
            options = dict(garbage=1, deflate=True, use_objstms=1)
            if target is None:
                return result.tobytes(**options)
            result.save(target, **options)


class BatchCanvas:
    """The renderer keeps its account, running balance and global page number across files."""
    def __init__(self, store, first_page, **options):
        self.store, self.first_page, self.options = store, first_page, options
        self.title = ""
        self.alphabets = {}
        self._start()

    def _start(self):
        self.stream = BytesIO()
        self.canvas = Canvas(self.stream, **self.options)
        self.canvas.setTitle(self.title)
        # Preserve character-code order within this report. Each file still embeds
        # its own usable subset, even when later pages introduce new letters.
        for font, alphabet in self.alphabets.items():
            font.splitString(alphabet, self.canvas._doc)
        self.count = 0

    def __getattr__(self, key):
        return getattr(self.canvas, key)

    def setTitle(self, title):
        self.title = title
        self.canvas.setTitle(title)

    def getPageNumber(self):
        return self.store.pages + self.count + 1

    def showPage(self):
        if self.store.cancelled():
            raise CancelledError
        self.canvas.showPage()
        self.count += 1
        if not self.store.pages or self.count >= self.store.size:
            self._flush(False)
            self._start()

    def _flush(self, final):
        if not final:
            doc = self.canvas._doc
            for font in doc.delayedFonts:
                if isinstance(font, TTFont):
                    self.alphabets[font] = "".join(map(chr, font.state[doc].assignments))
        self.canvas.save()
        data = self.stream.getvalue()
        self.store.publish(data, self.count, self.first_page, final)
        return data

    def finish(self):
        self.count += 1
        self.store.done = self.store.total
        data = self._flush(True)
        if len(self.store.parts) == 1:
            return data
        if self.store.pages <= self.store.combine_limit:
            return self.store.combine()
        return b""  # large jobs stay on disk, save only on request
