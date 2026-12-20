"""طباعة التدفقات حسب النشاط، ثم التسويات ومطابقة نقدية الشركة (النموذج ٢)."""
from concurrent.futures import CancelledError
from decimal import Decimal
from functools import lru_cache

from app.printing.batches import tracked
from app.printing.arial import FONTS, LEFT, RED, RIGHT, WIDTH, grid, register, text, wrap
from app.printing.header import CompanyLogo
from app.printing.reports import H, W, box, render_report
from app.services.errors import BusinessError

TITLE = "قائمة التدفقات النقدية"
NAVY, GREEN, BLUE, MUTED = "#14324B", "#116951", "#215891", "#415970"
MINT, SKY, WHITE, PALE = "#E4F4ED", "#E8F1FC", "white", "#F3F6F9"
SAND, AMBER = "#FFF3DC", "#924C0A"
STYLES = {
    "op": ("أنشطة التشغيل", "التشغيل", GREEN, MINT),
    "inv": ("أنشطة الاستثمار", "الاستثمار", BLUE, SKY),
    "fin": ("أنشطة التمويل", "التمويل", "#5B4289", "#F2ECFA"),
    "mixed": ("نشاط مختلط", "النشاط المختلط", "#225C6D", "#E5F4F7"),
    "none": ("تدفقات غير مصنّفة", "البنود غير المصنّفة", MUTED, PALE),
}
WEIGHTS = dict(entry_date=10, entry_no=15, account=22, activity_name=12, item=24,
               description=27, source_no=15, counterpart=19, receipt=13, payment=13, net=16,
               adjustment=14, type=18, note=18)
LABELS = dict(account="الحساب النقدي", receipt="المقبوضات", payment="المدفوعات", net="صافي التدفق",
              type="نوع التسوية", note="التصنيف", adjustment="قيمة التسوية")
MONEY = ("receipt", "payment", "net")
ZERO = Decimal("0.00")
BOTTOM, STEP = 545, 12


def amount(value):
    return f"({-value:,.2f})" if value < 0 else f"{value:,.2f}"


def _widths(keys):
    unit = WIDTH / sum(WEIGHTS[k] for k in keys)
    return [WEIGHTS[k]*unit for k in keys]


class _CashFlow:
    def __init__(self, pdf, result, logo, columns, scope, demo, cancelled):
        self.pdf, self.r, self.logo = pdf, result, logo
        self.demo, self.cancelled = demo, cancelled
        self.wrap = lru_cache(maxsize=2048)(wrap)
        self.scope = wrap("   •   ".join(" ".join(part.split()) for part in scope), WIDTH-175, 10, True)
        if len(self.scope) > 12:
            raise BusinessError("نص البحث أطول من مساحة رأس الصفحة. اختصر البحث وأعد المحاولة.")
        # الرصيد الزمني لا يُجمع بعد إعادة ترتيب الحركات حسب النشاط.
        self.columns = {"net" if k == "balance" else k: title for k, title in columns}
        self.widths = _widths(self.columns)
        self.money = [k for k in MONEY if k in self.columns]
        self.size = 10.8 if len(columns) <= 7 else 9.3 if len(columns) <= 9 else 8.5
        self.pad = 4 if len(columns) <= 8 else 2
        self.carry = dict.fromkeys(MONEY, ZERO)
        self.adjusted = ZERO
        self.page = 0
        pdf.setTitle(TITLE)

    def _check(self):
        if self.cancelled and self.cancelled():
            raise CancelledError

    def _row(self, values, widths, height, bg, fg, *, bold=False, size=None, align=()):
        p, y = self.pdf, H-self.y
        box(p, LEFT, y, WIDTH, height, bg)
        grid(p, y, height, widths)
        right = RIGHT
        for index, (value, width) in enumerate(zip(values, widths, strict=True)):
            numeric = isinstance(value, Decimal)
            lines = value if isinstance(value, list) else [amount(value) if numeric else value]
            font = size or self.size
            ink = RED if numeric and value < 0 and fg != WHITE else fg
            for i, line in enumerate(lines):
                base = y-height/2-font*.33 + ((len(lines)-1)/2-i)*STEP
                text(p, right-self.pad if index in align else right-width/2, base, line, font, ink,
                     bold or (numeric and index == len(widths)-1),
                     "right" if index in align else "center", max_width=width-2*self.pad,
                     prepared=isinstance(value, list))
            right -= width
        self.y += height

    def _total(self, label, values, bg, fg, height=21):
        n = len(self.columns)-len(self.money)
        self._row([label, *(values[k] for k in self.money)], [sum(self.widths[:n]), *self.widths[n:]],
                  height, bg, fg, bold=True, align=(0,))

    def _headings(self, keys, widths, align, bg):
        labels = [LABELS.get(k) or self.columns[k] for k in keys]
        self._row(labels, widths, 23, bg, WHITE, bold=True, align=align)

    def _header(self, adjustment=False, ref="", carry=True):
        self._check()
        p, r = self.pdf, self.r
        if self.page:
            p.showPage()
        self.page += 1
        self.logo.draw(p, RIGHT-82, H-12, 80, 46)
        text(p, W/2, H-33, TITLE, 21, GREEN, True, "center")
        dates = f"من {r['date_from']:%d/%m/%Y} إلى {r['date_to']:%d/%m/%Y}    •    بالجنيه المصري"
        text(p, W/2, H-54, dates, 11, NAVY, True, "center")
        text(p, LEFT, H-30, "التدفقات حسب النشاط", 13, GREEN, True, "left")
        text(p, LEFT, H-51, "القيود المرحّلة فقط", 10, MUTED, True, "left")
        box(p, LEFT, H-64, WIDTH, 1.6, GREEN)
        text(p, LEFT, H-81, f"المعروض   {r['matches']:,} حركة", 10, MUTED, True, "left")
        for i, line in enumerate(self.scope):
            text(p, RIGHT, H-81-i*STEP, line, 10, MUTED, True, prepared=True)
        box(p, LEFT, H-554, WIDTH, .75, "#849AAA")
        text(p, LEFT, H-572, f"صفحة {self.page}", 10, GREEN, True, "left")
        text(p, RIGHT, H-572, "بيانات تجريبية" if self.demo else TITLE, 10, GREEN, True)
        note = "الفلاتر تخص الحركات المعروضة فقط. المطابقة والأرصدة للشركة بالكامل." if r["filtered"] else (
            "التسويات تغيّر الرصيد دون أن تدخل في المقبوضات أو المدفوعات.")
        text(p, W/2, H-572, note, 10, MUTED, False, "center")
        self.y = 92 + (len(self.scope)-1)*STEP
        if not adjustment:
            self._headings(self.columns, self.widths, self.align, NAVY)
        if self.page > 1 and carry:
            label = "إجمالي منقول" + ("   •   تابع " + ref if ref else "")
            if adjustment:
                self._row([label+"   •   تسويات", self.adjusted], [WIDTH-130, 130], 21, SAND, AMBER,
                          bold=True, align=(0,))
            else:
                self._total(label, self.carry, SKY, BLUE)

    def _finish(self):
        p, r = self.pdf, self.r
        if r["filtered"]:
            self.y += 5
            self._row(["مطابقة الشركة بالكامل", "قبض", r["receipts"], "صرف", r["payments"]],
                      [WIDTH-360, 60, 120, 60, 120], 21, PALE, NAVY, bold=True, align=(0,))
        self.y += 8
        cards = (("رصيد أول المدة", "opening", BLUE, SKY), ("صافي التدفقات", "net", GREEN, MINT),
                 ("التسويات غير النقدية", "adjustments", AMBER, SAND), ("رصيد آخر المدة", "closing", WHITE, NAVY))
        w = WIDTH/4
        for i, (label, key, fg, bg) in enumerate(cards):
            x = RIGHT-(i+1)*w
            box(p, x, H-self.y, w, 39, bg)
            text(p, x+w/2, H-self.y-13, label, 10.8, fg, True, "center")
            text(p, x+w/2, H-self.y-31, amount(r[key]), 14, fg, True, "center", max_width=w-10)
        grid(p, H-self.y, 39, [w]*4)
        self.y += 39
        diff = r["difference"]
        status = "فرق المطابقة " + amount(diff) if diff else "مطابق للنقدية بالميزانية"
        sign = "≠" if diff else "="
        equation = f"{amount(r['opening'])}   +   {amount(r['net'])}   +   {amount(r['adjustments'])}   {sign}   {amount(r['closing'])}"
        ink = RED if diff else GREEN
        box(p, LEFT, H-self.y, WIDTH, 26, "#FEECEC" if diff else MINT)
        grid(p, H-self.y, 26, [WIDTH])
        text(p, RIGHT-9, H-self.y-17, "أول المدة + صافي التدفقات + التسويات", 11, ink, True, max_width=192)
        text(p, W/2, H-self.y-17, equation, 13, NAVY, True, "center", max_width=380)
        text(p, LEFT+9, H-self.y-17, status, 11, ink, True, "left", max_width=190)

    def _cells(self, row, keys, widths):
        cells = []
        for key, width in zip(keys, widths, strict=True):
            if key == "entry_date":
                same_year = self.r["date_from"].year == self.r["date_to"].year
                value = [row[key].strftime("%d/%m" if same_year else "%d/%m/%Y")]
            elif key == "net":
                value = row["receipt"] - row["payment"]
            elif key in ("receipt", "payment"):
                value = row[key] or ""
            elif key == "type":
                value = row["activity_name"]
            elif key == "note":
                value = "تسوية غير نقدية"
            else:
                value = row[key] or ""
            if isinstance(value, str):
                value = self.wrap(value, width-2*self.pad, self.size, False)
            cells.append(value)
        return cells

    def _section(self, kind, rows, last_group):
        adjustment = kind == "adjustment"
        if adjustment:
            # شريط التسويات منفصل عن القبض والصرف حتى عند إخفاء البند.
            keys = [k for k in self.columns if k not in (*MONEY, "activity_name", "item", "account")]
            keys.insert(keys.index("entry_no")+1, "type")
            if "account" in self.columns:
                keys.insert(keys.index("type")+1, "account")
            keys += ["note", "adjustment"]
            widths = _widths(keys)
            self.y += 8
        else:
            title, name, color, tint = STYLES[kind]
            keys, widths = list(self.columns), self.widths
        align = [i for i, key in enumerate(keys) if key in ("account", "description", "counterpart", "item", "type")]
        subtotal = dict.fromkeys(MONEY, ZERO)
        for index, row in enumerate(tracked(rows)):
            self._check()
            cells = self._cells(row, keys, widths)
            length = max(len(cell) for cell in cells if isinstance(cell, list))
            last = index == len(rows)-1
            reserve = 0
            if last:
                if adjustment:
                    reserve = self.finish_height + (21 if len(rows)>1 or self.r["filtered"] else 0)
                else:
                    reserve = 21 + (24 + (0 if self.adjustments else self.finish_height) if last_group else 0)
            padding = 10 if adjustment else 8
            heading = 0
            if not index:
                if not adjustment:
                    heading = 20
                # النموذج المعتمد يعرض تسوية واحدة في شريط مستقل بعنوانها وقيمتها.
                elif len(rows) > 1 or self.r["filtered"] or keys != [
                    "entry_date", "entry_no", "type", "account", "note", "adjustment"
                ]:
                    heading = 23
            bottom = BOTTOM-reserve
            new_page = self.y+heading+padding+length*STEP > bottom and self.y > self.start
            if new_page:
                self._header(adjustment, carry=not adjustment or index > 0)
            if adjustment and (new_page or heading):
                self._headings(keys, widths, align, AMBER)
            if not adjustment and (new_page or not index):
                self._row([title + ("   •   تابع" if index else "")], [WIDTH], 20, color, WHITE,
                          bold=True, size=11, align=(0,))
            offset = 0
            while offset < length:
                self._check()
                count = min(length-offset, int((bottom-self.y-padding)//STEP))
                if count < 1:
                    raise BusinessError("لا توجد مساحة كافية للحركة. اختصر نص البحث وأعد المحاولة.")
                part = [cell[offset:offset+count] if isinstance(cell, list) else "" if offset else cell
                        for cell in cells]
                self._row(part, widths, padding+count*STEP, SAND if adjustment else PALE if index%2 else WHITE,
                          AMBER if adjustment else NAVY, align=align)
                if not offset:
                    if adjustment:
                        self.adjusted += row["adjustment"]
                    else:
                        for key in MONEY:
                            v = row[key] if key != "net" else row["receipt"]-row["payment"]
                            subtotal[key] += v
                            self.carry[key] += v
                offset += count
                if offset < length:
                    self._header(adjustment, row["entry_no"])
                    if adjustment:
                        self._headings(keys, widths, align, AMBER)
                    else:
                        self._row([title+"   •   تابع"], [WIDTH], 20, color, WHITE, bold=True, align=(0,))
        if not adjustment:
            self._total("صافي تدفقات " + name, subtotal, tint, color)
        elif len(rows)>1 or self.r["filtered"]:
            self._row(["إجمالي التسويات المعروضة", self.r["shown_adjustment"]],
                      [WIDTH-130, 130], 21, SAND, AMBER, bold=True, align=(0,))

    def draw(self, groups, adjustments):
        r = self.r
        self.adjustments = adjustments
        self.finish_height = 73 + (26 if r["filtered"] else 0)
        self.align = [i for i, k in enumerate(self.columns) if k in ("account", "item", "description", "counterpart")]
        self._header()
        self.start = self.y
        if not r["matches"]:
            self._row(["لا توجد حركات مطابقة للفترة والفلاتر المختارة"], [WIDTH], 34, PALE, MUTED, size=12)
        for i, (kind, rows) in enumerate(groups):
            self._section(kind, rows, i == len(groups)-1)
        label = "إجمالي المعروض" if r["filtered"] else "إجمالي التدفقات النقدية"
        totals = dict(receipt=r["shown_in"], payment=r["shown_out"], net=r["shown_net"])
        self._total(label, totals, NAVY, WHITE, 24)
        if adjustments:
            self._section("adjustment", adjustments, True)
        self._finish()


def cash_flow_pdf(result, company, shown_columns, *, scope, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    buckets = {key: [] for key in STYLES}
    adjustments = []
    for row in result["rows"]:
        if cancelled and cancelled():
            raise CancelledError
        if row["kind"] != "line":
            continue
        if row["activity"] in ("fx", "opening"):
            adjustments.append(row)
        else:
            buckets[row["activity"]].append(row)
    groups = [(key, rows) for key, rows in buckets.items() if rows]

    def draw(pdf):
        _CashFlow(pdf, result, logo, shown_columns, scope, demo, cancelled).draw(groups, adjustments)

    return render_report(draw, result["matches"], first_page=first_page,
                         cancelled=cancelled, initial_font=FONTS[0])
