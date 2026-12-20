"""قائمة الدخل الكلاسيكية. تعتمد القيم والنسب ومستويات العرض على خدمة القائمة."""
from concurrent.futures import CancelledError
from decimal import Decimal
from typing import Any

from app.printing.batches import tracked
from app.printing.arial import (
    DARK, FONTS, GREEN, INK, LEFT, LIGHT, MUTED, RED, RIGHT, WIDTH,
    card_background, grid, register, text, wrap,
)
from app.printing.header import CompanyLogo
from app.printing.reports import H, W, box, render_report
from app.services.errors import BusinessError
from app.services.income_statement_service import visible_rows

NAVY = "#142B40"
HEIGHT, LEADING, BOTTOM = 18.6, 12, 37
FONT = 10.5


def paren(value: Any) -> str:
    """المبلغ: السالب بين قوسين · الصفر «—»."""
    if value is None:
        return ""
    v = Decimal(value)
    if abs(v) < Decimal("0.005"):
        return "—"
    return f"({-v:,.2f})" if v < 0 else f"{v:,.2f}"


def percent(value: Any) -> str:
    if value is None:
        return ""
    v = Decimal(value)
    return f"({-v:,.1f}%)" if v < 0 else f"{v:,.1f}%"


def _cards(pdf, top, result, cards):
    totals = result["totals"]
    amounts = {"ns": totals["ns"], "gp": totals["gp"], "opex": -totals["opex"], "np": result["final"]}
    width = (WIDTH - 7 * (len(cards) - 1)) / len(cards)
    for i, (key, label, bar, fg, bg) in enumerate(cards):
        if key == "np":
            if result["loss"]:
                label, bar, fg, bg = "صافي الخسارة", "#DC2626", RED, "#FEF2F2"
            if result["has_tax"]:
                label += " بعد الضريبة"
        right = RIGHT - i * (width + 7)
        card_background(pdf, right, top, width, bar, bg)
        text(pdf, right - 10, top - 17, label, 10, MUTED, True, max_width=width - 20)
        text(pdf, right - 10, top - 37, paren(amounts[key]), 16, fg, True, max_width=width - 20)


def _fx_strip(pdf, top, fx):
    labels = ("فروق العملة ضمن نتائج الفترة", "المحققة   " + paren(fx["real"]["net"]),
              "غير المحققة   " + paren(fx["unreal"]["net"]), "الصافي   " + paren(fx["net"]))
    widths = [WIDTH * f for f in (.29, .22, .27, .22)]
    box(pdf, LEFT, top, WIDTH, 26, "#FFF8E9")
    grid(pdf, top, 26, widths, "#E7C68E")
    x = RIGHT
    for label, width in zip(labels, widths, strict=True):
        text(pdf, x - 7, top - 16.5, label, FONT, "#995419", True, max_width=width - 14)
        x -= width


class _IncomeReport:
    def __init__(self, pdf, result, logo, columns, cards, scope, demo, cancelled):
        self.pdf, self.result, self.logo = pdf, result, logo
        self.cards, self.demo, self.cancelled = cards, demo, cancelled
        self.page = 0
        self.scope = wrap("   •   ".join(scope), WIDTH - 145, 10, True)
        self.columns = dict(columns)
        self.columns["amount"] = "المبلغ"
        self.widths = {"code": .11 * WIDTH, "amount": .22 * WIDTH, "pct": .20 * WIDTH}
        self.widths["name"] = WIDTH - sum(w for k, w in self.widths.items() if k in self.columns)
        self.grid = [self.widths[k] for k in self.columns]
        self.section = ""
        self.subtotal = None
        pdf.setTitle("قائمة الدخل")

    def _check(self):
        if self.cancelled and self.cancelled():
            raise CancelledError

    def _header(self, continuation=""):
        self._check()
        pdf, r = self.pdf, self.result
        if self.page:
            pdf.showPage()
        self.page += 1
        self.logo.draw(pdf, RIGHT - 84, H - 10, 84, 59)
        text(pdf, W / 2, H - 35, "قائمة الدخل", 22, GREEN, True, "center")
        dates = f"من {r['date_from']:%d/%m/%Y} إلى {r['date_to']:%d/%m/%Y}"
        text(pdf, W / 2, H - 55, dates, 11, INK, True, "center")
        text(pdf, LEFT, H - 32, "القائمة الكلاسيكية", 13, GREEN, True, "left")
        text(pdf, LEFT, H - 53, "القوائم المالية", 11, MUTED, True, "left")
        box(pdf, LEFT, H - 71, WIDTH, 1.6, GREEN)
        text(pdf, LEFT, H - 88, "المبالغ بالجنيه المصري", 10, MUTED, True, "left")
        for i, line in enumerate(self.scope):
            text(pdf, RIGHT, H - 88 - i * LEADING, line, 10, MUTED, True, prepared=True)
        top = H - 98 - (len(self.scope) - 1) * LEADING
        if top < BOTTOM + 77 + 4 * HEIGHT + 35:
            raise BusinessError("نص فلاتر قائمة الدخل أطول من مساحة رأس الصفحة.")
        _cards(pdf, top, r, self.cards)
        y = top - 55
        box(pdf, LEFT, y, WIDTH, 22, GREEN)
        grid(pdf, y, 22, self.grid, DARK)
        x = RIGHT
        for key, title in self.columns.items():
            width = self.widths[key]
            text(pdf, x - 7, y - 14.5, title, FONT, "white", True, max_width=width - 14)
            x -= width
        box(pdf, LEFT, 31, WIDTH, 1, "#CBD5E1")
        text(pdf, RIGHT, 14, "قائمة الدخل" + ("   •   بيانات تجريبية" if self.demo else ""), 9, MUTED, True)
        text(pdf, W / 2, 14, "القيود المرحّلة فقط، دون قيد الإقفال   •   المبالغ بين قوسين تخصم من الربح",
             9, MUTED, False, "center")
        text(pdf, LEFT, 14, f"صفحة {self.page}", 10, GREEN, True, "left")
        y -= 22
        if self.page > 1:
            # المجاميع مرحلية وتتضمن ما سبقها، فلا نجمعها مع الحسابات الفرعية مرة أخرى.
            parts = [continuation or self.section]
            if self.subtotal:
                parts.append("منقول • " + self.subtotal)
            box(pdf, LEFT, y, WIDTH, HEIGHT, "#EFF6FF")
            grid(pdf, y, HEIGHT, [WIDTH])
            text(pdf, RIGHT - 7, y - 13, "     /     ".join(filter(None, parts)), 10, "#1D4ED8", True,
                 max_width=WIDTH - 14)
            y -= HEIGHT
        return y

    def _row(self, y, row, lines, indent, continued):
        kind = row["kind"]
        height = HEIGHT + LEADING * (len(lines) - 1)
        if kind == "section":
            box(self.pdf, LEFT, y, WIDTH, height, "#F0F4F8")
            grid(self.pdf, y, height, [WIDTH])
            box(self.pdf, RIGHT - 3, y, 3, height, "#0F766E")
            text(self.pdf, RIGHT - 7, y - 13, row["name"], FONT, NAVY, True)
            return y - height
        bold = kind in ("subtotal", "net")
        bg, fg = "white", INK
        if kind == "subtotal":
            bg, fg = LIGHT, DARK
        if kind == "net":
            bg, fg = ("#7F1D1D" if row["loss"] else NAVY), "white"
        box(self.pdf, LEFT, y, WIDTH, height, bg)
        grid(self.pdf, y, height, self.grid)
        x = RIGHT
        for key in self.columns:
            width = self.widths[key]
            if key == "name":
                for i, line in enumerate(lines):
                    text(self.pdf, x - 7 - indent, y - 12.8 - LEADING * i, line, FONT, fg, bold, prepared=True)
            elif not continued:
                if key == "code":
                    value, color = row["code"], MUTED
                else:
                    value = paren(row["amount"]) if key == "amount" else percent(row["pct"])
                    color = RED if not bold and row["amount"] < 0 else fg
                text(self.pdf, x - 7, y - height / 2 - 3.5, value, FONT, color, bold, max_width=width - 14)
            x -= width
        return y - height

    def _lines(self, row):
        name = row["name"]
        bold = row["kind"] in ("net", "subtotal")
        if bold:
            name = name.replace("الضرايب", "الضريبة")
        indent = row["depth"] * 14
        return name, indent, wrap(name, self.widths["name"] - 14 - indent, FONT, bold)

    def draw(self, rows):
        top = y = self._header()
        if not self.result["accounts"]:
            grid(self.pdf, y, 32, [WIDTH])
            text(self.pdf, W / 2, y - 20, "لا توجد حركة على حسابات الإيرادات والمصروفات في الفترة المحددة",
                 11, MUTED, False, "center")
            return
        fx = self.result["fx"]
        footer = 35 if fx["any"] else 0
        for i, row in enumerate(tracked(rows)):
            self._check()
            kind = row["kind"]
            name, indent, lines = self._lines(row)
            # لا تترك عنوان القسم وحده أو تفصل آخر بند عن صافي الربح وشريط العملة.
            reserve = footer if i == len(rows) - 1 else 0
            if i == len(rows) - 2:
                reserve = HEIGHT + footer
            if kind == "section":
                self.section = ""
                next_lines = self._lines(rows[i + 1])[2]
                reserve = HEIGHT + LEADING * (len(next_lines) - 1)
                if i == len(rows) - 3:
                    reserve += HEIGHT + footer
            if y != top and y - HEIGHT - LEADING * (len(lines) - 1) < BOTTOM + reserve:
                top = y = self._header()
            if kind == "section":
                self.section = name
                reserve = 0
            offset = 0
            while offset < len(lines):
                count = 1 + int((y - BOTTOM - reserve - HEIGHT) // LEADING)
                fragment = lines[offset:offset + count]
                y = self._row(y, row, fragment, indent, offset > 0)
                offset += len(fragment)
                if offset < len(lines):
                    ref = row["code"] if "code" in self.columns and row["code"] else name[:40]
                    top = y = self._header("تابع " + ref)
            if kind == "subtotal":
                self.subtotal = f"{name}   {paren(row['amount'])}"
        if fx["any"]:
            _fx_strip(self.pdf, y - 9, fx)


def income_pdf(result, company, shown_columns, *, level, open_groups, scope, cards, demo=False,
               first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    rows = visible_rows(result, level, open_groups)

    def draw(pdf):
        _IncomeReport(pdf, result, logo, shown_columns, cards, scope, demo, cancelled).draw(rows)

    return render_report(draw, len(rows), first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
