"""قياس مصادر كروت «لوحة المؤشرات» من التقارير الموجودة زي ما هي (قاعدة الاختبار بس — قراية بس).

بيجاوب على سؤال واحد قبل التنفيذ: لو الداشبورد نده التقارير نفسها، كل كارت بياخد كام ثانية؟
كل مصدر: أول مرة · ووسيط 3 مرات بعدها في نفس الجلسة.
    PYTHONUTF8=1 py -3.11 perf_tests/check_kpi_sources.py
"""
import common  # noqa: I001  (لازم الأول: بيحوّل أي اتصال لقاعدة الاختبار)

from datetime import date
from statistics import median
from time import perf_counter

from app.services.control_reconciliation_service import ControlReconciliationService
from app.services.expense_report_service import ExpenseReportService
from app.services.payment_report_service import PaymentReportService
from app.services.project_profitability_service import ProjectProfitabilityService
from app.services.purchase_report_service import PurchaseReportService
from app.services.receipt_report_service import ReceiptReportService
from app.services.sales_report_service import SalesReportService
from app.services.stock_valuation_service import StockValuationService

common.banner()
db = common.open_db()
common.login_admin(db)
last = db.fetch_value("SELECT max(entry_date) FROM acc.journal_entries WHERE status = 'posted'")
month = last.replace(day=1)
two = month.replace(year=month.year - 1, month=12) if month.month == 1 else month.replace(month=month.month - 1)
PERIODS = {"آخر شهرين": (two, last), "سنة": (date(last.year, 1, 1), last)}


def sources(start, end):
    return {
        "المبيعات ومرتجعها": lambda: SalesReportService(db).report(start, end, page_size=1),
        "المشتريات ومرتجعها": lambda: PurchaseReportService(db).report(start, end, page_size=1),
        "سندات القبض": lambda: ReceiptReportService(db).report(start, end, page_size=1),
        "سندات الصرف": lambda: PaymentReportService(db).report(start, end, page_size=1),
        "المصروفات": lambda: ExpenseReportService(db).report(start, end, page_size=1),
        "أرباح أوامر التوريد": lambda: ProjectProfitabilityService(db).report(start, end),
        "رصيد العملاء (لحد «إلى»)": lambda: ControlReconciliationService(db).report(end, group="customers"),
        "رصيد الموردين (لحد «إلى»)": lambda: ControlReconciliationService(db).report(end, group="suppliers"),
        "تقييم المخزون (لحد «إلى»)": lambda: StockValuationService(db).report(end),
    }


for name, (start, end) in PERIODS.items():
    print(f"\n{name}: {start} ← {end}", flush=True)
    firsts, repeats = 0.0, 0.0
    for label, run in sources(start, end).items():
        times = []
        for _ in range(4):
            t = perf_counter()
            run()
            times.append(perf_counter() - t)
        firsts += times[0]
        repeats += median(times[1:])
        print(f"  {label:<28} أول مرة {times[0]:6.2f} ث · التكرار {median(times[1:]):6.2f} ث", flush=True)
    print(f"  {'المجموع ورا بعض':<28} أول مرة {firsts:6.2f} ث · التكرار {repeats:6.2f} ث", flush=True)
