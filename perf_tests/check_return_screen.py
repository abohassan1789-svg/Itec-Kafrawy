"""شاشتي المرتجعات بلوحة أسعار التكلفة (المرحلة 8) قصاد الشاشة قبلها (``567d982``) — بالتبادل على نفس البيانات.

    py -3.11 perf_tests/check_return_screen.py [sales | purchase] [عدد الأسعار لكل صنف = 100] [ref = 567d982]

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
    from app.services import sales_return_service
    from app.services.purchase_invoice_service import PurchaseInvoiceService
    from app.services.purchase_return_service import PurchaseReturnService
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.ui.common.return_screen import FREE
    from app.ui.common.theme import apply_app_theme
    from app.ui.screens.purchase_returns_screen import PurchaseReturnsScreen
    from app.ui.screens.sales_returns_screen import SalesReturnsScreen

    purchase = "purchase" in sys.argv
    args = [a for a in sys.argv[1:] if a not in ("sales", "purchase")]
    costs = int(next((a for a in args if a.isdigit()), 100))
    ref = next((a for a in args if not a.isdigit()), "567d982")
    doc, party, new = ("purchase", "supplier", (PurchaseReturnsScreen, PurchaseReturnService)) if purchase else (
        "sales", "customer", (SalesReturnsScreen, sales_return_service.SalesReturnService))
    app = QApplication.instance() or QApplication([])
    apply_app_theme(app)
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    sales_return_service.SHOW_COST = sales_return_service.SalesReturnService.SHOW_COST       # الشاشة القديمة بتستورده من الملف
    old_repository = base.original(f"app/repositories/{doc}_return_repository.py", f"{doc.title()}ReturnRepository", ref)
    old_service = base.original(f"app/services/{doc}_return_service.py", f"{doc.title()}ReturnService", ref)
    kinds = {"قبل": (base.original(f"app/ui/screens/{doc}_returns_screen.py", f"{doc.title()}ReturnsScreen", ref),
                     lambda db: old_service(db, repository=old_repository(db))), "بعد": new}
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
        party_id = tx.fetch_value(f"SELECT id FROM party.{party}s WHERE is_active AND "
                                  f"{'seq > 0' if purchase else 'NOT is_system'} ORDER BY id LIMIT 1")
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        invoice = (PurchaseInvoiceService(db) if purchase else sales).save_draft(None, {
            "invoice_date": day, f"{party}_id": party_id, "warehouse_id": wh, "currency_code": "EGP", "due_date": day,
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
            timed("اختيار الطرف وفواتيره", side, lambda: getattr(screen, f"{party}_edit").set_value(party_id))
            pick = (screen.inv_edit.set_value if hasattr(screen, "inv_edit")       # القديمة قايمة منسدلة
                    else lambda value: screen._set_combo(screen.inv_combo, value))
            timed("اختيار فاتورة 50 سطر", side, lambda: (pick(FREE), pick(invoice)))
            assert screen.src_combo.count() == 50
            timed("التنقّل لسطر تاني في الفاتورة", side, lambda: screen.src_combo.setCurrentIndex(20))
            timed("إرجاع كل الفاتورة · 50 سطر", side, screen.return_all)
            assert len(screen._lines) == 50
            timed("إعادة الحساب والجدول · 50 سطر", side, screen._refresh_review)
            timed("الضغط على سطر مربوط", side, lambda: screen._on_row(3))
            screen.clear_entry()
            screen._lines = []
            pick(FREE)
            timed(f"اختيار صنف حر عليه {costs} سعر", side, lambda: screen.item_edit.set_value(top))
            if hasattr(screen, "cost_panel"):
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
