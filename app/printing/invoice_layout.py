"""Shared landscape invoice tables. Wrap names, codes and units without repeating monetary cells."""
from functools import lru_cache

from app.printing.arial import LEFT, RIGHT, WIDTH, grid, text, wrap
from app.printing.landscape import CARRY_BG, END_BG, GREEN, INK, LINE, STOCK, WHITE, ZEBRA, Column, table_head
from app.printing.reports import box


class InvoiceTable:
    def __init__(self, pdf, fields):
        self.pdf = pdf
        self.keys = [key for key, *_ in fields]
        scale = WIDTH / sum(weight for _, _, weight, _ in fields)
        self.widths = [weight*scale for _, _, weight, _ in fields]
        self.columns = [Column(width, title, group, bg=CARRY_BG, fg=STOCK,
                               group_bg=GREEN if key in ("discount_pct", "line_discount", "header_discount", "source_invoice_no", "fx_rate") else STOCK)
                        for (key, title, _, group), width in zip(fields, self.widths)]
        self.lines = lru_cache(maxsize=4096)(lambda s, w: wrap(s, w-8, 10))

    def head(self, y):
        return table_head(self.pdf, y, self.columns, 41, 19, LINE)

    def fragments(self, values):
        wrapped = {k: self.lines(values[k], w) for k, w in zip(self.keys, self.widths)
                   if k in ("item_code", "item_name", "unit_name", "source_invoice_no")}
        count = max(map(len, wrapped.values()))
        for start in range(0, count, 9):
            chunk = {k: lines[start:start+9] for k, lines in wrapped.items()}
            yield start, chunk, max(25, 12*max(map(len, chunk.values()))+8), start+9 >= count

    def row(self, y, index, height, values, chunk):
        box(self.pdf, LEFT, y, WIDTH, height, ZEBRA if index % 2 else WHITE)
        x = RIGHT
        for key, w in zip(self.keys, self.widths):
            mid = x-w/2
            if key in chunk:
                lines = chunk[key]
                for j, line in enumerate(lines):
                    right = key == "item_name"
                    text(self.pdf, x-4 if right else mid, y-(height-12*len(lines))/2-9-12*j,
                         line, 10, INK, False, "right" if right else "center", w-6, prepared=True)
            elif key in values:
                total = key == "total_amount"
                if total or key in ("line_discount", "header_discount"):
                    box(self.pdf, x-w, y, w, height, END_BG if total else "#FFF5E4")
                text(self.pdf, mid, y-height/2-3.4, values[key], 9.6, GREEN if total else INK,
                     total, "center", w-5)
            x -= w
        grid(self.pdf, y, height, self.widths, LINE)
        return y-height


def signatures(pdf, y, labels):
    width = WIDTH/len(labels)
    for i, label in enumerate(labels):
        mid = RIGHT-(i+.5)*width
        box(pdf, mid-width*.42, y, width*.84, .7, LINE)
        text(pdf, mid, y-14, label, 10, STOCK, True, "center")
