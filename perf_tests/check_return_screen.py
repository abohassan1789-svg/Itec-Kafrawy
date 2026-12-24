"""شاشة «مرتجع المبيعات» بلوحة أسعار التكلفة (المرحلة 8) قصاد الشاشة قبلها (``51806f3``) — بالتبادل على نفس البيانات.

    py -3.11 perf_tests/check_return_screen.py [عدد الأسعار لكل صنف = 100] [ref = 51806f3]

زي ``check_sale_screen.py``: السكريبتات والطبقات الوهمية وفاتورة الـ 50 سطر جوه transaction بترجع، والقديمة بخدمتها القديمة.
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
    from app.services.sales_return_service import SalesReturnService
    from app.ui.common.theme import apply_app_theme
    from app.ui.screens.sales_returns_screen import FREE, SalesReturnsScreen

    costs = int(next((a for a in sys.argv[1:] if a.isdigit()), 100))
    ref = next((a for a in sys.argv[1:] if not a.isdigit()), "51806f3")
    app = QApplication.instance() or QApplication([])
    apply_app_theme(app)
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    kinds = {"قبل": (base.original("app/ui/screens/sales_returns_screen.py", "SalesReturnsScreen", ref),
                     base.original("app/services/sales_return_service.py", "SalesReturnService", ref)),
             "بعد": (SalesReturnsScreen, SalesReturnService)}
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
        sales = SalesInvoiceService(db)
        engine.prepare(tx, sales.ledger, sorted({top, *many}), costs, wh, best)
        customer = tx.fetch_value("SELECT id FROM party.customers WHERE NOT is_system AND is_active ORDER BY id LIMIT 1")
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        invoice = sales.save_draft(None, {
            "invoice_date": day, "customer_id": customer, "warehouse_id": wh, "currency_code": "EGP", "due_date": day,
            "lines": [{"item_id": i, "qty": "1", "unit_price": "150", "layer_cost": best[i]} for i in many]}, post=True)

        def run(side: str) -> None:
            screen_type, service_type = kinds[side]
            made = {}

            def open_screen():
                screen = made["s"] = screen_type(service_type(db))
                screen.resize(1366, 768)
                screen.show()

            timed("فتح الشاشة", side, open_screen)
            screen = made["s"]
            screen.new_record()
            timed("اختيار العميل وفواتيره", side, lambda: screen.customer_edit.set_value(customer))
            timed("اختيار فاتورة 50 سطر", side, lambda: (screen._set_combo(screen.inv_combo, FREE),
                                                          screen._set_combo(screen.inv_combo, invoice)))
            assert screen.src_combo.count() == 50
            timed("التنقّل لسطر تاني في الفاتورة", side, lambda: screen.src_combo.setCurrentIndex(20))
            timed("إرجاع كل الفاتورة · 50 سطر", side, screen.return_all)
            assert len(screen._lines) == 50
            timed("إعادة الحساب والجدول · 50 سطر", side, screen._refresh_review)
            timed("الضغط على سطر مربوط", side, lambda: screen._on_row(3))
            screen.clear_entry()
            screen._lines = []
            screen._set_combo(screen.inv_combo, FREE)
            timed(f"اختيار صنف حر عليه {costs} سعر", side, lambda: screen.item_edit.set_value(top))
            if side == "بعد":
                assert len(screen.cost_panel.rows()) > 1, "اللوحة فاضية"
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
