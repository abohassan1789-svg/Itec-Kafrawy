"""سرعة فتح شاشات العميل ونافذة البحث على erp_perf_test (قراءة بس).

    py -3.11 perf_tests/check_customer_lookup.py projects,sales_invoices,fake_dispatches [عدد مرات الفتح = 6]
"""

from __future__ import annotations

import statistics
import sys
import time

import common

db = common.open_db()
common.login_admin(db)

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

qt = QApplication([])
from app.ui.common.theme import apply_app_theme  # noqa: E402
from app.ui.screen_registry import SCREEN_FACTORIES  # noqa: E402

apply_app_theme(qt)


def opened(key: str):
    start = time.perf_counter()
    screen = SCREEN_FACTORIES[key]()
    screen.show()
    qt.processEvents()
    return screen, (time.perf_counter() - start) * 1000


for key in sys.argv[1].split(","):
    times = []
    for _ in range(int(sys.argv[2]) if len(sys.argv) > 2 else 6):
        screen, ms = opened(key)
        times.append(ms)
        screen.close()
        screen.deleteLater()
        qt.processEvents()
    print(f"{key:26} first {times[0]:6.0f} ms · again {statistics.median(times[1:]):6.0f} ms "
          f"({min(times[1:]):.0f}–{max(times[1:]):.0f})", flush=True)

try:
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.ui.common.party_edit import PartyEdit
    from app.ui.dialogs.lookup_dialog import LookupDialog
except ImportError:
    sys.exit()


def shown(self) -> int:
    self.show()
    qt.processEvents()
    return QDialog.Rejected


LookupDialog.exec = shown
edit = PartyEdit("العميل", SalesInvoiceService(db).customers)
for text in ("", "1", "شركة"):
    edit.setText(text)
    start = time.perf_counter()
    edit.open_search()
    print(f"search window «{text}» {(time.perf_counter() - start) * 1000:.0f} ms", flush=True)
