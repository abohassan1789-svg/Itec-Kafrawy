"""مسح الحركات قبل النقل الجديد من الأكسس (``app/tools/reset_movements.py``) — **ببيانات وهمية**: كل جدول مكتوب بيفضل ولا
بيتمسح · العرض مابيكتبش · المسح بيسيب الأساسيات ويفتح السنين ويبدأ الترقيم من الأول · أي FK واقع بيرجّع كل حاجة · القاعدة
الأساسية محتاجة نسخة احتياطية من نفس اليوم."""

from __future__ import annotations

import datetime as dt
import subprocess
from dataclasses import replace

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_import_docs import AccessDocsImport
from app.services.access_import_service import AccessImportService
from app.services.access_import_cheques import AccessChequesImport
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.backup_service import pg_environment, pg_tool
from app.services.errors import BusinessError, PermissionDenied
from app.services.movement_reset_service import KEEP, WIPE, MovementResetService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.sales_engineer_service import SalesEngineerService
from app.services.sales_invoice_service import SalesInvoiceService
from app.services.year_closing_service import YearClosingService
from app.tools import reset_movements


def day(y, m, d):
    return dt.datetime(y, m, d)


DOCS = {"purchase": [{"id": 1, "inv_date": day(2025, 1, 5), "party_id": 5, "op_type1": "نقدى", "kind": "فاتورة",
                      "lines": [{"id": 1, "item_id": 10, "qty": 10, "unit_price": 100}]}],
        "sales": [{"id": 1, "inv_date": day(2025, 2, 5), "party_id": 1, "op_type1": "أجل", "kind": "فاتورة",
                   "lines": [{"id": 1, "item_id": 10, "qty": 4, "unit_price": 150, "kind": "فاتورة", "cost": 100}]}]}


@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2025', '2025-01-01', '2025-12-31'), ('2026', '2026-01-01', '2026-12-31')")
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    temp_db.execute("INSERT INTO inv.items (seq, name, unit_id, tax_code_id, access_id) VALUES (1, 'صنف', "
                    "(SELECT id FROM inv.units WHERE is_default), (SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), 10)")
    AccessImportService(temp_db).import_master({
        "customers": [{"id": 1, "name": "عميل"}], "suppliers": [{"id": 5, "name": "مورد"}], "employees": [], "banks": [{"id": 1, "name": "بنك"}],
        "projects": []})
    AccessDocsImport(temp_db).run(DOCS)
    year = temp_db.fetch_value("SELECT id FROM core.fiscal_years WHERE year_code = '2025'")
    YearClosingService(temp_db).close_year(year)
    yield temp_db
    SESSION.clear()


def counts(db, tables) -> dict:
    return {t: db.fetch_value(f"SELECT count(*) FROM {t}") for t in tables}


def test_every_table_is_listed_once(db):
    tables = {f"{r['schemaname']}.{r['tablename']}" for r in db.fetch_all(
        "SELECT schemaname, tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema', "
        "'zz_test_seed')")}
    assert not set(KEEP) & set(WIPE) and len(KEEP) + len(WIPE) == len({*KEEP, *WIPE})
    assert tables == {*KEEP, *WIPE}


def test_preview_changes_nothing(db):
    before = counts(db, [*KEEP, *WIPE])
    view = MovementResetService(db).preview()
    assert counts(db, [*KEEP, *WIPE]) == before
    assert view["wipe"]["sales.sales_invoices"] == 1 and view["keep"]["inv.items"] == 1
    assert view["closed_years"] == ["2025"] and view["local"] == {}


def test_reset_wipes_documents_and_keeps_master_data(db):
    with db.atomic() as tx:                                      # فاتورة من البرنامج مش من الأكسس (سنتها مقفولة)
        tx.execute("SET LOCAL session_replication_role = replica")
        tx.execute("UPDATE sales.sales_invoices SET access_id = NULL")
    before = counts(db, KEEP)
    view = MovementResetService(db).reset()
    assert view["local"] == {"فواتير بيع": 1}
    assert set(counts(db, WIPE).values()) == {0}
    after = counts(db, KEEP)
    assert {t: n for t, n in after.items() if n != before[t]} == {"sec.audit_log": before["sec.audit_log"] + 1}
    assert db.fetch_value("SELECT count(*) FROM core.fiscal_years WHERE status = 'open'") == 2
    AccessDocsImport(db).run(DOCS)                                                       # النقل بعد المسح من رقم 1
    assert db.fetch_value("SELECT invoice_no FROM sales.sales_invoices") == "INV-2025-00001"


def test_imported_document_edited_in_the_program_is_shown(db):
    AccessDocsImport(db).run({"sales": [{**DOCS["sales"][0], "id": 2, "inv_date": day(2026, 1, 5)}]})
    invoice = db.fetch_value("SELECT id FROM sales.sales_invoices WHERE access_id = 2")
    service = SalesInvoiceService(db)
    service.unpost(invoice)
    service.post(invoice)
    assert MovementResetService(db).preview()["local"] == {"مستندات من الأكسس اتعدّلت من البرنامج": 1}


def test_work_that_will_not_come_back_is_listed(db):
    """رصيد أول المدة للمهندس (قيده بيتمسح وهو بيفضل على كارته) وشيك الأكسس اللي اتحرك من البرنامج."""
    SalesEngineerService(db).save_engineer(None, {"name_ar": "مهندس", "is_active": True, "opening_amount": "500",
                                                  "opening_date": dt.date(2026, 1, 1)})
    AccessChequesImport(db).run({"shikatCus": [{"id": n, "sanad_date": day(2026, 1, 1), "datesarf": day(2026, 1, 9), "party": 1,
                                                "amount1": 50, "type1": "غير مدفوع", "BAnk": 1, "TypeHar": "شيك",
                                                "NumberSH": str(n)} for n in (1, 2)], "shikatres": []})
    with db.atomic() as tx:
        tx.execute("SET LOCAL session_replication_role = replica")
        tx.execute("INSERT INTO cash.cheque_events OVERRIDING SYSTEM VALUE "
                   "SELECT * FROM jsonb_populate_record(NULL::cash.cheque_events, "
                   "(SELECT to_jsonb(e) || '{\"id\": 999999, \"seq\": 999}' FROM cash.cheque_events e ORDER BY id LIMIT 1))")
    assert MovementResetService(db).preview()["local"] == {
        "أرصدة أول المدة لمهندسين المبيعات": 1, "شيكات من الأكسس اتحركت من البرنامج": 1}


def test_trial_parties_are_deleted_only_when_asked(db):
    AccessImportService(db).import_master({"customers": [{"id": 90, "name": "تجريبي"}], "employees": [], "banks": [],
                                           "suppliers": [{"id": 90, "name": "تجريبي"}], "projects": []})
    for table in ("party.customers", "party.suppliers"):
        db.execute(f"UPDATE {table} SET access_id = NULL WHERE access_id = 90")
    parties = "SELECT (SELECT count(*) FROM party.customers) AS c, (SELECT count(*) FROM party.suppliers) AS s"
    before = db.fetch_one(parties)
    service = MovementResetService(db)
    assert [p.split(" ")[0] + p.split(" ")[-1] for p in service.preview()["parties"]] == ["عميل«تجريبي»", "مورد«تجريبي»"]
    service.reset()
    assert db.fetch_one(parties) == before
    service.reset(drop_trial=True)
    assert db.fetch_one(parties) == {k: n - 1 for k, n in before.items()}        # والنقديين والمنقولين فضلوا
    assert db.fetch_value("SELECT count(*) FROM party.customers WHERE is_system") == 1
    assert service.preview()["parties"] == []


def test_trial_engineers_and_account_are_deleted_and_their_orders_stay(db):
    AccessImportService(db).import_master({"customers": [], "suppliers": [], "employees": [], "banks": [], "projects": [
        {"id": 50, "code": "IC-1", "customer_id": 1, "amount": 0, "name": "أمر"}]})
    engineer = SalesEngineerService(db).save_engineer(None, {"name_ar": "مهندس", "is_active": True})
    db.execute("UPDATE acc.projects SET engineer_id = %s, commission_percent = 5", [engineer])
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, level, is_leaf, account_type, nature, statement, "
               "classification, cash_flow, currency_code) SELECT '13', 'حساب تجريبي', id, 2, true, 'asset', 'dr', 'bs', "
               "'current', 'none', 'EGP' FROM acc.accounts WHERE code = '1'")
    service = MovementResetService(db)
    assert service.preview()["parties"] == ["مهندس ENG-001 «مهندس»"]
    for code, why in (("1", "«1»"), ("999", "«999»"), ("110101", "acc.accounts")):      # رئيسي · مش موجود · مربوط بالخزينة
        with pytest.raises(BusinessError, match=why):
            service.reset(drop_accounts=[code])
    assert db.fetch_value("SELECT count(*) FROM sales.sales_invoices") == 1
    service.reset(drop_trial=True, drop_accounts=["13"])
    assert db.fetch_one("SELECT code, engineer_id, sales_engineer, commission_percent AS pct FROM acc.projects") == {
        "code": "IC-1", "engineer_id": None, "sales_engineer": None, "pct": 0}
    assert db.fetch_value("SELECT count(*) FROM party.sales_engineers") == 0
    assert db.fetch_value("SELECT count(*) FROM acc.accounts WHERE code = '13'") == 0


def test_broken_link_rolls_everything_back(db, monkeypatch):
    before = counts(db, WIPE)
    monkeypatch.setattr("app.services.movement_reset_service.WIPE", tuple(t for t in WIPE if t != "acc.journal_lines"))
    monkeypatch.setattr("app.services.movement_reset_service.KEEP", (*KEEP, "acc.journal_lines"))
    with pytest.raises(BusinessError, match="acc.journal_lines"):
        MovementResetService(db).reset()
    assert counts(db, WIPE) == before


def test_unknown_table_stops_the_reset(db, monkeypatch):
    monkeypatch.setattr("app.services.movement_reset_service.KEEP", tuple(t for t in KEEP if t != "sec.user_prefs"))
    with pytest.raises(BusinessError, match="sec.user_prefs"):
        MovementResetService(db).preview()


def test_admin_only(db):
    SESSION.clear()
    for call in (MovementResetService(db).preview, MovementResetService(db).reset):
        with pytest.raises(PermissionDenied):
            call()


def test_main_database_needs_backup_from_today(db, monkeypatch, tmp_path):
    service = MovementResetService(db, protected=db.settings.db_name)
    with pytest.raises(BusinessError, match="نسخة احتياطية"):
        service.reset()
    dump = tmp_path / "copy.dump"
    dump.write_bytes(b"x")
    head = "; Archive created at {day} 05:56:52\n;     dbname: {name}\n"
    listing = {"text": ""}

    def fake(cmd, **_kw):
        return subprocess.CompletedProcess(cmd, 0, stdout=listing["text"], stderr="")

    monkeypatch.setattr("app.services.movement_reset_service.subprocess.run", fake)
    today = dt.date.today()
    for bad in (head.format(day=today - dt.timedelta(days=1), name=db.settings.db_name),
                head.format(day=today, name="other"), "مش نسخة"):
        listing["text"] = bad
        with pytest.raises(BusinessError, match="نسخة احتياطية"):
            service.reset(dump)
    assert db.fetch_value("SELECT count(*) FROM sales.sales_invoices") == 1
    listing["text"] = head.format(day=today, name=db.settings.db_name)
    service.reset(dump)
    assert db.fetch_value("SELECT count(*) FROM sales.sales_invoices") == 0


def test_truncated_backup_is_refused(db, tmp_path):
    """أول الملف سليم (فيه الاسم والتاريخ) وباقيه مقطوع ← الرجوع بيه مستحيل."""
    dump = tmp_path / "copy.dump"
    subprocess.run([pg_tool("pg_dump"), "-Fc", "-Z0", "-f", str(dump)], env=pg_environment(db.settings), check=True)
    service = MovementResetService(db, protected=db.settings.db_name)
    whole = dump.read_bytes()
    dump.write_bytes(whole[:-300])
    with pytest.raises(BusinessError, match="نسخة احتياطية"):
        service.reset(dump)
    dump.write_bytes(whole)
    service.reset(dump)
    assert db.fetch_value("SELECT count(*) FROM sales.sales_invoices") == 0


def test_dbitec_is_protected_whatever_the_connection_file_says(db, monkeypatch):
    monkeypatch.setattr("app.services.movement_reset_service.get_settings", lambda: replace(db.settings, db_name="copy"))
    monkeypatch.setattr(db, "settings", replace(db.settings, db_name="dbitec"))
    with pytest.raises(BusinessError, match="نسخة احتياطية"):
        MovementResetService(db).reset()


def test_tool_shows_only_without_apply(db, capsys):
    db_name = db.settings.db_name
    assert reset_movements.main([]) == 2                                    # اسم القاعدة إجباري
    assert reset_movements.main(["--db", db_name]) == 0
    text = capsys.readouterr().out
    assert db_name in text and "عرض بس" in text and "sales.sales_invoices" in text
    assert db.fetch_value("SELECT count(*) FROM sales.sales_invoices") == 1
    assert reset_movements.main(["--db", db_name, "--apply"]) == 0
    assert db.fetch_value("SELECT count(*) FROM sales.sales_invoices") == 0
