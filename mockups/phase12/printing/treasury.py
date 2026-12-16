"""خمسة مقترحات فقط، بدون ربط تصميم بشاشة الخزينة.

التوليد من جذر المشروع: py -3.11 -m mockups.phase12.printing.treasury
"""

from datetime import date
from itertools import groupby
from pathlib import Path

from reportlab.pdfgen.canvas import Canvas

from app.printing.header import CompanyLogo
from app.printing.reports import (
    H, INK, LEFT, LINE, MUTED, REPORT_SIZE, RIGHT, W, WIDTH, box, grid_row, register_fonts, text,
)
from app.printing.cash_statement import draw_statement
from app.printing.treasury import COLUMNS, treasury_header, treasury_pdf
from app.services.company_service import CompanyService

STYLES = (
    ("١", "ملخص الأرصدة", "#10633f", "#e7f5ee"),
    ("٢", "دفتر بالأبيض والأسود", "#202020", "#f0f0f0"),
    ("٣", "تحليل حسب المستند", "#124975", "#e8f2fa"),
    ("٤", "إقفال يومي", "#08625f", "#e5f4f1"),
    ("٥", "جرد وتوقيعات", "#263b55", "#eff3f7"),
)
# بيانات تجريبية ثابتة بالجنيه لمقارنة الأشكال بنفس الحركات.
OPENING = 18_500
ROWS = (
    (1, "سند قبض", "RV-0141", "تحصيل دفعة مقدمة", "الصفا", 10500),
    (1, "سند صرف", "PV-0032", "سداد فاتورة توريد", "المنار", -4250),
    (1, "مصروف", "EX-0017", "نقل بضاعة", "النقل السريع", -650),
    (2, "فاتورة بيع", "SI-0205", "بيع نقدي", "الأفق", 7250),
    (2, "مصروف", "EX-0018", "أدوات مكتبية", "المكتبة", -375),
    (2, "سند قبض", "RV-0142", "تحصيل رصيد سابق", "النخيل", 3000),
    (3, "سند صرف", "PV-0033", "دفعة شراء", "المنار", -5100),
    (3, "سند قبض", "RV-0143", "دفعة تحت الحساب", "الصفا", 4800),
    (3, "مصروف", "EX-0019", "صيانة دورية", "الفني", -925),
    (4, "فاتورة بيع", "SI-0206", "بيع نقدي", "النخيل", 3200),
    (4, "سند صرف", "PV-0034", "سداد دفعة مستحقة", "الرواد", -6430),
    (4, "مصروف", "EX-0020", "شحن طلبية", "النقل السريع", -520),
)


def totals(rows):
    values = [row[-1] for row in rows]
    return sum(max(v, 0) for v in values), sum(max(-v, 0) for v in values)


def money(value):
    return f"{value:,.2f}" if value else "–"


def demo_statement():
    income, spent = totals(ROWS)
    balance = OPENING
    lines = []
    for day, kind, ref, description, party, change in ROWS:
        balance += change
        if ref == "RV-0141":
            description = ("تحصيل دفعة مقدمة عن توريد وتركيب شبكة للمقر الجديد، "
                           "طبقًا لأمر التوريد PO-2026-0141 والاتفاق على تسليم الدفعة الأولى خلال نوفمبر.")
        lines.append(dict(kind="line", entry_date=date(2026, 11, day), doc_no=ref, doc_type_name=kind,
                          description=description, party=party, debit=max(0, change), credit=max(0, -change),
                          balance=balance))
    return dict(prev=OPENING, debit=income, credit=spent, end=balance, rows=lines,
                is_all=False, holders=[dict(name="الخزينة الرئيسية", code="TRS-001", currency_code="EGP")],
                include_drafts=False, source_type=None, search="", filtered=False,
                date_from=date(2026, 11, 1), date_to=date(2026, 11, 4), shown=len(lines), lines=len(lines))


DEMO_COLUMNS = [c for c in COLUMNS if c[0] != "treasury_code"]


def ledger(pdf, y, number, accent, tint):
    grid = number == 2
    daily = number == 4
    height = {2: 23, 3: 17, 4: 15, 5: 17}[number]
    amounts = [100, 100, 107]
    widths = [62, 85, 76, WIDTH - 62 - 85 - 76 - 86 - sum(amounts), 86] + amounts
    headings = ["التاريخ", "المستند", "الرقم", "البيان", "الطرف", "مقبوضات", "مدفوعات", "الرصيد"]
    if daily:
        date_width = widths.pop(0)
        widths[2] += date_width
        headings.pop(0)

    def line(cells, sizes, h, bg="white", fg=INK, bold=False, numeric=3):
        nonlocal y
        box(pdf, LEFT, y, WIDTH, h, bg)
        right = RIGHT
        assert abs(sum(sizes) - WIDTH) < .01
        for idx, (cell, width) in enumerate(zip(cells, sizes, strict=True)):
            if grid:
                pdf.setStrokeColor("#555555")
                pdf.setLineWidth(.45)
                pdf.rect(right - width, y - h, width, h, fill=0)
            is_amount = idx >= len(cells) - numeric
            x = right - 6
            text(pdf, x, y - h / 2 - 3, cell, 9.2 if is_amount else 8.7, fg,
                 bold or idx == len(cells) - 1)
            right -= width
        if not grid:
            grid_row(pdf, y, h, sizes, dark=fg == "white")
        y -= h

    def closing(label, rows, final=False):
        inc, paid = totals(rows)
        line([label, money(inc), money(paid), money(balance)], [WIDTH - sum(amounts)] + amounts,
             22 if final else 15, accent if final and not grid else tint,
             "white" if final and not grid else accent, True)

    balance = OPENING
    line(headings, widths, 25, tint if grid else accent, accent if grid else "white", True)
    line(["رصيد أول المدة", money(balance)], [WIDTH - amounts[-1], amounts[-1]], 23, tint, accent, True, 1)
    for day, records in groupby(ROWS, key=lambda r: r[0]):
        group = list(records)
        if daily:
            weekday = ("الأحد", "الإثنين", "الثلاثاء", "الأربعاء")[day - 1]
            line([f"{weekday}   •   {day} نوفمبر ٢٠٢٦"], [WIDTH], 15, accent, "white", True, 0)
        for _, kind, ref, description, party, change in group:
            balance += change
            cells = [] if daily else [f"{day:02}/11"]
            cells.extend([kind, ref, description, party, money(max(change, 0)), money(max(-change, 0)), money(balance)])
            line(cells, widths, height, "white" if grid or daily or day % 2 else "#f7f9fb")
        if daily:
            closing("إقفال اليوم", group)
    closing("إجمالي الفترة ورصيد آخر المدة", ROWS, True)
    if number == 3:
        y -= 20
        text(pdf, RIGHT, y, "الحركة حسب نوع المستند", 12, accent, True)
        y -= 10
        columns = [WIDTH - 325, 85, 120, 120]
        line(["نوع المستند", "عدد الحركات", "مقبوضات", "مدفوعات"], columns, 17, tint, accent, True, 2)
        for kind in dict.fromkeys(r[1] for r in ROWS):
            matching = [r for r in ROWS if r[1] == kind]
            inc, paid = totals(matching)
            line([kind, str(len(matching)), money(inc), money(paid)], columns, 17, numeric=2)
    return y


def signatures(pdf, y, number, accent, tint):
    if number == 5:
        income, spent = totals(ROWS)
        box(pdf, LEFT, y, WIDTH, 80, tint)
        box(pdf, RIGHT - 3, y, 3, 80, "#ac772e")
        text(pdf, RIGHT - 14, y - 20, "مطابقة رصيد الخزينة", 11, accent, True)
        for i, label in enumerate(("الرصيد الدفتري", "النقدية الفعلية", "العجز أو الزيادة")):
            x = RIGHT - 14 - i * WIDTH / 3
            text(pdf, x, y - 42, label, 9, MUTED)
            if i == 0:
                text(pdf, x, y - 65, money(OPENING + income - spent), 13, accent, True)
            else:
                box(pdf, x - 138, y - 65, 138, .6, MUTED)
        y -= 88
    names = ["أمين الخزينة", "المراجع"]
    if number == 5:
        names.append("المدير المالي")
    for i, title in enumerate(names):
        x = RIGHT - i * WIDTH / len(names)
        text(pdf, x, y - 10, title, 9, accent, True)
        box(pdf, x - 139, y - 32, 139, .6, MUTED)


def render(company: CompanyService, output: Path) -> None:
    logo = CompanyLogo(company)
    register_fonts()
    pdf = Canvas(str(output), pagesize=REPORT_SIZE, invariant=True)
    pdf.setTitle("كشف حساب خزينة | خمسة نماذج للطباعة")
    sample = demo_statement()
    draw_statement(pdf, logo, sample, DEMO_COLUMNS, treasury_header(sample), demo=True)
    pdf.showPage()
    for number, (digit, title, accent, tint) in enumerate(STYLES[1:], 2):
        logo.draw(pdf, RIGHT - 85, H - 11, 85, 62)
        box(pdf, LEFT, H - 21, 26, 26, accent)
        text(pdf, LEFT + 13, H - 40, digit, 15, "white", True, "center")
        text(pdf, LEFT, H - 64, title, 10, accent, True, "left")
        text(pdf, W / 2, H - 36, "كشف حساب خزينة", 19, accent, True, "center")
        text(pdf, W / 2, H - 58, "الخزينة الرئيسية   •   ١ إلى ٤ نوفمبر ٢٠٢٦", 10, INK, False, "center")
        box(pdf, LEFT, H - 75, WIDTH, 1.5, accent)
        text(pdf, RIGHT, H - 91, "جنيه مصري    /    كل أنواع المستندات", 9, MUTED)
        text(pdf, LEFT, H - 91, "١٢ حركة مرحّلة", 9, MUTED, False, "left")
        y = ledger(pdf, H - 100, number, accent, tint)
        if number in (2, 4, 5):
            signatures(pdf, y - 12, number, accent, tint)
        box(pdf, LEFT, 32, WIDTH, .7, LINE)
        text(pdf, RIGHT, 17, "معاينة طباعة   •   بيانات تجريبية", 8.5, MUTED)
        text(pdf, LEFT, 17, f"النموذج {digit} من ٥", 8.5, accent, True, "left")
        pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    company = CompanyService()
    render(company, Path(__file__).with_suffix(".pdf"))
    Path(__file__).with_name("treasury-final.pdf").write_bytes(
        treasury_pdf(demo_statement(), company, DEMO_COLUMNS, demo=True))
