"""Read-only preflight for a separately provisioned workstation account."""

from app.database.db import Database, Tx


def role_status(db: Database) -> dict:
    return db.fetch_one("""
        SELECT r.rolsuper AS superuser,
               (current_user <> session_user OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole
                OR r.rolreplication OR r.rolbypassrls
                OR EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
                OR EXISTS (SELECT FROM pg_database WHERE datname = current_database() AND datdba = r.oid)
                OR has_database_privilege(current_database(), 'CREATE')
                OR EXISTS (SELECT FROM pg_namespace n WHERE n.nspname IN
                    ('core','sec','acc','party','inv','sales','purch','cash','exp','public')
                    AND (n.nspowner = r.oid OR has_schema_privilege(n.oid, 'CREATE')))
               ) AS elevated
        FROM pg_roles r WHERE r.rolname = current_user
    """)


def runtime_ready(tx: Tx) -> bool:
    return tx.fetch_value("""
        -- role_status already excludes memberships. Inspect direct grant options,
        -- including column ACLs, without rejecting ordinary PUBLIC execution.
        WITH app_schemas AS (
            SELECT oid FROM pg_namespace WHERE nspname IN
                ('core','sec','acc','party','inv','sales','purch','cash','exp')
        ), app_acls(acl) AS (
            SELECT datacl FROM pg_database WHERE datname = current_database()
            UNION ALL SELECT nspacl FROM pg_namespace
                WHERE oid IN (SELECT oid FROM app_schemas) OR nspname = 'public'
            UNION ALL SELECT relacl FROM pg_class WHERE relnamespace IN (SELECT oid FROM app_schemas)
            UNION ALL SELECT a.attacl FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
                WHERE a.attacl IS NOT NULL AND NOT a.attisdropped
                  AND c.relnamespace IN (SELECT oid FROM app_schemas)
            UNION ALL SELECT proacl FROM pg_proc WHERE pronamespace IN (SELECT oid FROM app_schemas)
            UNION ALL SELECT defaclacl FROM pg_default_acl
                WHERE defaclnamespace = 0 OR defaclnamespace IN (SELECT oid FROM app_schemas)
        )
        SELECT NOT EXISTS (
            SELECT FROM app_acls CROSS JOIN LATERAL aclexplode(acl) AS privilege
            WHERE privilege.grantee = station.oid AND privilege.is_grantable)
           AND NOT EXISTS (SELECT FROM pg_proc WHERE proowner = station.oid
                            AND pronamespace IN (SELECT oid FROM app_schemas))
           AND EXISTS (SELECT FROM sec.app_users WHERE is_active AND (is_admin OR full_access))
           AND NOT EXISTS (SELECT FROM inv.stock_recompute_requests WHERE done_at IS NULL)
           AND NOT EXISTS (
               SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.oid IN (SELECT oid FROM app_schemas)
                 AND (c.relowner = station.oid
                    OR NOT has_schema_privilege(n.oid, 'USAGE')
                    OR CASE WHEN c.relkind = 'S' THEN NOT has_sequence_privilege(c.oid, 'USAGE')
                               OR NOT has_sequence_privilege(c.oid, 'SELECT')
                               OR has_sequence_privilege(c.oid, 'UPDATE')
                            WHEN c.relkind IN ('r','p') THEN NOT has_table_privilege(c.oid, 'SELECT')
                              OR has_table_privilege(c.oid, 'TRUNCATE,TRIGGER,REFERENCES')
                              OR ((n.nspname NOT IN ('core','sec') AND c.oid <> 'inv.stock_recompute_requests'::regclass
                                   OR c.oid IN ('core.currencies'::regclass, 'core.exchange_rates'::regclass,
                                      'core.fiscal_years'::regclass, 'core.fiscal_periods'::regclass,
                                      'core.document_sequences'::regclass, 'sec.user_prefs'::regclass,
                                      'sec.roles'::regclass, 'sec.app_users'::regclass,
                                      'sec.user_permissions'::regclass, 'sec.role_permissions'::regclass))
                                  AND NOT (has_table_privilege(c.oid, 'INSERT')
                                       AND has_table_privilege(c.oid, 'UPDATE')
                                       AND has_table_privilege(c.oid, 'DELETE')))
                            ELSE FALSE END))
           AND NOT EXISTS (
               SELECT FROM unnest(ARRAY['core.schema_migrations','sec.permissions',
                   'core.app_info','core.document_types','inv.stock_recompute_requests']) AS t(name)
               WHERE has_any_column_privilege(t.name, 'UPDATE,INSERT')
                  OR has_table_privilege(t.name, 'DELETE'))
           AND NOT has_any_column_privilege('sec.audit_log','UPDATE')
           AND NOT has_table_privilege('sec.audit_log','DELETE')
           AND NOT has_table_privilege('sec.user_login_logs','DELETE')
           AND has_table_privilege('core.company_settings','INSERT')
           AND has_table_privilege('core.company_settings','UPDATE')
           AND NOT has_table_privilege('core.company_settings','DELETE')
           AND NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'sec.user_login_logs'::regclass
               AND attnum > 0 AND NOT attisdropped AND attname <> 'logout_time'
               AND has_column_privilege(attrelid, attnum, 'UPDATE'))
           AND has_column_privilege('sec.user_login_logs','logout_time','UPDATE')
           AND has_table_privilege('sec.user_login_logs','INSERT')
           AND has_table_privilege('sec.audit_log','INSERT')
        FROM pg_roles AS station WHERE station.rolname = current_user
    """)
