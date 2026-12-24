-- Fence pre-handshake writers, including an old workstation already past startup.
-- For a registry change, replace only the pin in a NEW numbered migration.
CREATE FUNCTION sec.permission_catalog_pin() RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT '2042093120772cdac8ce2da93c8b3720bbb8199f1045cec1abacb39a2fa2c3a7'::text
$$;

CREATE FUNCTION sec.guard_permission_catalog() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') OR
       NULLIF(current_setting('itec.catalog_pin', true), '') IS DISTINCT FROM sec.permission_catalog_pin() THEN
        RAISE EXCEPTION 'نسخة البرنامج غير متوافقة مع دليل الصلاحيات. حدّث البرنامج على كل الأجهزة.';
    END IF;
    RETURN NULL;
END
$$;

CREATE TRIGGER permission_catalog_fence
BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON sec.permissions
FOR EACH STATEMENT EXECUTE FUNCTION sec.guard_permission_catalog();
