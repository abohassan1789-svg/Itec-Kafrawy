-- 0059: «الصرف الوهمي» — خانة **«التأثير على الحسابات»** (طلب المستخدم 2026-12-02).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- طلب المستخدم: «نضيف checkbox في شاشة الصرف الوهمي باسم "التأثير على الحسابات". لو علّمت عليها، تأثر في الحسابات
-- (حساب العميل، أرباح وخسائر، وقيود اليومية)».  وردّه على «البضاعة تطلع منين؟»: **«تفضل من الوهمي»**.
--
--   * **من غير علامة (الافتراضي — وكل الأذون القديمة):** زي 0055 بالظبط — كمية بس من المخزن الوهمي · مفيش قيد ·
--     رصيد العميل مابيتأثرش · مفيش نوع دفع.
--   * **بعلامة:** الكمية **برضه من المخزن الوهمي من غير تكلفة** (تكلفة بضاعة الوهمي اتحمّلت وقت التحويل ليه على 5206 —
--     فمفيش «تكلفة مبيعات / مخزون» هنا والمتوسط مابيتأثرش) + **قيد واحد** نوعه «fake_dispatch»: مدين العميل بالإجمالي ·
--     مدين «خصم مسموح به» بالخصم قبل الضريبة · دائن المبيعات (من نوع الصنف) بالإجمالي قبل الخصم · دائن ض.ق.م مخرجات.
--     **آجل** (على رصيد العميل وبحد الائتمان) أو **نقدي** (قيد قبض لوحده «fake_dispatch_receipt»: مدين الخزنة أو البنك /
--     دائن العميل) · «عميل نقدي» نقدي بس · الخزنة / البنك بالعملة الأساسية (زي فاتورة البيع).
--   * الإذن المأثّر على الحسابات **مايتحوّلش لفاتورة بيع** (كان هيتحسب مرتين) · العلامة تتغيّر في المسودة بس.
-- الحماية في القاعدة نفسها: شكل الدفع (CHECK) · العميل النقدي · الخزنة / البنك · المرحّل المأثّر ليه قيد مرحّل بالإجمالي +
-- الخصم (+ قيد القبض لو نقدي) · اللي مش مأثّر والمسودة مالهمش قيد.

-- ---------------------------------------------------------------------------
-- 1) قواعد الترحيل
-- ---------------------------------------------------------------------------
INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('fake_dispatch', 'إذن صرف وهمي', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));
INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('fake_dispatch_receipt', 'قبض إذن صرف وهمي نقدي', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));
INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('fake_dispatch',         'receivable', 'العملاء',       'dr', 'party',     NULL,           NULL,    'customer', 1),
    ('fake_dispatch',         'discount',   'خصم مسموح به',  'dr', 'default',   'disc_allowed', NULL,    NULL,       2),
    ('fake_dispatch',         'revenue',    'المبيعات',      'cr', 'category',  NULL,           'sales', NULL,       3),
    ('fake_dispatch',         'vat',        'ض.ق.م مخرجات',  'cr', 'tax_sales', 'vat_out',      NULL,    NULL,       4),
    ('fake_dispatch_receipt', 'cash',       'الخزينة',       'dr', 'treasury',  NULL,           NULL,    NULL,       1),
    ('fake_dispatch_receipt', 'bank',       'البنك',         'dr', 'bank',      NULL,           NULL,    NULL,       2),
    ('fake_dispatch_receipt', 'receivable', 'العملاء',       'cr', 'party',     NULL,           NULL,    'customer', 3);

-- ---------------------------------------------------------------------------
-- 2) الأعمدة (الأذون القديمة = من غير تأثير — الافتراضي الثابت مابيشغّلش تريجر الحماية)
-- ---------------------------------------------------------------------------
ALTER TABLE sales.fake_dispatches
    ADD COLUMN affects_accounts boolean     NOT NULL DEFAULT false,
    ADD COLUMN pay_kind         varchar(10),                              -- credit آجل · cash نقدي (المأثّر بس)
    ADD COLUMN due_date         date,
    ADD COLUMN source_kind      varchar(10),                              -- نقدي: treasury خزنة · bank بنك
    ADD COLUMN treasury_id      integer     REFERENCES cash.treasuries (id) ON DELETE RESTRICT,
    ADD COLUMN bank_account_id  integer     REFERENCES cash.bank_accounts (id) ON DELETE RESTRICT,
    ADD CONSTRAINT fake_dispatches_pay_chk CHECK (
        (NOT affects_accounts AND pay_kind IS NULL AND due_date IS NULL AND source_kind IS NULL
         AND treasury_id IS NULL AND bank_account_id IS NULL)
        OR (affects_accounts AND (
            (pay_kind = 'credit' AND due_date IS NOT NULL AND due_date >= dispatch_date AND source_kind IS NULL
             AND treasury_id IS NULL AND bank_account_id IS NULL)
            OR (pay_kind = 'cash' AND due_date IS NULL AND (
                (source_kind = 'treasury' AND treasury_id IS NOT NULL AND bank_account_id IS NULL)
                OR (source_kind = 'bank' AND bank_account_id IS NOT NULL AND treasury_id IS NULL)))))),
    ADD CONSTRAINT fake_dispatches_affects_convert_chk CHECK (NOT affects_accounts OR converted_invoice_id IS NULL);
COMMENT ON COLUMN sales.fake_dispatches.affects_accounts IS
    '«التأثير على الحسابات»: true = الإذن بيعمل قيد (العميل · المبيعات · ض.ق.م — من غير تكلفة) · false = كمية بس';
COMMENT ON TABLE sales.fake_dispatches IS
    'الصرف الوهمي (إذن صرف وهمي): عميل + أصناف من المخزن الوهمي · مسودة ← مرحّل بحركات كمية بس في دفتر المخزون · '
    'من غير قيد إلا لو «التأثير على الحسابات» متعلّمة (قيد العميل / المبيعات / ض.ق.م + قبض لو نقدي) · «حوّل لفاتورة بيع»';
CREATE INDEX fake_dispatches_treasury_idx ON sales.fake_dispatches (treasury_id) WHERE treasury_id IS NOT NULL;
CREATE INDEX fake_dispatches_bank_idx ON sales.fake_dispatches (bank_account_id) WHERE bank_account_id IS NOT NULL;
CREATE INDEX fake_dispatches_due_idx ON sales.fake_dispatches (due_date) WHERE pay_kind = 'credit';

-- ---------------------------------------------------------------------------
-- 3) حماية الإذن المأثّر على الحسابات (تريجر إضافي جنب fake_dispatches_guard بتاع 0055)
-- ---------------------------------------------------------------------------
CREATE FUNCTION sales.fake_dispatches_accounts_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    m        record;
    base     text;
    lbl      text;
    posting  boolean;
BEGIN
    lbl := 'إذن الصرف الوهمي ' || coalesce(NEW.dispatch_no, 'مسودة ' || NEW.draft_no);
    IF NEW.affects_accounts AND NEW.converted_invoice_id IS NOT NULL THEN
        RAISE EXCEPTION '% مأثّر على الحسابات (ليه قيد) — مايتحوّلش لفاتورة بيع عشان مايتحسبش مرتين.', lbl;
    END IF;
    -- المرحّل مابيتغيّرش فيه غير علامة «اتحوّل» أو إلغاء الترحيل (0055) — مفيش حاجة تتراجع هنا.
    IF NOT NEW.affects_accounts OR (TG_OP = 'UPDATE' AND OLD.status = 'posted') THEN
        RETURN NEW;
    END IF;
    posting := TG_OP = 'UPDATE' AND NEW.status = 'posted';

    -- «العميل النقدي» (النظامي) نقدي بس.
    IF TG_OP = 'INSERT' OR posting OR NEW.customer_id IS DISTINCT FROM OLD.customer_id
       OR NEW.pay_kind IS DISTINCT FROM OLD.pay_kind OR NOT OLD.affects_accounts THEN
        SELECT name_ar, is_system INTO m FROM party.customers WHERE id = NEW.customer_id FOR SHARE;
        IF m.is_system AND NEW.pay_kind IS DISTINCT FROM 'cash' THEN
            RAISE EXCEPTION '«%» للبيع الكاش — الإذن المأثّر على الحسابات بتاعه نقدي بس (الآجل لعميل باسمه).', m.name_ar;
        END IF;
    END IF;

    -- الخزنة / البنك (نقدي): نشط وبالعملة الأساسية (زي فاتورة البيع).
    IF NEW.pay_kind = 'cash' AND (TG_OP = 'INSERT' OR posting OR NEW.treasury_id IS DISTINCT FROM OLD.treasury_id
                                  OR NEW.bank_account_id IS DISTINCT FROM OLD.bank_account_id) THEN
        SELECT code INTO base FROM core.currencies WHERE is_base;
        IF NEW.treasury_id IS NOT NULL THEN
            SELECT code, name_ar, is_active, currency_code INTO m FROM cash.treasuries WHERE id = NEW.treasury_id FOR SHARE;
            IF NOT m.is_active THEN
                RAISE EXCEPTION 'الخزنة «% %» موقوفة — اختار خزنة نشطة.', m.code, m.name_ar;
            END IF;
        ELSE
            SELECT ba.code, b.name_ar, ba.is_active AND b.is_active AS is_active, ba.currency_code INTO m
              FROM cash.bank_accounts ba JOIN cash.banks b ON b.id = ba.bank_id
             WHERE ba.id = NEW.bank_account_id FOR SHARE OF ba;
            IF NOT m.is_active THEN
                RAISE EXCEPTION 'الحساب البنكي «% %» موقوف — اختار حساب نشط.', m.code, m.name_ar;
            END IF;
        END IF;
        IF m.currency_code IS DISTINCT FROM base THEN
            RAISE EXCEPTION '«% %» بعملة % — القبض النقدي في خزنة / بنك بالعملة الأساسية (%) بس.',
                m.code, m.name_ar, m.currency_code, base;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER fake_dispatches_accounts_guard_trg BEFORE INSERT OR UPDATE ON sales.fake_dispatches
    FOR EACH ROW EXECUTE FUNCTION sales.fake_dispatches_accounts_guard();

-- ---------------------------------------------------------------------------
-- 4) آخر الـ transaction: الحركات (زي 0055) + القيد حسب «التأثير على الحسابات»
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION sales.fake_dispatches_post_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v      record;
    e      record;
    p      record;
    nl     integer;
    nm     integer;
    nreal  integer;
    total  numeric;
    disc   numeric;
    hd     numeric;
    bad    integer;
BEGIN
    SELECT id, status, dispatch_no, draft_no, total_base, discount_base, discount_amount, currency_mode,
           currency_code, fx_rate, affects_accounts, pay_kind
      INTO v FROM sales.fake_dispatches WHERE id = NEW.id;
    IF v.id IS NULL THEN
        RETURN NULL;
    END IF;
    SELECT count(*), count(*) FILTER (WHERE NOT is_virtual OR qty >= 0) INTO nm, nreal
      FROM inv.stock_movements WHERE source_type = 'fake_dispatch' AND source_id = v.id;
    IF nreal > 0 THEN
        RAISE EXCEPTION 'إذن الصرف الوهمي %: حركاته لازم «خروج» من مخزن وهمي بس.', coalesce(v.dispatch_no, v.draft_no::text);
    END IF;
    SELECT status, total_debit INTO e FROM acc.journal_entries WHERE source_type = 'fake_dispatch' AND source_id = v.id;
    SELECT status, total_debit INTO p FROM acc.journal_entries
     WHERE source_type = 'fake_dispatch_receipt' AND source_id = v.id;
    IF v.status = 'posted' THEN
        SELECT count(*), coalesce(sum(l.total_base), 0), coalesce(sum(l.discount_base), 0),
               coalesce(sum(l.header_discount), 0),
               count(*) FILTER (WHERE v.currency_mode = 'single'
                                  AND (l.currency_code <> v.currency_code OR l.fx_rate <> v.fx_rate))
          INTO nl, total, disc, hd, bad
          FROM sales.fake_dispatch_lines l WHERE l.dispatch_id = v.id;
        IF bad > 0 THEN
            RAISE EXCEPTION 'إذن الصرف الوهمي %: فيه سطور عملتها أو سعرها مش زي الإذن.', v.dispatch_no;
        END IF;
        IF total <> v.total_base OR disc <> v.discount_base
           OR (v.currency_mode = 'single' AND hd <> v.discount_amount) THEN
            RAISE EXCEPTION 'إذن الصرف الوهمي %: إجمالياته مش زي مجموع سطوره — افتحه واحفظه تاني.', v.dispatch_no;
        END IF;
        IF nm <> nl THEN
            RAISE EXCEPTION 'إذن الصرف الوهمي % مرحّل من غير حركات المخزن الوهمي بتاعته — الترحيل لازم يعملها في نفس العملية.',
                v.dispatch_no;
        END IF;
        IF v.affects_accounts THEN
            IF v.total_base + v.discount_base <> 0
               AND (e.status IS DISTINCT FROM 'posted' OR e.total_debit <> v.total_base + v.discount_base) THEN
                RAISE EXCEPTION 'إذن الصرف الوهمي % مأثّر على الحسابات ومرحّل من غير قيده (الإجمالي % + الخصم %) — الترحيل لازم يعمل القيد في نفس العملية.',
                    v.dispatch_no, v.total_base, v.discount_base;
            END IF;
            IF v.pay_kind = 'cash' AND v.total_base <> 0 THEN
                IF p.status IS DISTINCT FROM 'posted' OR p.total_debit <> v.total_base THEN
                    RAISE EXCEPTION 'إذن الصرف الوهمي % نقدي ومرحّل من غير قيد القبض بتاعه.', v.dispatch_no;
                END IF;
            ELSIF p.status IS NOT NULL THEN
                RAISE EXCEPTION 'إذن الصرف الوهمي % آجل وليه قيد قبض نقدي.', v.dispatch_no;
            END IF;
        ELSIF e.status IS NOT NULL OR p.status IS NOT NULL THEN
            RAISE EXCEPTION 'إذن الصرف الوهمي % من غير «التأثير على الحسابات» وليه قيد — مستند المتابعة مالوش قيود.',
                v.dispatch_no;
        END IF;
    ELSIF nm > 0 OR e.status IS NOT NULL OR p.status IS NOT NULL THEN
        RAISE EXCEPTION 'إذن الصرف الوهمي % مسودة وليه حركات مخزون أو قيد — إلغاء الترحيل لازم يمسحهم في نفس العملية.',
            coalesce(v.dispatch_no, 'مسودة ' || v.draft_no);
    END IF;
    RETURN NULL;
END $$;
