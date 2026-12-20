"""تنسيق PDF المشترك للتقارير. اتجاه الفواتير مستقل عنه."""

from __future__ import annotations

import unicodedata
from concurrent.futures import CancelledError
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from io import BytesIO

import arabic_reshaper
from bidi.algorithm import get_base_level, get_display
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

REPORT_SIZE = landscape(A4)
W, H = REPORT_SIZE
LEFT, RIGHT = 28, W - 28
WIDTH = RIGHT - LEFT
INK, MUTED, LINE = "#192d36", "#49606c", "#cfdadf"
NORMAL, BOLD = "Tahoma", "TahomaBold"


@lru_cache(maxsize=1)
def register_fonts():
    pdfmetrics.registerFont(TTFont(NORMAL, "tahoma.ttf"))
    pdfmetrics.registerFont(TTFont(BOLD, "tahomabd.ttf"))


def _shape(value, base_dir):
    clean = value.translate(dict.fromkeys(range(0x2066, 0x206A)))
    # استخدم علامات الاتجاه لترتيب الأكواد ثم احذفها عشان بعض الخطوط بترسمها كرموز.
    return get_display(arabic_reshaper.reshape(clean), base_dir=base_dir).replace("\u200e", "").replace("\u200f", "")


_shape_text = ContextVar("report_text_shaper", default=_shape)


@contextmanager
def cache_report_text():
    """ذاكرة مؤقتة محدودة لعملية طباعة واحدة، تُفرّغ عند النجاح أو الإلغاء."""
    cached = lru_cache(maxsize=8192)(_shape)
    token = _shape_text.set(cached)
    try:
        yield
    finally:
        _shape_text.reset(token)
        cached.cache_clear()


def visual(value, base_dir=None):
    return value if value.isascii() else _shape_text.get()(value, base_dir)


def wrap(value, width, size=10, bold=False, *, fonts=(NORMAL, BOLD)):
    """أسطر جاهزة للرسم. اتجاه الفقرة ثابت ولو سطر منها بدأ بكود لاتيني."""
    font = fonts[1 if bold else 0]

    def fits(s):
        return pdfmetrics.stringWidth(visual(s, direction), font, size) <= width

    lines = []
    for paragraph in str(value).splitlines() or [""]:
        direction = "R" if get_base_level(paragraph) else "L"
        words = paragraph.split()
        normalized = " ".join(words)
        if len(normalized) <= 160 and fits(normalized):
            lines.append(visual(normalized, direction))
            continue
        current = ""
        for word in words:
            candidate = f"{current} {word}" if current else word
            if fits(candidate):
                current = candidate
                continue
            if current:
                lines.append(visual(current, direction))
            if fits(word):
                current = word
                continue
            current = ""
            for ch in word:
                if current and not unicodedata.combining(ch) and not fits(current + ch):
                    lines.append(visual(current, direction))
                    current = ""
                current += ch
        lines.append(visual(current, direction))
    return lines


def text(pdf, x, y, value, size=9, color=INK, bold=False, align="right", max_width=None, prepared=False,
         *, fonts=(NORMAL, BOLD)):
    font = fonts[1 if bold else 0]
    shaped = value if prepared else visual(value)
    if max_width:
        length = pdfmetrics.stringWidth(shaped, font, size)
        if length > max_width:
            size *= max_width / length
    pdf.setFillColor(color)
    pdf.setFont(font, size)
    draw = {"right": pdf.drawRightString, "left": pdf.drawString, "center": pdf.drawCentredString}
    draw[align](x, y, shaped)


def box(pdf, x, top, width, height, color):
    pdf.setFillColor(color)
    pdf.rect(x, top - height, width, height, stroke=0, fill=1)


def grid_row(pdf, top, height, widths, *, dark=False):
    """حدود صف كامل بعد رسم الخلفية. كل خلية مدمجة بتاخد عرض واحد من اليمين."""
    bottom = top - height
    pdf.saveState()
    pdf.setStrokeColor("#bed9cd" if dark else "#8da49d")
    pdf.setLineWidth(.6)
    x = RIGHT
    for width in widths[:-1]:
        x -= width
        pdf.line(x, bottom, x, top)
    pdf.setStrokeColor("#78978a")
    pdf.setLineWidth(.75)
    pdf.line(LEFT, top, RIGHT, top)
    pdf.line(LEFT, bottom, RIGHT, bottom)
    pdf.setStrokeColor("#355f50")
    pdf.setLineWidth(1)
    pdf.line(LEFT, bottom, LEFT, top)
    pdf.line(RIGHT, bottom, RIGHT, top)
    if dark:
        pdf.line(LEFT, top, RIGHT, top)
        pdf.line(LEFT, bottom, RIGHT, bottom)
    pdf.restoreState()


class _FirstPageReady(Exception):
    """أول فاصل صفحة حقيقي في نفس مسار الرسم."""


class _ReportCanvas(Canvas):
    first_only = False

    def showPage(self):
        if self.first_only:
            raise _FirstPageReady
        super().showPage()


def render_report(draw, row_count, *, first_page=None, cancelled=None, initial_font=None):
    """ملف كامل ومعاينة مبكرة اختيارية بنفس الرسام وبيانات الطلب. لا استعلامات أو عناصر واجهة هنا."""
    from app.printing.batches import active, BatchCanvas
    store = active.get()
    if store is not None and first_page:
        with cache_report_text():
            store.total = row_count
            pdf = BatchCanvas(store, first_page, pagesize=REPORT_SIZE, initialFontName=initial_font, invariant=True)
            draw(pdf)
            return pdf.finish()
    first_only = first_page is not None and row_count > 20
    with cache_report_text():
        while True:
            if cancelled and cancelled():
                raise CancelledError
            stream = BytesIO()
            pdf = _ReportCanvas(stream, pagesize=REPORT_SIZE, initialFontName=initial_font, invariant=True)
            pdf.first_only = first_only
            try:
                draw(pdf)
            except _FirstPageReady:
                pdf.first_only = False
                pdf.save()
                first_page(stream.getvalue())
                first_only = False
                continue
            if cancelled and cancelled():
                raise CancelledError
            # save() يستدعي showPage حتى لو الكشف كله صفحة واحدة.
            pdf.first_only = False
            pdf.save()
            return stream.getvalue()
