from pathlib import Path
import re
from time import perf_counter as clock
from unittest.mock import patch

import pymupdf
from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QApplication

from app.services.invoice_print_service import TOTALS
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview


def measure(screen, copies, repository, prefix, totals=TOTALS):
    service = screen.PRINT_SERVICE
    timings, errors, beats = {}, [], []
    accept = StatementPreview.accept_pdf
    invoice = service.invoice
    original = repository.print_data
    timer = QTimer(interval=50)
    timer.timeout.connect(lambda: beats.append(clock()))

    def snapshot(repo, *args):
        record = original(repo, *args)
        timings["read"] = clock()-start
        if copies > 1:
            # Only the rows returned by the test repository are expanded. No database writes.
            record["lines"] = [dict(row, line_no=i+1, item_code=f"BENCH{i:05}",
                                    item_name=row["item_name"]+" • مواصفات التركيب والتوصيل")
                               for i, row in enumerate(record["lines"]*copies)]
            for key in totals:
                record[key] *= copies
        return record

    def fetch(*args, **kwargs):
        result = invoice(*args, **kwargs)
        timings["ready_data"] = clock()-start
        return result

    def display(dlg, data, complete):
        accept(dlg, data, complete)
        if "first" not in timings:
            assert not dlg.document.render(0, QSize(1122, 794)).isNull()
            timings["first"] = clock()-start
        if complete:
            QTimer.singleShot(0, dlg.accept)
            timer.stop()
            timings.update(ready=clock()-start, pages=dlg.pages, batches=len(dlg.parts),
                           longest_tick=max((b-a for a,b in zip(beats, beats[1:])), default=0))
            count = len(screen.current_record["lines"])*copies
            assert dlg.output_allowed() and dlg.done_rows == dlg.total_rows == count
            path = Path(f"tmp/{prefix}-perf-{copies}.pdf")
            t = clock()
            dlg.store.combine(str(path))
            timings["save"] = clock()-t
            with pymupdf.open(path) as pdf, pymupdf.open(dlg.store.parts[0][0]) as first:
                assert len(pdf)==dlg.pages and pdf[0].get_pixmap().samples == first[0].get_pixmap().samples
                assert all(p.get_images() and 841 < p.rect.width < 843 for p in pdf)
                assert f"{screen.current_record['total_amount']*copies:,.2f}" in pdf[-1].get_text()
                if copies>1:
                    # A long alphanumeric code is intentionally wrapped across lines.
                    codes = [code for page in pdf for code in
                             re.findall(r"BENCH\d{5}", "".join(page.get_text().split()))]
                    assert codes==[f"BENCH{i:05}" for i in range(count)]
            timings["verified"] = True

    with (patch.object(StatementPreview, "accept_pdf", display),
          patch.object(service, "invoice", fetch),
          patch.object(repository, "print_data", snapshot),
          patch.object(messages, "show_error", lambda p, t, e: errors.append(e))):
        start = clock()
        timer.start()
        screen.print_button.click()
    assert not errors and timings.pop("verified"), errors
    print({k:round(v,3) for k,v in timings.items()}, flush=True)
