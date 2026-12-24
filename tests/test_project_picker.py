"""أمر التوريد في شاشات الفواتير والمرتجعات خانة بحث (🔍) وليس قائمة منسدلة، ولا تُحمَّل الأوامر مع فتح الشاشة."""

from __future__ import annotations

import importlib
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from app.database import migrator
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService
from app.ui.common import messages
from app.ui.common.party_edit import PartyEdit

SCREENS = [
    ("sales_invoices_screen", "SalesInvoicesScreen", "sales_invoice_service", "SalesInvoiceService"),
    ("fake_dispatches_screen", "FakeDispatchesScreen", "fake_dispatch_service", "FakeDispatchService"),
    ("sales_returns_screen", "SalesReturnsScreen", "sales_return_service", "SalesReturnService"),
    ("purchase_invoices_screen", "PurchaseInvoicesScreen", "purchase_invoice_service", "PurchaseInvoiceService"),
    ("purchase_returns_screen", "PurchaseReturnsScreen", "purchase_return_service", "PurchaseReturnService"),
]
IDS = [s[1] for s in SCREENS]
SALES = SCREENS[:3]                     # أمر التوريد مرتبط بالعميل


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def env(temp_db, monkeypatch):
    db = temp_db
    migrator.migrate(db)
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    warned: list[str] = []
    monkeypatch.setattr(messages, "ask_yes_no", lambda *_a, **_k: True)
    monkeypatch.setattr(messages, "ask_save", lambda _p: warned.append("ask_save") or False)
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: warned.append(text))
    group = db.fetch_value("SELECT id FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
    customers = [db.fetch_value("INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                                "VALUES (%s, %s, %s, 'EGP') RETURNING id", [code, name, group])
                 for code, name in (("1", "شركة الأمل"), ("2", "شركة النور"))]
    center = db.fetch_value("SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")

    def order(code: str, customer: int | None, status: str = "open") -> int:
        return db.fetch_value(
            "INSERT INTO acc.projects (code, name, cost_center_id, currency_code, customer_id, status) "
            "VALUES (%s, %s, %s, 'EGP', %s, %s) RETURNING id", [code, f"مشروع {code}", center, customer, status])

    yield {"db": db, "warned": warned, "cust": customers[0], "other": customers[1],
           "mine": order("ORD-1", customers[0]), "theirs": order("ORD-2", customers[1]),
           "closed": order("ORD-3", customers[0], "closed"), "free": order("ORD-0", None)}
    SESSION.clear()


def _screen(env, spec):
    module, cls, service_module, service_cls = spec
    service = getattr(importlib.import_module(f"app.services.{service_module}"), service_cls)(env["db"])
    return getattr(importlib.import_module(f"app.ui.screens.{module}"), cls)(service)


def _type(edit, text: str) -> None:
    edit.setText(text)
    edit.editingFinished.emit()


@pytest.mark.parametrize("spec", SCREENS, ids=IDS)
def test_order_is_a_search_field_loaded_on_demand(env, qapp, monkeypatch, spec):
    lists = []
    real = type(env["db"]).fetch_all

    def spy(self, query, params=None):
        ids = list(params.values()) if isinstance(params, dict) else list(params or [])
        if re.search(r"FROM acc\.projects", str(query)) and not any(isinstance(i, int) for i in ids[:1]):
            lists.append(str(query))
        return real(self, query, params)

    monkeypatch.setattr(type(env["db"]), "fetch_all", spy)
    screen = _screen(env, spec)
    try:
        screen.new_record()
        assert isinstance(screen.project_edit, PartyEdit) and not hasattr(screen, "project_combo")
        assert screen.project_button.isEnabled() and screen.project_edit.currentData() is None
        assert lists == []
        _type(screen.project_edit, "ORD-1")
        assert screen.project_edit.currentData() == env["mine"] and len(lists) == 1
        assert screen.collect()["project_id"] == env["mine"]
        _type(screen.project_edit, "ORD-3")                       # المقفول لا يُختار
        assert screen.collect()["project_id"] is None
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("spec", SALES, ids=IDS[:3])
def test_order_fills_and_switches_customer(env, qapp, spec):
    screen = _screen(env, spec)
    try:
        screen.new_record()
        _type(screen.project_edit, "ORD-2")                       # الأمر أولاً ← يُملأ العميل
        assert screen.customer_edit.currentData() == env["other"]
        assert screen.project_edit.currentData() == env["theirs"]
        screen.customer_edit.set_value(env["cust"])               # عميل آخر ← يُفرَّغ الأمر
        assert screen.project_edit.currentData() is None and screen.project_edit.text() == ""
        _type(screen.project_edit, "ORD-2")                       # أمر عميل آخر ← يتبعه العميل
        assert screen.project_edit.currentData() == env["theirs"]
        assert screen.customer_edit.currentData() == env["other"]
        _type(screen.project_edit, "ORD-0")                       # أمر بلا عميل ← يبقى العميل كما هو
        assert screen.project_edit.currentData() == env["free"]
        assert screen.customer_edit.currentData() == env["other"]
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("spec", SALES, ids=IDS[:3])
def test_search_lists_customer_orders_first_then_the_rest(env, qapp, monkeypatch, spec):
    from app.ui.dialogs.lookup_dialog import LookupDialog

    shown: list[list[str]] = []
    sizes = []

    def fake_exec(self):
        shown.append([r["code"] for r in self.all_rows])
        room = self.screen().availableGeometry()
        sizes.append((self.width(), self.height()) == (min(1080, room.width() - 40), min(680, room.height() - 60)))
        return 0

    monkeypatch.setattr(LookupDialog, "exec", fake_exec)
    screen = _screen(env, spec)
    try:
        screen.new_record()
        screen.project_edit.open_search()
        screen.customer_edit.set_value(env["cust"])
        screen.project_edit.open_search()
        screen.customer_edit.set_value(env["other"])
        screen.project_edit.open_search()
        assert [set(codes) for codes in shown] == [{"ORD-0", "ORD-1", "ORD-2"}] * 3      # كل الجاري دائماً
        assert all(sizes)                                         # نافذة أوامر التوريد أكبر من المعتاد
        assert shown[0] == ["ORD-0", "ORD-2", "ORD-1"]            # بلا عميل: الأحدث أولاً
        assert shown[1][0] == "ORD-1" and shown[2][0] == "ORD-2"
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("spec", SALES, ids=IDS[:3])
def test_order_field_is_right_before_customer(env, qapp, spec):
    screen = _screen(env, spec)
    try:
        grid = screen.pages.widget(0).layout()
        fields = [grid.itemAtPosition(n // 4, n % 4).widget() for n in range(grid.count())]
        at = {name: next((n for n, f in enumerate(fields) if f.isAncestorOf(getattr(screen, name))), None)
              for name in ("project_edit", "customer_edit", "tax_no_edit")}
        assert at["project_edit"] == 2 and at["customer_edit"] == 3
        assert at["tax_no_edit"] in (7, None)                     # مكان أمر التوريد القديم
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("spec", SCREENS[3:], ids=IDS[3:])
def test_purchase_order_field_before_supplier_without_tax_number(env, qapp, spec):
    screen = _screen(env, spec)
    try:
        grid = screen.pages.widget(0).layout()
        assert grid.itemAtPosition(0, 2).widget().isAncestorOf(screen.project_edit)
        assert grid.itemAtPosition(0, 3).widget().isAncestorOf(screen.supplier_edit)
        assert not [w.text() for w in screen.findChildren(QLabel) if "الرقم الضريبي" in w.text()]
    finally:
        screen.close()
        screen.deleteLater()


@pytest.mark.parametrize("spec", SCREENS, ids=IDS)
def test_unknown_order_text_blocks_save(env, qapp, spec):
    screen = _screen(env, spec)
    try:
        screen.new_record()
        screen.project_edit.setText("لا يوجد")                    # حفظ دون مغادرة الخانة
        screen.save()
        assert "ask_save" not in env["warned"] and any("أمر التوريد" in w for w in env["warned"])
    finally:
        screen.close()
        screen.deleteLater()
