"""إطار مشترك لطباعة التقارير الجدولية بالعرض (ميزان المراجعة وتقارير المخزون).

الرأس والتذييل وبطاقات الملخص وسطر التحقق والتوقيعات وتقسيم الصفحات وقت الرسم، و``ItemTable`` لجداول الأصناف
(صنف في كل صف وإجمالي لكل وحدة). كل تقرير بيرسم أعمدته بنفسه؛ هنا الأجزاء اللي شكلها واحد بس.
"""
from collections import Counter
from concurrent.futures import CancelledError
from typing import NamedTuple

from reportlab.lib.colors import toColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.printing import arial
from app.printing.batches import tracked
from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, card_background, grid, panel, register, text, wrap
from app.printing.header import CompanyLogo
from app.printing.reports import H, box, render_report
from app.services.stock_ledger_service import fmt_qty

# ألوان جاهزة مرة واحدة: ReportLab بيحلّل كود اللون النصي مع كل سطر بيترسم.
DARK, GREEN, INK, LIGHT, MUTED, RED, LINE = map(toColor, (arial.DARK, arial.GREEN, arial.INK, arial.LIGHT,
                                                          arial.MUTED, arial.RED, arial.GRID))
WHITE, NAVY, PALE_RED = map(toColor, ("#FFFFFF", "#1F2D3D", "#FEF2F2"))
# «يُرحّل / منقول» أزرق على خلفية فاتحة · السطر الزوجي · الصفر باهت.
BLUE, CARRY_BG, ZEBRA, DIM = map(toColor, ("#1D4ED8", "#EFF6FF", "#FAFBFC", "#94A3B8"))
# تقارير المخزون: أول المدة كحلي والوارد أخضر والمنصرف أحمر وآخر المدة على خلفية خضرا فاتحة.
STOCK, OUT, END_BG = map(toColor, ("#203D5C", "#91363F", "#E5F6EB"))
# سطر إجمالي كل وحدة تحت جداول الأصناف.
TOTAL_BG = toColor("#142947")
GROUP_BG, GROUP_INK, GROUP_END = map(toColor, ("#D6E6F7", "#163A63", "#CFEBD8"))   # رأس مجموعة الصنف

# المسافات من فوق الصفحة: الجدول بعد خط الفلاتر · البطاقات في أول صفحة بس · آخر مكان للجدول فوق التذييل.
TABLE_TOP, CARDS_HEIGHT, BOTTOM = 88, 58, 548
CLOSING_HEIGHT = 8 + 26 + 30   # سطر التحقق والتوقيعات تحت الإجمالي
# صف الصنف في جداول المخزون: أقل ارتفاع · المسافة بين سطور الاسم الطويل · الهامش جوه الخلية.
ITEM_ROW, LEADING, PAD = 19, 12, 4


def paginate(height, count, first, later, reserve=0, tail=0, keep=None):
    """حدود الصفحات (من، إلى، آخر صفحة؟) واحدة واحدة وقت الرسم، فأول صفحة مابتستناش باقي التقرير.

    first: أول مكان للصفوف في الصفحة الأولى · later: في باقي الصفحات، رقم أو later(start) لو بيتغيّر حسب أول صف
    (زي «منقول» فوق الصفحة لما الصنف يكمّل) · reserve: مكان «يُرحّل» تحت كل صفحة مش أخيرة، رقم أو reserve(end)
    لو الصفحة هتخلص قبل الصف end · tail: الإجمالي والتوقيعات في آخر صفحة · keep(i): صف مايتسابش آخر الصفحة.
    """
    top_of = later if callable(later) else lambda _start: later
    room = reserve if callable(reserve) else lambda _end: reserve
    start, top = 0, first
    while True:
        y, end = top, start
        while end < count and (end == start or y + height(end) + room(end + 1) <= BOTTOM):
            y += height(end)
            end += 1
        if end == count and y + tail <= BOTTOM:
            yield start, end, True
            return
        while end == count and end - start > 1 and y + tail > BOTTOM:
            end -= 1
            y -= height(end)
        while keep and end - start > 1 and keep(end - 1):
            end -= 1
        yield start, end, False
        start = end
        if start == count:
            yield count, count, True
            return
        top = top_of(start)


class Column(NamedTuple):
    """عمود في رأس الجدول. group: عنوان مشترك فوق الأعمدة المتجاورة اللي ليها نفس المجموعة."""
    width: float
    label: str
    group: str | None = None
    bg: object = GREEN
    fg: object = WHITE
    group_bg: object = GREEN


def table_head(pdf, y, columns, height, band, border):
    """رأس جدول بصفين: عمود من غير مجموعة بياخد الارتفاع كله، والمجموعة فوق أعمدتها من غير فواصل. y من تحت."""
    x, spans = RIGHT, []
    for col in columns:
        top, h = (y - band, height - band) if col.group else (y, height)
        box(pdf, x - col.width, top, col.width, h, col.bg)
        lines = col.label.split("\n")
        base = top - h / 2 + (len(lines) - 1) * 5 - 3.5
        for i, line in enumerate(lines):
            text(pdf, x - col.width / 2, base - i * 10, line, 9.6, col.fg, True, "center", max_width=col.width - 4)
        if col.group and spans and spans[-1][0] == col.group:
            spans[-1][2] += col.width
        elif col.group:
            spans.append([col.group, x, col.width, col.group_bg])
        x -= col.width
    for group, right, width, bg in spans:
        box(pdf, right - width, y, width, band, bg)
        text(pdf, right - width / 2, y - band / 2 - 3.8, group, 10.5, WHITE, True, "center", max_width=width - 6)
    pdf.setStrokeColor(border)
    pdf.setLineWidth(.68)
    pdf.rect(LEFT, y - height, WIDTH, height, fill=0, stroke=1)
    x = RIGHT
    for col, after in zip(columns, columns[1:]):
        x -= col.width
        # الفاصل جوه المجموعة في الصف التحتاني بس.
        inside = col.group is not None and col.group == after.group
        pdf.line(x, y - (band if inside else 0), x, y - height)
    for _, right, width, _ in spans:
        pdf.line(right - width, y - band, right, y - band)
    return y - height


class ItemNames:
    """عمود الصنف: الكود ثم الاسم، والاسم الطويل بيتلف على كذا سطر. السطور بتتحسب وقت رسم صفحتها بس.
    الصف اللي فيه ``group`` (رأس مجموعة) بخط عريض وبلون ``GROUP_INK``."""

    def __init__(self, rows, width):
        self.rows, self.width, self.cache = rows, width, {}

    def lines(self, index):
        if index not in self.cache:
            row = self.rows[index]
            bold = bool(row.get("group"))
            room = self.width - 2 * PAD - stringWidth(row["code"], FONTS[bold], 9) - 8
            fits = stringWidth(row["name"], FONTS[bold], 10) <= room * .85
            self.cache[index] = ([row["name"]], False) if fits else (wrap(row["name"], room, 10, bold), True)
        return self.cache[index]

    def height(self, index):
        return max(ITEM_ROW, LEADING * len(self.lines(index)[0]) + 7)

    def draw(self, pdf, y, index, height, right=RIGHT):
        """right: يمين عمود الصنف (أول عمود من اليمين لو مش متحدد)."""
        row, (lines, prepared) = self.rows[index], self.lines(index)
        base = y - (height - LEADING * len(lines)) / 2 - LEADING + 3
        bold = bool(row.get("group"))
        text(pdf, right - PAD, base, row["code"], 9, GROUP_INK if bold else MUTED, bold)
        right -= PAD + stringWidth(row["code"], FONTS[bold], 9) + 8
        for n, line in enumerate(lines):
            text(pdf, right, base - n * LEADING, line, 10, GROUP_INK if bold else INK, bold, prepared=prepared)


def frame(pdf, logo, page, *, title, period, side, scope, status, status_color=MUTED, note="", demo=False):
    """رأس الصفحة وتذييلها. side = (العنوان الأخضر على الشمال، السطر الرمادي تحته)."""
    logo.draw(pdf, RIGHT - 84, H - 8, 84, 50)
    text(pdf, LEFT + WIDTH / 2, H - 32, title, 20, GREEN, True, "center")
    text(pdf, LEFT + WIDTH / 2, H - 52, period, 11.5, INK, True, "center")
    text(pdf, LEFT, H - 30, side[0], 12.5, GREEN, True, "left")
    text(pdf, LEFT, H - 50, side[1], 10.5, MUTED, True, "left")
    box(pdf, LEFT, H - 62, WIDTH, 1.7, GREEN)
    text(pdf, RIGHT, H - 77, scope, 10, MUTED, True, max_width=WIDTH - 260)
    text(pdf, LEFT, H - 77, status, 10, status_color, True, "left", max_width=240)
    box(pdf, LEFT, H - 555, WIDTH, .8, "#CBD5E1")
    text(pdf, RIGHT, H - 571, title + ("  •  بيانات تجريبية" if demo else ""), 9.5, MUTED, True)
    if note:
        text(pdf, LEFT + WIDTH / 2, H - 571, note, 9.5, MUTED, False, "center", max_width=WIDTH - 300)
    if page is not None:
        page_number(pdf, page)


def page_number(pdf, page):
    text(pdf, LEFT, H - 571, f"صفحة {page + 1}", 10, DARK, True, "left")


def cards(pdf, top, items):
    """أربع بطاقات ملخص. items = (العنوان، القيم، لون الشريط والرقم، الخلفية). أكتر من قيمة ← عمودين صغيرين."""
    width = (WIDTH - 7 * (len(items) - 1)) / len(items)
    for i, (label, values, color, bg) in enumerate(items):
        right = RIGHT - i * (width + 7)
        card_background(pdf, right, H - top, width, color, bg)
        text(pdf, right - 10, H - top - 15, label, 10, MUTED, True, max_width=width - 20)
        if len(values) == 1:
            text(pdf, right - 10, H - top - 37, values[0], 15, color, True, max_width=width - 20)
            continue
        rows = (len(values) + 1) // 2
        size, step = (10.5, 11) if rows <= 2 else (8.5, 8.5)
        half = (width - 20) / 2
        for n, value in enumerate(values[:6]):
            x = right - 10 - (n % 2) * (half + 4)
            text(pdf, x, H - top - 28 - (n // 2) * step, value, size, color, True, max_width=half - 4)
    return top + CARDS_HEIGHT


def closing(pdf, y, ok, message, parts, signatures):
    """سطر التحقق (أخضر لو تمام وأحمر لو فيه فرق) والتوقيعات تحت الإجمالي. y من تحت الصفحة."""
    y -= 8
    panel(pdf, LEFT, y, WIDTH, 26, LIGHT if ok else PALE_RED, "#98C9A8" if ok else "#F5B7B1", 0)
    color = DARK if ok else RED
    text(pdf, RIGHT - 10, y - 17, message, 10.5, color, True, max_width=WIDTH / 2 - 20)
    x = LEFT + 10
    for part in parts:
        text(pdf, x, y - 17, part, 10, color, True, "left", max_width=WIDTH / 2 / max(1, len(parts)) - 10)
        x += WIDTH / 2 / max(1, len(parts))
    for i, name in enumerate(signatures):
        text(pdf, RIGHT - WIDTH * (2 * i + 1) / (2 * len(signatures)), y - 52, name, 11, NAVY, True, "center")


def stock_cards(pdf, totals):
    """بطاقات المخزون لكل وحدة: أول المدة · الوارد · المنصرف · آخر المدة. بترجع مكان الجدول تحتها."""
    def values(key):
        return [f"{fmt_qty(t[key])}  {t['unit']}" for t in totals] or ["—"]
    return cards(pdf, TABLE_TOP, (
        ("رصيد أول المدة", values("opening"), STOCK, WHITE),
        ("إجمالي الوارد", values("received"), GREEN, WHITE),
        ("إجمالي المنصرف", values("issued"), OUT, WHITE),
        ("رصيد آخر المدة", values("ending"), GREEN, END_BG)))


def stock_closing(pdf, y, ok, totals):
    """سطر تحقق أرصدة المخزون (آخر المدة لكل وحدة) وتوقيعات أمين المخزن تحت الجدول."""
    message = "الأرصدة متطابقة لكل الأصناف" if ok else "فيه صنف رصيده مش متطابق — راجع حركاته"
    parts = [f"آخر المدة  {fmt_qty(t['ending'])}  {t['unit']}" for t in totals[:4]]
    closing(pdf, y, ok, message, parts, ("أمين المخزن", "مراجعة", "اعتماد"))


class ItemTable:
    """جدول أصناف بالعرض: الصنف (الكود والاسم) ثم الأعمدة، وإجمالي كحلي لكل وحدة، والبطاقات في أول صفحة،
    وسطر التحقق والتوقيعات في آخر صفحة.

    التقرير بيحدد: ``layout(columns)`` اللي بيحط ``keys`` و``widths`` · ``_head(y)``
    · ``_cells(y, height, row, ink)`` (ink لون سطر الإجمالي) · ``_cards()`` · ``_header(page)`` · ``_closing(y)``.
    وممكن يغيّر: ``NAME_KEY`` (عمود الصنف، مش لازم أول عمود) · ``_shade`` · ``_label_span`` · ``_total_label`` · ``_keep``.
    """
    TITLE = ""
    NAME_KEY = "name"
    HEAD, TOTAL, EMPTY = 40, 20, 30
    EMPTY_TEXT = "مفيش أصناف مطابقة للاختيارات"
    LINES = None        # عدد السطور المطبوعة لعدّاد التقدّم، لو أكتر من صفوف التقرير

    def __init__(self, pdf, result, logo, columns, scope, demo, cancelled):
        self.pdf, self.r, self.logo, self.scope, self.demo, self.cancelled = pdf, result, logo, scope, demo, cancelled
        self.rows, self.totals = result["rows"], result["totals"]
        self.counts = Counter(r["unit"] for r in self.rows)
        self.tail = self.TOTAL * len(self.totals) + CLOSING_HEIGHT
        self.layout(columns)
        at = self.keys.index(self.NAME_KEY)
        self.names = ItemNames(self.rows, self.widths[at])
        self.name_right = RIGHT - sum(self.widths[:at])
        pdf.setTitle(self.TITLE)

    def layout(self, columns):
        raise NotImplementedError

    def _height(self, index):
        return self.names.height(index) if self.rows else self.EMPTY

    def _each(self):
        """(المفتاح، يمين الخلية، العرض) لكل عمود ماعدا الصنف."""
        x = RIGHT
        for key, width in zip(self.keys, self.widths):
            if key != self.NAME_KEY:
                yield key, x, width
            x -= width

    def _shade(self, index):
        """خلفية الصف: زيبرا سطر بسطر."""
        return ZEBRA if index % 2 else WHITE

    def _keep(self, index):
        """صف مايتسابش آخر الصفحة من غير اللي بعده."""
        return False

    def _label_span(self):
        """عدد الأعمدة من اليمين اللي كلام سطر الإجمالي ممدود عليها."""
        return 1

    def _total_label(self, total, first):
        return f"الإجمالي  •  {self.counts[total['unit']]:,} صنف"

    def _put(self, x, y, height, width, value, color, bold=False, size=9.6):
        """قيمة في نص الخلية، وبتصغر لو أعرض منها."""
        text(self.pdf, x - width / 2, y - height / 2 - 3.4, value, size, color, bold, "center",
             max_width=width - 2 * PAD)

    def _row(self, y, index):
        if self.cancelled and self.cancelled():
            raise CancelledError
        height = self._height(index)
        box(self.pdf, LEFT, y, WIDTH, height, self._shade(index))
        self.names.draw(self.pdf, y, index, height, self.name_right)
        self._cells(y, height, self.rows[index])
        grid(self.pdf, y, height, self.widths, LINE)
        return y - height

    def _tail(self, y):
        span = self._label_span()
        widths = [sum(self.widths[:span]), *self.widths[span:]]
        for n, total in enumerate(self.totals):
            box(self.pdf, LEFT, y, WIDTH, self.TOTAL, TOTAL_BG)
            text(self.pdf, RIGHT - PAD - 2, y - self.TOTAL / 2 - 3.5, self._total_label(total, not n), 10, WHITE,
                 True, max_width=widths[0] - 10)
            self._cells(y, self.TOTAL, total, WHITE)
            grid(self.pdf, y, self.TOTAL, widths, TOTAL_BG)
            y -= self.TOTAL
        self._closing(y)

    def _empty(self, y):
        grid(self.pdf, y, self.EMPTY, [WIDTH], LINE)
        text(self.pdf, LEFT + WIDTH / 2, y - 19, self.EMPTY_TEXT, 11, MUTED, False, "center")
        return y - self.EMPTY

    def draw(self):
        pages = paginate(self._height, len(self.rows) or 1, TABLE_TOP + CARDS_HEIGHT + self.HEAD,
                         TABLE_TOP + self.HEAD, tail=self.tail, keep=self._keep)
        for page, (start, end, last) in enumerate(pages):
            if page:
                self.pdf.showPage()
            self._header(page)
            y = self._head(H - (self._cards() if not page else TABLE_TOP))
            if not self.rows:
                y = self._empty(y)
            for index in tracked(range(start, min(end, len(self.rows))), self.LINES):
                y = self._row(y, index)
            if last:
                self._tail(y)


def render(table, result, company, shown_columns, *, scope, demo=False, first_page=None, cancelled=None):
    """ملف التقرير (ومعاينة أول صفحة بدري) من صنف رسم بياخد (pdf, result, logo, columns, scope, demo, cancelled)."""
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        table(pdf, result, logo, shown_columns, scope, demo, cancelled).draw()

    return render_report(draw, len(result["rows"]), first_page=first_page, cancelled=cancelled,
                         initial_font=FONTS[0])
