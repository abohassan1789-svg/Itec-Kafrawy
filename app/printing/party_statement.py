"""كشف حساب العميل أو المورد الإجمالي والتفصيلي من لقطة الخدمة الكاملة، بنموذجي آي تيك المعتمدين."""

from __future__ import annotations

from concurrent.futures import CancelledError
from functools import lru_cache

from app.printing.arial import (
    DARK, FONTS, GREEN, INK, LEFT, LIGHT, MUTED, RED, RIGHT, WIDTH,
    grid as _grid, panel as _panel, register as _register, text, wrap,
)
from app.printing import reports
from app.printing.header import CompanyLogo
from app.printing.party_data import PartyLayout, prepare_statement
from app.printing.reports import H, W, box
from app.services.company_service import CompanyService
from app.services.errors import BusinessError

SUMMARY = {"entry_date": 62, "doc_type_name": 82, "doc_no": 97, "description": 197,
           "project_code": 83, "debit": 85, "credit": 85, "balance": 91, "customer_name": 100, "supplier_name": 100}
DETAIL = {"entry_date": 43, "doc_type_name": 75, "doc_no": 94, "description": 171, "qty": 43, "price": 60,
          "value": 70, "cash": 70, "bank": 100, "balance": 84, "customer_name": 96, "supplier_name": 96}
AMOUNTS = {"debit", "credit", "value", "cash", "bank", "balance"}
DOCUMENT = {"entry_date", "doc_no", "doc_type_name", "customer_name", "supplier_name"}


def _columns(shown, detail):
    columns = list(shown)
    keys = dict(columns)
    if detail and "doc_type_name" in keys and "doc_no" not in keys:
        # في الشاشة التفصيلية رقم المستند مرتبط بنوع العملية وبيظهر في التلميح.
        columns.insert(list(keys).index("doc_type_name") + 1, ("doc_no", "رقم المستند"))
    weights = DETAIL if detail else SUMMARY
    total = sum(weights[k] for k, _ in columns)
    return [(k, label, WIDTH * weights[k] / total) for k, label in columns]


def _field(row, key, detail, show_document, show_type, full_date):
    value = row.get(key)
    if detail and not show_document and key in DOCUMENT:
        return ""
    if key == "entry_date":
        return value.strftime("%d/%m/%Y" if full_date else "%d/%m")
    if key == "qty":
        return f"{value:,.6f}".rstrip("0").rstrip(".") if value is not None else "–"
    if key in AMOUNTS or key == "price":
        return f"{value:,.2f}" if value or key == "balance" else "–"
    if key == "description" and row.get("is_draft") and not show_type:
        return "مسودة — " + (value or "")
    return str(value or "")


def _cards(pdf, y, result, cards, layout):
    width = (WIDTH - 7 * (len(cards) - 1)) / len(cards)
    for i, (key, title, bar, fg, bg) in enumerate(cards):
        right = RIGHT - i * (width + 7)
        _panel(pdf, right - width, y, width, 47, bg, "#E2E8F0", 7)
        pdf.saveState()
        clip = pdf.beginPath()
        clip.roundRect(right - width, y - 47, width, 47, 7)
        pdf.clipPath(clip, stroke=0)
        box(pdf, right - width, y, width, 3, bar)
        pdf.restoreState()
        if key == "end" and result[key] < 0:
            title, fg = (layout.negative_all if result["is_all"] else layout.negative_single), RED
        text(pdf, right - 10, y - 17, title, 10, MUTED, True, max_width=width - 20)
        text(pdf, right - 10, y - 37, f"{result[key]:,.2f}", 16, fg, True, max_width=width - 20)


class _Statement:
    def __init__(self, pdf, result, logo, shown, cards, detail, data, layout, cancelled):
        self.pdf, self.result, self.logo = pdf, result, logo
        self.cancelled = cancelled
        self.wrap_cell = lru_cache(maxsize=2048)(wrap)
        self.detail, self.cards = detail, cards
        self.layout = layout
        self.title = f"كشف حساب {layout.party} " + ("تفصيلي" if detail else "إجمالي")
        self.amount_colors = {key: fg for key, _, _, fg, _ in cards}
        self.columns = _columns(shown, detail)
        self.keys = {k for k, _, _ in self.columns}
        self.widths = [w for _, _, w in self.columns]
        self.rows = data.rows
        self.total_height = 22 if self.detail else 25
        self.leading, self.pad = (12, 6) if detail else (13, 17)
        self.full_date = not detail or result["date_from"].year != result["date_to"].year
        self.party_name = wrap(data.party_name, 405, 12, True)
        self.filters = wrap(data.filters, WIDTH - 220, 10, True)
        self.count = data.count
        self.notes = [(wrap(data.note, WIDTH - 20, 10, True), not detail)] if data.note else []
        self.page, self.carry = 0, result["prev"]

    def _continuation(self, row):
        """مرجع نصي فقط، من الأعمدة المسموح بعرضها في الكشف."""
        parts = []
        if "doc_type_name" in self.keys and row.get("doc_type_name"):
            parts.append(row["doc_type_name"])
        if "doc_no" in self.keys and row.get("doc_no"):
            parts.append(f"\u200e{row['doc_no']}\u200e")
        if "entry_date" in self.keys:
            parts.append(row["entry_date"].strftime("%d/%m/%Y"))
        return "تابع " + ("   /   ".join(parts) if parts else "البيان")

    def _header(self, continuation=None):
        pdf, res = self.pdf, self.result
        if self.cancelled and self.cancelled():
            raise CancelledError
        if self.page:
            pdf.showPage()
        self.page += 1
        self.logo.draw(pdf, RIGHT - 84, H - 10, 84, 59)
        text(pdf, W / 2, H - 35, self.title, 21, GREEN, True, "center")
        for i, line in enumerate(self.party_name):
            text(pdf, W / 2, H - 55 - i * 14, line, 12, INK, True, "center", prepared=True)
        subtitle = self.layout.detail_title if self.detail else "ملخص الأرصدة"
        text(pdf, LEFT, H - 32, subtitle, 13, GREEN, True, "left")
        dates = f"من {res['date_from']:%d/%m/%Y} إلى {res['date_to']:%d/%m/%Y}"
        text(pdf, LEFT, H - 54, dates, 10, MUTED, True, "left")
        y = H - 72 - 14 * (len(self.party_name) - 1)
        box(pdf, LEFT, y, WIDTH, 1.6, GREEN)
        for i, line in enumerate(self.filters):
            text(pdf, RIGHT, y - 17 - 12 * i, line, 10, MUTED, True, prepared=True)
        text(pdf, LEFT, y - 17, self.count, 10, MUTED, True, "left", max_width=212)
        y -= 26 + 12 * (len(self.filters) - 1)
        _cards(pdf, y, res, self.cards, self.layout)
        y -= 56
        box(pdf, LEFT, y, WIDTH, 24, GREEN)
        x = RIGHT
        for _, label, w in self.columns:
            text(pdf, x - 4, y - 16, label, 10.4, "white", True, max_width=w - 8)
            x -= w
        _grid(pdf, y, 24, self.widths, DARK)
        y -= 24
        h = 19 if self.detail else 21
        w = self.widths[-1] if "balance" in self.keys else 100
        box(pdf, LEFT, y, WIDTH, h, "#EFF6FF")
        _grid(pdf, y, h, [WIDTH - w, w])
        text(pdf, RIGHT - 5, y - 14, "رصيد أول المدة" if self.page == 1 else "رصيد منقول من الصفحة السابقة",
             10.5, "#1D4ED8", True)
        if continuation is not None:
            text(pdf, RIGHT - 170, y - 14, self._continuation(continuation), 10, "#1D4ED8", True,
                 max_width=WIDTH - w - 180)
        text(pdf, LEFT + w - 4, y - 14, f"{self.carry:,.2f}", 10.5, "#1D4ED8", True, max_width=w - 8)
        box(pdf, LEFT, 30, WIDTH, 1, "#E2E8F0")
        text(pdf, RIGHT, 13, self.title, 9, MUTED)
        text(pdf, LEFT, 13, f"صفحة {self.page}", 9.5, GREEN, True, "left")
        return y - h

    def _cells(self, row, show_document):
        cells = []
        for key, _, width in self.columns:
            value = _field(row, key, self.detail, show_document, "doc_type_name" in self.keys, self.full_date)
            size = 10 if self.detail else 10.6
            color = INK
            if key in AMOUNTS and value != "–":
                color = RED if row[key] < 0 else self.amount_colors.get(key, INK)
            if key == "description":
                size = 10.55 if self.detail else 11
                if self.detail and row["source_type"] in {self.layout.invoice, self.layout.return_doc} and not row["is_item"]:
                    color = MUTED
            bold = key in AMOUNTS and value != "–"
            if key in AMOUNTS or key in {"entry_date", "price", "qty"}:
                lines = [value]
            else:
                lines = self.wrap_cell(value, width - 8, size, bold)
            cells.append((lines, size, color, bold))
        return cells

    def _fragment(self, y, cells, offset, count, background):
        pdf = self.pdf
        height = self.pad + self.leading * count
        box(pdf, LEFT, y, WIDTH, height, background)
        right = RIGHT
        for (key, _, width), (lines, size, color, bold) in zip(self.columns, cells, strict=True):
            if key == "entry_date":
                box(pdf, right - width, y, width, height, "#ECFDF3")
            visible = lines[offset:offset + count]
            first_y = y - (height - self.leading * len(visible)) / 2 - self.leading / 2 - size * .33
            for i, line in enumerate(visible):
                if line:
                    text(pdf, right - 4, first_y - i * self.leading, line, size, color, bold,
                         max_width=width - 8, prepared=True)
            right -= width
        _grid(pdf, y, height, self.widths)
        return y - height

    def _finish(self, y):
        pdf, res = self.pdf, self.result
        amounts = [(key, w) for key, _, w in self.columns if key in AMOUNTS]
        widths = [w for _, w in amounts]
        h = self.total_height
        box(pdf, LEFT, y, WIDTH, h, LIGHT)
        if "balance" in self.keys:
            box(pdf, LEFT, y, widths[-1], h, GREEN)
        _grid(pdf, y, h, [WIDTH - sum(widths), *widths])
        caption = "إجمالي حركة الفترة والرصيد المستحق" if not self.detail else "إجمالي الفترة والرصيد المستحق"
        if res["end"] < 0 and self.layout.negative_total:
            caption = self.layout.negative_total
        text(pdf, RIGHT - 5, y - 15, caption, 10.5, GREEN, True, max_width=WIDTH - sum(widths) - 10)
        x = LEFT + sum(widths)
        for key, w in amounts:
            value = res["end" if key == "balance" else key]
            text(pdf, x - 4, y - 15, f"{value:,.2f}", 10.5, "white" if key == "balance" else GREEN,
                 True, max_width=w - 8)
            x -= w
        y -= h
        for lines, warn in self.notes:
            for start in range(0, len(lines), self.note_capacity):
                block = lines[start:start + self.note_capacity]
                height = 11 + 12 * len(block)
                if y - height - 7 < 35:
                    y = self._header()
                y -= 7
                _panel(pdf, LEFT, y, WIDTH, height, "#FFFBEB" if warn else "#ECFDF3",
                       "#FDE68A" if warn else "#B7E4C7")
                for i, line in enumerate(block):
                    text(pdf, RIGHT - 10, y - 15 - i * 12, line, 10, "#92400E" if warn else DARK,
                         True, prepared=True)
                y -= height

    def draw(self):
        res = self.result
        self.pdf.setTitle(self.title)
        top = y = self._header()
        bottom = 36 + self.total_height
        self.note_capacity = int((top - 35 - 18) // 12)
        if top - bottom < max(24, self.pad + self.leading) or self.note_capacity < 1:
            raise BusinessError("نص فلاتر الكشف أطول من مساحة رأس الصفحة. اختصر البحث قبل الطباعة.")
        if not self.rows:
            message = "لا توجد حركات مطابقة"
            if not res["lines"] and res.get("last_move"):
                message += f"   /   آخر حركة {res['last_move']:%d/%m/%Y}"
            _grid(self.pdf, y, 24, [WIDTH])
            text(self.pdf, W / 2, y - 16, message, 10, MUTED, False, "center")
            y -= 24
        # حافظ على الإجمالي والملاحظات مع آخر حركة لو بتسع في صفحة واحدة.
        notes_height = sum(18 + 12 * len(block) for block, _ in self.notes)
        group = -1
        for index, row in enumerate(self.rows):
            if self.cancelled and self.cancelled():
                raise CancelledError
            if index == len(self.rows) - 1 and top - bottom - notes_height >= self.pad + self.leading:
                bottom += notes_height
            first = row.get("first", True)
            # القيد اليدوي ممكن يشمل أكتر من طرف. ما نخفيش اسم الطرف الجديد مع باقي سطور المستند.
            if not first and index and row.get(self.layout.code_key) != self.rows[index - 1].get(self.layout.code_key):
                first = True
            if first:
                group += 1
            cells = self._cells(row, first or y == top)
            lines = max(len(cell[0]) for cell in cells)
            # نحتفظ بالصف الكامل لو يسع صفحة، ونقسم فقط الصف الأطول من صفحة.
            if y - self.pad - self.leading * lines < bottom and (
                top - self.pad - self.leading * lines >= bottom or y - self.pad - self.leading < bottom
            ):
                y = self._header()
                if not first:
                    cells = self._cells(row, True)
                    lines = max(len(cell[0]) for cell in cells)
            offset = 0
            while offset < lines:
                count = min(lines - offset, int((y - bottom - self.pad) // self.leading))
                bg = "#FFFBEB" if row["is_draft"] else ("#F8FAFC" if group % 2 else "white")
                y = self._fragment(y, cells, offset, count, bg)
                self.carry = row["balance"]
                offset += count
                if offset < lines:
                    y = self._header(continuation=row)
        self._finish(y)


def party_pdf(result: dict, company: CompanyService, shown_columns, *, layout: PartyLayout, detail: bool,
              cards, project="", first_page=None, cancelled=None) -> bytes:
    """نفس الصفوف والشعار وفواصل الصفحات للمعاينة والملف الكامل. لا نعيد استعلام الكشف."""
    _register()
    data = prepare_statement(result, layout, detail, project)
    logo = CompanyLogo(company)

    def draw(pdf):
        _Statement(pdf, result, logo, shown_columns, cards, detail, data, layout, cancelled).draw()

    return reports.render_report(draw, len(data.rows), first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
