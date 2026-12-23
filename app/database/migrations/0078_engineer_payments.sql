-- 0078: «سداد مهندسين المبيعات» (المرحلة 12ب — البند 9، النموذج 1 «زي شاشة صرف النسب»، اختيار المستخدم 2026-12-23).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- قرارات المستخدم (2026-12-23):
--   * دفعات من خزنة أو بنك (الشيكات بعدين لو احتاجها) · من غير خصم ضريبة دلوقتي.
--   * الدفعة الأكبر من المتبقي له **مسموحة بتنبيه**، والزيادة بتبقى عليه وبتتخصم من النسبة الجاية.
-- بالاقتراح:
--   * الدفعة على **حساب المهندس كله** مش على حركة صرف معينة (التوزيع على الأقدم للعرض بس) · الخزنة مش مكفية ← تنبيه بس.
--   * دورة حياته زي حركة صرف النسبة: مسودة ← مرحّل برقم EP ← إلغاء الترحيل بيرجّعه مسودة برقمه ← «ملغي» لو مش محتاجينه.
--   * بالجنيه بس (الخزنة / الحساب البنكي بالعملة الأساسية) زي باقي حركات الخزينة.
-- القيد: مدين مستحقات مهندسين المبيعات (المهندس) / دائن الخزنة أو البنك — **من غير أي سطر على حساب عمولات البيع**، فمابيأثرش
-- على ربحية الأوامر ولا قائمة الدخل (النسبة اتسجلت مصروف يوم صرفها).

-- ---------------------------------------------------------------------------
-- 1) نوع المستند والترقيم EP-2026-00001 وقواعد الترحيل
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('engineer_payment', 'سداد مهندس مبيعات', 'EP', 5);
INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('engineer_payment', 'سداد مهندس مبيعات', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));
INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('engineer_payment', 'payable', 'مستحقات مهندسين المبيعات', 'dr', 'party',    'eng_payable', NULL, 'engineer', 1),
    ('engineer_payment', 'cash',    'الخزينة',                  'cr', 'treasury', NULL,          NULL, NULL,       2),
    ('engineer_payment', 'bank',    'البنك',                    'cr', 'bank',     NULL,          NULL, NULL,       3);

-- ---------------------------------------------------------------------------
-- 2) الجدول
-- ---------------------------------------------------------------------------
CREATE SEQUENCE cash.engineer_payments_draft_seq AS integer;
CREATE TABLE cash.engineer_payments (
    id               integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    payment_no       varchar(30),                                     -- EP-2026-00001 (من أول ترحيل)
    draft_no         integer        NOT NULL DEFAULT nextval('cash.engineer_payments_draft_seq'),
    payment_date     date           NOT NULL,
    fiscal_year_id   integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    engineer_id      integer        NOT NULL REFERENCES party.sales_engineers (id) ON DELETE RESTRICT,
    source_kind      varchar(10)    NOT NULL,                         -- treasury خزنة · bank حساب بنك
    treasury_id      integer        REFERENCES cash.treasuries (id) ON DELETE RESTRICT,
    bank_account_id  integer        REFERENCES cash.bank_accounts (id) ON DELETE RESTRICT,
    amount           numeric(18,2)  NOT NULL,
    reference_no     varchar(40),                                     -- رقم الإيصال أو التحويل (اختياري)
    description      varchar(500),
    status           varchar(10)    NOT NULL DEFAULT 'draft',
    created_by       integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    posted_at        timestamptz,
    posted_by        integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at       timestamptz    NOT NULL DEFAULT now(),
    updated_at       timestamptz    NOT NULL DEFAULT now(),
    row_version      integer        NOT NULL DEFAULT 1 CONSTRAINT engineer_payments_row_version_chk CHECK (row_version > 0),
    CONSTRAINT engineer_payments_no_unique UNIQUE (payment_no),
    CONSTRAINT engineer_payments_draft_no_unique UNIQUE (draft_no),
    CONSTRAINT engineer_payments_status_chk CHECK (status IN ('draft', 'posted', 'cancelled')),
    CONSTRAINT engineer_payments_amount_chk CHECK (amount > 0),
    CONSTRAINT engineer_payments_ref_chk CHECK (reference_no IS NULL OR btrim(reference_no) <> ''),
    CONSTRAINT engineer_payments_desc_chk CHECK (description IS NULL OR btrim(description) <> ''),
    CONSTRAINT engineer_payments_source_chk CHECK (
        (source_kind = 'treasury' AND treasury_id IS NOT NULL AND bank_account_id IS NULL)
        OR (source_kind = 'bank' AND bank_account_id IS NOT NULL AND treasury_id IS NULL)),
    CONSTRAINT engineer_payments_posted_chk CHECK (
        (status = 'posted') = (posted_at IS NOT NULL) AND (status = 'draft' OR payment_no IS NOT NULL))
);
ALTER SEQUENCE cash.engineer_payments_draft_seq OWNED BY cash.engineer_payments.draft_no;
COMMENT ON TABLE cash.engineer_payments IS
    'سداد مهندسين المبيعات من خزنة أو بنك على حساب المهندس كله · مسودة ← مرحّل بقيد أوتوماتيك · الرقم EP من أول ترحيل';

CREATE INDEX engineer_payments_date_idx ON cash.engineer_payments (payment_date DESC, id DESC);
CREATE INDEX engineer_payments_year_idx ON cash.engineer_payments (fiscal_year_id, status);
CREATE INDEX engineer_payments_engineer_idx ON cash.engineer_payments (engineer_id, payment_date DESC, id DESC);
CREATE INDEX engineer_payments_treasury_idx ON cash.engineer_payments (treasury_id);
CREATE INDEX engineer_payments_bank_idx ON cash.engineer_payments (bank_account_id);
CREATE INDEX engineer_payments_created_by_idx ON cash.engineer_payments (created_by);
CREATE INDEX engineer_payments_posted_by_idx ON cash.engineer_payments (posted_by);

-- ---------------------------------------------------------------------------
-- 3) الحماية (إضافة / تعديل / ترحيل / إلغاء ترحيل / إلغاء / مسح)
-- ---------------------------------------------------------------------------
CREATE FUNCTION cash.engineer_payments_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y       core.fiscal_years%ROWTYPE;
    oy      core.fiscal_years%ROWTYPE;
    e       record;
    lbl     text;
    frozen  constant text[] := ARRAY['status', 'posted_at', 'posted_by', 'row_version', 'updated_at'];
BEGIN
    IF TG_OP <> 'INSERT' THEN
        lbl := 'سداد المهندس ' || coalesce(OLD.payment_no, 'مسودة ' || OLD.draft_no);
        IF OLD.status = 'cancelled' THEN
            RAISE EXCEPTION '% ملغي — مايتعدّلش ولا يتمسح.', lbl;
        END IF;
        -- FOR SHARE: محدش يقفل السنة وإحنا بنعدّل فيها.
        SELECT * INTO oy FROM core.fiscal_years WHERE id = OLD.fiscal_year_id FOR SHARE;
        IF oy.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — سداد المهندسين بتاعها مايتعدّلش ولا يتمسح ولا يتلغى ترحيله.', oy.year_code;
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'posted' THEN
            RAISE EXCEPTION '% مرحّل — مايتمسحش (الغي ترحيله الأول).', lbl;
        END IF;
        IF OLD.payment_no IS NOT NULL THEN
            RAISE EXCEPTION '% خد رقم رسمي قبل كده — مايتمسحش عشان الأرقام ماتعملش فجوة (عدّله ورحّله تاني أو الغيه).', lbl;
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' OR NEW.payment_no IS NOT NULL THEN
            RAISE EXCEPTION 'السداد الجديد بيتسجل مسودة الأول (وبعدين يترحّل).';
        END IF;
    ELSE
        IF NEW.draft_no <> OLD.draft_no OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR (OLD.payment_no IS NOT NULL AND NEW.payment_no IS DISTINCT FROM OLD.payment_no) THEN
            RAISE EXCEPTION 'رقم السداد ثابت.';
        END IF;
        IF (OLD.status = 'posted' OR NEW.status = 'cancelled')
           AND (to_jsonb(NEW) - frozen) IS DISTINCT FROM (to_jsonb(OLD) - frozen) THEN
            RAISE EXCEPTION '% % — مايتعدّلش%', lbl, CASE OLD.status WHEN 'posted' THEN 'مرحّل' ELSE 'بيتلغي' END,
                CASE OLD.status WHEN 'posted' THEN ' (الغي ترحيله الأول).' ELSE '.' END;
        END IF;
        IF OLD.status = 'posted' THEN
            IF NEW.status = 'cancelled' THEN
                RAISE EXCEPTION '% مرحّل — الغي ترحيله الأول.', lbl;
            END IF;
            IF NEW.status = 'posted' THEN
                RETURN NEW;
            END IF;
        END IF;
        NEW.updated_at := now();
        IF OLD.status = 'posted' OR NEW.status = 'cancelled' THEN
            IF NEW.payment_no IS NULL THEN
                RAISE EXCEPTION '% من غير رقم رسمي — امسحه بدل ما تلغيه.', lbl;
            END IF;
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
            RETURN NEW;
        END IF;
    END IF;

    -- من هنا: مسودة بتتحفظ أو بتترحّل.
    SELECT * INTO y FROM core.fiscal_years WHERE NEW.payment_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.payment_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش يتسجل فيها سداد.', y.year_code;
    END IF;
    NEW.fiscal_year_id := y.id;
    IF NEW.payment_no IS NOT NULL AND NEW.fiscal_year_id <> OLD.fiscal_year_id THEN
        RAISE EXCEPTION '% رقمه من سنة % — تاريخه لازم يفضل في نفس السنة.', lbl, oy.year_code;
    END IF;
    SELECT code, name_ar, is_active INTO e FROM party.sales_engineers WHERE id = NEW.engineer_id FOR SHARE;
    IF NOT e.is_active THEN
        RAISE EXCEPTION 'المهندس «% %» موقوف — فعّله الأول من شاشة «مهندسين المبيعات».', e.code, e.name_ar;
    END IF;
    IF (NEW.source_kind = 'treasury' AND NEW.treasury_id IS NOT NULL) OR (NEW.source_kind = 'bank' AND NEW.bank_account_id IS NOT NULL) THEN
        PERFORM cash.cash_transfer_endpoint_check(NEW.source_kind, NEW.treasury_id, NEW.bank_account_id, 'السداد من');
    END IF;                                              -- الناقص أو الغلط بيرفضه engineer_payments_source_chk

    NEW.posted_at := NULL;
    IF NEW.status = 'posted' THEN
        IF NEW.payment_no IS NULL THEN
            NEW.payment_no := core.next_document_no('engineer_payment', NEW.payment_date);   -- جوه قفل العدّاد
        END IF;
        NEW.posted_at := now();
    ELSE
        NEW.posted_by := NULL;
    END IF;
    RETURN NEW;
END $$;

-- آخر الـ transaction: المرحّل قيده بمبلغه على المهندس وحساب الخزنة / البنك بالظبط، واللي مش مرحّل مالوش قيد.
CREATE FUNCTION cash.engineer_payments_entry_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v       cash.engineer_payments%ROWTYPE;
    e       acc.journal_entries%ROWTYPE;
    lbl     text;
    source  integer;
BEGIN
    SELECT * INTO v FROM cash.engineer_payments WHERE id = NEW.id;
    IF NOT FOUND THEN
        RETURN NULL;                                     -- اتمسح في نفس الـ transaction
    END IF;
    lbl := 'سداد المهندس ' || coalesce(v.payment_no, 'مسودة ' || v.draft_no);
    SELECT * INTO e FROM acc.journal_entries WHERE source_type = 'engineer_payment' AND source_id = v.id;
    IF v.status <> 'posted' THEN
        IF e.id IS NOT NULL THEN
            RAISE EXCEPTION '% مش مرحّل وليه قيد — إلغاء الترحيل لازم يمسح القيد في نفس العملية.', lbl;
        END IF;
        RETURN NULL;
    END IF;
    IF e.status IS DISTINCT FROM 'posted' THEN
        RAISE EXCEPTION '% مرحّل من غير قيد — الترحيل لازم يعمل القيد في نفس العملية.', lbl;
    END IF;
    source := CASE v.source_kind WHEN 'treasury' THEN (SELECT account_id FROM cash.treasuries WHERE id = v.treasury_id)
                                 ELSE (SELECT account_id FROM cash.bank_accounts WHERE id = v.bank_account_id) END;
    IF e.total_debit <> v.amount
       OR (SELECT coalesce(sum(debit), 0) FROM acc.journal_lines WHERE entry_id = e.id AND engineer_id = v.engineer_id) <> v.amount
       OR (SELECT coalesce(sum(credit), 0) FROM acc.journal_lines WHERE entry_id = e.id AND account_id = source) <> v.amount THEN
        RAISE EXCEPTION 'قيد % مش زي مبلغه على المهندس والخزنة / البنك.', lbl;
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER engineer_payments_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON cash.engineer_payments
    FOR EACH ROW EXECUTE FUNCTION cash.engineer_payments_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON cash.engineer_payments
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();
CREATE CONSTRAINT TRIGGER engineer_payments_entry_trg AFTER INSERT OR UPDATE ON cash.engineer_payments
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION cash.engineer_payments_entry_check();

-- ---------------------------------------------------------------------------
-- 4) السنة المالية: نفس 0077 + مسودات السداد بتمنع القفل (وتغيير المدة)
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
                                    ['sales.engineer_commissions', 'commission_date'],
                                    ['cash.engineer_payments', 'payment_date']];
BEGIN
    IF (NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date) THEN
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND %I NOT BETWEEN $2 AND $3', t[1], t[2])
                INTO c USING OLD.id, NEW.start_date, NEW.end_date;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'فيه % سند (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك وبيع أصول وتقييم عملات ونسب مهندسين وسدادهم) في السنة % تاريخه برّا المدة الجديدة — مينفعش تغيّر التواريخ كده.',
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
            RAISE EXCEPTION 'السنة المالية % فيها % سند مسودة (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي ومصروفات وأصول وإهلاك وبيع أصول وتقييم عملات ونسب مهندسين وسدادهم) — رحّلهم أو امسحهم قبل القفل.',
                OLD.year_code, n;
        END IF;
    END IF;
    RETURN NEW;
END $$;
