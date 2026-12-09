-- 0064: «بيع / استبعاد الأصول» (المرحلة 10ب — البند التالت، النموذج 1 من mockups/phase10b/04_asset_disposal.html،
--       قرارات المستخدم 2026-12-09). ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-09):
--   * **شاشة لوحدها** بشكل الفاتورة · **كذا أصل في المستند** · **مفيش بيع جزئي** (الأصل بيتباع كله) — والأصل
--     مايتحطش في مستندين (unique على الأصل في السطور حتى لو جهازين في نفس اللحظة).
--   * **الأنواع**: cash بيع نقدي (خزنة / بنك) · credit بيع آجل على عميل (1103 ببُعد العميل وحد الائتمان) ·
--     scrap استبعاد / تكهين بالسبب (من غير فلوس).
--   * **الإهلاك لحد البيع**: **شهر البيع كامل** + الشهور اللي لسه مااترحّلتش للأصل (المتأخرة) — **اختيارية**
--     بتشيك بوكس «احسب الشهور المتأخرة مع البيع» (``catch_up``؛ لو اتشالت المجمع = لحد آخر شهر مترحّل ومفيش إهلاك في
--     المستند). الإهلاك ده **بيتسجّل في سطور الإهلاك** (``acc.depreciation_lines`` بـ ``disposal_id``) وقت الترحيل
--     فـ«📉 الإهلاك» مابيحسبهوش تاني (unique (الأصل، الشهر)) · **الأصل المباع بيخرج من الإهلاك** · مسودة الإهلاك اللي
--     فيها الأصل بتتعلّم «الأرقام اتغيّرت» (``stale_note``) ← «🔄 إعادة حساب».
--   * **البيع بتاريخ قبل آخر شهر اترحّل إهلاكه للأصل ممنوع** («الغي ترحيل إهلاك … الأول»).
--   * **قيد واحد للمستند**: مدين مصروف الإهلاك / دائن المجمع (الإهلاك لحد البيع) + مدين النقدية أو العميل (السعر +
--     الضريبة) · مدين المجمع كله · مدين 5501 (الخسارة) / دائن الأصل بالتكلفة · دائن 2103 ض.ق.م · دائن 4303 (المكسب).
--   * **ض.ق.م تشيك بوكس** (كود ضريبة إضافة للمبيعات — 14%) · **مسودة ← ترحيل** · **إلغاء الترحيل بالصلاحية** (الأصل
--     بيرجع «في الخدمة» والقيد وسطور إهلاك البيع بيتمسحوا) · **البيع بخسارة عادي**.
--   * الحسابات الجديدة: 4303 «أرباح بيع أصول ثابتة» تحت 43 · 55 «مصروفات وخسائر أخرى» + 5501 «خسائر بيع واستبعاد أصول»
--     · مفتاحين ``asset_gain`` / ``asset_loss`` · الترقيم ``DSP-2026-00001``.

-- ---------------------------------------------------------------------------
-- 1) الحسابات + المفتاحين الافتراضيين
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    p  acc.accounts%ROWTYPE;
BEGIN
    -- 4303 تحت 43 «إيرادات أخرى».
    SELECT * INTO p FROM acc.accounts WHERE code = '43' AND NOT is_leaf AND is_active AND account_type = 'revenue';
    IF FOUND AND NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = '4303') THEN
        INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                  cash_flow, is_system, is_active)
        VALUES ('4303', 'أرباح بيع أصول ثابتة', 'Gain on Disposal of Fixed Assets', p.id, true, 'revenue', 'cr',
                'other_rev', 'inv', false, true);
    END IF;
    -- 55 «مصروفات وخسائر أخرى» تحت 5 + 5501.
    SELECT * INTO p FROM acc.accounts WHERE code = '5' AND NOT is_leaf AND is_active AND account_type = 'expense';
    IF FOUND AND NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = '55') THEN
        INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                  cash_flow, is_system, is_active)
        VALUES ('55', 'مصروفات وخسائر أخرى', 'Other Expenses & Losses', p.id, false, 'expense', 'dr', 'other_exp',
                'op', false, true);
    END IF;
    SELECT * INTO p FROM acc.accounts WHERE code = '55' AND NOT is_leaf AND is_active AND account_type = 'expense';
    IF FOUND AND NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = '5501') THEN
        INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                  cash_flow, is_system, is_active)
        VALUES ('5501', 'خسائر بيع واستبعاد أصول', 'Loss on Disposal of Fixed Assets', p.id, true, 'expense', 'dr',
                'other_exp', 'inv', false, true);
    END IF;
END $$;

INSERT INTO acc.default_accounts (key, group_code, name_ar, account_type, role_code, used_in, sort_order, account_id)
VALUES ('asset_gain', 'close', 'أرباح بيع أصول ثابتة', 'revenue', NULL, 'بيع / استبعاد الأصول (10ب)',
        (SELECT max(sort_order) + 1 FROM acc.default_accounts),
        (SELECT id FROM acc.accounts WHERE code = '4303' AND is_leaf AND is_active AND account_type = 'revenue')),
       ('asset_loss', 'close', 'خسائر بيع واستبعاد أصول', 'expense', NULL, 'بيع / استبعاد الأصول (10ب)',
        (SELECT max(sort_order) + 2 FROM acc.default_accounts),
        (SELECT id FROM acc.accounts WHERE code = '5501' AND is_leaf AND is_active AND account_type = 'expense'));

-- ---------------------------------------------------------------------------
-- 2) الترقيم + نوع المستند + قواعد الترحيل (قيد واحد بجزئين)
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('asset_disposal', 'بيع / استبعاد أصول ثابتة', 'DSP', 5);

INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('asset_disposal', 'بيع / استبعاد أصول ثابتة', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));

INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('asset_disposal', 'depr_expense', 'مصروف الإهلاك (لحد البيع)', 'dr', 'given',     NULL,         NULL, NULL,       1),
    ('asset_disposal', 'depr_accum',   'مجمع الإهلاك (لحد البيع)',  'cr', 'given',     NULL,         NULL, NULL,       2),
    ('asset_disposal', 'cash',         'الخزينة',                   'dr', 'treasury',  NULL,         NULL, NULL,       3),
    ('asset_disposal', 'bank',         'البنك',                     'dr', 'bank',      NULL,         NULL, NULL,       4),
    ('asset_disposal', 'receivable',   'العملاء',                   'dr', 'party',     NULL,         NULL, 'customer', 5),
    ('asset_disposal', 'accum',        'مجمع الإهلاك',              'dr', 'given',     NULL,         NULL, NULL,       6),
    ('asset_disposal', 'loss',         'خسائر بيع واستبعاد أصول',   'dr', 'default',   'asset_loss', NULL, NULL,       7),
    ('asset_disposal', 'asset',        'الأصل الثابت',              'cr', 'given',     NULL,         NULL, NULL,       8),
    ('asset_disposal', 'vat',          'ض.ق.م مخرجات',              'cr', 'tax_sales', 'vat_out',    NULL, NULL,       9),
    ('asset_disposal', 'gain',         'أرباح بيع أصول ثابتة',      'cr', 'default',   'asset_gain', NULL, NULL,       10);

-- ---------------------------------------------------------------------------
-- 3) الجداول
-- ---------------------------------------------------------------------------
CREATE TABLE acc.asset_disposals (
    id               integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    doc_no           varchar(30)    NOT NULL,                     -- DSP-2026-00001 (الـ trigger بيصرفه مع أول حفظ)
    disposal_date    date           NOT NULL,
    fiscal_year_id   integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    -- cash بيع نقدي · credit بيع آجل على عميل · scrap استبعاد / تكهين (من غير فلوس)
    kind             varchar(10)    NOT NULL,
    source_kind      varchar(10),                                 -- النقدي: treasury · bank
    treasury_id      integer        REFERENCES cash.treasuries (id) ON DELETE RESTRICT,
    bank_account_id  integer        REFERENCES cash.bank_accounts (id) ON DELETE RESTRICT,
    customer_id      integer        REFERENCES party.customers (id) ON DELETE RESTRICT,
    reason           varchar(200),                                -- سبب الاستبعاد (إجباري للاستبعاد)
    tax_code_id      integer        REFERENCES acc.tax_codes (id) ON DELETE RESTRICT,   -- «عليه ض.ق.م» (اختياري)
    vat_rate         numeric(7,4)   NOT NULL DEFAULT 0,
    catch_up         boolean        NOT NULL DEFAULT true,        -- ☑ احسب الشهور المتأخرة مع البيع
    description      varchar(300),
    -- الإجماليات (= السطور — الفحص المؤجّل):
    asset_count      integer        NOT NULL DEFAULT 0,
    total_cost       numeric(18,2)  NOT NULL DEFAULT 0,
    total_depr       numeric(18,2)  NOT NULL DEFAULT 0,           -- الإهلاك لحد البيع
    total_accum      numeric(18,2)  NOT NULL DEFAULT 0,           -- المجمع عند البيع
    total_book       numeric(18,2)  NOT NULL DEFAULT 0,
    total_price      numeric(18,2)  NOT NULL DEFAULT 0,
    vat_amount       numeric(18,2)  NOT NULL DEFAULT 0,
    total_amount     numeric(18,2)  NOT NULL DEFAULT 0,           -- السعر + الضريبة (داخل الخزنة / على العميل)
    gain_amount      numeric(18,2)  NOT NULL DEFAULT 0,
    loss_amount      numeric(18,2)  NOT NULL DEFAULT 0,
    status           varchar(10)    NOT NULL DEFAULT 'draft',
    created_by       integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    posted_at        timestamptz,
    posted_by        integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at       timestamptz    NOT NULL DEFAULT now(),
    updated_at       timestamptz    NOT NULL DEFAULT now(),
    row_version      integer        NOT NULL DEFAULT 1 CONSTRAINT asset_disposals_row_version_chk CHECK (row_version > 0),
    CONSTRAINT asset_disposals_no_unique UNIQUE (doc_no),
    CONSTRAINT asset_disposals_kind_chk CHECK (kind IN ('cash', 'credit', 'scrap')),
    CONSTRAINT asset_disposals_status_chk CHECK (status IN ('draft', 'posted')),
    CONSTRAINT asset_disposals_posted_chk CHECK ((status = 'posted') = (posted_at IS NOT NULL)),
    -- النقدي: خزنة أو بنك · الآجل: عميل · الاستبعاد: السبب ومن غير فلوس ولا ضريبة.
    CONSTRAINT asset_disposals_source_chk CHECK (
        (kind = 'cash' AND customer_id IS NULL AND (
            (coalesce(source_kind, '') = 'treasury' AND treasury_id IS NOT NULL AND bank_account_id IS NULL)
            OR (coalesce(source_kind, '') = 'bank' AND bank_account_id IS NOT NULL AND treasury_id IS NULL)))
        OR (kind = 'credit' AND customer_id IS NOT NULL AND source_kind IS NULL AND treasury_id IS NULL
            AND bank_account_id IS NULL)
        OR (kind = 'scrap' AND customer_id IS NULL AND source_kind IS NULL AND treasury_id IS NULL
            AND bank_account_id IS NULL AND tax_code_id IS NULL AND reason IS NOT NULL)),
    CONSTRAINT asset_disposals_text_chk CHECK (
        (reason IS NULL OR btrim(reason) <> '') AND (description IS NULL OR btrim(description) <> '')),
    CONSTRAINT asset_disposals_vat_chk CHECK (vat_rate BETWEEN 0 AND 100 AND (tax_code_id IS NOT NULL OR vat_rate = 0)),
    CONSTRAINT asset_disposals_totals_chk CHECK (
        asset_count >= 0 AND total_cost >= 0 AND total_depr >= 0 AND total_accum >= 0 AND total_price >= 0
        AND vat_amount >= 0 AND gain_amount >= 0 AND loss_amount >= 0
        AND total_amount = total_price + vat_amount AND total_book = total_cost - total_accum
        AND gain_amount - loss_amount = total_price - total_book
        AND (kind <> 'scrap' OR (total_price = 0 AND vat_amount = 0)))
);
COMMENT ON TABLE acc.asset_disposals IS
    'بيع / استبعاد الأصول الثابتة (DSP): نقدي (خزنة / بنك) · آجل على عميل · استبعاد بالسبب — كذا أصل · مسودة ← مرحّل '
    'بقيد واحد (الإهلاك لحد البيع + البيع) · إلغاء الترحيل بيرجّع الأصول «في الخدمة»';

CREATE TABLE acc.asset_disposal_lines (
    id                  integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    disposal_id         integer        NOT NULL REFERENCES acc.asset_disposals (id) ON DELETE CASCADE,
    line_no             integer        NOT NULL,
    asset_id            integer        NOT NULL REFERENCES acc.fixed_assets (id) ON DELETE RESTRICT,
    -- حسابات الفئة وقت الحفظ (القيد بيتعمل منها — والقاعدة بتتأكد إنها لسه حسابات الفئة):
    category_id         integer        NOT NULL REFERENCES acc.asset_categories (id) ON DELETE RESTRICT,
    asset_account_id    integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    accum_account_id    integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    expense_account_id  integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    cost                numeric(18,2)  NOT NULL,
    accum_before        numeric(18,2)  NOT NULL,                  -- مجمع أول المدة + الإهلاك المرحّل («📉 الإهلاك»)
    depr_from           date,                                     -- الإهلاك لحد البيع: من شهر … لشهر (عدد الشهور)
    depr_to             date,
    depr_months         integer        NOT NULL DEFAULT 0,
    depr_amount         numeric(18,2)  NOT NULL DEFAULT 0,
    accum_total         numeric(18,2)  NOT NULL,                  -- المجمع عند البيع
    book_value          numeric(18,2)  NOT NULL,
    price               numeric(18,2)  NOT NULL DEFAULT 0,        -- سعر البيع قبل الضريبة
    vat_amount          numeric(18,2)  NOT NULL DEFAULT 0,
    gain_loss           numeric(18,2)  NOT NULL,                  -- السعر − الدفترية (موجب مكسب · سالب خسارة)
    CONSTRAINT asset_disposal_lines_asset_unique UNIQUE (asset_id),      -- الأصل في مستند واحد بس
    CONSTRAINT asset_disposal_lines_no_unique UNIQUE (disposal_id, line_no),
    CONSTRAINT asset_disposal_lines_no_chk CHECK (line_no > 0),
    CONSTRAINT asset_disposal_lines_amounts_chk CHECK (
        cost > 0 AND accum_before >= 0 AND depr_amount >= 0 AND price >= 0 AND vat_amount >= 0
        AND accum_total = accum_before + depr_amount AND accum_total <= cost
        AND book_value = cost - accum_total AND gain_loss = price - book_value),
    CONSTRAINT asset_disposal_lines_depr_chk CHECK (
        (depr_months = 0 AND depr_amount = 0 AND depr_from IS NULL AND depr_to IS NULL)
        OR (depr_months > 0 AND depr_from IS NOT NULL AND depr_to IS NOT NULL AND depr_from <= depr_to
            AND extract(day FROM depr_from) = 1 AND extract(day FROM depr_to) = 1))
);
COMMENT ON TABLE acc.asset_disposal_lines IS
    'سطور البيع / الاستبعاد: أصل لكل سطر (unique — الأصل في مستند واحد) بالتكلفة والمجمع قبل والإهلاك لحد البيع '
    'والقيمة الدفترية والسعر والضريبة والمكسب / الخسارة';

-- index على كل FK وعلى البحث والفلترة.
CREATE INDEX asset_disposals_date_idx ON acc.asset_disposals (disposal_date DESC, id DESC);
CREATE INDEX asset_disposals_year_idx ON acc.asset_disposals (fiscal_year_id, status);
CREATE INDEX asset_disposals_treasury_idx ON acc.asset_disposals (treasury_id) WHERE treasury_id IS NOT NULL;
CREATE INDEX asset_disposals_bank_idx ON acc.asset_disposals (bank_account_id) WHERE bank_account_id IS NOT NULL;
CREATE INDEX asset_disposals_customer_idx ON acc.asset_disposals (customer_id) WHERE customer_id IS NOT NULL;
CREATE INDEX asset_disposals_tax_code_idx ON acc.asset_disposals (tax_code_id) WHERE tax_code_id IS NOT NULL;
CREATE INDEX asset_disposals_created_by_idx ON acc.asset_disposals (created_by);
CREATE INDEX asset_disposals_posted_by_idx ON acc.asset_disposals (posted_by);
-- disposal_id: أول عمود في الـ unique (disposal_id, line_no) · asset_id: الـ unique بتاعه.
CREATE INDEX asset_disposal_lines_category_idx ON acc.asset_disposal_lines (category_id);
CREATE INDEX asset_disposal_lines_asset_account_idx ON acc.asset_disposal_lines (asset_account_id);
CREATE INDEX asset_disposal_lines_accum_idx ON acc.asset_disposal_lines (accum_account_id);
CREATE INDEX asset_disposal_lines_expense_idx ON acc.asset_disposal_lines (expense_account_id);

-- رقم المسودة اللي اتمسحت بيرجع للمسودة الجاية في نفس السنة (زي «الإهلاك» — مفيش فجوة).
CREATE TABLE acc.asset_disposal_free_numbers (
    doc_no          varchar(30)    PRIMARY KEY,
    fiscal_year_id  integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    created_at      timestamptz    NOT NULL DEFAULT now()
);
CREATE INDEX asset_disposal_free_numbers_year_idx ON acc.asset_disposal_free_numbers (fiscal_year_id, doc_no);

-- سطور الإهلاك: سطر «إهلاك لحد البيع» بيتبع مستند البيع بدل مستند الإهلاك الشهري.
ALTER TABLE acc.depreciation_lines
    ALTER COLUMN run_id DROP NOT NULL,
    ADD COLUMN disposal_id integer REFERENCES acc.asset_disposals (id) ON DELETE RESTRICT,
    ADD CONSTRAINT depreciation_lines_source_chk CHECK ((run_id IS NULL) <> (disposal_id IS NULL)),
    ADD CONSTRAINT depreciation_lines_disposal_kind_chk CHECK (disposal_id IS NULL OR kind = 'depr');
CREATE INDEX depreciation_lines_disposal_idx ON acc.depreciation_lines (disposal_id) WHERE disposal_id IS NOT NULL;
COMMENT ON COLUMN acc.depreciation_lines.disposal_id IS
    'إهلاك لحد البيع: السطر من مستند بيع / استبعاد مرحّل (بدل run_id) — بيتمسح مع إلغاء ترحيل البيع';

-- مسودة الإهلاك اللي كان فيها أصل اتباع: «الأرقام اتغيّرت» لحد «🔄 إعادة حساب».
ALTER TABLE acc.depreciation_runs ADD COLUMN stale_note varchar(300);
COMMENT ON COLUMN acc.depreciation_runs.stale_note IS
    'المسودة اتغيّرت من برّا (أصل فيها اتباع) — الترحيل ممنوع لحد إعادة الحساب (بتفضّيه)';

-- ---------------------------------------------------------------------------
-- 4) الحماية — المستند
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.asset_disposal_label(p_kind text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE p_kind WHEN 'scrap' THEN 'الاستبعاد' ELSE 'البيع' END
$$;

CREATE FUNCTION acc.asset_disposals_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y        core.fiscal_years%ROWTYPE;
    oy       core.fiscal_years%ROWTYPE;
    lbl      text;
    posting  boolean := false;
    m        record;
    base     text;
BEGIN
    -- الترقيم والأرقام الراجعة بالدور بين الأجهزة.
    PERFORM pg_advisory_xact_lock(hashtext('acc.asset_disposals'));
    IF TG_OP <> 'INSERT' THEN
        lbl := 'مستند ' || acc.asset_disposal_label(OLD.kind) || ' ' || OLD.doc_no;
        SELECT * INTO oy FROM core.fiscal_years WHERE id = OLD.fiscal_year_id FOR SHARE;
        IF oy.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — % مايتغيّرش.', oy.year_code, lbl;
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'posted' THEN
            RAISE EXCEPTION '% مرحّل — مايتمسحش (الغي ترحيله الأول).', lbl;
        END IF;
        INSERT INTO acc.asset_disposal_free_numbers (doc_no, fiscal_year_id) VALUES (OLD.doc_no, OLD.fiscal_year_id);
        RETURN OLD;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.doc_no <> OLD.doc_no OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR NEW.created_at <> OLD.created_at THEN
            RAISE EXCEPTION 'رقم مستند البيع / الاستبعاد ثابت.';
        END IF;
        IF OLD.status = 'posted' THEN
            -- المرحّل: مفيش تعديل · إلغاء الترحيل = الحالة بس.
            IF (to_jsonb(NEW) - 'status' - 'posted_at' - 'posted_by' - 'row_version' - 'updated_at') IS DISTINCT FROM
               (to_jsonb(OLD) - 'status' - 'posted_at' - 'posted_by' - 'row_version' - 'updated_at') THEN
                RAISE EXCEPTION '% مرحّل — مايتعدّلش (الغي ترحيله الأول).', lbl;
            END IF;
            IF NEW.status = 'posted' THEN
                IF NEW.posted_by IS DISTINCT FROM OLD.posted_by THEN
                    RAISE EXCEPTION '% مرحّل — مايتعدّلش (الغي ترحيله الأول).', lbl;
                END IF;
                NEW.posted_at := OLD.posted_at;
            ELSE
                NEW.posted_at := NULL;
                NEW.posted_by := NULL;
            END IF;
            NEW.updated_at := now();
            RETURN NEW;
        END IF;
        posting := NEW.status = 'posted';
    ELSIF NEW.status <> 'draft' THEN
        RAISE EXCEPTION 'مستند البيع / الاستبعاد بيتحفظ مسودة الأول (وبعدين يترحّل).';
    END IF;

    -- السنة: مفتوحة · المسودة اللي خدت رقم تفضل في نفس السنة.
    SELECT * INTO y FROM core.fiscal_years WHERE NEW.disposal_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.disposal_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش يتسجّل فيها بيع / استبعاد أصول.', y.year_code;
    END IF;
    IF TG_OP = 'UPDATE' AND y.id <> OLD.fiscal_year_id THEN
        RAISE EXCEPTION '% رقمه من سنة % — تاريخه لازم يفضل في نفس السنة.', lbl, oy.year_code;
    END IF;
    NEW.fiscal_year_id := y.id;

    IF TG_OP = 'INSERT' THEN
        DELETE FROM acc.asset_disposal_free_numbers
         WHERE doc_no = (SELECT min(doc_no) FROM acc.asset_disposal_free_numbers WHERE fiscal_year_id = y.id)
        RETURNING doc_no INTO NEW.doc_no;
        IF NEW.doc_no IS NULL THEN
            NEW.doc_no := core.next_document_no('asset_disposal', NEW.disposal_date);    -- جوه قفل العدّاد
        END IF;
        NEW.posted_at := NULL;
        NEW.posted_by := NULL;
    ELSE
        NEW.posted_at := CASE WHEN posting THEN now() END;
        IF NOT posting THEN
            NEW.posted_by := NULL;
        END IF;
        NEW.updated_at := now();
    END IF;

    -- النقدي: الخزنة / البنك نشط وبالعملة الأساسية (الأصل بيتباع بالجنيه).
    IF NEW.kind = 'cash' AND (TG_OP = 'INSERT' OR posting OR NEW.treasury_id IS DISTINCT FROM OLD.treasury_id
                              OR NEW.bank_account_id IS DISTINCT FROM OLD.bank_account_id) THEN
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
        IF NOT m.is_active THEN
            RAISE EXCEPTION '«% %» موقوف — اختار خزنة أو حساب بنكي نشط.', m.code, m.name_ar;
        END IF;
        IF m.currency_code IS DISTINCT FROM base THEN
            RAISE EXCEPTION '«% %» بعملة % — الأصل بيتباع بالعملة الأساسية (%) بس.', m.code, m.name_ar,
                m.currency_code, base;
        END IF;
    END IF;

    -- الآجل: العميل نشط ومش «عميل نقدي» وبالعملة الأساسية.
    IF NEW.kind = 'credit' AND (TG_OP = 'INSERT' OR posting OR NEW.customer_id IS DISTINCT FROM OLD.customer_id) THEN
        SELECT code, name_ar, is_active, is_system, currency_code INTO m FROM party.customers
         WHERE id = NEW.customer_id FOR SHARE;
        IF m IS NULL THEN
            RAISE EXCEPTION 'العميل مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
        END IF;
        IF NOT m.is_active THEN
            RAISE EXCEPTION 'العميل «% %» موقوف — اختار عميل نشط.', m.code, m.name_ar;
        END IF;
        IF m.is_system THEN
            RAISE EXCEPTION '«% %» عميل نقدي — البيع الآجل لازم على عميل باسمه (أو اختار «بيع نقدي»).', m.code, m.name_ar;
        END IF;
        IF m.currency_code IS DISTINCT FROM (SELECT code FROM core.currencies WHERE is_base) THEN
            RAISE EXCEPTION 'العميل «% %» حسابه بعملة % — بيع الأصول بالعملة الأساسية بس.', m.code, m.name_ar,
                m.currency_code;
        END IF;
    END IF;

    -- ض.ق.م: كود ضريبة «إضافة» نشط للمبيعات — والنسبة منه.
    IF NEW.tax_code_id IS NULL THEN
        NEW.vat_rate := 0;
    ELSIF TG_OP = 'INSERT' OR posting OR NEW.tax_code_id IS DISTINCT FROM OLD.tax_code_id THEN
        SELECT code, name_ar, kind, rate, applies_to, is_active INTO m FROM acc.tax_codes WHERE id = NEW.tax_code_id;
        IF m IS NULL THEN
            RAISE EXCEPTION 'كود الضريبة مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
        END IF;
        IF NOT m.is_active OR m.kind <> 'add' OR m.applies_to = 'purch' THEN
            RAISE EXCEPTION 'كود الضريبة «% %» مينفعش على البيع (لازم ضريبة إضافة نشطة للمبيعات).', m.code, m.name_ar;
        END IF;
        NEW.vat_rate := m.rate;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER asset_disposals_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.asset_disposals
    FOR EACH ROW EXECUTE FUNCTION acc.asset_disposals_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON acc.asset_disposals
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();

-- ---------------------------------------------------------------------------
-- 5) الحماية — السطور (بتتضاف وتتعدّل وتتمسح والمستند مسودة بس)
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.asset_disposal_lines_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    d  record;
    f  record;
    c  record;
    o  record;
BEGIN
    SELECT id, doc_no, status, kind, disposal_date INTO d FROM acc.asset_disposals
     WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.disposal_id ELSE NEW.disposal_id END;
    IF d.id IS NULL THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;        -- المستند بيتمسح (cascade)
    END IF;
    IF d.status <> 'draft' THEN
        RAISE EXCEPTION 'مستند % % مرحّل — أصوله ماتتغيّرش (الغي ترحيله الأول).', acc.asset_disposal_label(d.kind),
            d.doc_no;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.disposal_id <> OLD.disposal_id OR NEW.asset_id <> OLD.asset_id) THEN
        RAISE EXCEPTION 'سطر البيع مايتنقلش لمستند أو أصل تاني — امسحه وضيف من جديد.';
    END IF;
    -- FOR SHARE: محدش يلغي ترحيل الأصل وإحنا بنحطه في المستند.
    SELECT id, code, name_ar, status, category_id, cost, salvage_value, purchase_date INTO f
      FROM acc.fixed_assets WHERE id = NEW.asset_id FOR SHARE;
    IF f.id IS NULL THEN
        RAISE EXCEPTION 'الأصل مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
    END IF;
    IF f.status <> 'posted' THEN
        RAISE EXCEPTION 'الأصل % مسودة — بيتباع / بيتستبعد بعد ما يترحّل بس.', f.code;
    END IF;
    IF d.disposal_date < f.purchase_date THEN
        RAISE EXCEPTION 'الأصل % اتشرى % — بعد تاريخ % (%).', f.code, to_char(f.purchase_date, 'DD/MM/YYYY'),
            acc.asset_disposal_label(d.kind), to_char(d.disposal_date, 'DD/MM/YYYY');
    END IF;
    IF NEW.category_id <> f.category_id OR NEW.cost <> f.cost THEN
        RAISE EXCEPTION 'بيانات الأصل % في المستند مش زي السجل — دوس «🔄 إعادة حساب».', f.code;
    END IF;
    SELECT asset_account_id, accum_account_id, expense_account_id INTO c FROM acc.asset_categories
     WHERE id = f.category_id;
    IF (NEW.asset_account_id, NEW.accum_account_id, NEW.expense_account_id)
       IS DISTINCT FROM (c.asset_account_id, c.accum_account_id, c.expense_account_id) THEN
        RAISE EXCEPTION 'حسابات الأصل % في المستند مش حسابات فئته دلوقتي — دوس «🔄 إعادة حساب».', f.code;
    END IF;
    IF NEW.accum_total > f.cost - f.salvage_value THEN
        RAISE EXCEPTION 'مجمع الأصل % عند البيع (%) أكبر من (التكلفة − الخردة) = %.', f.code, NEW.accum_total,
            f.cost - f.salvage_value;
    END IF;
    IF NEW.depr_to IS NOT NULL AND NEW.depr_to > date_trunc('month', d.disposal_date)::date THEN
        RAISE EXCEPTION 'إهلاك الأصل % لحد البيع بعد شهر البيع.', f.code;
    END IF;
    IF d.kind = 'scrap' AND (NEW.price <> 0 OR NEW.vat_amount <> 0) THEN
        RAISE EXCEPTION 'الاستبعاد من غير سعر (لو الخردة اتباعت بفلوس اختار «بيع»).';
    END IF;
    -- الأصل في مستند تاني (الـ unique ورا ده لو جهازين في نفس اللحظة).
    SELECT x.doc_no, x.status INTO o FROM acc.asset_disposal_lines l JOIN acc.asset_disposals x ON x.id = l.disposal_id
     WHERE l.asset_id = NEW.asset_id AND l.disposal_id <> NEW.disposal_id;
    IF FOUND THEN
        RAISE EXCEPTION 'الأصل % في مستند البيع / الاستبعاد % (%) — مايتحطش في مستندين.', f.code, o.doc_no,
            CASE WHEN o.status = 'posted' THEN 'مرحّل' ELSE 'مسودة' END;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER asset_disposal_lines_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.asset_disposal_lines
    FOR EACH ROW EXECUTE FUNCTION acc.asset_disposal_lines_guard();

-- ---------------------------------------------------------------------------
-- 6) آخر الـ transaction: الإجماليات = السطور · الضريبة · المسودة مالهاش قيد ولا سطور إهلاك · المرحّل:
--    المجمع قبل = أول المدة + الإهلاك المرحّل · سطور إهلاك البيع = الإهلاك لحد البيع · مفيش إهلاك شهري للأصل بعد
--    شهر البيع ولا في مسودة · البيع مش قبل آخر إهلاك مرحّل · القيد مرحّل بالمبلغ الصح.
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.asset_disposal_check(p_id integer) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v    record;
    s    record;
    l    record;
    e    record;
    x    record;
    lbl  text;
    sale date;
BEGIN
    SELECT * INTO v FROM acc.asset_disposals WHERE id = p_id;
    IF v.id IS NULL THEN
        RETURN;                                          -- اتمسح في نفس الـ transaction
    END IF;
    lbl := 'مستند ' || acc.asset_disposal_label(v.kind) || ' ' || v.doc_no;
    sale := date_trunc('month', v.disposal_date)::date;
    SELECT count(*) AS n, coalesce(sum(cost), 0) AS cost, coalesce(sum(depr_amount), 0) AS depr,
           coalesce(sum(accum_total), 0) AS accum, coalesce(sum(book_value), 0) AS book,
           coalesce(sum(price), 0) AS price, coalesce(sum(vat_amount), 0) AS vat,
           coalesce(sum(greatest(gain_loss, 0)), 0) AS gain, coalesce(sum(greatest(-gain_loss, 0)), 0) AS loss,
           count(*) FILTER (WHERE vat_amount <> round(price * v.vat_rate / 100, 2)) AS bad_vat
      INTO s FROM acc.asset_disposal_lines WHERE disposal_id = v.id;
    IF (s.n, s.cost, s.depr, s.accum, s.book, s.price, s.vat, s.gain, s.loss)
       IS DISTINCT FROM (v.asset_count, v.total_cost, v.total_depr, v.total_accum, v.total_book, v.total_price,
                         v.vat_amount, v.gain_amount, v.loss_amount) THEN
        RAISE EXCEPTION '%: الإجماليات مش زي السطور — دوس «🔄 إعادة حساب».', lbl;
    END IF;
    IF s.bad_vat > 0 THEN
        RAISE EXCEPTION '%: ضريبة السطور مش % من السعر.', lbl, v.vat_rate;
    END IF;
    SELECT status, total_debit INTO e FROM acc.journal_entries WHERE source_type = 'asset_disposal' AND source_id = v.id;

    IF v.status = 'draft' THEN
        IF EXISTS (SELECT 1 FROM acc.depreciation_lines WHERE disposal_id = v.id) THEN
            RAISE EXCEPTION '% مسودة وليه سطور إهلاك — بتتمسح مع إلغاء الترحيل في نفس العملية.', lbl;
        END IF;
        IF e.status IS NOT NULL THEN
            RAISE EXCEPTION '% مسودة وليه قيد — القيد لازم يتمسح في نفس العملية.', lbl;
        END IF;
        RETURN;
    END IF;

    IF v.asset_count = 0 THEN
        RAISE EXCEPTION '% مافيهوش أصول — مايترحّلش.', lbl;
    END IF;
    IF v.kind <> 'scrap' AND EXISTS (SELECT 1 FROM acc.asset_disposal_lines WHERE disposal_id = v.id AND price <= 0) THEN
        RAISE EXCEPTION '%: فيه أصل من غير سعر بيع.', lbl;
    END IF;
    FOR l IN SELECT dl.*, f.code, f.status AS asset_status, f.opening_accum
               FROM acc.asset_disposal_lines dl JOIN acc.fixed_assets f ON f.id = dl.asset_id
              WHERE dl.disposal_id = v.id ORDER BY dl.line_no LOOP
        IF l.asset_status <> 'posted' THEN
            RAISE EXCEPTION '%: الأصل % مش مرحّل.', lbl, l.code;
        END IF;
        -- الإهلاك المرحّل من «📉 الإهلاك»: المجمع قبل · آخر شهر (البيع مش قبله) · مفيش إهلاك شهري بعد البيع / في مسودة.
        SELECT coalesce(sum(dl2.amount) FILTER (WHERE r.status = 'posted'), 0) AS used,
               max(dl2.period) FILTER (WHERE r.status = 'posted') AS last_posted,
               count(*) FILTER (WHERE r.status <> 'posted') AS in_draft,
               count(*) FILTER (WHERE dl2.period > sale) AS after_sale
          INTO x FROM acc.depreciation_lines dl2 JOIN acc.depreciation_runs r ON r.id = dl2.run_id
         WHERE dl2.asset_id = l.asset_id;
        IF l.accum_before <> l.opening_accum + x.used THEN
            RAISE EXCEPTION 'الأرقام اتغيّرت — مجمع الأصل % قبل البيع بقى % مش %: دوس «🔄 إعادة حساب».', l.code,
                l.opening_accum + x.used, l.accum_before;
        END IF;
        IF x.last_posted IS NOT NULL AND x.last_posted > sale THEN
            RAISE EXCEPTION 'الأصل % اترحّل له إهلاك لحد % — بعد تاريخ % (%). الغي ترحيل إهلاك % الأول.', l.code,
                acc.depreciation_month_name(x.last_posted), acc.asset_disposal_label(v.kind),
                to_char(v.disposal_date, 'DD/MM/YYYY'), acc.depreciation_month_name(x.last_posted);
        END IF;
        IF x.in_draft > 0 OR x.after_sale > 0 THEN
            RAISE EXCEPTION 'الأصل % ليه إهلاك % — لازم يتشال منه في نفس عملية الترحيل.', l.code,
                CASE WHEN x.in_draft > 0 THEN 'في مسودة «📉 الإهلاك»' ELSE 'بعد شهر البيع' END;
        END IF;
        SELECT count(*) AS n, coalesce(sum(amount), 0) AS amt, min(period) AS p1, max(period) AS p2 INTO x
          FROM acc.depreciation_lines WHERE disposal_id = v.id AND asset_id = l.asset_id;
        IF (x.n, x.amt, x.p1, x.p2) IS DISTINCT FROM (l.depr_months::bigint, l.depr_amount, l.depr_from, l.depr_to) THEN
            RAISE EXCEPTION '%: سطور إهلاك الأصل % لحد البيع مش زي المستند.', lbl, l.code;
        END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM acc.depreciation_lines dl WHERE dl.disposal_id = v.id
                AND NOT EXISTS (SELECT 1 FROM acc.asset_disposal_lines adl WHERE adl.disposal_id = v.id
                                AND adl.asset_id = dl.asset_id)) THEN
        RAISE EXCEPTION '%: فيه سطر إهلاك لأصل مش في المستند.', lbl;
    END IF;
    IF e.status IS DISTINCT FROM 'posted' THEN
        RAISE EXCEPTION '% مرحّل من غير قيد — الترحيل لازم يعمل القيد في نفس العملية.', lbl;
    END IF;
    IF e.total_debit <> v.total_depr + v.total_amount + v.total_accum + v.loss_amount THEN
        RAISE EXCEPTION 'قيد % مبلغه % مش زي المستند %.', lbl, e.total_debit,
            v.total_depr + v.total_amount + v.total_accum + v.loss_amount;
    END IF;
END $$;

CREATE FUNCTION acc.asset_disposals_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM acc.asset_disposal_check(NEW.id);
    RETURN NULL;
END $$;

CREATE FUNCTION acc.asset_disposal_lines_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM acc.asset_disposal_check(CASE WHEN TG_OP = 'DELETE' THEN OLD.disposal_id ELSE NEW.disposal_id END);
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER asset_disposals_check_trg AFTER INSERT OR UPDATE ON acc.asset_disposals
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION acc.asset_disposals_check_trg();
CREATE CONSTRAINT TRIGGER asset_disposal_lines_check_trg AFTER INSERT OR UPDATE OR DELETE ON acc.asset_disposal_lines
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION acc.asset_disposal_lines_check_trg();

-- ---------------------------------------------------------------------------
-- 7) سطور الإهلاك (نفس 0063 + سطر «إهلاك لحد البيع» + الأصل المباع مابيتهلكش في «📉 الإهلاك»)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION acc.depreciation_lines_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    r      record;
    f      record;
    c      record;
    first  date;
    used   numeric;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.disposal_id IS NOT NULL THEN
            -- إلغاء ترحيل البيع: المستند بيرجع مسودة الأول وبعدين سطوره بتتمسح.
            SELECT status, doc_no INTO r FROM acc.asset_disposals WHERE id = OLD.disposal_id;
            IF r.status = 'posted' THEN
                RAISE EXCEPTION 'سطور إهلاك % المرحّل مابتتمسحش (الغي ترحيله الأول).', r.doc_no;
            END IF;
            RETURN OLD;
        END IF;
        SELECT status, doc_no INTO r FROM acc.depreciation_runs WHERE id = OLD.run_id;
        IF r.status = 'posted' THEN
            RAISE EXCEPTION 'سطور إهلاك % المرحّل مابتتمسحش (الغي ترحيله الأول).', r.doc_no;
        END IF;
        RETURN OLD;                                     -- المستند نفسه بيتمسح (cascade) أو إعادة حساب المسودة
    END IF;
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'سطور الإهلاك مابتتعدّلش — «إعادة حساب» بتمسحها وتحسبها من جديد.';
    END IF;

    IF NEW.disposal_id IS NOT NULL THEN
        -- إهلاك لحد البيع: المستند بيترحّل (الحالة اتغيّرت الأول) · الأصل في المستند · مش بعد شهر البيع.
        SELECT id, status, doc_no, date_trunc('month', disposal_date)::date AS period INTO r
          FROM acc.asset_disposals WHERE id = NEW.disposal_id;
        IF r.status IS DISTINCT FROM 'posted' THEN
            RAISE EXCEPTION 'إهلاك لحد البيع بيتسجّل مع ترحيل المستند % بس.', r.doc_no;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM acc.asset_disposal_lines WHERE disposal_id = r.id AND asset_id = NEW.asset_id) THEN
            RAISE EXCEPTION 'الأصل مش في المستند %.', r.doc_no;
        END IF;
    ELSE
        SELECT id, status, doc_no, period INTO r FROM acc.depreciation_runs WHERE id = NEW.run_id;
        IF r.status IS DISTINCT FROM 'draft' THEN
            RAISE EXCEPTION 'مستند الإهلاك % مش مسودة — مايتضافلوش سطور.', r.doc_no;
        END IF;
        SELECT d.doc_no INTO c FROM acc.asset_disposal_lines l JOIN acc.asset_disposals d ON d.id = l.disposal_id
         WHERE l.asset_id = NEW.asset_id AND d.status = 'posted';
        IF FOUND THEN
            RAISE EXCEPTION 'الأصل اتباع / اتستبعد بالمستند % — مابيتهلكش تاني.', c.doc_no;
        END IF;
    END IF;
    IF NEW.period > r.period THEN
        RAISE EXCEPTION 'سطر الإهلاك بعد شهر المستند %.', r.doc_no;
    END IF;
    -- FOR SHARE: محدش يلغي ترحيل الأصل أو يوقفه وإحنا بنضيف إهلاكه.
    SELECT id, code, status, category_id, depreciation_start, depreciation_frozen, acquisition_kind, cost,
           salvage_value, opening_accum INTO f
      FROM acc.fixed_assets WHERE id = NEW.asset_id FOR SHARE;
    IF f.status IS DISTINCT FROM 'posted' THEN
        RAISE EXCEPTION 'الأصل % مسودة — مابيتهلكش غير بعد ما يترحّل.', f.code;
    END IF;
    IF NEW.kind = 'depr' AND f.depreciation_frozen THEN
        RAISE EXCEPTION 'الأصل % إهلاكه موقوف مؤقتاً — مايتهلكش.', f.code;
    END IF;
    IF NEW.category_id <> f.category_id THEN
        RAISE EXCEPTION 'فئة سطر الإهلاك مش فئة الأصل %.', f.code;
    END IF;
    SELECT accum_account_id, expense_account_id INTO c FROM acc.asset_categories WHERE id = f.category_id;
    IF (NEW.expense_account_id, NEW.accum_account_id) IS DISTINCT FROM (c.expense_account_id, c.accum_account_id) THEN
        RAISE EXCEPTION 'حسابات سطر الإهلاك (الأصل %) مش حسابات فئته دلوقتي — دوس «إعادة حساب».', f.code;
    END IF;
    first := date_trunc('month', f.depreciation_start)::date;
    IF f.acquisition_kind = 'opening' THEN
        first := greatest(first, (SELECT date_trunc('month', min(start_date))::date FROM core.fiscal_years));
    END IF;
    IF NEW.period < first THEN
        RAISE EXCEPTION 'الأصل % إهلاكه بيبدأ من % — مش %.', f.code, acc.depreciation_month_name(first),
            acc.depreciation_month_name(NEW.period);
    END IF;
    IF NEW.kind = 'depr' THEN
        SELECT coalesce(sum(amount), 0) INTO used FROM acc.depreciation_lines WHERE asset_id = NEW.asset_id;
        IF used + NEW.amount + f.opening_accum > f.cost - f.salvage_value THEN
            RAISE EXCEPTION 'إهلاك الأصل % هيعدّي (التكلفة − الخردة) = % (مجمع أول المدة % + اللي اتهلك % + %).',
                f.code, f.cost - f.salvage_value, f.opening_accum, used, NEW.amount;
        END IF;
    END IF;
    RETURN NEW;
END $$;

-- ---------------------------------------------------------------------------
-- 8) مستند الإهلاك الشهري: ترحيل المسودة اللي اتعلّمت «الأرقام اتغيّرت» ممنوع · إلغاء ترحيل شهر فيه أصل اتباع بعده
--    ممنوع (المجمع اللي البيع اتحسب عليه كان هيتغيّر).
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.depreciation_runs_disposal_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    d  record;
BEGIN
    IF OLD.status = 'draft' AND NEW.status = 'posted' AND NEW.stale_note IS NOT NULL THEN
        RAISE EXCEPTION 'الأرقام اتغيّرت بعد حفظ المسودة (%) — دوس «🔄 إعادة حساب» قبل الترحيل.', NEW.stale_note;
    END IF;
    IF OLD.status = 'posted' AND NEW.status = 'draft' THEN
        SELECT x.doc_no, f.code INTO d
          FROM acc.depreciation_lines l
          JOIN acc.asset_disposal_lines dl ON dl.asset_id = l.asset_id
          JOIN acc.asset_disposals x ON x.id = dl.disposal_id AND x.status = 'posted'
          JOIN acc.fixed_assets f ON f.id = l.asset_id
         WHERE l.run_id = OLD.id LIMIT 1;
        IF FOUND THEN
            RAISE EXCEPTION 'الأصل % في إهلاك الشهر ده واتباع / اتستبعد بعده بالمستند % — الغي ترحيل البيع الأول.',
                d.code, d.doc_no;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER depreciation_runs_disposal_trg BEFORE UPDATE OF status ON acc.depreciation_runs
    FOR EACH ROW EXECUTE FUNCTION acc.depreciation_runs_disposal_guard();

-- ---------------------------------------------------------------------------
-- 9) الأصل: ترحيله مايتلغيش وهو في مستند بيع / استبعاد (مسودة أو مرحّل)
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.fixed_assets_disposal_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    d  record;
BEGIN
    IF OLD.status = 'posted' AND NEW.status <> 'posted' THEN
        SELECT x.doc_no, x.status, x.kind INTO d FROM acc.asset_disposal_lines l
          JOIN acc.asset_disposals x ON x.id = l.disposal_id WHERE l.asset_id = OLD.id;
        IF FOUND THEN
            RAISE EXCEPTION 'الأصل % في مستند % % (%) — ترحيله مايتلغيش. %', OLD.code, acc.asset_disposal_label(d.kind),
                d.doc_no, CASE WHEN d.status = 'posted' THEN 'مرحّل' ELSE 'مسودة' END,
                CASE WHEN d.status = 'posted' THEN 'الغي ترحيل البيع الأول.' ELSE 'شيله من المستند الأول.' END;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER fixed_assets_disposal_trg BEFORE UPDATE OF status ON acc.fixed_assets
    FOR EACH ROW EXECUTE FUNCTION acc.fixed_assets_disposal_guard();

-- ---------------------------------------------------------------------------
-- 10) السنة المالية: مسودة البيع / الاستبعاد بتمنع القفل (وتغيير المدة) — نفس 0063 + acc.asset_disposals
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
                                    ['exp.expenses', 'expense_date'], ['acc.fixed_assets', 'entry_date'],
                                    ['acc.depreciation_runs', 'entry_date'], ['acc.asset_disposals', 'disposal_date']];
BEGIN
    IF (NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date) THEN
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND %I NOT BETWEEN $2 AND $3', t[1], t[2])
                INTO c USING OLD.id, NEW.start_date, NEW.end_date;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'فيه % سند (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك وبيع أصول) في السنة % تاريخه برّا المدة الجديدة — مينفعش تغيّر التواريخ كده.',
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
            RAISE EXCEPTION 'السنة المالية % فيها % سند مسودة (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك وبيع أصول) — رحّلهم أو امسحهم قبل القفل.',
                OLD.year_code, n;
        END IF;
    END IF;
    RETURN NEW;
END $$;
