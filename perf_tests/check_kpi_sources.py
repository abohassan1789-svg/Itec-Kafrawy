"""قياس كروت «لوحة المؤشرات» على قاعدة الاختبار (قراية بس): وقت ظهور كل كارت، ومطابقته لتقريره.

كل قياس على اتصال جديد (الاتصال بيبطأ بعد ~3 ث على الجهاز ده حتى من غير شغل)، و«جلسة طويلة» = نفس الاتصال بعدها.

    PYTHONUTF8=1 py -3.11 perf_tests/check_kpi_sources.py
"""
import common  # noqa: I001  (لازم الأول: بيحوّل أي اتصال لقاعدة الاختبار)

from datetime import date
from time import perf_counter

from app.database.db import Database
from app.services.control_reconciliation_service import ControlReconciliationService
from app.services.kpi_dashboard_service import KpiDashboardService, KpiFilters
from app.services.project_profitability_service import ProjectProfitabilityService
from app.services.purchase_report_service import PurchaseReportService
from app.services.receipt_report_service import ReceiptReportService
from app.services.sales_report_service import SalesReportService
from app.services.stock_valuation_service import StockValuationService

common.banner()
db = common.open_db()
common.need_version(db, 76)               # المهندس رقم على الأمر
common.login_admin(db)
service = KpiDashboardService(db)
year = date(2026, 1, 1), date(2026, 12, 31)
two = date(2026, 11, 1), date(2026, 12, 31)
order = db.fetch_one("SELECT p.id, p.customer_id, p.engineer_id FROM acc.projects p WHERE p.engineer_id IS NOT NULL "
                     "AND p.customer_id IS NOT NULL ORDER BY (SELECT count(*) FROM sales.sales_invoices s "
                     "WHERE s.project_id = p.id) DESC, p.id LIMIT 1")
supplier = db.fetch_value("SELECT supplier_id FROM purch.purchase_invoices GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
CASES = {"آخر شهرين": KpiFilters(*two), "سنة": KpiFilters(*year),
         "سنة + عميل": KpiFilters(*year, customer_id=order["customer_id"]),
         "سنة + مورد": KpiFilters(*year, supplier_id=supplier),
         "سنة + مهندس": KpiFilters(*year, engineer=order["engineer_id"]),
         "سنة + أمر توريد": KpiFilters(*year, project_id=order["id"])}


def run(filters, database=None):
    source = KpiDashboardService(database or Database(common.TEST_SETTINGS))
    start = last = perf_counter()
    cards, times = {}, {}
    for card in source.cards(filters):
        now = perf_counter()
        cards[card["key"]], times[card["key"]] = card, now - last
        last = now
    return cards, times, last - start


kept = {}
for name, filters in CASES.items():
    runs = [run(filters) for _ in range(3)]
    kept[name] = runs[-1][0]
    print(f"\n{name}: {' / '.join(f'{r[2]:.2f}' for r in runs)} ث · جلسة طويلة {run(filters, db)[2]:.2f} ث")
    print("  " + " · ".join(f"{k} {v:.2f}" for k, v in runs[-1][1].items() if v >= .005), flush=True)

cards = kept["آخر شهرين"]
sales = SalesReportService(db).report(*two, page_size=1)
buy = PurchaseReportService(db).report(*two, page_size=1)
controls = ControlReconciliationService(db)
same = {
    "المبيعات": cards["sales"]["value"] == sales["sale"]["total"] and cards["sales"]["count"] == sales["sale"]["docs"],
    "مرتجعها": cards["sales_returns"]["value"] == -sales["return"]["total"],
    "المشتريات": cards["purchases"]["value"] == buy["purchase"]["total"],
    "القبض": cards["receipts"]["value"] == ReceiptReportService(db).report(*two, page_size=1)["amount"],
    "الأرباح": cards["profits"]["value"] == ProjectProfitabilityService(db).report(*two)["profit"],
    **{f"المخزون {day}": next(c for c in service.cards(KpiFilters(day, day)) if c["key"] == "stock")["value"]
       == StockValuationService(db).report(day)["value"] for day in (two[1], date(2025, 12, 31), date(2024, 6, 30))},
    "العملاء = الأستاذ": cards["customers"]["value"] == sum(
        r["ledger"] for r in controls.report(two[1], group="customers")["rows"]),
    "الموردين = الأستاذ": abs(cards["suppliers"]["value"]) == abs(sum(
        r["ledger"] for r in controls.report(two[1], group="suppliers")["rows"])),
}
print("\nالمطابقة:", " · ".join(f"{k} {'✅' if v else '❌'}" for k, v in same.items()))
