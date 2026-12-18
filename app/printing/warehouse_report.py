"""طباعة تقرير المخزن بالنموذج ١ «الجدول الكامل»: الوارد أخضر والمنصرف أحمر والإجماليات لكل وحدة.

الصفوف والإجماليات من خدمة التقرير نفسها؛ هنا التنسيق بس.
"""
from collections import Counter
from concurrent.futures import CancelledError

from reportlab.lib.colors import toColor

from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text
from app.printing.header import CompanyLogo
from app.printing.landscape import (
    CARDS_HEIGHT, CLOSING_HEIGHT, DIM, END_BG, GREEN, INK, LINE, MUTED, OUT, PAD, STOCK, TABLE_TOP, TOTAL_BG, WHITE,
    ZEBRA, Column, ItemNames, frame, paginate, stock_cards, stock_closing, table_head,
)
from app.printing.reports import H, box, render_report
from app.services.stock_ledger_service import fmt_qty
from app.services.warehouse_report_service import INCOMING

TITLE = "تقرير المخزن"
IN_PALE, OUT_PALE, OPEN_BG = map(toColor, ("#E3F4EA", "#FBECEC", "#F1F5FA"))
HEAD, BAND, TOTAL = 40, 15, 20


class _WarehouseReport:
    def __init__(self, pdf, result, logo, columns, scope, demo, cancelled):
        self.pdf, self.r, self.logo, self.scope, self.demo, self.cancelled = pdf, result, logo, scope, demo, cancelled
        self.rows, self.totals = result["rows"], result["totals"]
        numbers = len(columns) - 2
        self.number = min(64, (WIDTH - 234) / max(1, numbers))
        widths = {"name": WIDTH - 44 - self.number * numbers, "unit": 44}
        self.columns = [(key, label, widths.get(key, self.number)) for key, label in columns]
        self.counts = Counter(r["unit"] for r in self.rows)
        self.names = ItemNames(self.rows, self.columns[0][2])
        self.tail = TOTAL * len(self.totals) + CLOSING_HEIGHT
        pdf.setTitle(TITLE)

    def _height(self, index):
        return self.names.height(index) if self.rows else 30

    def _head(self, y):
        heads = []
        for key, label, width in self.columns:
            if key in ("name", "unit", "opening", "ending"):
                title = {"name": "الصنف", "unit": "الوحدة", "opening": "أول\nالمدة", "ending": "آخر\nالمدة"}[key]
                heads.append(Column(width, title, bg=GREEN if key == "ending" else STOCK))
                continue
            incoming = key in INCOMING
            title = "افتتاحي\nداخل الفترة" if key == "opening_stock" else label.replace(" ", "\n", 1)
            heads.append(Column(width, title, "الوارد" if incoming else "المنصرف", IN_PALE if incoming else OUT_PALE,
                                GREEN if incoming else OUT, GREEN if incoming else OUT))
        return table_head(self.pdf, y, heads, HEAD, BAND, "#B8C4CF")

    def _cells(self, y, height, values, ink=None):
        """القيم من غير اسم الصنف. ink لون ثابت لسطور الإجمالي."""
        x = RIGHT - self.columns[0][2]
        middle = y - height / 2 - 3.4
        for key, _, width in self.columns[1:]:
            value = values[key]
            if key == "unit":
                text(self.pdf, x - width / 2, middle, value, 9.4, ink or INK, ink is not None, "center",
                     max_width=width - 4)
            else:
                if ink is None and key in ("opening", "ending"):
                    box(self.pdf, x - width, y, width, height, OPEN_BG if key == "opening" else END_BG)
                color = ink or (GREEN if key == "ending" else INK if key == "opening" else
                                DIM if not value else GREEN if key in INCOMING else OUT)
                bold = ink is not None or key in ("opening", "ending")
                shown = fmt_qty(value) if value or key in ("opening", "ending") else "—"
                text(self.pdf, x - width / 2, middle, shown, 9.6, color, bold, "center", max_width=width - 2 * PAD)
            x -= width

    def _row(self, y, index):
        if self.cancelled and self.cancelled():
            raise CancelledError
        height = self._height(index)
        box(self.pdf, LEFT, y, WIDTH, height, ZEBRA if index % 2 else WHITE)
        self.names.draw(self.pdf, y, index, height)
        self._cells(y, height, self.rows[index])
        grid(self.pdf, y, height, [w for *_, w in self.columns], LINE)
        return y - height

    def _header(self, page):
        scope = self.r["scope"]
        units = len(self.totals)
        frame(self.pdf, self.logo, page, title=TITLE, demo=self.demo,
              period=f"من {scope['start']:%d/%m/%Y}  إلى  {scope['end']:%d/%m/%Y}",
              side=("إجماليات الحركة", "الكميات بالوحدة الأساسية"), scope=self.scope,
              status=f"{len(self.rows)} صنف  •  " + ("وحدة واحدة" if units < 2 else f"{units} وحدات"),
              note="الأرصدة: أول المدة + الوارد − المنصرف = آخر المدة")

    def _tail(self, y):
        widths = [w for *_, w in self.columns]
        for total in self.totals:
            box(self.pdf, LEFT, y, WIDTH, TOTAL, TOTAL_BG)
            text(self.pdf, RIGHT - PAD - 2, y - TOTAL / 2 - 3.5, f"الإجمالي  •  {self.counts[total['unit']]} صنف",
                 10, WHITE, True, max_width=widths[0] - 10)
            self._cells(y, TOTAL, total, WHITE)
            grid(self.pdf, y, TOTAL, widths, TOTAL_BG)
            y -= TOTAL
        stock_closing(self.pdf, y, self.r["balanced"], self.totals)

    def draw(self):
        # التقرير الفاضي سطر رسالة واحد بارتفاع 30.
        pages = paginate(self._height, len(self.rows) or 1, TABLE_TOP + CARDS_HEIGHT + HEAD, TABLE_TOP + HEAD,
                         tail=self.tail)
        for page, (start, end, last) in enumerate(pages):
            if page:
                self.pdf.showPage()
            self._header(page)
            y = self._head(H - (stock_cards(self.pdf, self.totals) if not page else TABLE_TOP))
            if not self.rows:
                grid(self.pdf, y, 30, [WIDTH], LINE)
                text(self.pdf, LEFT + WIDTH / 2, y - 19, "مفيش أرصدة أو حركات مطابقة للاختيارات", 11, MUTED,
                     False, "center")
                y -= 30
            for index in range(start, min(end, len(self.rows))):
                y = self._row(y, index)
            if last:
                self._tail(y)


def warehouse_report_pdf(result, company, shown_columns, *, scope, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        _WarehouseReport(pdf, result, logo, shown_columns, scope, demo, cancelled).draw()

    return render_report(draw, len(result["rows"]), first_page=first_page, cancelled=cancelled,
                         initial_font=FONTS[0])
