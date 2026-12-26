"""ورقة العدّ بسطر لكل سعر تكلفة قصاد القديمة (سطر للصنف) — تصدير جرد المخزن كله واستيراده، بالتبادل على نفس البيانات.

    py -3.11 perf_tests/check_count_sheet.py [عدد الأسعار لكل صنف = 2] [ref = d012e60]

استعلام الأرصدة حقيقي، ورصيد كل صنف بيتقسم على الأسعار الوهمية في الذاكرة · السكريبتات الناقصة جوه transaction بترجع.
"""

from __future__ import annotations

import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

import psycopg  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import check_chosen_cost as engine  # noqa: E402
import check_stock_docs as base  # noqa: E402
import fake_layers  # noqa: E402

ROUNDS = 2


def fill(path: str) -> int:
    """«الفعلي» في كل السطور = الدفتري (وأول سطر من كل عشرة ناقص واحد) ← عدد السطور."""
    wb = load_workbook(path)
    ws = wb.worksheets[0]
    last = ws.max_column
    for r in range(2, ws.max_row + 1):
        ws.cell(r, last).value = max(0, ws.cell(r, last - 1).value - (r % 10 == 0))
    wb.save(path)
    return ws.max_row - 1


def main() -> None:
    from app.database.db import Tx
    from app.repositories.stock_count_repository import StockCountRepository
    from app.services.stock_count_service import StockCountService
    from app.ui.common import messages
    from app.ui.screens.stock_counts_screen import StockCountsScreen

    costs = int(next((a for a in sys.argv[1:] if a.isdigit() and len(a) < 5), 2))
    ref = next((a for a in sys.argv[1:] if not a.isdigit() or len(a) >= 5), "d012e60")
    app = QApplication.instance() or QApplication([])
    common.banner()
    said: list[str] = []
    messages.info = messages.warn = lambda _p, _t, text: said.append(text)
    messages.show_error = lambda _p, _t, exc: said.append(f"❌ {exc}")
    db = common.open_db()
    common.login_admin(db)
    real_book = StockCountRepository.book_layers

    def book_layers(self, *args, **kwargs):
        out = {}
        for key, layers in real_book(self, *args, **kwargs).items():
            total = sum((layer["qty"] for layer in layers), Decimal(0))
            if total <= 0:
                continue
            part = (total / costs).quantize(Decimal(1))
            parts = [part] * (costs - 1) + [total - part * (costs - 1)]
            out[key] = [{"cost": Decimal(50 + n), "qty": q} for n, q in enumerate(parts) if q > 0]
        return out

    StockCountRepository.book_layers = book_layers
    kinds = {"قبل": (base.original("app/ui/screens/stock_counts_screen.py", "StockCountsScreen", ref),
                     base.original("app/services/stock_count_service.py", "StockCountService", ref)),
             "بعد": (StockCountsScreen, StockCountService)}
    times: dict[str, dict[str, list[tuple[float, int]]]] = {}
    lines: dict[str, int] = {}

    def timed(label: str, side: str, action) -> None:
        engine._count[0], start = 0, time.perf_counter()
        action()
        app.processEvents()
        times.setdefault(label, {}).setdefault(side, []).append(((time.perf_counter() - start) * 1000, engine._count[0]))

    with db.transaction() as cur:                                     # السكريبتات الناقصة على قاعدة الاختبار بترجع
        tx = Tx(cur)
        tx.execute("SET LOCAL statement_timeout = 120000")
        fake_layers.apply_script(tx)
        with tempfile.TemporaryDirectory() as folder:
            for n in range(ROUNDS):
                for side in (("قبل", "بعد") if n % 2 == 0 else ("بعد", "قبل")):
                    screen_type, service_type = kinds[side]
                    screen = screen_type(service_type(db))
                    screen.new_record()
                    path = str(Path(folder) / f"{side}.xlsx")
                    timed("تصدير ورقة العدّ", side, lambda: screen.export_excel(path))
                    assert Path(path).exists(), (len(screen.rows), said[-3:])
                    lines[side] = fill(path)
                    timed("استيراد الفعلي", side, lambda: screen.import_excel(path))
                    counted = sum(bool(screen.grid.item(r, 5).text()) for r in range(len(screen.rows)))
                    assert counted == len(screen.rows), (side, counted, said[-1])
                    need = sum(state["need"] for state in screen._states)
                    assert side == "قبل" or not need, need
                    lines[f"{side}: أصناف تحتاج توزيعًا بالإيد"] = need
                    screen._timer.stop()
                    screen.mode = "view"
                    screen.close()
                    screen.deleteLater()
        raise psycopg.Rollback
    print(f"أصناف المخزن: {counted:,} · {lines}")
    for label, sides in times.items():
        print(label + ": " + " ← ".join(
            f"{side} {seen[0][0]:.0f} ثم {min(t for t, _q in seen[1:]):.0f} مللي ({seen[-1][1]} استعلام)"
            for side, seen in sorted(sides.items(), reverse=True)), flush=True)
    db.close()


if __name__ == "__main__":
    main()
