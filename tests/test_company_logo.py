"""تجهيز شعار النسخة مرة واحدة، على قواعد اختبار مستقلة."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier

import pytest
from PIL import Image

from app.config.paths import company_logo_path
from app.database.db import Database
from app.services.company_service import CompanyService
from app.services.errors import BusinessError
from app.services.startup_service import prepare_database


@pytest.mark.empty_db
def test_first_start_and_restart(temp_db):
    service = CompanyService(temp_db)
    first = prepare_database(temp_db)
    assert first.ok, first.message
    before = service.get_company()
    assert before["name_ar"] == "آي تيك" and before["has_logo"]
    assert service.get_logo() == (company_logo_path().read_bytes(), "image/png")
    assert prepare_database(temp_db).ok
    assert service.get_company() == before
    assert temp_db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity='core.company_settings'") == 1


def test_existing_company_gets_only_missing_logo(temp_db):
    temp_db.execute("INSERT INTO core.company_settings(name_ar, city, print_logo) VALUES ('شركة', 'أسوان', false)")
    service = CompanyService(temp_db)
    before = service.get_company()
    assert service.seed_logo()
    after = service.get_company()
    for key in before.keys() - {"has_logo", "logo_mime", "row_version", "updated_at"}:
        assert after[key] == before[key]
    assert service.get_logo() == (company_logo_path().read_bytes(), "image/png")
    assert not service.seed_logo()
    assert service.get_company() == after


def test_two_connections_prepare_one_logo(temp_db):
    ready = Barrier(2)

    def start():
        db = Database(temp_db.settings)
        try:
            db.connection()
            ready.wait(timeout=10)
            return CompanyService(db).seed_logo()
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(start) for _ in range(2)]
        assert sorted(job.result() for job in attempts) == [False, True]
    assert CompanyService(temp_db).get_logo() == (company_logo_path().read_bytes(), "image/png")
    assert temp_db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity='core.company_settings'") == 1


def test_custom_logo_survives_startup_and_conflicting_insert(temp_db, monkeypatch, tmp_path):
    stream = BytesIO()
    Image.new("RGB", (8, 6), "blue").save(stream, "JPEG")
    custom = stream.getvalue()
    temp_db.execute("INSERT INTO core.company_settings(name_ar, logo, logo_mime) VALUES ('شركة', %s, 'image/jpeg')",
                    [custom])
    service = CompanyService(temp_db)
    before = service.get_company()
    monkeypatch.setattr("app.services.company_service.company_logo_path", lambda: tmp_path / "missing.png")
    assert prepare_database(temp_db).ok
    with temp_db.atomic() as tx:
        assert not service.repository.seed_logo(tx, "آي تيك", company_logo_path().read_bytes())
    assert service.get_company() == before
    assert service.get_logo() == (custom, "image/jpeg")


def test_invalid_installation_asset_does_not_create_company(temp_db, tmp_path, monkeypatch):
    invalid = tmp_path / "bad.png"
    invalid.write_bytes(b"bad")
    monkeypatch.setattr("app.services.company_service.company_logo_path", lambda: invalid)
    service = CompanyService(temp_db)
    with pytest.raises(BusinessError):
        service.seed_logo()
    assert service.get_company() is None
