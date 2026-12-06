-- 0062: «مرفقات الأصل» جوه «سجل الأصول الثابتة» (المرحلة 10ب — المرحلة الصغيرة «هـ»، 2026-12-06).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- ردود المستخدم (النموذج 7 «متجمّعة حسب التصنيف»):
--   * الملف نفسه **جوه القاعدة** (bytea) زي «المرفقات» في Hr GAD — أي جهاز على الشبكة يفتحه، والنسخة الاحتياطية
--     بتاخده معاها. القايمة مابتقراش ``file_data`` (بيتقري لما تفتح / تحفظ نسخة بس).
--   * حد أقصى **20 ميجا** والأنواع التسعة زي Hr GAD: pdf · jpg · jpeg · png · doc · docx · xls · xlsx · txt.
--   * لكل مرفق: عنوان + تصنيف + ملاحظات + اسم الملف الأصلي والحجم و«بصمة» المحتوى SHA-256 —
--     **نفس الملف مايتضافش مرتين على نفس الأصل** (unique — حتى لو جهازين في نفس اللحظة).
--   * الصلاحيات من صلاحيات الشاشة (من غير صلاحية جديدة): «عرض» = فتح وحفظ نسخة · «تعديل» = إضافة · «حذف» = مسح —
--     وده **حتى لو الأصل مرحّل** (بيانات إدارية مالهاش قيد). التحقق في الـ Service.
--   * الملف نفسه ثابت بعد الإضافة (عايز ملف تاني ← امسح وضيف) — العنوان والتصنيف والملاحظات بس بيتعدّلوا.
--   * مسح الأصل (المسودة اللي ماخدتش رقم) بيمسح مرفقاته معاه.

CREATE TABLE acc.fixed_asset_attachments (
    id             integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    asset_id       integer        NOT NULL REFERENCES acc.fixed_assets (id) ON DELETE CASCADE,
    title          varchar(150)   NOT NULL,
    -- invoice فاتورة الشراء · warranty ضمان · license رخصة / ترخيص · contract عقد / صيانة · photo صورة ·
    -- catalog كتالوج · other أخرى
    category       varchar(10)    NOT NULL DEFAULT 'other',
    file_name      varchar(255)   NOT NULL,                 -- اسم الملف الأصلي (من غير المسار)
    file_ext       varchar(5)     NOT NULL,                 -- بحروف صغيرة ومن غير النقطة
    mime_type      varchar(120),
    file_size      integer        NOT NULL,                 -- بالبايت
    file_hash      char(64)       NOT NULL,                 -- SHA-256 للمحتوى (hex)
    file_data      bytea          NOT NULL,
    notes          varchar(500),
    created_by     integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at     timestamptz    NOT NULL DEFAULT now(),
    updated_by     integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    updated_at     timestamptz    NOT NULL DEFAULT now(),
    row_version    integer        NOT NULL DEFAULT 1 CONSTRAINT fixed_asset_attachments_row_version_chk CHECK (row_version > 0),
    CONSTRAINT fixed_asset_attachments_title_chk CHECK (btrim(title) <> ''),
    CONSTRAINT fixed_asset_attachments_category_chk
        CHECK (category IN ('invoice', 'warranty', 'license', 'contract', 'photo', 'catalog', 'other')),
    CONSTRAINT fixed_asset_attachments_name_chk CHECK (btrim(file_name) <> ''),
    CONSTRAINT fixed_asset_attachments_ext_chk
        CHECK (file_ext IN ('pdf', 'jpg', 'jpeg', 'png', 'doc', 'docx', 'xls', 'xlsx', 'txt')),
    CONSTRAINT fixed_asset_attachments_size_chk CHECK (file_size > 0 AND file_size <= 20971520),
    CONSTRAINT fixed_asset_attachments_data_chk CHECK (octet_length(file_data) = file_size),
    CONSTRAINT fixed_asset_attachments_hash_chk CHECK (file_hash ~ '^[0-9a-f]{64}$'),
    -- نفس الملف مرتين على نفس الأصل ممنوع — والـ index ده نفسه بيخدم الـ FK على asset_id (العمود الأول).
    CONSTRAINT fixed_asset_attachments_hash_unique UNIQUE (asset_id, file_hash)
);
COMMENT ON TABLE acc.fixed_asset_attachments IS
    'مرفقات الأصل الثابت (الملف نفسه جوه القاعدة bytea — حد أقصى 20 ميجا) — سكريبت 0062';
COMMENT ON COLUMN acc.fixed_asset_attachments.file_hash IS 'SHA-256 للمحتوى: نفس الملف مايتضافش مرتين على نفس الأصل';

-- الملفات (pdf / صور / office) مضغوطة أصلاً — من غير محاولة ضغط تانية (أسرع في الكتابة والقراية).
ALTER TABLE acc.fixed_asset_attachments ALTER COLUMN file_data SET STORAGE EXTERNAL;

CREATE INDEX fixed_asset_attachments_created_by_idx ON acc.fixed_asset_attachments (created_by);
CREATE INDEX fixed_asset_attachments_updated_by_idx ON acc.fixed_asset_attachments (updated_by)
    WHERE updated_by IS NOT NULL;

-- الملف نفسه ثابت بعد الإضافة · updated_at بيتحدّث لوحده.
CREATE FUNCTION acc.fixed_asset_attachments_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.asset_id <> OLD.asset_id THEN
        RAISE EXCEPTION 'المرفق مايتنقلش لأصل تاني — امسحه وضيفه على الأصل التاني.';
    END IF;
    IF (NEW.file_name, NEW.file_ext, NEW.file_size, NEW.file_hash) IS DISTINCT FROM
       (OLD.file_name, OLD.file_ext, OLD.file_size, OLD.file_hash) THEN
        -- (file_data نفسه مش بيتقارن هنا عشان مايتقريش 20 ميجا مع كل تعديل للعنوان — الـ Repository عمره ما
        -- بيكتبه في UPDATE، وأي تغيير فيه لازم يغيّر الحجم أو البصمة.)
        RAISE EXCEPTION 'الملف نفسه مايتغيّرش بعد الإضافة — امسح المرفق وضيف الملف الجديد.';
    END IF;
    NEW.created_by := OLD.created_by;
    NEW.created_at := OLD.created_at;
    NEW.updated_at := now();
    RETURN NEW;
END $$;

CREATE TRIGGER fixed_asset_attachments_guard_trg BEFORE UPDATE ON acc.fixed_asset_attachments
    FOR EACH ROW EXECUTE FUNCTION acc.fixed_asset_attachments_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON acc.fixed_asset_attachments
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();
