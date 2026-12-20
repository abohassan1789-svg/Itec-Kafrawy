"""Model 5 for virtual stock dispatches, with or without accounting impact."""
from functools import partial

from app.printing.invoice import GREEN, STOCK, invoice_pdf
from app.printing.sales_invoice import SalesInvoice


class FakeDispatch(SalesInvoice):
    total_label = "إجمالي الإذن"
    date_label = "تاريخ الإذن"
    discount_label = "خصم الإذن"
    signers = ("مسؤول الصرف", "المراجعة", "استلام العميل")

    def title(self):
        return "إذن صرف وهمي"

    def document_info(self, d):
        dates, refs = super().document_info(d)
        if d["affects_accounts"]:
            dates.append(("يؤثر على الحسابات", 10, STOCK))
        else:
            dates.append(("للمتابعة فقط • بدون قيد محاسبي", 10, GREEN))
            if d["converted"]:
                refs.append(("تم التحويل إلى فاتورة بيع", 10, STOCK))
        return dates, refs


fake_dispatch_pdf = partial(invoice_pdf, FakeDispatch)
