"""طباعة ميزان المراجعة بالنموذج ١ «الشجرة المتدرّجة» مع بطاقات الملخص.

الصفوف من display() نفسها اللي بتعرض الشاشة، فالطباعة = اللي ظاهر وقت الضغط.
"""
from concurrent.futures import CancelledError
from decimal import Decimal

from reportlab.lib.colors import toColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.printing import arial
from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, card_background, grid, panel, register, text, wrap
from app.printing.header import CompanyLogo
from app.printing.reports import H, box, render_report
from app.services.trial_balance_report_service import display
from app.services.trial_balance_service import TYPES

TITLE = "ميزان المراجعة"
# ألوان جاهزة مرة واحدة: ReportLab بيحلّل كود اللون النصي مع كل سطر بيترسم.
DARK, GREEN, INK, LIGHT, MUTED, RED, LINE = map(toColor, (arial.DARK, arial.GREEN, arial.INK, arial.LIGHT,
                                                          arial.MUTED, arial.RED, arial.GRID))
NAVY, BLACK, BLUE, DR, DIM, CUSTOMER = map(toColor, ("#1F2D3D", "#0F172A", "#1D4ED8", "#087443", "#94A3B8", "#1559A2"))
WHITE, ZEBRA, PALE, CARRY_BG = map(toColor, ("#FFFFFF", "#FAFBFC", "#F1F5F9", "#EFF6FF"))
DEBIT_KEYS = {"pd", "debit", "td", "ed"}
# رأس الصفحة لحد خط الفلاتر · البطاقات في أول صفحة بس · آخر مكان للجدول فوق التذييل
TABLE_TOP, CARDS_HEIGHT, BOTTOM = 88, 58, 548
HEAD, ROW, CARRY, LEADING, PAD, INDENT = 34, 19, 19, 12, 4, 14
TAIL = 22 + 8 + 26 + 30   # الإجمالي + التحقق + التوقيعات


def counted(row):
    """الصفوف اللي مجموعها = الإجمالي: الحساب الفرعي أو الفرع المقفول. العملاء تحليل مش إضافة."""
    return row["kind"] == "account" or (row["kind"] == "group" and (row["is_leaf"] or not row["opened"]))


def paginate(height, count, first, later):
    """حدود الصفحات (من، إلى، آخر صفحة؟) واحدة واحدة وقت الرسم، فأول صفحة مابتستناش باقي التقرير.

    كل صفحة فيها مكان «يُرحّل»، وآخر صفحة فيها الإجمالي والتحقق والتوقيعات.
    """
    start, top = 0, first
    while True:
        y, end = top, start
        while end < count and (end == start or y + height(end) + CARRY <= BOTTOM):
            y += height(end)
            end += 1
        if end == count and y + TAIL <= BOTTOM:
            yield start, end, True
            return
        while end == count and end - start > 1 and y + TAIL > BOTTOM:
            end -= 1
            y -= height(end)
        yield start, end, False
        start, top = end, later + CARRY
        if start == count:
            yield count, count, True
            return


class _TrialBalance:
    def __init__(self, pdf, result, view, logo, columns, options, demo, cancelled):
        self.pdf, self.r, self.view, self.logo = pdf, result, view, logo
        self.demo, self.cancelled = demo, cancelled
        self.level, self.filters, self.filtered = options
        self.keys = [k for k, _ in columns if k != "name"]
        self.heads = {k: label.split("\n") for k, label in columns if k != "name"}
        self.money = min(96, (WIDTH - 230) / max(1, len(self.keys)))
        self.widths = [WIDTH - self.money * len(self.keys)] + [self.money] * len(self.keys)
        self.rows = [r for r in view["rows"] if r["kind"] != "total"]
        self.cells = {}
        self.customers = any(r["kind"] == "customer" for r in self.rows)
        pdf.setTitle(TITLE)

    def _check(self):
        if self.cancelled and self.cancelled():
            raise CancelledError

    def _name(self, row):
        """سطور الاسم بعد الكود والمسافة البادئة، ومكان كلمة «عميل» على الشمال.

        الاسم القصير بيتشكّل وقت رسم صفحته بس، فأول صفحة مابتستناش تشكيل أسماء التقرير كله."""
        code, customer, bold = str(row["code"]), row["kind"] == "customer", self._bold(row)
        size = 9.5 if customer else 10
        room = self.widths[0] - 2 * PAD - row.get("depth", 0) * INDENT - stringWidth(code, FONTS[1], 9) - 8
        room -= 28 if customer else 0
        if stringWidth(row["name"], FONTS[bold], size) <= room * .85:
            return [row["name"]], code, size, False
        return wrap(row["name"], room, size, bold), code, size, True

    def _cell(self, index):
        if index not in self.cells:
            self.cells[index] = self._name(self.rows[index])
        return self.cells[index]

    def _height(self, index):
        return max(ROW, LEADING * len(self._cell(index)[0]) + 7) if self.rows else 30

    @staticmethod
    def _bold(row):
        return row["kind"] == "group" and not row["is_leaf"]

    def _style(self, row, index):
        if row["kind"] == "customer":
            return WHITE, CUSTOMER
        if self._bold(row):
            return {1: (NAVY, WHITE), 2: (LIGHT, DARK)}.get(row["level"], (PALE, INK))
        return (ZEBRA if index % 2 else WHITE), INK

    def _amounts(self, y, height, values, ink=None):
        """المدين أخضر والدائن أزرق، إلا لو الصف ليه لون ثابت (المنقول والإجمالي والمستوى الأول)."""
        x = RIGHT - self.widths[0]
        for key in self.keys:
            value = values[key]
            color = ink or (DIM if not value else DR if key in DEBIT_KEYS else BLUE)
            text(self.pdf, x - self.money / 2, y - height / 2 - 3.5, f"{value:,.2f}" if value else "—", 10, color,
                 ink is not None, "center", max_width=self.money - 2 * PAD)
            x -= self.money

    def _row(self, y, row, index):
        self._check()
        lines, code, size, prepared = self._cell(index)
        height = self._height(index)
        bg, fg = self._style(row, index)
        box(self.pdf, LEFT, y, WIDTH, height, bg)
        bold = self._bold(row)
        right = RIGHT - PAD - row.get("depth", 0) * INDENT
        base = y - (height - LEADING * len(lines)) / 2 - LEADING + 3
        text(self.pdf, right, base, code, 9, fg if bold else MUTED, bold)
        name_right = right - stringWidth(code, FONTS[1 if bold else 0], 9) - 8
        for i, line in enumerate(lines):
            text(self.pdf, name_right, base - i * LEADING, line, size, fg, bold, prepared=prepared)
        if row["kind"] == "customer":
            text(self.pdf, RIGHT - self.widths[0] + PAD, base, "عميل", 8.5, CUSTOMER, True, "left")
        self._amounts(y, height, row, WHITE if bg is NAVY else None)
        grid(self.pdf, y, height, self.widths, LINE)
        return y - height

    def _band(self, y, label, values, bg, fg, height=CARRY):
        box(self.pdf, LEFT, y, WIDTH, height, bg)
        text(self.pdf, RIGHT - PAD - 2, y - height / 2 - 3.5, label, 10.5, fg, True, max_width=self.widths[0] - 10)
        self._amounts(y, height, values, fg)
        grid(self.pdf, y, height, self.widths, LINE)
        return y - height

    def _head(self, y):
        box(self.pdf, LEFT, y, WIDTH, HEAD, GREEN)
        text(self.pdf, RIGHT - self.widths[0] / 2, y - HEAD / 2 - 4, "الحساب", 11, WHITE, True, "center")
        x, spans = RIGHT - self.widths[0], []
        for key in self.keys:
            group, side = self.heads[key]
            if spans and spans[-1][0] == group:
                spans[-1][1] += self.money
            else:
                spans.append([group, self.money, x])
            text(self.pdf, x - self.money / 2, y - HEAD + 5, side, 10, WHITE, True, "center")
            x -= self.money
        grid(self.pdf, y, HEAD, [self.widths[0], *(width for _, width, _ in spans)], "#78AB89")
        for i in range(1, len(self.keys)):
            # فاصل مدين / دائن في النص التحتاني بس، والعنوان المشترك فوقهم من غير خطوط.
            x = RIGHT - self.widths[0] - i * self.money
            self.pdf.line(x, y - HEAD / 2, x, y - HEAD)
        for group, width, right in spans:
            text(self.pdf, right - width / 2, y - 13, group, 10.5, WHITE, True, "center", max_width=width - 6)
            self.pdf.line(right - width, y - HEAD / 2, right, y - HEAD / 2)
        return y - HEAD

    def _cards(self, y):
        totals, grand = self.view["totals"], self.r["grand"]
        diff = abs(grand["ed"] - grand["ec"])
        result = "ميزان الشركة متوازن" if self.r["balanced"] else f"فرق {diff:,.2f}"
        moves = (f"{totals['debit']:,.2f}" if totals["debit"] == totals["credit"]
                 else f"{totals['debit']:,.2f} / {totals['credit']:,.2f}")
        cards = (("إجمالي أرصدة آخر المدة — مدين", f"{totals['ed']:,.2f}", DR, WHITE),
                 ("إجمالي أرصدة آخر المدة — دائن", f"{totals['ec']:,.2f}", BLUE, WHITE),
                 ("النتيجة", result, DARK if self.r["balanced"] else RED,
                  LIGHT if self.r["balanced"] else "#FEF2F2"),
                 ("حركة الفترة مدين / دائن", moves, NAVY, WHITE))
        width = (WIDTH - 7 * 3) / 4
        for i, (label, value, color, bg) in enumerate(cards):
            right = RIGHT - i * (width + 7)
            card_background(self.pdf, right, H - y, width, color, bg)
            text(self.pdf, right - 10, H - y - 17, label, 10, MUTED, True, max_width=width - 20)
            text(self.pdf, right - 10, H - y - 37, value, 15, color, True, max_width=width - 20)
        return y + CARDS_HEIGHT

    def _header(self, page):
        pdf, r = self.pdf, self.r
        self.logo.draw(pdf, RIGHT - 84, H - 8, 84, 50)
        text(pdf, LEFT + WIDTH / 2, H - 32, TITLE, 20, GREEN, True, "center")
        text(pdf, LEFT + WIDTH / 2, H - 52, f"من {r['date_from']:%d/%m/%Y}  إلى  {r['date_to']:%d/%m/%Y}",
             11.5, INK, True, "center")
        text(pdf, LEFT, H - 30, f"المستوى {self.level} من الدليل", 12.5, GREEN, True, "left")
        text(pdf, LEFT, H - 50, "بالجنيه المصري  /  EGP", 10.5, MUTED, True, "left")
        box(pdf, LEFT, H - 62, WIDTH, 1.7, GREEN)
        closing = "بعد قيد الإقفال" if r["include_closing"] else "قبل قيد الإقفال"
        text(pdf, RIGHT, H - 77, self.filters, 10, MUTED, True, max_width=WIDTH - 260)
        text(pdf, LEFT, H - 77, f"{closing}  •  {self.view['count']} حساب فرعي", 10,
             "#92400E" if r["include_closing"] else MUTED, True, "left")
        box(pdf, LEFT, H - 555, WIDTH, .8, "#CBD5E1")
        text(pdf, RIGHT, H - 571, TITLE + ("  •  بيانات تجريبية" if self.demo else ""), 9.5, MUTED, True)
        if self.customers:
            text(pdf, LEFT + WIDTH / 2, H - 571, "تفاصيل العملاء تحليل لرصيد حساب العملاء ولا تدخل في الإجمالي.",
                 9.5, MUTED, False, "center")
        text(pdf, LEFT, H - 571, f"صفحة {page + 1}", 10, DARK, True, "left")

    def _tail(self, y):
        totals, grand = self.view["totals"], self.r["grand"]
        label = "إجمالي الحسابات المعروضة" if self.filtered else "إجمالي ميزان المراجعة"
        y = self._band(y, label, totals, BLACK, WHITE, 22) - 8
        ok = self.r["balanced"]
        panel(self.pdf, LEFT, y, WIDTH, 26, LIGHT if ok else "#FEF2F2", "#98C9A8" if ok else "#F5B7B1", 0)
        state = "ميزان الشركة متوازن" if ok else f"ميزان الشركة غير متوازن — فرق {abs(grand['ed'] - grand['ec']):,.2f}"
        color = DARK if ok else RED
        text(self.pdf, RIGHT - 10, y - 17, state, 10.5, color, True)
        parts = (("أول المدة", grand["pd"]), ("حركة الفترة", grand["debit"]), ("آخر المدة", grand["ed"]))
        for i, (name, value) in enumerate(parts):
            text(self.pdf, LEFT + 10 + i * 170, y - 17, f"{name}  {value:,.2f}", 10, color, True, "left")
        for i, name in enumerate(("إعداد", "مراجعة", "اعتماد")):
            text(self.pdf, RIGHT - WIDTH * (2 * i + 1) / 6, y - 52, name, 11, NAVY, True, "center")

    def draw(self):
        carry = {k: Decimal(0) for k in self.keys}
        # التقرير الفاضي سطر رسالة واحد بارتفاع 30.
        pages = paginate(self._height, len(self.rows) or 1, TABLE_TOP + CARDS_HEIGHT + HEAD, TABLE_TOP + HEAD)
        for page, (start, end, last) in enumerate(pages):
            if page:
                self.pdf.showPage()
            self._header(page)
            y = H - self._cards(TABLE_TOP) if not page else H - TABLE_TOP
            y = self._head(y)
            if page:
                y = self._band(y, f"منقول من صفحة {page}", carry, CARRY_BG, BLUE)
            if not self.rows:
                grid(self.pdf, y, 30, [WIDTH])
                text(self.pdf, LEFT + WIDTH / 2, y - 19, "مفيش حسابات ليها رصيد أو حركة مطابقة للاختيارات",
                     11, MUTED, False, "center")
                y -= 30
            for i, row in enumerate(self.rows[start:end], start):
                y = self._row(y, row, i)
                if counted(row):
                    for k in carry:
                        carry[k] += row[k]
            if last:
                self._tail(y)
            else:
                self._band(y, f"يُرحّل لصفحة {page + 2}", carry, CARRY_BG, BLUE)


def _filters(account_type, keyword, show_zero):
    parts = [TYPES[account_type][0]] if account_type else []
    if keyword.strip():
        parts.append(f"بحث «{keyword.strip()}»")
    if show_zero:
        parts.append("مع الحسابات الصفرية")
    return "  •  ".join(parts) or "كل الحسابات"


def trial_balance_pdf(result, company, shown_columns, *, level, expanded=(), collapsed=(), account_type=None,
                      keyword="", show_zero=False, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    view = display(result, level, set(expanded), account_type, keyword, show_zero, set(collapsed))
    # الحسابات الصفرية مابتغيّرش الإجمالي، النوع والبحث بس اللي بيقللوه.
    options = (level, _filters(account_type, keyword, show_zero), bool(account_type or keyword.strip()))

    def draw(pdf):
        _TrialBalance(pdf, result, view, logo, shown_columns, options, demo, cancelled).draw()

    return render_report(draw, len(view["rows"]), first_page=first_page, cancelled=cancelled,
                         initial_font=FONTS[0])
