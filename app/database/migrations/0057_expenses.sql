-- 0057: «المصروفات» (المرحلة 9 — النموذج 1 «زي سند الصرف + تبويب التوزيع»، اختيار المستخدم 2026-12-01).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-01 — بعد نماذج mockups/phase9/01_expenses.html):
--   * **المستند = مصروف واحد** (زي الأكسس والسندات): نوع + مبلغ + خزنة أو بنك + البيان.
--   * **التحميل**: من غير (مصروف عام) · أمر توريد واحد · **توزيع على أكتر من أمر توريد** (بالتساوي / بنسبة قيمة
--     الأمر / يدوي) — والمجموع = المصروف **بالظبط** (البند التاني في المرحلة اتعمل مع الشاشة).
--   * الدفع **خزنة أو بنك بس** · العملة = **عملة الخزنة / البنك** بسعرها بتاريخ المصروف (ويتعدّل).
--   * **ض.ق.م** تشيك بوكس اختياري (كود الضريبة VAT14 ← «ض.ق.م مدخلات»).
--   * النوع المتفرّع: المصروف على **النوع الفرعي بس** (اللي مالوش أنواع تحته).
--   * الترقيم `EXP-2026-00001` من أول ترحيل · مسودة ← ترحيل ← إلغاء ترحيل بالصلاحية.
--   * «المستلم» نص حر + «رقم الإيصال» اختياري · «حالة السداد» بتاعة الأكسس اتشالت.
--   * **الرصيد**: المصروف أكبر من رصيد الخزنة / البنك ← ممنوع إلا بصلاحية «من غير رصيد» (الفحص في الـ Service جوه
--     قفل صف الخزنة / البنك — القاعدة ماتعرفش الصلاحيات).
--   * أمر التوريد لازم **جاري** (المقفول والملغي بيترفضوا — نفس قاعدة سطور القيود في 0031).
--   * الـ 141 مصروف بتوع الأكسس **مش هيتنقلوا**.
-- القيد (محرك الترحيل): مدين حساب نوع المصروف (سطر لكل أمر توريد ببُعده ومركز تكلفته) [+ ض.ق.م مدخلات] /
--   دائن الخزنة أو البنك.

-- ---------------------------------------------------------------------------
-- 1) نوع المستند وقواعد الترحيل (نوع الترقيم `expense` = EXP موجود من 0006)
-- ---------------------------------------------------------------------------
INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('expense', 'مصروف', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));

INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind, sort_order) VALUES
    ('expense', 'expense', 'المصروف',      'dr', 'expense',      NULL,     NULL, NULL, 1),
    ('expense', 'vat',     'ض.ق.م مدخلات', 'dr', 'tax_purchase', 'vat_in', NULL, NULL, 2),
    ('expense', 'cash',    'الخزينة',      'cr', 'treasury',     NULL,     NULL, NULL, 3),
    ('expense', 'bank',    'البنك',        'cr', 'bank',         NULL,     NULL, NULL, 4);

-- ---------------------------------------------------------------------------
-- 2) الجداول
-- ---------------------------------------------------------------------------
CREATE SEQUENCE exp.expenses_draft_seq AS integer;
CREATE TABLE exp.expenses (
    id               integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    expense_no       varchar(30),                                   -- EXP-2026-00001 (من أول ترحيل)
    draft_no         integer        NOT NULL DEFAULT nextval('exp.expenses_draft_seq'),
    expense_date     date           NOT NULL,
    fiscal_year_id   integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    expense_type_id  integer        NOT NULL REFERENCES exp.expense_types (id) ON DELETE RESTRICT,
    source_kind      varchar(10)    NOT NULL,                       -- treasury خزنة · bank حساب بنك
    treasury_id      integer        REFERENCES cash.treasuries (id) ON DELETE RESTRICT,
    bank_account_id  integer        REFERENCES cash.bank_accounts (id) ON DELETE RESTRICT,
    currency_code    char(3)        NOT NULL REFERENCES core.currencies (code) ON DELETE RESTRICT,
    fx_rate          numeric(18,6)  NOT NULL DEFAULT 1,
    amount           numeric(18,2)  NOT NULL,                       -- المصروف قبل الضريبة (بعملة الخزنة / البنك)
    tax_code_id      integer        REFERENCES acc.tax_codes (id) ON DELETE RESTRICT,   -- «عليه ض.ق.م» (اختياري)
    vat_rate         numeric(7,4)   NOT NULL DEFAULT 0,
    vat_amount       numeric(18,2)  NOT NULL DEFAULT 0,
    total_amount     numeric(18,2)  NOT NULL,                       -- المصروف + الضريبة (اللي خرج من الخزنة)
    total_base       numeric(18,2)  NOT NULL,                       -- بالجنيه = الإجمالي × السعر
    payee            varchar(150),                                  -- المستلم (نص حر)
    receipt_no       varchar(40),                                   -- رقم الإيصال / الفاتورة (اختياري)
    description      varchar(500)   NOT NULL,
    alloc_mode       varchar(10)    NOT NULL DEFAULT 'none',        -- none عام · single أمر واحد · multi موزّع
    split_method     varchar(10),                                   -- equal · ratio · manual (للموزّع — للعلم)
    status           varchar(10)    NOT NULL DEFAULT 'draft',
    created_by       integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    posted_at        timestamptz,
    posted_by        integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at       timestamptz    NOT NULL DEFAULT now(),
    updated_at       timestamptz    NOT NULL DEFAULT now(),
    row_version      integer        NOT NULL DEFAULT 1 CONSTRAINT expenses_row_version_chk CHECK (row_version > 0),
    CONSTRAINT expenses_no_unique UNIQUE (expense_no),
    CONSTRAINT expenses_draft_no_unique UNIQUE (draft_no),
    CONSTRAINT expenses_status_chk CHECK (status IN ('draft', 'posted')),
    CONSTRAINT expenses_amount_chk CHECK (amount > 0),
    CONSTRAINT expenses_rate_chk CHECK (fx_rate > 0),
    CONSTRAINT expenses_vat_chk CHECK (vat_rate BETWEEN 0 AND 100 AND vat_amount = round(amount * vat_rate / 100, 2)
                                       AND (tax_code_id IS NOT NULL OR vat_rate = 0)),
    CONSTRAINT expenses_total_chk CHECK (total_amount = amount + vat_amount
                                         AND total_base = round(total_amount * fx_rate, 2)),
    CONSTRAINT expenses_desc_chk CHECK (btrim(description) <> ''),
    CONSTRAINT expenses_payee_chk CHECK (payee IS NULL OR btrim(payee) <> ''),
    CONSTRAINT expenses_receipt_chk CHECK (receipt_no IS NULL OR btrim(receipt_no) <> ''),
    CONSTRAINT expenses_mode_chk CHECK (alloc_mode IN ('none', 'single', 'multi')),
    CONSTRAINT expenses_split_chk CHECK ((alloc_mode = 'multi' AND split_method IN ('equal', 'ratio', 'manual'))
                                         OR (alloc_mode <> 'multi' AND split_method IS NULL)),
    CONSTRAINT expenses_source_chk CHECK (
        (source_kind = 'treasury' AND treasury_id IS NOT NULL AND bank_account_id IS NULL)
        OR (source_kind = 'bank' AND bank_account_id IS NOT NULL AND treasury_id IS NULL)),
    CONSTRAINT expenses_posted_chk CHECK (
        (status = 'posted') = (posted_at IS NOT NULL) AND (status = 'draft' OR expense_no IS NOT NULL))
);
ALTER SEQUENCE exp.expenses_draft_seq OWNED BY exp.expenses.draft_no;
COMMENT ON TABLE exp.expenses IS
    'المصروفات: نوع + مبلغ (+ ض.ق.م) + خزنة أو بنك بعملته · من غير تحميل / أمر توريد واحد / موزّع على أكتر من أمر '
    '(exp.expense_allocations) · مسودة ← مرحّل بقيد أوتوماتيك · الرقم EXP من أول ترحيل';

-- القائمة بالفترة (الأحدث فوق) + index على كل FK وعلى البحث.
CREATE INDEX expenses_date_idx ON exp.expenses (expense_date DESC, id DESC);
CREATE INDEX expenses_year_idx ON exp.expenses (fiscal_year_id, status);
CREATE INDEX expenses_type_idx ON exp.expenses (expense_type_id, expense_date DESC);
CREATE INDEX expenses_treasury_idx ON exp.expenses (treasury_id) WHERE treasury_id IS NOT NULL;
CREATE INDEX expenses_bank_idx ON exp.expenses (bank_account_id) WHERE bank_account_id IS NOT NULL;
CREATE INDEX expenses_currency_idx ON exp.expenses (currency_code);
CREATE INDEX expenses_tax_code_idx ON exp.expenses (tax_code_id) WHERE tax_code_id IS NOT NULL;
CREATE INDEX expenses_created_by_idx ON exp.expenses (created_by);
CREATE INDEX expenses_posted_by_idx ON exp.expenses (posted_by);
CREATE INDEX expenses_desc_idx ON exp.expenses (lower(description) varchar_pattern_ops);
CREATE INDEX expenses_payee_idx ON exp.expenses (payee) WHERE payee IS NOT NULL;
CREATE INDEX expenses_receipt_idx ON exp.expenses (receipt_no) WHERE receipt_no IS NOT NULL;

CREATE TABLE exp.expense_allocations (
    id          integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    expense_id  integer        NOT NULL REFERENCES exp.expenses (id) ON DELETE CASCADE,
    line_no     integer        NOT NULL,
    project_id  integer        NOT NULL REFERENCES acc.projects (id) ON DELETE RESTRICT,
    amount      numeric(18,2)  NOT NULL,                            -- نصيب الأمر من المصروف (قبل الضريبة — بعملته)
    CONSTRAINT expense_allocations_line_unique UNIQUE (expense_id, line_no),
    CONSTRAINT expense_allocations_project_unique UNIQUE (expense_id, project_id),
    CONSTRAINT expense_allocations_amount_chk CHECK (amount > 0),
    CONSTRAINT expense_allocations_line_chk CHECK (line_no > 0)
);
CREATE INDEX expense_allocations_project_idx ON exp.expense_allocations (project_id);
COMMENT ON TABLE exp.expense_allocations IS
    'تحميل المصروف على أوامر التوريد: سطر للأمر الواحد · أكتر من سطر للموزّع (المجموع = المصروف بالظبط وقت الترحيل)';

-- ---------------------------------------------------------------------------
-- 3) الحماية (إضافة / تعديل / ترحيل / إلغاء ترحيل / مسح)
-- ---------------------------------------------------------------------------
CREATE FUNCTION exp.expenses_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y        core.fiscal_years%ROWTYPE;
    oy       core.fiscal_years%ROWTYPE;
    lbl      text;
    posting  boolean;
    m        record;
    base     text;
    kids     text;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        lbl := 'المصروف ' || coalesce(OLD.expense_no, 'مسودة ' || OLD.draft_no);
        -- FOR SHARE: محدش يقفل السنة وإحنا بنعدّل فيها.
        SELECT * INTO oy FROM core.fiscal_years WHERE id = OLD.fiscal_year_id FOR SHARE;
        IF oy.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — مصروفاتها ماتتعدّلش ولا تتمسح ولا يتلغى ترحيلها.', oy.year_code;
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'posted' THEN
            RAISE EXCEPTION '% مرحّل — مايتمسحش (الغي ترحيله الأول).', lbl;
        END IF;
        IF OLD.expense_no IS NOT NULL THEN
            RAISE EXCEPTION '% خد رقم رسمي قبل كده — مايتمسحش عشان الأرقام ماتعملش فجوة (عدّله ورحّله تاني).', lbl;
        END IF;
        RETURN OLD;
    END IF;

    -- السنة المالية من التاريخ (لازم مفتوحة).
    SELECT * INTO y FROM core.fiscal_years WHERE NEW.expense_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.expense_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش يتسجل فيها مصروف.', y.year_code;
    END IF;
    NEW.fiscal_year_id := y.id;
    SELECT code INTO base FROM core.currencies WHERE is_base;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' OR NEW.expense_no IS NOT NULL THEN
            RAISE EXCEPTION 'المصروف الجديد بيتسجل مسودة الأول (وبعدين يترحّل).';
        END IF;
        NEW.posted_at := NULL;
        NEW.posted_by := NULL;
        posting := false;
    ELSE
        IF NEW.draft_no <> OLD.draft_no OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR (OLD.expense_no IS NOT NULL AND NEW.expense_no IS DISTINCT FROM OLD.expense_no) THEN
            RAISE EXCEPTION 'رقم المصروف ثابت.';
        END IF;
        IF OLD.expense_no IS NOT NULL AND NEW.fiscal_year_id <> OLD.fiscal_year_id THEN
            RAISE EXCEPTION '% رقمه من سنة % — تاريخه لازم يفضل في نفس السنة.', lbl, oy.year_code;
        END IF;
        IF OLD.status = 'posted' THEN
            IF NEW.status = 'posted' THEN
                IF (to_jsonb(NEW) - 'row_version' - 'updated_at') IS DISTINCT FROM
                   (to_jsonb(OLD) - 'row_version' - 'updated_at') THEN
                    RAISE EXCEPTION '% مرحّل — مايتعدّلش (الغي ترحيله الأول).', lbl;
                END IF;
                RETURN NEW;
            END IF;
            -- إلغاء الترحيل: الحالة بس (المصروف بيرجع مسودة برقمه).
            IF (to_jsonb(NEW) - 'status' - 'posted_at' - 'posted_by' - 'row_version' - 'updated_at') IS DISTINCT FROM
               (to_jsonb(OLD) - 'status' - 'posted_at' - 'posted_by' - 'row_version' - 'updated_at') THEN
                RAISE EXCEPTION 'إلغاء الترحيل بيرجّع المصروف مسودة بس — التعديل بعد كده.';
            END IF;
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
            NEW.updated_at := now();
            RETURN NEW;
        END IF;
        posting := NEW.status = 'posted';
        IF posting THEN
            IF NEW.expense_no IS NULL THEN
                NEW.expense_no := core.next_document_no('expense', NEW.expense_date);   -- جوه قفل العدّاد
            END IF;
            NEW.posted_at := now();
        ELSE
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
        END IF;
        NEW.updated_at := now();
    END IF;

    -- النوع: موجود · نشط · فرعي (مالوش أنواع تحته) — وقت الإضافة أو التغيير أو الترحيل.
    IF TG_OP = 'INSERT' OR posting OR NEW.expense_type_id <> OLD.expense_type_id THEN
        SELECT code, name_ar, is_active INTO m FROM exp.expense_types WHERE id = NEW.expense_type_id FOR SHARE;
        IF m IS NULL THEN
            RAISE EXCEPTION 'نوع المصروف مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
        END IF;
        IF NOT m.is_active THEN
            RAISE EXCEPTION 'نوع المصروف «% %» موقوف — اختار نوع نشط.', m.code, m.name_ar;
        END IF;
        SELECT string_agg('«' || name_ar || '»', '، ' ORDER BY seq) INTO kids
          FROM exp.expense_types WHERE parent_id = NEW.expense_type_id;
        IF kids IS NOT NULL THEN
            RAISE EXCEPTION 'نوع المصروف «% %» تحته أنواع (%) — المصروف بيتسجل على النوع الفرعي بس.', m.code, m.name_ar, kids;
        END IF;
    END IF;

    -- الخزنة / البنك: نشط · والعملة = عملته (الأساسية سعرها 1).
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
    IF NEW.currency_code IS DISTINCT FROM m.currency_code THEN
        RAISE EXCEPTION '«% %» بعملة % — المصروف بيتسجل بعملة الخزنة / البنك اللي اتدفع منه.',
            m.code, m.name_ar, m.currency_code;
    END IF;
    IF NEW.currency_code = base AND NEW.fx_rate <> 1 THEN
        RAISE EXCEPTION 'العملة الأساسية (%) سعرها 1.', base;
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
            RAISE EXCEPTION 'كود الضريبة «% %» مينفعش على المصروف (لازم ضريبة إضافة نشطة للمشتريات).', m.code, m.name_ar;
        END IF;
        NEW.vat_rate := m.rate;
    END IF;
    NEW.vat_amount := round(NEW.amount * NEW.vat_rate / 100, 2);
    NEW.total_amount := NEW.amount + NEW.vat_amount;
    NEW.total_base := round(NEW.total_amount * NEW.fx_rate, 2);
    RETURN NEW;
END $$;

-- سطور التحميل: بتتغيّر والمصروف مسودة بس · أمر التوريد لازم جاري (زي سطور القيود).
CREATE FUNCTION exp.expense_allocations_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    st  text;
    p   record;
BEGIN
    SELECT status INTO st FROM exp.expenses
     WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.expense_id ELSE NEW.expense_id END;
    IF st = 'posted' THEN
        RAISE EXCEPTION 'المصروف مرحّل — تحميله على أوامر التوريد مايتغيّرش (الغي ترحيله الأول).';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    SELECT code, status INTO p FROM acc.projects WHERE id = NEW.project_id FOR SHARE;
    IF p IS NULL THEN
        RAISE EXCEPTION 'أمر التوريد مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
    END IF;
    IF p.status <> 'open' AND (TG_OP = 'INSERT' OR NEW.project_id <> OLD.project_id) THEN
        RAISE EXCEPTION 'أمر التوريد «%» % — المصروف بيتحمّل على أمر توريد جاري بس.', p.code,
            CASE p.status WHEN 'cancelled' THEN 'ملغي' ELSE 'مقفول' END;
    END IF;
    RETURN NEW;
END $$;

-- آخر الـ transaction: التحميل مطابق لطريقته · المرحّل ليه قيد مرحّل بنفس المبلغ · المسودة مالهاش قيد.
CREATE FUNCTION exp.expense_check(p_id integer) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v    record;
    e    record;
    n    integer;
    s    numeric;
    lbl  text;
BEGIN
    SELECT id, status, amount, total_base, expense_no, draft_no, alloc_mode INTO v FROM exp.expenses WHERE id = p_id;
    IF v.id IS NULL THEN
        RETURN;                                          -- اتمسح في نفس الـ transaction
    END IF;
    lbl := 'المصروف ' || coalesce(v.expense_no, 'مسودة ' || v.draft_no);
    SELECT count(*), coalesce(sum(amount), 0) INTO n, s FROM exp.expense_allocations WHERE expense_id = p_id;
    IF v.alloc_mode = 'none' AND n > 0 THEN
        RAISE EXCEPTION '% مصروف عام (من غير تحميل) وعليه أوامر توريد.', lbl;
    END IF;
    IF v.alloc_mode = 'single' AND (n > 1 OR (n = 1 AND s <> v.amount)) THEN
        RAISE EXCEPTION '% محمّل على أمر توريد واحد — لازم سطر واحد بالمبلغ كله.', lbl;
    END IF;
    IF s > v.amount THEN
        RAISE EXCEPTION '%: المحمّل على أوامر التوريد (%) أكتر من المصروف (%).', lbl, s, v.amount;
    END IF;
    SELECT status, total_debit INTO e FROM acc.journal_entries WHERE source_type = 'expense' AND source_id = v.id;
    IF v.status = 'posted' THEN
        IF v.alloc_mode = 'single' AND n <> 1 THEN
            RAISE EXCEPTION '%: اختار أمر التوريد قبل الترحيل.', lbl;
        END IF;
        IF v.alloc_mode = 'multi' AND (n < 2 OR s <> v.amount) THEN
            RAISE EXCEPTION '%: التوزيع لازم على أمرين توريد على الأقل ومجموعه = المصروف بالظبط (الموزّع % من %).',
                lbl, s, v.amount;
        END IF;
        IF e.status IS DISTINCT FROM 'posted' THEN
            RAISE EXCEPTION '% مرحّل من غير قيد — الترحيل لازم يعمل القيد في نفس العملية.', lbl;
        END IF;
        IF e.total_debit <> v.total_base THEN
            RAISE EXCEPTION 'قيد % مبلغه % مش زي إجمالي المصروف %.', lbl, e.total_debit, v.total_base;
        END IF;
    ELSIF e.status IS NOT NULL THEN
        RAISE EXCEPTION '% مسودة وليه قيد — إلغاء الترحيل لازم يمسح القيد في نفس العملية.', lbl;
    END IF;
END $$;

CREATE FUNCTION exp.expenses_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exp.expense_check(NEW.id);
    RETURN NULL;
END $$;

CREATE FUNCTION exp.expense_allocations_check_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM exp.expense_check(CASE WHEN TG_OP = 'DELETE' THEN OLD.expense_id ELSE NEW.expense_id END);
    RETURN NULL;
END $$;

CREATE TRIGGER expenses_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON exp.expenses
    FOR EACH ROW EXECUTE FUNCTION exp.expenses_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON exp.expenses
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();
CREATE CONSTRAINT TRIGGER expenses_check_trg AFTER INSERT OR UPDATE ON exp.expenses
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exp.expenses_check_trg();

CREATE TRIGGER expense_allocations_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON exp.expense_allocations
    FOR EACH ROW EXECUTE FUNCTION exp.expense_allocations_guard();
CREATE CONSTRAINT TRIGGER expense_allocations_check_trg AFTER INSERT OR UPDATE OR DELETE ON exp.expense_allocations
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION exp.expense_allocations_check_trg();

-- ---------------------------------------------------------------------------
-- 4) السنة المالية: المصروفات مع باقي المستندات (تغيير المدة · القفل وفيها مسودات)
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
                                    ['exp.expenses', 'expense_date']];
BEGIN
    IF (NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date) THEN
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND %I NOT BETWEEN $2 AND $3', t[1], t[2])
                INTO c USING OLD.id, NEW.start_date, NEW.end_date;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'فيه % سند (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات) في السنة % تاريخه برّا المدة الجديدة — مينفعش تغيّر التواريخ كده.',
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
            RAISE EXCEPTION 'السنة المالية % فيها % سند مسودة (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات) — رحّلهم أو امسحهم قبل القفل.',
                OLD.year_code, n;
        END IF;
    END IF;
    RETURN NEW;
END $$;
