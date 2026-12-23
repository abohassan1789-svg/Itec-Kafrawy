-- 0076: ربط أمر التوريد بمهندس المبيعات (المرحلة 12ب — البند 3).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-23):
--   * المهندس بيتختار من ``party.sales_engineers`` بدل الكتابة بالإيد، والموقوف مايتختارش في أمر جديد.
--   * النسبة % وأساسها على أمر التوريد **بس**: إجمالي الإيرادات (الافتراضي) أو صافي الربح.
--   * الأسماء المكتوبة بالإيد بتتحوّل لمهندسين لوحدها، و«أحمد» و«احمد» واحد.
--
-- ``sales_engineer`` (النص) فاضل **نسخة من اسم المهندس** والقاعدة هي اللي بتكتبها: تقرير الربحية والداشبورد لسه بيقروه
-- (تحويلهم في البند 4) ← نفس الأرقام قبل السكريبت وبعده.

-- ---------------------------------------------------------------------------
-- 1) الأعمدة
-- ---------------------------------------------------------------------------
ALTER TABLE acc.projects
    ADD COLUMN engineer_id        integer      REFERENCES party.sales_engineers (id) ON DELETE RESTRICT,
    ADD COLUMN commission_percent numeric(5,2) NOT NULL DEFAULT 0,             -- 0 = لسه ماتحددتش
    ADD COLUMN commission_basis   varchar(10)  NOT NULL DEFAULT 'revenue',     -- revenue إجمالي الإيرادات · profit صافي الربح
    ADD CONSTRAINT projects_commission_percent_chk CHECK (commission_percent BETWEEN 0 AND 100),
    ADD CONSTRAINT projects_commission_basis_chk CHECK (commission_basis IN ('revenue', 'profit')),
    ADD CONSTRAINT projects_commission_engineer_chk CHECK (engineer_id IS NOT NULL OR commission_percent = 0);
COMMENT ON COLUMN acc.projects.engineer_id IS 'مهندس المبيعات (اختياري)';
COMMENT ON COLUMN acc.projects.commission_percent IS 'نسبة مهندس المبيعات % — صفر = لسه ماتحددتش';
COMMENT ON COLUMN acc.projects.commission_basis IS 'النسبة محسوبة على: revenue إجمالي الإيرادات · profit صافي الربح';
COMMENT ON COLUMN acc.projects.sales_engineer IS 'نسخة من اسم المهندس (engineer_id) — القاعدة بتكتبها';

-- ---------------------------------------------------------------------------
-- 2) الأسماء المكتوبة بالإيد ← مهندسين (بآخر كتابة للاسم — نفس اسمه في تقرير الربحية)، واللي متسجل قبل كده بيتربط بيه
-- ---------------------------------------------------------------------------
INSERT INTO party.sales_engineers (seq, name_ar)
SELECT (SELECT coalesce(max(seq), 0) FROM party.sales_engineers) + row_number() OVER (ORDER BY t.first_id), t.name
  FROM (SELECT min(p.id) AS first_id, (array_agg(left(btrim(p.sales_engineer), 200) ORDER BY p.id DESC))[1] AS name,
               lower(btrim(translate(left(btrim(p.sales_engineer), 200), 'أإآ', 'ااا'))) AS name_key
          FROM acc.projects p
         WHERE p.sales_engineer IS NOT NULL
         GROUP BY 3) t
 WHERE NOT EXISTS (SELECT 1 FROM party.sales_engineers e
                    WHERE lower(btrim(translate(e.name_ar, 'أإآ', 'ااا'))) = t.name_key);

UPDATE acc.projects p
   SET engineer_id = e.id, sales_engineer = e.name_ar
  FROM party.sales_engineers e
 WHERE p.sales_engineer IS NOT NULL
   AND lower(btrim(translate(e.name_ar, 'أإآ', 'ااا'))) = lower(btrim(translate(left(btrim(p.sales_engineer), 200), 'أإآ', 'ااا')));

CREATE INDEX projects_engineer_idx ON acc.projects (engineer_id) WHERE engineer_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 3) الحماية (بعد التحويل: المهندس الموقوف بيفضل على أوامره القديمة) ونسخة الاسم
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.projects_engineer_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    e party.sales_engineers%ROWTYPE;
BEGIN
    IF NEW.engineer_id IS NULL THEN
        IF TG_OP = 'UPDATE' AND OLD.engineer_id IS NOT NULL THEN
            NEW.sales_engineer := NULL;
        END IF;
    ELSIF TG_OP = 'INSERT' OR NEW.engineer_id IS DISTINCT FROM OLD.engineer_id THEN
        -- FOR SHARE: لو جهاز تاني بيوقفه أو بيمسحه أو بيغيّر اسمه في نفس اللحظة يستنى.
        SELECT * INTO e FROM party.sales_engineers WHERE id = NEW.engineer_id FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'مهندس المبيعات مش موجود (ممكن يكون اتمسح).';
        END IF;
        IF NOT e.is_active THEN
            RAISE EXCEPTION 'مهندس المبيعات «%» موقوف — مينفعش تختاره لأمر توريد.', e.name_ar;
        END IF;
        NEW.sales_engineer := e.name_ar;
    ELSIF NEW.sales_engineer IS DISTINCT FROM OLD.sales_engineer THEN
        SELECT name_ar INTO NEW.sales_engineer FROM party.sales_engineers WHERE id = NEW.engineer_id;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER projects_engineer_trg
    BEFORE INSERT OR UPDATE OF engineer_id, sales_engineer ON acc.projects
    FOR EACH ROW EXECUTE FUNCTION acc.projects_engineer_guard();

CREATE FUNCTION party.sales_engineers_rename() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE acc.projects SET sales_engineer = NEW.name_ar WHERE engineer_id = NEW.id;
    RETURN NULL;
END $$;
CREATE TRIGGER sales_engineers_rename_trg
    AFTER UPDATE OF name_ar ON party.sales_engineers
    FOR EACH ROW WHEN (NEW.name_ar IS DISTINCT FROM OLD.name_ar)
    EXECUTE FUNCTION party.sales_engineers_rename();

-- ---------------------------------------------------------------------------
-- 4) إحصائيات عمود المهندس (0075): من غيرها القاعدة بتفتكر إن كل السطور عليها مهندسين، فأرصدتهم بتمشي على كل القيود
-- ---------------------------------------------------------------------------
ANALYZE acc.journal_lines (engineer_id);
ANALYZE acc.projects;
