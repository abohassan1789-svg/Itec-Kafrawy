from functools import partial

from app.printing.invoice import Invoice, invoice_pdf


class PurchaseInvoice(Invoice):
    party = "supplier"
    party_label = "المورد"
    tax_label = "الرقم الضريبي للمورد"
    reference = ("رقم فاتورة المورد", "supplier_invoice_no")
    kind = "مشتريات"
    signers = ("مسؤول المشتريات", "المراجعة", "مسؤول الاستلام")


purchase_invoice_pdf = partial(invoice_pdf, PurchaseInvoice)
