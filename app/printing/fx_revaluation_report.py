"""كشف إعادة تقييم العملات حسب العملة، من لقطة التقييم المرحّل."""
from collections import defaultdict
from concurrent.futures import CancelledError

from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text, wrap
from app.printing.batches import tracked
from app.printing.header import CompanyLogo
from app.printing.landscape import (
    BOTTOM, CARRY_BG, END_BG, GREEN, INK, LINE, RED, STOCK, TABLE_TOP, WHITE, ZEBRA,
    Column, cards, frame, table_head,
)
from app.printing.reports import H, box, render_report

WEIGHTS = dict(item=20, account_code=7, kind_label=6, currency=5, balance_fc=10, book_amount=11,
               rate=9, source=8, rate_date=9, new_amount=11, value=10)
TOTALS = ("book_amount", "new_amount", "value")
FLOOR = H - BOTTOM


def _cell(key, value):
    if value is None:
        return "—"
    if key in TOTALS or key == "balance_fc":
        return f"{value:,.2f}"
    if key == "rate":
        return f"{value:,.4f}" if value == round(value, 4) else f"{value:,.6f}"
    if key == "rate_date":
        return value.strftime("%d/%m/%Y")
    return str(value)


class _Report:
    def __init__(self, pdf, logo, result, columns, scope, demo, cancelled):
        self.pdf, self.logo, self.r = pdf, logo, result
        self.scope, self.demo, self.cancelled = scope, demo, cancelled
        self.keys = [k for k, _ in columns]
        scale = WIDTH / sum(WEIGHTS[k] for k in self.keys)
        self.heads = [Column(WEIGHTS[k]*scale, title, bg=STOCK) for k, title in columns]
        self.widths = [c.width for c in self.heads]
        self.running = dict.fromkeys(TOTALS, 0)

    def page(self, first=False, summary=False):
        if not first:
            self.pdf.showPage()
        r, run = self.r, self.r["run"]
        frame(self.pdf, self.logo, self.pdf.getPageNumber()-1, title="كشف إعادة تقييم العملات",
              period=f"تقييم شهر {run['period']:%m/%Y}   •   إقفال {run['entry_date']:%d/%m/%Y}",
              side=("حسب العملة", run["doc_no"]), scope=self.scope, demo=self.demo,
              status="نتائج مفلترة فقط" if r["filtered"] else "تقييم الشهر بالكامل",
              note="المبالغ بالجنيه المصري عدا الرصيد بالعملة  •  الدائن بالسالب")
        top = TABLE_TOP
        if first:
            top = cards(self.pdf, top, [
                ("عدد الأرصدة", [f"{r['count']:,}"], STOCK, WHITE),
                ("أرباح غير محققة", [f"{r['gain']:,.2f}"], GREEN, WHITE),
                ("خسائر غير محققة", [f"{r['loss']:,.2f}"], RED, WHITE),
                ("صافي الفرق بالجنيه", [f"{r['value']:,.2f}"], RED if r["value"] < 0 else GREEN, END_BG)])
        self.y = H - top
        if not summary:
            self.y = table_head(self.pdf, self.y, self.heads, 24, 0, LINE)
            if not first:
                self.total("منقول بالجنيه", self.running, CARRY_BG)

    def band(self, label, shade=END_BG):
        box(self.pdf, LEFT, self.y, WIDTH, 18, shade)
        grid(self.pdf, self.y, 18, [WIDTH], LINE)
        text(self.pdf, RIGHT-6, self.y-12.5, label, 10, GREEN, True, max_width=WIDTH-12)
        self.y -= 18

    def row(self, lines, data, height, shade, total=False):
        box(self.pdf, LEFT, self.y, WIDTH, height, shade)
        grid(self.pdf, self.y, height, self.widths, LINE)
        for i, line in enumerate(lines):
            text(self.pdf, RIGHT-4, self.y-(height-12*len(lines))/2-9-i*12, line, 10, STOCK,
                 total, max_width=self.widths[0]-8, prepared=True)
        x = RIGHT-self.widths[0]
        for k, w in zip(self.keys[1:], self.widths[1:]):
            if k in data:
                color = (RED if data[k] < 0 else GREEN) if k == "value" else INK
                text(self.pdf, x-w/2, self.y-height/2-3.4, _cell(k, data[k]), 9.6, color,
                     total or k == "value", "center", w-5)
            x -= w
        self.y -= height

    def total(self, title, data, shade):
        self.row(wrap(title, self.widths[0]-8, 10, True), {k: data[k] for k in TOTALS}, 20, shade, True)

    def details(self):
        groups = defaultdict(list)
        for row in self.r["rows"]:
            groups[row["currency"]].append(row)
        for group in self.r["summary"]:
            code = group["currency"]
            for i, row in enumerate(tracked(groups[code])):
                lines = wrap(row["item"], self.widths[0]-8, 10)
                for start in range(0, len(lines), 18):
                    if self.cancelled and self.cancelled():
                        raise CancelledError
                    chunk = lines[start:start+18]
                    height = len(chunk)*12+6
                    # Keep the last balance, total and reconciliation together.
                    last = group is self.r["summary"][-1] and i == len(groups[code])-1
                    tail = 114 if last and start+len(chunk) == len(lines) else 0
                    if self.y-height-20-(18 if not i else 0)-tail < FLOOR:
                        self.total("يُرحّل بالجنيه", self.running, CARRY_BG)
                        self.page()
                        if start:
                            self.band(f"{code}   •   تكملة الحساب / الطرف   {row['ref_code']}", CARRY_BG)
                        elif i:
                            self.band(f"{code}   •   تكملة", CARRY_BG)
                    if not i and not start:
                        self.band(f"العملة  {code}     •     عدد الأرصدة  {group['count']:,}     •     صافي الفرق  {group['value']:,.2f}")
                    self.row(chunk, {} if start else row, height, ZEBRA if i % 2 else WHITE)
                    if not start:
                        for key in TOTALS:
                            self.running[key] += row[key]
        self.total("الإجمالي بالجنيه", self.r, END_BG)

    def summary(self):
        r = self.r
        width = WIDTH*.56
        left = RIGHT-width
        w = width/4
        for i, group in enumerate(r["summary"]):
            if not i or self.y-18 < FLOOR:
                if i or self.y-114 < FLOOR:
                    self.page(summary=True)
                self.y -= 8
                if not i:
                    self.match(left-LEFT-12)
                text(self.pdf, RIGHT, self.y-11, "ملخص العملات بالجنيه", 11, STOCK, True)
                self.y -= 16
                box(self.pdf, left, self.y, width, 18, STOCK)
                for j, title in enumerate(("العملة", "أرباح", "خسائر", "الصافي")):
                    text(self.pdf, RIGHT-(j+.5)*w, self.y-12, title, 10, WHITE, True, "center")
                self.y -= 18
            for j, k in enumerate(("currency", "gain", "loss", "value")):
                x = RIGHT-(j+1)*w
                self.pdf.setStrokeColor(LINE)
                self.pdf.rect(x, self.y-18, w, 18, stroke=1, fill=0)
                value = group[k] if not j else f"{group[k]:,.2f}"
                text(self.pdf, x+w/2, self.y-12, value, 10, INK, j == 3, "center", w-5)
            self.y -= 18

    def match(self, width):
        r, y = self.r, self.y
        if r["filtered"]:
            text(self.pdf, LEFT+width, y-12, "مطابقة القيدين متاحة عند عرض الشهر بالكامل", 10, STOCK, True)
            return
        state = "متطابق" if r["expected"] else "بدون فروق أو قيود"
        title = "مطابقة القيدين   •   " + (state if r["matched"] else "يوجد فرق")
        text(self.pdf, LEFT+width, y-11, title, 11, GREEN if r["matched"] else RED, True)
        y -= 16
        for key, label in (("expected", "المتوقع لكل جانب"),
                           ("closing", f"مدين التقييم   {r['run']['entry_date']:%d/%m/%Y}"),
                           ("reverse", f"مدين العكسي   {r['run']['reverse_date']:%d/%m/%Y}")):
            box(self.pdf, LEFT, y, width, 24, ZEBRA)
            self.pdf.setStrokeColor(LINE)
            self.pdf.rect(LEFT, y-24, width, 24, stroke=1, fill=0)
            text(self.pdf, LEFT+width-6, y-16, label, 10, STOCK, True)
            text(self.pdf, LEFT+6, y-16, f"{r[key]:,.2f}", 10, INK, True, "left", width*.43)
            y -= 24


def fx_revaluation_pdf(result, company, shown_columns, *, scope, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        report = _Report(pdf, logo, result, shown_columns, scope, demo, cancelled)
        report.page(first=True)
        if not result["rows"]:
            report.band("لا توجد أرصدة مطابقة للاختيارات")
            return
        report.details()
        report.summary()

    return render_report(draw, len(result["rows"]), first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
