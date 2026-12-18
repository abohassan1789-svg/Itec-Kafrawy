"""طباعة تقرير المخزن بالنموذج ١ «الجدول الكامل»: الوارد أخضر والمنصرف أحمر والإجماليات لكل وحدة.

الصفوف والإجماليات من خدمة التقرير نفسها؛ هنا التنسيق بس.
"""
from reportlab.lib.colors import toColor

from app.printing.arial import WIDTH
from app.printing.landscape import (
    DIM, END_BG, GREEN, INK, OUT, STOCK, Column, ItemTable, frame, render, stock_cards, stock_closing, table_head,
)
from app.printing.reports import box
from app.services.stock_ledger_service import fmt_qty
from app.services.warehouse_report_service import INCOMING

IN_PALE, OUT_PALE, OPEN_BG = map(toColor, ("#E3F4EA", "#FBECEC", "#F1F5FA"))
BAND = 15


class _WarehouseReport(ItemTable):
    TITLE = "تقرير المخزن"
    EMPTY_TEXT = "مفيش أرصدة أو حركات مطابقة للاختيارات"

    def layout(self, columns):
        numbers = len(columns) - 2
        number = min(64, (WIDTH - 234) / max(1, numbers))
        widths = {"name": WIDTH - 44 - number * numbers, "unit": 44}
        self.labels = dict(columns)
        self.keys = [key for key, _ in columns]
        self.widths = [widths.get(key, number) for key in self.keys]

    def _head(self, y):
        heads = []
        for key, width in zip(self.keys, self.widths):
            if key in ("name", "unit", "opening", "ending"):
                title = {"name": "الصنف", "unit": "الوحدة", "opening": "أول\nالمدة", "ending": "آخر\nالمدة"}[key]
                heads.append(Column(width, title, bg=GREEN if key == "ending" else STOCK))
                continue
            incoming = key in INCOMING
            title = "افتتاحي\nداخل الفترة" if key == "opening_stock" else self.labels[key].replace(" ", "\n", 1)
            heads.append(Column(width, title, "الوارد" if incoming else "المنصرف", IN_PALE if incoming else OUT_PALE,
                                GREEN if incoming else OUT, GREEN if incoming else OUT))
        return table_head(self.pdf, y, heads, self.HEAD, BAND, "#B8C4CF")

    def _cells(self, y, height, values, ink=None):
        for key, x, width in self._each():
            value = values[key]
            if key == "unit":
                self._put(x, y, height, width, value, ink or INK, ink is not None, 9.4)
                continue
            if ink is None and key in ("opening", "ending"):
                box(self.pdf, x - width, y, width, height, OPEN_BG if key == "opening" else END_BG)
            color = ink or (GREEN if key == "ending" else INK if key == "opening" else
                            DIM if not value else GREEN if key in INCOMING else OUT)
            shown = fmt_qty(value) if value or key in ("opening", "ending") else "—"
            self._put(x, y, height, width, shown, color, ink is not None or key in ("opening", "ending"))

    def _cards(self):
        return stock_cards(self.pdf, self.totals)

    def _header(self, page):
        scope = self.r["scope"]
        units = len(self.totals)
        frame(self.pdf, self.logo, page, title=self.TITLE, demo=self.demo,
              period=f"من {scope['start']:%d/%m/%Y}  إلى  {scope['end']:%d/%m/%Y}",
              side=("إجماليات الحركة", "الكميات بالوحدة الأساسية"), scope=self.scope,
              status=f"{len(self.rows)} صنف  •  " + ("وحدة واحدة" if units < 2 else f"{units} وحدات"),
              note="الأرصدة: أول المدة + الوارد − المنصرف = آخر المدة")

    def _closing(self, y):
        stock_closing(self.pdf, y, self.r["balanced"], self.totals)


def warehouse_report_pdf(result, company, shown_columns, **options):
    return render(_WarehouseReport, result, company, shown_columns, **options)
