"""طباعة حركة الصنف بالنموذج ١ «كارت الصنف»: عنوان الصنف ثم رصيد أول المدة ثم الحركات بالرصيد الجاري ثم آخر المدة.

الصفوف والأرصدة من خدمة التقرير نفسها؛ هنا ترتيب السطور والتنسيق بس. الصنف اللي بيكمّل في الصفحة اللي بعدها
بيتقفل بـ«يُرحّل» ويتفتح بعنوانه «تابع» و«منقول».
"""
from concurrent.futures import CancelledError

from reportlab.lib.colors import toColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text
from app.printing.header import CompanyLogo
from app.printing.landscape import (
    BLUE, CARDS_HEIGHT, CARRY_BG, CLOSING_HEIGHT, DARK, DIM, GREEN, INK, LIGHT, LINE, MUTED, OUT, STOCK, TABLE_TOP,
    WHITE, ZEBRA, Column, frame, paginate, stock_cards, stock_closing, table_head,
)
from app.printing.reports import H, box, render_report, visual
from app.services.stock_ledger_service import fmt_qty

TITLE = "حركة الصنف"
DOC, OPEN_BG, BALANCE_BG = map(toColor, ("#1559A2", "#E0E8F1", "#EEF5FC"))
HEAD, SECTION, ROW, TALL, EMPTY, PAD = 26, 20, 19, 28, 30, 4
# عرض كل عمود نسبةً لبعض، والعناوين بنفس ترتيب أعمدة الشاشة. الصنف نفسه عنوان فوق حركاته مش عمود.
WEIGHTS = dict(movement_date=9.5, source_no=11, activity=13.5, warehouse=14, kind=6.5, before=10, received=9.5,
               issued=9.5, balance=11)
HEADS = dict(movement_date="التاريخ", source_no="المستند", activity="الحركة", warehouse="المخزن", kind="النوع",
             before="الرصيد\nالسابق", received="وارد", issued="منصرف", balance="الرصيد\nالتراكمي")
HEAD_BG = dict(received=GREEN, issued=OUT, balance=GREEN)
NUMBERS = ("before", "received", "issued", "balance")


def card_lines(result):
    """سطور الكارت: (النوع، الصنف، الحركة). الصنف من غير حركة في «كل الأصناف» سطر واحد بالرصيد."""
    if result["scope"]["item"]:
        moves = [("move", result, row) for row in result["rows"]]
        return [("section", result, None), ("opening", result, None), *moves, ("closing", result, None)]
    lines = []
    for row in result["rows"]:
        item = row["item_totals"]
        if row["idle"]:
            lines.append(("idle", item, None))
            continue
        if row["seq"] == 1:
            lines += [("section", item, None), ("opening", item, None)]
        lines.append(("move", item, row))
        if row["seq"] == item["count"]:
            lines.append(("closing", item, None))
    return lines


class _ItemMovement:
    def __init__(self, pdf, result, logo, columns, scope, demo, cancelled):
        self.pdf, self.r, self.logo, self.scope, self.demo, self.cancelled = pdf, result, logo, scope, demo, cancelled
        self.keys = [key for key, _ in columns if key in WEIGHTS]
        total = sum(WEIGHTS[k] for k in self.keys)
        self.widths = [WIDTH * WEIGHTS[k] / total for k in self.keys]
        self.lines = card_lines(result)
        self.two_lines = "activity" in self.keys   # التحويل بيكتب المخزن التاني تحت اسم الحركة
        self.item, self.sums = None, {}
        pdf.setTitle(TITLE)

    # ---- مقاسات التقسيم ----
    def _height(self, i):
        if not self.lines:
            return EMPTY
        kind, _, row = self.lines[i]
        if kind in ("section", "idle"):
            return SECTION
        return TALL if kind == "move" and self.two_lines and row["other_warehouse"] else ROW

    def _continues(self, i):
        """الصفحة اللي بتبدأ (أو بتخلص) قبل السطر ده جوه صنف لسه ماتقفلش."""
        return i < len(self.lines) and self.lines[i][0] not in ("section", "idle")

    def _top(self, start):
        return TABLE_TOP + HEAD + (SECTION + ROW if self._continues(start) else 0)

    def _reserve(self, end):
        return ROW if self._continues(end) else 0

    def _keep(self, i):
        return self.lines[i][0] in ("section", "opening")

    # ---- الرسم ----
    def _head(self, y):
        heads = [Column(w, HEADS[k], bg=HEAD_BG.get(k, STOCK)) for k, w in zip(self.keys, self.widths)]
        return table_head(self.pdf, y, heads, HEAD, 0, "#B8C4CF")

    def _number(self, x, y, height, width, key, value, ink=None):
        color = ink or (DIM if not value and key in ("received", "issued") else
                        GREEN if key == "received" else OUT if key == "issued" else STOCK if key == "balance" else INK)
        shown = fmt_qty(value) if value or key not in ("received", "issued") else "—"
        text(self.pdf, x - width / 2, y - height / 2 - 3.4, shown, 9.6, color, key == "balance" or ink is not None,
             "center", max_width=width - 2 * PAD)

    def _band(self, y, height, values, bg, ink, border=LINE, balance_bg=None):
        """صف عنوانه مدمج على اليمين لحد أول عمود فيه قيمة. بيرجّع عرض العنوان."""
        at = next((n for n, k in enumerate(self.keys) if k in values), len(self.keys))
        span = sum(self.widths[:at])
        box(self.pdf, LEFT, y, WIDTH, height, bg)
        x = RIGHT - span
        for key, width in zip(self.keys[at:], self.widths[at:]):
            if key == "balance" and balance_bg:
                box(self.pdf, x - width, y, width, height, balance_bg)
            if key in values:
                self._number(x, y, height, width, key, values[key], ink)
            x -= width
        grid(self.pdf, y, height, [span, *self.widths[at:]], border)
        return span

    def _label(self, y, height, span, label, ink):
        text(self.pdf, RIGHT - PAD - 4, y - height / 2 - 3.5, label, 10, ink, True, max_width=span - 2 * PAD - 4)

    def _section(self, y, item, note="", balance=None):
        """عنوان الصنف: الكود ثم الاسم ثم الوحدة. الصنف من غير حركة بياخد رصيده في نفس السطر."""
        values = {} if balance is None else {"balance": balance}
        span = self._band(y, SECTION, values, LIGHT, STOCK, balance_bg=BALANCE_BG)
        box(self.pdf, LEFT, y, WIDTH, 1.6, GREEN)
        base = y - SECTION / 2 - 3.6
        right = RIGHT - PAD - 4
        text(self.pdf, right, base, item["code"], 9, MUTED)
        right -= stringWidth(item["code"], FONTS[0], 9) + 6
        unit = visual(item["unit"] + note)
        unit_width = stringWidth(unit, FONTS[0], 9.2)
        name = visual(item["name"])
        room = right - (RIGHT - span) - unit_width - 2 * PAD - 8
        name_width = min(room, stringWidth(name, FONTS[1], 10.6))
        text(self.pdf, right, base, name, 10.6, DARK, True, max_width=room, prepared=True)
        text(self.pdf, right - name_width - 8, base, unit, 9.2, MUTED, prepared=True)
        return y - SECTION

    def _move(self, y, i, row):
        height = self._height(i)
        box(self.pdf, LEFT, y, WIDTH, height, ZEBRA if i % 2 else WHITE)
        middle = y - height / 2 - 3.4
        cells = dict(movement_date=f"{row['movement_date']:%d/%m/%Y}", source_no=row["source_no"],
                     activity=row["activity"], warehouse=row["warehouse"], kind=row["kind"])
        x = RIGHT
        for key, width in zip(self.keys, self.widths):
            if key == "balance":
                box(self.pdf, x - width, y, width, height, BALANCE_BG)
            if key in NUMBERS:
                self._number(x, y, height, width, key, row[key])
            elif key == "activity" and row["other_warehouse"]:
                side = "من" if row["qty"] > 0 else "إلى"
                text(self.pdf, x - width / 2, y - 11.5, row["activity"], 9.6, INK, False, "center", max_width=width - 4)
                text(self.pdf, x - width / 2, y - 22.5, f"{side} {row['other_warehouse']}", 8, MUTED, False, "center",
                     max_width=width - 4)
            else:
                text(self.pdf, x - width / 2, middle, cells[key], 9.6, DOC if key == "source_no" else INK, False,
                     "center", max_width=width - 2 * PAD)
            x -= width
        grid(self.pdf, y, height, self.widths, LINE)
        return y - height

    def _carry(self, y, label):
        span = self._band(y, ROW, self.sums, CARRY_BG, BLUE, "#A9BCD6")
        self._label(y, ROW, span, label, BLUE)
        return y - ROW

    def _line(self, y, i):
        if self.cancelled and self.cancelled():
            raise CancelledError
        kind, item, row = self.lines[i]
        if kind in ("section", "idle"):
            self.item, self.sums = item, dict(received=0, issued=0, balance=item["opening"])
            if kind == "idle":
                return self._section(y, item, "  •  بدون حركة في الفترة", item["opening"])
            return self._section(y, item)
        if kind == "move":
            self.sums = dict(received=self.sums["received"] + row["received"],
                             issued=self.sums["issued"] + row["issued"], balance=row["balance"])
            return self._move(y, i, row)
        if kind == "opening":
            span = self._band(y, ROW, {"balance": item["opening"]}, OPEN_BG, STOCK)
            self._label(y, ROW, span, "رصيد أول المدة", STOCK)
        else:
            values = dict(received=item["received"], issued=item["issued"], balance=item["ending"])
            span = self._band(y, ROW, values, STOCK, WHITE, STOCK)
            self._label(y, ROW, span, f"رصيد آخر المدة  •  {item['count']:,} حركة", WHITE)
        return y - ROW

    def _header(self, page):
        r, scope = self.r, self.r["scope"]
        status = (f"{r['count']:,} حركة  •  {r['unit']}" if scope["item"]
                  else f"{r['item_count']:,} صنف  •  {r['count']:,} حركة")
        frame(self.pdf, self.logo, page, title=TITLE, demo=self.demo,
              period=f"من {scope['start']:%d/%m/%Y}  إلى  {scope['end']:%d/%m/%Y}",
              side=("كارت الصنف", "الكميات بالوحدة الأساسية"), scope=self.scope, status=status,
              note="الرصيد التراكمي = السابق + الوارد − المنصرف")

    def draw(self):
        pages = paginate(self._height, len(self.lines) or 1, TABLE_TOP + CARDS_HEIGHT + HEAD, self._top,
                         self._reserve, CLOSING_HEIGHT, self._keep)
        for page, (start, end, last) in enumerate(pages):
            if page:
                self.pdf.showPage()
            self._header(page)
            y = self._head(H - (stock_cards(self.pdf, self.r["totals"]) if not page else TABLE_TOP))
            if not self.lines:
                grid(self.pdf, y, EMPTY, [WIDTH], LINE)
                text(self.pdf, LEFT + WIDTH / 2, y - 19, "مفيش حركات مطابقة للاختيارات", 11, MUTED, False, "center")
                y -= EMPTY
            if self._continues(start):
                y = self._carry(self._section(y, self.item, "  •  تابع"), f"منقول من صفحة {page}")
            for i in range(start, min(end, len(self.lines))):
                y = self._line(y, i)
            if last:
                stock_closing(self.pdf, y, self.r["balanced"], self.r["totals"])
            elif self._continues(end):
                self._carry(y, f"يُرحّل لصفحة {page + 2}  •  {self.item['code']}")


def item_movement_pdf(result, company, shown_columns, *, scope, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        _ItemMovement(pdf, result, logo, shown_columns, scope, demo, cancelled).draw()

    return render_report(draw, len(result["rows"]), first_page=first_page, cancelled=cancelled,
                         initial_font=FONTS[0])
