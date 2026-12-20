"""قياس المعاينة عبر زر الشاشة على erp_perf_test، ثم مراجعة الدفعات كلها."""
import common

from datetime import date
from pathlib import Path
from time import perf_counter as clock
from unittest.mock import patch

import pymupdf
from PySide6.QtCore import QDate, QSize, QTimer
from PySide6.QtWidgets import QApplication

from app.services.company_service import CompanyService
from app.services.stock_ledger_service import fmt_qty
from app.services.top_issued_items_service import TopIssuedItemsService
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens.top_issued_items_screen import TopIssuedItemsScreen

OUT = Path("tmp/top-issued")


def measure(screen, run, name, out=OUT):
    start, times, files, errors = clock(), {}, [], []
    accept = StatementPreview.accept_pdf
    service = type(screen.service)
    report = service.report

    def load(service, **filters):
        t = clock()
        result = report(service, **filters)
        times["fetch"] = clock() - t
        return result

    def display(dlg, data, complete):
        accept(dlg, data, complete)
        if not files:
            assert not dlg.document.render(0, QSize(1122, 794)).isNull()
            times["first"] = clock() - start
            files.append(data)
        if complete:
            assert dlg.output_allowed() and dlg.done_rows == len(screen.result["rows"])
            times["complete"] = clock() - start
            times["pages"] = dlg.pages
            times["batches"] = len(dlg.parts)
            files.append(tuple(path.read_bytes() for path, _ in dlg.store.parts))
            if run == 1:
                dlg.store.combine(str(out / (name + ".pdf")))
            QTimer.singleShot(0, dlg.accept)

    with (patch.object(service, "report", load),
          patch.object(StatementPreview, "accept_pdf", display),
          patch.object(messages, "show_error", lambda p, title, exc: errors.append(exc))):
        screen.print_button.click()
    assert not errors and len(files) == 2, errors
    assert files[0] == files[1][0]
    print(name, run, {key: round(v, 3) for key, v in times.items()}, flush=True)
    return files[1]


def verify(screen, name):
    rows = screen.result["rows"]
    codes, amounts = [], []
    with pymupdf.open(OUT / (name + ".pdf")) as doc:
        for page in doc:
            assert page.get_images() and page.rect.width > page.rect.height
            spans = [(s["bbox"], "".join(chr(c[0]) for c in s["chars"])) for s in page.get_texttrace()]
            codes.extend(t for _, t in spans if t.startswith("ITM-"))
            amounts.extend(t for (x, y, right, _), t in spans if abs((x+right)/2 - 184) < 1 and y > 115
                           and t and t[0].isdigit())
    assert codes == [r["code"] for r in rows], (len(codes), len(rows))
    expected = [fmt_qty(row["quantity"]) for g in screen.result["groups"] for row in [*g["rows"], g["shown"]]]
    assert amounts == expected, (amounts[:5], expected[:5],len(amounts),len(expected))
    print("Verified",len(codes),"items in order including unit totals",flush=True)


def main():
    app = QApplication([])
    db = common.open_db()
    common.login_admin(db)
    CompanyService(db).seed_logo()
    OUT.mkdir(exist_ok=True, parents=True)
    start = clock()
    screen = TopIssuedItemsScreen(TopIssuedItemsService(db), today=date(2026, 12, 31))
    screen.show()
    app.processEvents()
    print(common.TEST_DB, "open", round(clock()-start,3), flush=True)
    screen.from_edit.setDate(QDate(2022, 1, 1))
    for name, index in (("top10",1), ("all",2)):
        screen.limit_combo.setCurrentIndex(index)
        print(screen.filters(), len(screen.result["rows"]), screen.result["count"],flush=True)
        first = measure(screen, 1, name)
        second = measure(screen, 2, name)
        assert first == second
        verify(screen, name)
    screen.close()
    db.close()


if __name__ == "__main__":
    main()
