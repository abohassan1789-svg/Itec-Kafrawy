from app.repositories.return_print_repository import PurchaseReturnPrintRepository, SalesReturnPrintRepository
from app.services import purchase_return_service, sales_return_service
from app.services.errors import BusinessError
from app.services.invoice_print_service import InvoicePrintService

RETURN_TOTALS = ("net_amount", "vat_amount", "total_amount")


def return_copy(record, label):
    rows = record["lines"]
    code = record["currency_code"].strip()
    if not rows:
        raise BusinessError("المرتجع مفيهوش أصناف للطباعة.")
    if any(row["currency_code"].strip() != code for row in rows):
        raise BusinessError("عملة الصنف مختلفة عن عملة المرتجع.")
    if (any(sum(row[k] for row in rows) != record[k] for k in RETURN_TOTALS)
            or any(r["net_amount"] + r["vat_amount"] != r["total_amount"] for r in rows)):
        raise BusinessError("إجماليات الأصناف لا تطابق المرتجع المحفوظ.")
    return dict(record, label=label, currency_code=code,
                show_rate=not record["is_base"])


class ReturnPrintService(InvoicePrintService):
    noun = "بيانات المرتجع"
    prepare = staticmethod(return_copy)

    def __init__(self, db):
        self.repository = self.repository_type(db)


class SalesReturnPrintService(ReturnPrintService):
    PERM = sales_return_service.PERM
    label = staticmethod(sales_return_service.return_label)
    repository_type = SalesReturnPrintRepository


class PurchaseReturnPrintService(ReturnPrintService):
    PERM = purchase_return_service.PERM
    label = staticmethod(purchase_return_service.return_label)
    repository_type = PurchaseReturnPrintRepository
