-- 0060: «سجل الأصول الثابتة» (المرحلة 10ب — أول بند، النموذج 1 «فورم بعرض الشاشة + 🔍 بحث منبثق»، اختيار المستخدم
-- 2026-12-06 — mockups/phase10b/01_fixed_assets.html). ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-06):
--   * **الفئة** = حساب أصل فرعي (زي «أنواع المصروفات») + **مجمع إهلاك لكل فئة** (1209 بيتفرّع) + **مصروف الإهلاك**
--     حساب جديد «إهلاك الأصول الثابتة» تحت 52 + العمر وطريقة الإهلاك الافتراضيين.
--   * **طرق الإضافة**: شراء نقدي (خزنة / بنك) · شراء آجل على مورد (**الأصل نفسه بيترحّل على المورد** — من غير فاتورة
--     مشتريات) · **أصل قديم**: قيد افتتاحي من الشاشة دي — **أو** تشيك بوكس «رصيده متسجّل في الأرصدة الافتتاحية»
--     (من غير قيد، والبرنامج بيقارن مجموع أصول الفئة برصيد حسابها). «إما ده أو ده».
--   * **الإهلاك يبدأ من شهر «بداية الإهلاك» كامل** (ممكن يتغيّر بعدين لو العميل طلب — الحساب في الـ Service بس).
--   * **طريقتين للإهلاك**: قسط ثابت · **قسط متناقص** (نسبة ثابتة في السنة من القيمة الدفترية).
--   * العمر بالسنين (والنسبة بتتحسب) · **التعديل بعد الترحيل بصلاحية** (البيانات الإدارية بس — المالية بإلغاء ترحيل).
--   * المسؤول عنه من الموظفين · **من غير أمر توريد ولا مركز تكلفة** · ض.ق.م تشيك بوكس · مرفقات للأصل (مرحلة لوحدها).
--   * **بيع / استبعاد الأصول** = شاشة لوحدها بعدين (اتضافت للخطة).
-- الكود `AST-001` (مع أول حفظ — البرنامج بيكتب المسلسل) · رقم القيد `FA-2026-00001` (أول ترحيل — القاعدة بتصرفه).
-- القيد (محرك الترحيل): مدين حساب الفئة [+ ض.ق.م مدخلات] / دائن الخزنة أو البنك أو المورد (ببُعده) —
--   والأصل القديم: مدين حساب الفئة / دائن مجمع إهلاك الفئة (المجمع لحد أول سنة) + 34 أرصدة افتتاحية.

-- ---------------------------------------------------------------------------
-- 1) الحسابات: 1203 أثاث · 1204 عدد وأجهزة قياس · «إهلاك الأصول الثابتة» أول كود فاضي تحت 52 (5210 محجوز لـ «بضاعة
--    المخزن الوهمي» من 0046 ← 5211 في الدليل الجاهز) · 1209 بيتفرّع لمجمع لكل فئة
--    (كله «لو الأب موجود والكود فاضي» — زي 0025؛ لو حاجة ناقصة الفئة بتاخد اللي موجود).
-- ---------------------------------------------------------------------------
-- التفريع بينقل المفتاح الافتراضي «depr» على «— عام» — تجهيز مش تعديل من حد (الإصدار بيفضل 1 — زي 0012).
ALTER TABLE acc.default_accounts DISABLE TRIGGER zz_row_version_trg;
DO $$
DECLARE
    r       record;
    depr    acc.accounts%ROWTYPE;
    nxt     integer;
BEGIN
    FOR r IN
        SELECT * FROM (VALUES
         ('1203', 'أثاث ومفروشات',        'Furniture & Fixtures',          '12', 'asset',   'dr', 'noncurrent',    'inv'),
         ('1204', 'عدد وأجهزة قياس',      'Tools & Measuring Equipment',   '12', 'asset',   'dr', 'noncurrent',    'inv')
        ) AS t (code, name_ar, name_en, parent_code, account_type, nature, classification, cash_flow)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = r.code)
           AND EXISTS (SELECT 1 FROM acc.accounts WHERE code = r.parent_code AND NOT is_leaf AND is_active
                                                     AND account_type = r.account_type) THEN
            INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                      cash_flow, is_system, is_active)
            VALUES (r.code, r.name_ar, r.name_en, (SELECT id FROM acc.accounts WHERE code = r.parent_code), true,
                    r.account_type, r.nature, r.classification, r.cash_flow, false, true);
        END IF;
    END LOOP;

    -- مصروف الإهلاك: أول كود فاضي تحت 52 (زي «بضاعة المخزن الوهمي» في 0046).
    SELECT * INTO depr FROM acc.accounts WHERE code = '52' AND NOT is_leaf AND is_active AND account_type = 'expense';
    IF FOUND AND NOT EXISTS (SELECT 1 FROM acc.accounts WHERE parent_id = depr.id AND name_ar = 'إهلاك الأصول الثابتة') THEN
        SELECT coalesce(max(right(code, 2)::integer), 0) + 1 INTO nxt
          FROM acc.accounts WHERE parent_id = depr.id AND code ~ '^52[0-9]{2}$';
        IF nxt <= 99 THEN
            INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                      cash_flow, is_system, is_active)
            VALUES ('52' || lpad(nxt::text, 2, '0'), 'إهلاك الأصول الثابتة', 'Depreciation Expense', depr.id, true,
                    'expense', 'dr', 'operating_exp', 'op', false, true);
        END IF;
    END IF;

    -- 1209 «مجمع الإهلاك» فرعي ← بيتفرّع (قرار المستخدم: «— عام» مع كل تفريع، فالـ 120901 بياخد الدور والرصيد القديم)
    -- وتحته مجمع لكل فئة.
    SELECT * INTO depr FROM acc.accounts WHERE code = '1209';
    IF FOUND AND depr.is_leaf AND depr.is_active AND depr.level < 5 THEN
        PERFORM acc.split_account(depr.id);
    END IF;
    IF EXISTS (SELECT 1 FROM acc.accounts WHERE code = '1209' AND NOT is_leaf AND is_active) THEN
        FOR r IN
            SELECT * FROM (VALUES
             ('120902', 'مجمع إهلاك الأجهزة والحاسبات', 'Acc. Depreciation — Computers'),
             ('120903', 'مجمع إهلاك السيارات',          'Acc. Depreciation — Vehicles'),
             ('120904', 'مجمع إهلاك الأثاث',            'Acc. Depreciation — Furniture'),
             ('120905', 'مجمع إهلاك العدد والأجهزة',    'Acc. Depreciation — Tools')
            ) AS t (code, name_ar, name_en)
        LOOP
            IF NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = r.code) THEN
                INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature,
                                          classification, cash_flow, is_system, is_active)
                VALUES (r.code, r.name_ar, r.name_en, (SELECT id FROM acc.accounts WHERE code = '1209'), true,
                        'asset', 'cr', 'noncurrent', 'op', false, true);
            END IF;
        END LOOP;
    END IF;
END $$;
ALTER TABLE acc.default_accounts ENABLE TRIGGER zz_row_version_trg;

-- الحساب الافتراضي لمصروف الإهلاك (الفئة الجديدة بتاخده).
INSERT INTO acc.default_accounts (key, group_code, name_ar, account_type, role_code, used_in, sort_order, account_id)
VALUES ('depr_exp', 'close', 'مصروف الإهلاك', 'expense', NULL, 'فئات الأصول · قيد الإهلاك (10ب)',
        (SELECT max(sort_order) + 1 FROM acc.default_accounts),
        (SELECT a.id FROM acc.accounts a JOIN acc.accounts p ON p.id = a.parent_id AND p.code = '52'
          WHERE a.name_ar = 'إهلاك الأصول الثابتة' AND a.is_leaf));

-- ---------------------------------------------------------------------------
-- 2) الترقيم + نوع المستند + قواعد الترحيل
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('fixed_asset', 'إضافة أصل ثابت', 'FA', 5);

INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('fixed_asset', 'إضافة أصل ثابت', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));

INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('fixed_asset', 'asset',    'الأصل الثابت',     'dr', 'given',        NULL,      NULL, NULL,       1),
    ('fixed_asset', 'vat',      'ض.ق.م مدخلات',     'dr', 'tax_purchase', 'vat_in',  NULL, NULL,       2),
    ('fixed_asset', 'cash',     'الخزينة',          'cr', 'treasury',     NULL,      NULL, NULL,       3),
    ('fixed_asset', 'bank',     'البنك',            'cr', 'bank',         NULL,      NULL, NULL,       4),
    ('fixed_asset', 'supplier', 'المورد',           'cr', 'party',        NULL,      NULL, 'supplier', 5),
    ('fixed_asset', 'accum',    'مجمع الإهلاك',     'cr', 'given',        NULL,      NULL, NULL,       6),
    ('fixed_asset', 'opening',  'أرصدة افتتاحية',   'cr', 'default',      'opening', NULL, NULL,       7);

-- ---------------------------------------------------------------------------
-- 3) فئات الأصول
-- ---------------------------------------------------------------------------
CREATE TABLE acc.asset_categories (
    id                    integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    seq                   integer        NOT NULL,
    code                  varchar(20)    GENERATED ALWAYS AS
                              ('FAC-' || CASE WHEN seq < 100 THEN lpad(seq::text, 2, '0') ELSE seq::text END) STORED,
    name_ar               varchar(120)   NOT NULL,
    asset_account_id      integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    accum_account_id      integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    expense_account_id    integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    default_life_years    numeric(5,2)   NOT NULL,
    default_method        varchar(10)    NOT NULL DEFAULT 'straight',
    is_active             boolean        NOT NULL DEFAULT true,
    created_at            timestamptz    NOT NULL DEFAULT now(),
    updated_at            timestamptz    NOT NULL DEFAULT now(),
    row_version           integer        NOT NULL DEFAULT 1 CONSTRAINT asset_categories_row_version_chk CHECK (row_version > 0),
    CONSTRAINT asset_categories_seq_unique UNIQUE (seq),
    CONSTRAINT asset_categories_seq_chk CHECK (seq > 0),
    CONSTRAINT asset_categories_name_unique UNIQUE (name_ar),
    CONSTRAINT asset_categories_name_chk CHECK (btrim(name_ar) <> ''),
    CONSTRAINT asset_categories_life_chk CHECK (default_life_years > 0 AND default_life_years <= 100),
    CONSTRAINT asset_categories_method_chk CHECK (default_method IN ('straight', 'declining')),
    CONSTRAINT asset_categories_accounts_chk CHECK (asset_account_id <> accum_account_id)
);
CREATE INDEX asset_categories_asset_account_idx ON acc.asset_categories (asset_account_id);
CREATE INDEX asset_categories_accum_account_idx ON acc.asset_categories (accum_account_id);
CREATE INDEX asset_categories_expense_account_idx ON acc.asset_categories (expense_account_id);
COMMENT ON TABLE acc.asset_categories IS
    'فئات الأصول الثابتة: حساب الأصل (فرعي تحت الأصول غير المتداولة) + مجمع إهلاكه + حساب مصروف الإهلاك + العمر '
    'وطريقة الإهلاك الافتراضيين · الكود FAC-01 من المسلسل';

-- الحسابات التلاتة: فرعية نشطة — الأصل «أصول غير متداولة» مدين · المجمع «أصول» دائن · المصروف «مصروفات».
CREATE FUNCTION acc.asset_categories_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    a  record;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.seq <> OLD.seq THEN
        RAISE EXCEPTION 'كود الفئة ثابت.';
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

CREATE TRIGGER asset_categories_guard_trg BEFORE INSERT OR UPDATE ON acc.asset_categories
    FOR EACH ROW EXECUTE FUNCTION acc.asset_categories_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON acc.asset_categories
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();

-- الفئات الأربعة (اللي حساباتها موجودة بس).
INSERT INTO acc.asset_categories (seq, name_ar, asset_account_id, accum_account_id, expense_account_id,
                                  default_life_years)
SELECT t.seq, t.name_ar, a.id, d.id, e.id, t.life
  FROM (VALUES (1, 'أجهزة وحاسبات',   '1201', '120902', 3),
               (2, 'سيارات',          '1202', '120903', 5),
               (3, 'أثاث ومفروشات',   '1203', '120904', 10),
               (4, 'عدد وأجهزة قياس', '1204', '120905', 5)) AS t (seq, name_ar, asset_code, accum_code, life)
  JOIN acc.accounts a ON a.code = t.asset_code AND a.is_leaf AND a.is_active
  JOIN acc.accounts d ON d.code = t.accum_code AND d.is_leaf AND d.is_active
  JOIN acc.accounts e ON e.name_ar = 'إهلاك الأصول الثابتة' AND e.is_leaf AND e.is_active
                     AND e.parent_id = (SELECT id FROM acc.accounts WHERE code = '52');

-- ---------------------------------------------------------------------------
-- 4) الأصول
-- ---------------------------------------------------------------------------
CREATE TABLE acc.fixed_assets (
    id                     integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    seq                    integer        NOT NULL,
    code                   varchar(20)    GENERATED ALWAYS AS
                               ('AST-' || CASE WHEN seq < 1000 THEN lpad(seq::text, 3, '0') ELSE seq::text END) STORED,
    name_ar                varchar(150)   NOT NULL,
    category_id            integer        NOT NULL REFERENCES acc.asset_categories (id) ON DELETE RESTRICT,
    -- الإضافة: cash شراء نقدي · credit شراء آجل على مورد · opening أصل قديم (قبل أول سنة في البرنامج).
    acquisition_kind       varchar(10)    NOT NULL,
    opening_registered     boolean        NOT NULL DEFAULT false,   -- القديم: رصيده متسجّل في الأرصدة الافتتاحية (من غير قيد)
    purchase_date          date           NOT NULL,
    depreciation_start     date           NOT NULL,
    entry_date             date           NOT NULL,                 -- تاريخ قيد الإضافة (الـ trigger بيحطه)
    fiscal_year_id         integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    cost                   numeric(18,2)  NOT NULL,                 -- التكلفة قبل الضريبة (بالجنيه)
    salvage_value          numeric(18,2)  NOT NULL DEFAULT 0,       -- قيمة الخردة
    life_years             numeric(5,2)   NOT NULL,                 -- العمر الإنتاجي (الشهور = العمر × 12 مقرّبة)
    method                 varchar(10)    NOT NULL DEFAULT 'straight',   -- straight قسط ثابت · declining متناقص
    declining_rate         numeric(7,4),                            -- المتناقص: النسبة في السنة من القيمة الدفترية
    opening_accum          numeric(18,2)  NOT NULL DEFAULT 0,       -- القديم: المجمع لحد أول سنة في البرنامج
    source_kind            varchar(10),                             -- النقدي: treasury · bank
    treasury_id            integer        REFERENCES cash.treasuries (id) ON DELETE RESTRICT,
    bank_account_id        integer        REFERENCES cash.bank_accounts (id) ON DELETE RESTRICT,
    supplier_id            integer        REFERENCES party.suppliers (id) ON DELETE RESTRICT,
    tax_code_id            integer        REFERENCES acc.tax_codes (id) ON DELETE RESTRICT,   -- «عليه ض.ق.م» (اختياري)
    vat_rate               numeric(7,4)   NOT NULL DEFAULT 0,
    vat_amount             numeric(18,2)  NOT NULL DEFAULT 0,
    total_amount           numeric(18,2)  NOT NULL,                 -- التكلفة + الضريبة (اللي اتدفع / على المورد)
    entry_no               varchar(30),                             -- FA-2026-00001 (من أول ترحيل)
    -- البيانات الإدارية (بتتعدّل بعد الترحيل بصلاحية):
    custodian_employee_id  integer        REFERENCES party.employees (id) ON DELETE RESTRICT,
    location               varchar(150),
    serial_no              varchar(60),
    invoice_ref            varchar(40),
    notes                  varchar(500),
    depreciation_frozen    boolean        NOT NULL DEFAULT false,   -- إيقاف الإهلاك مؤقتاً
    status                 varchar(10)    NOT NULL DEFAULT 'draft',
    created_by             integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    posted_at              timestamptz,
    posted_by              integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at             timestamptz    NOT NULL DEFAULT now(),
    updated_at             timestamptz    NOT NULL DEFAULT now(),
    row_version            integer        NOT NULL DEFAULT 1 CONSTRAINT fixed_assets_row_version_chk CHECK (row_version > 0),
    CONSTRAINT fixed_assets_seq_unique UNIQUE (seq),
    CONSTRAINT fixed_assets_seq_chk CHECK (seq > 0),
    CONSTRAINT fixed_assets_entry_no_unique UNIQUE (entry_no),
    CONSTRAINT fixed_assets_name_chk CHECK (btrim(name_ar) <> ''),
    CONSTRAINT fixed_assets_kind_chk CHECK (acquisition_kind IN ('cash', 'credit', 'opening')),
    CONSTRAINT fixed_assets_status_chk CHECK (status IN ('draft', 'posted')),
    CONSTRAINT fixed_assets_dates_chk CHECK (depreciation_start >= purchase_date),
    CONSTRAINT fixed_assets_cost_chk CHECK (cost > 0 AND salvage_value >= 0 AND salvage_value < cost),
    CONSTRAINT fixed_assets_life_chk CHECK (life_years > 0 AND life_years <= 100 AND round(life_years * 12) >= 1),
    CONSTRAINT fixed_assets_method_chk CHECK (
        (method = 'straight' AND declining_rate IS NULL)
        OR (method = 'declining' AND declining_rate IS NOT NULL AND declining_rate > 0 AND declining_rate <= 100)),
    CONSTRAINT fixed_assets_opening_chk CHECK (
        (acquisition_kind = 'opening' AND opening_accum >= 0 AND opening_accum <= cost - salvage_value)
        OR (acquisition_kind <> 'opening' AND opening_accum = 0 AND NOT opening_registered)),
    -- النقدي: خزنة أو بنك · الآجل: مورد · القديم: ولا ده ولا ده (ومن غير ضريبة).
    CONSTRAINT fixed_assets_source_chk CHECK (
        (acquisition_kind = 'cash' AND supplier_id IS NULL AND (
            (coalesce(source_kind, '') = 'treasury' AND treasury_id IS NOT NULL AND bank_account_id IS NULL)
            OR (coalesce(source_kind, '') = 'bank' AND bank_account_id IS NOT NULL AND treasury_id IS NULL)))
        OR (acquisition_kind = 'credit' AND supplier_id IS NOT NULL AND source_kind IS NULL
            AND treasury_id IS NULL AND bank_account_id IS NULL)
        OR (acquisition_kind = 'opening' AND supplier_id IS NULL AND source_kind IS NULL
            AND treasury_id IS NULL AND bank_account_id IS NULL AND tax_code_id IS NULL)),
    CONSTRAINT fixed_assets_vat_chk CHECK (vat_rate BETWEEN 0 AND 100 AND vat_amount = round(cost * vat_rate / 100, 2)
                                           AND (tax_code_id IS NOT NULL OR vat_rate = 0)),
    CONSTRAINT fixed_assets_total_chk CHECK (total_amount = cost + vat_amount),
    CONSTRAINT fixed_assets_text_chk CHECK (
        (location IS NULL OR btrim(location) <> '') AND (serial_no IS NULL OR btrim(serial_no) <> '')
        AND (invoice_ref IS NULL OR btrim(invoice_ref) <> '') AND (notes IS NULL OR btrim(notes) <> '')),
    CONSTRAINT fixed_assets_posted_chk CHECK (
        (status = 'posted') = (posted_at IS NOT NULL) AND (status = 'draft' OR entry_no IS NOT NULL))
);
COMMENT ON TABLE acc.fixed_assets IS
    'الأصول الثابتة: الفئة + التكلفة والخردة والعمر وطريقة الإهلاك + طريقة الإضافة (نقدي / آجل / قديم) · مسودة ← مرحّل '
    'بقيد الإضافة (FA) — القديم «متسجّل في الأرصدة الافتتاحية» من غير قيد · البيانات الإدارية بتتعدّل بعد الترحيل';

-- index على كل FK وعلى البحث والفلترة.
CREATE INDEX fixed_assets_category_idx ON acc.fixed_assets (category_id, status);
CREATE INDEX fixed_assets_year_idx ON acc.fixed_assets (fiscal_year_id, status);
CREATE INDEX fixed_assets_purchase_idx ON acc.fixed_assets (purchase_date DESC, id DESC);
CREATE INDEX fixed_assets_treasury_idx ON acc.fixed_assets (treasury_id) WHERE treasury_id IS NOT NULL;
CREATE INDEX fixed_assets_bank_idx ON acc.fixed_assets (bank_account_id) WHERE bank_account_id IS NOT NULL;
CREATE INDEX fixed_assets_supplier_idx ON acc.fixed_assets (supplier_id) WHERE supplier_id IS NOT NULL;
CREATE INDEX fixed_assets_tax_code_idx ON acc.fixed_assets (tax_code_id) WHERE tax_code_id IS NOT NULL;
CREATE INDEX fixed_assets_custodian_idx ON acc.fixed_assets (custodian_employee_id)
    WHERE custodian_employee_id IS NOT NULL;
CREATE INDEX fixed_assets_created_by_idx ON acc.fixed_assets (created_by);
CREATE INDEX fixed_assets_posted_by_idx ON acc.fixed_assets (posted_by);
CREATE INDEX fixed_assets_name_idx ON acc.fixed_assets (lower(name_ar) varchar_pattern_ops);
CREATE INDEX fixed_assets_serial_idx ON acc.fixed_assets (serial_no) WHERE serial_no IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 5) الحماية (إضافة / تعديل / ترحيل / إلغاء ترحيل / مسح)
-- ---------------------------------------------------------------------------
-- الخانات الإدارية: دي بس اللي بتتغيّر والأصل مرحّل.
CREATE FUNCTION acc.fixed_asset_admin_strip(r jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE AS $$
    SELECT r - 'custodian_employee_id' - 'location' - 'serial_no' - 'invoice_ref' - 'notes' - 'depreciation_frozen'
             - 'row_version' - 'updated_at' - 'code'   -- الكود محسوب (NULL جوه BEFORE trigger)
$$;

CREATE FUNCTION acc.fixed_assets_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y        core.fiscal_years%ROWTYPE;
    oy       core.fiscal_years%ROWTYPE;
    first_d  date;
    lbl      text;
    posting  boolean;
    m        record;
    base     text;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        lbl := 'الأصل ' || OLD.code;
        -- FOR SHARE: محدش يقفل السنة وإحنا بنعدّل فيها.
        SELECT * INTO oy FROM core.fiscal_years WHERE id = OLD.fiscal_year_id FOR SHARE;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF oy.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — أصولها ماتتمسحش.', oy.year_code;
        END IF;
        IF OLD.status = 'posted' THEN
            RAISE EXCEPTION '% مرحّل — مايتمسحش (الغي ترحيله الأول).', lbl;
        END IF;
        IF OLD.entry_no IS NOT NULL THEN
            RAISE EXCEPTION '% خد رقم قيد % قبل كده — مايتمسحش عشان الأرقام ماتعملش فجوة (عدّله ورحّله تاني).',
                lbl, OLD.entry_no;
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.seq <> OLD.seq OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR (OLD.entry_no IS NOT NULL AND NEW.entry_no IS DISTINCT FROM OLD.entry_no) THEN
            RAISE EXCEPTION 'كود الأصل ورقم قيده ثابتين.';
        END IF;
        IF OLD.status = 'posted' THEN
            IF NEW.status = 'posted' THEN
                -- مرحّل: البيانات الإدارية بس (المسؤول · المكان · المسلسل · الفاتورة · الملاحظات · إيقاف الإهلاك).
                IF acc.fixed_asset_admin_strip(to_jsonb(NEW)) IS DISTINCT FROM acc.fixed_asset_admin_strip(to_jsonb(OLD)) THEN
                    RAISE EXCEPTION '% مرحّل — بياناته المالية ماتتعدّلش (الغي ترحيله الأول). البيانات الإدارية بس.', lbl;
                END IF;
                NEW.updated_at := now();
                RETURN NEW;
            END IF;
            IF oy.status = 'closed' THEN
                RAISE EXCEPTION 'السنة المالية % مقفولة — ترحيل % مايتلغيش.', oy.year_code, lbl;
            END IF;
            -- إلغاء الترحيل: الحالة بس (الأصل بيرجع مسودة برقم قيده).
            IF (to_jsonb(NEW) - 'status' - 'posted_at' - 'posted_by' - 'row_version' - 'updated_at' - 'code') IS DISTINCT FROM
               (to_jsonb(OLD) - 'status' - 'posted_at' - 'posted_by' - 'row_version' - 'updated_at' - 'code') THEN
                RAISE EXCEPTION 'إلغاء الترحيل بيرجّع الأصل مسودة بس — التعديل بعد كده.';
            END IF;
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
            NEW.updated_at := now();
            RETURN NEW;
        END IF;
        IF oy.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — % مايتعدّلش.', oy.year_code, lbl;
        END IF;
    END IF;

    -- تاريخ القيد: الشراء (نقدي / آجل) · أول يوم في أول سنة في البرنامج (القديم — لازم اتشرى قبله).
    IF NEW.acquisition_kind = 'opening' THEN
        SELECT min(start_date) INTO first_d FROM core.fiscal_years;
        IF first_d IS NULL THEN
            RAISE EXCEPTION 'مفيش سنين مالية — ضيف السنة الأولى من شاشة «السنة المالية والفترات».';
        END IF;
        IF NEW.purchase_date >= first_d THEN
            RAISE EXCEPTION 'الأصل القديم لازم يكون اتشرى قبل % (أول سنة في البرنامج) — الأصل ده اختار له «شراء».',
                to_char(first_d, 'DD/MM/YYYY');
        END IF;
        NEW.entry_date := first_d;
    ELSE
        NEW.entry_date := NEW.purchase_date;
    END IF;
    SELECT * INTO y FROM core.fiscal_years WHERE NEW.entry_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.entry_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش يتسجل فيها أصل.', y.year_code;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.entry_no IS NOT NULL AND y.id <> OLD.fiscal_year_id THEN
        RAISE EXCEPTION '% رقم قيده من سنة % — تاريخه لازم يفضل في نفس السنة.', lbl, oy.year_code;
    END IF;
    NEW.fiscal_year_id := y.id;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' OR NEW.entry_no IS NOT NULL THEN
            RAISE EXCEPTION 'الأصل الجديد بيتسجل مسودة الأول (وبعدين يترحّل).';
        END IF;
        NEW.posted_at := NULL;
        NEW.posted_by := NULL;
        posting := false;
    ELSE
        posting := NEW.status = 'posted';
        IF posting THEN
            IF NEW.entry_no IS NULL THEN
                NEW.entry_no := core.next_document_no('fixed_asset', NEW.entry_date);   -- جوه قفل العدّاد
            END IF;
            NEW.posted_at := now();
        ELSE
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
        END IF;
        NEW.updated_at := now();
    END IF;

    -- الفئة: موجودة ونشطة (وقت الإضافة أو التغيير أو الترحيل).
    IF TG_OP = 'INSERT' OR posting OR NEW.category_id <> OLD.category_id THEN
        SELECT code, name_ar, is_active INTO m FROM acc.asset_categories WHERE id = NEW.category_id FOR SHARE;
        IF m IS NULL THEN
            RAISE EXCEPTION 'فئة الأصل مش موجودة (ممكن تكون اتمسحت) — دوس «تحديث».';
        END IF;
        IF NOT m.is_active THEN
            RAISE EXCEPTION 'الفئة «% %» موقوفة — اختار فئة نشطة.', m.code, m.name_ar;
        END IF;
    END IF;

    -- النقدي: الخزنة / البنك نشط وبالعملة الأساسية (الأصل بيتشترى بالجنيه).
    IF NEW.acquisition_kind = 'cash' THEN
        SELECT code INTO base FROM core.currencies WHERE is_base;
        IF NEW.treasury_id IS NOT NULL THEN
            SELECT code, name_ar, is_active, currency_code INTO m FROM cash.treasuries WHERE id = NEW.treasury_id FOR SHARE;
        ELSE
            SELECT ba.code, b.name_ar, ba.is_active AND b.is_active AS is_active, ba.currency_code INTO m
              FROM cash.bank_accounts ba JOIN cash.banks b ON b.id = ba.bank_id
             WHERE ba.id = NEW.bank_account_id FOR SHARE OF ba;
        END IF;
        IF m IS NULL THEN
            RAISE EXCEPTION 'الخزنة / الحساب البنكي مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
        END IF;
        IF (TG_OP = 'INSERT' OR posting OR NEW.treasury_id IS DISTINCT FROM OLD.treasury_id
            OR NEW.bank_account_id IS DISTINCT FROM OLD.bank_account_id) AND NOT m.is_active THEN
            RAISE EXCEPTION '«% %» موقوف — اختار خزنة أو حساب بنكي نشط.', m.code, m.name_ar;
        END IF;
        IF m.currency_code IS DISTINCT FROM base THEN
            RAISE EXCEPTION '«% %» بعملة % — الأصل بيتشترى بالعملة الأساسية (%) بس.', m.code, m.name_ar,
                m.currency_code, base;
        END IF;
    END IF;

    -- الآجل: المورد نشط.
    IF NEW.acquisition_kind = 'credit' AND (TG_OP = 'INSERT' OR posting OR NEW.supplier_id <> OLD.supplier_id) THEN
        SELECT code, name_ar, is_active INTO m FROM party.suppliers WHERE id = NEW.supplier_id FOR SHARE;
        IF m IS NULL THEN
            RAISE EXCEPTION 'المورد مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
        END IF;
        IF NOT m.is_active THEN
            RAISE EXCEPTION 'المورد «% %» موقوف — اختار مورد نشط.', m.code, m.name_ar;
        END IF;
    END IF;

    -- المسؤول عنه: موظف (نشط لو اتغيّر).
    IF NEW.custodian_employee_id IS NOT NULL
       AND (TG_OP = 'INSERT' OR NEW.custodian_employee_id IS DISTINCT FROM OLD.custodian_employee_id) THEN
        SELECT code, name_ar, is_active INTO m FROM party.employees WHERE id = NEW.custodian_employee_id FOR SHARE;
        IF m IS NULL THEN
            RAISE EXCEPTION 'الموظف المسؤول عن الأصل مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
        END IF;
        IF NOT m.is_active THEN
            RAISE EXCEPTION 'الموظف «% %» موقوف — اختار موظف نشط.', m.code, m.name_ar;
        END IF;
    END IF;

    -- ض.ق.م: كود ضريبة «إضافة» نشط للمشتريات — والنسبة منه.
    IF NEW.tax_code_id IS NULL THEN
        NEW.vat_rate := 0;
    ELSIF TG_OP = 'INSERT' OR posting OR NEW.tax_code_id IS DISTINCT FROM OLD.tax_code_id THEN
        SELECT code, name_ar, kind, rate, applies_to, is_active INTO m FROM acc.tax_codes WHERE id = NEW.tax_code_id;
        IF m IS NULL THEN
            RAISE EXCEPTION 'كود الضريبة مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
        END IF;
        IF NOT m.is_active OR m.kind <> 'add' OR m.applies_to = 'sales' THEN
            RAISE EXCEPTION 'كود الضريبة «% %» مينفعش على الأصل (لازم ضريبة إضافة نشطة للمشتريات).', m.code, m.name_ar;
        END IF;
        NEW.vat_rate := m.rate;
    END IF;
    NEW.vat_amount := round(NEW.cost * NEW.vat_rate / 100, 2);
    NEW.total_amount := NEW.cost + NEW.vat_amount;
    RETURN NEW;
END $$;

-- آخر الـ transaction: المرحّل ليه قيد مرحّل بالمبلغ الصح (إلا «متسجّل في الأرصدة الافتتاحية») · المسودة مالهاش قيد.
CREATE FUNCTION acc.fixed_asset_check(p_id integer) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v  record;
    e  record;
BEGIN
    SELECT id, code, status, acquisition_kind, opening_registered, total_amount INTO v
      FROM acc.fixed_assets WHERE id = p_id;
    IF v.id IS NULL THEN
        RETURN;                                          -- اتمسح في نفس الـ transaction
    END IF;
    SELECT status, total_debit INTO e FROM acc.journal_entries WHERE source_type = 'fixed_asset' AND source_id = v.id;
    IF v.status = 'posted' AND NOT v.opening_registered THEN
        IF e.status IS DISTINCT FROM 'posted' THEN
            RAISE EXCEPTION 'الأصل % مرحّل من غير قيد — الترحيل لازم يعمل القيد في نفس العملية.', v.code;
        END IF;
        IF e.total_debit <> v.total_amount THEN
            RAISE EXCEPTION 'قيد الأصل % مبلغه % مش زي إجمالي الأصل %.', v.code, e.total_debit, v.total_amount;
        END IF;
    ELSIF e.status IS NOT NULL THEN
        RAISE EXCEPTION 'الأصل % % وليه قيد إضافة — القيد لازم يتمسح في نفس العملية.', v.code,
            CASE WHEN v.status = 'draft' THEN 'مسودة' ELSE 'متسجّل في الأرصدة الافتتاحية' END;
    END IF;
END $$;

CREATE FUNCTION acc.fixed_assets_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM acc.fixed_asset_check(NEW.id);
    RETURN NULL;
END $$;

CREATE TRIGGER fixed_assets_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.fixed_assets
    FOR EACH ROW EXECUTE FUNCTION acc.fixed_assets_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON acc.fixed_assets
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();
CREATE CONSTRAINT TRIGGER fixed_assets_check_trg AFTER INSERT OR UPDATE ON acc.fixed_assets
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION acc.fixed_assets_check_trg();

-- ---------------------------------------------------------------------------
-- 6) السنة المالية: الأصول مع باقي المستندات (تغيير المدة · القفل وفيها مسودات) — نفس 0057 + acc.fixed_assets
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION core.fiscal_years_voucher_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    t  text[];
    c  integer;
    n  integer := 0;
    docs constant text[][] := ARRAY[['cash.customer_receipts', 'voucher_date'], ['cash.supplier_payments', 'voucher_date'],
                                    ['cash.customer_payments', 'voucher_date'], ['cash.cash_transfers', 'transfer_date'],
                                    ['cash.cheques', 'cheque_date'], ['cash.custody_disbursements', 'disb_date'],
                                    ['cash.custody_settlements', 'settle_date'], ['cash.partner_transactions', 'txn_date'],
                                    ['acc.profit_distributions', 'dist_date'], ['inv.stock_transfers', 'transfer_date'],
                                    ['inv.stock_counts', 'count_date'], ['purch.purchase_invoices', 'invoice_date'],
                                    ['purch.purchase_returns', 'return_date'], ['sales.sales_invoices', 'invoice_date'],
                                    ['sales.sales_returns', 'return_date'], ['sales.fake_dispatches', 'dispatch_date'],
                                    ['exp.expenses', 'expense_date'], ['acc.fixed_assets', 'entry_date']];
BEGIN
    IF (NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date) THEN
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND %I NOT BETWEEN $2 AND $3', t[1], t[2])
                INTO c USING OLD.id, NEW.start_date, NEW.end_date;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'فيه % سند (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول) في السنة % تاريخه برّا المدة الجديدة — مينفعش تغيّر التواريخ كده.',
                n, OLD.year_code;
        END IF;
    END IF;
    IF OLD.status = 'open' AND NEW.status = 'closed' THEN
        n := 0;
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND status = ''draft''', t[1])
                INTO c USING OLD.id;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'السنة المالية % فيها % سند مسودة (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول) — رحّلهم أو امسحهم قبل القفل.',
                OLD.year_code, n;
        END IF;
    END IF;
    RETURN NEW;
END $$;
