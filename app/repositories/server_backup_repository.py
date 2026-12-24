"""Read-only evidence captured in the pg_dump snapshot, and explicit new drill database."""
import hashlib
import json

from psycopg import sql

from app.database import migrator


def identity(db):
    return db.fetch_one("""
        SELECT current_database() AS name, current_user AS role, current_setting('port')::int AS port,
               oid::bigint AS oid FROM pg_database WHERE datname=current_database()
    """)


def begin_snapshot(tx):
    tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    tx.execute("SET LOCAL TIME ZONE 'UTC'")
    tx.execute("SET LOCAL DateStyle = 'ISO, YMD'")
    # A large pg_dump can outlive the interactive workstation's idle timeout.
    tx.execute("SET LOCAL idle_in_transaction_session_timeout = '130min'")
    tx.execute("SET LOCAL statement_timeout = '120min'")
    return migrator.verify_runtime(tx)


def export_snapshot(tx):
    return tx.fetch_value("SELECT pg_export_snapshot()")


def evidence(tx):
    # Never export raw permission records or commercial figures to the health log.
    values = {}
    for name in ("app_users", "roles", "permissions", "user_permissions", "role_permissions"):
        values[name] = tx.fetch_value(sql.SQL("""
            SELECT encode(sha256(convert_to(coalesce(jsonb_agg(to_jsonb(t) ORDER BY id)::text, '[]'),
                                            'UTF8')), 'hex') FROM sec.{} t
        """).format(sql.Identifier(name)))
    values["ledger"] = tx.fetch_one("""
        SELECT (SELECT count(*) FROM acc.journal_entries) AS entries, count(*) AS lines,
               coalesce(sum(debit),0) AS debit, coalesce(sum(credit),0) AS credit
        FROM acc.journal_lines
    """)
    values["attachments"] = tx.fetch_one("""
        SELECT count(*) AS files, coalesce(sum(file_size),0) AS bytes FROM acc.fixed_asset_attachments
    """)
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def create_drill(db, name):
    # No IF NOT EXISTS, no overwrite, no drop. Losing a creation race must abort.
    db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
