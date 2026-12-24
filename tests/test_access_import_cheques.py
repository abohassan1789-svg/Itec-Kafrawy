"""اختبار نقل الشيكات غير المدفوعة من الأكسس (المرحلة 11 — ``AccessChequesImport``) — **ببيانات وهمية**: شيك عميل ←
«في الحافظة» (العميل دائن) · شيك مورد ← «مصدر» (المورد مدين) · التاريخ الفاضي ← تاريخ الصرف · الاستحقاق مش قبل
التاريخ · المدفوع والفاضي مابيتنقلوش · التشغيل مرتين."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_import_cheques import AccessChequesImport
from app.services.access_import_service import AccessImportService
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService


@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2026', '2026-01-01', '2026-12-31')")
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    AccessImportService(temp_db).import_master({
        "customers": [{"id": 1, "name": "عميل أ"}], "suppliers": [{"id": 5, "name": "مورد أ"}], "employees": [],
        "banks": [{"id": 2, "name": "بنك أ", "account_number": "300400"}], "projects": []})
    yield temp_db
    SESSION.clear()


def fake() -> dict:
    d = dt.datetime
    return {
        "shikatCus": [
            {"id": 1, "sanad_date": None, "datesarf": d(2026, 3, 9), "party": 1, "amount1": 1000.0,
             "type1": "غير مدفوع", "BAnk": 2, "TypeHar": "شيك", "NumberSH": "55"},
            {"id": 2, "sanad_date": d(2026, 3, 1), "datesarf": d(2026, 1, 1), "party": 1, "amount1": 200.0,
             "type1": "غير مدفوع", "BAnk": 2, "TypeHar": "تحويل", "NumberSH": None},
            {"id": 3, "sanad_date": d(2026, 3, 1), "datesarf": None, "party": 1, "amount1": 0.0,
             "type1": "غير مدفوع", "BAnk": None, "TypeHar": None, "NumberSH": None},
            {"id": 4, "sanad_date": d(2026, 3, 1), "datesarf": None, "party": 1, "amount1": 70.0,
             "type1": "مدفوع", "BAnk": 2, "TypeHar": None, "NumberSH": "9"}],
        "shikatres": [{"id": 1, "sanad_date": d(2026, 4, 1), "datesarf": d(2026, 4, 1), "party": 5,
                       "amount1": 400.0, "type1": "غير مدفوع", "BAnk": 2, "TypeHar": "شيك", "NumberSH": "77"}],
    }


def test_import_unpaid_cheques(db):
    report = AccessChequesImport(db).run(fake(), dt.date(2026, 12, 24))
    assert report.done == {"in": 2, "out": 1} and report.not_imported == []
    rows = db.fetch_all("SELECT access_ref, direction, status, cheque_no, cheque_date, due_date, amount "
                        "FROM cash.cheques ORDER BY access_ref")
    got = {r["access_ref"]: (r["status"], r["cheque_no"], r["cheque_date"], r["due_date"]) for r in rows}
    assert got["shikatCus:1"] == ("draft", "55", dt.date(2026, 12, 24), dt.date(2026, 12, 24))
    assert got["shikatCus:2"][1:] == ("ACC-2", dt.date(2026, 12, 24), dt.date(2026, 12, 24))
    assert "تاريخه في الأكسس 2026-03-09" in db.fetch_value("SELECT description FROM cash.cheques WHERE cheque_no = '55'")
    assert got["shikatres:1"][0] != "draft"
    cust = db.fetch_value("SELECT id FROM party.customers WHERE access_id = 1")
    sup = db.fetch_value("SELECT id FROM party.suppliers WHERE access_id = 5")
    bal = "SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l JOIN acc.journal_entries e " \
          "ON e.id = l.entry_id WHERE e.status = 'posted' AND l.{} = %s"
    assert db.fetch_value(bal.format("customer_id"), [cust]) == 0      # المسودة مابتخصمش من العميل (زي الأكسس)
    assert db.fetch_value(bal.format("supplier_id"), [sup]) == Decimal("400.00")
    again = AccessChequesImport(db).run(fake())
    assert again.done == {} and again.skipped_done == 3
