-- 0061: نافذة «📂 الفئات» جوه «سجل الأصول الثابتة» (المرحلة 10ب — المرحلة الصغيرة «د»، 2026-12-06).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- الفئة الجديدة «زي أنواع المصروفات» (0025): حساب الأصل **حساب موجود** (فرعي نشط من «الأصول غير المتداولة» مدين)
-- **أو حساب جديد** باسم الفئة تحت 12 · ونفس الكلام لمجمع الإهلاك (موجود أو جديد تحت 1209 دائن) · مصروف الإهلاك
-- افتراضي = المفتاح depr_exp ويتغيّر.
--   * owns_asset_account / owns_accum_account = الحساب اتعمل مع الفئة (بيتمسح معاها لو مفيش عليه حاجة، واسمه
--     بيتغيّر مع اسمها) — الفئات الأربعة الجاهزة من 0060 حساباتها «موجودة» (false).
--   * **حساب الأصل والمجمع ثابتين لما الفئة يبقى عليها أصول** (القيود اتعملت عليهم) — مصروف الإهلاك بيتغيّر.
--   * الاسم مايتكررش (من غير فرق المسافات الزيادة).

ALTER TABLE acc.asset_categories
    ADD COLUMN owns_asset_account boolean NOT NULL DEFAULT false,
    ADD COLUMN owns_accum_account boolean NOT NULL DEFAULT false;
COMMENT ON COLUMN acc.asset_categories.owns_asset_account IS 'حساب الأصل اتعمل مع الفئة (بيتمسح معاها واسمه بيتغيّر معاها)';
COMMENT ON COLUMN acc.asset_categories.owns_accum_account IS 'حساب المجمع اتعمل مع الفئة (بيتمسح معاها واسمه بيتغيّر معاها)';

-- جهازين بيضيفوا «سيارات» و«سيارات » في نفس اللحظة ← واحد بس يعدّي.
CREATE UNIQUE INDEX asset_categories_name_ci_unique ON acc.asset_categories (lower(btrim(name_ar)));

-- نفس حماية 0060 + الحسابات ثابتة لو الفئة عليها أصول + «اتعمل مع الفئة» مايتحوّلش لـ true بعد الإضافة.
CREATE OR REPLACE FUNCTION acc.asset_categories_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    a  record;
    n  integer;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.seq <> OLD.seq THEN
            RAISE EXCEPTION 'كود الفئة ثابت.';
        END IF;
        IF (NEW.owns_asset_account AND NOT OLD.owns_asset_account)
           OR (NEW.owns_accum_account AND NOT OLD.owns_accum_account) THEN
            RAISE EXCEPTION 'الحساب اللي «اتعمل مع الفئة» بيتحدد وقت الإضافة بس.';
        END IF;
        IF NEW.asset_account_id <> OLD.asset_account_id OR NEW.accum_account_id <> OLD.accum_account_id THEN
            SELECT count(*) INTO n FROM acc.fixed_assets WHERE category_id = OLD.id;
            IF n > 0 THEN
                RAISE EXCEPTION 'الفئة «% %» عليها % أصل — حساب الأصل ومجمع الإهلاك بتوعها ثابتين.',
                    OLD.code, OLD.name_ar, n;
            END IF;
        END IF;
    END IF;
    IF TG_OP = 'INSERT' OR NEW.asset_account_id <> OLD.asset_account_id THEN
        SELECT code, name_ar, is_leaf, is_active, account_type, classification, nature INTO a
          FROM acc.accounts WHERE id = NEW.asset_account_id FOR SHARE;
        IF a IS NULL OR NOT a.is_leaf OR NOT a.is_active OR a.account_type <> 'asset'
           OR a.classification <> 'noncurrent' OR a.nature <> 'dr' THEN
            RAISE EXCEPTION 'حساب الأصل لازم يبقى حساب فرعي نشط من «الأصول غير المتداولة» وطبيعته مدين%.',
                CASE WHEN a IS NULL THEN '' ELSE ' («' || a.code || ' ' || a.name_ar || '» مش كده)' END;
        END IF;
    END IF;
    IF TG_OP = 'INSERT' OR NEW.accum_account_id <> OLD.accum_account_id THEN
        SELECT code, name_ar, is_leaf, is_active, account_type, nature INTO a
          FROM acc.accounts WHERE id = NEW.accum_account_id FOR SHARE;
        IF a IS NULL OR NOT a.is_leaf OR NOT a.is_active OR a.account_type <> 'asset' OR a.nature <> 'cr' THEN
            RAISE EXCEPTION 'حساب مجمع الإهلاك لازم يبقى حساب فرعي نشط من الأصول وطبيعته دائن%.',
                CASE WHEN a IS NULL THEN '' ELSE ' («' || a.code || ' ' || a.name_ar || '» مش كده)' END;
        END IF;
    END IF;
    IF TG_OP = 'INSERT' OR NEW.expense_account_id <> OLD.expense_account_id THEN
        SELECT code, name_ar, is_leaf, is_active, account_type INTO a
          FROM acc.accounts WHERE id = NEW.expense_account_id FOR SHARE;
        IF a IS NULL OR NOT a.is_leaf OR NOT a.is_active OR a.account_type <> 'expense' THEN
            RAISE EXCEPTION 'حساب مصروف الإهلاك لازم يبقى حساب مصروفات فرعي نشط%.',
                CASE WHEN a IS NULL THEN '' ELSE ' («' || a.code || ' ' || a.name_ar || '» مش كده)' END;
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        NEW.updated_at := now();
    END IF;
    RETURN NEW;
END $$;

-- بعد تغيير الاسم: الحساب اللي اتعمل مع الفئة اسمه بيتغيّر معاها (لو لسه بنفس الاسم القديم ومفيش فئة تانية عليه)
-- — زي acc.expense_types_sync_account في 0025. المجمع اسمه «مجمع إهلاك <الفئة>».
CREATE FUNCTION acc.asset_categories_sync_accounts() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.name_ar IS DISTINCT FROM OLD.name_ar THEN
        IF NEW.owns_asset_account THEN
            UPDATE acc.accounts SET name_ar = NEW.name_ar
             WHERE id = NEW.asset_account_id AND name_ar = OLD.name_ar
               AND NOT EXISTS (SELECT 1 FROM acc.asset_categories c
                                WHERE c.asset_account_id = NEW.asset_account_id AND c.id <> NEW.id);
        END IF;
        IF NEW.owns_accum_account THEN
            UPDATE acc.accounts SET name_ar = left('مجمع إهلاك ' || NEW.name_ar, 120)
             WHERE id = NEW.accum_account_id AND name_ar = left('مجمع إهلاك ' || OLD.name_ar, 120)
               AND NOT EXISTS (SELECT 1 FROM acc.asset_categories c
                                WHERE c.accum_account_id = NEW.accum_account_id AND c.id <> NEW.id);
        END IF;
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER asset_categories_sync_accounts_trg
    AFTER UPDATE ON acc.asset_categories
    FOR EACH ROW EXECUTE FUNCTION acc.asset_categories_sync_accounts();
