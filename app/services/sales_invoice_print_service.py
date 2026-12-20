from app.repositories.sales_invoice_repository import SalesInvoiceRepository
from app.services.invoice_print_service import InvoicePrintService
from app.services.sales_invoice_service import SalesInvoiceService, invoice_label


class SalesInvoicePrintService(InvoicePrintService):
    label = staticmethod(invoice_label)
    PERM = SalesInvoiceService.PERM

    def __init__(self, db):
        self.repository = SalesInvoiceRepository(db)
