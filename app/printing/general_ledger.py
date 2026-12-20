"""دفتر الأستاذ، حساب بعد حساب. الصفوف والأرصدة من لقطة الخدمة الكاملة."""
from concurrent.futures import CancelledError
from functools import lru_cache
from collections import deque

from app.printing.batches import active

from app.printing.arial import (
    DARK, FONTS, GREEN, INK, LEFT, MUTED, RIGHT, WIDTH, grid, register, text, wrap,
)
from app.printing.header import CompanyLogo
from app.printing.reports import H, W, box, render_report
from app.services.errors import BusinessError
from app.services.statement_service import balance_text

TITLE = "دفتر الأستاذ"
WEIGHTS = {"entry_date": 82, "doc_no": 117, "doc_type_name": 88, "account": 104, "description": 252,
           "cost_center": 90, "project": 91, "party": 110, "debit": 94, "credit": 94, "balance": 131}
AMOUNTS = ("debit", "credit", "balance")
SUMMARY = ("month", "total", "end", "grand_total", "grand_end")
BOTTOM, BAND, LEADING, PAD = 38, 20, 12, 12


def _scope(result, dimensions):
    selected = result["accounts"]
    if result["is_all"]:
        name = "كل الدليل"
    elif len(selected) == 1:
        name = f"{selected[0]['code']}  {selected[0]['name']}"
    else:
        name = f"{len(selected)} حسابات مختارة"
    level = result["level"]
    parts = [name, f"تجميع بالمستوى {level}" if level else "كل حساب فرعي على حدة", *dimensions]
    if result["show_empty"]:
        parts.append("شامل الحسابات بلا حركة")
    if result["monthly"]:
        parts.append("إجمالي كل شهر")
    if result["filtered"]:
        parts.append(f"بحث «{result['search']}»")
    return "   •   ".join(parts)


class _Ledger:
    def __init__(self, pdf, result, logo, columns, styles, colors, draft_bg, dimensions, demo, cancelled):
        self.pdf, self.result, self.logo = pdf, result, logo
        self.styles, self.colors, self.draft_bg = styles, colors, draft_bg
        self.demo, self.cancelled = demo, cancelled
        self.columns = columns
        total = sum(WEIGHTS[k] for k, _ in columns)
        self.widths = {k: WIDTH * WEIGHTS[k] / total for k, _ in columns}
        # إبقاء تاريخ كامل ومرجع عادي في سطر واحد حتى عند إظهار الأعمدة الـ١١.
        for key, minimum in (("entry_date", 59), ("doc_no", 89)):
            if key in self.widths and self.widths[key] < minimum:
                self.widths["description"] -= minimum - self.widths[key]
                self.widths[key] = minimum
        self.money = [k for k in AMOUNTS if k in self.widths]
        self.font = 10.5 if len(columns) <= 7 else 9.5
        self.wrap_cell = lru_cache(maxsize=2048)(wrap)
        self.scope = wrap(_scope(result, dimensions), WIDTH - 222, 10, True)
        if len(self.scope) > 12:
            raise BusinessError("نص الفلاتر أطول من المساحة المتاحة في رأس الدفتر. اختصر البحث وأعد المحاولة.")
        self.page = 0
        self.group = None
        self.balance = 0
        self.number = 0
        pdf.setTitle(TITLE)

    def _page(self):
        pdf, r = self.pdf, self.result
        if self.page:
            pdf.showPage()
        self.page += 1
        self.logo.draw(pdf, RIGHT - 82, H - 11, 82, 54)
        text(pdf, W / 2, H - 33, TITLE, 20, GREEN, True, "center")
        text(pdf, W / 2, H - 54, f"من {r['date_from']:%d/%m/%Y}   إلى {r['date_to']:%d/%m/%Y}",
             12, INK, True, "center")
        text(pdf, LEFT, H - 32, "حساب بعد حساب", 12, DARK, True, "left")
        text(pdf, LEFT, H - 53, "الجنيه المصري   /   EGP", 10, MUTED, True, "left")
        box(pdf, LEFT, H - 69, WIDTH, 1.4, GREEN)
        drafts = r["include_drafts"]
        mode = "القيود المرحّلة والمسودات" if drafts else "القيود المرحّلة فقط"
        count = f"{r['shown']:,} من {r['lines']:,}" if r["filtered"] else f"{r['lines']:,}"
        text(pdf, LEFT, H - 85, f"{mode}   •   {count} حركة", 10, "#92400E" if drafts else MUTED,
             True, "left", 210)
        y = H - 75
        for line in self.scope:
            text(pdf, RIGHT, y - 10, line, 10, MUTED, True, prepared=True)
            y -= LEADING
        if r["filtered"]:
            text(pdf, RIGHT, y - 10, "البحث يخص الحركات الظاهرة فقط. الأرصدة والإجماليات تشمل كل الحركات قبل البحث.",
                 10, "#92400E", True)
            y -= LEADING
        box(pdf, LEFT, 30, WIDTH, .7, "#CBD5E1")
        text(pdf, RIGHT, 15, TITLE + ("    •    بيانات تجريبية" if self.demo else ""), 9, MUTED)
        text(pdf, LEFT, 15, f"صفحة {self.page}", 9, DARK, True, "left")
        y -= 8
        box(pdf, LEFT, y, WIDTH, 23, GREEN)
        x = RIGHT
        for key, label in self.columns:
            width = self.widths[key]
            text(pdf, x - width / 2, y - 15, label, self.font, "white", True, "center", width - 6)
            x -= width
        grid(pdf, y, 23, list(self.widths.values()), DARK)
        return y - 23

    def _account(self, y, continued=False):
        bg, fg = self.styles["group"]
        title = self.group["label"].removeprefix("📒 ").strip()
        title += "   (تكملة)" if continued else ""
        lines = self.wrap_cell(title, WIDTH - 128, 11, True)
        height = len(lines) * LEADING + 10
        box(self.pdf, LEFT, y, WIDTH, height, bg)
        for i, line in enumerate(lines):
            text(self.pdf, RIGHT - 6, y - 15 - i * LEADING, line, 11, fg, True, prepared=True)
        count = self.group["lines"]
        text(self.pdf, LEFT + 6, y - 15, f"{count:,} حركة", 10, fg, True, "left", 108)
        grid(self.pdf, y, height, [WIDTH], bg)
        return y - height

    def _summary(self, y, row):
        kind = row["kind"]
        bg, fg = self.styles[kind]
        balance = kind in ("prev", "carry", "end", "grand_end")
        keys = (["balance"] if "balance" in self.money else []) if balance else self.money
        widths = [self.widths[k] for k in keys]
        label_width = WIDTH - sum(widths)
        label = row["label"]
        if kind == "prev":
            label = f"رصيد سابق قبل {self.result['date_from']:%d/%m/%Y}"
        elif kind == "end":
            label = f"رصيد آخر المدة في {self.result['date_to']:%d/%m/%Y}"
        elif kind == "grand_end":
            label = "صافي أرصدة آخر المدة للحسابات المختارة"
        if balance:
            self.balance = row["balance"]
        box(self.pdf, LEFT, y, WIDTH, BAND, bg)
        text(self.pdf, RIGHT - 5, y - 13.5, label, 10.3, fg, True, max_width=label_width - 10)
        x = RIGHT - label_width
        for key, width in zip(keys, widths):
            if key in row:
                value = balance_text(row[key]) if key == "balance" else f"{row[key]:,.2f}"
                text(self.pdf, x - width / 2, y - 13.5, value, self.font, fg, True, "center", width - 6)
            x -= width
        grid(self.pdf, y, BAND, [label_width, *widths])
        return y - BAND

    def _continue(self, row, offset):
        y = self._account(self._page(), continued=True)
        if "balance" in self.money:
            y = self._summary(y, dict(kind="carry", label="رصيد منقول من الصفحة السابقة", balance=self.balance))
        if offset:
            ref = [f"تابع الحركة رقم {self.number}"]
            if "doc_no" in self.widths and row.get("doc_no"):
                ref.append(str(row["doc_no"]))
            if "entry_date" in self.widths:
                ref.append(row["entry_date"].strftime("%d/%m/%Y"))
            if row["is_draft"]:
                ref.append("مسودة")
            text(self.pdf, RIGHT - 5, y - 12, "   /   ".join(ref), 10, DARK, True, max_width=WIDTH - 10)
            y -= 17
        return y

    def _cells(self, row):
        cells = {}
        for key, width in self.widths.items():
            if key in AMOUNTS:
                continue
            value = str(row.get(key) or "")
            if key == "entry_date":
                value = row[key].strftime("%d/%m/%Y")
            if key == "description" and row["is_draft"] and "doc_type_name" not in self.widths:
                value = "مسودة — " + value
            cells[key] = self.wrap_cell(value, width - 8, self.font)
        return cells

    def _fragment(self, y, row, cells, offset, count):
        height = PAD + LEADING * count
        pdf, x = self.pdf, RIGHT
        draft = row["is_draft"]
        box(pdf, LEFT, y, WIDTH, height, self.draft_bg if draft else "#F8FAFC" if self.number % 2 == 0 else "white")
        for key, width in self.widths.items():
            if key in AMOUNTS:
                if not offset:
                    n = row[key]
                    if key == "balance":
                        value = balance_text(n)
                        color = self.colors["debit" if n > 0 else "credit"] if n else INK
                    else:
                        value = f"{n:,.2f}" if n else "–"
                        color = self.colors[key] if n else MUTED
                    text(pdf, x - width / 2, y - height / 2 - 3.5, value, self.font, color,
                         True, "center", width - 6)
            else:
                if key == "entry_date" and not draft:
                    box(pdf, x - width, y, width, height, "#ECFDF3")
                right = key in ("description", "party", "account", "cost_center")
                part = cells[key][offset:offset + count]
                for i, line in enumerate(part):
                    baseline = y - (height - LEADING * len(part)) / 2 - 9 - i * LEADING
                    text(pdf, x - (4 if right else width / 2), baseline, line, self.font,
                         "#92400E" if draft else INK, False, "right" if right else "center", width - 8,
                         prepared=True)
            x -= width
        grid(pdf, y, height, list(self.widths.values()))
        self.balance = row["balance"]
        return y - height

    def draw(self):
        rows = self.result["rows"]
        y = self._page()
        if not self.result["shown"] and (self.result["filtered"] or not self.result["groups"]):
            grid(self.pdf, y, 32, [WIDTH])
            text(self.pdf, W / 2, y - 20, "لا توجد حسابات أو حركات مطابقة للفلاتر.", 11, MUTED, True, "center")
            y -= 32
            for row in rows:
                if row["kind"] in ("grand_total", "grand_end"):
                    y = self._summary(y, row)
            return
        first = True
        store = active.get()
        if store:
            store.total = self.result["shown"]
        source = iter(rows)
        ahead = deque()
        i = -1
        while True:
            row = ahead.popleft() if ahead else next(source, None)
            if row is None:
                break
            i += 1
            if self.cancelled and self.cancelled():
                raise CancelledError
            kind = row["kind"]
            if kind == "group":
                self.group = row
                self.number = 0
                first = True
                continue
            if kind in ("prev", "carry"):
                opening = row
                continue
            if kind not in ("line", "total") or (kind == "total" and not first):
                y = self._summary(y, row)
                continue

            # احجز ذيل الحركة (الشهر، الحساب، الدفتر) قبل اختيار موضعها.
            # Look ahead through the summary only, even across a database fetch boundary.
            while not ahead or ahead[-1]["kind"] in SUMMARY:
                following = next(source, None)
                if following is None:
                    break
                ahead.append(following)
            tail = sum(r["kind"] in SUMMARY for r in ahead)
            reserve = BAND * (tail + (kind == "total"))
            if tail == len(ahead) and self.result["groups"] == 1:
                reserve += 49
            cells = self._cells(row) if kind == "line" else {}
            size = max(map(len, cells.values()), default=0)
            height = PAD + LEADING * size if size else BAND
            if first:
                title = self.group["label"].removeprefix("📒 ").strip()
                heading = 10 + LEADING * len(self.wrap_cell(title, WIDTH - 128, 11, True))
                if y - heading - BAND - height - reserve < BOTTOM and i > 2:
                    y = self._page()
                y = self._summary(self._account(y), opening)
                first = False
            elif y - height - reserve < BOTTOM:
                y = self._continue(row, 0)
            if kind == "total":
                grid(self.pdf, y, BAND, [WIDTH])
                text(self.pdf, W / 2, y - 14, "لا توجد حركة خلال الفترة", 10, MUTED, False, "center")
                y = self._summary(y - BAND, row)
                continue
            self.number += 1
            offset = 0
            while offset < size:
                if self.cancelled and self.cancelled():
                    raise CancelledError
                count = min(size - offset, int((y - BOTTOM - reserve - PAD) // LEADING))
                if count <= 0:
                    raise BusinessError("بيانات رأس الدفتر أطول من المساحة المتاحة للصفحة.")
                y = self._fragment(y, row, cells, offset, count)
                offset += count
                if offset < size:
                    y = self._continue(row, offset)
            if store:
                store.done += 1
        if self.result["groups"] == 1:
            for index, title in enumerate(("إعداد", "مراجعة", "اعتماد")):
                x = RIGHT - (index + .5) * WIDTH / 3
                text(self.pdf, x, y - 24, title, 10.5, "#1F2D3D", True, "center")
                box(self.pdf, x - 91, y - 46, 182, .6, MUTED)


def general_ledger_pdf(result, company, shown_columns, *, styles, debit_color, credit_color, draft_bg,
                       dimensions=(), first_page=None, cancelled=None, demo=False):
    register()
    logo = CompanyLogo(company)
    colors = {"debit": debit_color, "credit": credit_color}

    def draw(pdf):
        _Ledger(pdf, result, logo, shown_columns, styles, colors, draft_bg, dimensions, demo, cancelled).draw()

    return render_report(draw, result["shown"], first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
