-- 0065: «💱 إعادة تقييم العملات الأجنبية» (المرحلة 10ب — آخر بند، النموذج 9 «لوحة مختصرة» من
--       mockups/phase10b/05_fx_revaluation.html، قرارات المستخدم 2026-12-10).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-10 — واتأكدت بمثال في أول سيشن التنفيذ: «بالقيد العكسي (المنصوح بيه)»):
--   * **قيد تقييم آخر الشهر + قيد عكسي أوتوماتيك أول يوم في الشهر اللي بعده**: الرصيد بالعملة والسندات وفروق السداد
--     المحققة (4301 / 5401 — 0050 / 0054) **مابيتغيّرش فيهم حاجة** — الأثر الوحيد ربح / خسارة غير محققة لحد آخر الشهر.
--     عشان كده سطور القيدين **من غير عملة** (``currency_code`` فاضي) — الجنيه بس بيتظبط، والعملة على البيان للعلم.
--   * **أي آخر شهر** (مش لازم كل شهر) · **الشهر مرة واحدة** (unique — حتى لو جهازين) · **مش قبل آخر شهر مترحّل** ·
--     مسودة واحدة في المرة.
--   * **كله بيتقيّم**: كل (حساب + طرف + عملة) عليه رصيد بالعملة من سطور القيود المرحّلة (``amount_fc``) — خزائن ·
--     بنوك · عملاء · موردين · أي حساب تاني · من غير ☑.
--   * **سعر الإقفال** من «أسعار الصرف» (``core.rate_on`` آخر يوم في الشهر) **ويتعدّل في المستند بس**
--     (``acc.fx_revaluation_rates`` — ``is_manual``).
--   * **حسابين جداد**: 4304 «فروق عملة غير محققة — دائنة» · 5404 «فروق عملة غير محققة — مدينة» + مفتاحين
--     ``fx_unreal_gain`` / ``fx_unreal_loss`` · و4301 / 5401 بقوا «… — محققة» عشان الأربعة يبانوا جنب بعض.
--   * **قيد واحد للشهر** (سطر لكل حساب + طرف + عملة + سطر أرباح بمجموعها + سطر خسائر بمجموعها) والعكسي زيه بالظبط
--     بالعكس · الترقيم ``REV-2026-00001``.
--   * **ديسمبر**: القيد العكسي 01/01 من السنة الجاية ← **الترحيل ممنوع لحد ما السنة الجاية تتعمل** (وتبقى مفتوحة).
--   * مسودة ← ترحيل (القيدين مع بعض) · «إلغاء الترحيل» لآخر شهر بس (بيلغي القيدين) · المسودة بتتمسح (ورقمها بيرجع) ·
--     **المسودة بتمنع إقفال السنة** · السنة المقفولة ممنوعة · row_version.
-- الحساب نفسه في البرنامج (``FxRevaluationService``) — والقاعدة بتحمي اللي فوق + الإجماليات = السطور + السطر محسوب صح
-- (بعد التقييم = الرصيد بالعملة × السعر · الفرق = بعد − الدفتري) + سعر السطر = سعر المستند + المرحّل ليه القيدين
-- بنفس الإجمالي وفي تواريخهم.

-- ---------------------------------------------------------------------------
-- 1) الحسابات: 4304 / 5404 جداد + «محققة» على 4301 / 5401 + المفتاحين الافتراضيين
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    p  acc.accounts%ROWTYPE;
BEGIN
    SELECT * INTO p FROM acc.accounts WHERE code = '43' AND NOT is_leaf AND is_active AND account_type = 'revenue';
    IF FOUND AND NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = '4304') THEN
        INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                  cash_flow, is_system, is_active)
        VALUES ('4304', 'فروق عملة غير محققة — دائنة', 'Unrealized FX Gains', p.id, true, 'revenue', 'cr',
                'other_rev', 'op', false, true);
    END IF;
    SELECT * INTO p FROM acc.accounts WHERE code = '54' AND NOT is_leaf AND is_active AND account_type = 'expense';
    IF FOUND AND NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = '5404') THEN
        INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                  cash_flow, is_system, is_active)
        VALUES ('5404', 'فروق عملة غير محققة — مدينة', 'Unrealized FX Losses', p.id, true, 'expense', 'dr',
                'finance_exp', 'op', false, true);
    END IF;
END $$;

-- الاسم بس (الكود والدور ثابتين — حسابات نظامية) · ولو المستخدم كان غيّر الاسم بإيده مانلمسوش.
UPDATE acc.accounts SET name_ar = 'فروق عملة دائنة — محققة', name_en = 'Realized FX Gains'
 WHERE code = '4301' AND name_ar = 'فروق عملة دائنة';
UPDATE acc.accounts SET name_ar = 'فروق عملة مدينة — محققة', name_en = 'Realized FX Losses'
 WHERE code = '5401' AND name_ar = 'فروق عملة مدينة';

UPDATE acc.default_accounts SET name_ar = 'فروق عملة دائنة — محققة', used_in = 'سداد / تحصيل بعملة (محققة)'
 WHERE key = 'fx_gain';
UPDATE acc.default_accounts SET name_ar = 'فروق عملة مدينة — محققة', used_in = 'سداد / تحصيل بعملة (محققة)'
 WHERE key = 'fx_loss';
INSERT INTO acc.default_accounts (key, group_code, name_ar, account_type, role_code, used_in, sort_order, account_id)
VALUES ('fx_unreal_gain', 'fx', 'فروق عملة غير محققة — دائنة', 'revenue', NULL, 'إعادة تقييم العملات (10ب)',
        (SELECT max(sort_order) + 1 FROM acc.default_accounts),
        (SELECT id FROM acc.accounts WHERE code = '4304' AND is_leaf AND is_active AND account_type = 'revenue')),
       ('fx_unreal_loss', 'fx', 'فروق عملة غير محققة — مدينة', 'expense', NULL, 'إعادة تقييم العملات (10ب)',
        (SELECT max(sort_order) + 2 FROM acc.default_accounts),
        (SELECT id FROM acc.accounts WHERE code = '5404' AND is_leaf AND is_active AND account_type = 'expense'));

UPDATE acc.posting_rules SET name_ar = 'فروق عملة دائنة — محققة' WHERE role = 'fx_gain' AND default_key = 'fx_gain';
UPDATE acc.posting_rules SET name_ar = 'فروق عملة مدينة — محققة' WHERE role = 'fx_loss' AND default_key = 'fx_loss';

-- ---------------------------------------------------------------------------
-- 2) الترقيم + نوعين مستند في القيود (التقييم والعكسي — قيد واحد لكل مستند ونوع: 0031) + قواعد الترحيل
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('fx_revaluation', 'إعادة تقييم العملات الأجنبية', 'REV', 5);

INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('fx_revaluation',     'إعادة تقييم العملات',      (SELECT max(sort_order) + 1 FROM acc.posting_doc_types)),
    ('fx_revaluation_rev', 'عكس إعادة تقييم العملات', (SELECT max(sort_order) + 2 FROM acc.posting_doc_types));

-- «balance» = فرق الرصيد بإشارته (موجب = مدين في التقييم · السالب بيقلب الجنب) والطرف زي سطور القيود الأصلية.
INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('fx_revaluation',     'balance', 'الرصيد بالعملة الأجنبية',       'dr', 'given',   NULL,             NULL, NULL, 1),
    ('fx_revaluation',     'loss',    'فروق عملة غير محققة — مدينة',  'dr', 'default', 'fx_unreal_loss', NULL, NULL, 2),
    ('fx_revaluation',     'gain',    'فروق عملة غير محققة — دائنة',  'cr', 'default', 'fx_unreal_gain', NULL, NULL, 3),
    ('fx_revaluation_rev', 'balance', 'الرصيد بالعملة الأجنبية',       'cr', 'given',   NULL,             NULL, NULL, 1),
    ('fx_revaluation_rev', 'gain',    'فروق عملة غير محققة — دائنة',  'dr', 'default', 'fx_unreal_gain', NULL, NULL, 2),
    ('fx_revaluation_rev', 'loss',    'فروق عملة غير محققة — مدينة',  'cr', 'default', 'fx_unreal_loss', NULL, NULL, 3);

-- ---------------------------------------------------------------------------
-- 3) الجداول
-- ---------------------------------------------------------------------------
CREATE TABLE acc.fx_revaluations (
    id              integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    period          date           NOT NULL,                        -- أول يوم في الشهر
    entry_date      date           NOT NULL,                        -- آخر يوم في الشهر = قيد التقييم (الـ trigger)
    reverse_date    date           NOT NULL,                        -- أول يوم في الشهر اللي بعده = القيد العكسي
    fiscal_year_id  integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    doc_no          varchar(30)    NOT NULL,                        -- REV-2026-00001 (الـ trigger بيصرفه مع أول حفظ)
    status          varchar(10)    NOT NULL DEFAULT 'draft',
    line_count      integer        NOT NULL DEFAULT 0,              -- عدد الأرصدة الأجنبية
    total_gain      numeric(18,2)  NOT NULL DEFAULT 0,              -- أرباح غير محققة (4304)
    total_loss      numeric(18,2)  NOT NULL DEFAULT 0,              -- خسائر غير محققة (5404)
    created_by      integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    posted_at       timestamptz,
    posted_by       integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at      timestamptz    NOT NULL DEFAULT now(),
    updated_at      timestamptz    NOT NULL DEFAULT now(),
    row_version     integer        NOT NULL DEFAULT 1 CONSTRAINT fx_revaluations_row_version_chk CHECK (row_version > 0),
    CONSTRAINT fx_revaluations_period_unique UNIQUE (period),
    CONSTRAINT fx_revaluations_no_unique UNIQUE (doc_no),
    CONSTRAINT fx_revaluations_period_chk CHECK (extract(day FROM period) = 1),
    CONSTRAINT fx_revaluations_date_chk CHECK (entry_date = (period + interval '1 month' - interval '1 day')::date
                                               AND reverse_date = (period + interval '1 month')::date),
    CONSTRAINT fx_revaluations_status_chk CHECK (status IN ('draft', 'posted')),
    CONSTRAINT fx_revaluations_totals_chk CHECK (line_count >= 0 AND total_gain >= 0 AND total_loss >= 0),
    CONSTRAINT fx_revaluations_posted_chk CHECK ((status = 'posted') = (posted_at IS NOT NULL))
);
COMMENT ON TABLE acc.fx_revaluations IS
    'إعادة تقييم العملات الأجنبية: مستند لأي آخر شهر (REV) — مسودة ← مرحّل بقيد تقييم آخر الشهر + قيد عكسي أول '
    'الشهر الجاي · الفرق على 4304 / 5404 · الشهر مرة واحدة ومش قبل آخر شهر مترحّل';

-- أسعار الإقفال المحفوظة في المستند (التعديل هنا بس — «أسعار الصرف» مابتتغيّرش).
CREATE TABLE acc.fx_revaluation_rates (
    revaluation_id  integer        NOT NULL REFERENCES acc.fx_revaluations (id) ON DELETE CASCADE,
    currency_code   char(3)        NOT NULL REFERENCES core.currencies (code) ON DELETE RESTRICT,
    rate            numeric(18,6)  NOT NULL,                        -- سعر الإقفال (بالجنيه للوحدة)
    auto_rate       numeric(18,6),                                  -- اللي جه من «أسعار الصرف» (core.rate_on)
    auto_rate_date  date,                                           -- تاريخ السعر ده (أقدم من آخر الشهر ← تنبيه)
    is_manual       boolean        NOT NULL DEFAULT false,          -- اتعدّل في الشاشة
    PRIMARY KEY (revaluation_id, currency_code),
    CONSTRAINT fx_revaluation_rates_rate_chk CHECK (rate > 0 AND (auto_rate IS NULL OR auto_rate > 0)),
    CONSTRAINT fx_revaluation_rates_auto_chk CHECK ((auto_rate IS NULL) = (auto_rate_date IS NULL)
                                                    AND (is_manual OR (auto_rate IS NOT NULL AND rate = auto_rate)))
);
CREATE INDEX fx_revaluation_rates_currency_idx ON acc.fx_revaluation_rates (currency_code);
COMMENT ON TABLE acc.fx_revaluation_rates IS
    'أسعار الإقفال بتاعة مستند إعادة التقييم — من «أسعار الصرف» (auto_rate) أو اتعدّلت في المستند (is_manual)';

-- سطر لكل (حساب + طرف + عملة) — المبالغ بإشارتها (موجب = مدين).
CREATE TABLE acc.fx_revaluation_lines (
    id              bigint         GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revaluation_id  integer        NOT NULL REFERENCES acc.fx_revaluations (id) ON DELETE CASCADE,
    account_id      integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    customer_id     integer        REFERENCES party.customers (id) ON DELETE RESTRICT,
    supplier_id     integer        REFERENCES party.suppliers (id) ON DELETE RESTRICT,
    employee_id     integer        REFERENCES party.employees (id) ON DELETE RESTRICT,
    partner_id      integer        REFERENCES party.partners (id) ON DELETE RESTRICT,
    currency_code   char(3)        NOT NULL REFERENCES core.currencies (code) ON DELETE RESTRICT,
    balance_fc      numeric(18,2)  NOT NULL,                        -- الرصيد بالعملة (موجب مدين · سالب دائن)
    book_amount     numeric(18,2)  NOT NULL,                        -- الدفتري بالجنيه (بسعر يوم كل حركة)
    rate            numeric(18,6)  NOT NULL,                        -- سعر الإقفال (= سعر المستند للعملة)
    new_amount      numeric(18,2)  NOT NULL,                        -- بعد التقييم = الرصيد بالعملة × السعر
    diff            numeric(18,2)  NOT NULL,                        -- الفرق (موجب مكسب · سالب خسارة)
    CONSTRAINT fx_revaluation_lines_fc_chk CHECK (balance_fc <> 0 AND rate > 0),
    CONSTRAINT fx_revaluation_lines_calc_chk CHECK (new_amount = round(balance_fc * rate, 2)
                                                    AND diff = new_amount - book_amount),
    CONSTRAINT fx_revaluation_lines_party_chk CHECK (num_nonnulls(customer_id, supplier_id, employee_id, partner_id) <= 1)
);
COMMENT ON TABLE acc.fx_revaluation_lines IS
    'سطور إعادة التقييم: لكل حساب + طرف + عملة — الرصيد بالعملة · الدفتري · السعر · بعد التقييم · الفرق';

-- نفس الرصيد مايتكررش في المستند (والـ revaluation_id أول عمود — بيخدم الـ FK).
CREATE UNIQUE INDEX fx_revaluation_lines_key_unique ON acc.fx_revaluation_lines
    (revaluation_id, account_id, coalesce(customer_id, 0), coalesce(supplier_id, 0), coalesce(employee_id, 0),
     coalesce(partner_id, 0), currency_code);
CREATE INDEX fx_revaluation_lines_account_idx ON acc.fx_revaluation_lines (account_id);
CREATE INDEX fx_revaluation_lines_customer_idx ON acc.fx_revaluation_lines (customer_id) WHERE customer_id IS NOT NULL;
CREATE INDEX fx_revaluation_lines_supplier_idx ON acc.fx_revaluation_lines (supplier_id) WHERE supplier_id IS NOT NULL;
CREATE INDEX fx_revaluation_lines_employee_idx ON acc.fx_revaluation_lines (employee_id) WHERE employee_id IS NOT NULL;
CREATE INDEX fx_revaluation_lines_partner_idx ON acc.fx_revaluation_lines (partner_id) WHERE partner_id IS NOT NULL;
CREATE INDEX fx_revaluation_lines_currency_idx ON acc.fx_revaluation_lines (currency_code);

CREATE INDEX fx_revaluations_year_idx ON acc.fx_revaluations (fiscal_year_id, status);
CREATE INDEX fx_revaluations_created_by_idx ON acc.fx_revaluations (created_by);
CREATE INDEX fx_revaluations_posted_by_idx ON acc.fx_revaluations (posted_by);
CREATE INDEX fx_revaluations_status_idx ON acc.fx_revaluations (status, period);

-- رقم المسودة اللي اتمسحت بيرجع للمسودة الجاية في نفس السنة (زي 0063 — مفيش فجوة في الترقيم).
CREATE TABLE acc.fx_revaluation_free_numbers (
    doc_no          varchar(30)    PRIMARY KEY,
    fiscal_year_id  integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    created_at      timestamptz    NOT NULL DEFAULT now()
);
CREATE INDEX fx_revaluation_free_numbers_year_idx ON acc.fx_revaluation_free_numbers (fiscal_year_id, doc_no);
COMMENT ON TABLE acc.fx_revaluation_free_numbers IS
    'أرقام REV لمسودات إعادة تقييم اتمسحت — أول مسودة جديدة في نفس السنة بتاخدها (مفيش فجوة في الترقيم)';

-- ---------------------------------------------------------------------------
-- 4) الحماية — المستند
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.fx_revaluations_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y     core.fiscal_years%ROWTYPE;
    ry    core.fiscal_years%ROWTYPE;
    last  record;
    lbl   text;
BEGIN
    -- جهازين في نفس اللحظة: الإضافة والترحيل وإلغاؤه والمسح بالدور.
    PERFORM pg_advisory_xact_lock(hashtext('acc.fx_revaluations'));

    IF TG_OP <> 'INSERT' THEN
        lbl := 'تقييم ' || acc.depreciation_month_name(OLD.period) || ' (' || OLD.doc_no || ')';
        SELECT * INTO y FROM core.fiscal_years WHERE id = OLD.fiscal_year_id FOR SHARE;
        IF y.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — % مايتغيّرش.', y.year_code, lbl;
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'posted' THEN
            RAISE EXCEPTION '% مرحّل — مايتمسحش (الغي ترحيله الأول).', lbl;
        END IF;
        INSERT INTO acc.fx_revaluation_free_numbers (doc_no, fiscal_year_id) VALUES (OLD.doc_no, OLD.fiscal_year_id);
        RETURN OLD;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF (NEW.period, NEW.entry_date, NEW.reverse_date, NEW.fiscal_year_id, NEW.doc_no, NEW.created_by,
            NEW.created_at)
           IS DISTINCT FROM (OLD.period, OLD.entry_date, OLD.reverse_date, OLD.fiscal_year_id, OLD.doc_no,
                             OLD.created_by, OLD.created_at)
        THEN
            RAISE EXCEPTION 'شهر مستند إعادة التقييم ورقمه ثابتين.';
        END IF;
        IF OLD.status = 'posted' AND NEW.status = 'posted' THEN
            IF (NEW.line_count, NEW.total_gain, NEW.total_loss, NEW.posted_by, NEW.posted_at)
               IS DISTINCT FROM (OLD.line_count, OLD.total_gain, OLD.total_loss, OLD.posted_by, OLD.posted_at) THEN
                RAISE EXCEPTION '% مرحّل — أرقامه ماتتغيّرش (الغي ترحيله الأول).', lbl;
            END IF;
        ELSIF OLD.status = 'posted' THEN
            -- إلغاء الترحيل: آخر شهر بس (والقيد العكسي في سنة مفتوحة).
            SELECT period, doc_no INTO last FROM acc.fx_revaluations WHERE period > OLD.period ORDER BY period LIMIT 1;
            IF FOUND THEN
                RAISE EXCEPTION 'إلغاء الترحيل لآخر شهر بس — بعد % فيه تقييم % (%): الغيه / امسحه الأول.', lbl,
                    acc.depreciation_month_name(last.period), last.doc_no;
            END IF;
            SELECT * INTO ry FROM core.fiscal_years WHERE OLD.reverse_date BETWEEN start_date AND end_date FOR SHARE;
            IF ry.status = 'closed' THEN
                RAISE EXCEPTION 'السنة المالية % (فيها القيد العكسي بتاريخ %) مقفولة — % مايتلغاش ترحيله.',
                    ry.year_code, to_char(OLD.reverse_date, 'DD/MM/YYYY'), lbl;
            END IF;
            IF (NEW.line_count, NEW.total_gain, NEW.total_loss)
               IS DISTINCT FROM (OLD.line_count, OLD.total_gain, OLD.total_loss) THEN
                RAISE EXCEPTION 'إلغاء الترحيل بيرجّع الشهر مسودة بس — إعادة الحساب بعد كده.';
            END IF;
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
        ELSIF NEW.status = 'posted' THEN
            -- الترحيل: مش قبل آخر شهر مترحّل · السنة اللي فيها القيد العكسي موجودة ومفتوحة (ديسمبر ← السنة الجاية).
            SELECT period, doc_no INTO last FROM acc.fx_revaluations
             WHERE status = 'posted' AND period > OLD.period ORDER BY period DESC LIMIT 1;
            IF FOUND THEN
                RAISE EXCEPTION 'مينفعش تقيّم % — آخر تقييم مترحّل % (%) (مش قبله).',
                    acc.depreciation_month_name(OLD.period), acc.depreciation_month_name(last.period), last.doc_no;
            END IF;
            SELECT * INTO ry FROM core.fiscal_years WHERE OLD.reverse_date BETWEEN start_date AND end_date FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'القيد العكسي بتاريخ % — السنة المالية بتاعته لسه مااتعملتش. اعملها من «السنة المالية والفترات» الأول.',
                    to_char(OLD.reverse_date, 'DD/MM/YYYY');
            END IF;
            IF ry.status = 'closed' THEN
                RAISE EXCEPTION 'القيد العكسي بتاريخ % — السنة المالية % مقفولة.', to_char(OLD.reverse_date, 'DD/MM/YYYY'),
                    ry.year_code;
            END IF;
            NEW.posted_at := now();
        ELSE
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
        END IF;
        NEW.updated_at := now();
        RETURN NEW;
    END IF;

    -- الإضافة: مسودة · أول يوم في الشهر · التواريخ · سنة مفتوحة · مسودة واحدة · مش قبل آخر مترحّل · الرقم.
    IF NEW.status <> 'draft' THEN
        RAISE EXCEPTION 'مستند إعادة التقييم بيتحفظ مسودة الأول (وبعدين يترحّل).';
    END IF;
    NEW.period := date_trunc('month', NEW.period)::date;
    NEW.entry_date := (NEW.period + interval '1 month' - interval '1 day')::date;
    NEW.reverse_date := (NEW.period + interval '1 month')::date;
    SELECT * INTO y FROM core.fiscal_years WHERE NEW.entry_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.entry_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش قيد فيها.', y.year_code;
    END IF;
    NEW.fiscal_year_id := y.id;
    SELECT period, doc_no INTO last FROM acc.fx_revaluations WHERE status = 'draft' LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'فيه مسودة تقييم % (%) لسه مااترحّلتش — رحّلها أو امسحها الأول.',
            acc.depreciation_month_name(last.period), last.doc_no;
    END IF;
    SELECT period, doc_no INTO last FROM acc.fx_revaluations WHERE status = 'posted' ORDER BY period DESC LIMIT 1;
    IF FOUND AND NEW.period = last.period THEN
        RAISE EXCEPTION '% اتقيّم واترحّل قبل كده (%).', acc.depreciation_month_name(last.period), last.doc_no;
    END IF;
    IF FOUND AND NEW.period < last.period THEN
        RAISE EXCEPTION 'مينفعش تقيّم % — آخر تقييم مترحّل % (%) (مش قبله).', acc.depreciation_month_name(NEW.period),
            acc.depreciation_month_name(last.period), last.doc_no;
    END IF;
    DELETE FROM acc.fx_revaluation_free_numbers
     WHERE doc_no = (SELECT min(doc_no) FROM acc.fx_revaluation_free_numbers WHERE fiscal_year_id = y.id)
    RETURNING doc_no INTO NEW.doc_no;
    IF NEW.doc_no IS NULL THEN
        NEW.doc_no := core.next_document_no('fx_revaluation', NEW.entry_date);    -- جوه قفل العدّاد
    END IF;
    NEW.posted_at := NULL;
    NEW.posted_by := NULL;
    NEW.line_count := 0;
    NEW.total_gain := 0;
    NEW.total_loss := 0;
    RETURN NEW;
END $$;

CREATE TRIGGER fx_revaluations_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.fx_revaluations
    FOR EACH ROW EXECUTE FUNCTION acc.fx_revaluations_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON acc.fx_revaluations
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();

-- ---------------------------------------------------------------------------
-- 5) الحماية — السطور والأسعار (بتتضاف وتتمسح والمستند مسودة بس · السطور مابتتعدّلش)
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.fx_revaluation_children_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    r     record;
    rid   integer;
    what  text := CASE WHEN TG_TABLE_NAME = 'fx_revaluation_lines' THEN 'سطور' ELSE 'أسعار' END;
BEGIN
    rid := CASE WHEN TG_OP = 'DELETE' THEN OLD.revaluation_id ELSE NEW.revaluation_id END;
    SELECT status, doc_no INTO r FROM acc.fx_revaluations WHERE id = rid;
    IF TG_OP = 'DELETE' THEN
        IF r.status = 'posted' THEN
            RAISE EXCEPTION '% تقييم % المرحّل مابتتمسحش (الغي ترحيله الأول).', what, r.doc_no;
        END IF;
        RETURN OLD;                                     -- المستند نفسه بيتمسح (cascade) أو إعادة حساب المسودة
    END IF;
    IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'fx_revaluation_lines' THEN
        RAISE EXCEPTION 'سطور إعادة التقييم مابتتعدّلش — «إعادة حساب» بتمسحها وتحسبها من جديد.';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.revaluation_id <> OLD.revaluation_id THEN
        RAISE EXCEPTION 'سعر الإقفال مايتنقلش لمستند تاني.';
    END IF;
    IF r.status IS DISTINCT FROM 'draft' THEN
        RAISE EXCEPTION 'مستند إعادة التقييم % مش مسودة — % مابتتغيّرش.', r.doc_no, what;
    END IF;
    IF (SELECT is_base FROM core.currencies WHERE code = NEW.currency_code) THEN
        RAISE EXCEPTION 'العملة % هي العملة الأساسية — مابتتقيّمش.', NEW.currency_code;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER fx_revaluation_lines_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.fx_revaluation_lines
    FOR EACH ROW EXECUTE FUNCTION acc.fx_revaluation_children_guard();
CREATE TRIGGER fx_revaluation_rates_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.fx_revaluation_rates
    FOR EACH ROW EXECUTE FUNCTION acc.fx_revaluation_children_guard();

-- ---------------------------------------------------------------------------
-- 6) آخر الـ transaction: الإجماليات = السطور · سعر كل سطر = سعر المستند لعملته · المرحّل ليه القيدين (التقييم
--    آخر الشهر والعكسي أول اللي بعده) مرحّلين بنفس الإجمالي (والصفر من غير قيود) · المسودة مالهاش قيود.
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.fx_revaluation_check(p_id integer) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v    record;
    e    record;
    n    integer;
    g    numeric;
    l    numeric;
    bad  record;
    t    text;
BEGIN
    SELECT id, doc_no, status, line_count, total_gain, total_loss, entry_date, reverse_date INTO v
      FROM acc.fx_revaluations WHERE id = p_id;
    IF v.id IS NULL THEN
        RETURN;                                          -- اتمسح في نفس الـ transaction
    END IF;
    SELECT count(*), coalesce(sum(diff) FILTER (WHERE diff > 0), 0), coalesce(-sum(diff) FILTER (WHERE diff < 0), 0)
      INTO n, g, l FROM acc.fx_revaluation_lines WHERE revaluation_id = v.id;
    IF n <> v.line_count OR g <> v.total_gain OR l <> v.total_loss THEN
        RAISE EXCEPTION 'تقييم %: الإجماليات (% رصيد — أرباح % · خسائر %) مش زي السطور (% رصيد — أرباح % · خسائر %).',
            v.doc_no, v.line_count, v.total_gain, v.total_loss, n, g, l;
    END IF;
    SELECT x.currency_code, x.rate, r.rate AS doc_rate INTO bad FROM acc.fx_revaluation_lines x
      LEFT JOIN acc.fx_revaluation_rates r ON r.revaluation_id = x.revaluation_id AND r.currency_code = x.currency_code
     WHERE x.revaluation_id = v.id AND x.rate IS DISTINCT FROM r.rate LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'تقييم %: سعر % في السطور (%) مش سعر الإقفال في المستند (%) — دوس «إعادة حساب».', v.doc_no,
            bad.currency_code, bad.rate, coalesce(bad.doc_rate::text, 'مش موجود');
    END IF;
    FOREACH t IN ARRAY ARRAY['fx_revaluation', 'fx_revaluation_rev'] LOOP
        SELECT status, total_debit, entry_date INTO e FROM acc.journal_entries WHERE source_type = t AND source_id = v.id;
        IF v.status = 'posted' AND v.total_gain + v.total_loss > 0 THEN
            IF e.status IS DISTINCT FROM 'posted' THEN
                RAISE EXCEPTION 'تقييم % مرحّل من غير %— الترحيل لازم يعمل القيدين في نفس العملية.', v.doc_no,
                    CASE WHEN t = 'fx_revaluation' THEN 'قيد التقييم ' ELSE 'القيد العكسي ' END;
            END IF;
            IF e.total_debit <> v.total_gain + v.total_loss THEN
                RAISE EXCEPTION 'قيد % مبلغه % مش زي إجمالي التقييم % (أرباح + خسائر).', v.doc_no, e.total_debit,
                    v.total_gain + v.total_loss;
            END IF;
            IF e.entry_date <> (CASE WHEN t = 'fx_revaluation' THEN v.entry_date ELSE v.reverse_date END) THEN
                RAISE EXCEPTION 'قيد % تاريخه % — التقييم آخر الشهر والعكسي أول الشهر اللي بعده.', v.doc_no,
                    to_char(e.entry_date, 'DD/MM/YYYY');
            END IF;
        ELSIF e.status IS NOT NULL THEN
            RAISE EXCEPTION 'تقييم % % وليه قيد — القيود لازم تتمسح في نفس العملية.', v.doc_no,
                CASE WHEN v.status = 'draft' THEN 'مسودة' ELSE 'بصفر' END;
        END IF;
    END LOOP;
END $$;

CREATE FUNCTION acc.fx_revaluation_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME = 'fx_revaluations' THEN
        PERFORM acc.fx_revaluation_check(NEW.id);
    ELSIF TG_OP = 'DELETE' THEN
        PERFORM acc.fx_revaluation_check(OLD.revaluation_id);
    ELSE
        PERFORM acc.fx_revaluation_check(NEW.revaluation_id);
    END IF;
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER fx_revaluations_check_trg AFTER INSERT OR UPDATE ON acc.fx_revaluations
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION acc.fx_revaluation_check_trg();
CREATE CONSTRAINT TRIGGER fx_revaluation_lines_check_trg AFTER INSERT OR DELETE ON acc.fx_revaluation_lines
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION acc.fx_revaluation_check_trg();
CREATE CONSTRAINT TRIGGER fx_revaluation_rates_check_trg AFTER INSERT OR UPDATE OR DELETE ON acc.fx_revaluation_rates
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION acc.fx_revaluation_check_trg();

-- ---------------------------------------------------------------------------
-- 7) السنة المالية: مسودة إعادة التقييم بتمنع القفل (وتغيير المدة) — نفس 0064 + acc.fx_revaluations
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
                                    ['acc.depreciation_runs', 'entry_date'], ['acc.asset_disposals', 'disposal_date'],
                                    ['acc.fx_revaluations', 'entry_date']];
BEGIN
    IF (NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date) THEN
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND %I NOT BETWEEN $2 AND $3', t[1], t[2])
                INTO c USING OLD.id, NEW.start_date, NEW.end_date;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'فيه % سند (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك وبيع أصول وتقييم عملات) في السنة % تاريخه برّا المدة الجديدة — مينفعش تغيّر التواريخ كده.',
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
            RAISE EXCEPTION 'السنة المالية % فيها % سند مسودة (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك وبيع أصول وتقييم عملات) — رحّلهم أو امسحهم قبل القفل.',
                OLD.year_code, n;
        END IF;
    END IF;
    RETURN NEW;
END $$;
