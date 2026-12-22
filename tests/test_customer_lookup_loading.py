"""فتح الشاشة مابيحمّلش قايمة العملاء (طلب المستخدم 2026-12-22): كل استعلام على العملاء أو الموردين
لازم يبقى لواحد بس."""

from __future__ import annotations

import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService



def _set_account(cell, db, code) -> None:
    cell.set_value(db.fetch_value("SELECT id FROM acc.accounts WHERE code = %s", [code]))


def journal_cell(screen, db):
    """خلية الطرف في أول سطر من القيد (على حساب رقابة العملاء)."""
    from app.ui.screens.journal_entries_screen import C_ACC, C_PARTY

    _set_account(screen.lines_table.cellWidget(0, C_ACC), db, "1103")
    return screen.lines_table.cellWidget(0, C_PARTY)


def opening_cell(screen, db):
    """خلية الطرف في سطر جديد من «حسابات تانية» (على حساب رقابة الموردين)."""
    from app.ui.screens.opening_balances_screen import O_ACC, O_PARTY

    screen.show_section("oth")
    screen.add_other_line()
    _set_account(screen.other_table.cellWidget(0, O_ACC), db, "2101")
    return screen.other_table.cellWidget(0, O_PARTY)


# (ملف الشاشة · الشاشة · ملف الخدمة · الخدمة · نوعها · الخانة أو دالة بترجّعها · كود طرف موجود من الأول — None = مفيش)
SCREENS = [
    ("projects_screen", "ProjectsScreen", "project_service", "ProjectService", (), "customer", "0"),
    ("sales_invoices_screen", "SalesInvoicesScreen", "sales_invoice_service", "SalesInvoiceService", (),
     "customer_edit", "0"),
    ("fake_dispatches_screen", "FakeDispatchesScreen", "fake_dispatch_service", "FakeDispatchService", (),
     "customer_edit", "0"),
    ("sales_returns_screen", "SalesReturnsScreen", "sales_return_service", "SalesReturnService", (),
     "customer_edit", "0"),
    ("vouchers_screen", "ReceiptsScreen", "voucher_service", "VoucherService", ("receipt",), "party_edit", "0"),
    ("vouchers_screen", "PaymentsScreen", "voucher_service", "VoucherService", ("payment",), "party_edit", "SUB-000"),
    ("cheques_screen", "CustomerChequesScreen", "cheque_service", "ChequeService", ("in",), "party_edit", "0"),
    ("cheques_screen", "SupplierChequesScreen", "cheque_service", "ChequeService", ("out",), "party_edit", "SUB-000"),
    # البيع الآجل مابيقبلش «عميل نقدي»
    ("asset_disposals_screen", "AssetDisposalsScreen", "asset_disposal_service", "AssetDisposalService", (),
     "customer_edit", None),
    ("journal_entries_screen", "JournalEntriesScreen", "journal_service", "JournalService", (), journal_cell, "0"),
    ("opening_balances_screen", "OpeningBalancesScreen", "opening_balance_service", "OpeningBalanceService", (),
     opening_cell, "SUB-000"),
]
NEW = {"OpeningBalancesScreen": "edit_record"}       # مستند واحد ← مفيش «جديد»


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    yield temp_db
    SESSION.clear()


@pytest.mark.parametrize("module, cls, service_module, service_cls, args, field, code", SCREENS, ids=[s[1] for s in SCREENS])
def test_open_loads_no_customer_list(db, qapp, monkeypatch, module, cls, service_module, service_cls, args,
                                     field, code):
    import importlib

    from app.ui.common import messages

    monkeypatch.setattr(messages, "ask_yes_no", lambda *_a, **_k: True)      # القفل وسط «جديد» بيسأل
    lists = []
    real = type(db).fetch_all

    def spy(self, query, params=None):
        ids = list(params.values()) if isinstance(params, dict) else list(params or [])
        if re.search(r"FROM party\.(customers|suppliers)", str(query)) and not any(ids):
            lists.append(str(query))
        return real(self, query, params)

    monkeypatch.setattr(type(db), "fetch_all", spy)
    service = getattr(importlib.import_module(f"app.services.{service_module}"), service_cls)(*args, db)
    screen = getattr(importlib.import_module(f"app.ui.screens.{module}"), cls)(service)
    try:
        assert lists == []
        getattr(screen, NEW.get(cls) or ("new_doc" if hasattr(screen, "new_doc") else "new_record"))()
        edit = field(screen, db) if callable(field) else getattr(screen, field)
        assert lists == []
        edit.setText(code or "0")
        edit.editingFinished.emit()                          # البحث هو اللي بيحمّل
        assert len(lists) == 1 and (edit.row() or {}).get("code") == code
    finally:
        screen.close()
        screen.deleteLater()
