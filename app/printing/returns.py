"""Returns use saved net unit prices, including when one return spans multiple invoices."""
from functools import partial

from app.printing.invoice import FIELDS, GREEN, STOCK, WIDTH, Invoice, invoice_pdf, line_values
from app.printing.purchase_invoice import PurchaseInvoice
from app.printing.sales_invoice import SalesInvoice
from app.services.return_print_service import RETURN_TOTALS


class Return(Invoice):
    date_key = "return_date"
    total_label = "إجمالي المرتجع"

    def title(self):
        return "مرتجع " + self.kind

    def fields(self):
        fields = list(FIELDS[:6])
        fields.append(("source_invoice_no", "رقم الفاتورة", 116, "الفاتورة الأصلية"))
        if self.doc["show_rate"]:
            fields.append(("fx_rate", "سعر الصرف", 70, "الفاتورة الأصلية"))
        fields.extend((k, label, w, "قيمة المرتجع") for k, label, w, _ in FIELDS[9:])
        return fields

    def values(self, row):
        return dict(line_values(row), source_invoice_no=row["source_invoice_no"] or "بدون فاتورة")

    def document_info(self, d):
        pay = "نقدي" if d["pay_kind"] == "cash" else "آجل"
        dates = [(f"تاريخ المرتجع   {d['return_date']:%d/%m/%Y}", 11, STOCK), (pay, 11, GREEN)]
        project = "  •  ".join(x for x in (d["project_code"], d["project_name"]) if x)
        refs = [(label+"  \u200e"+value, 10, STOCK) for label, value in (
            (self.reference[0], d[self.reference[1]]), ("سبب المرتجع", d["reason_name"]),
            ("أمر التوريد", project)) if value]
        return dates, refs

    def summary(self):
        return RETURN_TOTALS, ["الصافي قبل الضريبة", "القيمة المضافة", self.total_label], [WIDTH/3]*3


class SalesReturn(Return, SalesInvoice):
    reference = ("مرجع العميل", "customer_ref")
    signers = ("مسؤول المبيعات", "المراجعة", "توقيع العميل")


class PurchaseReturn(Return, PurchaseInvoice):
    reference = ("رقم إشعار المورد", "supplier_note_no")
    signers = ("مسؤول المشتريات", "المراجعة", "توقيع المورد")


sales_return_pdf = partial(invoice_pdf, SalesReturn)
purchase_return_pdf = partial(invoice_pdf, PurchaseReturn)
