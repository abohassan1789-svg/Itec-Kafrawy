"""أمر التوريد في شاشات الفواتير والمرتجعات خانة بحث (🔍) وليس قائمة منسدلة، ولا تُحمَّل الأوامر مع فتح الشاشة."""

from __future__ import annotations

import importlib
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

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
SALES = SCREENS[:2]                     # تعرض أوامر العميل المختار فقط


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
           "closed": order("ORD-3", customers[0], "closed")}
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


@pytest.mark.parametrize("spec", SALES, ids=IDS[:2])
def test_sales_order_follows_customer(env, qapp, spec):
    screen = _screen(env, spec)
    try:
        screen.new_record()
        _type(screen.project_edit, "ORD-2")                       # الأمر أولاً ← يُملأ العميل
        assert screen.customer_edit.currentData() == env["other"]
        assert screen.project_edit.currentData() == env["theirs"]
        screen.customer_edit.set_value(env["cust"])               # عميل آخر ← يُفرَّغ الأمر
        assert screen.project_edit.currentData() is None and screen.project_edit.text() == ""
        _type(screen.project_edit, "ORD-2")                       # أمر عميل آخر لا يظهر
        assert screen.project_edit.currentData() is None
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
