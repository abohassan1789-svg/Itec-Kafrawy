"""مطابقة حسابات الرقابة حسب الحالة. كل مجموعة جدول مستقل من نفس لقطة الخدمة."""
from concurrent.futures import CancelledError

from app.printing.batches import tracked
from app.printing.arial import (
    DARK, FONTS, GREEN, INK, LEFT, MUTED, RIGHT, WIDTH, grid, register, text, wrap,
)
from app.printing.header import CompanyLogo
from app.printing.reports import H, W, box, render_report
from app.services.control_reconciliation_service import STATES
from app.services.errors import BusinessError

TITLE = "مطابقة حسابات الرقابة"
WEIGHTS = {"item": 21, "group": 9, "side": 7, "detail": 13, "ledger": 13, "gap": 10, "note": 27}
HINTS = {"review": "سطور غير مربوطة رغم تساوي الرصيدين", "ok": "لا توجد فروق أو تنبيهات ربط",
         "rounding": "أقل من جنيه، من تقريب القروش بين التقييم والقيود"}
LEADING, PAD = 12, 9
SECTION_HEIGHT = 40
MONEY = ("detail", "ledger", "gap")


class _Reconciliation:
    def __init__(self, pdf, result, logo, columns, colors, scope, search, demo, cancelled):
        self.pdf, self.r, self.logo = pdf, result, logo
        self.colors, self.scope, self.search = colors, scope, search
        self.demo, self.cancelled = demo, cancelled
        # الحالة عنوان المجموعة، وليست عمودًا مكررًا مع كل حساب.
        self.columns = [(key, label) for key, label in columns if key != "status"]
        weights = [WEIGHTS[k] for k, _ in self.columns]
        self.widths = [WIDTH * weight / sum(weights) for weight in weights]
        self.page = 0
        pdf.setTitle(TITLE)

    def _header(self):
        pdf, r = self.pdf, self.r
        if self.page:
            pdf.showPage()
        self.page += 1
        self.logo.draw(pdf, RIGHT - 82, H - 11, 82, 54)
        text(pdf, W / 2, H - 33, TITLE, 19, GREEN, True, "center")
        text(pdf, W / 2, H - 54, f"حتى نهاية يوم   {r['day']:%d/%m/%Y}", 12, INK, True, "center")
        text(pdf, LEFT, H - 32, "حسب الحالة", 12, DARK, True, "left")
        text(pdf, LEFT, H - 54, "الجنيه المصري   /   EGP", 10, MUTED, True, "left")
        box(pdf, LEFT, H - 69, WIDTH, 1.4, GREEN)
        text(pdf, RIGHT, H - 85, self.scope, 10, MUTED, True, max_width=WIDTH / 2)
        text(pdf, LEFT, H - 85, "القيود المرحّلة فقط   •   الفرق = التفصيلي − الأستاذ", 10, MUTED, True, "left")
        box(pdf, LEFT, 30, WIDTH, .7, "#CBD5E1")
        text(pdf, RIGHT, 15, TITLE + ("    •    بيانات تجريبية" if self.demo else ""), 9, MUTED)
        text(pdf, LEFT, 15, f"صفحة {self.page}", 9, DARK, True, "left")
        y = H - 95
        for line in self.search:
            text(pdf, RIGHT, y - 8, line, 10, INK, prepared=True)
            y -= LEADING
        if self.page == 1:
            box(pdf, LEFT, y, WIDTH, 30, "#ECFDF3")
            grid(pdf, y, 30, [WIDTH], "#B7E4C7")
            for i, field in enumerate((f"الحسابات   {r['count']}", f"مطابق   {r['matched']}",
                                       f"محتاج مراجعة   {r['issues']}")):
                text(pdf, RIGHT - 10 - i * WIDTH * .22, y - 19, field, 11, "#203D5C", True, max_width=160)
            text(pdf, LEFT + 10, y - 19, f"مجموع الفروق المطلقة   {r['absolute']:,.2f} ج.م",
                 11, "#203D5C", True, "left", WIDTH * .33)
            y -= 40
        return y

    def _section(self, y, state, count, continued=False):
        pdf = self.pdf
        color, bg = self.colors[state]
        label = f"{STATES[state]}   ({count})"
        if continued:
            label += "   •   تابع"
        absolute = sum(abs(r["gap"]) for r in self.r["rows"] if r["state"] == state)
        hint = HINTS.get(state, f"مجموع الفروق المطلقة   {absolute:,.2f}")
        box(pdf, RIGHT - 2, y, 2, 13, color)
        text(pdf, RIGHT - 8, y - 10, label, 11.5, color, True)
        text(pdf, LEFT, y - 10, hint, 10, color, True, "left")
        y -= 18
        height = SECTION_HEIGHT - 18
        box(pdf, LEFT, y, WIDTH, height, bg)
        x = RIGHT
        for (_, title), width in zip(self.columns, self.widths):
            text(pdf, x - width / 2, y - 15, title, 10.5, color, True, "center", width - 7)
            x -= width
        grid(pdf, y, height, self.widths)
        return y - height

    def _fragment(self, y, row, lines, start, count, index):
        pdf, x = self.pdf, RIGHT
        height = PAD + LEADING * count
        color, bg = self.colors[row["state"]]
        if index % 2:
            box(pdf, LEFT, y, WIDTH, height, "#F8FAFC")
        for (key, _), width in zip(self.columns, self.widths):
            if key in MONEY:
                if not start:
                    number = row[key]
                    value = f"{number:+,.2f}" if key == "gap" and number else f"{number:,.2f}"
                    if key == "gap":
                        box(pdf, x - width, y, width, height, bg)
                    text(pdf, x - width / 2, y - height / 2 - 3.5, value, 10.5,
                         color if key == "gap" else "#19569A", key == "gap", "center", width - 8)
            else:
                part = lines[key][start:start + count]
                right = key in ("item", "note")
                for n, line in enumerate(part):
                    baseline = y - (height - len(part) * LEADING) / 2 - 9 - n * LEADING
                    text(pdf, x - (5 if right else width / 2), baseline, line, 10.5, INK, key == "item",
                         "right" if right else "center", width - 10, prepared=True)
            x -= width
        grid(pdf, y, height, self.widths)
        return y - height

    def draw(self):
        pdf = self.pdf
        groups = {"gap": [], "review": [], "rounding": [], "ok": []}
        for row in self.r["rows"]:
            groups[row["state"]].append(row)
        y = self._header()
        if not self.r["rows"]:
            grid(pdf, y, 32, [WIDTH])
            text(pdf, W / 2, y - 20, "لا توجد حسابات عليها حركة مطابقة للفلاتر.", 11, MUTED, True, "center")
            return
        left = len(self.r["rows"])
        for state, rows in groups.items():
            for i, row in enumerate(tracked(rows)):
                if self.cancelled and self.cancelled():
                    raise CancelledError
                lines = {k: wrap(row[k] or "", width - 10, 10.5, k == "item")
                         for (k, _), width in zip(self.columns, self.widths) if k not in MONEY}
                size = max(map(len, lines.values()))
                # لا نترك عنوانًا بلا حساب، ولا توقيعات منفصلة عن آخر حساب.
                bottom = 81 if left == 1 else 38
                need = PAD + size * LEADING + (0 if i else SECTION_HEIGHT)
                new_page = y - need < bottom and left < len(self.r["rows"])
                if new_page:
                    y = self._header()
                if new_page or i == 0:
                    y = self._section(y, state, len(rows), continued=bool(i))
                offset = 0
                while offset < size:
                    if self.cancelled and self.cancelled():
                        raise CancelledError
                    count = min(size - offset, int((y - bottom - PAD) // LEADING))
                    y = self._fragment(y, row, lines, offset, count, i)
                    offset += count
                    if offset < size:
                        y = self._section(self._header(), state, len(rows), continued=True)
                        text(pdf, RIGHT, y - 12, f"تابع حساب   {row['item'][:65]}", 10, DARK, True, max_width=WIDTH)
                        y -= 18
                left -= 1
            if rows:
                y -= 10
        for i, title in enumerate(("إعداد", "مراجعة", "اعتماد")):
            x = RIGHT - (i + .5) * WIDTH / 3
            text(pdf, x, y - 11, title, 10.5, "#203D5C", True, "center")
            box(pdf, x - 91, y - 31, 182, .6, MUTED)


def reconciliation_pdf(result, company, shown_columns, *, colors, group="كل الأقسام", status="كل الحالات",
                       keyword="", demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    search = wrap("البحث   " + keyword, WIDTH - 6, 10) if keyword else []
    if len(search) > 16:
        raise BusinessError("نص البحث أطول من المساحة المتاحة في رأس التقرير. اختصره وأعد المحاولة.")

    def draw(pdf):
        _Reconciliation(pdf, result, logo, shown_columns, colors, f"{group}   •   {status}", search,
                        demo, cancelled).draw()

    return render_report(draw, len(result["rows"]), first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
