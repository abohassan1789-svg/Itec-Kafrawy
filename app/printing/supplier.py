"""مصطلحات كشف المورد وملاحظات السداد، من غير إعادة حساب أرصدة الخدمة."""

from functools import partial

from app.printing.party_data import PartyLayout
from app.printing.party_statement import party_pdf


def _cheque(ch, owner):
    return f"شيك صادر رقم {ch['cheque_no']}{owner} بقيمة {ch['amount']:,.2f} جنيه لم يُصرف بعد"


SUPPLIER = PartyLayout(
    code_key="supplier_code", party="مورد", all_title="كل الموردين", detail_title="الأصناف والسداد",
    invoice="purchase_invoice", return_doc="purchase_return", negative_single="الرصيد على المورد",
    negative_all="الرصيد على الموردين",
    cash_title="سداد نقدي", returns_label="مرتجع مشتريات شامل الضريبة",
    manual_label="قيود مدينة يدوية", cheque_action="الإصدار", cheque_label=_cheque,
    filtered_note="عمود «سداد نقدي» يشمل مرتجعات المشتريات والقيود المدينة اليدوية عند وجودها.",
    negative_total="إجمالي الفترة والرصيد الختامي",
)
supplier_pdf = partial(party_pdf, layout=SUPPLIER)
