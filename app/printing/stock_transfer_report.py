"""طباعة حركة التحويلات بين المخازن · النموذج الأول «تفاصيل الحركة»: سطر لكل صنف محوّل زي الشاشة.

الصفوف والإجماليات والعدّادات من خدمة التقرير نفسها (كل السطور)؛ هنا التنسيق بس. الخلفية بتتبادل مع كل تحويل
جديد عشان سطور المستند الواحد تبان مع بعض.
"""
from reportlab.lib.colors import toColor

from app.printing.arial import WIDTH
from app.printing.landscape import (
    END_BG, GREEN, INK, STOCK, TABLE_TOP, WHITE, Column, ItemTable, cards, closing, frame, render, table_head,
)
from app.printing.reports import box
from app.services.stock_ledger_service import fmt_qty
from app.services.stock_transfer_report_service import ROUTES

# الأوزان النسبية زي النموذج، وبتتقسم على العرض حسب الأعمدة الظاهرة.
WEIGHTS = dict(transfer_date=9, transfer_no=11, from_name=14, from_kind=7.5, to_name=14, to_kind=7.5,
               item=28, unit=7, base_qty=10)
HEADS = dict(transfer_date="التاريخ", transfer_no="رقم\nالتحويل", from_name="من مخزن", from_kind="نوع\nالمرسل",
             to_name="إلى مخزن", to_kind="نوع\nالمستلم", item="كود الصنف / الاسم", unit="الوحدة", base_qty="الكمية")
DOC, LINES, ALT = map(toColor, ("#1559A2", "#A66316", "#F6F8FA"))
NOTE = "كل كمية محسوبة مرة واحدة بالوحدة الأساسية"


class _StockTransfers(ItemTable):
    TITLE = "حركة التحويلات بين المخازن"
    NAME_KEY = "item"
    EMPTY_TEXT = "مفيش تحويلات مطابقة للاختيارات"

    def layout(self, columns):
        self.keys = [key for key, _ in columns if key in WEIGHTS]
        total = sum(WEIGHTS[k] for k in self.keys)
        self.widths = [WIDTH * WEIGHTS[k] / total for k in self.keys]
        # التبادل مع كل تحويل جديد، مش مع كل سطر.
        self.alt, flip, last = [], True, None
        for row in self.rows:
            if row["id"] != last:
                flip, last = not flip, row["id"]
            self.alt.append(flip)

    def _shade(self, index):
        return ALT if self.alt[index] else WHITE

    def _label_span(self):
        return self.keys.index("unit")

    def _total_label(self, total, first):
        return f"الإجمالي  •  {self.r['documents']:,} تحويل" if first else ""

    def _head(self, y):
        heads = [Column(w, HEADS[k], bg=GREEN if k == "base_qty" else STOCK) for k, w in zip(self.keys, self.widths)]
        return table_head(self.pdf, y, heads, self.HEAD, 15, "#B8C4CF")

    def _cells(self, y, height, row, ink=None):
        total = ink is not None
        for key, x, width in self._each():
            if key == "base_qty":
                if not total:
                    box(self.pdf, x - width, y, width, height, END_BG)
                self._put(x, y, height, width, fmt_qty(row["base_qty"]), ink or GREEN, True)
            elif key == "unit":
                self._put(x, y, height, width, row["unit"], ink or INK, total, 9.4)
            elif total:
                continue
            elif key == "transfer_date":
                self._put(x, y, height, width, f"{row['transfer_date']:%d/%m/%Y}", INK)
            elif key == "transfer_no":
                self._put(x, y, height, width, row["transfer_no"], DOC, True)
            else:
                self._put(x, y, height, width, row[key], INK, size=9.4 if key.endswith("kind") else 9.6)

    def _cards(self):
        res = self.r
        amounts = [f"{fmt_qty(t['base_qty'])}  {t['unit']}" for t in self.totals] or ["—"]
        return cards(self.pdf, TABLE_TOP, (
            ("عدد التحويلات", [f"{res['documents']:,}  تحويل"], STOCK, WHITE),
            ("عدد الأصناف", [f"{res['items']:,}  صنف"], GREEN, WHITE),
            ("سطور التحويل", [f"{res['count']:,}  سطر"], LINES, WHITE),
            ("إجمالي الكمية المحوّلة", amounts, GREEN, END_BG)))

    def _header(self, page):
        res, scope = self.r, self.r["scope"]
        frame(self.pdf, self.logo, page, title=self.TITLE, demo=self.demo,
              period=f"من  {scope['date_from']:%d/%m/%Y}   إلى  {scope['date_to']:%d/%m/%Y}",
              side=("تفاصيل الأصناف المحوّلة", "الكميات بالوحدة الأساسية"), scope=self.scope, note=NOTE,
              status=f"{res['documents']:,} تحويل  •  {res['count']:,} سطر")

    def _closing(self, y):
        routes = self.r["routes"]
        ok = sum(routes.values()) == self.r["documents"]
        message = NOTE if ok else "عدد التحويلات حسب النوع مش مطابق للإجمالي — حدّث التقرير"
        parts = [f"{name}  {routes[key]:,}" for key, name in ROUTES.items()]
        closing(self.pdf, y, ok, message, parts, ("أمين المخزن", "مراجعة", "اعتماد"))


def stock_transfer_report_pdf(result, company, shown_columns, **options):
    return render(_StockTransfers, result, company, shown_columns, **options)
