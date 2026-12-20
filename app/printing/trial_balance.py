"""طباعة ميزان المراجعة بالنموذج ١ «الشجرة المتدرّجة» مع بطاقات الملخص.

الصفوف من display() نفسها اللي بتعرض الشاشة، فالطباعة = اللي ظاهر وقت الضغط.
"""
from concurrent.futures import CancelledError
from decimal import Decimal

from reportlab.lib.colors import toColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.printing.batches import tracked
from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text, wrap
from app.printing.header import CompanyLogo
from app.printing.landscape import (
    BLUE, CARDS_HEIGHT, CARRY_BG, CLOSING_HEIGHT, DARK, DIM, INK, LIGHT, LINE, MUTED, NAVY, PALE_RED, RED, TABLE_TOP,
    WHITE, ZEBRA, Column, cards, closing, frame, paginate, table_head,
)
from app.printing.reports import H, box, render_report
from app.services.trial_balance_report_service import display
from app.services.trial_balance_service import TYPES

TITLE = "ميزان المراجعة"
BLACK, DR, CUSTOMER, PALE = map(toColor, ("#0F172A", "#087443", "#1559A2", "#F1F5F9"))
DEBIT_KEYS = {"pd", "debit", "td", "ed"}
HEAD, ROW, CARRY, LEADING, PAD, INDENT = 34, 19, 19, 12, 4, 14
TAIL = 22 + CLOSING_HEIGHT   # الإجمالي + التحقق + التوقيعات


def counted(row):
    """الصفوف اللي مجموعها = الإجمالي: الحساب الفرعي أو الفرع المقفول. العملاء تحليل مش إضافة."""
    return row["kind"] == "account" or (row["kind"] == "group" and (row["is_leaf"] or not row["opened"]))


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
        columns = [Column(self.widths[0], "الحساب")]
        columns += [Column(self.money, self.heads[k][1], self.heads[k][0]) for k in self.keys]
        return table_head(self.pdf, y, columns, HEAD, HEAD / 2, "#78AB89")

    def _cards(self):
        totals, grand, ok = self.view["totals"], self.r["grand"], self.r["balanced"]
        result = "ميزان الشركة متوازن" if ok else f"فرق {abs(grand['ed'] - grand['ec']):,.2f}"
        moves = (f"{totals['debit']:,.2f}" if totals["debit"] == totals["credit"]
                 else f"{totals['debit']:,.2f} / {totals['credit']:,.2f}")
        return cards(self.pdf, TABLE_TOP, (
            ("إجمالي أرصدة آخر المدة — مدين", [f"{totals['ed']:,.2f}"], DR, WHITE),
            ("إجمالي أرصدة آخر المدة — دائن", [f"{totals['ec']:,.2f}"], BLUE, WHITE),
            ("النتيجة", [result], DARK if ok else RED, LIGHT if ok else PALE_RED),
            ("حركة الفترة مدين / دائن", [moves], NAVY, WHITE)))

    def _header(self, page):
        r = self.r
        closing_state = "بعد قيد الإقفال" if r["include_closing"] else "قبل قيد الإقفال"
        note = "تفاصيل العملاء تحليل لرصيد حساب العملاء ولا تدخل في الإجمالي." if self.customers else ""
        frame(self.pdf, self.logo, page, title=TITLE, demo=self.demo, note=note,
              period=f"من {r['date_from']:%d/%m/%Y}  إلى  {r['date_to']:%d/%m/%Y}",
              side=(f"المستوى {self.level} من الدليل", "بالجنيه المصري  /  EGP"), scope=self.filters,
              status=f"{closing_state}  •  {self.view['count']} حساب فرعي",
              status_color=toColor("#92400E") if r["include_closing"] else MUTED)

    def _tail(self, y):
        grand, ok = self.r["grand"], self.r["balanced"]
        label = "إجمالي الحسابات المعروضة" if self.filtered else "إجمالي ميزان المراجعة"
        y = self._band(y, label, self.view["totals"], BLACK, WHITE, 22)
        message = "ميزان الشركة متوازن" if ok else f"ميزان الشركة غير متوازن — فرق {abs(grand['ed'] - grand['ec']):,.2f}"
        parts = [f"{name}  {grand[key]:,.2f}" for name, key in
                 (("أول المدة", "pd"), ("حركة الفترة", "debit"), ("آخر المدة", "ed"))]
        closing(self.pdf, y, ok, message, parts, ("إعداد", "مراجعة", "اعتماد"))

    def draw(self):
        carry = {k: Decimal(0) for k in self.keys}
        # التقرير الفاضي سطر رسالة واحد بارتفاع 30.
        pages = paginate(self._height, len(self.rows) or 1, TABLE_TOP + CARDS_HEIGHT + HEAD,
                         TABLE_TOP + HEAD + CARRY, CARRY, TAIL)
        for page, (start, end, last) in enumerate(pages):
            if page:
                self.pdf.showPage()
            self._header(page)
            y = H - (self._cards() if not page else TABLE_TOP)
            y = self._head(y)
            if page:
                y = self._band(y, f"منقول من صفحة {page}", carry, CARRY_BG, BLUE)
            if not self.rows:
                grid(self.pdf, y, 30, [WIDTH])
                text(self.pdf, LEFT + WIDTH / 2, y - 19, "مفيش حسابات ليها رصيد أو حركة مطابقة للاختيارات",
                     11, MUTED, False, "center")
                y -= 30
            for i, row in enumerate(tracked(self.rows[start:end], len(self.rows)), start):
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
