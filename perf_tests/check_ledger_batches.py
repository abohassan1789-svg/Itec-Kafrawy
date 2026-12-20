"""Five-year ledger preview and delivery to a PDF device only. Pass --full for all pages."""
import common

import sys
import ctypes
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from PySide6.QtCore import QBuffer, QDate, QIODevice, QTimer, QSize, Qt
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication
from app.ui.common import messages
from app.ui.common.statement_preview import _pool
from app.ui.screens.general_ledger_screen import GeneralLedgerScreen
from app.services.general_ledger_service import GeneralLedgerService


class Counters(ctypes.Structure):
    # PROCESS_MEMORY_COUNTERS · WorkingSetSize, Windows desktop
    _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong),
                ("peak", ctypes.c_size_t), ("rss", ctypes.c_size_t), ("other", ctypes.c_size_t * 6)]


def memory_mb():
    counters = Counters()
    handle = ctypes.c_void_p(-1)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), ctypes.sizeof(counters)):
        raise ctypes.WinError()
    return round(counters.rss / 1048576, 1)


def bench(screen, limit):
    baseline = peak = memory_mb()
    t = monotonic()
    dlg = screen._make_preview()
    dlg.setAttribute(Qt.WA_DontShowOnScreen)
    times = {}
    errors = []
    timer = QTimer(dlg)
    previous = 0
    checked = 0
    with TemporaryDirectory(prefix="virtual-ledger-") as directory:
        def writer(index):
            dev = QPdfWriter(str(Path(directory) / f"{index}.pdf"))
            dev.setResolution(96)
            return dev

        def tick():
            nonlocal previous, checked, peak
            try:
                peak = max(peak, memory_mb())
                if not times and dlg.document.pageCount():
                    assert not dlg.document.render(0, QSize(1122, 794)).isNull()
                    times["preview"] = round(monotonic()-t, 3)
                    print("preview", times, "rows", dlg.total_rows, flush=True)

                if dlg.sent > previous:
                    path = Path(directory) / f"{checked}.pdf"
                    buf = QBuffer()
                    buf.setData(path.read_bytes())
                    buf.open(QIODevice.ReadOnly)
                    doc = QPdfDocument(None)
                    doc.load(buf)
                    assert doc.pageCount() == dlg.sent - previous
                    assert not doc.render(0, QSize(350, 248)).isNull()
                    del doc, buf
                    path.unlink()
                    previous = dlg.sent
                    checked += 1
                    if checked == 5 and "--capture" in sys.argv:
                        dlg.grab().save(str(Path("tmp/print-check") / f"preview-{limit}.png"))
                    if checked == 2:
                        times["second_sent"] = round(monotonic()-t, 3)
                    if checked == 1:
                        times["first_sent"] = round(monotonic()-t, 3)
                        print("first sent", times, "building", dlg.is_building, flush=True)
                    if checked % 100 == 0:
                        print("delivered", checked, dlg.sent, dlg.done_rows, flush=True)
                if not dlg.is_building and "complete" not in times:
                    times["complete"] = round(monotonic()-t, 3)
                if limit and checked >= limit:
                    dlg.reject()
                elif times and not dlg.factory and not dlg.is_building:
                    assert dlg.sent == dlg.pages and dlg.done_rows == dlg.total_rows
                    assert dlg.progress.value() == 100
                    dlg.accept()
            except Exception as exc:
                errors.append(exc)
                dlg.reject()

        timer.timeout.connect(tick)
        timer.start(5)
        dlg.start_print(writer)
        dlg.exec()
        timer.stop()
        times["end"] = round(monotonic()-t, 3)
        print("result", times, "RSS MB", baseline, peak, "parts", checked, "pages", dlg.pages, "sent", dlg.sent,
              "rows", dlg.done_rows, "/", dlg.total_rows, flush=True)
        assert _pool().waitForDone(60000)
        dlg.deleteLater()
        app.processEvents()
        if errors:
            raise errors[0]
        assert checked and (checked >= limit if limit else "complete" in times)


if __name__ == "__main__":
    Path("tmp/print-check").mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    from app.ui.common.theme import apply_app_theme
    from PySide6.QtGui import QFontDatabase
    for name in ("segoeui", "segoeuib", "arial", "arialbd"):
        QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{name}.ttf")
    apply_app_theme(app)
    db = common.open_db()
    common.login_admin(db)
    messages.show_error = lambda p, title, e: print(title, repr(e), flush=True)
    screen = GeneralLedgerScreen(GeneralLedgerService(db))
    screen._ready = False
    screen.from_edit.setDate(QDate(2022, 1, 1))
    screen.to_edit.setDate(QDate(2026, 12, 31))
    screen._ready = True
    screen.run()
    print(common.TEST_DB, screen.filters(), screen.result["shown"], flush=True)
    for i in range(1 if "--full" in sys.argv else 2):
        bench(screen, 0 if "--full" in sys.argv else 10)
    if "--full" not in sys.argv:
        account = next(a for a in screen.service.accounts() if a["code"] == "110102")
        screen.choose_accounts([account["id"]])
        print("single account", screen.filters(), flush=True)
        for i in range(2):
            bench(screen, 0)
    db.close()
