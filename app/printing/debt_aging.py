"""أعمار الديون، النموذج الثالث. النسب من كامل المتبقي بعد الفلاتر، حتى لو أُخفي عمود."""
from concurrent.futures import CancelledError

from app.printing.batches import tracked
from app.printing.arial import (
    DARK, FONTS, GREEN, INK, LEFT, LIGHT, MUTED, RED, RIGHT, WIDTH, grid, panel, register, text, wrap,
)
from app.printing.header import CompanyLogo
from app.printing.reports import H, W, box, render_report, visual
from app.services.debt_aging_service import BANDS, BASES, PARTIES
from app.services.errors import BusinessError

# ألوان الشاشة وأزرار البرنامج، بالترتيب من الفواتير غير المستحقة إلى أقدم شريحة.
TONES = {
    "future": ("#19569A", "#EFF5FB"), "d30": (GREEN, "#ECFDF3"), "d60": ("#0F766E", "#EFF9F7"),
    "d90": ("#B45309", "#FFF7ED"), "older": (RED, "#FEF2F2"),
}
WEIGHTS = {"item": 185, "code": 80, "count": 57, "value": 105}
LEADING, PAD = 12, 14


def _money(value):
    return f"{value:,.2f}"


def _distribution(pdf, top, result, keys):
    total = result["value"]
    text(pdf, RIGHT, top - 11, "نصيب كل شريحة من إجمالي المتبقي", 12, DARK, True)
    text(pdf, LEFT, top - 11, f"إجمالي المتبقي    {_money(total)}", 12, GREEN, True, "left")
    top -= 18
    width = WIDTH / len(keys)
    x = RIGHT
    for i, key in enumerate(keys):
        tone, _ = TONES[key]
        ratio = result[key] / total if total else 0
        length = WIDTH * float(ratio)
        if length:
            box(pdf, x - length, top, length, 11, tone)
        x -= length
        right = RIGHT - i * width
        box(pdf, right - 14, top - 21, 7, 7, tone)
        text(pdf, right - 19, top - 28, BANDS[key], 10, tone, True)
        text(pdf, right - width + 8, top - 28, f"{ratio:.1%}", 10, tone, True, "left")
        text(pdf, right - 7, top - 45, _money(result[key]), 13, tone, True, max_width=width - 14)
    grid(pdf, top - 15, 37, [width] * len(keys))
    return top - 61


def _summary(pdf, top, r):
    paid = "المحصّل" if r["party"] == "customer" else "المسدّد"
    panel(pdf, LEFT, top, WIDTH, 26, "white", "#98AABD")
    for i, (name, key) in enumerate((("إجمالي الفواتير", "gross"), ("المرتجع", "returned"),
                                     (paid, "paid"), ("المتبقي", "value"))):
        x = RIGHT - WIDTH * i / 4
        if i:
            text(pdf, x, top - 17, "=" if i == 3 else "−", 13, MUTED, True, "center")
        text(pdf, x - WIDTH / 8, top - 17, f"{name}   {_money(r[key])}", 11, DARK if i == 3 else INK,
             True, "center", WIDTH / 4 - 20)
    text(pdf, RIGHT, top - 47, f"مستحق حتى تاريخ التقرير   {_money(r['due'])}", 11, INK, True, max_width=270)
    caption = "لم يستحق (ضمن الشرائح)" if r["basis"] == "invoice_date" else "لم يستحق"
    text(pdf, W / 2, top - 47, f"{caption}   {_money(r['not_due'])}", 11, "#19569A", True, "center", 230)
    text(pdf, LEFT, top - 47, f"عمر أكثر من ٩٠ يومًا   {_money(r['older'])}", 11, RED, True, "left", 240)
    text(pdf, RIGHT, top - 68, "الفواتير الآجلة المرحّلة فقط. لا يشمل التقرير الأرصدة الافتتاحية أو الدفعات غير الموزّعة.",
         10, MUTED)


class _Aging:
    def __init__(self, pdf, result, logo, columns, cancelled, demo):
        self.pdf, self.r, self.logo, self.cancelled = pdf, result, logo, cancelled
        self.demo, self.page = demo, 0
        self.keys = [k for k in BANDS if k != "future" or result["basis"] == "due_date"]
        self.columns = [(k, label) for k, label in columns if k not in BANDS or k in self.keys]
        weights = [WEIGHTS.get(k, 88) for k, _ in self.columns]
        self.widths = [WIDTH * weight / sum(weights) for weight in weights]
        customer = result["party"] == "customer"
        self.noun = "العميل" if customer else "المورد"
        self.title = "أعمار ديون " + PARTIES[result["party"]]
        self.search = wrap("البحث   " + result["keyword"], WIDTH - 6, 10) if result["keyword"] else []
        if len(self.search) > 16:
            raise BusinessError("نص البحث أطول من المساحة المتاحة في رأس التقرير. اختصره وأعد المحاولة.")
        pdf.setTitle(self.title)

    def _header(self, continuation=None):
        pdf, r = self.pdf, self.r
        if self.page:
            pdf.showPage()
        self.page += 1
        self.logo.draw(pdf, RIGHT - 82, H - 11, 82, 54)
        text(pdf, W / 2, H - 33, "أعمار الديون", 20, GREEN, True, "center")
        text(pdf, W / 2, H - 54, f"{PARTIES[r['party']]}   /   في تاريخ {r['as_of']:%d/%m/%Y}",
             12, INK, True, "center")
        text(pdf, LEFT, H - 32, "توزيع الديون", 13, DARK, True, "left")
        text(pdf, LEFT, H - 53, "العملة   " + r["currency"], 10, MUTED, True, "left")
        box(pdf, LEFT, H - 69, WIDTH, 1.4, GREEN)
        scope = f"العمر بالأيام من تاريخ {BASES[r['basis']]}   •   {BANDS.get(r['band'], 'كل الشرائح')}"
        text(pdf, RIGHT, H - 85, scope, 10, MUTED, True)
        text(pdf, LEFT, H - 85, f"{len(r['rows'])} طرف   /   {r['count']} فاتورة آجلة مفتوحة", 10, MUTED, True, "left")
        box(pdf, LEFT, 30, WIDTH, .7, "#CBD5E1")
        text(pdf, RIGHT, 15, self.title + ("    •    بيانات تجريبية" if self.demo else ""), 9, MUTED)
        text(pdf, LEFT, 15, f"صفحة {self.page}", 9, DARK, True, "left")
        y = H - 92
        for line in self.search:
            text(pdf, RIGHT, y - 10, line, 10, INK, prepared=True)
            y -= LEADING
        if self.page == 1:
            y = _distribution(pdf, y, r, self.keys)
        if continuation:
            text(pdf, RIGHT, y - 11, continuation, 10, DARK, True, max_width=WIDTH)
            y -= 18
        box(pdf, LEFT, y, WIDTH, 24, GREEN)
        x = RIGHT
        for (key, label), width in zip(self.columns, self.widths):
            text(pdf, x - width / 2, y - 16, self.noun if key == "item" else label,
                 10.5, "white", True, "center", width - 6)
            if key in self.keys:
                box(pdf, x - width, y - 22, width, 2, TONES[key][0])
            x -= width
        grid(pdf, y, 24, self.widths, DARK)
        return y - 24

    def _row(self, y, row, lines, offset, count, index, total=False):
        height = count * LEADING + PAD
        pdf, x = self.pdf, RIGHT
        box(pdf, LEFT, y, WIDTH, height, LIGHT if total else ("#F8FAFC" if index % 2 else "white"))
        for (key, _), width in zip(self.columns, self.widths):
            if key in lines:
                part = lines[key][offset:offset + count]
                for n, line in enumerate(part):
                    baseline = y - (height - len(part) * LEADING) / 2 - 9 - n * LEADING
                    text(pdf, x - 5, baseline, line, 10.5, DARK if total else INK, key == "item",
                         max_width=width - 10, prepared=True)
            elif not offset:
                color, bold = (DARK if total else INK), total
                if key == "count":
                    value = str(row[key])
                else:
                    value = _money(row[key]) if row[key] or key == "value" else "–"
                    if key == "value":
                        color, bold = ("white" if total else DARK), True
                        box(pdf, x - width, y, width, height, GREEN if total else LIGHT)
                    elif not total and row[key]:
                        color, tint = TONES[key]
                        bold = True
                        box(pdf, x - width, y, width, height, tint)
                text(pdf, x - width / 2, y - height / 2 - 3.5, value, 10.5, color, bold, "center", width - 7)
            x -= width
        grid(pdf, y, height, self.widths)
        return y - height

    def draw(self):
        y = self._header()
        rows = self.r["rows"]
        if not rows:
            grid(self.pdf, y, 32, [WIDTH])
            text(self.pdf, W / 2, y - 20, "لا توجد فواتير آجلة مفتوحة مطابقة للفلاتر.", 11, MUTED, True, "center")
            return
        for index, row in enumerate(tracked(rows)):
            if self.cancelled and self.cancelled():
                raise CancelledError
            lines = {k: wrap(row[k] or "", w - 10, 10.5, k == "item")
                     for (k, _), w in zip(self.columns, self.widths) if k in ("item", "code")}
            size = max(map(len, lines.values()))
            bottom = 142 if index == len(rows) - 1 else 38
            if y - PAD - size * LEADING < bottom and index:
                y = self._header()
            offset = 0
            while offset < size:
                count = min(size - offset, int((y - bottom - PAD) // LEADING))
                y = self._row(y, row, lines, offset, count, index)
                offset += count
                if offset < size:
                    y = self._header(f"تابع {self.noun} رقم {index + 1}   /   {row['item'][:48]}")
        y = self._row(y, self.r, {"item": [visual("الإجمالي")], "code": []}, 0, 1, 0, total=True)
        _summary(self.pdf, y - 9, self.r)


def debt_aging_pdf(result, company, shown_columns, *, first_page=None, cancelled=None, demo=False):
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        _Aging(pdf, result, logo, shown_columns, cancelled, demo).draw()

    return render_report(draw, len(result["rows"]), first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
