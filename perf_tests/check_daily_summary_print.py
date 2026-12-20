"""Read-only check of the real dashboard button, worker, preview and saved PDF."""
import common

from datetime import date
from pathlib import Path
import sys
from time import perf_counter as clock
from unittest.mock import patch

import pymupdf
from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QApplication

from app.security.session import SESSION
from app.services.daily_summary_service import DailySummaryPrintService, DailySummaryService
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens.daily_summary_screen import DailySummaryScreen


def check_cancel(screen):
    """First page followed by cancellation on the largest date, without printing on paper."""
    accept = StatementPreview.accept_pdf
    seen = []

    def display(dlg, data, complete):
        accept(dlg, data, complete)
        QTimer.singleShot(0, dlg.reject)
        assert not complete and not dlg.document.render(0, QSize(1122, 794)).isNull()
        seen.append(dlg)
        print("first", round(clock()-start, 3), "seconds", flush=True)

    with patch.object(StatementPreview, "accept_pdf", display):
        start = clock()
        screen.print_button.click()
    assert seen[0].cancelled.is_set() and seen[0].pool.waitForDone(60000)
    assert not seen[0].sent


def measure(screen, run):
    times, errors, beats = {}, [], []
    accept = StatementPreview.accept_pdf
    load = DailySummaryPrintService.report
    timer = QTimer(interval=50)
    timer.timeout.connect(lambda: beats.append(clock()))

    def fetch(*args, **kwargs):
        t = clock()
        result = load(*args, **kwargs)
        times["summary"] = clock()-t
        return result

    def display(dlg, data, complete):
        accept(dlg, data, complete)
        if "first" not in times:
            assert not dlg.document.render(0, QSize(1122, 794)).isNull()
            times["first"] = clock()-start
            print("first", times, flush=True)
        if complete:
            QTimer.singleShot(0, dlg.accept)
            timer.stop()
            times.update(ready=clock()-start, pages=dlg.pages, batches=len(dlg.parts),
                         longest_tick=max((b-a for a,b in zip(beats, beats[1:])), default=0))
            r = screen.result
            bills = sum(c["bills"] for c in r["counts"].values())
            assert dlg.output_allowed() and dlg.done_rows == dlg.total_rows == len(r["accounts"])+bills+len(r["cheques"])
            path = Path("tmp/daily-perf.pdf")
            t = clock()
            dlg.store.combine(str(path))
            times["save"] = clock()-t
            with pymupdf.open(path) as pdf, pymupdf.open(dlg.store.parts[0][0]) as first:
                assert len(pdf)==dlg.pages and pdf[0].get_pixmap().samples == first[0].get_pixmap().samples
                assert all(f"{x:,.2f}" in pdf[0].get_text() for x in r["totals"].values())
                assert all(p.get_images() and 841 < p.rect.width < 843 for p in pdf)
            times["verified"] = True

    with (patch.object(StatementPreview, "accept_pdf", display),
          patch.object(DailySummaryPrintService, "report", fetch),
          patch.object(messages, "show_error", lambda p, t, e: errors.append(e))):
        start = clock()
        timer.start()
        screen.print_button.click()
    assert not errors and times.pop("verified"), errors
    print(run, {k:round(v,3) for k,v in times.items()}, flush=True)


def main():
    app = QApplication([])
    Path("tmp").mkdir(exist_ok=True)
    db = common.open_db()
    SESSION.start({"id": 1, "is_admin": True}, set())
    day = date.fromisoformat(sys.argv[1]) if len(sys.argv)>1 else date.today()
    service = DailySummaryService(db)
    summary = service.summary
    with patch.object(service, "summary", lambda: summary(day)):
        screen = DailySummaryScreen(service)
    screen.show()
    app.processEvents()
    print(day, screen.result["counts"], len(screen.result["accounts"]), len(screen.result["cheques"]), flush=True)
    if "--cancel" in sys.argv:
        for _ in range(2):
            check_cancel(screen)
        svc = DailySummaryPrintService(db)
        with svc.print_snapshot():
            result = svc.report(day)
            count = sum(1 for _ in result["bills"])
            assert count == sum(c["bills"] for c in screen.result["counts"].values())
            assert result["totals"] == screen.result["totals"]
            print("verified all invoices", count, flush=True)
    else:
        for run in (1, 2):
            measure(screen, run)
    screen.close()
    db.close()


if __name__ == "__main__":
    main()
