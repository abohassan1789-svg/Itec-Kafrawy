"""Exercise the invoice print button twice, with a real test document and a large in-memory fixture."""
import common

from pathlib import Path
import re
from time import perf_counter as clock
from unittest.mock import patch

import pymupdf
from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QApplication

from app.repositories.sales_invoice_repository import SalesInvoiceRepository
from app.security.session import SESSION
from app.services.sales_invoice_print_service import SalesInvoicePrintService, TOTALS
from app.services.sales_invoice_service import SalesInvoiceService
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview
from app.ui.common.theme import apply_app_theme
from app.ui.screens.sales_invoices_screen import SalesInvoicesScreen


def measure(screen, copies):
    timings, errors, beats = {}, [], []
    accept = StatementPreview.accept_pdf
    invoice = SalesInvoicePrintService.invoice
    original = SalesInvoiceRepository.print_data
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
            for key in TOTALS:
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
            path = Path(f"tmp/sales-perf-{copies}.pdf")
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
          patch.object(SalesInvoicePrintService, "invoice", fetch),
          patch.object(SalesInvoiceRepository, "print_data", snapshot),
          patch.object(messages, "show_error", lambda p, t, e: errors.append(e))):
        start = clock()
        timer.start()
        screen.print_button.click()
    assert not errors and timings.pop("verified"), errors
    print({k:round(v,3) for k,v in timings.items()}, flush=True)


def main():
    app = QApplication([])
    apply_app_theme(app)
    Path("tmp").mkdir(exist_ok=True)
    db = common.open_db()
    SESSION.start({"id": 1, "is_admin": True, "full_name": "مستخدم تجريبي"}, set())
    row = db.fetch_one("""SELECT l.invoice_id, count(*) AS n FROM sales.sales_invoice_lines l
                         JOIN sales.sales_invoices i ON i.id=l.invoice_id
                         WHERE i.status='posted' AND i.currency_mode='single'
                         GROUP BY l.invoice_id ORDER BY n DESC, l.invoice_id LIMIT 1""")
    screen = SalesInvoicesScreen(SalesInvoiceService(db))
    assert screen.load(row["invoice_id"])
    screen.resize(1440, 900)
    screen.show()
    app.processEvents()
    assert screen.print_button.isVisible() and screen.print_button.isEnabled()
    for copies in (1, 500):
        print("lines", row["n"]*copies, flush=True)
        for _ in range(2):
            measure(screen, copies)
    screen.close()
    db.close()


if __name__ == "__main__":
    main()
