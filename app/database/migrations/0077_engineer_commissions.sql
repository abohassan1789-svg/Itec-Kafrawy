-- 0077: حركات «صرف نسب مهندسين المبيعات» (المرحلة 12ب — البند 6).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-23):
--   * الحركة على أمر توريد واحد وفترة، والفترة **ماتتكررش على نفس الأمر** ولا في يوم واحد.
--   * النسبة وأساسها من أمر التوريد، وبيتسجّلوا جوه الحركة ← تغييرهم بعد كده مابيلمسش القديم.
--   * الإيراد قبل الضريبة وبعد المرتجعات · صافي الربح على الفترة لوحدها · الخسران بصفر.
--   * الحركات المتأخرة على فترة اتصرفت فرقها بينزل في الحركة الجاية لنفس الأمر، بالزيادة أو بالنقص.
--   * **السالب بيتخصم من رصيد المهندس عادي ومعاه توضيح** (فرق أكبر من نسبة الفترة، أو مرتجعات أكبر من المبيعات).
--   * لو مهندس الأمر اتغيّر: فرق الفترة القديمة على **صاحبها القديم**، والجديد نسبته كاملة.
--   * الأمر المقفول ينفع يتصرف له، والملغي لأ.
-- بالاقتراح — مين بيحجز الفترة:
--   * المسودة **بتحجز** (جهازين مايحسبوش نفس الفترة)، وإلغاء الترحيل بيرجّعها مسودة برقمها فبتفضل حاجزة.
--   * الملغية (``cancelled``) **مابتحجزش**: مسودة خدت رقم ومش محتاجينها — الرقم بيفضل (من غير فجوة) والفترة بتفضى.
--     المسودة اللي من غير رقم بتتمسح عادي.
-- القاعدة كاملة هنا (النوع والترقيم وقواعد الترحيل واستثناء الأمر المقفول) ← المرحلة 7 شاشة وترحيل من غير سكريبت.
-- القيد: مدين عمولات بيع (الأمر ومركز تكلفته) / دائن مستحقات مهندسين المبيعات (المهندس) — والسالب بيقلب الجنبين.

-- ---------------------------------------------------------------------------
-- 1) نوع المستند والترقيم EC-2026-00001 وقواعد الترحيل
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('engineer_commission', 'صرف نسبة مهندس مبيعات', 'EC', 5);
INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('engineer_commission', 'صرف نسبة مهندس مبيعات', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));
INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('engineer_commission', 'commission', 'نسب مهندسين المبيعات',     'dr', 'default', 'eng_commission', NULL, NULL,       1),
    ('engineer_commission', 'payable',    'مستحقات مهندسين المبيعات', 'cr', 'party',   'eng_payable',    NULL, 'engineer', 2);

-- ---------------------------------------------------------------------------
-- 2) الجداول
-- ---------------------------------------------------------------------------
CREATE SEQUENCE sales.engineer_commissions_draft_seq AS integer;
CREATE TABLE sales.engineer_commissions (
    id                 integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    commission_no      varchar(30),                                 -- EC-2026-00001 (من أول ترحيل)
    draft_no           integer        NOT NULL DEFAULT nextval('sales.engineer_commissions_draft_seq'),
    commission_date    date           NOT NULL,                     -- تاريخ القيد (غير الفترة)
    fiscal_year_id     integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    project_id         integer        NOT NULL REFERENCES acc.projects (id) ON DELETE RESTRICT,
    engineer_id        integer        NOT NULL REFERENCES party.sales_engineers (id) ON DELETE RESTRICT,
    date_from          date           NOT NULL,
    date_to            date           NOT NULL,
    basis              varchar(10)    NOT NULL,                     -- revenue إجمالي الإيرادات · profit صافي الربح
    percent            numeric(5,2)   NOT NULL,
    revenue            numeric(18,2)  NOT NULL,                     -- أرقام الفترة وقت الحساب (من تقرير الربحية)
    cost               numeric(18,2)  NOT NULL,
    profit             numeric(18,2)  NOT NULL,                     -- قبل نسبة المهندس
    period_amount      numeric(18,2)  NOT NULL,                     -- نسبة الفترة نفسها
    adjustment_amount  numeric(18,2)  NOT NULL DEFAULT 0,           -- فروق الفترات السابقة (الجدول التاني)
    total_amount       numeric(18,2)  NOT NULL,                     -- الاتنين (السالب بيتخصم من الرصيد)
    notes              varchar(500),
    status             varchar(10)    NOT NULL DEFAULT 'draft',
    created_by         integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    posted_at          timestamptz,
    posted_by          integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at         timestamptz    NOT NULL DEFAULT now(),
    updated_at         timestamptz    NOT NULL DEFAULT now(),
    row_version        integer        NOT NULL DEFAULT 1 CONSTRAINT engineer_commissions_row_version_chk CHECK (row_version > 0),
    CONSTRAINT engineer_commissions_no_unique UNIQUE (commission_no),
    CONSTRAINT engineer_commissions_draft_no_unique UNIQUE (draft_no),
    CONSTRAINT engineer_commissions_period_chk CHECK (date_from <= date_to),
    CONSTRAINT engineer_commissions_basis_chk CHECK (basis IN ('revenue', 'profit')),
    CONSTRAINT engineer_commissions_percent_chk CHECK (percent > 0 AND percent <= 100),
    CONSTRAINT engineer_commissions_profit_chk CHECK (profit = revenue - cost),
    CONSTRAINT engineer_commissions_amount_chk CHECK (
        period_amount = round(CASE basis WHEN 'revenue' THEN revenue ELSE greatest(profit, 0) END * percent / 100, 2)),
    CONSTRAINT engineer_commissions_total_chk CHECK (total_amount = period_amount + adjustment_amount),
    CONSTRAINT engineer_commissions_notes_chk CHECK (notes IS NULL OR btrim(notes) <> ''),
    CONSTRAINT engineer_commissions_status_chk CHECK (status IN ('draft', 'posted', 'cancelled')),
    CONSTRAINT engineer_commissions_posted_chk CHECK (
        (status = 'posted') = (posted_at IS NOT NULL) AND (status = 'draft' OR commission_no IS NOT NULL)),
    -- منع تكرار الفترة من القاعدة نفسها. رقم الأمر كمدى من رقم واحد ← مايحتاجش إضافة btree_gist على السيرفر.
    CONSTRAINT engineer_commissions_no_overlap EXCLUDE USING gist (
        int4range(project_id, project_id, '[]') WITH &&, daterange(date_from, date_to, '[]') WITH &&)
        WHERE (status <> 'cancelled')
);
ALTER SEQUENCE sales.engineer_commissions_draft_seq OWNED BY sales.engineer_commissions.draft_no;
COMMENT ON TABLE sales.engineer_commissions IS
    'صرف نسب مهندسين المبيعات (استحقاق على حساب المهندس): أمر توريد وفترة ماتتكررش · الأرقام من تقرير الربحية من غير '
    'قيود النسبة نفسها · مسودة ← مرحّلة بقيد أوتوماتيك · الرقم EC من أول ترحيل';

CREATE INDEX engineer_commissions_date_idx ON sales.engineer_commissions (commission_date DESC, id DESC);
CREATE INDEX engineer_commissions_year_idx ON sales.engineer_commissions (fiscal_year_id, status);
CREATE INDEX engineer_commissions_project_idx ON sales.engineer_commissions (project_id, date_from);
CREATE INDEX engineer_commissions_engineer_idx ON sales.engineer_commissions (engineer_id, commission_date DESC);
CREATE INDEX engineer_commissions_created_by_idx ON sales.engineer_commissions (created_by);
CREATE INDEX engineer_commissions_posted_by_idx ON sales.engineer_commissions (posted_by);

CREATE TABLE sales.engineer_commission_adjustments (
    id               integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    commission_id    integer        NOT NULL REFERENCES sales.engineer_commissions (id) ON DELETE CASCADE,
    source_id        integer        NOT NULL REFERENCES sales.engineer_commissions (id) ON DELETE RESTRICT,
    revenue          numeric(18,2)  NOT NULL,                       -- أرقام الفترة القديمة دلوقتي
    cost             numeric(18,2)  NOT NULL,
    profit           numeric(18,2)  NOT NULL,
    previous_amount  numeric(18,2)  NOT NULL,                       -- اللي اتصرف عنها لحد دلوقتي (بفروقها السابقة)
    current_amount   numeric(18,2)  NOT NULL,                       -- نسبتها الصح دلوقتي بنسبتها وأساسها هي
    amount           numeric(18,2)  NOT NULL,                       -- الفرق (على مهندس الحركة القديمة)
    CONSTRAINT engineer_commission_adjustments_unique UNIQUE (commission_id, source_id),
    CONSTRAINT engineer_commission_adjustments_self_chk CHECK (commission_id <> source_id),
    CONSTRAINT engineer_commission_adjustments_profit_chk CHECK (profit = revenue - cost),
    CONSTRAINT engineer_commission_adjustments_amount_chk CHECK (amount = current_amount - previous_amount AND amount <> 0)
);
CREATE INDEX engineer_commission_adjustments_source_idx ON sales.engineer_commission_adjustments (source_id);
COMMENT ON TABLE sales.engineer_commission_adjustments IS
    'فروق فترات اتصرفت قبل كده (source_id) ونزلت في حركة جديدة (commission_id) — المرحّلة بس هي اللي محسوبة على الفترة القديمة';

-- ---------------------------------------------------------------------------
-- 3) الحماية (إضافة / تعديل / ترحيل / إلغاء ترحيل / إلغاء / مسح)
-- ---------------------------------------------------------------------------
CREATE FUNCTION sales.engineer_commissions_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y        core.fiscal_years%ROWTYPE;
    oy       core.fiscal_years%ROWTYPE;
    pj       acc.projects%ROWTYPE;
    lbl      text;
    other    text;
    frozen   constant text[] := ARRAY['status', 'posted_at', 'posted_by', 'row_version', 'updated_at'];
BEGIN
    IF TG_OP <> 'INSERT' THEN
        lbl := 'حركة صرف النسبة ' || coalesce(OLD.commission_no, 'مسودة ' || OLD.draft_no);
        IF OLD.status = 'cancelled' THEN
            RAISE EXCEPTION '% ملغية — ماتتعدّلش ولا تتمسح.', lbl;
        END IF;
        -- FOR SHARE: محدش يقفل السنة وإحنا بنعدّل فيها.
        SELECT * INTO oy FROM core.fiscal_years WHERE id = OLD.fiscal_year_id FOR SHARE;
        IF oy.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — حركات صرف النسب بتاعتها ماتتعدّلش ولا تتمسح ولا يتلغى ترحيلها.', oy.year_code;
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'posted' THEN
            RAISE EXCEPTION '% مرحّلة — ماتتمسحش (الغي ترحيلها الأول).', lbl;
        END IF;
        IF OLD.commission_no IS NOT NULL THEN
            RAISE EXCEPTION '% خدت رقم رسمي قبل كده — ماتتمسحش عشان الأرقام ماتعملش فجوة (عدّلها ورحّلها تاني أو الغيها).', lbl;
        END IF;
        RETURN OLD;
    END IF;

    -- الحركات على نفس الأمر بالدور (بين الأجهزة): الترحيل بيراجع فروق الحركات التانية.
    SELECT * INTO pj FROM acc.projects WHERE id = NEW.project_id FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'أمر التوريد مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' OR NEW.commission_no IS NOT NULL THEN
            RAISE EXCEPTION 'حركة صرف النسبة الجديدة بتتسجل مسودة الأول (وبعدين تترحّل).';
        END IF;
    ELSE
        IF NEW.draft_no <> OLD.draft_no OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR (OLD.commission_no IS NOT NULL AND NEW.commission_no IS DISTINCT FROM OLD.commission_no) THEN
            RAISE EXCEPTION 'رقم حركة صرف النسبة ثابت.';
        END IF;
        IF (OLD.status = 'posted' OR NEW.status = 'cancelled')
           AND (to_jsonb(NEW) - frozen) IS DISTINCT FROM (to_jsonb(OLD) - frozen) THEN
            RAISE EXCEPTION '% % — ماتتعدّلش%', lbl, CASE OLD.status WHEN 'posted' THEN 'مرحّلة' ELSE 'بتتلغي' END,
                CASE OLD.status WHEN 'posted' THEN ' (الغي ترحيلها الأول).' ELSE '.' END;
        END IF;
        IF OLD.status = 'posted' THEN
            IF NEW.status = 'cancelled' THEN
                RAISE EXCEPTION '% مرحّلة — الغي ترحيلها الأول.', lbl;
            END IF;
            IF NEW.status = 'posted' THEN
                RETURN NEW;
            END IF;
            -- فرق فترتها اتحسب في حركة مرحّلة بعدها ← دي الأول، عشان الفرق مايفضلش متعلّق على حاجة مش موجودة.
            SELECT string_agg(c.commission_no, '، ' ORDER BY c.id) INTO other
              FROM sales.engineer_commission_adjustments a JOIN sales.engineer_commissions c ON c.id = a.commission_id
             WHERE a.source_id = OLD.id AND c.status = 'posted';
            IF other IS NOT NULL THEN
                RAISE EXCEPTION '% فرق فترتها محسوب في الحركة % — الغي ترحيل دي الأول.', lbl, other;
            END IF;
        END IF;
        NEW.updated_at := now();
        IF OLD.status = 'posted' OR NEW.status = 'cancelled' THEN
            IF NEW.commission_no IS NULL THEN
                RAISE EXCEPTION '% من غير رقم رسمي — امسحها بدل ما تلغيها.', lbl;
            END IF;
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
            RETURN NEW;
        END IF;
    END IF;

    -- من هنا: مسودة بتتحفظ أو بتترحّل.
    SELECT * INTO y FROM core.fiscal_years WHERE NEW.commission_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.commission_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش يتسجل فيها صرف نسبة.', y.year_code;
    END IF;
    NEW.fiscal_year_id := y.id;
    IF NEW.commission_no IS NOT NULL AND NEW.fiscal_year_id <> OLD.fiscal_year_id THEN
        RAISE EXCEPTION '% رقمها من سنة % — تاريخها لازم يفضل في نفس السنة.', lbl, oy.year_code;
    END IF;
    IF pj.status = 'cancelled' THEN
        RAISE EXCEPTION 'أمر التوريد «%» ملغي — مايتصرفش عليه نسبة.', pj.code;
    END IF;
    IF pj.engineer_id IS DISTINCT FROM NEW.engineer_id THEN
        RAISE EXCEPTION 'أمر التوريد «%» مهندسه اتغيّر — احسب الحركة من جديد.', pj.code;
    END IF;
    IF (pj.commission_percent, pj.commission_basis) IS DISTINCT FROM (NEW.percent, NEW.basis) THEN
        RAISE EXCEPTION 'النسبة على أمر التوريد «%» اتغيّرت — احسب الحركة من جديد.', pj.code;
    END IF;

    NEW.posted_at := NULL;
    IF NEW.status = 'posted' THEN
        -- الفرق مايتصرفش مرتين: لازم محسوب على اللي اتصرف فعلاً لحد اللحظة دي.
        SELECT s.commission_no INTO other
          FROM sales.engineer_commission_adjustments a JOIN sales.engineer_commissions s ON s.id = a.source_id
         WHERE a.commission_id = NEW.id
           AND (s.status <> 'posted' OR s.project_id <> NEW.project_id OR a.previous_amount <> s.period_amount + (
                SELECT coalesce(sum(p.amount), 0) FROM sales.engineer_commission_adjustments p
                  JOIN sales.engineer_commissions c ON c.id = p.commission_id
                 WHERE p.source_id = s.id AND c.status = 'posted'))
         LIMIT 1;
        IF other IS NOT NULL THEN
            RAISE EXCEPTION '%: فرق الحركة % اتغيّر بعد ما اتحسب — احسب الحركة من جديد.', lbl, other;
        END IF;
        IF NEW.commission_no IS NULL THEN
            NEW.commission_no := core.next_document_no('engineer_commission', NEW.commission_date);   -- جوه قفل العدّاد
        END IF;
        NEW.posted_at := now();
    ELSE
        NEW.posted_by := NULL;
    END IF;
    RETURN NEW;
END $$;

-- الفروق بتتغيّر والحركة مسودة بس.
CREATE FUNCTION sales.engineer_commission_adjustments_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM sales.engineer_commissions WHERE status <> 'draft'
                  AND id = CASE WHEN TG_OP = 'DELETE' THEN OLD.commission_id ELSE NEW.commission_id END) THEN
        RAISE EXCEPTION 'حركة صرف النسبة مش مسودة — فروقها ماتتغيّرش (الغي ترحيلها الأول).';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

-- آخر الـ transaction: مجموع الفروق مظبوط · المرحّلة قيدها بنفس مبلغ كل مهندس · اللي كلها أصفار أو مش مرحّلة مالهاش قيد.
CREATE FUNCTION sales.engineer_commission_check(p_id integer) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v       sales.engineer_commissions%ROWTYPE;
    e       acc.journal_entries%ROWTYPE;
    lbl     text;
    needed  boolean;
    wrong   boolean;
BEGIN
    SELECT * INTO v FROM sales.engineer_commissions WHERE id = p_id;
    IF NOT FOUND THEN
        RETURN;                                          -- اتمسحت في نفس الـ transaction
    END IF;
    lbl := 'حركة صرف النسبة ' || coalesce(v.commission_no, 'مسودة ' || v.draft_no);
    IF v.adjustment_amount <> (SELECT coalesce(sum(amount), 0) FROM sales.engineer_commission_adjustments
                                WHERE commission_id = p_id) THEN
        RAISE EXCEPTION '%: مجموع فروق الفترات السابقة مش زي سطورها.', lbl;
    END IF;
    SELECT * INTO e FROM acc.journal_entries WHERE source_type = 'engineer_commission' AND source_id = p_id;
    IF v.status <> 'posted' THEN
        IF e.id IS NOT NULL THEN
            RAISE EXCEPTION '% مش مرحّلة وليها قيد — إلغاء الترحيل لازم يمسح القيد في نفس العملية.', lbl;
        END IF;
        RETURN;
    END IF;
    SELECT coalesce(bool_or(x.due <> 0), false), coalesce(bool_or(x.due <> x.booked), false) INTO needed, wrong
      FROM (SELECT m.engineer_id, sum(m.due) AS due, sum(m.booked) AS booked
              FROM (SELECT v.engineer_id, v.period_amount AS due, 0::numeric AS booked
                    UNION ALL
                    SELECT s.engineer_id, a.amount, 0 FROM sales.engineer_commission_adjustments a
                      JOIN sales.engineer_commissions s ON s.id = a.source_id WHERE a.commission_id = p_id
                    UNION ALL
                    SELECT l.engineer_id, 0, l.credit - l.debit FROM acc.journal_lines l
                     WHERE l.entry_id = e.id AND l.engineer_id IS NOT NULL) m
             GROUP BY m.engineer_id) x;
    IF needed AND e.status IS DISTINCT FROM 'posted' THEN
        RAISE EXCEPTION '% مرحّلة من غير قيد — الترحيل لازم يعمل القيد في نفس العملية.', lbl;
    END IF;
    IF NOT needed AND e.id IS NOT NULL THEN
        RAISE EXCEPTION '% قيمتها صفر وليها قيد.', lbl;
    END IF;
    IF wrong THEN
        RAISE EXCEPTION 'قيد % مش زي نسبة كل مهندس فيها.', lbl;
    END IF;
END $$;

CREATE FUNCTION sales.engineer_commissions_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM sales.engineer_commission_check(NEW.id);
    RETURN NULL;
END $$;

CREATE FUNCTION sales.engineer_commission_adjustments_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM sales.engineer_commission_check(CASE WHEN TG_OP = 'DELETE' THEN OLD.commission_id ELSE NEW.commission_id END);
    RETURN NULL;
END $$;

CREATE TRIGGER engineer_commissions_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON sales.engineer_commissions
    FOR EACH ROW EXECUTE FUNCTION sales.engineer_commissions_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON sales.engineer_commissions
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();
CREATE CONSTRAINT TRIGGER engineer_commissions_check_trg AFTER INSERT OR UPDATE ON sales.engineer_commissions
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sales.engineer_commissions_check_trg();
CREATE TRIGGER engineer_commission_adjustments_guard_trg
    BEFORE INSERT OR UPDATE OR DELETE ON sales.engineer_commission_adjustments
    FOR EACH ROW EXECUTE FUNCTION sales.engineer_commission_adjustments_guard();
CREATE CONSTRAINT TRIGGER engineer_commission_adjustments_check_trg
    AFTER INSERT OR UPDATE OR DELETE ON sales.engineer_commission_adjustments
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sales.engineer_commission_adjustments_check_trg();

-- ---------------------------------------------------------------------------
-- 4) سطور القيود: نفس الدالة من 0075 بالظبط + الأمر المقفول بياخد قيد نسبة مهندسه بس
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
    kinds    constant text[] := ARRAY['customer', 'supplier', 'employee', 'partner', 'engineer'];
    labels   constant text[] := ARRAY['العميل', 'المورد', 'الموظف', 'الشريك', 'مهندس المبيعات'];
    ids      integer[] := ARRAY[l.customer_id, l.supplier_id, l.employee_id, l.partner_id, l.engineer_id];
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
    FOR i IN 1..5 LOOP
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
        IF o IS NULL OR ARRAY[o.customer_id, o.supplier_id, o.employee_id, o.partner_id, o.engineer_id] IS DISTINCT FROM ids THEN
            CASE a.party_kind
                WHEN 'customer' THEN SELECT name_ar, is_active INTO p_name, p_active FROM party.customers WHERE id = p_id;
                WHEN 'supplier' THEN SELECT name_ar, is_active INTO p_name, p_active FROM party.suppliers WHERE id = p_id;
                WHEN 'employee' THEN SELECT name_ar, is_active INTO p_name, p_active FROM party.employees WHERE id = p_id;
                WHEN 'engineer' THEN SELECT name_ar, is_active INTO p_name, p_active FROM party.sales_engineers WHERE id = p_id;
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
            -- المقفول بياخد نسبة مهندسه بس، والملغي ولا حاجة (متداخلة عشان السطر العادي مايدفعش تمن الاستعلام).
            IF pj.status = 'cancelled' OR NOT EXISTS (
                   SELECT 1 FROM acc.journal_entries WHERE id = l.entry_id AND source_type = 'engineer_commission') THEN
                RAISE EXCEPTION 'السطر %: أمر التوريد «%» مش جاري (مقفول أو ملغي).', l.line_no, pj.code;
            END IF;
        END IF;
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 5) السنة المالية: نفس 0065 + مسودات صرف النسب بتمنع القفل (وتغيير المدة)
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
                                    ['acc.fx_revaluations', 'entry_date'],
                                    ['sales.engineer_commissions', 'commission_date']];
BEGIN
    IF (NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date) THEN
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND %I NOT BETWEEN $2 AND $3', t[1], t[2])
                INTO c USING OLD.id, NEW.start_date, NEW.end_date;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'فيه % سند (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك وبيع أصول وتقييم عملات ونسب مهندسين) في السنة % تاريخه برّا المدة الجديدة — مينفعش تغيّر التواريخ كده.',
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
            RAISE EXCEPTION 'السنة المالية % فيها % سند مسودة (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك وبيع أصول وتقييم عملات ونسب مهندسين) — رحّلهم أو امسحهم قبل القفل.',
                OLD.year_code, n;
        END IF;
    END IF;
    RETURN NEW;
END $$;
