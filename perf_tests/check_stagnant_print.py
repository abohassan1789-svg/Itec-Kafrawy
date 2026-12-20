"""اختبار طباعة الأصناف الراكدة من زر الشاشة على قاعدة المليون فقط."""
import common

from datetime import date
from pathlib import Path
from time import perf_counter

import pymupdf
from PySide6.QtWidgets import QApplication

from app.printing.arial import LEFT, WIDTH
from app.printing.stagnant_items import _StagnantUnit
from app.services.company_service import CompanyService
from app.services.stagnant_items_service import StagnantItemsService
from app.services.stock_ledger_service import fmt_qty
from app.ui.screens.stagnant_items_screen import StagnantItemsScreen
from check_top_issued_print import measure

OUT = Path("tmp/stagnant")


def verify(screen, name):
    groups = screen.result["groups"]
    rows = screen.result["rows"]
    weights = _StagnantUnit.WEIGHTS
    columns = [k for k, _ in screen.shown_columns()]
    step = WIDTH / sum(weights[k] for k in columns)
    centers = {}
    x = LEFT
    for key in reversed(columns):
        centers[key] = x + step * weights[key] / 2
        x += step * weights[key]
    expected = {
        "rank": [f"{r['rank']:,}" for r in rows],
        "days": [f"{r['days']:,}" for r in rows],
        "quantity": [fmt_qty(r["quantity"]) for g in groups for r in [*g["rows"], g["shown"]]],
        "value": [f"{r['value']:,.2f}" for g in groups for r in [*g["rows"], g["shown"]]],
        "share": [f"{r['share']:.1%}" for g in groups for r in [*g["rows"], g["shown"]]],
    }
    actual = {k: [] for k in expected}
    codes = []
    with pymupdf.open(OUT / (name + ".pdf")) as doc:
        for page in doc:
            assert page.get_images() and 841 < page.rect.width < 843
            for span in page.get_texttrace():
                label = "".join(chr(c[0]) for c in span["chars"])
                left, y, right, _ = span["bbox"]
                if label.startswith("ITM-"):
                    codes.append(label)
                if y < 115 or not label or not label[0].isdigit():
                    continue
                for key in actual:
                    if abs((left+right)/2 - centers[key]) < 1:
                        actual[key].append(label)
    assert codes == [r["code"] for r in rows]
    for key, labels in expected.items():
        assert labels == actual[key], (key, len(labels), len(actual[key]), labels[:3], actual[key][:3])
    print(name, len(rows), "items verified including totals", flush=True)


def main():
    app = QApplication([])
    db = common.open_db()
    common.login_admin(db)
    CompanyService(db).seed_logo()
    OUT.mkdir(exist_ok=True, parents=True)
    start = perf_counter()
    screen = StagnantItemsScreen(StagnantItemsService(db), today=date(2026, 12, 31))
    screen.show()
    app.processEvents()
    print(common.TEST_DB, "open", round(perf_counter()-start, 3), flush=True)
    for name, days, index in (("top10", 90, 1), ("all90", 90, 2), ("all30", 30, 2)):
        screen.days_edit.setValue(days)
        screen.limit_combo.setCurrentIndex(index)
        print(screen.filters(), "matching:", screen.result["count"], flush=True)
        first = measure(screen, 1, name, OUT)
        again = measure(screen, 2, name, OUT)
        assert first == again
        verify(screen, name)
    screen.close()
    db.close()


if __name__ == "__main__":
    main()
