"""اختبار ``AccessRefresh`` (ملف أكسس أحدث) — **ببيانات وهمية**: اللي اتعدّل بين الملفين بس هو اللي بيتغيّر، والصنف
الممسوح بيتمسح لو من غير حركة، وتعديل المستخدم من البرنامج مابيتلمسش."""

from __future__ import annotations

import copy

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_import_refresh import AccessRefresh
from app.services.access_import_service import AccessImportService
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService


def item(access_id: int, name: str, shop: int | None = 1, brand: int | None = 1, description: str | None = None) -> dict:
    return {"id": access_id, "code": None, "name": name, "description": description, "unit": "Unit", "shop_id": shop,
            "brand_id": brand}


def fake() -> dict:
    party = {"mobile": None, "address": None, "vat": None, "contact": None, "email": None}
    return {
        "brands": [{"id": 1, "name": "Alpha"}, {"id": 2, "name": "Beta"}],
        "shops": [{"id": 1, "name": "BMS"}, {"id": 5, "name": "Panel/ABB"}],
        "items": [item(10, "Relay"), item(11, "Cable"), item(12, "Lamp"), item(13, "Used"), item(14, "Gone"),
                  item(15, "Fuse", shop=5)],
        "customers": [{"id": 1, "name": "عميل أ", **party}, {"id": 2, "name": "عميل ب", **party}],
        "suppliers": [{"id": 1, "name": "مورد أ", **party, "mobile": "0100"}, {"id": 2, "name": "مورد ب", **party}],
        "employees": [{"id": 6, "name": "موظف", "phone": None, "address": None}], "rep_ids": set(), "custody_ids": set(), "banks": [],
        "projects": [{"id": 1, "code": "IC99-001", "customer_id": 1, "amount": 0, "name": "مشروع"}],
    }


@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    service = AccessImportService(temp_db)
    service.import_items(fake())
    service.import_master(fake())
    yield temp_db
    SESSION.clear()


def items(db) -> dict:
    return {r["access_id"]: (r["name"], r["description"], r["cat"], r["brand"]) for r in db.fetch_all(
        "SELECT i.access_id, i.name, i.description, c.name AS cat, b.name AS brand FROM inv.items i "
        "LEFT JOIN inv.item_categories c ON c.id = i.category_id LEFT JOIN inv.item_brands b ON b.id = i.brand_id")}


def test_refresh_applies_only_what_changed_in_access(db):
    db.execute("UPDATE inv.items SET name = 'اسم من البرنامج' WHERE access_id = 12")
    db.execute("UPDATE party.suppliers SET address = 'عنوان من البرنامج' WHERE access_id = 1")
    db.execute("INSERT INTO inv.stock_balances (item_id, warehouse_id, stock_kind, qty) "
               "SELECT i.id, w.id, 'invoice', 1 FROM inv.items i, inv.warehouses w WHERE i.access_id = 13 AND w.is_default")
    new = copy.deepcopy(fake())
    new["brands"].append({"id": 3, "name": "Gamma"})
    new["items"] = [item(10, "Fuse", shop=5, brand=3, description="وصف جديد"), item(11, "Cable", brand=None), item(12, "Lamp"),
                    item(15, "Fuse", shop=5)]
    new["suppliers"][0]["mobile"], new["suppliers"][1]["vat"] = "0111", 518000001.0
    new["projects"][0]["customer_id"] = 2
    new["custody_ids"] = {6, 99}
    report = AccessRefresh(db).run(fake(), new)
    assert report.updated == {"أصناف": 2, "موردين": 2, "أوامر توريد": 1, "أدوار موظفين": 1}
    assert (report.deleted_items, report.kept_items) == (["Gone"], ["Used"])
    got = items(db)
    assert got[10] == ("Fuse (2)", "وصف جديد", "ABB", "Gamma")          # الاسم موجود في النوع الجديد ← رقم
    assert got[11] == ("Cable", None, "BMS", None)
    assert got[12][0] == "اسم من البرنامج" and 14 not in got and got[13][0] == "Used"
    rows = db.fetch_all("SELECT mobile, address, tax_reg_no FROM party.suppliers WHERE access_id IS NOT NULL ORDER BY access_id")
    assert [tuple(r.values()) for r in rows] == [("0111", "عنوان من البرنامج", None), (None, None, "518000001")]
    assert db.fetch_value("SELECT takes_custody AND NOT is_sales_rep FROM party.employees WHERE access_id = 6")
    assert db.fetch_value("SELECT c.access_id FROM acc.projects p JOIN party.customers c ON c.id = p.customer_id") == 2


def test_refresh_same_file_changes_nothing(db):
    before = items(db)
    report = AccessRefresh(db).run(fake(), fake())
    assert (report.updated, report.deleted_items, items(db)) == ({}, [], before)
