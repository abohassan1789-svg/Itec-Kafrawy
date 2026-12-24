"""Only for test fixtures that simulate a different approved release."""

from psycopg import sql

from app.repositories.security_repository import SecurityRepository
from app.services import permissions_sync_service as sync


def pin_test_release(db, rows):
    assert db.settings.db_name.startswith("itec_test_")
    db.execute(sql.SQL("CREATE OR REPLACE FUNCTION sec.permission_catalog_pin() RETURNS text "
                       "LANGUAGE SQL STABLE AS {}").format(
        sql.Literal("SELECT '" + sync.catalog_fingerprint(rows) + "'::text")))


def add_fixture_permission(db, row):
    assert db.settings.db_name.startswith("itec_test_")
    repo = SecurityRepository(db)
    with db.atomic() as tx:
        repo.set_catalog_pin(tx, repo.catalog_pin(tx))
        repo.upsert_permission(row, ex=tx)
