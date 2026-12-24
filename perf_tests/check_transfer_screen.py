"""شاشة التحويلات بلوحة أسعار التكلفة (المرحلة 8) قصاد الشاشة قبلها (``6e5689a``) — بالتبادل على نفس البيانات.

    py -3.11 perf_tests/check_transfer_screen.py [عدد الأسعار لكل صنف = 100] [ref = 6e5689a]

زي ``check_return_screen.py``: السكريبتات والطبقات الوهمية ومسودة الـ 50 سطر جوه transaction بترجع، والقديمة بخدمتها القديمة.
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
    from app.services.stock_transfer_service import StockTransferService
    from app.ui.common import messages
    from app.ui.common.theme import apply_app_theme
    from app.ui.screens.stock_transfers_screen import StockTransfersScreen

    costs = int(next((a for a in sys.argv[1:] if a.isdigit() and len(a) < 5), 100))
    ref = next((a for a in sys.argv[1:] if not a.isdigit() or len(a) >= 5), "6e5689a")
    app = QApplication.instance() or QApplication([])
    apply_app_theme(app)
    common.banner()
    messages.info = messages.warn = lambda *_args: None              # رسالة الشاشة بتستنى حد يقفلها
    db = common.open_db()
    common.login_admin(db)
    kinds = {"قبل": (base.original("app/ui/screens/stock_transfers_screen.py", "StockTransfersScreen", ref),
                     base.original("app/services/stock_transfer_service.py", "StockTransferService", ref)),
             "بعد": (StockTransfersScreen, StockTransferService)}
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
        other = tx.fetch_value("SELECT id FROM inv.warehouses WHERE is_active AND NOT is_virtual AND id <> %s ORDER BY id "
                               "LIMIT 1", [wh])
        counts = tx.fetch_all(
            "SELECT m.item_id, count(*) AS n FROM inv.stock_movements m JOIN inv.items i ON i.id = m.item_id AND i.is_active "
            "WHERE m.warehouse_id = %s AND m.stock_kind = 'invoice' GROUP BY 1 ORDER BY 2 DESC, 1", [wh])
        top = counts[0]["item_id"]
        many = [r["item_id"] for r in counts[len(counts) // 2:][:50]]
        best: dict[int, Decimal] = {}
        service = StockTransferService(db)
        engine.prepare(tx, service.ledger, sorted({top, *many}), costs, wh, best)
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        draft = service.save_draft(None, {
            "transfer_date": day, "from_warehouse_id": wh, "to_warehouse_id": other,
            "lines": [{"item_id": i, "qty": "1", "layer_cost": best[i]} for i in many]})

        def run(side: str) -> None:
            screen_type, service_type = kinds[side]
            new, made = side == "بعد", {}

            def open_screen():
                screen = made["s"] = screen_type(service_type(db))
                screen.resize(1366, 768)
                screen.show()

            timed("فتح الشاشة", side, open_screen)
            screen = made["s"]

            def load():
                screen.load(draft)
                if not new:                                # القديمة بتراجع بعد ربع ثانية
                    screen._refresh_review()

            timed("فتح تحويل 50 سطر", side, load)
            assert screen.lines_table.rowCount() == 50
            timed("«تعديل»", side, screen.edit_record)
            timed("المراجعة والجدول · 50 سطر", side, screen._refresh_review)
            timed("عكس المخزنين · 50 سطر", side, lambda: (screen._swap(), screen._refresh_review()))
            screen.cancel()
            timed("«تحويل جديد»", side, screen.new_record)
            if new:
                timed(f"اختيار صنف عليه {costs} سعر", side, lambda: screen.item_edit.set_value(top))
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
