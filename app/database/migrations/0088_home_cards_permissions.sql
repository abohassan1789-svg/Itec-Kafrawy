-- كروت الأرصدة في الواجهة الرئيسية (2026-12-26): 3 صلاحيات «عرض» جديدة في قسم «الرئيسية».
-- بصمة دليل الصلاحيات بس (زي 0079) — الصفوف بتتكتب من المزامنة، ومفيش منح بتتغيّر.
CREATE OR REPLACE FUNCTION sec.permission_catalog_pin() RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT '401758c6143024139282b5b19c697b611bf8efa503e32de7fe5d00a0cb9a5e5d'::text
$$;
