"""Exercise the invoice print button twice, with a real test document and a large in-memory fixture."""
import common

from pathlib import Path

from PySide6.QtWidgets import QApplication
from invoice_benchmark import measure

from app.repositories.fake_dispatch_repository import FakeDispatchRepository
from app.security.session import SESSION
from app.services.fake_dispatch_service import FakeDispatchService
from app.ui.common.theme import apply_app_theme
from app.ui.screens.fake_dispatches_screen import FakeDispatchesScreen


def main():
    app = QApplication([])
    apply_app_theme(app)
    Path("tmp").mkdir(exist_ok=True)
    db = common.open_db()
    SESSION.start({"id": 1, "is_admin": True, "full_name": "مستخدم تجريبي"}, set())
    service = FakeDispatchService(db)
    header = db.fetch_one("""
        SELECT (SELECT max(start_date) FROM core.fiscal_years WHERE status='open') AS invoice_date,
               (SELECT id FROM party.customers WHERE NOT is_system AND is_active ORDER BY id LIMIT 1) AS customer_id,
               (SELECT id FROM inv.warehouses WHERE is_virtual ORDER BY id LIMIT 1) AS warehouse_id,
               (SELECT code FROM core.currencies WHERE is_base) AS currency_code
    """)
    items = db.fetch_all("SELECT id AS item_id FROM inv.items WHERE is_active AND NOT is_service ORDER BY id LIMIT 6")
    lines = [dict(row, qty="2", unit_price="125", discount_pct="5") for row in items]
    fid = service.save_draft(None, dict(header, lines=lines, discount_amount="25"))
    version = service.get_invoice(fid)["row_version"]
    try:
        screen = FakeDispatchesScreen(service)
        assert screen.load(fid)
        screen.resize(1440, 900)
        screen.show()
        app.processEvents()
        assert screen.print_button.isVisible() and screen.print_button.isEnabled()
        for copies in (1, 500):
            print("lines", len(lines)*copies, flush=True)
            for _ in range(2):
                measure(screen, copies, FakeDispatchRepository, "dispatch")
        screen.close()
    finally:
        service.delete_invoice(fid, expected_version=version)
        assert service.get_invoice(fid) is None
        db.close()


if __name__ == "__main__":
    main()
