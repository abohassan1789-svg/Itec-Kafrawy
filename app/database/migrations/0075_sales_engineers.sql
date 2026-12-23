-- 0075: «مهندسين المبيعات» — القاعدة والحسابات (المرحلة 12ب — طلب المستخدم 2026-12-23).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-23):
--   * المهندس جدول لوحده (مش من الموظفين): الكود · الاسم · الهاتف · العنوان · رصيد أول المدة وتاريخه **بس**.
--   * **النسبة وأساسها مش هنا** — بيتكتبوا على أمر التوريد.
--   * رصيد أول المدة من شاشة المهندس نفسه، وتاريخه الافتراضي 01/01/2026 ويتغيّر جوه السنة المفتوحة.
-- بالاقتراح: الموجب = له، والسالب = عليه · الاسم مايتكررش (والهمزة مابتفرقش: «أحمد» = «احمد») · ``is_active`` زي باقي الأطراف.
--
-- المهندس **طرف خامس** في القيود (``engineer_id``) على حساب «مستحقات مهندسين المبيعات»:
--   رصيد أول المدة له:   مدين 34 أرصدة افتتاحية / دائن المستحقات (المهندس) — والعكس لو عليه.
-- صرف النسبة والسداد في سكريبتات بعدين.

-- ---------------------------------------------------------------------------
-- 1) الجدول
-- ---------------------------------------------------------------------------
CREATE TABLE party.sales_engineers (
    id               integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    seq              integer        NOT NULL,
    code             varchar(20)    GENERATED ALWAYS AS
                         ('ENG-' || CASE WHEN seq < 1000 THEN lpad(seq::text, 3, '0') ELSE seq::text END) STORED,
    name_ar          varchar(200)   NOT NULL,
    phone            varchar(30),
    address          varchar(300),
    opening_balance  numeric(18,2)  NOT NULL DEFAULT 0,            -- موجب = له · سالب = عليه
    opening_date     date,
    is_active        boolean        NOT NULL DEFAULT true,
    created_at       timestamptz    NOT NULL DEFAULT now(),
    updated_at       timestamptz    NOT NULL DEFAULT now(),
    row_version      integer        NOT NULL DEFAULT 1 CONSTRAINT sales_engineers_row_version_chk CHECK (row_version > 0),
    CONSTRAINT sales_engineers_seq_unique UNIQUE (seq),
    CONSTRAINT sales_engineers_seq_range CHECK (seq > 0),
    CONSTRAINT sales_engineers_name_not_blank CHECK (btrim(name_ar) <> ''),
    CONSTRAINT sales_engineers_opening_chk CHECK (opening_balance = 0 OR opening_date IS NOT NULL)
);
CREATE UNIQUE INDEX sales_engineers_code_unique ON party.sales_engineers (code);
-- نفس مقارنة الاسم في تقرير الربحية (engineer_key) ← الأسماء المكتوبة على الأوامر بتتحوّل من غير تكرار.
CREATE UNIQUE INDEX sales_engineers_name_unique ON party.sales_engineers (lower(btrim(translate(name_ar, 'أإآ', 'ااا'))));
COMMENT ON TABLE party.sales_engineers IS
    'مهندسين المبيعات: طرف في القيود على «مستحقات مهندسين المبيعات» · الكود ENG-001 · النسبة على أمر التوريد مش هنا';
COMMENT ON COLUMN party.sales_engineers.opening_balance IS 'رصيد أول المدة: موجب = له · سالب = عليه';

CREATE FUNCTION party.sales_engineers_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.seq <> OLD.seq THEN
        RAISE EXCEPTION 'كود مهندس المبيعات «%» ثابت — مينفعش يتغيّر.', OLD.code;
    END IF;
    NEW.updated_at := now();
    RETURN NEW;
END $$;
CREATE TRIGGER sales_engineers_guard_trg BEFORE UPDATE ON party.sales_engineers
    FOR EACH ROW EXECUTE FUNCTION party.sales_engineers_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON party.sales_engineers
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();

-- ---------------------------------------------------------------------------
-- 2) الطرف الخامس: الأدوار والحسابات وقواعد الترحيل وسطور القيود
-- ---------------------------------------------------------------------------
ALTER TABLE acc.account_roles
    DROP CONSTRAINT account_roles_party_chk,
    ADD CONSTRAINT account_roles_party_chk CHECK (default_party_kind IS NULL OR default_party_kind IN
        ('customer', 'supplier', 'employee', 'partner', 'engineer'));
ALTER TABLE acc.accounts
    DROP CONSTRAINT accounts_party_chk,
    ADD CONSTRAINT accounts_party_chk CHECK (party_kind IS NULL OR party_kind IN
        ('customer', 'supplier', 'employee', 'partner', 'engineer'));
ALTER TABLE acc.posting_rules
    DROP CONSTRAINT posting_rules_party_kind_chk,
    ADD CONSTRAINT posting_rules_party_kind_chk CHECK (party_kind IS NULL OR party_kind IN
        ('customer', 'supplier', 'employee', 'partner', 'engineer'));

ALTER TABLE acc.journal_lines
    ADD COLUMN engineer_id integer REFERENCES party.sales_engineers (id) ON DELETE RESTRICT,
    DROP CONSTRAINT journal_lines_one_party_chk,
    ADD CONSTRAINT journal_lines_one_party_chk CHECK (
        num_nonnulls(customer_id, supplier_id, employee_id, partner_id, engineer_id) <= 1);
CREATE INDEX journal_lines_engineer_idx ON acc.journal_lines (engineer_id, entry_id) INCLUDE (debit, credit)
    WHERE engineer_id IS NOT NULL;

-- فحص سطر القيد: نفس الدالة من 0058 بالظبط + المهندس.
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
            RAISE EXCEPTION 'السطر %: أمر التوريد «%» مش جاري (مقفول أو ملغي).', l.line_no, pj.code;
        END IF;
    END IF;
END $$;

-- سطور الأرصدة الافتتاحية: نفس الدالة من 0033 بالظبط + رفض حساب المهندسين.
CREATE OR REPLACE FUNCTION acc.opening_lines_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    h        acc.opening_balances%ROWTYPE;
    a        acc.accounts%ROWTYPE;
    cc       acc.cost_centers%ROWTYPE;
    l        acc.opening_balance_lines%ROWTYPE;
    kinds    constant text[] := ARRAY['customer', 'supplier', 'employee', 'partner'];
    labels   constant text[] := ARRAY['العميل', 'المورد', 'الموظف', 'الشريك'];
    ids      integer[];
    i        integer;
    moving   boolean := coalesce(current_setting('acc.opening_line_move', true), '') = 'on';
BEGIN
    -- التفريع (acc.split_account): نقل الحساب للـ «— عام» بس (حتى لو المستند مرحّل).
    IF TG_OP = 'UPDATE' AND moving THEN
        IF (to_jsonb(NEW) - 'account_id') IS DISTINCT FROM (to_jsonb(OLD) - 'account_id') THEN
            RAISE EXCEPTION 'نقل سطور الأرصدة الافتتاحية مع التفريع بيغيّر الحساب بس.';
        END IF;
        RETURN NEW;
    END IF;
    -- FOR SHARE: محدش يرحّل المستند واحنا بنعدّل سطوره.
    SELECT * INTO h FROM acc.opening_balances WHERE id = 1 FOR SHARE;
    IF h.status = 'posted' THEN
        RAISE EXCEPTION 'مستند الأرصدة الافتتاحية مرحّل — الغي ترحيله الأول عشان تعدّل الأرصدة.';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    l := NEW;
    SELECT * INTO a FROM acc.accounts WHERE id = l.account_id FOR SHARE;
    IF NOT a.is_leaf THEN
        RAISE EXCEPTION 'الحساب «% %» رئيسي — الرصيد على الحسابات الفرعية بس.', a.code, a.name_ar;
    END IF;
    IF NOT a.is_active AND (TG_OP = 'INSERT' OR OLD.account_id IS DISTINCT FROM l.account_id) THEN
        RAISE EXCEPTION 'الحساب «% %» موقوف — اختار حساب نشط.', a.code, a.name_ar;
    END IF;
    IF EXISTS (SELECT 1 FROM acc.default_accounts WHERE key = 'opening' AND account_id = l.account_id) THEN
        RAISE EXCEPTION 'الحساب «% %» هو حساب الأرصدة الافتتاحية — الفرق بيتحسب عليه لوحده مع الترحيل.',
            a.code, a.name_ar;
    END IF;
    -- رصيد مهندس المبيعات بيتكتب في شاشته وليه قيد لوحده (0075) — مش من المستند ده.
    IF a.party_kind = 'engineer' THEN
        RAISE EXCEPTION 'الحساب «% %» أرصدته بتتكتب من شاشة «مهندسين المبيعات».', a.code, a.name_ar;
    END IF;
    -- الطرف: إجباري لو الحساب رقابة ومن نوعه بس · ممنوع لو الحساب مالوش طرف.
    ids := ARRAY[l.customer_id, l.supplier_id, l.employee_id, l.partner_id];
    FOR i IN 1..4 LOOP
        IF ids[i] IS NOT NULL AND kinds[i] IS DISTINCT FROM a.party_kind THEN
            IF a.party_kind IS NULL THEN
                RAISE EXCEPTION 'الحساب «% %» مالوش طرف — شيل % من السطر.', a.code, a.name_ar, labels[i];
            END IF;
            RAISE EXCEPTION 'الحساب «% %» طرفه % — مش %.', a.code, a.name_ar,
                labels[array_position(kinds, a.party_kind)], labels[i];
        END IF;
    END LOOP;
    IF a.party_kind IS NOT NULL AND ids[array_position(kinds, a.party_kind)] IS NULL THEN
        RAISE EXCEPTION 'الحساب «% %» حساب رقابة — لازم تختار %.', a.code, a.name_ar,
            labels[array_position(kinds, a.party_kind)];
    END IF;
    -- مركز التكلفة: اختياري — إلا لو الحساب «لازم مركز تكلفة».
    IF l.cost_center_id IS NULL THEN
        IF a.requires_cost_center THEN
            RAISE EXCEPTION 'الحساب «% %» لازم يتكتب عليه مركز تكلفة.', a.code, a.name_ar;
        END IF;
    ELSIF TG_OP = 'INSERT' OR OLD.cost_center_id IS DISTINCT FROM l.cost_center_id THEN
        SELECT * INTO cc FROM acc.cost_centers WHERE id = l.cost_center_id FOR SHARE;
        IF NOT cc.is_leaf OR NOT cc.is_active THEN
            RAISE EXCEPTION 'مركز التكلفة «% %» رئيسي أو موقوف — اختار مركز فرعي نشط.', cc.code, cc.name_ar;
        END IF;
    END IF;
    NEW.updated_at := now();
    RETURN NEW;
END $$;

-- ---------------------------------------------------------------------------
-- 3) الحسابين: «مستحقات مهندسين المبيعات» (جديد) و«عمولات بيع» (5302 موجود وموقوف ← يتفعّل)
-- ---------------------------------------------------------------------------
INSERT INTO acc.account_roles (code, name_ar, name_en, account_type, default_party_kind, sort_order)
VALUES ('eng_payable', 'مستحقات مهندسين المبيعات', 'Sales Engineers Payable', 'liability', 'engineer',
        (SELECT max(sort_order) + 1 FROM acc.account_roles));

DO $$
DECLARE
    p       acc.accounts%ROWTYPE;
    v_code  text;
BEGIN
    -- تحت «الخصوم المتداولة»: أول كود فاضي من 06 وطالع (الدليل ممكن يكون متغيّر).
    SELECT * INTO p FROM acc.accounts WHERE code = '21' AND NOT is_leaf AND is_active AND account_type = 'liability';
    IF FOUND THEN
        SELECT p.code || lpad(n::text, 2, '0') INTO v_code FROM generate_series(6, 99) n
         WHERE NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = p.code || lpad(n::text, 2, '0')) ORDER BY n LIMIT 1;
        IF v_code IS NOT NULL THEN
            INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                      cash_flow, role_code, party_kind, is_system)
            VALUES (v_code, 'مستحقات مهندسين المبيعات', 'Sales Engineers Payable', p.id, true, 'liability', 'cr', 'current',
                    'op', 'eng_payable', 'engineer', true);
        END IF;
    END IF;

    SELECT * INTO p FROM acc.accounts WHERE code = '53' AND NOT is_leaf AND is_active AND account_type = 'expense';
    IF FOUND THEN
        UPDATE acc.accounts SET is_active = true WHERE code = '5302' AND parent_id = p.id AND is_leaf AND NOT is_active;
        IF NOT EXISTS (SELECT 1 FROM acc.accounts WHERE code = '5302') THEN
            INSERT INTO acc.accounts (code, name_ar, name_en, parent_id, is_leaf, account_type, nature, classification,
                                      cash_flow, requires_cost_center)
            VALUES ('5302', 'عمولات بيع', 'Sales Commissions', p.id, true, 'expense', 'dr', 'operating_exp', 'op', true);
        END IF;
    END IF;
END $$;

-- لو الدليل متغيّر خالص الحساب بيفضل فاضي ← المستخدم يحدده من «الحسابات الافتراضية».
INSERT INTO acc.default_accounts (key, group_code, name_ar, account_type, role_code, used_in, sort_order, account_id)
VALUES ('eng_payable', 'sales', 'مستحقات مهندسين المبيعات', 'liability', 'eng_payable', 'صرف النسب · سداد المهندسين',
        (SELECT max(sort_order) + 1 FROM acc.default_accounts),
        (SELECT id FROM acc.accounts WHERE role_code = 'eng_payable' AND is_leaf AND is_active ORDER BY code LIMIT 1)),
       ('eng_commission', 'sales', 'نسب مهندسين المبيعات (مصروف)', 'expense', NULL, 'صرف النسب',
        (SELECT max(sort_order) + 2 FROM acc.default_accounts),
        (SELECT id FROM acc.accounts WHERE code = '5302' AND is_leaf AND is_active AND account_type = 'expense'));

-- ---------------------------------------------------------------------------
-- 4) مستند «رصيد أول المدة لمهندس المبيعات» (المبلغ بإشارته: موجب = له · السالب بيقلب الجنبين)
-- ---------------------------------------------------------------------------
INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('engineer_opening', 'رصيد أول المدة لمهندس مبيعات', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));
INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('engineer_opening', 'opening', 'الأرصدة الافتتاحية',        'dr', 'default', 'opening',     NULL, NULL,       1),
    ('engineer_opening', 'payable', 'مستحقات مهندسين المبيعات', 'cr', 'party',   'eng_payable', NULL, 'engineer', 2);
