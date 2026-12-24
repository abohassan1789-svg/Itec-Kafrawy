"""تقييم المخزون · تفاصيل التقييم ومطابقة الشركة في آخر صفحة."""
from concurrent.futures import CancelledError

from app.printing.arial import LEFT, RIGHT, WIDTH, grid, text
from app.printing.landscape import (
    END_BG, GREEN, INK, LINE, PALE_RED, RED, STOCK, TABLE_TOP, WHITE,
    Column, ItemTable, cards, frame, page_number, render, table_head,
)
from app.printing.reports import H, box
from app.services.stock_ledger_service import fmt_qty
from app.services.stock_valuation_service import MATCH_STATES, gap_state

WEIGHTS = dict(item=30, warehouse=16, kind=9, unit=8, qty=10, cost=12, value=15)


class _Valuation(ItemTable):
    TITLE = "تقييم المخزون"
    NAME_KEY = "item"
    EMPTY_TEXT = "مفيش أرصدة مطابقة للاختيارات"
    HEAD = 28
    FORM_LIMIT = 512  # حد مستقل لكل ملف، حتى لو تنوعت الأسماء وارتفاعات السطور.

    def layout(self, columns):
        self.forms = {}
        self.reuse = len(self.rows) >= 200 and self.FORM_LIMIT > 0
        self.keys = [key for key, _ in columns]
        weight = sum(WEIGHTS[key] for key in self.keys)
        self.widths = [WIDTH * WEIGHTS[key] / weight for key in self.keys]
        self.heads = [Column(width, title, bg=GREEN if key == "value" else STOCK)
                      for (key, title), width in zip(columns, self.widths)]
        self.tail = self.TOTAL + (36 if self.r["accounts"] is not None else 0)

    def _header(self, page):
        # المعاينة الأولى مستقلة. الصفحات التالية تشترك في الرأس والعناوين فقط.
        if self.forms and not self.pdf.hasForm("ValuationRow0"):
            self.forms.clear()
        self.repeat_header = self.reuse and page > 0
        if self.repeat_header:
            if not self.pdf.hasForm("ValuationHeader"):
                self.pdf.beginForm("ValuationHeader")
                self._frame(None)
                self._titles(H - TABLE_TOP)
                self.pdf.endForm()
            self.pdf.doForm("ValuationHeader")
            page_number(self.pdf, page)
        else:
            self._frame(page)

    def _frame(self, page):
        day = self.r["scope"]["date_to"]
        frame(self.pdf, self.logo, page, title=self.TITLE, demo=self.demo,
              period=f"حتى نهاية يوم  {day:%d/%m/%Y}", side=("تفاصيل التقييم", "القيم بالجنيه المصري"),
              scope=self.scope, status="الكمية × سعر التكلفة")

    def _cards(self):
        r = self.r
        return cards(self.pdf, TABLE_TOP, (
            ("عدد الأصناف", [f"{r['count']:,}"], STOCK, WHITE),
            ("قيمة فاتورة", [f"{r['invoice']:,.2f}"], STOCK, WHITE),
            ("قيمة بيان", [f"{r['statement']:,.2f}"], STOCK, WHITE),
            ("إجمالي التقييم بالجنيه", [f"{r['value']:,.2f}"], GREEN, END_BG)))

    def _head(self, y):
        return y - self.HEAD if self.repeat_header else self._titles(y)

    def _titles(self, y):
        return table_head(self.pdf, y, self.heads, self.HEAD, 0, LINE)

    def _row(self, y, index):
        # خزّن الخلفية والحدود والنصوص المتكررة داخل نفس ملف PDF فقط.
        # الكود والاسم والكميات والتكلفة والقيمة بتترسم من بيانات كل سطر.
        if not self.reuse:
            return super()._row(y, index)
        if self.cancelled and self.cancelled():
            raise CancelledError
        row = self.rows[index]
        height = self._height(index)
        key = (y, height, index % 2, row["warehouse"], row["kind"], row["unit"])
        name = self.forms.get(key)
        if name is None:
            if len(self.forms) >= self.FORM_LIMIT:
                return super()._row(y, index)
            name = f"ValuationRow{len(self.forms)}"
            self.forms[key] = name
            self.pdf.beginForm(name)
            box(self.pdf, LEFT, y, WIDTH, height, self._shade(index))
            self._cells(y, height, row, static=True)
            grid(self.pdf, y, height, self.widths, LINE)
            self.pdf.endForm()
        self.pdf.doForm(name)
        self.names.draw(self.pdf, y, index, height, self.name_right)
        self._cells(y, height, row, static=False)
        return y - height

    def _cells(self, y, height, row, ink=None, *, static=None):
        for key, x, width in self._each():
            v = row[key]
            strong = key == "value"
            if strong and static is not False:
                box(self.pdf, x - width, y, width, height, END_BG)
            numeric = key in ("qty", "cost", "value")
            if static is not None and static == numeric:
                continue
            color = GREEN if strong else INK
            if numeric:
                if v < 0:
                    color = RED
                v = fmt_qty(v) if key == "qty" or (key == "cost" and v != round(v, 2)) else f"{v:,.2f}"
            self._put(x, y, height, width, v, color, strong)

    def _tail(self, y):
        r = self.r
        width = self.widths[-1]
        box(self.pdf, LEFT, y, WIDTH, self.TOTAL, END_BG)
        grid(self.pdf, y, self.TOTAL, [WIDTH - width, width], GREEN)
        text(self.pdf, RIGHT - 8, y - 14, "إجمالي التقييم", 11, GREEN, True)
        self._put(LEFT + width, y, self.TOTAL, width, f"{r['value']:,.2f}", GREEN, True, 11)
        if r["accounts"] is None:
            return
        y -= self.TOTAL + 8
        gap = r["gap"]
        state = gap_state(gap)
        color, bg = {"gap": (RED, PALE_RED), "rounding": (INK, "#F1F5F9")}.get(state, (GREEN, END_BG))
        box(self.pdf, LEFT, y, WIDTH, 28, bg)
        parts = (("مطابقة دفتر الأستاذ", .19), (f"تقييم المخزون   {r['value']:,.2f}", .24),
                 (f"رصيد حساب المخزون   {r['accounts']:,.2f}", .28), (f"الفرق   {gap:,.2f}", .18),
                 (MATCH_STATES[state], .11))
        x = RIGHT
        for label, fraction in parts:
            self._put(x, y, 28, WIDTH * fraction, label, color, True, 10.5)
            x -= WIDTH * fraction


def stock_valuation_pdf(result, company, shown_columns, **options):
    # إجمالي نقدي واحد بدل إجماليات الكميات لكل وحدة.
    return render(_Valuation, dict(result, totals=()), company, shown_columns, **options)
