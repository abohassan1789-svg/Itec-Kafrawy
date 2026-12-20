"""قائمة التغيرات في حقوق الملكية، النموذج ١. كل تبويب يطبع باختياراته."""
from concurrent.futures import CancelledError
from decimal import Decimal

from app.printing.batches import tracked
from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text, wrap
from app.printing.header import CompanyLogo
from app.printing.reports import H, box, render_report
from app.services.equity_statement_service import HEADINGS, has_other, matrix_rows, partner_columns

TITLE = "قائمة التغيرات في حقوق الملكية"
NAVY, GREEN, RED = "#142F47", "#086552", "#A22C2C"
PALE, MINT, WHITE = "#EFF4F8", "#E4F4EE", "#FFFFFF"
COLORS = {"head": (NAVY, WHITE), "opening": (PALE, NAVY), "net": (MINT, GREEN),
          "closing": (GREEN, WHITE), "warning": ("#FFEEEE", RED)}
EXPANSIONS = ("الإجمالي فقط", "رأس المال", "الجاري", "رأس المال والجاري")
BOTTOM, STEP = 546, 13
ZERO = Decimal(0)


def amount(value):
    return f"({-value:,.2f})" if value < 0 else f"{value:,.2f}"


def widths(weights):
    unit = WIDTH / sum(weights)
    return [v * unit for v in weights]


class _Equity:
    def __init__(self, pdf, result, logo, columns, summary, expand, demo, cancelled):
        self.pdf, self.r, self.logo = pdf, result, logo
        self.columns, self.summary, self.expand = dict(columns), summary, expand
        self.demo, self.cancelled = demo, cancelled
        self.page = 0
        self.opening = sum(result["opening"].values())
        self.ending = sum(result["ending"].values())
        self.bs_diff = self.ending - result["control"]
        self.income_diff = result["profit"] - result["income_control"]
        pdf.setTitle(TITLE)

    def _header(self):
        p, r = self.pdf, self.r
        if self.page:
            p.showPage()
        self.page += 1
        partners = self.expand is not None
        tab = "تفاصيل الشركاء" if partners else "مصفوفة التغيّرات"
        mode = EXPANSIONS[self.expand] if partners else "الملخص" if self.summary else "كل الحركات"
        state = "بعد الإقفال" if r["include_closing"] else "قبل الإقفال"
        dates = f"من {r['date_from']:%d/%m/%Y} إلى {r['date_to']:%d/%m/%Y}     •     {state}     •     بالجنيه المصري"
        self.logo.draw(p, RIGHT-78, H-11, 78, 49)
        text(p, LEFT, H-29, tab, 13, GREEN, True, "left")
        text(p, LEFT, H-50, mode, 11, NAVY, True, "left")
        text(p, LEFT+WIDTH/2, H-31, TITLE, 20, GREEN, True, "center")
        text(p, LEFT+WIDTH/2, H-52, dates, 11, NAVY, True, "center")
        box(p, LEFT, H-64, WIDTH, 1.7, GREEN)
        box(p, LEFT, H-555, WIDTH, .8, "#97AAB9")
        text(p, LEFT, H-573, f"صفحة {self.page}", 10, NAVY, True, "left")
        text(p, RIGHT, H-573, "بيانات تجريبية" if self.demo else TITLE, 10, GREEN, True)
        note = ("النسبة من رأس المال آخر المدة." if partners else
                "التحويلات الداخلية لا تغيّر إجمالي حقوق الملكية.")
        text(p, LEFT+WIDTH/2, H-573, note+" الأرقام بين قوسين تُخصم من الرصيد.", 10, NAVY, False, "center")
        self.y = 78

    def _row(self, cells, sizes, height, kind="", font=11, *, center=False):
        if self.cancelled and self.cancelled():
            raise CancelledError
        bg, fg = COLORS.get(kind, ("#F8FAFC" if kind == "alt" else WHITE, NAVY))
        top = H-self.y
        box(self.pdf, LEFT, top, WIDTH, height, bg)
        grid(self.pdf, top, height, sizes)
        right = RIGHT
        for j, (value, width) in enumerate(zip(cells, sizes, strict=True)):
            numeric = isinstance(value, Decimal)
            lines = value if isinstance(value, list) else [amount(value) if numeric else value]
            ink = RED if fg != WHITE and ((numeric and value < 0) or value == "عليه") else fg
            align = j == 0 and not center
            for i, line in enumerate(lines):
                base = top-height/2-font*.33+((len(lines)-1)/2-i)*STEP
                text(self.pdf, right-6 if align else right-width/2, base, line, font, ink,
                     kind in COLORS or j in (0, len(cells)-1), "right" if align else "center",
                     max_width=width-10, prepared=isinstance(value, list))
            right -= width
        self.y += height

    def _matrix(self):
        r = self.r
        cards = [("رصيد أول المدة", self.opening), ("صافي معاملات الشركاء", r["external"]),
                 ("صافي خسارة الفترة" if r["profit"] < 0 else "صافي ربح الفترة", r["profit"]),
                 ("رصيد آخر المدة", self.ending)]
        w = WIDTH/4
        for i, (label, value) in enumerate(cards):
            x = RIGHT-w*(i+1)
            box(self.pdf, x, H-self.y, w, 51, (PALE, MINT, PALE, GREEN)[i])
            text(self.pdf, x+w/2, H-self.y-17, label, 11, WHITE if i == 3 else GREEN, True, "center")
            ink = WHITE if i == 3 else RED if value < 0 else NAVY
            text(self.pdf, x+w/2, H-self.y-40, amount(value), 15, ink, True, "center", max_width=w-10)
        grid(self.pdf, H-self.y, 51, [w]*4)
        self.y += 65
        if not has_other(r):
            self.columns.pop("other", None)
        sizes = widths([1.68]+[1]*(len(self.columns)-2)+[1.16])
        rows = matrix_rows(r, self.summary)
        height = min(30, (BOTTOM-self.y-86)/(len(rows)+1))
        self._row(list(self.columns.values()), sizes, height, "head", 11.4)
        for i, row in enumerate(rows):
            kind = row["kind"]
            if kind == "movement":
                kind = "alt" if i % 2 else ""
            values = [row[k] if row[k] or k == "total" or row["kind"] != "movement" else "—"
                      for k in self.columns]
            self._row(values, sizes, height, kind, 11.4)
            if not i and not r["moves"]:
                self._row(["لا توجد حركات خلال الفترة"], [WIDTH], 30, center=True)
        self.y += 14
        sizes = widths([2.4, 1.2, 1.2, 1])
        self._row(["المطابقة", "قيمة القائمة", "قيمة المرجع", "الفرق"], sizes, 24, "head")
        label = "صافي خسارة الفترة" if r["profit"] < 0 else "صافي ربح الفترة"
        self._row([label+" مع قائمة الدخل", r["profit"], r["income_control"], self.income_diff],
                  sizes, 24, "warning" if self.income_diff else "")
        self._row(["حقوق الملكية مع الميزانية العمومية", self.ending, r["control"], self.bs_diff],
                  sizes, 24, "warning" if self.bs_diff else "net")

    def _partners(self):
        r = self.r
        sizes = widths([1.64, 1, 1, 1])
        self._row(["مكونات حقوق الملكية", "أول المدة", "صافي التغيّر", "آخر المدة"], sizes, 23, "head")
        for j, (k, label) in enumerate(HEADINGS.items()):
            if k != "other" or has_other(r):
                self._row([label, r["opening"][k], r["changes"][k], r["ending"][k]], sizes, 23,
                          "alt" if j % 2 else "")
        self._row(["إجمالي حقوق الملكية", self.opening, self.ending-self.opening, self.ending],
                  sizes, 23, "closing")
        if not r["moves"]:
            self._row(["لا توجد حركات خلال الفترة"], [WIDTH], 24, center=True)
        for bit, key in ((1, "capital"), (2, "partner")):
            if self.expand & bit:
                self._section(key, bit == 2 or self.expand == 1)
        self.y += 10
        warning = self.bs_diff or self.income_diff
        self._row(["الفرق مع الميزانية", self.bs_diff, "الفرق مع قائمة الدخل", self.income_diff],
                  widths([1.4, 1, 1.4, 1]), 26, "warning" if warning else "net", center=True)

    def _section(self, key, last):
        rows = self.r["details"][key]
        columns = dict(partner_columns(key, rows, self.columns))
        weights = {"name": 1.98, "transfer": 1.12, "ending": 1.12}
        sizes = widths([weights.get(k, 1) for k in columns])
        font = 10.7
        headers = [HEADINGS[key], *list(columns.values())[1:]]
        headings = [wrap(s, w-10, font, True) for s, w in zip(headers, sizes)]
        head_height = max(25, max(map(len, headings))*STEP+6)
        tail = 25 + (36 if last else 0)
        carry = {k: ZERO for k in columns if k not in ("name", "side", "percent")}

        def cells(row, label):
            result = [label]
            for k in tuple(columns)[1:]:
                value = row.get(k)
                if k == "percent":
                    value = "—" if value is None else f"{value:.2f}%"
                elif k == "side":
                    value = value or "—"
                elif not value and k not in ("opening", "ending"):
                    value = "—"
                result.append(value)
            return result

        def start_page(ref=None):
            self._header()
            self._row(headings, sizes, head_height, "head", font)
            if ref is not None:
                label = "إجمالي منقول" + (f"   •   تابع الشريك {ref}" if ref else "")
                self._row(cells(carry, label), sizes, 25, "opening", font)

        self.y += 10
        if self.y + head_height + 25 + tail > BOTTOM:
            start_page()
        else:
            self._row(headings, sizes, head_height, "head", font)
        if len(rows) == 1:
            self._row(["لا يوجد شركاء"], [WIDTH], 25, center=True)
        for i, person in enumerate(tracked(rows[:-1])):
            lines = wrap(person["name"], sizes[0]-12, font, True)
            reserve = tail if i == len(rows)-2 else 0
            # انقل الاسم كاملا إن أمكن، ولا يظهر المبلغ إلا مع أول جزء منه.
            needed = max(25, len(lines)*STEP+6) + reserve
            if self.y+needed > BOTTOM:
                if needed <= BOTTOM-78-head_height-25 or self.y+25 > BOTTOM:
                    start_page(0 if i else None)
                else:
                    lines = wrap(f"الشريك {i+1}  •  "+person["name"], sizes[0]-12, font, True)
            offset = 0
            while offset < len(lines):
                capacity = int((BOTTOM-self.y-6)//STEP)
                remaining = len(lines)-offset
                count = min(remaining, capacity)
                if count == remaining and self.y+max(25, count*STEP+6)+reserve > BOTTOM:
                    count -= 1
                if count < 1 or self.y+25 > BOTTOM:
                    start_page(i+1 if offset else 0)
                    continue
                name = lines[offset:offset+count]
                values = [name]+[""]*(len(columns)-1) if offset else cells(person, name)
                self._row(values, sizes, max(25, count*STEP+6), "alt" if i % 2 else "", font)
                if not offset:
                    for k in carry:
                        carry[k] += person[k]
                offset += count
                if offset < len(lines):
                    start_page(i+1)
        self._row(cells(rows[-1], rows[-1]["name"]), sizes, 25, "net", font)

    def draw(self):
        self._header()
        if self.expand is None:
            self._matrix()
        else:
            self._partners()


def equity_statement_pdf(result, company, shown_columns, *, summary=False, expand=None, demo=False,
                         first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    count = sum(len(result["details"][key]) for bit, key in ((1, "capital"), (2, "partner"))
                if expand and expand & bit)

    def draw(pdf):
        _Equity(pdf, result, logo, shown_columns, summary, expand, demo, cancelled).draw()

    return render_report(draw, count, first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
