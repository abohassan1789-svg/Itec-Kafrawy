"""كشف البنك يستخدم ملخص الأرصدة بنفس جدول الخزينة ومصطلحات الشاشة البنكية."""

from app.printing.cash_statement import StatementHeader, statement_pdf

COLUMNS = [("entry_date", "التاريخ"), ("bank_account_code", "الحساب"), ("doc_type_name", "نوع المستند"),
           ("doc_no", "رقم المستند"), ("description", "البيان"), ("party", "الطرف"),
           ("debit", "إيداعات"), ("credit", "سحوبات"), ("balance", "الرصيد")]


def _scope(result):
    accounts = result["holders"]
    if result["is_all"]:
        bank = accounts[0]["bank_name"] if result["bank_id"] is not None else "كل البنوك"
        currency = result["currency"] or "كل العملات"
        return f"كل الحسابات البنكية ({len(accounts)})   /   {bank}   /   {currency}"
    account = accounts[0]
    name = account["name"]
    if account["bank_name"] not in name:
        name = f"{account['bank_name']}   /   {name}"
    return f"{name}   /   {account['code']}   /   {account['currency_code']}"


def bank_pdf(result, company, shown_columns, *, demo=False, first_page=None, cancelled=None):
    header = StatementHeader("كشف حساب بنك", _scope(result), "الإيداعات", "السحوبات")
    if result["is_all"] and result["bank_id"] is None and any(key == "bank_account_code" for key, _ in shown_columns):
        banks = {a["code"]: a["bank_name"] for a in result["holders"]}

        # قائمة قابلة لإعادة القراءة حتى لا تستهلك المعاينة حركات الملف الكامل.
        rows = [row | {"bank_account_code": f"{row['bank_account_code']}\n{banks[row['bank_account_code']]}"}
                for row in result["rows"] if row["kind"] == "line"]
        result = result | {"rows": rows}
    return statement_pdf(result, company, shown_columns, header, demo=demo, first_page=first_page, cancelled=cancelled)
