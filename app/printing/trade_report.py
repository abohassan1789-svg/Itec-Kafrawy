"""تنسيق طباعة التقارير التفصيلية. المبالغ الموقّعة من خدمة التقرير."""
import re
from concurrent.futures import CancelledError
from dataclasses import dataclass
from functools import lru_cache, partial

from app.printing.batches import tracked
from app.printing.arial import (
    DARK, FONTS, GREEN, INK, LEFT, LIGHT, MUTED, RED, RIGHT, WIDTH,
    card_background, grid, panel, register, text, wrap,
)
from app.printing.header import CompanyLogo
from app.printing.reports import H, W, box, render_report
from app.services.errors import BusinessError


@dataclass(frozen=True)
class TradeLayout:
    kind: str
    party: str
    all_parties: str
    action: str
    noun: str
    money: tuple[str, ...]

    @property
    def title(self):
        return f"تقرير ال{self.noun} والمرتجعات"


WEIGHTS = {"doc_date": 43, "doc_no": 94, "supplier": 103, "customer": 103, "item": 180, "unit": 40, "warehouse": 74,
           "project": 70, "stock_kind": 53, "goods_kind": 53, "pay_kind": 50, "e_invoice_no": 92, "ref_no": 75,
           "qty": 40, "price": 60, "discount": 57, "net": 73, "vat": 66, "total": 76,
           "cost": 68, "profit": 68, "fc": 85}
DOCUMENT = {"doc_date", "doc_no", "supplier", "customer", "project", "stock_kind", "pay_kind", "e_invoice_no", "ref_no"}
BOTTOM, LEADING = 36, 12
BLUE = "#1D4ED8"
EXCLUDED_BG = "#F3F4F6"
EXCLUDED_INK = "#4B5563"


def _scope(result, dimensions):
    parts = ["المبالغ بالجنيه", "الحركات المرحّلة والمسودات" if result["include_drafts"] else "الحركات المرحّلة فقط",
             *dimensions]
    if result.get("include_fake") and not result["doc_kind"] and not result["no_e_invoice"]:
        parts.append("شامل الصرف الوهمي")
    if result["no_e_invoice"]:
        parts.append("فواتير بلا رقم إلكتروني")
    if result["search"]:
        parts.append(f"بحث «{result['search']}»")
    return "  •  ".join(parts)


def _note(result, columns):
    parts = ["الصافي بعد الخصم وقبل الضريبة. الإجمالي شامل ضريبة القيمة المضافة."]
    if result["return"]["lines"]:
        parts.append("المرتجعات بالسالب في الجدول.")
    if result["include_drafts"]:
        parts.append("المسودات داخلة في الإجماليات.")
    if result.get("fake", {}).get("lines"):
        parts.append("الصرف الوهمي للكمية فقط خارج الصافي.")
    if "profit" in columns:
        parts.append("الربح محسوب للسطور ذات التكلفة المسجّلة فقط.")
    return "  ".join(parts)


def _item_note(row):
    if row.get("is_fake"):
        description = "مؤثر على الحسابات" if row["counted"] else "كمية فقط"
        note = f"صرف وهمي — {description}"
        if row["source_no"]:
            note += f" · تحوّل إلى {row['source_no']}"
        return note
    if row["is_return"]:
        details = ["مرتجع", row["reason"]]
        if row["source_no"]:
            details.append(f"من \u200e{row['source_no']}\u200e")
        return " — ".join(s for s in details if s)
    return ""


class DetailReport:
    """الرأس والبطاقات وحدود الجدول والتفاف الصفوف والإجماليات المنقولة."""
    document_label = "رقم المستند"
    subtitle = "تفاصيل الأصناف"
    main_amount = "total"
    grand_style = (LIGHT, GREEN)
    weights = WEIGHTS
    compact = False      # الفلاتر والبطاقات في أول صفحة بس، وسطر «ينقل» في آخر كل صفحة
    carried_in, carried_out = "إجمالي منقول من الصفحة السابقة", "ينقل للصفحة التالية"
    detail_color = DARK
    note_style = ("#ECFDF3", "#B7E4C7", DARK)
    kinds_height = 0     # ارتفاع اللي ``_after_totals`` بترسمه بين الإجمالي والملاحظات

    def __init__(self, pdf, result, logo, columns, layout, cards, draft_bg, dimensions, demo, cancelled):
        self.layout = layout
        self.pdf, self.r, self.logo = pdf, result, logo
        self.cards, self.draft_bg, self.demo = cards, draft_bg, demo
        self.cancelled = cancelled
        self.page = 0
        self.wrap = lru_cache(maxsize=2048)(wrap)
        self.columns = columns
        weight = sum(self.weights[k] for k, _ in columns)
        self.widths = {k: WIDTH * self.weights[k] / weight for k, _ in columns}
        self.amounts = [k for k in self.widths if k in layout.money]
        self.carry = dict.fromkeys(self.amounts, 0)
        self.size = 10 if len(columns) <= 11 else 9 if len(columns) <= 14 else 8
        self.pad = 4 if len(columns) <= 11 else 2
        self.line_height, self.row_pad = (10, 4) if len(columns) > 14 else (LEADING, 6)
        self.full_date = result["date_from"].year != result["date_to"].year
        self.name = wrap(self._heading(result), 395, 12, True)
        self._prepare(result, dimensions)
        self.totals = [row for row in result["rows"] if row["kind"] != "line"]
        self.note_height = 11 + LEADING * len(self.notes)
        self.finish_height = (22 * len(self.totals) if self.amounts else 0) + self.kinds_height + 7 + self.note_height
        pdf.setTitle(self.layout.title)

    def _heading(self, result):
        party = result[self.layout.party]
        return f"{party['name']}  /  {party['code']}" if party else self.layout.all_parties

    def _reference(self, row):
        refs = [row[k] for k in ("doc_no", "ref_no") if k in self.widths and row[k]]
        if "doc_date" in self.widths:
            refs.append(row["doc_date"].strftime("%d/%m/%Y"))
        return " / ".join(refs) or "الصنف"

    def _check(self):
        if self.cancelled and self.cancelled():
            raise CancelledError

    def _header(self, continued=None):
        self._check()
        pdf, r = self.pdf, self.r
        if self.page:
            pdf.showPage()
        self.page += 1
        y = H - 72 - 14 * (len(self.name) - 1)
        summary = self.page == 1 or not self.compact
        top = y - 26 - LEADING * (len(self.scope) - 1) - 56 - 24 if summary else y - 34
        if top - 19 - self.finish_height - self.row_pad - self.line_height < BOTTOM:
            raise BusinessError("نص فلاتر التقرير أطول من مساحة رأس الصفحة. اختصر البحث وأعد المحاولة.")
        self.logo.draw(pdf, RIGHT - 84, H - 10, 84, 59)
        text(pdf, W / 2, H - 35, self.layout.title, 21, GREEN, True, "center")
        for i, line in enumerate(self.name):
            text(pdf, W / 2, H - 55 - i * 14, line, 12, INK, True, "center", prepared=True)
        text(pdf, LEFT, H - 32, self.subtitle, 13, GREEN, True, "left")
        dates = f"من {r['date_from']:%d/%m/%Y} إلى {r['date_to']:%d/%m/%Y}"
        text(pdf, LEFT, H - 54, dates, 10, MUTED, True, "left")
        box(pdf, LEFT, y, WIDTH, 1.6, GREEN)
        if summary:
            self._summary(y, top + 80)
        box(pdf, LEFT, top + 24, WIDTH, 24, GREEN)
        x = RIGHT
        for key, label in self.columns:
            width = self.widths[key]
            if key == "doc_no":
                label = self.document_label
            text(pdf, x - self.pad, top + 8, label, self.size + .4, "white", True, max_width=width - 2 * self.pad)
            x -= width
        grid(pdf, top + 24, 24, list(self.widths.values()), DARK)
        box(pdf, LEFT, 30, WIDTH, 1, "#E2E8F0")
        text(pdf, RIGHT, 13, self.layout.title + ("   •   بيانات تجريبية" if self.demo else ""), 9, MUTED)
        text(pdf, LEFT, 13, f"صفحة {self.page}", 9.5, GREEN, True, "left")
        if self.page > 1 and (self.amounts or continued):
            label = self.carried_in if self.amounts else ""
            if continued:
                label += "    تابع " + self._reference(continued)
            top = self._total(top, label, self.carry, "carry")
        return top

    def _summary(self, y, card_top):
        pdf = self.pdf
        for i, line in enumerate(self.scope):
            text(pdf, RIGHT, y - 17 - LEADING * i, line, 10, "#92400E" if self.r["include_drafts"] else MUTED,
                 True, prepared=True)
        text(pdf, LEFT, y - 17, self.count, 10, MUTED, True, "left", max_width=224)
        width = (WIDTH - 7 * (len(self.cards) - 1)) / len(self.cards)
        for i, (key, label, bar, fg, bg) in enumerate(self.cards):
            right = RIGHT - i * (width + 7)
            card_background(pdf, right, card_top, width, bar, bg)
            text(pdf, right - 10, card_top - 17, label, 10, MUTED, True, max_width=width - 20)
            text(pdf, right - 10, card_top - 37, self.values[key], 16, fg, True, max_width=width - 20)

    def _next_page(self, y, continued=None):
        if self.compact:
            self._total(y, self.carried_out, self.carry, "carry")
        return self._header(continued)

    def _total_amount(self, key, values):
        return "–" if values[key] is None else f"{values[key]:,.2f}"

    def _add_to_carry(self, row):
        for key in self.carry:
            if row[key] is not None:
                self.carry[key] += row[key]

    def _total(self, y, label, values, kind):
        # أعمدة الإجماليات متجاورة. ما بعدها (البيان والفواتير مثلًا) يظل فارغًا.
        height = 19 if kind == "carry" else 22
        bg, fg = {"grand": self.grand_style, "carry": ("#EFF6FF", BLUE), "total_return": ("#FEF2F2", RED),
                  "total_bank": ("#EFF6FF", BLUE), "total_fake": ("#E5E7EB", "#374151")}.get(kind, (LIGHT, GREEN))
        widths = [self.widths[k] for k in self.amounts]
        if self.amounts:
            last = list(self.widths).index(self.amounts[-1])
            trailing = sum(list(self.widths.values())[last + 1:])
            if trailing:
                widths.append(trailing)
        caption = WIDTH - sum(widths)
        box(self.pdf, LEFT, y, WIDTH, height, bg)
        text(self.pdf, RIGHT - 5, y - height + 6, label, 10.5, fg, True, max_width=caption - 10)
        x = RIGHT - caption
        for key in self.amounts:
            width = self.widths[key]
            highlight = key == self.main_amount and kind == "grand"
            if highlight:
                box(self.pdf, x - width, y, width, height, fg)
            amount = self._total_amount(key, values)
            text(self.pdf, x - self.pad, y - height + 6, amount, self.size + .5,
                 "white" if highlight else fg, True, max_width=width - 2 * self.pad)
            x -= width
        grid(self.pdf, y, height, [caption, *widths])
        return y - height

    def _fragment(self, y, cells, offset, count, background, detail_color):
        height = self.row_pad + self.line_height * count
        box(self.pdf, LEFT, y, WIDTH, height, background)
        x = RIGHT
        for (key, width), (lines, size, color, bold, note) in zip(self.widths.items(), cells, strict=True):
            if key == "doc_date" and background not in (self.draft_bg, EXCLUDED_BG):
                box(self.pdf, x - width, y, width, height, "#ECFDF3")
            end = min(offset + count, len(lines) + len(note))
            baseline = y - (height - self.line_height * (end - offset)) / 2 - self.line_height / 2
            for i in range(offset, end):
                detail = i >= len(lines)
                value = note[i - len(lines)] if detail else lines[i]
                font = size - .85 if detail else size
                text(self.pdf, x - self.pad, baseline - font * .33, value, font, detail_color if detail else color, bold,
                     max_width=width - 2 * self.pad, prepared=True)
                baseline -= self.line_height
            x -= width
        grid(self.pdf, y, height, list(self.widths.values()))
        return y - height

    def _finish(self, y):
        if self.amounts:
            for row in self.totals:
                y = self._total(y, self._total_label(row), row, row["kind"])
        y = self._after_totals(y) - 7
        background, border, color = self.note_style
        panel(self.pdf, LEFT, y, WIDTH, self.note_height, background, border)
        for i, line in enumerate(self.notes):
            text(self.pdf, RIGHT - 10, y - 15 - LEADING * i, line, 10, color, True, prepared=True)

    def _after_totals(self, y):
        return y

    def _empty(self, y):
        grid(self.pdf, y, 30, [WIDTH])
        text(self.pdf, W / 2, y - 19, self.empty_message, 11, MUTED, False, "center")

    def draw(self):
        top = y = self._header()
        if not self.line_count:
            self._empty(y)
            return
        previous, group = None, -1
        for index, row in enumerate(tracked(self.r["rows"])):
            if row["kind"] != "line":
                break
            self._check()
            doc = row.get("doc_kind"), row["doc_id"]
            first = doc != previous
            if first:
                group += 1
            previous = doc
            counted = row.get("counted", True)
            background = "#F8FAFC" if group % 2 else "white"
            if row["is_draft"]:
                background = self.draft_bg
            elif not counted:
                background = EXCLUDED_BG
            detail_color = RED if row.get("is_return") else (self.detail_color if counted else EXCLUDED_INK)
            # احتفظ بالإجماليات مع آخر سطر وكرّر هوية المستند لو بدأ سطر جديد منه في صفحة جديدة.
            bottom = BOTTOM + (self.finish_height if index == self.line_count - 1 else 19 if self.compact else 0)
            cells = self._cells(row, first or y == top)
            length = max(len(c[0]) + len(c[4]) for c in cells)
            if y != top and y - self.row_pad - self.line_height * length < bottom:
                top = y = self._next_page(y)
                if not first:
                    cells = self._cells(row, True)
                    length = max(len(c[0]) + len(c[4]) for c in cells)
            offset = 0
            while offset < length:
                count = min(length - offset, int((y - bottom - self.row_pad) // self.line_height))
                y = self._fragment(y, cells, offset, count, background, detail_color)
                # إذن الكمية فقط له إجمالي منفصل. التكلفة والربح غير المتاحين لا يدخلان في المنقول.
                if not offset and counted:
                    self._add_to_carry(row)
                offset += count
                if offset < length:
                    top = y = self._next_page(y, row)
        self._finish(y)


class _TradeReport(DetailReport):
    def _prepare(self, result, dimensions):
        layout = self.layout
        self.line_count = result["lines"]
        self.empty_message = f"لا توجد {self.layout.noun} أو مرتجعات مطابقة للفلاتر المختارة"
        self.scope = wrap(_scope(result, dimensions), WIDTH - 230, 10, True)
        self.notes = wrap(_note(result, self.widths), WIDTH - 20, 10, True)
        self.values = {"docs": f"{result['docs']:,}", layout.kind: f"{result[layout.kind]['net']:,.2f}",
                       "return": f"{abs(result['return']['net']):,.2f}", "vat": f"{result['vat']:,.2f}",
                       "total": f"{result['total']:,.2f}"}
        self.count = (f"سطور {result['lines']:,}  /  مستندات {self.layout.action} {result[self.layout.kind]['docs']:,}"
                 f"  /  مرتجعات {result['return']['docs']:,}")
        if result.get("fake", {}).get("docs"):
            self.count += f"  /  خارج الصافي {result['fake']['docs']:,}"

    def _total_label(self, row):
        if row["kind"] == "total_fake":
            label = "إجمالي الصرف الوهمي للكمية فقط — خارج الصافي"
        elif row["kind"] == "total_return":
            label = "إجمالي المرتجعات"
        elif row["kind"] == "grand":
            label = f"صافي ال{self.layout.noun}" if self.r[self.layout.kind]["lines"] else "إجمالي المرتجعات"
            if "total" in self.amounts:
                label += " شامل الضريبة"
        else:
            label = f"إجمالي ال{self.layout.noun}"
        return label

    def _cells(self, row, first):
        cells = []
        for key, width in self.widths.items():
            value = row[key]
            size = self.size
            bold = key in self.layout.money
            color = {"net": "#087443", "vat": "#6D28D9"}.get(key, INK)
            if row["is_return"] and (bold or key in ("qty", "doc_no")):
                color = RED
            elif row["is_draft"] and key == "doc_no":
                color = "#92400E"
            elif not row.get("counted", True):
                color = EXCLUDED_INK
            elif key == "profit" and value is not None and value < 0:
                color = RED
            available = width - 2 * self.pad
            if not first and key in DOCUMENT:
                lines = []
            elif key == "doc_date":
                lines = [value.strftime("%d/%m/%Y" if self.full_date else "%d/%m")]
            elif key == "doc_no":
                # الفاتورة الملغى ترحيلها تفضل برقمها الرسمي، فميّزها حتى في الطباعة بالأبيض والأسود.
                lines = [value] if value.isascii() and len(value) <= 14 else self.wrap(value, available, size)
                if row["is_draft"] and not value.startswith("مسودة"):
                    lines = self.wrap("مسودة", available, size) + lines
            elif key == "e_invoice_no" and value.isascii() and len(value) <= 12:
                lines = [value]
            elif key == "qty":
                lines = [f"{value:,.6f}".rstrip("0").rstrip(".")]
            elif key == "price" or bold:
                show_zero = key in ("price", "cost", "profit") and value is not None
                lines = [f"{value:,.2f}" if value or show_zero else "–"]
            elif key == "item":
                size += .55
                # احمِ ترتيب المقاسات مثل 4×16 وسط الكلام العربي.
                name = re.sub(r"\d+(?:×\d+)+", "\u200e" + r"\g<0>" + "\u200e", row["item_name"])
                if row["is_draft"] and "doc_no" not in self.widths:
                    name = "مسودة — " + name
                lines = self.wrap(name, available, size)
                note = _item_note(row)
                if note:
                    cells.append((lines, size, color, bold, self.wrap(note, available, size - .85)))
                    continue
            else:
                lines = self.wrap(value, available, size)
            cells.append((lines, size, color, bold, []))
        return cells


def detail_pdf(result, company, shown_columns, *, report_type, layout, cards, draft_bg, dimensions=(),
               demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        report_type(pdf, result, logo, shown_columns, layout, cards, draft_bg, dimensions, demo, cancelled).draw()

    return render_report(draw, sum(r["kind"] == "line" for r in result["rows"]), first_page=first_page,
                         cancelled=cancelled, initial_font=FONTS[0])


trade_pdf = partial(detail_pdf, report_type=_TradeReport)
