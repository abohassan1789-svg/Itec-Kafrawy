"""بيانات كشف الخزينة الخاصة بنموذج ملخص الأرصدة."""

from app.printing.cash_statement import StatementHeader, statement_pdf

COLUMNS = [("entry_date", "التاريخ"), ("treasury_code", "الخزنة"), ("doc_type_name", "نوع المستند"),
           ("doc_no", "رقم المستند"), ("description", "البيان"), ("party", "الطرف"),
           ("debit", "مقبوضات"), ("credit", "مدفوعات"), ("balance", "الرصيد")]


def _scope(result):
    if result["is_all"]:
        return "كل الخزائن" + (f"   /   {result['currency']}" if result["currency"] else "")
    holder = result["holders"][0]
    return f"{holder['name']}   /   {holder['code']}   /   {holder['currency_code']}"


def treasury_header(result):
    return StatementHeader("كشف حساب خزينة", _scope(result), "المقبوضات", "المدفوعات")


def treasury_pdf(result, company, shown_columns, *, demo=False, first_page=None, cancelled=None):
    return statement_pdf(result, company, shown_columns, treasury_header(result), demo=demo,
                         first_page=first_page, cancelled=cancelled)
