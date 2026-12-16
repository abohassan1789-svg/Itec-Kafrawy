"""معاينة البنك من مسار الطباعة الفعلي. الشعار فقط من القاعدة، الحركات كلها تجريبية."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from app.printing.bank import COLUMNS, bank_pdf
from app.services.company_service import CompanyService

# المبالغ بالقروش للتأكد من بقاء الكسور في الإجماليات والرصيد المنقول.
MOVEMENTS = [
    ("سند قبض", "RV", "تحويل وارد مقابل توريد تجهيزات فرع الشركة الجديد بموجب أمر التوريد PO-2026-0141 بعد مراجعة محضر الاستلام واعتماد الدفعة الأولى.", "شركة النخيل", 2550075),
    ("سند صرف", "PV", "سداد دفعة للمورد بتحويل بنكي", "مؤسسة المدى", -860000),
    ("قيد يومية", "JV", "عمولة تحويل محلي", "–", -6250),
    ("تحويل", "CT", "إيداع نقدي من الخزينة الرئيسية", "–", 1500000),
    ("شيك وارد", "CH", "تحصيل شيك مستحق", "شركة الندى", 1230000),
    ("سند صرف", "PV", "تحويل إيجار المقر عن شهر نوفمبر", "شركة الأفق", -690000),
    ("سند قبض", "RV", "تحصيل رصيد فاتورة سابقة", "مؤسسة الريان", 427525),
    ("شيك صادر", "CH", "صرف شيك مشتريات", "شركة المنار", -925000),
    ("مصروف", "EX", "سداد اشتراك خدمات الاتصالات", "شبكات الغد", -82550),
    ("سند قبض", "RV", "تحويل الدفعة الثانية", "شركة النخيل", 1275000),
    ("تحويل", "CT", "تغذية خزينة الفرع", "–", -500000),
    ("قيد يومية", "JV", "مصاريف كشف الحساب", "–", -2500),
]
DEMO_COLUMNS = [column for column in COLUMNS if column[0] != "bank_account_code"]


def sample(*, long=False):
    opening = Decimal("86500.50")
    balance = opening
    rows = []
    for i, (kind, prefix, description, party, cents) in enumerate(MOVEMENTS * (4 if long else 1)):
        if long and i == 14:
            description = "تفاصيل التسوية البنكية " + "، ".join(
                f"مراجعة مستند مرجعي رقم REF-{j:03d}" for j in range(1, 47)
            ) + " ومطابقة الرصيد في نهاية التسوية."
        value = Decimal(cents) / 100
        balance += value
        rows.append(dict(kind="line", entry_date=date(2026, 11, 1 + i // 2), doc_no=f"{prefix}-2026-{i+1:05d}",
                         description=description, doc_type_name=kind, party=party, bank_account_code="BNK-001-01",
                         debit=max(value, 0), credit=max(-value, 0), balance=balance))
    return dict(prev=opening, debit=sum(r["debit"] for r in rows), credit=sum(r["credit"] for r in rows),
                end=balance, lines=len(rows), shown=len(rows), rows=rows, is_all=False, bank_id=None,
                holders=[dict(name="الحساب الجاري", code="BNK-001-01", bank_name="بنك الرواد", currency_code="EGP")],
                date_from=date(2026, 11, 1), date_to=date(2026, 11, 30), source_type=None,
                search="", include_drafts=False, filtered=False)


def preview(company, *, long=False):
    return bank_pdf(sample(long=long), company, DEMO_COLUMNS, demo=True)


if __name__ == "__main__":
    Path(__file__).with_name("bank-final.pdf").write_bytes(preview(CompanyService()))
