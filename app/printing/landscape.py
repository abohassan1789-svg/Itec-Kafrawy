"""إطار مشترك لطباعة التقارير الجدولية بالعرض (النموذج ١ لميزان المراجعة وتقرير المخزن وحركة الصنف).

الرأس والتذييل وبطاقات الملخص وسطر التحقق والتوقيعات وتقسيم الصفحات وقت الرسم.
كل تقرير بيرسم جدوله بنفسه؛ هنا الأجزاء اللي شكلها واحد بس.
"""
from typing import NamedTuple

from reportlab.lib.colors import toColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.printing import arial
from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, card_background, panel, text, wrap
from app.printing.reports import H, box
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
    """عمود الصنف: الكود ثم الاسم، والاسم الطويل بيتلف على كذا سطر. السطور بتتحسب وقت رسم صفحتها بس."""

    def __init__(self, rows, width):
        self.rows, self.width, self.cache = rows, width, {}

    def lines(self, index):
        if index not in self.cache:
            row = self.rows[index]
            room = self.width - 2 * PAD - stringWidth(row["code"], FONTS[0], 9) - 8
            fits = stringWidth(row["name"], FONTS[0], 10) <= room * .85
            self.cache[index] = ([row["name"]], False) if fits else (wrap(row["name"], room, 10), True)
        return self.cache[index]

    def height(self, index):
        return max(ITEM_ROW, LEADING * len(self.lines(index)[0]) + 7)

    def draw(self, pdf, y, index, height):
        row, (lines, prepared) = self.rows[index], self.lines(index)
        base = y - (height - LEADING * len(lines)) / 2 - LEADING + 3
        text(pdf, RIGHT - PAD, base, row["code"], 9, MUTED)
        right = RIGHT - PAD - stringWidth(row["code"], FONTS[0], 9) - 8
        for n, line in enumerate(lines):
            text(pdf, right, base - n * LEADING, line, 10, INK, prepared=prepared)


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
