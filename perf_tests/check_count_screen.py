"""شاشة الجرد بكارت توزيع الفرق (المرحلة 8) قصاد الشاشة قبلها (``3b10238``) — بالتبادل على نفس البيانات.

    py -3.11 perf_tests/check_count_screen.py [عدد الأسعار لكل صنف = 100] [ref = 3b10238]

زي ``check_transfer_screen.py``: السكريبتات والطبقات الوهمية ومسودة الـ 50 سطر جوه transaction بترجع، والقديمة بخدمتها القديمة.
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

ROUNDS = 2


def main() -> None:
    from app.database.db import Tx
    from app.repositories.stock_count_repository import StockCountRepository
    from app.services.stock_count_service import StockCountService
    from app.ui.common import messages
    from app.ui.common.theme import apply_app_theme
    from app.ui.screens.stock_counts_screen import C_COUNT, StockCountsScreen

    costs = int(next((a for a in sys.argv[1:] if a.isdigit() and len(a) < 5), 100))
    ref = next((a for a in sys.argv[1:] if not a.isdigit() or len(a) >= 5), "3b10238")
    app = QApplication.instance() or QApplication([])
    apply_app_theme(app)
    common.banner()
    messages.info = messages.warn = lambda *_args: None              # رسالة الشاشة بتستنى حد يقفلها
    messages.ask_yes_no = lambda *_args: True
    db = common.open_db()
    common.login_admin(db)
    kinds = {"قبل": (base.original("app/ui/screens/stock_counts_screen.py", "StockCountsScreen", ref),
                     base.original("app/services/stock_count_service.py", "StockCountService", ref)),
             "بعد": (StockCountsScreen, StockCountService)}
    real_book = StockCountRepository.book_layers

    def book_layers(self, *args, **kwargs):
        """الطبقات الوهمية لـ 51 صنف بس: الباقي من غير سعر، والقاعدة الحقيقية بتمنع ده (``stock_movements_layer_chk``)."""
        found = real_book(self, *args, **kwargs)
        return {key: [{**layer, "cost": Decimal(60) if layer["cost"] is None else layer["cost"]} for layer in layers]
                for key, layers in found.items()}

    StockCountRepository.book_layers = book_layers                  # نفس الـ repository للشاشتين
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
        service = StockCountService(db)
        engine.prepare(tx, service.ledger, sorted({top, *many}), costs, wh, best)
        day = tx.fetch_value("SELECT max(movement_date) FROM inv.stock_movements")
        book = {row["item_id"]: row["book_qty"] for row in service.sheet(wh, day) if row["stock_kind"] == "invoice"}
        draft = service.save_draft(None, {
            "count_date": day, "warehouse_id": wh, "count_type": "periodic",
            "lines": [{"item_id": i, "counted_qty": max(Decimal(1), book[i] - 1), "unit_cost": best[i]} for i in many]})
        rows = [0]

        def run(side: str) -> None:
            screen_type, service_type = kinds[side]
            made = {}

            def open_screen():
                screen = made["s"] = screen_type(service_type(db))
                screen.resize(1366, 768)
                screen.show()

            timed("فتح الشاشة", side, open_screen)
            screen = made["s"]
            timed("فتح جرد المخزن كله", side, lambda: screen.load(draft))
            rows[0] = len(screen.rows)
            timed("«تعديل»", side, screen.edit_record)
            timed("المراجعة · 50 سطر", side, screen._refresh_review)
            r = next(n for n, row in enumerate(screen.rows) if row["item_id"] == top and row["stock_kind"] == "invoice")
            qty = str(max(Decimal(1), book[top] - 3))
            timed(f"كتابة «الفعلي» · صنف عليه {costs} سعر", side, lambda: screen.grid.item(r, 5).setText(qty))
            if side == "بعد":
                assert screen.grid.item(r, C_COUNT).text() == qty
                timed("فتح كارت توزيعه", side, lambda: screen.select_row(r))
                assert len(screen.split_panel.tiles) > 1, "الكارت فاضي"
                timed("كتابة نصيب سعر", side, lambda: (screen.split_panel.tiles[0].edit.setText("-1"),
                                                       screen.split_panel.read()))
                timed("النقل لصنف تاني", side, lambda: screen.select_row(0))
            screen._timer.stop()
            screen.mode = "view"
            screen.close()
            screen.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

        for n in range(ROUNDS):
            for side in (("قبل", "بعد") if n % 2 == 0 else ("بعد", "قبل")):
                run(side)
        raise psycopg.Rollback
    print(f"سطور المخزن: {rows[0]:,}")
    for label, sides in times.items():
        print(label + ": " + " ← ".join(
            f"{side} {seen[0][0]:.0f} ثم {statistics.median(r[0] for r in seen[1:]):.0f} مللي ({seen[-1][1]} استعلام)"
            for side, seen in sorted(sides.items(), reverse=True)), flush=True)
    print("اترجع:", db.fetch_value("SELECT to_regclass('inv.stock_layers') IS NULL"))
    db.close()


if __name__ == "__main__":
    main()
