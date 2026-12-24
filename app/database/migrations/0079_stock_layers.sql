-- 0079: «أرصدة أسعار التكلفة» (البيع بسعر التكلفة المختار زي الأكسس — المرحلة 1 من 11، طلب المستخدم 2026-12-24).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * الطبقة = (الصنف + فاتورة/بيان + سعر التكلفة) ورصيدها في كل مخزن. سعر التكلفة بالجنيه للوحدة الأساسية.
--   * السكريبت ده إضافة بس: مابيغيّرش أي حركة ولا رصيد موجود. الحركات القديمة (بالمتوسط) من غير طبقة لحد النقل الجديد.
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
