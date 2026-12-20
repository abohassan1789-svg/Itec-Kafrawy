"""الميزانية العمومية، النموذج الأول. لكل جانب تقسيم صفحات ورصيد منقول مستقل."""
from concurrent.futures import CancelledError
from itertools import zip_longest

from app.printing.batches import tracked
from app.printing.arial import FONTS, LEFT, RED, RIGHT, WIDTH, register, text, wrap
from app.printing.header import CompanyLogo
from app.printing.income_statement import paren, percent
from app.printing.reports import H, W, box, render_report, visual
from app.services.balance_sheet_service import LEVELS, SECTION_NAMES, SIDES, ZERO, visible_rows

TITLE = "الميزانية العمومية"
NAVY, GREEN, BLUE, PURPLE = "#14324B", "#116951", "#215891", "#5B4289"
MINT, SKY, LILAC = "#E4F4ED", "#E8F1FC", "#F2ECFA"
WHITE, PALE, MUTED, GRID = "white", "#F3F6F9", "#415970", "#849AAA"
HALF = (WIDTH - 12) / 2
BODY, MIN_ROW, LEADING, GRAND = 280, 19, 12, 24
HEADS = {"assets": ("الأصول", GREEN), "le": ("الخصوم وحقوق الملكية", BLUE)}


def ratio_text(r):
    if r["value"] is None:
        return "—"
    return percent(r["value"]) if r["unit"] == "%" else f"{r['value']:,.2f}"


def _style(row, index):
    kind = row["kind"]
    if kind == "grand":
        return NAVY, WHITE
    if kind == "subtotal":
        return BLUE, WHITE
    if kind == "profit":
        return ("#FEECEC", RED) if row["loss"] else ("#EFF8F2", GREEN)
    if kind == "carry":
        return "#FFF4DC", "#804500"
    if kind in ("section", "section_total"):
        if row["side"] == "assets":
            return MINT, GREEN
        return (LILAC, PURPLE) if row["section"] == "eq" else (SKY, BLUE)
    return (PALE if index % 2 else WHITE), NAVY


def _height(row, lines):
    return GRAND if row["kind"] == "grand" else MIN_ROW + LEADING * (len(lines)-1)


class _Side:
    def __init__(self, side, rows, columns, level, check):
        self.side, self.rows, self.level, self.check = side, rows, level, check
        self.right = RIGHT if side == "assets" else LEFT + HALF
        self.code = 70 if "code" in columns else 0
        self.pct = 58 if "pct" in columns else 0
        self.amount = 94 if self.pct else 112
        self.name = HALF - self.amount - self.code - self.pct

    def _lines(self, row):
        kind = row["kind"]
        width = self.name
        if kind not in ("group", "account"):
            width += self.code
        if kind == "section":
            width = HALF
        indent = min(row["depth"]*10, 52)
        lines = wrap(row["name"], width-indent-8, 11, kind not in ("group", "account"))
        if self.code and len(row["code"]) > 10 and len(lines) == 1:
            lines.append("")
        return lines, indent

    def _contribution(self, row):
        # عند فتح المجموعة نحسب أرصدة الفروع فقط. لا تدخل المجاميع الوسيطة مرتين.
        kind = row["kind"]
        if self.level == 1:
            return row["amount"] if kind == "section_total" else ZERO
        if kind == "profit" or (kind == "group" and not row["open"]):
            return row["amount"]
        return row["amount"] if row.get("is_leaf") else ZERO

    def pages(self):
        carry = ZERO
        page = []
        remaining = BODY
        for index, row in enumerate(tracked(self.rows)):
            self.check()
            lines, indent = self._lines(row)
            kind = row["kind"]
            reserve = 0
            if kind == "section" or (kind == "group" and row["open"] and row["has_children"]):
                reserve = MIN_ROW
            elif index+1 < len(self.rows) and self.rows[index+1]["kind"] == "grand":
                reserve = GRAND
            offset = 0
            while offset < len(lines):
                self.check()
                if offset or (page and _height(row, lines)+reserve > remaining):
                    yield page
                    section = SECTION_NAMES.get(row.get("section"), "")
                    label = "منقول"
                    if offset:
                        ref = (row["code"] if self.code else "") or row["name"]
                        ref = " ".join(ref.split())[:36]
                        label += "   •   تابع " + ref
                    elif section and kind != "section":
                        label += "   •   " + section
                    marker = dict(kind="carry", name=label, amount=carry, pct=None)
                    page = [(marker, [visual(label)], 0, False)]
                    remaining = BODY - _height(marker, page[0][1])
                count = 1 + (remaining-MIN_ROW)//LEADING
                part = lines[offset:offset+count]
                page.append((row, part, indent, offset > 0))
                remaining -= _height(row, part)
                if not offset:
                    carry += self._contribution(row)
                offset += len(part)
        if page:
            yield page

    @staticmethod
    def preferred_height(page):
        if not page:
            return 0
        return min(BODY, sum(_height(r, lines) + (0 if r["kind"] == "grand" else 18)
                             for r, lines, _, _ in page))

    def draw(self, report, page, height):
        title, color = HEADS[self.side]
        fields = [(self.code, "الكود"), (self.name, title), (self.amount, "الرصيد"), (self.pct, "%")]
        right = self.right
        for width, label in fields:
            if width:
                report.cell(right, 149, width, 24, color, WHITE, [visual(label)], True,
                            indent=0 if label == title else None)
                right -= width
        if not page:
            report.cell(self.right, 173, HALF, 26, PALE, MUTED, [visual("اكتمل عرض " + title + " في الصفحات السابقة")])
            return
        # نمد الصفوف القصيرة بالتساوي حتى يتحاذى إجماليا الجانبين في النموذج المعتاد.
        used = sum(_height(r, lines) for r, lines, _, _ in page)
        count = len(page) - int(page[-1][0]["kind"] == "grand")
        extra = min(45, (height-used)/max(1, count))
        y = 173
        for index, (row, lines, indent, continued) in enumerate(page):
            report.check()
            kind = row["kind"]
            bg, fg = _style(row, index)
            if kind == "grand":
                y = 173 + height - GRAND
            h = _height(row, lines) + (0 if kind == "grand" else extra)
            right = self.right
            ordinary = kind in ("group", "account")
            if kind == "section":
                report.cell(right, y, HALF, h, bg, fg, lines, True, indent=0)
            else:
                if self.code and ordinary:
                    code = "" if continued else row["code"]
                    code_lines = [code[:10], code[10:]] if len(code) > 10 else [code]
                    report.cell(right, y, self.code, h, bg, fg, code_lines)
                    right -= self.code
                width = self.name if ordinary else self.name+self.code
                report.cell(right, y, width, h, bg, fg, lines, not ordinary, indent=indent)
                right -= width
                ink = RED if row["amount"] < 0 and fg != WHITE else fg
                amount = "" if continued else paren(row["amount"])
                report.cell(right, y, self.amount, h, bg, ink, [amount], not ordinary)
                if self.pct:
                    value = "" if continued or row["pct"] is None else percent(row["pct"])
                    report.cell(right-self.amount, y, self.pct, h, bg, ink, [value], not ordinary)
            y += h


class _Report:
    def __init__(self, pdf, result, logo, columns, level, demo, cancelled):
        self.pdf, self.r, self.logo, self.columns = pdf, result, logo, columns
        self.level, self.demo, self.cancelled = level, demo, cancelled
        pdf.setTitle(TITLE)

    def check(self):
        if self.cancelled and self.cancelled():
            raise CancelledError

    def _rect(self, x, y, w, h, bg):
        box(self.pdf, x, H-y, w, h, bg)
        self.pdf.setStrokeColor(GRID)
        self.pdf.setLineWidth(.65)
        self.pdf.rect(x, H-y-h, w, h, fill=0, stroke=1)

    def cell(self, right, y, w, h, bg, fg, lines, bold=False, indent=None):
        self._rect(right-w, y, w, h, bg)
        for i, line in enumerate(lines):
            baseline = H-y-h/2-3.6 + ((len(lines)-1)/2-i)*LEADING
            text(self.pdf, right-w/2 if indent is None else right-indent-4, baseline, line, 11, fg, bold,
                 "center" if indent is None else "right", max_width=w-8-(indent or 0), prepared=True)

    def _cards(self, y, cards, h, size):
        width = WIDTH/len(cards)
        for j, (title, value, fg, bg) in enumerate(cards):
            x = RIGHT-(j+1)*width
            self._rect(x, y, width, h, bg)
            text(self.pdf, x+width/2, H-y-h*.34, title, 10.8, fg, True, "center", max_width=width-10)
            text(self.pdf, x+width/2, H-y-h*.78, value, size, fg, True, "center", max_width=width-10)

    def _frame(self):
        p, r = self.pdf, self.r
        t = r["totals"]
        self.logo.draw(p, RIGHT-82, H-12, 80, 46)
        text(p, W/2, H-33, TITLE, 21, GREEN, True, "center")
        closing = "بعد قيد الإقفال" if r["include_closing"] else "قبل قيد الإقفال"
        text(p, W/2, H-53, f"في {r['as_of']:%d/%m/%Y}    •    {closing}    •    بالجنيه المصري",
             11, NAVY, True, "center")
        text(p, LEFT, H-39, "قائمة المركز المالي", 13, GREEN, True, "left")
        box(p, LEFT, H-64, WIDTH, 1.6, GREEN)
        text(p, RIGHT, H-80, LEVELS[self.level]+"   •   القيود المرحّلة فقط", 10, MUTED, True)
        hint = "عمود % من إجمالي الأصول   •   " if "pct" in self.columns else ""
        text(p, LEFT, H-80, hint+"المبالغ بين قوسين تُخصم", 10, MUTED, False, "left")
        self._cards(92, [("إجمالي الأصول", paren(t["assets"]), GREEN, MINT),
                         ("إجمالي الخصوم", paren(t["liab"]), BLUE, SKY),
                         ("حقوق الملكية", paren(t["eq"]), PURPLE, LILAC),
                         ("رأس المال العامل", paren(t["wc"]), WHITE, NAVY)], 46, 16)
        ok = r["balanced"]
        fg = GREEN if ok else RED
        self._rect(LEFT, 462, WIDTH, 29, MINT if ok else "#FEECEC")
        sign = "=" if ok else "≠"
        text(p, RIGHT-11, H-480, "الأصول " + sign + " الخصوم + حقوق الملكية", 11.5, fg, True, max_width=196)
        equation = f"{paren(t['assets'])}   {sign}   {paren(t['liab'])}   +   {paren(t['eq'])}"
        text(p, LEFT+WIDTH*.45, H-481, equation, 14, NAVY, True, "center", max_width=370)
        text(p, LEFT+12, H-480, "متوازنة" if ok else "فرق " + paren(t["diff"]), 12, fg, True, "left", 148)
        self._cards(500, [(item["name"], ratio_text(item), GREEN if i<3 else BLUE, MINT if i<3 else SKY)
                          for i, item in enumerate(r["ratios"])], 43, 14)
        box(p, LEFT, H-554, WIDTH, .75, GRID)
        text(p, RIGHT, H-572, "بيانات تجريبية" if self.demo else TITLE, 10, GREEN, True)
        if r["carried"]:
            note = f"نتيجة سنوات سابقة لم تُقفل ضمن حقوق الملكية   {paren(r['carried'])} جنيه"
            text(p, W/2, H-572, note, 10, MUTED, False, "center", max_width=490)
        text(p, LEFT, H-572, f"صفحة {p.getPageNumber()}", 10, GREEN, True, "left")

    def draw(self, rows):
        sides = [_Side(k, rows[k], self.columns, self.level, self.check) for k in SIDES]
        for index, pages in enumerate(zip_longest(*(side.pages() for side in sides))):
            self.check()
            if index:
                self.pdf.showPage()
            self._frame()
            height = max(_Side.preferred_height(page) for page in pages)
            for side, page in zip(sides, pages, strict=True):
                side.draw(self, page, height)
            if not self.r["accounts"] and not self.r["totals"]["profit"] and not self.r["carried"]:
                text(self.pdf, W/2, H-340, "لا توجد أرصدة في التاريخ المحدد", 13, MUTED, True, "center")


def balance_sheet_pdf(result, company, shown_columns, *, level, open_groups, demo=False,
                      first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    rows = {side: visible_rows(result, side, level, open_groups) for side in SIDES}

    def draw(pdf):
        _Report(pdf, result, logo, dict(shown_columns), level, demo, cancelled).draw(rows)

    return render_report(draw, sum(map(len, rows.values())), first_page=first_page,
                         cancelled=cancelled, initial_font=FONTS[0])
