-- 0063: «الإهلاك» — القيد الشهري للأصول الثابتة (المرحلة 10ب — البند التاني، النموذج 1 من
--       mockups/phase10b/03_depreciation.html، اختيار المستخدم 2026-12-07).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-07):
--   * **شهر واحد كل مرة وبالترتيب** (ديسمبر مايترحّلش قبل نوفمبر) — أول مستند خالص أي شهر، وبعده الشهر اللي بعده.
--   * **قيد واحد للشهر كله**: مدين مصروف إهلاك الفئة (5211 افتراضي) / دائن مجمع إهلاك كل فئة — مجمّع بالحساب،
--     وتفاصيل كل أصل محفوظة في سطور المستند.
--   * **مسودة الأول وبعدين ترحيل**: «حفظ مسودة» = الشهر بيتحسب ويتحفظ برقم DEP-2026-00001 · «ترحيل» = القيد ·
--     «إلغاء الترحيل» لآخر شهر بس والشهر بيرجع مسودة · المسودة بتتمسح (ورقمها بيرجع للمسودة الجاية — مفيش فجوة) ·
--     مسودة الإهلاك بتمنع إقفال السنة.
--   * **الأصل المتأخر** (اتسجّل في نوفمبر وبداية إهلاكه أغسطس): الشهور اللي فاتته بتتحسب كلها مع أول شهر يترحّل —
--     كل شهر سطر لوحده (``period`` = الشهر اللي السطر بيغطيه) والقيد بتاريخ الشهر اللي بيترحّل.
--   * **«إيقاف الإهلاك مؤقتاً»**: الأصل الموقوف بيتخطّى (سطر ``frozen`` بصفر عشان الشهر يتحسب «اتخطّى»)، ولما يرجع
--     **يكمّل جدوله من مكانه** — ``row_no`` = رقم الصف في جدول إهلاك الأصل (العمر بيطول ومفيش شهر بيضيع).
--   * كل الأصول المستحقة بتدخل من غير ☑ · تاريخ القيد آخر يوم في الشهر.
-- الحساب نفسه في البرنامج (``DepreciationService`` جوه قفل الأصول) — والقاعدة بتحمي:
--   نفس الأصل مايتهلكش عن نفس الشهر مرتين (unique (asset, period)) ولا نفس صف جدوله مرتين (unique (asset, row_no))
--   حتى لو جهازين · المسودة (الأصل) مابتتهلكش · الموقوف لأ · المجموع + مجمع أول المدة ≤ التكلفة − الخردة ·
--   الشهر في سنة مقفولة ممنوع · الترتيب · المرحّل ليه قيد بنفس الإجمالي (آخر الـ transaction) ·
--   **وإلغاء ترحيل أصل عليه إهلاك مرحّل ممنوع**.

-- ---------------------------------------------------------------------------
-- 1) الترقيم + نوع المستند + قواعد الترحيل
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('depreciation', 'إهلاك الأصول الثابتة', 'DEP', 5);

INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('depreciation', 'إهلاك الأصول الثابتة', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));

INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('depreciation', 'expense', 'مصروف الإهلاك', 'dr', 'given', NULL, NULL, NULL, 1),
    ('depreciation', 'accum',   'مجمع الإهلاك',  'cr', 'given', NULL, NULL, NULL, 2);

-- ---------------------------------------------------------------------------
-- 2) الجداول
-- ---------------------------------------------------------------------------
CREATE TABLE acc.depreciation_runs (
    id              integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    period          date           NOT NULL,                        -- أول يوم في الشهر
    entry_date      date           NOT NULL,                        -- آخر يوم في الشهر (الـ trigger بيحطه)
    fiscal_year_id  integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    doc_no          varchar(30)    NOT NULL,                        -- DEP-2026-00001 (الـ trigger بيصرفه مع أول حفظ)
    status          varchar(10)    NOT NULL DEFAULT 'draft',
    asset_count     integer        NOT NULL DEFAULT 0,              -- الأصول اللي ليها إهلاك في الشهر
    total_amount    numeric(18,2)  NOT NULL DEFAULT 0,
    created_by      integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    posted_at       timestamptz,
    posted_by       integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at      timestamptz    NOT NULL DEFAULT now(),
    updated_at      timestamptz    NOT NULL DEFAULT now(),
    row_version     integer        NOT NULL DEFAULT 1 CONSTRAINT depreciation_runs_row_version_chk CHECK (row_version > 0),
    CONSTRAINT depreciation_runs_period_unique UNIQUE (period),
    CONSTRAINT depreciation_runs_no_unique UNIQUE (doc_no),
    CONSTRAINT depreciation_runs_period_chk CHECK (extract(day FROM period) = 1),
    CONSTRAINT depreciation_runs_date_chk CHECK (entry_date = (period + interval '1 month' - interval '1 day')::date),
    CONSTRAINT depreciation_runs_status_chk CHECK (status IN ('draft', 'posted')),
    CONSTRAINT depreciation_runs_totals_chk CHECK (asset_count >= 0 AND total_amount >= 0),
    CONSTRAINT depreciation_runs_posted_chk CHECK ((status = 'posted') = (posted_at IS NOT NULL))
);
COMMENT ON TABLE acc.depreciation_runs IS
    'إهلاك الأصول الثابتة: مستند لكل شهر (DEP) — مسودة ← مرحّل بقيد واحد (مدين مصروف الفئة / دائن مجمعها) · '
    'بالترتيب · إلغاء الترحيل لآخر شهر بس';

CREATE TABLE acc.depreciation_lines (
    id                  bigint         GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id              integer        NOT NULL REFERENCES acc.depreciation_runs (id) ON DELETE CASCADE,
    asset_id            integer        NOT NULL REFERENCES acc.fixed_assets (id) ON DELETE RESTRICT,
    category_id         integer        NOT NULL REFERENCES acc.asset_categories (id) ON DELETE RESTRICT,
    period              date           NOT NULL,                    -- الشهر اللي السطر بيغطيه (المتأخر: شهور قبل المستند)
    -- depr إهلاك (row_no = رقم الصف في جدول الأصل من 0 — بعد «مجمع أول المدة» للقديم) · frozen الأصل موقوف (صفر)
    kind                varchar(10)    NOT NULL,
    row_no              integer,
    amount              numeric(18,2)  NOT NULL,
    expense_account_id  integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    accum_account_id    integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    CONSTRAINT depreciation_lines_asset_period_unique UNIQUE (asset_id, period),
    CONSTRAINT depreciation_lines_asset_row_unique UNIQUE (asset_id, row_no),
    CONSTRAINT depreciation_lines_period_chk CHECK (extract(day FROM period) = 1),
    CONSTRAINT depreciation_lines_kind_chk CHECK (
        (kind = 'depr' AND row_no IS NOT NULL AND row_no >= 0 AND amount > 0)
        OR (kind = 'frozen' AND row_no IS NULL AND amount = 0))
);
COMMENT ON TABLE acc.depreciation_lines IS
    'سطور الإهلاك: لكل أصل لكل شهر اتغطّى — المبلغ وصف جدوله وحسابات فئته (depr) أو «موقوف» بصفر (frozen)';

-- index على كل FK وعلى البحث.
CREATE INDEX depreciation_runs_year_idx ON acc.depreciation_runs (fiscal_year_id, status);
CREATE INDEX depreciation_runs_created_by_idx ON acc.depreciation_runs (created_by);
CREATE INDEX depreciation_runs_posted_by_idx ON acc.depreciation_runs (posted_by);
CREATE INDEX depreciation_lines_run_idx ON acc.depreciation_lines (run_id);
CREATE INDEX depreciation_lines_category_idx ON acc.depreciation_lines (category_id);
CREATE INDEX depreciation_lines_expense_idx ON acc.depreciation_lines (expense_account_id);
CREATE INDEX depreciation_lines_accum_idx ON acc.depreciation_lines (accum_account_id);
-- asset_id: أول عمود في الـ unique (asset_id, period) — بيخدم الـ FK والبحث بالأصل.

-- رقم المسودة اللي اتمسحت بيرجع للمسودة الجاية في نفس السنة (العدّاد مابينزلش — 0006 — فمن غير كده تبقى فجوة).
CREATE TABLE acc.depreciation_free_numbers (
    doc_no          varchar(30)    PRIMARY KEY,
    fiscal_year_id  integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    created_at      timestamptz    NOT NULL DEFAULT now()
);
CREATE INDEX depreciation_free_numbers_year_idx ON acc.depreciation_free_numbers (fiscal_year_id, doc_no);
COMMENT ON TABLE acc.depreciation_free_numbers IS
    'أرقام DEP لمسودات إهلاك اتمسحت — أول مسودة جديدة في نفس السنة بتاخدها (مفيش فجوة في الترقيم)';

-- ---------------------------------------------------------------------------
-- 3) الحماية — المستند
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.depreciation_month_name(p date) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT (ARRAY['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر',
                  'نوفمبر', 'ديسمبر'])[extract(month FROM p)::integer] || ' ' || extract(year FROM p)::integer
$$;

CREATE FUNCTION acc.depreciation_runs_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y     core.fiscal_years%ROWTYPE;
    last  record;
    bad   record;
    lbl   text;
BEGIN
    -- جهازين في نفس اللحظة: الإضافة والترحيل وإلغاؤه والمسح بالدور (الترتيب بيتراجع على آخر حاجة اتحفظت).
    PERFORM pg_advisory_xact_lock(hashtext('acc.depreciation_runs'));

    IF TG_OP <> 'INSERT' THEN
        lbl := 'إهلاك ' || acc.depreciation_month_name(OLD.period) || ' (' || OLD.doc_no || ')';
        SELECT * INTO y FROM core.fiscal_years WHERE id = OLD.fiscal_year_id FOR SHARE;
        IF y.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — % مايتغيّرش.', y.year_code, lbl;
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'posted' THEN
            RAISE EXCEPTION '% مرحّل — مايتمسحش (الغي ترحيله الأول).', lbl;
        END IF;
        INSERT INTO acc.depreciation_free_numbers (doc_no, fiscal_year_id) VALUES (OLD.doc_no, OLD.fiscal_year_id);
        RETURN OLD;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF (NEW.period, NEW.entry_date, NEW.fiscal_year_id, NEW.doc_no, NEW.created_by, NEW.created_at)
           IS DISTINCT FROM (OLD.period, OLD.entry_date, OLD.fiscal_year_id, OLD.doc_no, OLD.created_by, OLD.created_at)
        THEN
            RAISE EXCEPTION 'شهر مستند الإهلاك ورقمه ثابتين.';
        END IF;
        IF OLD.status = 'posted' AND NEW.status = 'posted' THEN
            IF (NEW.asset_count, NEW.total_amount, NEW.posted_by, NEW.posted_at)
               IS DISTINCT FROM (OLD.asset_count, OLD.total_amount, OLD.posted_by, OLD.posted_at) THEN
                RAISE EXCEPTION '% مرحّل — أرقامه ماتتغيّرش (الغي ترحيله الأول).', lbl;
            END IF;
        ELSIF OLD.status = 'posted' THEN
            -- إلغاء الترحيل: آخر شهر بس.
            SELECT period, doc_no INTO last FROM acc.depreciation_runs WHERE period > OLD.period
             ORDER BY period LIMIT 1;
            IF FOUND THEN
                RAISE EXCEPTION 'إلغاء الترحيل لآخر شهر بس — بعد % فيه إهلاك % (%): الغيه / امسحه الأول.', lbl,
                    acc.depreciation_month_name(last.period), last.doc_no;
            END IF;
            IF (NEW.asset_count, NEW.total_amount) IS DISTINCT FROM (OLD.asset_count, OLD.total_amount) THEN
                RAISE EXCEPTION 'إلغاء الترحيل بيرجّع الشهر مسودة بس — إعادة الحساب بعد كده.';
            END IF;
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
        ELSIF NEW.status = 'posted' THEN
            -- الترحيل: اللي قبله كله مرحّل · أصول السطور لسه مرحّلة · الموقوف مالوش إهلاك.
            SELECT period, doc_no INTO last FROM acc.depreciation_runs
             WHERE period < OLD.period AND status <> 'posted' ORDER BY period LIMIT 1;
            IF FOUND THEN
                RAISE EXCEPTION 'الإهلاك بالترتيب — رحّل % (%) الأول.', acc.depreciation_month_name(last.period),
                    last.doc_no;
            END IF;
            SELECT f.code, f.status, f.depreciation_frozen, l.kind INTO bad
              FROM acc.depreciation_lines l JOIN acc.fixed_assets f ON f.id = l.asset_id
             WHERE l.run_id = OLD.id AND (f.status <> 'posted' OR (l.kind = 'depr' AND f.depreciation_frozen))
             LIMIT 1;
            IF FOUND THEN
                RAISE EXCEPTION 'الأرقام اتغيّرت — الأصل % % بعد حفظ المسودة: دوس «إعادة حساب» قبل الترحيل.', bad.code,
                    CASE WHEN bad.status <> 'posted' THEN 'اتلغى ترحيله' ELSE 'اتوقف إهلاكه' END;
            END IF;
            NEW.posted_at := now();
        ELSE
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
        END IF;
        NEW.updated_at := now();
        RETURN NEW;
    END IF;

    -- الإضافة: مسودة · أول يوم في الشهر · تاريخ القيد آخر يوم · سنة مفتوحة · الترتيب · الرقم.
    IF NEW.status <> 'draft' THEN
        RAISE EXCEPTION 'مستند الإهلاك بيتحفظ مسودة الأول (وبعدين يترحّل).';
    END IF;
    NEW.period := date_trunc('month', NEW.period)::date;
    NEW.entry_date := (NEW.period + interval '1 month' - interval '1 day')::date;
    SELECT * INTO y FROM core.fiscal_years WHERE NEW.entry_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.entry_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش يترحّل فيها إهلاك.', y.year_code;
    END IF;
    NEW.fiscal_year_id := y.id;
    SELECT period, doc_no, status INTO last FROM acc.depreciation_runs ORDER BY period DESC LIMIT 1;
    IF FOUND THEN
        IF last.status <> 'posted' THEN
            RAISE EXCEPTION 'فيه مسودة إهلاك % (%) لسه مااترحّلتش — رحّلها أو امسحها الأول.',
                acc.depreciation_month_name(last.period), last.doc_no;
        END IF;
        IF NEW.period <> (last.period + interval '1 month')::date THEN
            RAISE EXCEPTION 'الإهلاك بالترتيب — آخر شهر اترحّل % (%)، فالجاي %.',
                acc.depreciation_month_name(last.period), last.doc_no,
                acc.depreciation_month_name((last.period + interval '1 month')::date);
        END IF;
    END IF;
    DELETE FROM acc.depreciation_free_numbers
     WHERE doc_no = (SELECT min(doc_no) FROM acc.depreciation_free_numbers WHERE fiscal_year_id = y.id)
    RETURNING doc_no INTO NEW.doc_no;
    IF NEW.doc_no IS NULL THEN
        NEW.doc_no := core.next_document_no('depreciation', NEW.entry_date);    -- جوه قفل العدّاد
    END IF;
    NEW.posted_at := NULL;
    NEW.posted_by := NULL;
    NEW.asset_count := 0;
    NEW.total_amount := 0;
    RETURN NEW;
END $$;

CREATE TRIGGER depreciation_runs_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.depreciation_runs
    FOR EACH ROW EXECUTE FUNCTION acc.depreciation_runs_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON acc.depreciation_runs
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();

-- ---------------------------------------------------------------------------
-- 4) الحماية — السطور (بتتضاف وتتمسح والمستند مسودة بس · مابتتعدّلش)
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.depreciation_lines_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    r      record;
    f      record;
    c      record;
    first  date;
    used   numeric;
BEGIN
    IF TG_OP = 'DELETE' THEN
        SELECT status, doc_no INTO r FROM acc.depreciation_runs WHERE id = OLD.run_id;
        IF r.status = 'posted' THEN
            RAISE EXCEPTION 'سطور إهلاك % المرحّل مابتتمسحش (الغي ترحيله الأول).', r.doc_no;
        END IF;
        RETURN OLD;                                     -- المستند نفسه بيتمسح (cascade) أو إعادة حساب المسودة
    END IF;
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'سطور الإهلاك مابتتعدّلش — «إعادة حساب» بتمسحها وتحسبها من جديد.';
    END IF;

    SELECT id, status, doc_no, period INTO r FROM acc.depreciation_runs WHERE id = NEW.run_id;
    IF r.status IS DISTINCT FROM 'draft' THEN
        RAISE EXCEPTION 'مستند الإهلاك % مش مسودة — مايتضافلوش سطور.', r.doc_no;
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

CREATE TRIGGER depreciation_lines_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.depreciation_lines
    FOR EACH ROW EXECUTE FUNCTION acc.depreciation_lines_guard();

-- ---------------------------------------------------------------------------
-- 5) آخر الـ transaction: الإجماليات = السطور · المرحّل ليه قيد مرحّل بنفس الإجمالي (والصفر من غير قيد) ·
--    المسودة مالهاش قيد.
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.depreciation_run_check(p_id integer) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v  record;
    e  record;
    n  integer;
    s  numeric;
BEGIN
    SELECT id, doc_no, status, asset_count, total_amount INTO v FROM acc.depreciation_runs WHERE id = p_id;
    IF v.id IS NULL THEN
        RETURN;                                          -- اتمسح في نفس الـ transaction
    END IF;
    SELECT count(DISTINCT asset_id) FILTER (WHERE kind = 'depr'), coalesce(sum(amount), 0) INTO n, s
      FROM acc.depreciation_lines WHERE run_id = v.id;
    IF n <> v.asset_count OR s <> v.total_amount THEN
        RAISE EXCEPTION 'إهلاك %: الإجماليات (% أصل — %) مش زي السطور (% أصل — %).', v.doc_no, v.asset_count,
            v.total_amount, n, s;
    END IF;
    SELECT status, total_debit INTO e FROM acc.journal_entries WHERE source_type = 'depreciation' AND source_id = v.id;
    IF v.status = 'posted' AND v.total_amount > 0 THEN
        IF e.status IS DISTINCT FROM 'posted' THEN
            RAISE EXCEPTION 'إهلاك % مرحّل من غير قيد — الترحيل لازم يعمل القيد في نفس العملية.', v.doc_no;
        END IF;
        IF e.total_debit <> v.total_amount THEN
            RAISE EXCEPTION 'قيد إهلاك % مبلغه % مش زي إجمالي الإهلاك %.', v.doc_no, e.total_debit, v.total_amount;
        END IF;
    ELSIF e.status IS NOT NULL THEN
        RAISE EXCEPTION 'إهلاك % % وليه قيد — القيد لازم يتمسح في نفس العملية.', v.doc_no,
            CASE WHEN v.status = 'draft' THEN 'مسودة' ELSE 'بصفر' END;
    END IF;
END $$;

CREATE FUNCTION acc.depreciation_runs_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM acc.depreciation_run_check(NEW.id);
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER depreciation_runs_check_trg AFTER INSERT OR UPDATE ON acc.depreciation_runs
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION acc.depreciation_runs_check_trg();

-- ---------------------------------------------------------------------------
-- 6) الأصل: ترحيله مايتلغيش وعليه إهلاك مرحّل (البيانات المالية بتاعته بقت أساس قيود)
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.fixed_assets_depreciation_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    r  record;
BEGIN
    IF OLD.status = 'posted' AND NEW.status <> 'posted' THEN
        SELECT max(l.period) AS last_period, count(*) AS n INTO r
          FROM acc.depreciation_lines l JOIN acc.depreciation_runs d ON d.id = l.run_id AND d.status = 'posted'
         WHERE l.asset_id = OLD.id AND l.kind = 'depr';
        IF r.n > 0 THEN
            RAISE EXCEPTION 'الأصل % عليه إهلاك مرحّل لحد % — ترحيله مايتلغيش. الغي ترحيل شهور الإهلاك الأول (من الآخر للأول).',
                OLD.code, acc.depreciation_month_name(r.last_period);
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER fixed_assets_depreciation_trg BEFORE UPDATE OF status ON acc.fixed_assets
    FOR EACH ROW EXECUTE FUNCTION acc.fixed_assets_depreciation_guard();

-- ---------------------------------------------------------------------------
-- 7) السنة المالية: مسودة الإهلاك بتمنع القفل (وتغيير المدة) — نفس 0060 + acc.depreciation_runs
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
                                    ['acc.depreciation_runs', 'entry_date']];
BEGIN
    IF (NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date) THEN
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND %I NOT BETWEEN $2 AND $3', t[1], t[2])
                INTO c USING OLD.id, NEW.start_date, NEW.end_date;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'فيه % سند (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك) في السنة % تاريخه برّا المدة الجديدة — مينفعش تغيّر التواريخ كده.',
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
            RAISE EXCEPTION 'السنة المالية % فيها % سند مسودة (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك) — رحّلهم أو امسحهم قبل القفل.',
                OLD.year_code, n;
        END IF;
    END IF;
    RETURN NEW;
END $$;
