"""طباعة المصروفات حسب النوع، بقيم الجنيه وإجماليات خدمة التقرير."""
from functools import partial

from app.printing.arial import RED
from app.printing.trade_report import detail_pdf
from app.printing.voucher_report import VoucherLayout, VoucherReport


class ExpenseReport(VoucherReport):
    document_label = "رقم المصروف"
    subtitle = "تفاصيل المصروفات"
    noun = "مصروفات"
    metric = "vat"
    note = "إجمالي المصروفات يشمل ضريبة القيمة المضافة."
    weights = {"doc_date": 70, "doc_no": 108, "expense_type": 124, "source": 146, "currency": 48,
               "amount_fc": 78, "fx_rate": 50, "net": 78, "vat": 65, "amount": 102, "payee": 95,
               "description": 225, "receipt_no": 74, "project": 76}

    def _prepare(self, result, dimensions):
        if result["expense_type"] and result["expense_type"]["has_children"]:
            dimensions = ("يشمل الأنواع الفرعية", *dimensions)
        super()._prepare(result, dimensions)


expense_pdf = partial(detail_pdf, report_type=ExpenseReport,
                      layout=VoucherLayout("تقرير المصروفات", "expense_type", "كل الأنواع", RED,
                                           ("net", "vat", "amount")))
