-- 0058: «إقفال السنة» (المرحلة 10 — النموذج 10 من mockups/phase10/01_year_closing.html «تنبيه في الواجهة الرئيسية +
--       شاشة مختصرة»، اختيار المستخدم وردوده 2026-12-02).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم:
--   * **قيد الإقفال** (أوتوماتيك — source_type «year_closing» — قراية بس في «القيود اليومية»): **سطر لكل حساب فرعي
--     إيرادات / مصروفات** بيصفّره (من غير مراكز تكلفة ولا مشروعات) + سطر **«الأرباح المحتجزة» 33** بصافي الربح (دائن)
--     أو الخسارة (مدين) · بتاريخ **آخر يوم في السنة** · رقم `YC-2026-00001`.
--   * **من غير قيد افتتاحي**: الدفتر واحد ومتصل فأرصدة الميزانية بتكمّل لوحدها — وبنحفظ **لقطة** بأرصدة حسابات
--     الميزانية آخر السنة (بعد الإقفال) مع الإقفال للعرض بعدين (`balances`).
--   * **بيمنع الإقفال:** السنة ماخلصتش · السنة اللي بعدها مش متعرّفة · اللي قبلها مفتوحة (بالترتيب) · قيود أو مستندات
--     مسودة (0031 / fiscal_years_voucher_guard) · فروق تكلفة مش متقيّدة (0056) — والقاعدة بتحمي التلاتة الأولانيين هنا.
--   * **مفيش سنة تتقفل من غير قيد إقفال** (زرار «قفل / فتح السنة» القديم اتشال): السنة المقفولة لازم ليها إقفال شغّال،
--     والسنة اللي ليها إقفال شغّال لازم مقفولة — في الحالتين **حسابات الإيرادات والمصروفات صافيها صفر جوه السنة**.
--   * **«↩ إلغاء الإقفال»** مسموح (صلاحية لوحدها + كلمة سر + سبب إجباري): الإقفال بيتعلّم «ملغي» بالسبب (الرقم بيفضل) ·
--     القيد بيتمسح · السنة بتتفتح — **وممنوع لو السنة اللي بعدها مقفولة**.
-- الترتيب جوه الـ transaction (الـ Service): قفل صفوف السنين (اللي قبل · السنة · اللي بعد) ← إضافة الإقفال + قيده ←
-- السنة «مقفولة». والإلغاء: الإقفال «ملغي» ← السنة «مفتوحة» ← مسح القيد.
--
-- ⚠ `core.fiscal_year_raw_lock = on` (SET LOCAL) بيعدّي شروط الإقفال هنا — **للاختبارات بس** (اختبارات «السنة المقفولة
--   بتمنع الترحيل» بتقفل السنة من غير قيد). البرنامج نفسه عمره ما بيستعمله. شروط المسودات وفروق التكلفة مابتتعدّاش.

-- ---------------------------------------------------------------------------
-- 1) الترقيم + نوع المستند + قواعد الترحيل
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('year_closing', 'قيد إقفال السنة', 'YC', 5);

INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('year_closing', 'إقفال السنة', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));

-- «balance» = رصيد حساب الإيرادات / المصروفات في السنة (دائن = موجب ← السطر مدين بيصفّره · مدين = سالب ← دائن).
-- «retained» = صافي الربح (موجب ← دائن) · الخسارة بالسالب ← مدين.
INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('year_closing', 'balance',  'إقفال حساب إيرادات / مصروفات', 'dr', 'given',   NULL,       NULL, NULL, 1),
    ('year_closing', 'retained', 'الأرباح المحتجزة',             'cr', 'default', 'retained', NULL, NULL, 2);

-- ---------------------------------------------------------------------------
-- 2) الجدول
-- ---------------------------------------------------------------------------
CREATE TABLE acc.year_end_closings (
    id                   integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    closing_no           varchar(30)    NOT NULL,                     -- YC-2026-00001 (الـ trigger بيصرفه)
    fiscal_year_id       integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    entry_date           date           NOT NULL,                     -- آخر يوم في السنة (الـ trigger بيحطه)
    retained_account_id  integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE RESTRICT,
    total_revenue        numeric(18,2)  NOT NULL,                     -- صافي الإيرادات (دائن − مدين)
    total_expense        numeric(18,2)  NOT NULL,                     -- صافي المصروفات والتكاليف (مدين − دائن)
    net_profit           numeric(18,2)  NOT NULL,                     -- موجب ربح · سالب خسارة
    retained_before      numeric(18,2)  NOT NULL,                     -- رصيد المحتجزة آخر السنة قبل القيد (دائن موجب)
    retained_after       numeric(18,2)  NOT NULL,
    lines_count          integer        NOT NULL,                     -- سطور قيد الإقفال (0 = سنة من غير إيرادات ومصروفات)
    balances             jsonb          NOT NULL DEFAULT '[]',        -- لقطة أرصدة حسابات الميزانية آخر السنة (بعد الإقفال)
    status               varchar(10)    NOT NULL DEFAULT 'closed',    -- closed شغّال · cancelled اتلغى
    cancel_reason        varchar(500),
    cancelled_at         timestamptz,
    cancelled_by         integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_by           integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at           timestamptz    NOT NULL DEFAULT now(),
    updated_at           timestamptz    NOT NULL DEFAULT now(),
    row_version          integer        NOT NULL DEFAULT 1 CONSTRAINT year_end_closings_row_version_chk CHECK (row_version > 0),
    CONSTRAINT year_end_closings_no_unique UNIQUE (closing_no),
    CONSTRAINT year_end_closings_net_chk CHECK (net_profit = total_revenue - total_expense
                                                AND retained_after = retained_before + net_profit),
    CONSTRAINT year_end_closings_lines_chk CHECK (lines_count >= 0),
    CONSTRAINT year_end_closings_balances_chk CHECK (jsonb_typeof(balances) = 'array'),
    CONSTRAINT year_end_closings_status_chk CHECK (status IN ('closed', 'cancelled')),
    CONSTRAINT year_end_closings_cancel_chk CHECK (
        (status = 'cancelled') = (cancelled_at IS NOT NULL)
        AND (status = 'cancelled') = (coalesce(btrim(cancel_reason), '') <> ''))
);
COMMENT ON TABLE acc.year_end_closings IS
    'إقفالات السنين: قيد الإقفال (source_type year_closing) + الإجماليات + لقطة أرصدة الميزانية آخر السنة — شغّال / ملغي';

-- إقفال شغّال واحد بس لكل سنة.
CREATE UNIQUE INDEX year_end_closings_active_unique ON acc.year_end_closings (fiscal_year_id) WHERE status = 'closed';
CREATE INDEX year_end_closings_year_idx ON acc.year_end_closings (fiscal_year_id, status);
CREATE INDEX year_end_closings_retained_idx ON acc.year_end_closings (retained_account_id);
CREATE INDEX year_end_closings_created_by_idx ON acc.year_end_closings (created_by);
CREATE INDEX year_end_closings_cancelled_by_idx ON acc.year_end_closings (cancelled_by);

-- ---------------------------------------------------------------------------
-- 3) حماية الإقفال: بيتعمل «شغّال» في سنة مفتوحة · مابيتعدّلش ولا يتمسح — بيتلغي بس (بالسبب)
-- ---------------------------------------------------------------------------
CREATE FUNCTION acc.year_end_closings_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y  core.fiscal_years%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'إقفال السنة % مايتمسحش — بيتلغي بس من شاشة «إقفال السنة» (والرقم بيفضل).', OLD.closing_no;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF (to_jsonb(NEW) - 'status' - 'cancel_reason' - 'cancelled_at' - 'cancelled_by' - 'updated_at' - 'row_version')
           IS DISTINCT FROM
           (to_jsonb(OLD) - 'status' - 'cancel_reason' - 'cancelled_at' - 'cancelled_by' - 'updated_at' - 'row_version') THEN
            RAISE EXCEPTION 'إقفال السنة % مابيتعدّلش — الغيه واقفل تاني.', OLD.closing_no;
        END IF;
        IF OLD.status = 'cancelled' THEN
            RAISE EXCEPTION 'إقفال السنة % ملغي — مايرجعش (اقفل السنة تاني من الشاشة).', OLD.closing_no;
        END IF;
        NEW.updated_at := now();
        RETURN NEW;
    END IF;
    IF NEW.status <> 'closed' THEN
        RAISE EXCEPTION 'الإقفال الجديد بيتعمل شغّال.';
    END IF;
    SELECT * INTO y FROM core.fiscal_years WHERE id = NEW.fiscal_year_id FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'السنة المالية دي مش موجودة.';
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة أصلاً.', y.year_code;
    END IF;
    NEW.entry_date := y.end_date;
    NEW.closing_no := core.next_document_no('year_closing', y.end_date);          -- جوه قفل العدّاد
    RETURN NEW;
END $$;

CREATE TRIGGER year_end_closings_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON acc.year_end_closings
    FOR EACH ROW EXECUTE FUNCTION acc.year_end_closings_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON acc.year_end_closings
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();

-- آخر الـ transaction: الإقفال الشغّال ← السنة مقفولة + قيده مرحّل بعدد سطوره + الإيرادات والمصروفات صافيها صفر في السنة ·
-- الملغي ← قيده اتمسح (والسنة يا مفتوحة يا ليها إقفال شغّال تاني).
CREATE FUNCTION acc.year_end_closings_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v    acc.year_end_closings%ROWTYPE;
    y    core.fiscal_years%ROWTYPE;
    e    record;
    bad  record;
BEGIN
    SELECT * INTO v FROM acc.year_end_closings WHERE id = NEW.id;
    SELECT * INTO y FROM core.fiscal_years WHERE id = v.fiscal_year_id;
    SELECT status, lines_count INTO e FROM acc.journal_entries WHERE source_type = 'year_closing' AND source_id = v.id;
    IF v.status = 'closed' THEN
        IF y.status <> 'closed' THEN
            RAISE EXCEPTION 'إقفال السنة % اتعمل والسنة % لسه مفتوحة.', v.closing_no, y.year_code;
        END IF;
        IF v.lines_count > 0 AND (e.status IS DISTINCT FROM 'posted' OR e.lines_count <> v.lines_count) THEN
            RAISE EXCEPTION 'إقفال السنة % من غير قيد الإقفال بتاعه مرحّل.', v.closing_no;
        END IF;
        IF v.lines_count = 0 AND e.status IS NOT NULL THEN
            RAISE EXCEPTION 'إقفال السنة % مالوش سطور وعليه قيد.', v.closing_no;
        END IF;
        SELECT a.code, a.name_ar, sum(l.debit - l.credit) AS bal INTO bad
          FROM acc.journal_lines l
          JOIN acc.journal_entries je ON je.id = l.entry_id AND je.status = 'posted'
          JOIN acc.accounts a ON a.id = l.account_id AND a.statement = 'is'
         WHERE je.entry_date BETWEEN y.start_date AND y.end_date
         GROUP BY a.id, a.code, a.name_ar HAVING sum(l.debit - l.credit) <> 0
         ORDER BY a.code LIMIT 1;
        IF FOUND THEN
            RAISE EXCEPTION 'إقفال السنة %: الحساب «% %» لسه عليه رصيد % في السنة % — قيد الإقفال مش مصفّره.',
                v.closing_no, bad.code, bad.name_ar, bad.bal, y.year_code;
        END IF;
    ELSE
        IF e.status IS NOT NULL THEN
            RAISE EXCEPTION 'إقفال السنة % اتلغى وقيده لسه موجود.', v.closing_no;
        END IF;
        IF y.status = 'closed' AND coalesce(current_setting('core.fiscal_year_raw_lock', true), '') <> 'on'
           AND NOT EXISTS (SELECT 1 FROM acc.year_end_closings WHERE fiscal_year_id = y.id AND status = 'closed') THEN
            RAISE EXCEPTION 'إقفال السنة % اتلغى والسنة % لسه مقفولة — افتحها في نفس العملية.', v.closing_no, y.year_code;
        END IF;
    END IF;
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER year_end_closings_check_trg AFTER INSERT OR UPDATE ON acc.year_end_closings
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION acc.year_end_closings_check();

-- ---------------------------------------------------------------------------
-- 4) السنة المالية: مفيش قفل من غير إقفال (بالترتيب · بعد ما تخلص · والجديدة موجودة) · ولا فتح وعليها إقفال شغّال
-- ---------------------------------------------------------------------------
CREATE FUNCTION core.fiscal_years_year_end_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    o  core.fiscal_years%ROWTYPE;
BEGIN
    IF NEW.status IS NOT DISTINCT FROM OLD.status
       OR coalesce(current_setting('core.fiscal_year_raw_lock', true), '') = 'on' THEN
        RETURN NEW;
    END IF;
    IF NEW.status = 'closed' THEN
        IF OLD.end_date >= current_date THEN
            RAISE EXCEPTION 'السنة المالية % لسه ماخلصتش (آخر يوم %) — ماتتقفلش قبل ما تخلص.',
                OLD.year_code, to_char(OLD.end_date, 'DD/MM/YYYY');
        END IF;
        SELECT * INTO o FROM core.fiscal_years WHERE end_date = OLD.start_date - 1 FOR SHARE;
        IF FOUND AND o.status <> 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % قبلها لسه مفتوحة — الإقفال بالترتيب: اقفل % الأول.', OLD.year_code, o.year_code;
        END IF;
        PERFORM 1 FROM core.fiscal_years WHERE start_date = OLD.end_date + 1;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'السنة المالية اللي بعد % مش متعرّفة — ضيفها الأول من «السنة المالية والفترات» عشان الأرصدة تكمّل فيها.',
                OLD.year_code;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM acc.year_end_closings WHERE fiscal_year_id = OLD.id AND status = 'closed') THEN
            RAISE EXCEPTION 'مفيش سنة مالية تتقفل من غير قيد إقفال — اقفل % من شاشة «إقفال السنة».', OLD.year_code;
        END IF;
    ELSE
        SELECT * INTO o FROM core.fiscal_years WHERE start_date = OLD.end_date + 1 FOR SHARE;
        IF FOUND AND o.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % بعدها مقفولة — الغي إقفال % الأول.', OLD.year_code, o.year_code;
        END IF;
        IF EXISTS (SELECT 1 FROM acc.year_end_closings WHERE fiscal_year_id = OLD.id AND status = 'closed') THEN
            RAISE EXCEPTION 'السنة المالية % ليها إقفال شغّال — افتحها بـ «↩ إلغاء الإقفال» من شاشة «إقفال السنة».',
                OLD.year_code;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER fiscal_years_year_end_guard_trg BEFORE UPDATE OF status ON core.fiscal_years
    FOR EACH ROW EXECUTE FUNCTION core.fiscal_years_year_end_guard();

-- ---------------------------------------------------------------------------
-- 5) سطر القيد: قيد الإقفال من غير مركز تكلفة حتى على الحسابات اللي «لازم مركز تكلفة» (قرار المستخدم: سطر لكل حساب)
--    (نفس الدالة من 0031 بالظبط + الاستثناء ده)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION acc.journal_line_check(l acc.journal_lines, o acc.journal_lines) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    a        acc.accounts%ROWTYPE;
    cc       acc.cost_centers%ROWTYPE;
    pj       acc.projects%ROWTYPE;
    p_id     integer;
    p_name   text;
    p_active boolean;
    kinds    constant text[] := ARRAY['customer', 'supplier', 'employee', 'partner'];
    labels   constant text[] := ARRAY['العميل', 'المورد', 'الموظف', 'الشريك'];
    ids      integer[] := ARRAY[l.customer_id, l.supplier_id, l.employee_id, l.partner_id];
    i        integer;
BEGIN
    -- FOR SHARE: لو جهاز تاني بيفرّع الحساب أو بيوقفه في نفس اللحظة، واحد يستنى التاني.
    SELECT * INTO a FROM acc.accounts WHERE id = l.account_id FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'السطر %: الحساب مش موجود (ممكن يكون اتمسح) — دوس «تحديث».', l.line_no;
    END IF;
    IF NOT a.is_leaf THEN
        RAISE EXCEPTION 'السطر %: الحساب «% %» رئيسي — القيد على الحسابات الفرعية بس.', l.line_no, a.code, a.name_ar;
    END IF;
    IF NOT a.is_active AND (o IS NULL OR o.account_id IS DISTINCT FROM l.account_id) THEN
        RAISE EXCEPTION 'السطر %: الحساب «% %» موقوف — اختار حساب نشط.', l.line_no, a.code, a.name_ar;
    END IF;

    -- الطرف: إجباري لو الحساب رقابة ومن نوعه بس · ممنوع لو الحساب مالوش طرف.
    FOR i IN 1..4 LOOP
        IF ids[i] IS NOT NULL AND kinds[i] IS DISTINCT FROM a.party_kind THEN
            IF a.party_kind IS NULL THEN
                RAISE EXCEPTION 'السطر %: الحساب «% %» مالوش طرف — شيل % من السطر.', l.line_no, a.code, a.name_ar, labels[i];
            END IF;
            RAISE EXCEPTION 'السطر %: الحساب «% %» طرفه % — مش %.', l.line_no, a.code, a.name_ar,
                labels[array_position(kinds, a.party_kind)], labels[i];
        END IF;
    END LOOP;
    IF a.party_kind IS NOT NULL THEN
        i := array_position(kinds, a.party_kind);
        p_id := ids[i];
        IF p_id IS NULL THEN
            RAISE EXCEPTION 'السطر %: الحساب «% %» حساب رقابة — لازم تختار %.', l.line_no, a.code, a.name_ar, labels[i];
        END IF;
        IF o IS NULL OR ARRAY[o.customer_id, o.supplier_id, o.employee_id, o.partner_id] IS DISTINCT FROM ids THEN
            CASE a.party_kind
                WHEN 'customer' THEN SELECT name_ar, is_active INTO p_name, p_active FROM party.customers WHERE id = p_id;
                WHEN 'supplier' THEN SELECT name_ar, is_active INTO p_name, p_active FROM party.suppliers WHERE id = p_id;
                WHEN 'employee' THEN SELECT name_ar, is_active INTO p_name, p_active FROM party.employees WHERE id = p_id;
                ELSE SELECT name_ar, is_active INTO p_name, p_active FROM party.partners WHERE id = p_id;
            END CASE;
            IF NOT p_active THEN
                RAISE EXCEPTION 'السطر %: % «%» موقوف — اختار واحد نشط.', l.line_no, labels[i], p_name;
            END IF;
        END IF;
    END IF;

    -- مركز التكلفة: اختياري — إلا لو الحساب «لازم مركز تكلفة» (وقيد إقفال السنة مستثنى: سطر لكل حساب — 0058).
    IF l.cost_center_id IS NULL THEN
        IF a.requires_cost_center AND NOT EXISTS (
               SELECT 1 FROM acc.journal_entries WHERE id = l.entry_id AND source_type = 'year_closing') THEN
            RAISE EXCEPTION 'السطر %: الحساب «% %» لازم يتكتب عليه مركز تكلفة.', l.line_no, a.code, a.name_ar;
        END IF;
    ELSE
        SELECT * INTO cc FROM acc.cost_centers WHERE id = l.cost_center_id FOR SHARE;
        IF NOT cc.is_leaf THEN
            RAISE EXCEPTION 'السطر %: مركز التكلفة «% %» رئيسي — اختار مركز فرعي.', l.line_no, cc.code, cc.name_ar;
        END IF;
        IF NOT cc.is_active AND (o IS NULL OR o.cost_center_id IS DISTINCT FROM l.cost_center_id) THEN
            RAISE EXCEPTION 'السطر %: مركز التكلفة «% %» موقوف.', l.line_no, cc.code, cc.name_ar;
        END IF;
    END IF;

    -- أمر التوريد: اختياري — الجديد لازم «جاري».
    IF l.project_id IS NOT NULL AND (o IS NULL OR o.project_id IS DISTINCT FROM l.project_id) THEN
        SELECT * INTO pj FROM acc.projects WHERE id = l.project_id;
        IF pj.status <> 'open' THEN
            RAISE EXCEPTION 'السطر %: أمر التوريد «%» مش جاري (مقفول أو ملغي).', l.line_no, pj.code;
        END IF;
    END IF;
END $$;
