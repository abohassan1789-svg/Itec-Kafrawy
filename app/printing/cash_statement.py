"""طباعة كشوف حساب الخزينة والبنك من لقطة الخدمة الكاملة، بنفس أرصدة الشاشة حتى مع فلاتر العرض."""

from __future__ import annotations

from concurrent.futures import CancelledError
from dataclasses import dataclass

from app.printing.batches import tracked
from app.printing.header import CompanyLogo
from app.printing.reports import (
    H, INK, LEFT, LINE, MUTED, RIGHT, W, WIDTH, box, grid_row, register_fonts, render_report, text, wrap,
)
from app.services.company_service import CompanyService
from app.services.errors import BusinessError

GREEN, TINT = "#10633f", "#e7f5ee"
WEIGHTS = {"entry_date": 78, "treasury_code": 72, "bank_account_code": 99, "doc_type_name": 86,
           "doc_no": 89, "description": 173, "party": 95, "debit": 88, "credit": 88, "balance": 98}
AMOUNTS = {"debit", "credit", "balance"}
LEADING, PADDING, BOTTOM = 13, 9, 65


@dataclass(frozen=True)
class StatementHeader:
    title: str
    scope: str
    debit: str
    credit: str

    @property
    def cards(self):
        return (("prev", "رصيد أول المدة"), ("debit", self.debit),
                ("credit", self.credit), ("end", "رصيد آخر المدة"))


def _filters(result):
    parts = ["الأرصدة بالجنيه", "شامل المسودات" if result["include_drafts"] else "المرحّل فقط"]
    if result["source_type"]:
        kind = next((t["type_name"] for t in result["by_type"] if t["source_type"] == result["source_type"]),
                    result["source_type"])
        parts.append(f"المستند {kind}")
    if result["search"]:
        parts.append(f"بحث «{result['search']}»")
    if result["filtered"]:
        parts.append("الأرصدة والإجماليات لكل حركات الفترة قبل فلتر العرض")
    return "    •    ".join(parts)


def _cells(row, columns):
    cells = []
    for key, _, width in columns:
        value = row.get(key)
        if key in AMOUNTS:
            cells.append([f"{value:,.2f}" if value or key == "balance" else "–"])
        elif key == "entry_date":
            cells.append([value.strftime("%d/%m/%Y")])
        else:
            label = str(value or "")
            if key == "description" and row.get("is_draft") and not any(c[0] == "doc_type_name" for c in columns):
                label = "مسودة — " + label
            cells.append(wrap(label, width - 12, 10))
    return cells


def _header(pdf, logo, result, columns, page, carry, header, demo):
    logo.draw(pdf, RIGHT - 85, H - 11, 85, 62)
    text(pdf, W / 2, H - 32, header.title, 19, GREEN, True, "center")
    scope = wrap(header.scope, WIDTH - 360, 10, True)
    for i, line in enumerate(scope):
        text(pdf, W / 2, H - 50 - 13 * i, line, 10, INK, True, "center", prepared=True)
    text(pdf, LEFT, H - 30, "١   /   ملخص الأرصدة" if demo else "ملخص الأرصدة", 11, GREEN, True, "left")
    period = f"من {result['date_from']:%d/%m/%Y} إلى {result['date_to']:%d/%m/%Y}"
    text(pdf, LEFT, H - 49, period, 9, MUTED, False, "left")
    y = H - max(76, 47 + 13 * len(scope))
    box(pdf, LEFT, y, WIDTH, 1.5, GREEN)
    filters = wrap(_filters(result), WIDTH - 146, 9)
    for i, line in enumerate(filters):
        text(pdf, RIGHT, y - 15 - i * 12, line, 9, MUTED, prepared=True)
    count = f"{result['shown']:,} من {result['lines']:,}" if result["filtered"] else f"{result['lines']:,}"
    text(pdf, LEFT, y - 15, count + " حركة", 9, MUTED, False, "left")
    y -= 13 + len(filters) * 12
    width = (WIDTH - 21) / 4
    for i, (key, label) in enumerate(header.cards):
        right = RIGHT - i * (width + 7)
        box(pdf, right - width, y, width, 43, GREEN if i == 3 else TINT)
        text(pdf, right - 10, y - 14, label, 9, "white" if i == 3 else GREEN)
        text(pdf, right - 10, y - 34, f"{result[key]:,.2f}", 14, "white" if i == 3 else INK, True,
             max_width=width - 20)
    y -= 52
    box(pdf, LEFT, y, WIDTH, 23, GREEN)
    grid_row(pdf, y, 23, [width for _, _, width in columns], dark=True)
    right = RIGHT
    for _, label, width in columns:
        text(pdf, right - 6, y - 15, label, 9, "white", True, max_width=width - 12)
        right -= width
    y -= 23
    box(pdf, LEFT, y, WIDTH, 19, TINT)
    balance_width = columns[-1][2] if columns[-1][0] == "balance" else 100
    grid_row(pdf, y, 19, [WIDTH - balance_width, balance_width])
    text(pdf, RIGHT - 7, y - 13, "رصيد أول المدة" if page == 1 else "رصيد منقول من الصفحة السابقة", 9, GREEN, True)
    text(pdf, LEFT + balance_width - 6, y - 13, f"{carry:,.2f}", 10, GREEN, True,
         max_width=balance_width - 12)
    box(pdf, LEFT, 32, WIDTH, .6, LINE)
    text(pdf, RIGHT, 17, "معاينة   •   بيانات تجريبية" if demo else header.title, 8, MUTED)
    text(pdf, LEFT, 17, f"صفحة {page}", 9, GREEN, True, "left")
    return y - 19


def _draw_row(pdf, columns, cells, start, count, y, index):
    height = PADDING + count * LEADING
    box(pdf, LEFT, y, WIDTH, height, "#f5f8fa" if index % 2 else "white")
    right = RIGHT
    for (key, _, width), lines in zip(columns, cells, strict=True):
        for n, value in enumerate(lines[start:start + count]):
            text(pdf, right - 6, y - 15 - n * LEADING, value, 10, INK, key == "balance",
                 max_width=width - 12, prepared=True)
        right -= width
    grid_row(pdf, y, height, [width for _, _, width in columns])
    return y - height


def _total(pdf, y, result, columns):
    box(pdf, LEFT, y, WIDTH, 25, GREEN)
    amounts = [width for key, _, width in columns if key in AMOUNTS]
    grid_row(pdf, y, 25, [WIDTH - sum(amounts), *amounts], dark=True)
    title = "إجمالي الفترة ورصيد آخر المدة"
    text(pdf, RIGHT - 7, y - 17, title, 10, "white", True)
    right = RIGHT
    for key, _, width in columns:
        if key in AMOUNTS:
            value = result["end" if key == "balance" else key]
            text(pdf, right - 6, y - 17, f"{value:,.2f}", 10, "white", True, max_width=width - 12)
        right -= width


def statement_pdf(result: dict, company: CompanyService, shown_columns, header: StatementHeader, *,
                  demo=False, first_page=None, cancelled=None) -> bytes:
    """يستقبل كل الصفوف من الخدمة ولا يعيد حساب أرصدة الفلتر من السطور الظاهرة."""
    logo = CompanyLogo(company)
    register_fonts()

    def draw(pdf):
        pdf.setTitle(header.title)
        draw_statement(pdf, logo, result, shown_columns, header, demo=demo, cancelled=cancelled)

    return render_report(draw, result["shown"], first_page=first_page, cancelled=cancelled)


def draw_statement(pdf, logo, result, shown_columns, header, *, demo=False, cancelled=None):
    # عرض كافٍ لكود الحساب البنكي ورقم المستند معًا في كشف كل الحسابات.
    weights = WEIGHTS | {"doc_no": 103} if "bank_account_code" in dict(shown_columns) else WEIGHTS
    total_weight = sum(weights[key] for key, _ in shown_columns)
    columns = [(key, label, WIDTH * weights[key] / total_weight) for key, label in shown_columns]
    page, carry = 1, result["prev"]

    def next_page():
        nonlocal page
        if cancelled and cancelled():
            raise CancelledError
        pdf.showPage()
        page += 1
        return _header(pdf, logo, result, columns, page, carry, header, demo)

    y = _header(pdf, logo, result, columns, page, carry, header, demo)
    capacity = int((y - BOTTOM - PADDING) // LEADING)
    if capacity < 1:
        raise BusinessError("نص فلتر البحث أطول من مساحة رأس الصفحة. اختصر البحث قبل الطباعة.")
    if not result["shown"]:
        grid_row(pdf, y, 24, [WIDTH])
        text(pdf, W / 2, y - 16, "لا توجد حركات مطابقة", 10, MUTED, False, "center")
        y -= 24
    for index, row in enumerate(tracked(r for r in result["rows"] if r["kind"] == "line")):
        if cancelled and cancelled():
            raise CancelledError
        cells = _cells(row, columns)
        lines = max(map(len, cells))
        if y - PADDING - LEADING * (lines if lines <= capacity else 1) < BOTTOM:
            y = next_page()
        start = 0
        while start < lines:
            count = min(lines - start, int((y - BOTTOM - PADDING) // LEADING))
            y = _draw_row(pdf, columns, cells, start, count, y, index)
            carry = row["balance"]
            start += count
            if start < lines:
                y = next_page()
    _total(pdf, y, result, columns)
