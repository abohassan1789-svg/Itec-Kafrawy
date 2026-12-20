"""Preview both types of saved returns twice, then expand their lines in memory."""
import common

from pathlib import Path

from PySide6.QtWidgets import QApplication
from invoice_benchmark import measure

from app.security.session import SESSION
from app.services.purchase_return_service import PurchaseReturnService
from app.services.sales_return_service import SalesReturnService
from app.services.return_print_service import RETURN_TOTALS
from app.ui.common.theme import apply_app_theme
from app.ui.screens.purchase_returns_screen import PurchaseReturnsScreen
from app.ui.screens.sales_returns_screen import SalesReturnsScreen


def main():
    app = QApplication([])
    apply_app_theme(app)
    Path("tmp").mkdir(exist_ok=True)
    db = common.open_db()
    SESSION.start({"id": 1, "is_admin": True, "full_name": "مستخدم تجريبي"}, set())
    for view, service in [(SalesReturnsScreen, SalesReturnService), (PurchaseReturnsScreen, PurchaseReturnService)]:
        screen = view(service(db))
        table = f"{screen.MODULE}.{screen.TARGET}"
        rid = db.fetch_value(f"SELECT id FROM {table} WHERE status='posted' ORDER BY id LIMIT 1")
        assert screen.load(rid)
        screen.resize(1440, 900)
        screen.show()
        app.processEvents()
        assert screen.print_button.isVisible() and screen.print_button.isEnabled()
        n = len(screen.current_record["lines"])
        for copies in (1, 2000//n):
            print(table, n*copies, flush=True)
            for _ in range(2):
                measure(screen, copies, screen.PRINT_SERVICE.repository_type, screen.TARGET, RETURN_TOTALS)
        screen.close()
    db.close()


if __name__ == "__main__":
    main()
