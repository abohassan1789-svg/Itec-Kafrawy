"""طباعة أرصدة الأصناف في كل المخازن بالنموذج ٢ «جدول المخازن»: عمود لكل مخزن تحت «الحقيقية» و«الوهمية».

الصفوف والإجماليات والأجزاء من خدمة التقرير نفسها؛ هنا التنسيق بس. «توزيع الكمية» في ⚙ الأعمدة بيبقى أعمدة المخازن.
"""
from concurrent.futures import CancelledError

from reportlab.lib.colors import toColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text
from app.printing.header import CompanyLogo
from app.printing.landscape import (
    CARDS_HEIGHT, CLOSING_HEIGHT, DIM, END_BG, GREEN, INK, LINE, MUTED, PAD, RED, STOCK, TABLE_TOP, TOTAL_BG, WHITE,
    ZEBRA, Column, ItemNames, cards, closing, frame, paginate, table_head,
)
from app.printing.reports import H, box, render_report
from app.services.stock_ledger_service import fmt_qty

TITLE = "أرصدة الأصناف في كل المخازن"
VIRTUAL, REAL_PALE, VIRTUAL_PALE = map(toColor, ("#996018", "#E3F4EA", "#F6ECDD"))
HEAD, BAND, TOTAL, EMPTY = 40, 15, 20, 30
# عرض الأعمدة الثابتة بالنقطة · عمود المخزن بيصغر لو المخازن كتير · الصنف بياخد الباقي.
FIXED = dict(unit=44, largest=100, percent=48, ending=72)
STORE, NAME = 76, 200


def two_lines(name, width, size=9.6):
    """اسم المخزن في رأس عموده: سطر واحد لو داخل، وإلا سطرين مقسومين عند أقرب مسافة للنص."""
    words = name.split()
    if len(words) < 2 or stringWidth(name, FONTS[1], size) <= width:
        return name
    cut = min(range(1, len(words)), key=lambda n: max(stringWidth(" ".join(words[:n]), FONTS[1], size),
                                                       stringWidth(" ".join(words[n:]), FONTS[1], size)))
    return " ".join(words[:cut]) + "\n" + " ".join(words[cut:])


class _Balances:
    def __init__(self, pdf, result, logo, columns, scope, demo, cancelled):
        self.pdf, self.r, self.logo, self.scope, self.demo, self.cancelled = pdf, result, logo, scope, demo, cancelled
        self.rows, self.totals, self.warehouses = result["rows"], result["totals"], result["warehouses"]
        keys = [key for key, _ in columns]
        stores = self.warehouses if "distribution" in keys else []
        fixed = sum(FIXED[k] for k in keys if k in FIXED)
        store = min(STORE, (WIDTH - NAME - fixed) / len(stores)) if stores else 0
        # الأعمدة من اليمين: (المفتاح، العرض). المخزن مفتاحه الـ id بتاعه.
        self.columns = []
        for key in keys:
            if key == "distribution":
                self.columns += [(w["id"], store) for w in stores]
            elif key != "name":
                self.columns.append((key, FIXED[key]))
        self.columns.insert(0, ("name", WIDTH - fixed - store * len(stores)))
        self.widths = [w for _, w in self.columns]
        self.names = ItemNames(self.rows, self.widths[0])
        self.counts = {t["unit"]: 0 for t in self.totals}
        for row in self.rows:
            self.counts[row["unit"]] += 1
        self.tail = TOTAL * len(self.totals) + CLOSING_HEIGHT
        pdf.setTitle(TITLE)

    def _height(self, index):
        return self.names.height(index) if self.rows else EMPTY

    def _head(self, y):
        heads = []
        for key, width in self.columns:
            if isinstance(key, int):
                w = next(w for w in self.warehouses if w["id"] == key)
                virtual = w["is_virtual"]
                group = "المخازن الوهمية" if virtual else "المخازن الحقيقية"
                heads.append(Column(width, two_lines(w["name"], width - 6), group,
                                    VIRTUAL_PALE if virtual else REAL_PALE, VIRTUAL if virtual else GREEN,
                                    VIRTUAL if virtual else GREEN))
                continue
            title = dict(name="الصنف", unit="الوحدة", largest="أكبر رصيد في", percent="نسبته", ending="الإجمالي")[key]
            heads.append(Column(width, title, bg=GREEN if key == "ending" else STOCK))
        return table_head(self.pdf, y, heads, HEAD, BAND, "#B8C4CF")

    def _cells(self, y, height, row, ink=None):
        """كل الخلايا بعد الصنف. ink لون ثابت لسطور الإجمالي."""
        x = RIGHT - self.widths[0]
        middle = y - height / 2 - 3.4
        total = ink is not None
        for key, width in self.columns[1:]:
            center = x - width / 2
            if key == "unit":
                text(self.pdf, center, middle, row["unit"], 9.4, ink or INK, total, "center", max_width=width - 4)
            elif key == "largest" and not total:
                text(self.pdf, center, middle, row["largest"] or "—", 9.4, INK if row["largest"] else DIM, False,
                     "center", max_width=width - 2 * PAD)
            elif key == "percent" and not total:
                value = row["percent"]
                text(self.pdf, center, middle, f"{value:.1f}%" if value is not None else "—", 9.6,
                     INK if value is not None else DIM, False, "center", max_width=width - 2 * PAD)
            elif key == "ending" or isinstance(key, int):
                value = row["ending"] if key == "ending" else row["parts"].get(key, {}).get("ending", 0)
                if key == "ending" and not total:
                    box(self.pdf, x - width, y, width, height, END_BG)
                color = ink or (RED if value < 0 else GREEN if key == "ending" else INK if value else DIM)
                shown = fmt_qty(value) if value or key == "ending" else "—"
                text(self.pdf, center, middle, shown, 9.6, color, total or key == "ending", "center",
                     max_width=width - 2 * PAD)
            x -= width

    def _row(self, y, index):
        if self.cancelled and self.cancelled():
            raise CancelledError
        height = self._height(index)
        box(self.pdf, LEFT, y, WIDTH, height, ZEBRA if index % 2 else WHITE)
        self.names.draw(self.pdf, y, index, height)
        self._cells(y, height, self.rows[index])
        grid(self.pdf, y, height, self.widths, LINE)
        return y - height

    def _cards(self):
        def values(key):
            return [f"{fmt_qty(t[key])}  {t['unit']}" for t in self.totals] or ["—"]
        count = [f"{len(self.rows):,}  صنف"]
        zero = sum(1 for r in self.rows if not r["ending"])
        if zero:
            count.append(f"{zero:,}  رصيده صفر")
        return cards(self.pdf, TABLE_TOP, (
            ("عدد الأصناف", count, STOCK, WHITE),
            ("المخازن الحقيقية", values("real"), GREEN, WHITE),
            ("المخازن الوهمية", values("virtual"), VIRTUAL, WHITE),
            ("إجمالي الأرصدة", values("ending"), GREEN, END_BG)))

    def _header(self, page):
        units = len(self.totals)
        frame(self.pdf, self.logo, page, title=TITLE, demo=self.demo,
              period=f"الرصيد في  {self.r['scope']['end']:%d/%m/%Y}",
              side=("رصيد كل مخزن", "الكميات بالوحدة الأساسية"), scope=self.scope,
              status=f"{len(self.rows):,} صنف  •  " + ("وحدة واحدة" if units < 2 else f"{units} وحدات"),
              note="الإجمالي = المخازن الحقيقية + المخازن الوهمية")

    def _tail(self, y):
        for total in self.totals:
            box(self.pdf, LEFT, y, WIDTH, TOTAL, TOTAL_BG)
            text(self.pdf, RIGHT - PAD - 2, y - TOTAL / 2 - 3.5, f"الإجمالي  •  {self.counts[total['unit']]:,} صنف",
                 10, WHITE, True, max_width=self.widths[0] - 10)
            self._cells(y, TOTAL, total, WHITE)
            grid(self.pdf, y, TOTAL, self.widths, TOTAL_BG)
            y -= TOTAL
        ok = self.r["balanced"]
        message = ("الأرصدة مطابقة لحركة الأصناف: الحقيقي + الوهمي = الإجمالي" if ok
                   else "فيه فرق في الأرصدة — راجع حركات الأصناف")
        parts = [f"الإجمالي  {fmt_qty(t['ending'])}  {t['unit']}" for t in self.totals[:4]]
        closing(self.pdf, y, ok, message, parts, ("أمين المخزن", "مراجعة", "اعتماد"))

    def _empty(self, y):
        scope = self.r["scope"]
        message = ("وحدة الصنف مختلفة عن الوحدة المختارة" if scope["item"] and scope["unit"]
                   else "مفيش أصناف مطابقة للاختيارات")
        grid(self.pdf, y, EMPTY, [WIDTH], LINE)
        text(self.pdf, LEFT + WIDTH / 2, y - 19, message, 11, MUTED, False, "center")
        return y - EMPTY

    def draw(self):
        pages = paginate(self._height, len(self.rows) or 1, TABLE_TOP + CARDS_HEIGHT + HEAD, TABLE_TOP + HEAD,
                         tail=self.tail)
        for page, (start, end, last) in enumerate(pages):
            if page:
                self.pdf.showPage()
            self._header(page)
            y = self._head(H - (self._cards() if not page else TABLE_TOP))
            if not self.rows:
                y = self._empty(y)
            for index in range(start, min(end, len(self.rows))):
                y = self._row(y, index)
            if last:
                self._tail(y)


def item_warehouse_balances_pdf(result, company, shown_columns, *, scope, demo=False, first_page=None,
                                cancelled=None):
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        _Balances(pdf, result, logo, shown_columns, scope, demo, cancelled).draw()

    return render_report(draw, len(result["rows"]), first_page=first_page, cancelled=cancelled,
                         initial_font=FONTS[0])
