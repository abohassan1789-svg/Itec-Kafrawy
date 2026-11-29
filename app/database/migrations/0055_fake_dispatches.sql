-- 0055: «الصرف الوهمي» (المرحلة 8 — «إذن صرف وهمي» · قرار المستخدم 2026-11-29: «خلّي الصرف الوهمي زي فاتورة المبيعات
--       أو الصرف في التصميم» ← نفس شاشة فاتورة البيع (النموذج 1) من غير 10 نماذج).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- ردود المستخدم (2026-11-29):
--   * **«نفس الأكسس حالياً»** (SallesInvoiceW «إذن صرف فرعي» + QuantityStore4 «المخزن الوهمي»): الصرف الوهمي **بيطلع من
--     المخزن الوهمي بس وبيقلّل رصيده** ← حركة «خروج» في دفتر المخزون على المخزن الوهمي = **كمية بس** (cost_mode none —
--     مابتدخلش في المتوسط ولا قيمة المخزون) · **مفيش قيد خالص** ورصيد العميل مابيتأثرش.
--   * **الأسعار والإجمالي زي الأكسس** (السعر · الخصم · الضريبة · الإجمالي) — للطباعة والمتابعة بس.
--   * **«حوّل لفاتورة بيع»**: بيعمل **مسودة فاتورة بيع** بنفس العميل والأصناف والأسعار (من مخزن حقيقي)، والإذن بيتعلّم
--     «اتحوّل» (`converted_invoice_id`) — مايتحوّلش مرتين، ومايتلغيش ترحيله وهو متحوّل (لو الفاتورة المسودة اتمسحت
--     العلامة بتتشال لوحدها).
--   * الترقيم والترحيل والصلاحيات **زي فاتورة البيع**: مسودة ← ترحيل برقم FD-2026-00001 كل سنة ← إلغاء ترحيل بصلاحية ·
--     الرصيد الناقص في الوهمي بصلاحية «من غير رصيد» · أمر التوريد اختياري لنفس العميل · الأصناف المخزنية بس (الخدمي
--     مالوش رصيد في الوهمي).
-- الحماية في القاعدة نفسها: السنة · المرحّل · الرقم · العميل نشط · المخزن **وهمي** ونشط · الصنف مخزني ونشط · الوحدة ·
-- الضريبة · العملة · أمر التوريد لنفس العميل · المرحّل ليه حركة مخزون وهمية لكل سطر **ومالوش قيد** والمسودة مالهاش حركات.

-- ---------------------------------------------------------------------------
-- 1) الترقيم + نوع حركة المخزون
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('fake_dispatch', 'إذن صرف وهمي', 'FD', 5);
INSERT INTO inv.stock_doc_types (code, name_ar, sort_order) VALUES
    ('fake_dispatch', 'إذن صرف وهمي', (SELECT max(sort_order) + 1 FROM inv.stock_doc_types));

-- ---------------------------------------------------------------------------
-- 2) الجداول
-- ---------------------------------------------------------------------------
CREATE SEQUENCE sales.fake_dispatches_draft_seq AS integer;
CREATE TABLE sales.fake_dispatches (
    id                    integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dispatch_no           varchar(30),                                  -- FD-2026-00001 (من أول ترحيل)
    draft_no              integer        NOT NULL DEFAULT nextval('sales.fake_dispatches_draft_seq'),
    dispatch_date         date           NOT NULL,
    fiscal_year_id        integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    customer_id           integer        NOT NULL REFERENCES party.customers (id) ON DELETE RESTRICT,
    customer_ref          varchar(40),                                  -- رقم أمر العميل (اختياري)
    stock_kind            varchar(10)    NOT NULL DEFAULT 'invoice',     -- invoice فاتورة · statement بيان
    prices_include_vat    boolean        NOT NULL DEFAULT false,
    warehouse_id          integer        REFERENCES inv.warehouses (id) ON DELETE RESTRICT,   -- المخزن الوهمي الافتراضي
    project_id            integer        REFERENCES acc.projects (id) ON DELETE RESTRICT,     -- أمر التوريد (اختياري)
    employee_id           integer        REFERENCES party.employees (id) ON DELETE RESTRICT,  -- الموظف المسؤول (اختياري)
    currency_mode         varchar(10)    NOT NULL DEFAULT 'single',
    currency_code         char(3)        NOT NULL REFERENCES core.currencies (code) ON DELETE RESTRICT,
    fx_rate               numeric(18,6)  NOT NULL DEFAULT 1,
    discount_amount       numeric(18,2)  NOT NULL DEFAULT 0,
    gross_amount          numeric(18,2)  NOT NULL DEFAULT 0,
    line_discount         numeric(18,2)  NOT NULL DEFAULT 0,
    net_amount            numeric(18,2)  NOT NULL DEFAULT 0,
    vat_amount            numeric(18,2)  NOT NULL DEFAULT 0,
    total_amount          numeric(18,2)  NOT NULL DEFAULT 0,
    net_base              numeric(18,2)  NOT NULL DEFAULT 0,
    vat_base              numeric(18,2)  NOT NULL DEFAULT 0,
    total_base            numeric(18,2)  NOT NULL DEFAULT 0,
    discount_base         numeric(18,2)  NOT NULL DEFAULT 0,
    description           varchar(500),
    converted_invoice_id  integer        REFERENCES sales.sales_invoices (id) ON DELETE SET NULL,  -- «اتحوّل لفاتورة بيع»
    converted_at          timestamptz,
    status                varchar(10)    NOT NULL DEFAULT 'draft',
    created_by            integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    posted_at             timestamptz,
    posted_by             integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at            timestamptz    NOT NULL DEFAULT now(),
    updated_at            timestamptz    NOT NULL DEFAULT now(),
    row_version           integer        NOT NULL DEFAULT 1 CONSTRAINT fake_dispatches_row_version_chk CHECK (row_version > 0),
    CONSTRAINT fake_dispatches_no_unique UNIQUE (dispatch_no),
    CONSTRAINT fake_dispatches_draft_no_unique UNIQUE (draft_no),
    CONSTRAINT fake_dispatches_converted_unique UNIQUE (converted_invoice_id),
    CONSTRAINT fake_dispatches_status_chk CHECK (status IN ('draft', 'posted')),
    CONSTRAINT fake_dispatches_kind_chk CHECK (stock_kind IN ('invoice', 'statement')),
    CONSTRAINT fake_dispatches_mode_chk CHECK (currency_mode IN ('single', 'multi')
        AND (currency_mode = 'single' OR (fx_rate = 1 AND discount_amount = 0))),
    CONSTRAINT fake_dispatches_rate_chk CHECK (fx_rate > 0),
    CONSTRAINT fake_dispatches_amounts_chk CHECK (
        discount_amount >= 0 AND gross_amount >= 0 AND line_discount >= 0 AND net_amount >= 0 AND vat_amount >= 0
        AND total_amount = net_amount + vat_amount AND net_base >= 0 AND vat_base >= 0 AND discount_base >= 0
        AND total_base = net_base + vat_base),
    CONSTRAINT fake_dispatches_ref_chk CHECK (customer_ref IS NULL OR btrim(customer_ref) <> ''),
    CONSTRAINT fake_dispatches_desc_chk CHECK (description IS NULL OR btrim(description) <> ''),
    CONSTRAINT fake_dispatches_posted_chk CHECK (
        (status = 'posted') = (posted_at IS NOT NULL) AND (status = 'draft' OR dispatch_no IS NOT NULL)),
    CONSTRAINT fake_dispatches_converted_chk CHECK (
        (converted_invoice_id IS NULL OR status = 'posted')
        AND (converted_invoice_id IS NULL) = (converted_at IS NULL))
);
ALTER SEQUENCE sales.fake_dispatches_draft_seq OWNED BY sales.fake_dispatches.draft_no;
COMMENT ON TABLE sales.fake_dispatches IS
    'الصرف الوهمي (إذن صرف وهمي): عميل + أصناف من المخزن الوهمي · مسودة ← مرحّل بحركات كمية بس في دفتر المخزون '
    '(من غير قيد) · الأسعار للطباعة والمتابعة · «حوّل لفاتورة بيع» = مسودة فاتورة بيع';

CREATE TABLE sales.fake_dispatch_lines (
    id               integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dispatch_id      integer        NOT NULL REFERENCES sales.fake_dispatches (id) ON DELETE CASCADE,
    line_no          smallint       NOT NULL,
    item_id          integer        NOT NULL REFERENCES inv.items (id) ON DELETE RESTRICT,
    warehouse_id     integer        NOT NULL REFERENCES inv.warehouses (id) ON DELETE RESTRICT,
    unit_id          integer        NOT NULL REFERENCES inv.units (id) ON DELETE RESTRICT,
    factor           numeric(18,6)  NOT NULL DEFAULT 1,
    qty              numeric(18,6)  NOT NULL,
    base_qty         numeric(18,6)  GENERATED ALWAYS AS (round(qty * factor, 6)) STORED,
    unit_price       numeric(18,6)  NOT NULL,
    discount_pct     numeric(7,4)   NOT NULL DEFAULT 0,
    tax_code_id      integer        REFERENCES acc.tax_codes (id) ON DELETE RESTRICT,
    tax_rate         numeric(7,4)   NOT NULL DEFAULT 0,
    currency_code    char(3)        NOT NULL REFERENCES core.currencies (code) ON DELETE RESTRICT,
    fx_rate          numeric(18,6)  NOT NULL DEFAULT 1,
    gross_amount     numeric(18,2)  NOT NULL,
    line_discount    numeric(18,2)  NOT NULL DEFAULT 0,
    header_discount  numeric(18,2)  NOT NULL DEFAULT 0,
    net_amount       numeric(18,2)  NOT NULL,
    vat_amount       numeric(18,2)  NOT NULL DEFAULT 0,
    total_amount     numeric(18,2)  NOT NULL,
    net_base         numeric(18,2)  NOT NULL,
    vat_base         numeric(18,2)  NOT NULL DEFAULT 0,
    total_base       numeric(18,2)  NOT NULL,
    discount_base    numeric(18,2)  NOT NULL DEFAULT 0,
    CONSTRAINT fake_dispatch_lines_no_unique UNIQUE (dispatch_id, line_no),
    CONSTRAINT fake_dispatch_lines_line_chk CHECK (line_no > 0),
    CONSTRAINT fake_dispatch_lines_factor_chk CHECK (factor > 0),
    CONSTRAINT fake_dispatch_lines_qty_chk CHECK (qty > 0 AND round(qty * factor, 6) > 0),
    CONSTRAINT fake_dispatch_lines_price_chk CHECK (unit_price >= 0),
    CONSTRAINT fake_dispatch_lines_disc_chk CHECK (discount_pct >= 0 AND discount_pct <= 100),
    CONSTRAINT fake_dispatch_lines_tax_chk CHECK (tax_rate >= 0 AND (tax_code_id IS NOT NULL OR tax_rate = 0)),
    CONSTRAINT fake_dispatch_lines_rate_chk CHECK (fx_rate > 0),
    CONSTRAINT fake_dispatch_lines_amounts_chk CHECK (
        gross_amount >= 0 AND line_discount >= 0 AND header_discount >= 0 AND line_discount <= gross_amount
        AND net_amount >= 0 AND vat_amount >= 0 AND total_amount = net_amount + vat_amount
        AND net_base = round(net_amount * fx_rate, 2) AND vat_base = round(vat_amount * fx_rate, 2)
        AND total_base = net_base + vat_base AND discount_base >= 0)
);
COMMENT ON TABLE sales.fake_dispatch_lines IS
    'أصناف الصرف الوهمي: الصنف من المخزن الوهمي · الكمية بالوحدة × المعامل · السعر والمبالغ للطباعة (من غير قيد)';

CREATE INDEX fake_dispatches_date_idx ON sales.fake_dispatches (dispatch_date DESC, id DESC);
CREATE INDEX fake_dispatches_year_idx ON sales.fake_dispatches (fiscal_year_id, status);
CREATE INDEX fake_dispatches_customer_idx ON sales.fake_dispatches (customer_id, dispatch_date DESC);
CREATE INDEX fake_dispatches_ref_idx ON sales.fake_dispatches (customer_ref) WHERE customer_ref IS NOT NULL;
CREATE INDEX fake_dispatches_warehouse_idx ON sales.fake_dispatches (warehouse_id) WHERE warehouse_id IS NOT NULL;
CREATE INDEX fake_dispatches_project_idx ON sales.fake_dispatches (project_id) WHERE project_id IS NOT NULL;
CREATE INDEX fake_dispatches_employee_idx ON sales.fake_dispatches (employee_id) WHERE employee_id IS NOT NULL;
CREATE INDEX fake_dispatches_currency_idx ON sales.fake_dispatches (currency_code);
CREATE INDEX fake_dispatches_created_by_idx ON sales.fake_dispatches (created_by);
CREATE INDEX fake_dispatches_posted_by_idx ON sales.fake_dispatches (posted_by);
CREATE INDEX fake_dispatches_desc_idx ON sales.fake_dispatches (lower(description) varchar_pattern_ops)
    WHERE description IS NOT NULL;
CREATE INDEX fake_dispatch_lines_item_idx ON sales.fake_dispatch_lines (item_id);
CREATE INDEX fake_dispatch_lines_warehouse_idx ON sales.fake_dispatch_lines (warehouse_id);
CREATE INDEX fake_dispatch_lines_unit_idx ON sales.fake_dispatch_lines (unit_id);
CREATE INDEX fake_dispatch_lines_tax_idx ON sales.fake_dispatch_lines (tax_code_id);
CREATE INDEX fake_dispatch_lines_currency_idx ON sales.fake_dispatch_lines (currency_code);

-- ---------------------------------------------------------------------------
-- 3) الحماية
-- ---------------------------------------------------------------------------
CREATE FUNCTION sales.fake_dispatches_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y        core.fiscal_years%ROWTYPE;
    oy       core.fiscal_years%ROWTYPE;
    lbl      text;
    posting  boolean;
    m        record;
    base     text;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        lbl := 'إذن الصرف الوهمي ' || coalesce(OLD.dispatch_no, 'مسودة ' || OLD.draft_no);
        SELECT * INTO oy FROM core.fiscal_years WHERE id = OLD.fiscal_year_id FOR SHARE;
        IF oy.status = 'closed' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — أذونها ماتتعدّلش ولا تتمسح ولا يتلغى ترحيلها.', oy.year_code;
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'posted' THEN
            RAISE EXCEPTION '% مرحّل — مايتمسحش (الغي ترحيله الأول).', lbl;
        END IF;
        IF OLD.dispatch_no IS NOT NULL THEN
            RAISE EXCEPTION '% خد رقم رسمي قبل كده — مايتمسحش عشان الأرقام ماتعملش فجوة (عدّله ورحّله تاني).', lbl;
        END IF;
        RETURN OLD;
    END IF;

    SELECT * INTO y FROM core.fiscal_years WHERE NEW.dispatch_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.dispatch_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش يتسجل فيها إذن.', y.year_code;
    END IF;
    NEW.fiscal_year_id := y.id;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' OR NEW.dispatch_no IS NOT NULL OR NEW.converted_invoice_id IS NOT NULL THEN
            RAISE EXCEPTION 'الإذن الجديد بيتسجل مسودة الأول (وبعدين يترحّل).';
        END IF;
        NEW.posted_at := NULL;
        NEW.posted_by := NULL;
        posting := false;
    ELSE
        IF NEW.draft_no <> OLD.draft_no OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR (OLD.dispatch_no IS NOT NULL AND NEW.dispatch_no IS DISTINCT FROM OLD.dispatch_no) THEN
            RAISE EXCEPTION 'رقم الإذن ثابت.';
        END IF;
        IF OLD.dispatch_no IS NOT NULL AND NEW.fiscal_year_id <> OLD.fiscal_year_id THEN
            RAISE EXCEPTION '% رقمه من سنة % — تاريخه لازم يفضل في نفس السنة.', lbl, oy.year_code;
        END IF;
        IF OLD.status = 'posted' THEN
            IF NEW.status = 'posted' THEN
                -- المرحّل: علامة «اتحوّل لفاتورة بيع» بس تتكتب / تتشال.
                IF (to_jsonb(NEW) - 'row_version' - 'updated_at' - 'converted_invoice_id' - 'converted_at') IS DISTINCT FROM
                   (to_jsonb(OLD) - 'row_version' - 'updated_at' - 'converted_invoice_id' - 'converted_at') THEN
                    RAISE EXCEPTION '% مرحّل — مايتعدّلش (الغي ترحيله الأول).', lbl;
                END IF;
                IF NEW.converted_invoice_id IS NOT NULL AND OLD.converted_invoice_id IS NOT NULL
                   AND NEW.converted_invoice_id <> OLD.converted_invoice_id THEN
                    RAISE EXCEPTION '% اتحوّل لفاتورة بيع قبل كده.', lbl;
                END IF;
                IF NEW.converted_invoice_id IS NULL THEN
                    NEW.converted_at := NULL;          -- مسودة الفاتورة اتمسحت (ON DELETE SET NULL) ← العلامة بتتشال
                END IF;
                NEW.updated_at := now();
                RETURN NEW;
            END IF;
            IF OLD.converted_invoice_id IS NOT NULL THEN
                RAISE EXCEPTION '% اتحوّل لفاتورة بيع — امسح مسودة الفاتورة الأول (أو سيبه).', lbl;
            END IF;
            IF (to_jsonb(NEW) - 'status' - 'posted_at' - 'posted_by' - 'row_version' - 'updated_at') IS DISTINCT FROM
               (to_jsonb(OLD) - 'status' - 'posted_at' - 'posted_by' - 'row_version' - 'updated_at') THEN
                RAISE EXCEPTION 'إلغاء الترحيل بيرجّع الإذن مسودة بس — التعديل بعد كده.';
            END IF;
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
            NEW.updated_at := now();
            RETURN NEW;
        END IF;
        IF NEW.converted_invoice_id IS NOT NULL THEN
            RAISE EXCEPTION 'الإذن لازم يترحّل الأول قبل ما يتحوّل لفاتورة بيع.';
        END IF;
        posting := NEW.status = 'posted';
        IF posting THEN
            IF NOT EXISTS (SELECT 1 FROM sales.fake_dispatch_lines WHERE dispatch_id = NEW.id) THEN
                RAISE EXCEPTION '% مافيهوش أصناف — ضيف صنف واحد على الأقل قبل الترحيل.', lbl;
            END IF;
            IF NEW.dispatch_no IS NULL THEN
                NEW.dispatch_no := core.next_document_no('fake_dispatch', NEW.dispatch_date);   -- جوه قفل العدّاد
            END IF;
            NEW.posted_at := now();
        ELSE
            NEW.posted_at := NULL;
            NEW.posted_by := NULL;
        END IF;
        NEW.updated_at := now();
    END IF;

    -- العميل نشط (العميل النقدي مسموح — مفيش دفع في الإذن الوهمي).
    IF TG_OP = 'INSERT' OR posting OR NEW.customer_id IS DISTINCT FROM OLD.customer_id THEN
        SELECT code, name_ar, is_active INTO m FROM party.customers WHERE id = NEW.customer_id FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'العميل مش موجود (ممكن يكون اتمسح) — دوس «تحديث».';
        END IF;
        IF NOT m.is_active THEN
            RAISE EXCEPTION 'العميل «% %» موقوف — اختار عميل نشط.', m.code, m.name_ar;
        END IF;
    END IF;

    -- العملة: «متعدد» = بالجنيه (كل سطر بعملته) · الأساسية سعرها 1 · العملة نشطة.
    SELECT code INTO base FROM core.currencies WHERE is_base;
    IF NEW.currency_mode = 'multi' AND NEW.currency_code <> base THEN
        RAISE EXCEPTION 'الإذن «متعدد العملات» إجمالياته بالعملة الأساسية (%) — كل سطر بعملته.', base;
    END IF;
    IF NEW.currency_code = base AND NEW.fx_rate <> 1 THEN
        RAISE EXCEPTION 'العملة الأساسية (%) سعرها 1.', base;
    END IF;
    IF TG_OP = 'INSERT' OR posting OR NEW.currency_code IS DISTINCT FROM OLD.currency_code THEN
        IF NOT (SELECT is_active FROM core.currencies WHERE code = NEW.currency_code) THEN
            RAISE EXCEPTION 'العملة % موقوفة — اختار عملة نشطة.', NEW.currency_code;
        END IF;
    END IF;

    -- المخزن الافتراضي (اختياري): وهمي.
    IF NEW.warehouse_id IS NOT NULL AND (TG_OP = 'INSERT' OR NEW.warehouse_id IS DISTINCT FROM OLD.warehouse_id) THEN
        SELECT code, name_ar, is_virtual INTO m FROM inv.warehouses WHERE id = NEW.warehouse_id FOR SHARE;
        IF NOT m.is_virtual THEN
            RAISE EXCEPTION 'المخزن «% %» مش وهمي — الصرف الوهمي من المخزن الوهمي بس (البيع من الحقيقي في «فاتورة البيع»).',
                m.code, m.name_ar;
        END IF;
    END IF;

    -- أمر التوريد (اختياري): جاري · ولو ليه عميل لازم نفس العميل.
    IF NEW.project_id IS NOT NULL AND (TG_OP = 'INSERT' OR posting OR NEW.project_id IS DISTINCT FROM OLD.project_id
                                       OR NEW.customer_id IS DISTINCT FROM OLD.customer_id) THEN
        SELECT code, status, customer_id INTO m FROM acc.projects WHERE id = NEW.project_id FOR SHARE;
        IF m.status IS DISTINCT FROM 'open' THEN
            RAISE EXCEPTION 'أمر التوريد % مش جاري — اختار أمر جاري أو سيبه فاضي.', m.code;
        END IF;
        IF m.customer_id IS NOT NULL AND m.customer_id <> NEW.customer_id THEN
            RAISE EXCEPTION 'أمر التوريد % لعميل تاني — اختار أمر لنفس العميل أو سيبه فاضي.', m.code;
        END IF;
    END IF;

    -- الموظف المسؤول (اختياري): نشط وقت الإضافة أو التغيير.
    IF NEW.employee_id IS NOT NULL AND (TG_OP = 'INSERT' OR NEW.employee_id IS DISTINCT FROM OLD.employee_id) THEN
        SELECT code, name_ar, is_active INTO m FROM party.employees WHERE id = NEW.employee_id FOR SHARE;
        IF NOT m.is_active THEN
            RAISE EXCEPTION 'الموظف «% %» موقوف — اختار موظف نشط أو سيبه فاضي.', m.code, m.name_ar;
        END IF;
    END IF;
    RETURN NEW;
END $$;

-- السطور: الإذن لازم مسودة · الصنف مخزني ونشط · المخزن وهمي ونشط · الوحدة بمعاملها · الضريبة · العملة.
CREATE FUNCTION sales.fake_dispatch_lines_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    h    record;
    it   record;
    w    record;
    tc   record;
    f    numeric;
    base text;
BEGIN
    SELECT status, dispatch_no, draft_no, stock_kind, currency_mode, currency_code, fx_rate INTO h
      FROM sales.fake_dispatches
     WHERE id = CASE WHEN TG_OP = 'DELETE' THEN OLD.dispatch_id ELSE NEW.dispatch_id END;
    IF NOT FOUND THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;   -- الإذن نفسه اتمسح (CASCADE)
    END IF;
    IF h.status <> 'draft' THEN
        RAISE EXCEPTION 'إذن الصرف الوهمي % مرحّل — أصنافه ماتتعدّلش (الغي ترحيله الأول).',
            coalesce(h.dispatch_no, 'مسودة ' || h.draft_no);
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.dispatch_id <> OLD.dispatch_id THEN
        RAISE EXCEPTION 'السطر مايتنقلش لإذن تاني.';
    END IF;

    SELECT code, name, is_service, is_active, unit_id INTO it FROM inv.items WHERE id = NEW.item_id FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'الصنف مش موجود (ممكن يكون اتمسح).';
    END IF;
    IF NOT it.is_active AND (TG_OP = 'INSERT' OR NEW.item_id <> OLD.item_id) THEN
        RAISE EXCEPTION 'الصنف % «%» موقوف — مايتصرفش.', it.code, it.name;
    END IF;
    IF it.is_service THEN
        RAISE EXCEPTION 'الصنف % «%» خدمي — الصرف الوهمي للأصناف المخزنية بس.', it.code, it.name;
    END IF;
    IF TG_OP = 'INSERT' OR NEW.warehouse_id IS DISTINCT FROM OLD.warehouse_id THEN
        SELECT code, name_ar, is_active, is_virtual INTO w FROM inv.warehouses WHERE id = NEW.warehouse_id FOR SHARE;
        IF NOT w.is_active THEN
            RAISE EXCEPTION 'المخزن «% %» موقوف — اختار مخزن نشط.', w.code, w.name_ar;
        END IF;
        IF NOT w.is_virtual THEN
            RAISE EXCEPTION 'المخزن «% %» مش وهمي — الصرف الوهمي من المخزن الوهمي بس.', w.code, w.name_ar;
        END IF;
    END IF;

    IF TG_OP = 'INSERT' OR NEW.item_id <> OLD.item_id OR NEW.unit_id <> OLD.unit_id OR NEW.factor <> OLD.factor THEN
        IF NEW.unit_id = it.unit_id THEN
            f := 1;
        ELSE
            SELECT factor INTO f FROM inv.item_units WHERE item_id = NEW.item_id AND unit_id = NEW.unit_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'الوحدة دي مش من وحدات الصنف % «%».', it.code, it.name;
            END IF;
        END IF;
        IF NEW.factor <> f THEN
            RAISE EXCEPTION 'معامل الوحدة للصنف % «%» اتغيّر — افتح الإذن من جديد.', it.code, it.name;
        END IF;
    END IF;

    -- الضريبة: البيان من غير ض.ق.م · الكود «إضافة» للمبيعات ونشط · النسبة = نسبة الكود.
    IF h.stock_kind = 'statement' AND (NEW.tax_code_id IS NOT NULL OR NEW.vat_amount <> 0) THEN
        RAISE EXCEPTION 'الصنف % «%»: «البيان» من غير ضريبة قيمة مضافة.', it.code, it.name;
    END IF;
    IF NEW.tax_code_id IS NULL THEN
        IF NEW.vat_amount <> 0 THEN
            RAISE EXCEPTION 'الصنف % «%»: من غير كود ضريبة — الضريبة لازم صفر.', it.code, it.name;
        END IF;
    ELSIF TG_OP = 'INSERT' OR NEW.tax_code_id IS DISTINCT FROM OLD.tax_code_id OR NEW.tax_rate <> OLD.tax_rate THEN
        SELECT code, kind, rate, applies_to, is_active INTO tc FROM acc.tax_codes WHERE id = NEW.tax_code_id FOR SHARE;
        IF tc.kind <> 'add' OR tc.applies_to NOT IN ('both', 'sales') THEN
            RAISE EXCEPTION 'كود الضريبة % مش لضريبة إضافة على المبيعات.', tc.code;
        END IF;
        IF NOT tc.is_active AND (TG_OP = 'INSERT' OR NEW.tax_code_id IS DISTINCT FROM OLD.tax_code_id) THEN
            RAISE EXCEPTION 'كود الضريبة % موقوف.', tc.code;
        END IF;
        IF NEW.tax_rate <> tc.rate THEN
            RAISE EXCEPTION 'نسبة كود الضريبة % اتغيّرت — افتح الإذن من جديد.', tc.code;
        END IF;
    END IF;

    SELECT code INTO base FROM core.currencies WHERE is_base;
    IF h.currency_mode = 'single' AND (NEW.currency_code <> h.currency_code OR NEW.fx_rate <> h.fx_rate) THEN
        RAISE EXCEPTION 'الصنف % «%»: عملة السطر وسعرها لازم زي الإذن (% × %).', it.code, it.name,
            h.currency_code, h.fx_rate;
    END IF;
    IF NEW.currency_code = base AND NEW.fx_rate <> 1 THEN
        RAISE EXCEPTION 'العملة الأساسية (%) سعرها 1.', base;
    END IF;
    IF h.currency_mode = 'multi' AND NEW.header_discount <> 0 THEN
        RAISE EXCEPTION 'الإذن «متعدد العملات» مالوش خصم إذن — الخصم على السطر بس.';
    END IF;
    RETURN NEW;
END $$;

-- المرحّل: حركة مخزون وهمية (كمية بس) لكل سطر + **مالوش قيد** · المسودة مالهاش حركات (آخر الـ transaction).
CREATE FUNCTION sales.fake_dispatches_post_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v      record;
    nl     integer;
    nm     integer;
    nreal  integer;
    total  numeric;
    disc   numeric;
    hd     numeric;
    bad    integer;
BEGIN
    SELECT id, status, dispatch_no, draft_no, total_base, discount_base, discount_amount, currency_mode,
           currency_code, fx_rate
      INTO v FROM sales.fake_dispatches WHERE id = NEW.id;
    IF v.id IS NULL THEN
        RETURN NULL;
    END IF;
    SELECT count(*), count(*) FILTER (WHERE NOT is_virtual OR qty >= 0) INTO nm, nreal
      FROM inv.stock_movements WHERE source_type = 'fake_dispatch' AND source_id = v.id;
    IF nreal > 0 THEN
        RAISE EXCEPTION 'إذن الصرف الوهمي %: حركاته لازم «خروج» من مخزن وهمي بس.', coalesce(v.dispatch_no, v.draft_no::text);
    END IF;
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
    ELSIF nm > 0 THEN
        RAISE EXCEPTION 'إذن الصرف الوهمي % مسودة وليه حركات مخزون — إلغاء الترحيل لازم يمسحها في نفس العملية.',
            coalesce(v.dispatch_no, 'مسودة ' || v.draft_no);
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER fake_dispatches_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON sales.fake_dispatches
    FOR EACH ROW EXECUTE FUNCTION sales.fake_dispatches_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON sales.fake_dispatches
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();
CREATE CONSTRAINT TRIGGER fake_dispatches_post_trg AFTER INSERT OR UPDATE ON sales.fake_dispatches
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sales.fake_dispatches_post_check();
CREATE TRIGGER fake_dispatch_lines_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON sales.fake_dispatch_lines
    FOR EACH ROW EXECUTE FUNCTION sales.fake_dispatch_lines_guard();

-- ---------------------------------------------------------------------------
-- 4) السنة المالية: نفس الحماية + الصرف الوهمي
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
                                    ['sales.sales_returns', 'return_date'], ['sales.fake_dispatches', 'dispatch_date']];
BEGIN
    IF (NEW.start_date, NEW.end_date) IS DISTINCT FROM (OLD.start_date, OLD.end_date) THEN
        FOREACH t SLICE 1 IN ARRAY docs LOOP
            CONTINUE WHEN to_regclass(t[1]) IS NULL;
            EXECUTE format('SELECT count(*) FROM %s WHERE fiscal_year_id = $1 AND %I NOT BETWEEN $2 AND $3', t[1], t[2])
                INTO c USING OLD.id, NEW.start_date, NEW.end_date;
            n := n + c;
        END LOOP;
        IF n > 0 THEN
            RAISE EXCEPTION 'فيه % سند (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي) في السنة % تاريخه برّا المدة الجديدة — مينفعش تغيّر التواريخ كده.',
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
            RAISE EXCEPTION 'السنة المالية % فيها % سند مسودة (سندات وحركات خزائن وبنوك وشيكات وعهد وشركاء وتحويلات مخازن وجرود وفواتير ومرتجعات شراء وبيع وصرف وهمي) — رحّلهم أو امسحهم قبل القفل.',
                OLD.year_code, n;
        END IF;
    END IF;
    RETURN NEW;
END $$;
