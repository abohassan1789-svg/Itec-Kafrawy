"""قياس زر الطباعة ثلاث مرات على قاعدة الاختبار فقط. شغّل من جذر المشروع."""
import common

from datetime import date
from pathlib import Path
from time import perf_counter as clock, thread_time
from unittest.mock import patch

from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QApplication
from reportlab.lib import rl_accel

from app.printing.reports import _ReportCanvas
from app.services.company_service import CompanyService
from app.services.stock_valuation_service import StockValuationService
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens.stock_valuation_screen import StockValuationScreen

OUT = Path("tmp/valuation-perf")


def measure(screen, run):
    times, images, files, errors, ticks = {}, [], [], [], []
    original = StatementPreview.set_pdf
    report = StockValuationService.report

    original_save = _ReportCanvas.save
    original_render = screen.render_pdf

    def save(canvas):
        start = clock()
        original_save(canvas)
        times["save"] = clock() - start

    def render(*args, **kwargs):
        start, cpu = clock(), thread_time()
        data = original_render(*args, **kwargs)
        times["render_cpu"] = thread_time() - cpu
        times["render"] = clock() - start
        return data

    def load(service, **filters):
        start = clock()
        result = report(service, **filters)
        times["fetch"] = clock() - start
        times["loaded"] = clock() - t
        return result

    def display(dlg, data, *, complete):
        key = "full" if complete else "first"
        start = clock()
        original(dlg, data, complete=complete)
        times[key + "_load"] = clock() - start
        if not complete:
            assert not dlg.output_allowed()
        images.append(dlg.document.render(0, QSize(1122, 794)))
        assert not images[-1].isNull()
        times[key] = clock() - t
        files.append(data)
        if complete:
            assert dlg.output_allowed()
            times["pages"] = dlg.document.pageCount()
            QTimer.singleShot(0, dlg.accept)

    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(clock()))
    with (
        patch.object(screen, "render_pdf", render),
        patch.object(_ReportCanvas, "save", save),
        patch.object(StatementPreview, "set_pdf", display),
        patch.object(StockValuationService, "report", load),
        patch.object(messages, "show_error", lambda p, title, e: errors.append(str(e))),
    ):
        t = clock()
        ticks.append(t)
        timer.start(40)
        screen.print_button.click()
        timer.stop()
        ticks.append(clock())
    assert not errors and "full" in times, errors
    times["max_tick"] = max(b - a for a, b in zip(ticks, ticks[1:]))
    assert len(images) == 2 and images[0] == images[-1]
    print(run, {k: round(v, 3) for k, v in times.items()}, flush=True)
    if run == 1:
        (OUT / "first.pdf").write_bytes(files[0])
        (OUT / "full.pdf").write_bytes(files[-1])
    return files[-1]


def main():
    print("fp_str", rl_accel.fp_str.__module__, flush=True)
    app = QApplication([])
    db = common.open_db()
    common.login_admin(db)
    CompanyService(db).seed_logo()
    OUT.mkdir(parents=True, exist_ok=True)
    start = clock()
    screen = StockValuationScreen(StockValuationService(db), today=date(2026, 12, 31))
    screen.show()
    app.processEvents()
    r = screen.result
    print(common.TEST_DB, "open", round(clock()-start, 3), "rows", len(r["rows"]),
          {k: str(r[k]) for k in ("count", "invoice", "statement", "value", "accounts", "gap")}, flush=True)
    assert len(r["rows"]) > 10000
    first = measure(screen, 1)
    for run in (2, 3):
        again = measure(screen, run)
        assert again == first
    print("Same PDF on all runs", flush=True)
    screen.close()
    db.close()


if __name__ == "__main__":
    main()
