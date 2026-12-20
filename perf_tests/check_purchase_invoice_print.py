"""Exercise the invoice print button twice, with a real test document and a large in-memory fixture."""
import common

from pathlib import Path

from PySide6.QtWidgets import QApplication
from invoice_benchmark import measure

from app.repositories.purchase_invoice_repository import PurchaseInvoiceRepository
from app.security.session import SESSION
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.ui.common.theme import apply_app_theme
from app.ui.screens.purchase_invoices_screen import PurchaseInvoicesScreen


def main():
    app = QApplication([])
    apply_app_theme(app)
    Path("tmp").mkdir(exist_ok=True)
    db = common.open_db()
    SESSION.start({"id": 1, "is_admin": True, "full_name": "مستخدم تجريبي"}, set())
    row = db.fetch_one("""SELECT l.invoice_id, count(*) AS n FROM purch.purchase_invoice_lines l
                         JOIN purch.purchase_invoices i ON i.id=l.invoice_id
                         WHERE i.status='posted' AND i.currency_mode='single'
                         GROUP BY l.invoice_id ORDER BY n DESC, l.invoice_id LIMIT 1""")
    screen = PurchaseInvoicesScreen(PurchaseInvoiceService(db))
    assert screen.load(row["invoice_id"])
    screen.resize(1440, 900)
    screen.show()
    app.processEvents()
    assert screen.print_button.isVisible() and screen.print_button.isEnabled()
    for copies in (1, 500):
        print("lines", row["n"]*copies, flush=True)
        for _ in range(2):
            measure(screen, copies, PurchaseInvoiceRepository, "purchase")
    screen.close()
    db.close()


if __name__ == "__main__":
    main()
