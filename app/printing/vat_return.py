"""طباعة إقرار الشهر. الملخص جنبًا إلى جنب، ثم المستندات وحسابات الضريبة والمراجعة."""
from concurrent.futures import CancelledError
from decimal import Decimal
from functools import lru_cache

from app.printing.batches import tracked
from app.printing.arial import FONTS, LEFT, RED, RIGHT, WIDTH, register, text, wrap
from app.printing.header import CompanyLogo
from app.printing.reports import H, W, box, render_report
from app.services.vat_return_service import MONEY, SCOPES, SIDES, ZERO

NAVY, GREEN, BLUE, MUTED = "#14324B", "#116951", "#215891", "#415970"
MINT, SKY, PALE, SAND, AMBER = "#E4F4ED", "#E8F1FC", "#F3F6F9", "#FFF3DC", "#924C0A"
WHITE, GRID = "white", "#849AAA"
TITLE = "إقرار ضريبة القيمة المضافة"
HALF = (WIDTH - 12) / 2
BOTTOM, LEADING = 548, 12
WEIGHTS = dict(item=80, count=27, taxable=61, zero=44, exempt=44, base=61, vat=57)
REFERENCE = (("entry_date", "التاريخ", 48), ("ref", "المرجع", 96))
DOCS = (*REFERENCE, ("source", "المصدر", 75), ("description", "البيان", 158),
        ("codes", "أكواد الضريبة", 80), ("taxable", "خاضع", 73), ("zero", "صفري", 61),
        ("exempt", "معفى", 61), ("base", "قبل الضريبة", 73), ("vat", "ض.ق.م", 72))
LEDGER = (*REFERENCE, ("description", "البيان", 245), ("accounts", "حساب الضريبة", 95),
          ("debit", "مدين ضريبة", 87), ("credit", "دائن ضريبة", 87), ("effect", "أثر الصافي", 90))
REVIEW = (*REFERENCE, ("note", "سبب المراجعة", 225), ("uncoded", "بدون كود", 75),
          ("expected", "ضريبة المستند", 82), ("included", "ضمن الإقرار", 70), ("gap", "أثر الفرق", 79))


def _fmt(v):
    if isinstance(v, Decimal):
        return f"{v:,.2f}"
    return "" if v is None else str(v)


class _VatReport:
    def __init__(self, pdf, result, logo, columns, demo, cancelled):
        self.pdf, self.r, self.logo = pdf, result, logo
        self.demo, self.cancelled = demo, cancelled
        self.page = 0
        self.wrap = lru_cache(maxsize=2048)(wrap)
        self.columns = dict(columns)
        rates = result["rates"]
        if "taxable" in self.columns and len(rates) == 1:
            self.columns["taxable"] += f" \u200e{rates[0].normalize():f}%\u200e"
        self.net = ("صافي جزئي" if result["scope"] == "trade" else "صافي الشهر")
        self.summary = (("المستندات المشمولة", result["count"], NAVY, PALE),
                        ("ضريبة المخرجات", result["output"], GREEN, MINT),
                        ("ضريبة المدخلات", result["input"], BLUE, SKY),
                        (self.net + " • " + result["state"], result["net"], WHITE, NAVY))
        self.match = (("صافي حركة الدفتر", result["ledger"], NAVY, PALE),
                      ("صافي الإقرار" if result["scope"] == "all" else self.net, result["net"], GREEN, MINT),
                      ("الفرق بين الدفتر والإقرار", result["gap"], AMBER, SAND),
                      ("حركات للمراجعة", len(result["review"]), AMBER, SAND))
        pdf.setTitle(TITLE)

    def _check(self):
        if self.cancelled and self.cancelled():
            raise CancelledError

    def _rect(self, x, y, w, h, fill):
        box(self.pdf, x, H-y, w, h, fill)
        self.pdf.setLineWidth(.65)
        self.pdf.setStrokeColor(GRID)
        self.pdf.rect(x, H-y-h, w, h, fill=0, stroke=1)

    def _row(self, y, values, weights, height, bg=WHITE, fg=NAVY, size=10, bold=False, *,
             right=RIGHT, width=WIDTH, align=(0,), emphasis=()):
        unit = width / sum(weights)
        for j, (value, weight) in enumerate(zip(values, weights, strict=True)):
            w = unit * weight
            self._rect(right-w, y, w, height, bg)
            color = RED if fg != WHITE and isinstance(value, Decimal) and value < 0 else fg
            lines = value if isinstance(value, list) else [_fmt(value)]
            for n, line in enumerate(lines):
                baseline = H-y-height/2-size*.33 + ((len(lines)-1)/2-n)*LEADING
                text(self.pdf, right-3 if j in align else right-w/2, baseline, line, size, color,
                     bold or j in emphasis, "right" if j in align else "center", max_width=w-6,
                     prepared=isinstance(value, list))
            right -= w
        return y + height

    def _cards(self, y, cards, height):
        w = WIDTH/len(cards)
        for j, (title, value, fg, bg) in enumerate(cards):
            x = RIGHT - (j+1)*w
            self._rect(x, y, w, height, bg)
            text(self.pdf, x+w/2, H-y-height*.34, title, 11, fg, True, "center", max_width=w-10)
            text(self.pdf, x+w/2, H-y-height*.78, _fmt(value), 16, fg, True, "center", max_width=w-10)
        return y + height

    def _header(self, section, cards):
        self._check()
        if self.page:
            self.pdf.showPage()
        self.page += 1
        r = self.r
        self.logo.draw(self.pdf, RIGHT-80, H-13, 78, 44)
        text(self.pdf, W/2, H-34, TITLE, 20, GREEN, True, "center")
        subtitle = f"{r['month']:%m/%Y}   •   {SCOPES[r['scope']]}   •   بالجنيه المصري"
        text(self.pdf, W/2, H-54, subtitle, 11, NAVY, True, "center")
        text(self.pdf, LEFT, H-32, section, 13, GREEN, True, "left")
        text(self.pdf, LEFT, H-51, "قيود مرحّلة فقط", 10, MUTED, True, "left")
        box(self.pdf, LEFT, H-65, WIDTH, 1.6, GREEN)
        box(self.pdf, LEFT, H-555, WIDTH, .7, GRID)
        text(self.pdf, RIGHT, H-573, "بيانات تجريبية" if self.demo else TITLE, 10, MUTED, True)
        text(self.pdf, W/2, H-573, "يخصّ الإقرار حركة الشهر فقط، دون رصيد سابق أو سداد.", 10, MUTED, False, "center")
        text(self.pdf, LEFT, H-573, f"صفحة {self.page}", 10, GREEN, True, "left")
        return self._cards(81 if self.page == 1 else 77, cards, 54 if self.page == 1 else 45) + 12

    def _panel(self, side, right, color, tint):
        rows = self.r["panels"][side]
        accounts = {d["accounts"] for d in rows[-1]["records"] if d["accounts"]}
        title = "ضريبة " + SIDES[side]
        if len(accounts) == 1:
            title += "   •   " + accounts.pop()
        weights = [WEIGHTS[k] for k in self.columns]
        pos = dict(right=right, width=HALF)
        y = self._row(151, [title], [1], 26, color, WHITE, 11, True, **pos)
        y = self._row(y, self.columns.values(), weights, 26, tint, color, 9.4, True, **pos)
        height = min(36, 156 / len(rows))
        for n, row in enumerate(rows):
            bg, fg = (PALE if n % 2 else WHITE), NAVY
            if row["total"]:
                bg, fg = color, WHITE
            elif row["level"] == "subtotal":
                bg, fg = tint, color
            y = self._row(y, [row[k] for k in self.columns], weights, height, bg, fg, 9.4,
                          row["level"] != "source", emphasis=(len(weights)-1,), **pos)

    def _summary(self):
        self._header("ملخص الإقرار", self.summary)
        r = self.r
        self._panel("output", RIGHT, GREEN, MINT)
        self._panel("input", LEFT+HALF, BLUE, SKY)
        if not r["count"]:
            self._row(375, ["لا توجد مستندات ضريبية مطابقة للشهر والمصادر المختارة."],
                      [1], 47, PALE, MUTED, 13, True, align=())
        else:
            a, b, c = (_fmt(r[k]) for k in ("output", "input", "net"))
            if r["input"] < 0:
                b = f"({b})"
            equation = f"{a}  -  {b}  =  {c}"
            self._rect(LEFT, 375, WIDTH, 47, MINT)
            text(self.pdf, RIGHT-14, H-404, self.net + " • " + r["state"], 14, GREEN, True, max_width=154)
            text(self.pdf, W/2, H-405, equation, 19, NAVY, True, "center", max_width=436)
            text(self.pdf, LEFT+14, H-404, "جنيه مصري", 12, GREEN, True, "left")
        self._cards(438, self.match, 53)
        excluded = [d for d in r["review"] if not d["included"] and d["effect"]]
        if len(excluded) == 1:
            d = excluded[0]
            self._row(505, ["سبب فرق الدفتر", d["note"], d["ref"], r["gap"]],
                      [18, 54, 12, 16], 28, SAND, AMBER, 11, True, align=(0, 1))
        elif r["review"]:
            self._row(505, ["راجع أسباب المراجعة وأثر كل حركة على الفرق في آخر التقرير."],
                      [1], 28, SAND, AMBER, 11, True, align=())
        else:
            self._row(505, ["حركة الدفتر مطابقة لصافي الإقرار."], [1], 28, MINT, GREEN, 11, True, align=())

    def _details(self, section, columns, records, cards, y=None):
        keys, labels, weights = zip(*columns)
        review = columns is REVIEW
        totals = dict.fromkeys(("gap",) if review else ("debit", "credit", "effect"), ZERO)
        vat = dict.fromkeys(SIDES, ZERO)
        align = tuple(j for j, k in enumerate(keys) if k in ("description", "note", "source"))
        emphasis = (1, len(keys)-1)
        color = AMBER if review else NAVY

        def heading(top, carry=False, ref=None):
            if top is None or top+86 > BOTTOM:
                top = self._header(section, cards)
            if review:
                text(self.pdf, RIGHT, H-top-14, section, 13, AMBER, True)
                top += 22
            top = self._row(top, labels, weights, 23, color, WHITE, 10, True, align=align)
            if carry:
                label = "منقول" + ("   •   تابع " + str(ref) if ref else "")
                top = balance(top, label, SKY, BLUE)
            return top

        def balance(top, label, bg, fg):
            # مبالغ المستندات تُنقل لكل جانب على حدة، لأن ضريبة المدخلات تخصم من الصافي.
            if columns is DOCS:
                return self._row(top, [label, "ضريبة المخرجات", vat["output"],
                                       "ضريبة المدخلات", vat["input"]],
                                 [35, 17, 15, 17, 16], 21, bg, fg, 10, True)
            n = len(totals)
            return self._row(top, [label, *totals.values()], [sum(weights[:-n]), *weights[-n:]],
                             21, bg, fg, 10, True)

        y = heading(y)
        reserve = 46 if columns is DOCS else 21
        for index, row in enumerate(tracked(records)):
            self._check()
            values = dict(row, entry_date=row["entry_date"].strftime("%d/%m"),
                          included="نعم" if row["included"] else "لا",
                          gap=ZERO if row["included"] else row["effect"])
            cells = []
            for j, key in enumerate(keys):
                v = values[key]
                if isinstance(v, str):
                    v = self.wrap(v, WIDTH*weights[j]/sum(weights)-6, 10, j in emphasis)
                cells.append(v)
            lines = max(len(v) for v in cells if isinstance(v, list))
            bottom = BOTTOM - (reserve if index+1 == len(records) else 0)
            if index and y+lines*LEADING+8 > bottom:
                y = heading(None, True)
            bg = PALE if index % 2 else WHITE
            if not row["included"]:
                bg = SAND
            offset = 0
            while offset < lines:
                self._check()
                count = min(lines-offset, int((bottom-y-8)//LEADING))
                fragment = [v[offset:offset+count] if isinstance(v, list) else "" if offset else v for v in cells]
                y = self._row(y, fragment, weights, count*LEADING+8, bg, align=align, emphasis=emphasis)
                if not offset:
                    if columns is DOCS:
                        vat[row["side"]] += row["vat"]
                    else:
                        for key in totals:
                            totals[key] += values[key]
                offset += count
                if offset < lines:
                    y = heading(None, True, row["ref"])
        if columns is DOCS:
            for side, bg, fg in (("output", MINT, GREEN), ("input", SKY, BLUE)):
                total = self.r["panels"][side][-1]
                label = f"{total['item']}   •   عدد المستندات {total['count']}"
                y = self._row(y, [label, *(total[k] for k in MONEY)], [sum(weights[:5]), *weights[5:]],
                              23, bg, fg, 10, True)
            return y
        return balance(y, "إجمالي فرق الدفتر" if review else "إجمالي حركة حسابات الضريبة", MINT, GREEN)

    def draw(self):
        self._summary()
        if self.r["docs"]:
            self._details("تفاصيل المستندات", DOCS, self.r["docs"], self.summary)
        if self.r["movements"]:
            y = self._details("حركة حسابات الضريبة", LEDGER, self.r["movements"], self.match)
            if self.r["review"]:
                self._details("أسباب المراجعة", REVIEW, self.r["review"], self.match, y+9)


def vat_pdf(result, company, shown_columns, *, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        _VatReport(pdf, result, logo, shown_columns, demo, cancelled).draw()

    return render_report(draw, sum(len(result[k]) for k in ("docs", "movements", "review")), first_page=first_page,
                         cancelled=cancelled, initial_font=FONTS[0])
