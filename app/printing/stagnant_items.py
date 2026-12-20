"""الأصناف الراكدة · نفس تصميم أعلى الأصناف صرفاً مع حماية قيمة المخزون."""
from app.printing.landscape import END_BG, GREEN, STOCK, TABLE_TOP, WHITE, cards, frame
from app.printing.ranked_stock import RankedUnit, ranked_pdf
from app.services.stock_ledger_service import fmt_qty


class _StagnantUnit(RankedUnit):
    TITLE = "الأصناف الراكدة"
    EMPTY_TEXT = "مفيش أصناف راكدة بالشروط دي"
    EMPTY_VALUES = dict(never=0, value=0)
    TOTAL_LABEL = "الكمية الراكدة"
    SHOWN_LABEL = "الرصيد المعروض"
    WEIGHTS = dict(rank=8, item=31, last_issue=11, since=11, days=9, quantity=11, value=15, share=9)

    def _header(self, page):
        scope = self.r["scope"]
        frame(self.pdf, self.logo, self.pdf.getPageNumber() - 1, title=self.TITLE, demo=self.demo,
              period=f"الرصيد في  {scope['date_to']:%d/%m/%Y}",
              side=("ترتيب أيام الركود", "الوحدة الأساسية  •  " + self.r["unit"]),
              scope=self.scope, status=f"بدون صرف لمدة {scope['days']:,} يوم أو أكثر")

    def _cards(self):
        r = self.r
        items = [
            ("الأصناف الراكدة", [f"{r['count']:,}"], STOCK, WHITE),
            ("لم تُصرف من قبل", [f"{r['never']:,}"], STOCK, WHITE),
            ("الكمية الراكدة", [fmt_qty(r["quantity"])], STOCK, WHITE),
        ]
        if "value" in self.keys:
            items.append(("قيمة الراكد بالجنيه", [f"{r['value']:,.2f}"], GREEN, END_BG))
        else:
            items[-1] = ("الكمية الراكدة", [fmt_qty(r["quantity"])], GREEN, END_BG)
        return cards(self.pdf, TABLE_TOP, items)


def stagnant_items_pdf(result, company, shown_columns, **options):
    columns = [(key, title) for key, title in shown_columns if key != "value" or result["show_cost"]]
    return ranked_pdf(_StagnantUnit, result, company, columns, **options)
