"""مصطلحات كشف العميل وملاحظات التحصيل."""

from functools import partial

from app.printing.party_data import PartyLayout
from app.printing.party_statement import party_pdf


def _cheque(ch, owner):
    return f"شيك رقم {ch['cheque_no']}{owner} {ch['status_name']} بقيمة {ch['amount']:,.2f} جنيه"


CUSTOMER = PartyLayout(
    code_key="customer_code", party="عميل", all_title="كل العملاء", detail_title="الأصناف والتحصيل",
    invoice="sales_invoice", return_doc="sales_return", negative_single="رصيد للعميل",
    negative_all="رصيد للعملاء",
    cash_title="تحصيل نقدي", returns_label="مرتجع مبيعات شامل الضريبة",
    manual_label="قيود دائنة يدوية", cheque_action="الاستلام", cheque_label=_cheque,
    filtered_note="عمود «تحصيل نقدي» يشمل المرتجعات والخصومات المسموح بها عند وجودها.",
)
customer_pdf = partial(party_pdf, layout=CUSTOMER)
