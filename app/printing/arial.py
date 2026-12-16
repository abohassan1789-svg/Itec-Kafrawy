"""خط وحدود تقارير Arial بالعرض."""
from functools import lru_cache, partial

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from app.printing import reports
from app.printing.reports import W

FONTS = ("Arial", "Arial-Bold")
text = partial(reports.text, fonts=FONTS)
wrap = partial(reports.wrap, fonts=FONTS)
LEFT, RIGHT, WIDTH = 26, W - 26, W - 52
GREEN, DARK, LIGHT = "#137A38", "#0F6B30", "#E8F5EC"
INK, MUTED, GRID = "#111827", "#64748B", "#98AABD"
RED = "#B91C1C"


@lru_cache(maxsize=1)
def register():
    pdfmetrics.registerFont(TTFont(FONTS[0], "arial.ttf"))
    pdfmetrics.registerFont(TTFont(FONTS[1], "arialbd.ttf"))


def grid(pdf, top, height, widths, border=GRID):
    pdf.setStrokeColor(border)
    pdf.setLineWidth(.68)
    pdf.rect(LEFT, top - height, WIDTH, height, fill=0, stroke=1)
    x = RIGHT
    for width in widths[:-1]:
        x -= width
        pdf.line(x, top, x, top - height)


def panel(pdf, x, top, w, h, bg, border, radius=5):
    pdf.setFillColor(bg)
    pdf.setStrokeColor(border)
    pdf.setLineWidth(.85)
    pdf.roundRect(x, top - h, w, h, radius, stroke=1, fill=1)


def card_background(pdf, right, top, width, bar, bg):
    """خلفية بطاقة الملخص وشريطها الملوّن في كشف الطرف وتقرير المشتريات."""
    panel(pdf, right - width, top, width, 47, bg, "#E2E8F0", 7)
    pdf.saveState()
    clip = pdf.beginPath()
    clip.roundRect(right - width, top - 47, width, 47, 7)
    pdf.clipPath(clip, stroke=0)
    reports.box(pdf, right - width, top, width, 3, bar)
    pdf.restoreState()
