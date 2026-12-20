from app.repositories.fake_dispatch_repository import FakeDispatchRepository
from app.services.fake_dispatch_service import FakeDispatchService
from app.services.invoice_print_service import InvoicePrintService
from app.services.sales_invoice_service import invoice_label


class FakeDispatchPrintService(InvoicePrintService):
    PERM = FakeDispatchService.PERM
    noun = "بيانات الإذن"
    label = staticmethod(invoice_label)

    def __init__(self, db):
        self.repository = FakeDispatchRepository(db)
