"""قياس الأداء على erp_perf_test: فتح الشاشات · البحث · الحفظ · التقارير على فترة طويلة.

    py -3.11 perf_tests/bench.py --stage 1

* مفيش أي تعديل في البرنامج: بنستخدم الشاشات والخدمات زي ما هي، والاتصال متوجّه لقاعدة الاختبار (common.py).
* كل أمر SQL بيتسجّل وقته (من غير تعديل الكود — بنلف ``psycopg.Cursor.execute``) عشان نعرف أتقل استعلام
  في كل قياس، وبعدين ``EXPLAIN (ANALYZE, BUFFERS)`` على أتقلهم ← السبب المحتمل.
* الحفظ: 15 مستند من كل نوع بتاريخ آخر يوم (بيتضافوا للبيانات — عدد صغير) + بيع بتاريخ قديم (إعادة حساب التكلفة).
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import statistics
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

import psycopg  # noqa: E402

RESULTS = HERE / "results"
D_FROM, D_TO = dt.date(2022, 1, 1), dt.date(2026, 12, 31)
LAST_DAY = dt.date(2026, 12, 15)

# ---- تسجيل وقت كل استعلام -----------------------------------------------------
_capture: list | None = None
_real_execute = psycopg.Cursor.execute


def _timed_execute(self, query, params=None, **kw):
    t = time.perf_counter()
    try:
        return _real_execute(self, query, params, **kw)
    finally:
        if _capture is not None:
            q = query if isinstance(query, str) else query.as_string(self.connection) \
                if hasattr(query, "as_string") else str(query)
            _capture.append((time.perf_counter() - t, q, params))


psycopg.Cursor.execute = _timed_execute

# الحدود (ثواني): سريع < الأول ≤ مقبول < التاني ≤ بطيء
LIMITS = {"فتح شاشة": (1.0, 3.0), "بحث": (0.5, 1.5), "حفظ": (0.5, 1.5), "تقرير": (2.0, 5.0),
          "فتح مستند": (0.3, 1.0)}


def verdict(kind: str, secs: float | None) -> str:
    if secs is None:
        return "فشل"
    fast, ok = LIMITS[kind]
    return "سريع" if secs < fast else "مقبول" if secs < ok else "بطيء"


def count_of(result) -> int | None:
    """عدد الصفوف اللي القياس رجّعها (للتقرير)."""
    if isinstance(result, list):
        return len(result)
    if isinstance(result, dict):
        for key in ("total_rows", "lines", "count", "total"):
            v = result.get(key)
            if isinstance(v, int):
                return v
        for key in ("rows", "items", "lines_rows", "records"):
            v = result.get(key)
            if isinstance(v, list):
                return len(v)
    if isinstance(result, int):
        return result
    return None


def explain(db, sql, params) -> dict | None:
    """EXPLAIN (ANALYZE, BUFFERS) لاستعلام قراءة بس (SELECT / WITH) — ملخص: أتقل عقدة · Seq Scan كبير · فرز على الديسك."""
    text = str(sql).lstrip()
    if not text[:6].upper().startswith(("SELECT", "WITH")):
        return None
    try:
        conn = db.connection()
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout = '600s'")
            plan = conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + text, params).fetchone()
        plan = list(plan.values())[0] if isinstance(plan, dict) else plan[0]
        root = plan[0]["Plan"]
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {str(exc)[:150]}"}
    nodes = []

    def walk(n):
        own = n.get("Actual Total Time", 0) * n.get("Actual Loops", 1) - sum(
            c.get("Actual Total Time", 0) * c.get("Actual Loops", 1) for c in n.get("Plans", []))
        nodes.append({"type": n.get("Node Type"), "rel": n.get("Relation Name"), "index": n.get("Index Name"),
                      "rows": n.get("Actual Rows", 0) * n.get("Actual Loops", 1), "own_ms": round(own, 1),
                      "sort": n.get("Sort Method"), "space": n.get("Sort Space Type"),
                      "filter": (n.get("Filter") or "")[:160]})
        for c in n.get("Plans", []):
            walk(c)

    walk(root)
    heavy = sorted(nodes, key=lambda x: -x["own_ms"])[:4]
    seq = [x for x in nodes if x["type"] == "Seq Scan" and x["rows"] >= 5000]
    disk = [x for x in nodes if x["space"] == "Disk"]
    return {"total_ms": round(root.get("Actual Total Time", 0), 1), "heavy": heavy, "seq_scans": seq,
            "disk_sorts": disk}


class Bench:
    def __init__(self, stage: int) -> None:
        self.stage = stage
        self.rows: list[dict] = []
        self.db = common.open_db()

    def measure(self, kind: str, name: str, fn, *, repeat: int = 1, records=None, note: str = "") -> object:
        global _capture
        times, result, err = [], None, None
        queries: list = []
        for i in range(repeat):
            _capture = []
            t = time.perf_counter()
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001
                err = f"{type(exc).__name__}: {str(exc)[:200]}"
                _capture = None
                break
            times.append(time.perf_counter() - t)
            if i == 0:
                queries = _capture
            _capture = None
        secs = statistics.median(times) if times else None
        top = sorted(queries, key=lambda q: -q[0])[:3]
        recs = records(result) if callable(records) and result is not None else \
            records if records is not None else count_of(result)
        row = {"kind": kind, "name": name, "secs": secs, "first": times[0] if times else None,
               "verdict": verdict(kind, secs), "records": recs, "error": err, "note": note,
               "n_queries": len(queries), "sql_secs": sum(q[0] for q in queries),
               "top_sql": [{"secs": round(s, 4), "sql": " ".join(str(q).split())[:1500],
                            "params": repr(p)[:500]} for s, q, p in top]}
        if row["verdict"] not in ("سريع",) and top and (secs or 0) >= 0.2:
            row["explain"] = explain(self.db, top[0][1], top[0][2])
        self.rows.append(row)
        shown = f"{secs:.3f}ث" if secs is not None else err
        print(f"  {kind:9} {name[:45]:45} {shown}  [{row['verdict']}] · {len(queries)} استعلام", flush=True)
        return result

    # ---- أعداد البيانات
    def counts(self) -> dict:
        q = self.db.fetch_value
        tables = {"customers": "party.customers", "suppliers": "party.suppliers", "items": "inv.items",
                  "sales_invoices": "sales.sales_invoices", "sales_lines": "sales.sales_invoice_lines",
                  "purchase_invoices": "purch.purchase_invoices", "purchase_lines": "purch.purchase_invoice_lines",
                  "sales_returns": "sales.sales_returns", "purchase_returns": "purch.purchase_returns",
                  "receipts": "cash.customer_receipts", "payments": "cash.supplier_payments",
                  "expenses": "exp.expenses", "transfers": "inv.stock_transfers",
                  "journal_entries": "acc.journal_entries", "journal_lines": "acc.journal_lines",
                  "stock_movements": "inv.stock_movements", "audit_log": "sec.audit_log"}
        out = {k: int(q(f"SELECT count(*) FROM {t}")) for k, t in tables.items()}
        out["documents"] = sum(out[k] for k in ("sales_invoices", "purchase_invoices", "sales_returns",
                                                 "purchase_returns", "receipts", "payments", "expenses", "transfers"))
        out["db_size"] = q("SELECT pg_size_pretty(pg_database_size(current_database()))")
        return out

    # ---- فتح الشاشات
    def screens(self) -> None:
        from PySide6.QtCore import QThreadPool
        from PySide6.QtWidgets import QApplication

        from app.ui import screen_registry
        from app.ui.common import messages

        app = QApplication.instance() or QApplication([])
        try:
            from app.ui.common.theme import apply_app_theme as theme
            theme(app)
        except Exception:  # noqa: BLE001
            pass
        popups: list[str] = []
        for fn in ("warn", "info"):
            setattr(messages, fn, lambda _p, _t, text, _fn=fn: popups.append(str(text)[:120]))
        messages.show_error = lambda _p, _t, exc: popups.append(messages.error_text(exc)[:120])
        messages.ask_yes_no = lambda *_a, **_k: False
        messages.ask_save = lambda *_a, **_k: False
        pool = QThreadPool.globalInstance()

        def settle(limit: float = 120.0) -> None:
            end = time.perf_counter() + limit
            idle = 0
            while time.perf_counter() < end and idle < 3:
                app.processEvents()
                if pool.activeThreadCount() == 0:
                    idle += 1
                else:
                    idle = 0
                    time.sleep(0.005)

        skip = {"company"}  # شاشة الشركة بتقرا اللوجو بس
        for key, factory in screen_registry.SCREEN_FACTORIES.items():
            if key in skip:
                continue
            popups.clear()
            holder = {}

            def open_it(f=factory):
                w = f()
                w.resize(1366, 768)
                w.show()
                settle()
                holder["w"] = w
                return w

            self.measure("فتح شاشة", key, open_it, note="; ".join(popups[:2]))
            w = holder.get("w")
            if w is not None:
                w.close()
                w.deleteLater()
                app.processEvents()

    # ---- البحث وفتح المستندات
    def searches(self) -> None:
        from app.services.customer_service import CustomerService
        from app.services.expense_service import ExpenseService
        from app.services.item_service import ItemService
        from app.services.journal_service import JournalService
        from app.services.purchase_invoice_service import PurchaseInvoiceService
        from app.services.sales_invoice_service import SalesInvoiceService
        from app.services.stock_transfer_service import StockTransferService
        from app.services.supplier_service import SupplierService
        from app.services.voucher_service import VoucherService

        cust_word = self.db.fetch_value(
            "SELECT split_part(c.name_ar, ' ', 2) FROM sales.sales_invoices s JOIN party.customers c "
            "ON c.id = s.customer_id WHERE NOT c.is_system GROUP BY 1 ORDER BY count(*) DESC LIMIT 1") or "منصور"
        sale_no = self.db.fetch_value("SELECT invoice_no FROM sales.sales_invoices WHERE invoice_no IS NOT NULL "
                                      "ORDER BY id DESC OFFSET 3 LIMIT 1") or "INV"
        cs, ss, its = CustomerService(), SupplierService(), ItemService()
        si, pi = SalesInvoiceService(), PurchaseInvoiceService()
        n = len
        self.measure("بحث", "العملاء — القائمة (صفحة أولى)", lambda: cs.list_customers(), repeat=3, records=n)
        self.measure("بحث", "العملاء — بحث بالاسم", lambda: cs.list_customers(cust_word), repeat=3, records=n)
        self.measure("بحث", "العملاء — قائمة الاختيار (lookup)", cs.lookup_customers, repeat=3, records=n)
        self.measure("بحث", "الموردين — بحث", lambda: ss.list_suppliers("للتوريدات"), repeat=3, records=n)
        self.measure("بحث", "الأصناف — بحث «كابل»", lambda: its.list_items("كابل"), repeat=3, records=n)
        self.measure("بحث", "الأصناف — العدد «كابل»", lambda: its.count_items("كابل"), repeat=3)
        self.measure("بحث", "الأصناف — قائمة الاختيار (lookup)", its.lookup_items, repeat=3, records=n)
        self.measure("بحث", "فواتير البيع — 5 سنين (صفحة أولى)",
                     lambda: si.list_invoices(D_FROM, D_TO), repeat=3, records=n)
        self.measure("بحث", "فواتير البيع — العدد 5 سنين", lambda: si.count_invoices(D_FROM, D_TO), repeat=3)
        self.measure("بحث", "فواتير البيع — بحث باسم العميل",
                     lambda: si.list_invoices(D_FROM, D_TO, keyword=cust_word), repeat=3, records=n)
        self.measure("بحث", "فواتير البيع — بحث بالرقم",
                     lambda: si.list_invoices(D_FROM, D_TO, keyword=sale_no), repeat=3, records=n)
        self.measure("بحث", "فواتير الشراء — 5 سنين (صفحة أولى)",
                     lambda: pi.list_invoices(D_FROM, D_TO), repeat=3, records=n)
        self.measure("بحث", "فواتير الشراء — بحث", lambda: pi.list_invoices(D_FROM, D_TO, keyword="كابل"),
                     repeat=3, records=n)
        rv, pv = VoucherService("receipt"), VoucherService("payment")
        self.measure("بحث", "سندات القبض — بحث", lambda: rv.list_vouchers(D_FROM, D_TO, keyword=cust_word),
                     repeat=3, records=n)
        self.measure("بحث", "سندات الصرف — 5 سنين", lambda: pv.list_vouchers(D_FROM, D_TO), repeat=3, records=n)
        self.measure("بحث", "المصروفات — بحث", lambda: ExpenseService().list_expenses(D_FROM, D_TO, keyword="صيانة"),
                     repeat=3, records=n)
        js = JournalService()
        self.measure("بحث", "القيود — 5 سنين (صفحة أولى)", lambda: js.list_entries(D_FROM, D_TO), repeat=3, records=n)
        self.measure("بحث", "القيود — العدد 5 سنين", lambda: js.count_entries(D_FROM, D_TO), repeat=3)
        self.measure("بحث", "القيود — بحث بالبيان", lambda: js.list_entries(D_FROM, D_TO, keyword="تحصيل"),
                     repeat=3, records=n)
        self.measure("بحث", "التحويلات المخزنية — 5 سنين",
                     lambda: StockTransferService().list_transfers(D_FROM, D_TO), repeat=3, records=n)
        sid = self.db.fetch_value("SELECT id FROM sales.sales_invoices WHERE status = 'posted' ORDER BY id DESC LIMIT 1")
        pid = self.db.fetch_value("SELECT id FROM purch.purchase_invoices WHERE status = 'posted' "
                                  "ORDER BY id DESC LIMIT 1")
        self.measure("فتح مستند", "فاتورة بيع (للعرض / التعديل)", lambda: si.get_invoice(sid), repeat=3)
        self.measure("فتح مستند", "فاتورة شراء (للعرض / التعديل)", lambda: pi.get_invoice(pid), repeat=3)

    # ---- التقارير على فترة طويلة
    def reports(self) -> None:
        from app.services.balance_sheet_service import BalanceSheetService
        from app.services.cash_flow_service import CashFlowService
        from app.services.control_reconciliation_service import ControlReconciliationService
        from app.services.customer_statement_service import CustomerStatementService
        from app.services.daily_summary_service import DailySummaryService
        from app.services.debt_aging_service import DebtAgingService
        from app.services.expense_report_service import ExpenseReportService
        from app.services.general_ledger_service import GeneralLedgerService
        from app.services.income_statement_service import IncomeStatementService
        from app.services.item_movement_service import ItemMovementService
        from app.services.item_warehouse_balances_service import ItemWarehouseBalancesService
        from app.services.payment_report_service import PaymentReportService
        from app.services.purchase_report_service import PurchaseReportService
        from app.services.receipt_report_service import ReceiptReportService
        from app.services.sales_report_service import SalesReportService
        from app.services.stagnant_items_service import StagnantItemsService
        from app.services.statement_service import StatementService
        from app.services.stock_valuation_service import StockValuationService
        from app.services.supplier_statement_service import SupplierStatementService
        from app.services.top_issued_items_service import TopIssuedItemsService
        from app.services.treasury_statement_service import TreasuryStatementService
        from app.services.trial_balance_report_service import TrialBalanceReportService
        from app.services.trial_balance_service import TrialBalanceService
        from app.services.vat_return_service import VatReturnService
        from app.services.warehouse_balances_service import WarehouseBalancesService
        from app.services.warehouse_report_service import WarehouseReportService

        q = self.db.fetch_value
        top_cust = q("SELECT customer_id FROM sales.sales_invoices GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
        top_sup = q("SELECT supplier_id FROM purch.purchase_invoices GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
        top_item = q("SELECT item_id FROM inv.stock_movements GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
        main_wh = q("SELECT id FROM inv.warehouses WHERE is_default")
        main_tr = q("SELECT id FROM cash.treasuries ORDER BY seq LIMIT 1")
        cash_acc = q("SELECT account_id FROM cash.treasuries ORDER BY seq LIMIT 1")
        R = 2
        F, T = D_FROM, D_TO
        self.measure("تقرير", "ميزان المراجعة (شاشة) — 5 سنين",
                     lambda: TrialBalanceService().trial_balance(F, T), repeat=R)
        self.measure("تقرير", "ميزان المراجعة (تقرير) — 5 سنين",
                     lambda: TrialBalanceReportService().report(F, T), repeat=R)
        self.measure("تقرير", "كشف حساب عميل (الأكثر حركة) — 5 سنين",
                     lambda: CustomerStatementService().statement(top_cust, F, T), repeat=R)
        self.measure("تقرير", "كشف حساب كل العملاء — 5 سنين",
                     lambda: CustomerStatementService().statement(None, F, T), repeat=R)
        self.measure("تقرير", "كشف حساب مورد (الأكثر حركة) — 5 سنين",
                     lambda: SupplierStatementService().statement(top_sup, F, T), repeat=R)
        self.measure("تقرير", "كشف حساب كل الموردين — 5 سنين",
                     lambda: SupplierStatementService().statement(None, F, T), repeat=R)
        self.measure("تقرير", "كشف الخزينة الرئيسية — 5 سنين",
                     lambda: TreasuryStatementService().statement(main_tr, F, T), repeat=R)
        self.measure("تقرير", "كشف حساب (حساب الخزينة) — 5 سنين",
                     lambda: StatementService().statement("account", cash_acc, F, T), repeat=R)
        self.measure("تقرير", "دفتر الأستاذ (كل الحسابات) — 5 سنين",
                     lambda: GeneralLedgerService().statement(date_from=F, date_to=T), repeat=R)
        self.measure("تقرير", "تقرير المبيعات — 5 سنين",
                     lambda: SalesReportService().report(F, T), repeat=R)
        self.measure("تقرير", "تقرير المبيعات — 5 سنين بحث «كابل»",
                     lambda: SalesReportService().report(F, T, search="كابل"), repeat=R)
        self.measure("تقرير", "تقرير المشتريات — 5 سنين",
                     lambda: PurchaseReportService().report(F, T), repeat=R)
        self.measure("تقرير", "تقرير سندات القبض — 5 سنين", lambda: ReceiptReportService().report(F, T), repeat=R)
        self.measure("تقرير", "تقرير سندات الصرف — 5 سنين", lambda: PaymentReportService().report(F, T), repeat=R)
        self.measure("تقرير", "تقرير المصروفات — 5 سنين", lambda: ExpenseReportService().report(F, T), repeat=R)
        self.measure("تقرير", "قائمة الدخل — 5 سنين", lambda: IncomeStatementService().statement(F, T), repeat=R)
        self.measure("تقرير", "الميزانية العمومية — آخر يوم", lambda: BalanceSheetService().statement(T), repeat=R)
        self.measure("تقرير", "التدفقات النقدية — 5 سنين", lambda: CashFlowService().report(F, T), repeat=R)
        self.measure("تقرير", "أعمار الديون (العملاء)",
                     lambda: DebtAgingService().report(T, "EGP", "customer"), repeat=R)
        self.measure("تقرير", "أعمار الديون (الموردين)",
                     lambda: DebtAgingService().report(T, "EGP", "supplier"), repeat=R)
        self.measure("تقرير", "أرصدة مخزن (الرئيسي) — كل الأصناف",
                     lambda: WarehouseBalancesService().report(T, warehouse_id=main_wh), repeat=R)
        self.measure("تقرير", "أرصدة الأصناف في كل المخازن",
                     lambda: ItemWarehouseBalancesService().report(T), repeat=R)
        self.measure("تقرير", "تقييم المخزون", lambda: StockValuationService().report(T), repeat=R)
        self.measure("تقرير", "حركة صنف (الأكثر حركة) — 5 سنين",
                     lambda: ItemMovementService().report(F, T, item_id=top_item), repeat=R)
        self.measure("تقرير", "تقرير المخزن (إجماليات الحركة) — 5 سنين",
                     lambda: WarehouseReportService().report(F, T), repeat=R)
        self.measure("تقرير", "أعلى الأصناف صرفاً — 5 سنين",
                     lambda: TopIssuedItemsService().report(F, T), repeat=R)
        self.measure("تقرير", "الأصناف الراكدة", lambda: StagnantItemsService().report(T), repeat=R)
        self.measure("تقرير", "إقرار ض.ق.م (شهر)", lambda: VatReturnService().report(dt.date(2026, 11, 1)), repeat=R)
        self.measure("تقرير", "مطابقة حسابات الرقابة", lambda: ControlReconciliationService().report(T), repeat=R)
        self.measure("تقرير", "ملخص اليوم", lambda: DailySummaryService().summary(LAST_DAY), repeat=R)

    # ---- الحفظ على الحجم الحالي
    def saves(self) -> None:
        import gen_data

        items = []
        for st in sorted(gen_data.STAGES):
            f = gen_data.STATE / f"stage{st}_items.json"
            if f.exists() and st <= self.stage:
                items += json.loads(f.read_text(encoding="utf-8"))
        sim = gen_data.Sim(self.db, 99, items, 0, 4242)
        for r in self.db.fetch_all("SELECT item_id, warehouse_id, sum(qty) AS q FROM inv.stock_balances "
                                   "WHERE stock_kind = 'invoice' GROUP BY 1, 2"):
            sim.stock[(r["item_id"], r["warehouse_id"])] = int(r["q"])
        for c in sim.customers[:40]:
            sim.cust_due[c] = 20000.0
        for s in sim.suppliers[:20]:
            sim.sup_due[s] = 50000.0
        sim.sale_lines.extend({"line": r["id"], "item": r["item_id"], "qty": 1, "wh": r["warehouse_id"],
                               "cust": r["customer_id"]} for r in self.db.fetch_all(
            "SELECT l.id, l.item_id, i.warehouse_id, i.customer_id FROM sales.sales_invoice_lines l "
            "JOIN sales.sales_invoices i ON i.id = l.invoice_id WHERE i.pay_kind = 'credit' AND i.status = 'posted' "
            "AND l.qty >= 2 ORDER BY l.id DESC LIMIT 60"))
        names = {"sale": "حفظ وترحيل فاتورة بيع", "purchase": "حفظ وترحيل فاتورة شراء",
                 "receipt": "حفظ وترحيل سند قبض", "payment": "حفظ وترحيل سند صرف",
                 "expense": "حفظ وترحيل مصروف", "transfer": "حفظ وترحيل تحويل مخزني",
                 "sale_return": "حفظ وترحيل مردود بيع"}
        for kind, label in names.items():
            sim.timings.clear()
            for _ in range(15):
                getattr(sim, kind)(LAST_DAY)
            ms = [t for k, t, _n in sim.timings if k == kind]
            secs = statistics.median(ms) / 1000 if ms else None
            self.rows.append({"kind": "حفظ", "name": label + " (اليوم)", "secs": secs,
                              "first": max(ms) / 1000 if ms else None, "verdict": verdict("حفظ", secs),
                              "records": len(ms), "error": None if ms else str(sim.samples.get(kind)),
                              "note": f"أبطأ مرة {max(ms) / 1000:.3f}ث" if ms else "", "n_queries": None,
                              "sql_secs": None, "top_sql": []})
            print(f"  حفظ      {label:45} {secs}  ({len(ms)} مرة)", flush=True)
        # بيع بتاريخ قديم لأكتر صنف حركة ← إعادة حساب التكلفة لكل الحركات اللي بعده
        top = self.db.fetch_one("SELECT item_id, warehouse_id FROM inv.stock_movements m WHERE warehouse_id IN "
                                "(SELECT id FROM inv.warehouses WHERE NOT is_virtual) GROUP BY 1, 2 "
                                "ORDER BY count(*) DESC LIMIT 1")
        old_day = dt.date(2022, 6, 1)
        vat = sim.vat14
        cust = sim.customers[0]
        data = {"invoice_date": old_day, "customer_id": cust, "warehouse_id": top["warehouse_id"],
                "currency_code": "EGP", "pay_kind": "credit", "due_date": old_day,
                "lines": [{"item_id": top["item_id"], "qty": "1", "unit_price": "100", "tax_code_id": vat}]}
        moves = self.db.fetch_value("SELECT count(*) FROM inv.stock_movements WHERE item_id = %s", [top["item_id"]])
        self.measure("حفظ", "فاتورة بيع بتاريخ قديم (2022) لأكتر صنف حركة",
                     lambda: sim.svc["sale"].save_draft(None, data, post=True), records=moves,
                     note=f"الصنف عليه {moves} حركة بعد التاريخ ده بيتعاد حسابها")

    def write(self, extra: dict) -> None:
        RESULTS.mkdir(exist_ok=True)
        path = RESULTS / f"bench_stage{self.stage}.json"
        mine = {(r["kind"], r["name"]) for r in self.rows}
        old = json.loads(path.read_text(encoding="utf-8")).get("rows", []) if path.exists() else []
        rows = [r for r in old if (r["kind"], r["name"]) not in mine] + self.rows   # تشغيل جزئي بيدمج
        out = {"stage": self.stage, "at": dt.datetime.now().isoformat(timespec="seconds"), **extra,
               "rows": rows}
        (RESULTS / f"bench_stage{self.stage}.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", type=int, required=True)
    ap.add_argument("--only", default="screens,searches,reports,saves")
    a = ap.parse_args()
    common.banner()
    b = Bench(a.stage)
    print("متصل بـ:", b.db.fetch_value("SELECT current_database()"), flush=True)
    common.login_admin(b.db)
    b.db.execute("ANALYZE")
    counts = b.counts()
    print("الأعداد:", counts, flush=True)
    parts = a.only.split(",")
    for part in ("searches", "reports", "screens", "saves"):
        if part in parts:
            print(f"== {part}", flush=True)
            try:
                getattr(b, part)()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            b.write({"counts": counts})
    b.write({"counts": counts, "counts_after": b.counts()})
    print("خلص القياس.", flush=True)


if __name__ == "__main__":
    main()
