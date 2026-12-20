from app.repositories.purchase_invoice_repository import PurchaseInvoiceRepository
from app.services.invoice_print_service import InvoicePrintService
from app.services.purchase_invoice_service import PERM as PURCHASE_PERMISSION, invoice_label


class PurchaseInvoicePrintService(InvoicePrintService):
    label = staticmethod(invoice_label)
    PERM = PURCHASE_PERMISSION

    def __init__(self, db):
        self.repository = PurchaseInvoiceRepository(db)
