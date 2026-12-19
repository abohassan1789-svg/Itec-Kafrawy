"""التقرير بيفضل سريع لما المستخدم يكرره في نفس الجلسة؟ (قراية بس · بمهلة البرنامج الحقيقية 30 ثانية)

    py -3.11 perf_tests/repeat_reports.py ledger,trial 14
    py -3.11 perf_tests/repeat_reports.py sales,purchases 14 5y      # 5 سنين بدل شهر

بعد كذا مرة لنفس الاستعلام على نفس الاتصال القاعدة ممكن تتحول لـ «خطة عامة» محفوظة (generic plan) أبطأ بكتير.
"""
import datetime as dt
import importlib
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

F, T = dt.date(2025, 6, 1), dt.date(2025, 6, 30)
if sys.argv[3:] == ["5y"]:
    F, T = dt.date(2022, 1, 1), dt.date(2026, 12, 31)


def service(module, cls, db):
    return getattr(importlib.import_module("app.services." + module), cls)(db)


REPORTS = {
    "ledger": ("دفتر الأستاذ", lambda db: (lambda s: lambda: s.statement(date_from=F, date_to=T))(
        service("general_ledger_service", "GeneralLedgerService", db))),
    "trial": ("ميزان المراجعة (تقرير)", lambda db: (lambda s: lambda: s.report(F, T))(
        service("trial_balance_report_service", "TrialBalanceReportService", db))),
    "trial_screen": ("ميزان المراجعة (شاشة)", lambda db: (lambda s: lambda: s.trial_balance(F, T))(
        service("trial_balance_service", "TrialBalanceService", db))),
    "sales": ("تقرير المبيعات", lambda db: (lambda s: lambda: s.report(F, T))(
        service("sales_report_service", "SalesReportService", db))),
    "purchases": ("تقرير المشتريات", lambda db: (lambda s: lambda: s.report(F, T))(
        service("purchase_report_service", "PurchaseReportService", db))),
    "cashflow": ("التدفقات النقدية", lambda db: (lambda s: lambda: s.report(F, T))(
        service("cash_flow_service", "CashFlowService", db))),
    "receipts": ("تقرير سندات القبض", lambda db: (lambda s: lambda: s.report(F, T))(
        service("receipt_report_service", "ReceiptReportService", db))),
    "payments": ("تقرير سندات الصرف", lambda db: (lambda s: lambda: s.report(F, T))(
        service("payment_report_service", "PaymentReportService", db))),
    "expenses": ("تقرير المصروفات", lambda db: (lambda s: lambda: s.report(F, T))(
        service("expense_report_service", "ExpenseReportService", db))),
    "recon": ("مطابقة حسابات الرقابة", lambda db: (lambda s: lambda: s.report(T))(
        service("control_reconciliation_service", "ControlReconciliationService", db))),
    "valuation": ("تقييم المخزون", lambda db: (lambda s: lambda: s.report(T))(
        service("stock_valuation_service", "StockValuationService", db))),
    "balances": ("أرصدة مخزن", lambda db: (lambda s: lambda: s.report(T, warehouse_id=1))(
        service("warehouse_balances_service", "WarehouseBalancesService", db))),
    "stagnant": ("الأصناف الراكدة", lambda db: (lambda s: lambda: s.report(T))(
        service("stagnant_items_service", "StagnantItemsService", db))),
    "aging": ("أعمار الديون (العملاء)", lambda db: (lambda s: lambda: s.report(dt.date(2026, 12, 31), "EGP"))(
        service("debt_aging_service", "DebtAgingService", db))),
    "aging_sup": ("أعمار الديون (الموردين)", lambda db: (lambda s: lambda: s.report(dt.date(2026, 12, 31), "EGP", "supplier"))(
        service("debt_aging_service", "DebtAgingService", db))),
    "daily": ("ملخص اليوم", lambda db: (lambda s: lambda: s.summary(dt.date(2026, 12, 31)))(
        service("daily_summary_service", "DailySummaryService", db))),
    "customers": ("كشف كل العملاء", lambda db: (lambda s: lambda: s.statement(None, F, T))(
        service("customer_statement_service", "CustomerStatementService", db))),
    "customers_detail": ("كشف كل العملاء تفصيلي", lambda db: (lambda s: lambda: s.statement(None, F, T))(
        service("customer_statement_service", "CustomerDetailStatementService", db))),
    "suppliers": ("كشف كل الموردين", lambda db: (lambda s: lambda: s.statement(None, F, T))(
        service("supplier_statement_service", "SupplierStatementService", db))),
    "suppliers_detail": ("كشف كل الموردين تفصيلي", lambda db: (lambda s: lambda: s.statement(None, F, T))(
        service("supplier_statement_service", "SupplierDetailStatementService", db)))}

if __name__ == "__main__":
    names, times = sys.argv[1].split(","), int(sys.argv[2])
    for name in names:
        db = common.open_db()
        common.login_admin(db)
        label, make = REPORTS[name]
        run, took = make(db), []
        for _ in range(times):
            t = time.perf_counter()
            try:
                run()
                took.append(f"{time.perf_counter() - t:.1f}")
            except Exception as exc:  # noqa: BLE001
                took.append(f"فشل({type(exc).__name__} {time.perf_counter() - t:.0f}ث)")
                break
        print(f"{label:26} " + " · ".join(took), flush=True)
        db.close()
