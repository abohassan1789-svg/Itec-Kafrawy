-- 0056: «فروق التكلفة» (المرحلة 8 — آخر بند · النموذج 1 من mockups/phase8/02_cost_differences.html، اختيار المستخدم
--       2026-11-29: «أختار النموذج الأول، ولكن لما أضغط على صف… يظهرها لي كواجهة منبثقة» — وباقي الأسئلة بالاقتراح).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
-- الفكرة: دفتر المخزون (0043) بيعيد حساب تكلفة الحركات لما مستند بتاريخ قديم يتسجّل أو يتلغى أو بيع «من غير رصيد»
-- يتصلّح بسعر الشراء — `value` = الصح دلوقتي · `booked_value` = اللي اتقيّد في قيد المستند نفسه. الفرق بيتقيّد هنا:
--   * **قيد لكل مستند** (CV-2026-00001 …) مربوط بالمستند الأصلي — كله بدوسة واحدة من الشاشة.
--   * **`booked_value` مابيتغيّرش** (قيود الفواتير والجرد والتحويلات بتتراجع عليه في القاعدة): اللي اتقيّد بقيود
--     الفروق بيتسجّل في `inv.cost_adjustment_lines.diff` لكل حركة، و**المستني القيد = value − booked_value − اللي اتقيّد**.
--   * القيد: الفرق (التكلفة زادت = موجب) على **تكلفة المبيعات** (من نوع الصنف) لفواتير البيع ومرتجعاتها، وعلى
--     **«فروق تكلفة المخزون» (cost_var)** للباقي (جرد · تحويل للوهمي · مرتجع مشتريات …) / **المخزون** من نوع الصنف —
--     والفرق بالسالب بيقلب الجنبين (المحرك).
--   * **إلغاء القيد** (بصلاحية): القيد بيتمسح والقيد بيتعلّم «ملغي» (الرقم بيفضل — مفيش فجوة) والفرق بيرجع يستنى.
--   * **إلغاء ترحيل المستند الأصلي** (أو إعادة ترحيله): قيود فروقه بتتلغي وتتمسح معاه لوحدها (السبب «المستند اتلغى»).
--   * **السنة ماتتقفلش وفيها فروق مستنية القيد.**
-- الحماية في القاعدة: الرقم والتاريخ في سنة مفتوحة · مش قبل تاريخ المستند · مابيتعدّلش ولا يتمسح (بيتلغي بس) ·
-- المرحّل ليه قيد مرحّل بمجموع فروق سطوره، والملغي مالوش قيد (آخر الـ transaction).

-- ---------------------------------------------------------------------------
-- 1) الترقيم + نوع المستند + قواعد الترحيل
-- ---------------------------------------------------------------------------
INSERT INTO core.document_types (code, name_ar, prefix, digits) VALUES
    ('cost_adjustment', 'قيد فروق تكلفة', 'CV', 5);

INSERT INTO acc.posting_doc_types (code, name_ar, sort_order) VALUES
    ('cost_adjustment', 'فروق تكلفة المخزون', (SELECT max(sort_order) + 1 FROM acc.posting_doc_types));

-- التكلفة زادت = مبلغ موجب (التكلفة مدين / المخزون دائن) · قلّت = سالب (الجنب بيتقلب).
INSERT INTO acc.posting_rules (doc_type, role, name_ar, side, account_source, default_key, category_kind, party_kind,
                               sort_order) VALUES
    ('cost_adjustment', 'cogs',      'تكلفة المبيعات',      'dr', 'category', NULL,       'cogs',      NULL, 1),
    ('cost_adjustment', 'variance',  'فروق تكلفة المخزون',  'dr', 'default',  'cost_var', NULL,        NULL, 2),
    ('cost_adjustment', 'inventory', 'المخزون',             'cr', 'category', NULL,       'inventory', NULL, 3);

-- ---------------------------------------------------------------------------
-- 2) الجداول
-- ---------------------------------------------------------------------------
CREATE TABLE inv.cost_adjustments (
    id              integer        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    adj_no          varchar(30)    NOT NULL,                        -- CV-2026-00001 (الـ trigger بيصرفه)
    adj_date        date           NOT NULL,                        -- تاريخ القيد
    fiscal_year_id  integer        NOT NULL REFERENCES core.fiscal_years (id) ON DELETE RESTRICT,
    source_type     varchar(30)    NOT NULL REFERENCES inv.stock_doc_types (code) ON DELETE RESTRICT,
    source_id       integer        NOT NULL,
    source_no       varchar(40)    NOT NULL,
    source_date     date           NOT NULL,
    amount          numeric(18,2)  NOT NULL,                        -- التكلفة زادت (+) / قلّت (−) = −مجموع diff السطور
    status          varchar(10)    NOT NULL DEFAULT 'posted',
    cancel_reason   varchar(10),                                    -- manual إلغاء بالصلاحية · source المستند اتلغى ترحيله
    cancelled_at    timestamptz,
    cancelled_by    integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_by      integer        REFERENCES sec.app_users (id) ON DELETE SET NULL,
    created_at      timestamptz    NOT NULL DEFAULT now(),
    updated_at      timestamptz    NOT NULL DEFAULT now(),
    row_version     integer        NOT NULL DEFAULT 1 CONSTRAINT cost_adjustments_row_version_chk CHECK (row_version > 0),
    CONSTRAINT cost_adjustments_no_unique UNIQUE (adj_no),
    CONSTRAINT cost_adjustments_amount_chk CHECK (amount <> 0),
    CONSTRAINT cost_adjustments_source_no_chk CHECK (btrim(source_no) <> ''),
    CONSTRAINT cost_adjustments_date_chk CHECK (adj_date >= source_date),
    CONSTRAINT cost_adjustments_status_chk CHECK (status IN ('posted', 'cancelled')),
    CONSTRAINT cost_adjustments_cancel_chk CHECK (
        (status = 'cancelled') = (cancel_reason IS NOT NULL) AND (status = 'cancelled') = (cancelled_at IS NOT NULL)
        AND (cancel_reason IS NULL OR cancel_reason IN ('manual', 'source')))
);
COMMENT ON TABLE inv.cost_adjustments IS
    'قيود فروق التكلفة: قيد لكل مستند تكلفة حركاته اتغيّرت بعد ما اتقيّدت (دفتر المخزون) — مرحّل / ملغي';

CREATE TABLE inv.cost_adjustment_lines (
    id              bigint         GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    adjustment_id   integer        NOT NULL REFERENCES inv.cost_adjustments (id) ON DELETE CASCADE,
    movement_id     bigint         REFERENCES inv.stock_movements (id) ON DELETE SET NULL,   -- بتفضى لو المستند اتلغى
    item_id         integer        NOT NULL REFERENCES inv.items (id) ON DELETE RESTRICT,
    stock_kind      varchar(10)    NOT NULL,
    qty             numeric(18,6)  NOT NULL,
    booked_value    numeric(18,2)  NOT NULL,     -- اللي كان متقيّد على الحركة وقت القيد (قيد المستند + الفروق قبله)
    value           numeric(18,2)  NOT NULL,     -- الصح وقت القيد
    diff            numeric(18,2)  NOT NULL,     -- value − booked_value (من ناحية المخزون: السالب = تكلفة طلعت زيادة)
    CONSTRAINT cost_adjustment_lines_diff_chk CHECK (diff <> 0 AND diff = value - booked_value),
    CONSTRAINT cost_adjustment_lines_kind_chk CHECK (stock_kind IN ('invoice', 'statement'))
);
COMMENT ON TABLE inv.cost_adjustment_lines IS
    'حركات قيد فروق التكلفة: لكل حركة اللي كان متقيّد والصح والفرق — المستني القيد = value − booked_value − فروقها المرحّلة';

CREATE INDEX cost_adjustments_source_idx ON inv.cost_adjustments (source_type, source_id, status);
CREATE INDEX cost_adjustments_date_idx ON inv.cost_adjustments (adj_date DESC, id DESC);
CREATE INDEX cost_adjustments_year_idx ON inv.cost_adjustments (fiscal_year_id, status);
CREATE INDEX cost_adjustments_created_by_idx ON inv.cost_adjustments (created_by);
CREATE INDEX cost_adjustments_cancelled_by_idx ON inv.cost_adjustments (cancelled_by);
CREATE INDEX cost_adjustment_lines_adj_idx ON inv.cost_adjustment_lines (adjustment_id);
CREATE INDEX cost_adjustment_lines_movement_idx ON inv.cost_adjustment_lines (movement_id) WHERE movement_id IS NOT NULL;
CREATE INDEX cost_adjustment_lines_item_idx ON inv.cost_adjustment_lines (item_id);

-- ---------------------------------------------------------------------------
-- 3) الحماية
-- ---------------------------------------------------------------------------
CREATE FUNCTION inv.cost_adjustments_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y  core.fiscal_years%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'قيد فروق التكلفة % مايتمسحش — بيتلغي بس (والرقم بيفضل).', OLD.adj_no;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF (NEW.adj_no, NEW.adj_date, NEW.fiscal_year_id, NEW.source_type, NEW.source_id, NEW.source_no,
            NEW.source_date, NEW.amount, NEW.created_by, NEW.created_at)
           IS DISTINCT FROM
           (OLD.adj_no, OLD.adj_date, OLD.fiscal_year_id, OLD.source_type, OLD.source_id, OLD.source_no,
            OLD.source_date, OLD.amount, OLD.created_by, OLD.created_at) THEN
            RAISE EXCEPTION 'قيد فروق التكلفة % مابيتعدّلش — الغيه والفرق هيرجع يستنى القيد.', OLD.adj_no;
        END IF;
        IF OLD.status = 'cancelled' AND NEW.status IS DISTINCT FROM 'cancelled' THEN
            RAISE EXCEPTION 'قيد فروق التكلفة % ملغي — مايرجعش (اعمل قيد جديد من الشاشة).', OLD.adj_no;
        END IF;
        NEW.updated_at := now();
        RETURN NEW;
    END IF;
    IF NEW.status <> 'posted' THEN
        RAISE EXCEPTION 'قيد فروق التكلفة بيتعمل مرحّل.';
    END IF;
    SELECT * INTO y FROM core.fiscal_years WHERE NEW.adj_date BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(NEW.adj_date, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش قيد فروق تكلفة بتاريخ %.', y.year_code,
            to_char(NEW.adj_date, 'DD/MM/YYYY');
    END IF;
    NEW.fiscal_year_id := y.id;
    NEW.adj_no := core.next_document_no('cost_adjustment', NEW.adj_date);        -- جوه قفل العدّاد
    IF NEW.adj_date < NEW.source_date THEN
        RAISE EXCEPTION 'تاريخ قيد الفروق (%) قبل تاريخ المستند % (%).', to_char(NEW.adj_date, 'DD/MM/YYYY'),
            NEW.source_no, to_char(NEW.source_date, 'DD/MM/YYYY');
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER cost_adjustments_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON inv.cost_adjustments
    FOR EACH ROW EXECUTE FUNCTION inv.cost_adjustments_guard();
CREATE TRIGGER zz_row_version_trg BEFORE UPDATE ON inv.cost_adjustments
    FOR EACH ROW EXECUTE FUNCTION core.bump_row_version();

-- السطور: بتتضاف مع القيد بس ومابتتعدّلش (إلا الحركة بتفضى لما المستند الأصلي يتلغى ترحيله).
CREATE FUNCTION inv.cost_adjustment_lines_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    a  record;
    m  record;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF EXISTS (SELECT 1 FROM inv.cost_adjustments WHERE id = OLD.adjustment_id) THEN
            RAISE EXCEPTION 'سطور قيد فروق التكلفة مابتتمسحش.';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.movement_id IS NOT NULL OR (NEW.adjustment_id, NEW.item_id, NEW.stock_kind, NEW.qty, NEW.booked_value,
                                           NEW.value, NEW.diff)
           IS DISTINCT FROM (OLD.adjustment_id, OLD.item_id, OLD.stock_kind, OLD.qty, OLD.booked_value, OLD.value,
                             OLD.diff) THEN
            RAISE EXCEPTION 'سطور قيد فروق التكلفة مابتتعدّلش.';
        END IF;
        RETURN NEW;
    END IF;
    SELECT id, status, source_type, source_id, adj_no INTO a FROM inv.cost_adjustments WHERE id = NEW.adjustment_id;
    IF a.status IS DISTINCT FROM 'posted' THEN
        RAISE EXCEPTION 'قيد فروق التكلفة % مش مرحّل — مايتضافلوش سطور.', a.adj_no;
    END IF;
    SELECT source_type, source_id, item_id, stock_kind, is_virtual INTO m FROM inv.stock_movements WHERE id = NEW.movement_id;
    IF m.source_type IS NULL OR (m.source_type, m.source_id) IS DISTINCT FROM (a.source_type, a.source_id)
       OR m.item_id <> NEW.item_id OR m.stock_kind <> NEW.stock_kind OR m.is_virtual THEN
        RAISE EXCEPTION 'سطر قيد الفروق % لازم يبقى حركة حقيقية من نفس المستند.', a.adj_no;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER cost_adjustment_lines_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON inv.cost_adjustment_lines
    FOR EACH ROW EXECUTE FUNCTION inv.cost_adjustment_lines_guard();

-- المرحّل: سطوره مجموعها = −المبلغ وقيد مرحّل بالمبلغ · الملغي مالوش قيد (آخر الـ transaction).
CREATE FUNCTION inv.cost_adjustments_post_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v   record;
    e   record;
    n   integer;
    s   numeric;
BEGIN
    SELECT id, adj_no, status, amount INTO v FROM inv.cost_adjustments WHERE id = NEW.id;
    IF v.id IS NULL THEN
        RETURN NULL;
    END IF;
    SELECT status, total_debit INTO e FROM acc.journal_entries WHERE source_type = 'cost_adjustment' AND source_id = v.id;
    IF v.status = 'posted' THEN
        SELECT count(*), coalesce(sum(diff), 0) INTO n, s FROM inv.cost_adjustment_lines WHERE adjustment_id = v.id;
        IF n = 0 OR s <> -v.amount THEN
            RAISE EXCEPTION 'قيد فروق التكلفة %: مجموع فروق الحركات (%) مش زي مبلغه (%).', v.adj_no, -s, v.amount;
        END IF;
        IF e.status IS DISTINCT FROM 'posted' OR e.total_debit < abs(v.amount) THEN
            RAISE EXCEPTION 'قيد فروق التكلفة % مرحّل من غير قيد اليومية بتاعه.', v.adj_no;
        END IF;
    ELSIF e.status IS NOT NULL THEN
        RAISE EXCEPTION 'قيد فروق التكلفة % ملغي وقيد اليومية بتاعه لسه موجود.', v.adj_no;
    END IF;
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER cost_adjustments_post_trg AFTER INSERT OR UPDATE ON inv.cost_adjustments
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION inv.cost_adjustments_post_check();

-- ---------------------------------------------------------------------------
-- 4) المستني القيد (للشاشة وقفل السنة): لكل حركة حقيقية الصح − اللي اتقيّد في قيدها − قيود فروقها المرحّلة
-- ---------------------------------------------------------------------------
CREATE VIEW inv.cost_pending_movements AS
WITH adj AS (
    SELECT l.movement_id, sum(l.diff) AS adjusted
      FROM inv.cost_adjustment_lines l
      JOIN inv.cost_adjustments a ON a.id = l.adjustment_id AND a.status = 'posted'
     WHERE l.movement_id IS NOT NULL
     GROUP BY l.movement_id
)
SELECT m.id AS movement_id, m.source_type, m.source_id, m.source_no, m.line_no, m.movement_date, m.item_id,
       m.warehouse_id, m.stock_kind, m.qty, m.booked_value, coalesce(adj.adjusted, 0) AS adjusted,
       m.booked_value + coalesce(adj.adjusted, 0) AS posted_value, m.value,
       m.value - m.booked_value - coalesce(adj.adjusted, 0) AS pending, m.created_at
  FROM inv.stock_movements m
  LEFT JOIN adj ON adj.movement_id = m.id
 WHERE NOT m.is_virtual
   AND (m.value <> m.booked_value OR adj.movement_id IS NOT NULL)
   AND m.value - m.booked_value - coalesce(adj.adjusted, 0) <> 0;
COMMENT ON VIEW inv.cost_pending_movements IS
    'الحركات اللي تكلفتها اتغيّرت ومستنية قيد فروق التكلفة (pending من ناحية المخزون: السالب = التكلفة زادت)';

-- ---------------------------------------------------------------------------
-- 5) السنة المالية: ماتتقفلش وفيها فروق تكلفة مستنية القيد
-- ---------------------------------------------------------------------------
CREATE FUNCTION inv.fiscal_years_cost_diff_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    n  integer;
    s  numeric;
BEGIN
    IF OLD.status = 'open' AND NEW.status = 'closed' THEN
        SELECT count(*), coalesce(-sum(pending), 0) INTO n, s FROM (
            SELECT source_type, source_id, sum(pending) AS pending FROM inv.cost_pending_movements
             WHERE movement_date BETWEEN OLD.start_date AND OLD.end_date
             GROUP BY source_type, source_id HAVING sum(pending) <> 0) x;
        IF n > 0 THEN
            RAISE EXCEPTION 'السنة المالية % فيها % مستند تكلفته اتغيّرت ومستني «فروق التكلفة» (الصافي %) — قيّدهم من شاشة «فروق التكلفة» قبل القفل.',
                OLD.year_code, n, s;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER fiscal_years_cost_diff_trg BEFORE UPDATE ON core.fiscal_years
    FOR EACH ROW EXECUTE FUNCTION inv.fiscal_years_cost_diff_guard();
