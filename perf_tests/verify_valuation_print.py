"""مراجعة ملف check_valuation_print.py على بيانات المليون بالأعمدة الافتراضية (PyMuPDF)."""
import common

from datetime import date

import pymupdf
from PySide6.QtWidgets import QApplication

from app.services.cost_difference_service import CostDifferenceService
from app.services.stock_ledger_service import fmt_qty
from app.services.stock_valuation_service import StockValuationService


def verify(doc, result):
    offset = 0
    for page in doc:
        assert page.get_images(), page.number
        spans = [(s["bbox"], "".join(chr(c[0]) for c in s["chars"])) for s in page.get_texttrace()]
        codes = [t for _, t in spans if t.startswith("ITM-")]
        assert codes, page.number
        rows = result["rows"][offset:offset + len(codes)]
        assert codes == [row["code"] for row in rows], page.number

        def column(center):
            top = 174 if not page.number else 116
            return [t for (left, y, right, _), t in spans
                    if y > top and abs((left + right) / 2 - center) < 1]

        assert column(279) == [fmt_qty(row["qty"]) for row in rows], page.number
        assert column(192) == [f"{c:,.2f}" if c == round(c, 2) else fmt_qty(c)
                               for c in (row["cost"] for row in rows)], page.number
        expected = [f"{row['value']:,.2f}" for row in rows]
        if page.number == len(doc) - 1:
            expected.append(f"{result['value']:,.2f}")
            assert all(f"{result[k]:,.2f}" in page.get_text() for k in ("value", "accounts", "gap"))
        assert column(85) == expected, page.number
        offset += len(codes)
    assert offset == len(result["rows"])
    print(offset, "rows verified in order", len(doc), "pages")


if __name__ == "__main__":
    app = QApplication([])
    db = common.open_db()
    try:
        common.login_admin(db)
        print(CostDifferenceService(db).summary())
        with pymupdf.open("tmp/valuation-perf/full.pdf") as doc:
            verify(doc, StockValuationService(db).report(date(2026, 12, 31)))
    finally:
        db.close()
