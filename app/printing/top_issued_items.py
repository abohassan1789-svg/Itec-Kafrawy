"""أعلى الأصناف صرفاً بتصميم تقييم المخزون. صفحة جديدة وترتيب مستقل لكل وحدة."""
from concurrent.futures import CancelledError

from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text
from app.printing.header import CompanyLogo
from app.printing.landscape import (
    END_BG, GREEN, INK, LINE, STOCK, TABLE_TOP, WHITE, Column, ItemTable, cards, frame, table_head,
)
from app.printing.reports import box, render_report
from app.services.stock_ledger_service import fmt_qty

WEIGHTS = dict(rank=9, item=39, sale=12, issue=12, quantity=16, share=12)


class _IssuedUnit(ItemTable):
    TITLE = "أعلى الأصناف صرفاً"
    NAME_KEY = "item"
    EMPTY_TEXT = "مفيش صرف مطابق للاختيارات"
    HEAD = 28

    def layout(self, columns):
        self.keys = [k for k, _ in columns]
        weight = sum(WEIGHTS[k] for k in self.keys)
        self.widths = [WIDTH * WEIGHTS[k] / weight for k in self.keys]
        self.heads = [Column(w, title, bg=GREEN if key == "quantity" else STOCK)
                      for (key, title), w in zip(columns, self.widths)]
        self.tail = self.TOTAL + 36 if self.rows else 0

    def _header(self, page):
        scope = self.r["scope"]
        frame(self.pdf, self.logo, self.pdf.getPageNumber() - 1, title=self.TITLE, demo=self.demo,
              period=f"من  {scope['date_from']:%d/%m/%Y}   إلى  {scope['date_to']:%d/%m/%Y}",
              side=("ترتيب الكميات", "الوحدة الأساسية  •  " + self.r["unit"]),
              scope=self.scope, status="المنصرف قبل خصم المرتجعات")

    def _cards(self):
        r = self.r
        return cards(self.pdf, TABLE_TOP, (
            ("عدد الأصناف", [f"{r['count']:,}"], STOCK, WHITE),
            ("كمية البيع", [fmt_qty(r["sale"])], STOCK, WHITE),
            ("الصرف الوهمي", [fmt_qty(r["issue"])], STOCK, WHITE),
            ("إجمالي المنصرف", [fmt_qty(r["quantity"])], GREEN, END_BG)))

    def _head(self, y):
        return table_head(self.pdf, y, self.heads, self.HEAD, 0, LINE)

    def _cells(self, y, height, row, ink=None):
        for key, x, width in self._each():
            if key == "rank" and ink:
                continue
            v = row[key]
            strong = key == "quantity"
            if strong and not ink:
                box(self.pdf, x - width, y, width, height, END_BG)
            if key == "share":
                value = f"{v:.1%}"
            elif key == "rank":
                value = f"{v:,}"
            else:
                value = fmt_qty(v) if v or ink else "—"
            self._put(x, y, height, width, value, ink or (GREEN if strong else INK), bool(ink) or strong)

    def _tail(self, y):
        if not self.rows:
            return
        r = self.r
        shown = r["shown"]
        box(self.pdf, LEFT, y, WIDTH, self.TOTAL, END_BG)
        grid(self.pdf, y, self.TOTAL, [sum(self.widths[:2]), *self.widths[2:]], GREEN)
        text(self.pdf, RIGHT - 8, y - 14, "إجمالي المعروض", 11, GREEN, True)
        self._cells(y, self.TOTAL, shown, GREEN)
        y -= self.TOTAL + 8
        box(self.pdf, LEFT, y, WIDTH, 28, END_BG)
        parts = (f"المعروض  {len(self.rows):,} من {r['count']:,} صنف",
                 f"إجمالي الفترة  {fmt_qty(r['quantity'])} {r['unit']}",
                 f"المنصرف المعروض  {fmt_qty(shown['quantity'])} {r['unit']}",
                 f"نسبة المعروض  \u200e{shown['share']:.1%}\u200e")
        for i, label in enumerate(parts):
            self._put(RIGHT - i * WIDTH / 4, y, 28, WIDTH / 4, label, GREEN, True, 10.5)


def top_issued_items_pdf(result, company, shown_columns, *, scope, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    groups = result["groups"] or [dict(rows=[], count=0, unit="—", sale=0, issue=0, quantity=0)]

    def draw(pdf):
        for i, group in enumerate(groups):
            if cancelled and cancelled():
                raise CancelledError
            if i:
                pdf.showPage()
            data = dict(group, scope=result["scope"], totals=())
            _IssuedUnit(pdf, data, logo, shown_columns, scope, demo, cancelled).draw()

    return render_report(draw, len(result["rows"]), first_page=first_page, cancelled=cancelled,
                         initial_font=FONTS[0])
