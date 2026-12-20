"""Customer-facing sales document. Only saved commercial fields cross into the renderer."""
from decimal import Decimal

from app.repositories.sales_invoice_repository import SalesInvoiceRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.sales_invoice_service import SalesInvoiceService, invoice_label

TOTALS = ("gross_amount", "line_discount", "discount_amount", "net_amount", "vat_amount", "total_amount")


def customer_copy(record):
    """Keep original line order, including different rates for the same currency."""
    multi = record["currency_mode"] == "multi"
    code = record["currency_code"].strip()
    if not record["lines"]:
        raise BusinessError("الفاتورة مفيهاش أصناف للطباعة.")
    currencies = {}
    check = Decimal("0")
    for row in record["lines"]:
        currency = row["currency_code"] = row["currency_code"].strip()
        if not multi and currency != code:
            raise BusinessError("عملة الصنف مختلفة عن عملة الفاتورة.")
        currencies[currency] = currencies.get(currency, 0) + row["total_amount"]
        check += row["total_base"] if multi else row["total_amount"]
    if check != record["total_amount"] or sum(x["header_discount"] for x in record["lines"]) != record["discount_amount"]:
        raise BusinessError("إجماليات الأصناف لا تطابق الفاتورة المحفوظة. راجع الفاتورة قبل الطباعة.")
    return dict(record, label=invoice_label(record), currency_code=code, by_currency=currencies)


class SalesInvoicePrintService:
    PERM = SalesInvoiceService.PERM

    def __init__(self, db):
        self.repository = SalesInvoiceRepository(db)

    def invoice(self, invoice_id, version):
        for action in ("view", "export"):
            PermissionService.require(f"{self.PERM}.{action}")
        record = self.repository.print_data(invoice_id, version)
        if record is None:
            raise BusinessError("الفاتورة اتغيّرت أو اتحذفت. حدّث الشاشة قبل الطباعة.")
        return customer_copy(record)
