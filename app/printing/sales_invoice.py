from functools import partial

from app.printing.invoice import Invoice, invoice_pdf


class SalesInvoice(Invoice):
    party = "customer"
    party_label = "العميل"
    tax_label = "الرقم الضريبي للعميل"
    reference = ("أمر العميل", "customer_ref")
    kind = "مبيعات"
    signers = ("مسؤول المبيعات", "المراجعة", "استلام العميل")


sales_invoice_pdf = partial(invoice_pdf, SalesInvoice)
