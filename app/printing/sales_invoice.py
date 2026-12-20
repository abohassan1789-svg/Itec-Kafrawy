"""Sales invoice model 5 with per-line discounts. All amounts come from the saved document."""
from concurrent.futures import CancelledError

from app.printing.amount_words import amount_words
from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text, wrap
from app.printing.batches import tracked
from app.printing.header import CompanyLogo
from app.printing.invoice_layout import InvoiceTable, signatures
from app.printing.landscape import CARRY_BG, GREEN, INK, LINE, MUTED, RED, STOCK, WHITE
from app.printing.reports import H, box, render_report
from app.services.sales_invoice_print_service import TOTALS
from app.services.sales_invoice_service import fmt_rate
from app.services.stock_ledger_service import fmt_qty

FLOOR = 40
FIELDS = (
    ("line_no", "م", 26, "بيانات الصنف"), ("item_code", "الكود", 66, "بيانات الصنف"),
    ("item_name", "اسم الصنف", 163, "بيانات الصنف"), ("unit_name", "الوحدة", 46, "الكمية والسعر"),
    ("qty", "الكمية", 52, "الكمية والسعر"), ("unit_price", "سعر الوحدة", 76, "الكمية والسعر"),
    ("discount_pct", "النسبة", 44, "تفصيل الخصومات"), ("line_discount", "خصم الصنف", 67, "تفصيل الخصومات"),
    ("header_discount", "خصم الفاتورة", 69, "تفصيل الخصومات"),
    ("net_amount", "قبل الضريبة", 76, "القيمة بعد الخصم"), ("tax_rate", "ضريبة %", 42, "القيمة بعد الخصم"),
    ("vat_amount", "الضريبة", 64, "القيمة بعد الخصم"), ("total_amount", "الإجمالي", 84, "القيمة بعد الخصم"),
)


def money(value):
    return f"{value:,.2f}"


def _values(row):
    result = {k: money(row[k]) for k in ("line_discount", "header_discount", "net_amount", "vat_amount", "total_amount")}
    result.update(line_no=str(row["line_no"]), item_code=row["item_code"], item_name=row["item_name"],
                  unit_name=row["unit_name"], qty=fmt_qty(row["qty"]), currency_code=row["currency_code"],
                  fx_rate=fmt_rate(row["fx_rate"]),
                  unit_price=money(row["unit_price"]) if round(row["unit_price"], 2) == row["unit_price"]
                  else fmt_qty(row["unit_price"]), discount_pct=fmt_rate(row["discount_pct"])+"%",
                  tax_rate=fmt_rate(row["tax_rate"] or 0)+"%")
    return result


class _Invoice:
    def __init__(self, pdf, document, logo, demo, cancelled):
        self.pdf, self.doc, self.logo = pdf, document, logo
        self.demo, self.cancelled = demo, cancelled
        self.multi = document["currency_mode"] == "multi"
        self.code = document["currency_code"]
        fields = list(FIELDS)
        if self.multi:
            fields.insert(5, ("currency_code", "العملة", 42, "الكمية والسعر"))
            fields.insert(6, ("fx_rate", "سعر الصرف", 64, "الكمية والسعر"))
            fields = [f for f in fields if f[0] != "header_discount"]
        self.table = InvoiceTable(pdf, fields)
        self.running = 0

    def page(self, first=False):
        pdf, d = self.pdf, self.doc
        if not first:
            pdf.showPage()
        self.logo.draw(pdf, RIGHT-113, H-11, 113, 60)
        title = "فاتورة مبيعات" if d["stock_kind"] == "invoice" else "بيان مبيعات"
        draft = d["status"] == "draft"
        if draft:
            title += "  •  مسودة غير مرحّلة"
        text(pdf, LEFT+WIDTH/2, H-35, title, 20, RED if draft else GREEN, True, "center")
        text(pdf, LEFT+WIDTH/2, H-57, d["label"], 13, STOCK, True, "center")
        box(pdf, LEFT, H-15, 201, 51, STOCK)
        box(pdf, LEFT+197, H-15, 4, 51, GREEN)
        label = "المعادل الإجمالي" if self.multi else "إجمالي الفاتورة"
        text(pdf, LEFT+186, H-31, f"{label}  •  {d['currency_name']}", 10, WHITE, True, max_width=175)
        text(pdf, LEFT+186, H-55, f"{money(d['total_amount'])}  {self.code}", 18, WHITE, True, max_width=175)
        box(pdf, LEFT, H-76, WIDTH, 1, LINE)
        box(pdf, LEFT, 32, WIDTH, .7, LINE)
        text(pdf, RIGHT, 17, d["label"], 10, STOCK, True)
        if draft or self.demo:
            note = "بيانات تجريبية  •  غير صالحة للتعامل" if self.demo else "مسودة غير مرحّلة"
            text(pdf, LEFT+WIDTH/2, 17, note, 10, RED if draft else MUTED, True, "center")
        text(pdf, LEFT, 17, f"صفحة {pdf.getPageNumber()}", 10, STOCK, True, "left")
        self.y = H-83
        if first:
            self.metadata()
        else:
            text(pdf, RIGHT, self.y-11, d["customer_name"], 10, STOCK, True, max_width=WIDTH-190)
            text(pdf, LEFT, self.y-11, f"{d['invoice_date']:%d/%m/%Y}", 10, STOCK, True, "left")
            self.y -= 20

    def metadata(self):
        d = self.doc
        customer = [("العميل  /  \u200e"+d["customer_code"], 10, MUTED), (d["customer_name"], 13, GREEN)]
        if d["customer_tax_no"]:
            customer.append(("الرقم الضريبي للعميل  \u200e"+d["customer_tax_no"], 10, STOCK))
        dates = [(f"تاريخ الفاتورة   {d['invoice_date']:%d/%m/%Y}", 11, STOCK)]
        if d["pay_kind"] == "credit":
            dates.append((f"آجل   •   الاستحقاق   {d['due_date']:%d/%m/%Y}", 11, GREEN))
        else:
            dates.append(("نقدي", 11, GREEN))
        project = "  •  ".join(x for x in (d["project_code"], d["project_name"]) if x)
        refs = [(label+"  \u200e"+value, 10, STOCK) for label, value in (
            ("أمر العميل", d["customer_ref"]), ("أمر التوريد", project), ("الرقم الإلكتروني", d["e_invoice_no"])) if value]
        low = self.y
        for x, width, block in ((RIGHT, 290, customer), (RIGHT-300, 210, dates), (RIGHT-520, WIDTH-520, refs)):
            y = self.y
            for value, size, color in block:
                for line in wrap(value, width, size, True):
                    y -= size+4
                    text(self.pdf, x, y, line, size, color, True, prepared=True)
            low = min(low, y)
        self.y = low-9
        box(self.pdf, LEFT, self.y, WIDTH, .7, LINE)

    def head(self):
        d = self.doc
        basis = "أسعار الوحدة شاملة الضريبة" if d["prices_include_vat"] else "أسعار الوحدة غير شاملة الضريبة"
        if d["stock_kind"] == "statement":
            basis = "بيان بدون ضريبة"
        currency = "كل سطر بعملته" if self.multi else "العملة  "+self.code
        text(self.pdf, RIGHT, self.y-17, f"تفاصيل الأصناف  /  {len(d['lines']):,}", 11, STOCK, True)
        text(self.pdf, LEFT, self.y-17, currency+"   •   "+basis, 10, MUTED, True, "left")
        self.y = self.table.head(self.y-25)

    def carry(self, label):
        box(self.pdf, LEFT, self.y, WIDTH, 20, CARRY_BG)
        text(self.pdf, RIGHT-6, self.y-14, label + ("  •  المعادل" if self.multi else ""), 10, STOCK, True)
        value = f"{money(self.running)} {self.code}"
        text(self.pdf, LEFT+6, self.y-14, value, 10, STOCK, True, "left", WIDTH-110)
        self.y -= 20

    def details(self, reserve):
        self.head()
        for i, row in enumerate(tracked(self.doc["lines"])):
            if self.cancelled and self.cancelled():
                raise CancelledError
            values = _values(row)
            for start, chunk, height, end in self.table.fragments(values):
                last = end and i == len(self.doc["lines"])-1
                tail = reserve if last else 20
                if self.y-height-tail < FLOOR and (i or start):
                    self.carry("يُرحّل")
                    self.page()
                    self.head()
                    self.carry("منقول")
                    if start:
                        text(self.pdf, RIGHT-5, self.y-13, f"تكملة السطر {row['line_no']}  •  {row['item_code']}",
                             10, GREEN, True, max_width=WIDTH-10)
                        self.y -= 19
                self.y = self.table.row(self.y, i, height, {} if start else values, chunk)
                if not start:
                    self.running += row["total_base"] if self.multi else row["total_amount"]

    def totals(self, words):
        d = self.doc
        self.y -= 12
        if self.multi:
            for code, amount in d["by_currency"].items():
                if self.y < FLOOR+25:
                    self.page()
                text(self.pdf, RIGHT-3, self.y-12, f"إجمالي الأصناف بعملة  {code}", 10, STOCK, True)
                text(self.pdf, LEFT+4, self.y-12, f"{money(amount)} {code}", 11, GREEN, True, "left")
                self.y -= 19
        if self.y < FLOOR+105+len(words)*13:
            self.page()
        labels = ["قيمة الأصناف", "خصم الأصناف", "خصم الفاتورة", "الصافي قبل الضريبة", "القيمة المضافة",
                  "المعادل الإجمالي" if self.multi else "إجمالي الفاتورة"]
        widths = [WIDTH*.156]*5 + [WIDTH*.22]
        x = RIGHT
        for k, title, w in zip(TOTALS, labels, widths):
            x -= w
            end = k == "total_amount"
            if end:
                box(self.pdf, x, self.y, w, 48, GREEN)
            text(self.pdf, x+w/2, self.y-16, title, 10, WHITE if end else STOCK, True, "center", w-6)
            value = money(d[k]) + (" "+self.code if end else "")
            text(self.pdf, x+w/2, self.y-36, value, 13 if end else 12, WHITE if end else INK, True, "center", w-8)
        grid(self.pdf, self.y, 48, widths, LINE)
        self.y -= 55
        for line in words:
            text(self.pdf, RIGHT, self.y-11, line, 10.5, GREEN, True, prepared=True)
            self.y -= 13
        signatures(self.pdf, 65, ("مسؤول المبيعات", "المراجعة", "استلام العميل"))

    def draw(self):
        self.page(True)
        words = wrap(f"المبلغ بالحروف  ({self.code})   {amount_words(self.doc['total_amount'])}", WIDTH, 10.5, True)
        reserve = 128+13*len(words)+(min(4, len(self.doc["by_currency"]))*19 if self.multi else 0)
        self.details(reserve)
        self.totals(words)


def sales_invoice_pdf(result, company, columns=(), *, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)

    def draw(pdf):
        _Invoice(pdf, result, logo, demo, cancelled).draw()

    return render_report(draw, len(result["lines"]), first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
