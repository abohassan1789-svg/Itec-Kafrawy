-- 0080: «أرصدة أسعار التكلفة» (البيع بسعر التكلفة المختار زي الأكسس — المرحلتين 1 و2 من 11، طلب المستخدم 2026-12-24).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * الطبقة = (الصنف + فاتورة/بيان + سعر التكلفة) ورصيدها في كل مخزن. سعر التكلفة بالجنيه للوحدة الأساسية.
--   * السكريبت مابيغيّرش أي حركة ولا رصيد موجود. الحركات القديمة (بالمتوسط) من غير طبقة لحد النقل الجديد.
--   * من هنا أي حركة حقيقية لازم ليها سعر تكلفة، ومفيش خارج بالمتوسط (average) ولا داخل بآخر متوسط (current).
--     الشروط `NOT VALID` عشان الحركات القديمة تفضل مقروءة لحد ما تتمسح، وبعد النقل: VALIDATE CONSTRAINT.
--   * `layer_cost` بتحطه القاعدة نفسها من تكلفة المستند (أو من الخارج اللي قصاده في التحويل) ← عمره ما يختلف عنها.

-- ---------------------------------------------------------------------------
-- 1) طبقة كل حركة
-- ---------------------------------------------------------------------------
ALTER TABLE inv.stock_movements ADD COLUMN layer_cost numeric(18,6);
COMMENT ON COLUMN inv.stock_movements.layer_cost IS
    'سعر التكلفة اللي الحركة دخلت أو خرجت عليه (NULL للوهمي ولحركات المتوسط القديمة) — القاعدة بتحطه من given_cost أو من pair_id';

CREATE FUNCTION inv.stock_movements_layer() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.layer_cost IS DISTINCT FROM OLD.layer_cost THEN
            RAISE EXCEPTION 'سعر التكلفة بتاع حركة المخزون مابيتعدّلش — المستند بيمسح حركاته ويسجّلها تاني.';
        END IF;
        RETURN NEW;
    END IF;
    NEW.layer_cost := CASE
        WHEN NEW.is_virtual THEN NULL
        WHEN NEW.given_cost IS NOT NULL THEN NEW.given_cost
        ELSE (SELECT p.layer_cost FROM inv.stock_movements p WHERE p.id = NEW.pair_id) END;
    RETURN NEW;
END $$;
CREATE TRIGGER stock_movements_layer_trg
    BEFORE INSERT OR UPDATE OF layer_cost ON inv.stock_movements
    FOR EACH ROW EXECUTE FUNCTION inv.stock_movements_layer();

-- ---------------------------------------------------------------------------
-- 2) رصيد كل طبقة في كل مخزن دلوقتي (المحرك بيحدّثه جوه قفل الصنف زي stock_balances)
-- ---------------------------------------------------------------------------
CREATE TABLE inv.stock_layers (
    item_id       integer        NOT NULL REFERENCES inv.items (id) ON DELETE RESTRICT,
    warehouse_id  integer        NOT NULL REFERENCES inv.warehouses (id) ON DELETE RESTRICT,
    stock_kind    varchar(10)    NOT NULL,
    cost          numeric(18,6)  NOT NULL,
    qty           numeric(18,6)  NOT NULL,                     -- ممكن بالسالب (بصلاحية «من غير رصيد») · الصفر مابيتسجّلش
    updated_at    timestamptz    NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, warehouse_id, stock_kind, cost),
    CONSTRAINT stock_layers_kind_chk CHECK (stock_kind IN ('invoice', 'statement')),
    CONSTRAINT stock_layers_cost_chk CHECK (cost >= 0),
    CONSTRAINT stock_layers_qty_chk CHECK (qty <> 0)
);
CREATE INDEX stock_layers_warehouse_idx ON inv.stock_layers (warehouse_id);
COMMENT ON TABLE inv.stock_layers IS
    'رصيد كل سعر تكلفة لكل (صنف + مخزن + فاتورة/بيان) دلوقتي — من دفتر المخزون، من غير المخازن الوهمية';

-- ---------------------------------------------------------------------------
-- 3) طرق التكلفة: average و current اتشالوا · وهمي ← حقيقي = داخل بتكلفة المستخدم اختارها (given)
-- ---------------------------------------------------------------------------
ALTER TABLE inv.stock_movements DROP CONSTRAINT stock_movements_mode_chk;
ALTER TABLE inv.stock_movements DROP CONSTRAINT stock_movements_mode_rules;
ALTER TABLE inv.stock_movements
    ADD CONSTRAINT stock_movements_mode_chk CHECK (cost_mode IN ('given', 'given_out', 'transfer', 'none')) NOT VALID,
    ADD CONSTRAINT stock_movements_mode_rules CHECK (
        (cost_mode = 'none') = is_virtual
        AND (cost_mode IN ('given', 'given_out')) = (given_cost IS NOT NULL)
        AND (given_cost IS NULL OR given_cost >= 0)
        AND (cost_mode NOT IN ('given', 'transfer') OR qty > 0)
        AND (cost_mode <> 'given_out' OR qty < 0)
        AND (cost_mode <> 'transfer' OR pair_id IS NOT NULL)
        AND (pair_id IS NULL OR qty > 0)) NOT VALID,
    ADD CONSTRAINT stock_movements_layer_chk CHECK (is_virtual = (layer_cost IS NULL)) NOT VALID;
COMMENT ON COLUMN inv.stock_movements.cost_mode IS
    'given = داخل بتكلفة من المستند · given_out = خارج بسعر التكلفة المختار · transfer = داخل بقيمة الخارج اللي قصاده · '
    'none = مخزن وهمي (كمية بس)';

-- نفس حماية 0044 بالظبط، والفرق الوحيد: الداخل من مخزن وهمي given بدل current.
CREATE OR REPLACE FUNCTION inv.stock_movements_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y   core.fiscal_years%ROWTYPE;
    d   date;
    it  inv.items%ROWTYPE;
    wh  inv.warehouses%ROWTYPE;
    pr  inv.stock_movements%ROWTYPE;
    want text;
BEGIN
    d := CASE WHEN TG_OP = 'DELETE' THEN OLD.movement_date ELSE NEW.movement_date END;
    IF TG_OP = 'UPDATE' THEN
        IF (NEW.source_type, NEW.source_id, NEW.source_no, NEW.line_no, NEW.movement_date, NEW.item_id,
            NEW.warehouse_id, NEW.stock_kind, NEW.qty, NEW.cost_mode, NEW.given_cost, NEW.pair_id, NEW.is_virtual,
            NEW.created_at, NEW.created_by)
           IS DISTINCT FROM
           (OLD.source_type, OLD.source_id, OLD.source_no, OLD.line_no, OLD.movement_date, OLD.item_id,
            OLD.warehouse_id, OLD.stock_kind, OLD.qty, OLD.cost_mode, OLD.given_cost, OLD.pair_id, OLD.is_virtual,
            OLD.created_at, OLD.created_by) THEN
            RAISE EXCEPTION 'حركة المخزون مابتتعدّلش — المستند بيمسح حركاته ويسجّلها تاني.';
        END IF;
        IF (NEW.unit_cost, NEW.value, NEW.booked_value)
           IS NOT DISTINCT FROM (OLD.unit_cost, OLD.value, OLD.booked_value) THEN
            RETURN NEW;                  -- الرصيد بعد الحركة بس اتغيّر (من غير تكلفة) — مسموح
        END IF;
    END IF;

    SELECT * INTO y FROM core.fiscal_years WHERE d BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(d, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        IF TG_OP = 'UPDATE' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — الحركة دي هتغيّر تكلفة حركات مخزون فيها (يوم %).',
                y.year_code, to_char(d, 'DD/MM/YYYY');
        END IF;
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش تتسجل أو تتلغى فيها حركة مخزون.', y.year_code;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    IF TG_OP = 'INSERT' THEN
        SELECT * INTO it FROM inv.items WHERE id = NEW.item_id;
        IF it.is_service THEN
            RAISE EXCEPTION 'الصنف % «%» خدمي — مالوش حركة مخزون.', 'ITM-' || lpad(it.seq::text, 4, '0'), it.name;
        END IF;
        SELECT * INTO wh FROM inv.warehouses WHERE id = NEW.warehouse_id;
        IF NEW.is_virtual <> wh.is_virtual THEN
            RAISE EXCEPTION 'المخزن «%» % — الحركة لازم تتسجل كده.', wh.name_ar,
                CASE WHEN wh.is_virtual THEN 'وهمي' ELSE 'مش وهمي' END;
        END IF;
        IF NEW.pair_id IS NOT NULL THEN
            SELECT * INTO pr FROM inv.stock_movements WHERE id = NEW.pair_id;
            IF pr.item_id <> NEW.item_id OR pr.qty <> -NEW.qty OR pr.source_type <> NEW.source_type
               OR pr.source_id <> NEW.source_id OR pr.movement_date <> NEW.movement_date THEN
                RAISE EXCEPTION 'الداخل في التحويل لازم يبقى نفس الصنف والكمية والتاريخ والمستند بتاع الخارج.';
            END IF;
            IF (pr.warehouse_id, pr.stock_kind) = (NEW.warehouse_id, NEW.stock_kind) THEN
                RAISE EXCEPTION 'التحويل لنفس المخزن ونفس النوع (فاتورة / بيان) مالوش معنى.';
            END IF;
            -- وهمي ← حقيقي: الداخل بتكلفة مختارة (given) · حقيقي ← وهمي: الداخل كمية بس (none) · حقيقي ← حقيقي: transfer.
            want := CASE WHEN NEW.is_virtual THEN 'none' WHEN pr.is_virtual THEN 'given' ELSE 'transfer' END;
            IF NEW.cost_mode <> want THEN
                RAISE EXCEPTION 'طريقة تكلفة الداخل في التحويل مش مظبوطة.';
            END IF;
        END IF;
        NEW.created_at := now();
    END IF;
    RETURN NEW;
END $$;
