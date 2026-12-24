-- DBA only, psql -X -v runtime_role=... -f deploy/runtime_role.sql
-- New role only. No password and no LOGIN until the DBA enables it separately.
\set ON_ERROR_STOP on
BEGIN;
SELECT current_database() AS runtime_db \gset
CREATE ROLE :"runtime_role" NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
GRANT CONNECT ON DATABASE :"runtime_db" TO :"runtime_role";
GRANT USAGE ON SCHEMA core, sec, acc, party, inv, sales, purch, cash, exp TO :"runtime_role";
GRANT EXECUTE ON FUNCTION sec.permission_catalog_pin() TO :"runtime_role";
GRANT SELECT ON ALL TABLES IN SCHEMA core, sec, acc, party, inv, sales, purch, cash, exp TO :"runtime_role";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA core, sec, acc, party, inv, sales, purch, cash, exp TO :"runtime_role";
GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA acc, party, inv, sales, purch, cash, exp TO :"runtime_role";
REVOKE INSERT, UPDATE, DELETE ON inv.stock_recompute_requests FROM :"runtime_role";
GRANT INSERT, UPDATE, DELETE ON core.currencies, core.exchange_rates, core.fiscal_years,
    core.fiscal_periods, core.document_sequences, sec.user_prefs, sec.roles, sec.app_users,
    sec.user_permissions, sec.role_permissions TO :"runtime_role";
GRANT INSERT, UPDATE ON core.company_settings TO :"runtime_role";
GRANT INSERT ON sec.user_login_logs, sec.audit_log TO :"runtime_role";
GRANT UPDATE (logout_time) ON sec.user_login_logs TO :"runtime_role";
COMMIT;
