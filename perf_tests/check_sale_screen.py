"""شاشة «فاتورة البيع» بلوحة أسعار التكلفة (المرحلة 7) قصاد الشاشة قبلها (``5f43e82``) — بالتبادل على نفس البيانات.

    py -3.11 perf_tests/check_sale_screen.py [عدد الأسعار لكل صنف = 100] [ref = 5f43e82]

السكريبتات والطبقات الوهمية (``fake_layers``) جوه transaction بترجع، فمابيسيبش أثر في erp_perf_test. القديمة بخدمتها
القديمة (الشاشة والخدمة اتغيّروا مع بعض). «أول فتح» بعد ما البرنامج نفسه يكون اتحمّل.
"""

from __future__ import annotations

import statistics
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

import psycopg  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import check_chosen_cost as engine  # noqa: E402
import check_stock_docs as base  # noqa: E402
import fake_layers  # noqa: E402

ROUNDS = 6


def main() -> None:
    from app.database.db import Tx
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.ui.common.theme import apply_app_theme
    from app.ui.screens.sales_invoices_screen import SalesInvoicesScreen

    costs = int(next((a for a in sys.argv[1:] if a.isdigit()), 100))
    ref = next((a for a in sys.argv[1:] if not a.isdigit()), "5f43e82")
    app = QApplication.instance() or QApplication([])
    apply_app_theme(app)
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    kinds = {"قبل": (base.original("app/ui/screens/sales_invoices_screen.py", "SalesInvoicesScreen", ref),
                     base.original("app/services/sales_invoice_service.py", "SalesInvoiceService", ref)),
             "بعد": (SalesInvoicesScreen, SalesInvoiceService)}
    times: dict[str, dict[str, list[tuple[float, int]]]] = {}

    def timed(label: str, side: str, action) -> None:
        engine._count[0], start = 0, time.perf_counter()
        action()
        app.processEvents()
        times.setdefault(label, {}).setdefault(side, []).append(((time.perf_counter() - start) * 1000, engine._count[0]))

    db.execute("VACUUM inv.stock_movements")
    with db.transaction() as cur:
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 120000")
        fake_layers.apply_scripts(tx, 75, 78)
        wh = tx.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
        counts = tx.fetch_all(
            "SELECT m.item_id, count(*) AS n FROM inv.stock_movements m JOIN inv.items i ON i.id = m.item_id AND i.is_active "
            "WHERE m.warehouse_id = %s AND m.stock_kind = 'invoice' GROUP BY 1 ORDER BY 2 DESC, 1", [wh])
        top = counts[0]["item_id"]
        many = [r["item_id"] for r in counts[len(counts) // 2:][:50]]
        best: dict[int, Decimal] = {}
        engine.prepare(tx, SalesInvoiceService(db).ledger, sorted({top, *many}), costs, wh, best)
        customer = tx.fetch_value("SELECT id FROM party.customers WHERE NOT is_system AND is_active ORDER BY id LIMIT 1")

        def run(side: str) -> None:
            screen_type, service_type = kinds[side]
            made = {}

            def open_screen():
                screen = made["s"] = screen_type(service_type(db))
                screen.resize(1366, 768)
                screen.show()

            timed("فتح الشاشة", side, open_screen)
            screen = made["s"]

            def pick(item_id):
                screen.item_edit.set_value(None)
                screen.item_edit.set_value(item_id)

            def refresh():
                screen._refresh_review()

            screen.new_record()
            screen.customer_edit.set_value(customer)
            timed(f"اختيار صنف عليه {costs} سعر", side, lambda: pick(top))
            if side == "بعد":
                assert len(screen.cost_panel.rows()) > 1, "اللوحة فاضية"
                timed(f"تحميل لوحة الأسعار ({len(screen.cost_panel.rows())} سعر)", side, screen._load_costs)
                timed("كتابة أول أرقام السعر", side, lambda: screen.cost_panel._on_typed("6"))
                screen.cost_panel._reset()
            screen.clear_entry()
            timed("اختيار 50 صنف مرة واحدة", side, lambda: screen.add_items(many))
            assert len(screen._lines) == 50
            for ln in screen._lines:
                ln["layer_cost"] = best[ln["item_id"]]
            timed("إعادة الحساب والجدول · 50 سطر", side, refresh)
            timed("الضغط على سطر", side, lambda: screen._on_row(3, 1))
            screen._timer.stop()
            screen.mode = "view"
            screen.close()
            screen.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

        for n in range(ROUNDS):
            for side in (("قبل", "بعد") if n % 2 == 0 else ("بعد", "قبل")):
                run(side)
        raise psycopg.Rollback
    for label, sides in times.items():
        print(label + ": " + " ← ".join(
            f"{side} {rows[0][0]:.0f} ثم {statistics.median(r[0] for r in rows[1:]):.0f} مللي ({rows[-1][1]} استعلام)"
            for side, rows in sorted(sides.items(), reverse=True)), flush=True)
    print("اترجع:", db.fetch_value("SELECT to_regclass('inv.stock_layers') IS NULL"))
    db.close()


if __name__ == "__main__":
    main()
