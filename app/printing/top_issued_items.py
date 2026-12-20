"""أعلى الأصناف صرفاً · ترتيب الكميات لكل وحدة."""
from app.printing.landscape import END_BG, GREEN, STOCK, TABLE_TOP, WHITE, cards, frame
from app.printing.ranked_stock import RankedUnit, ranked_pdf
from app.services.stock_ledger_service import fmt_qty


class _IssuedUnit(RankedUnit):
    TITLE = "أعلى الأصناف صرفاً"
    EMPTY_TEXT = "مفيش صرف مطابق للاختيارات"
    EMPTY_VALUES = dict(sale=0, issue=0)
    TOTAL_LABEL = "إجمالي الفترة"
    SHOWN_LABEL = "المنصرف المعروض"
    WEIGHTS = dict(rank=9, item=39, sale=12, issue=12, quantity=16, share=12)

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


def top_issued_items_pdf(result, company, shown_columns, **options):
    return ranked_pdf(_IssuedUnit, result, company, shown_columns, **options)
