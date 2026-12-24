-- 0082: «سعر التكلفة» على سطر التحويل بين المخازن (البيع بسعر التكلفة المختار زي الأكسس — المرحلة 5ج من 11،
--       طلب المستخدم 2026-12-24).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * layer_cost = سعر التكلفة اللي البضاعة بتطلع منه، وبتوصل المخزن أو النوع التاني بنفس السعر. من وهمي لحقيقي = تكلفة
--     الرجوع اللي المستخدم اختارها. فاضي في المسودة لحد ما يتختار، وبين مخزنين وهميين، وفي التحويلات القديمة بالمتوسط.
--   * الصنف ممكن يتكرر في التحويل بأسعار مختلفة (سطر لكل سعر).
--   * التحويل وقت ترحيله: حركتين كل سطر على نفس السعر اللي على السطر.

ALTER TABLE inv.stock_transfer_lines
    ADD COLUMN layer_cost numeric(18,6),
    DROP CONSTRAINT stock_transfer_lines_item_unique,
    ADD CONSTRAINT stock_transfer_lines_item_unique UNIQUE NULLS NOT DISTINCT (transfer_id, item_id, layer_cost),
    ADD CONSTRAINT stock_transfer_lines_cost_chk CHECK (layer_cost >= 0);
COMMENT ON COLUMN inv.stock_transfer_lines.layer_cost IS
    'سعر التكلفة المختار بالجنيه للوحدة الأساسية (NULL: لسه مااتختارش · بين وهميين · مترحّل بالمتوسط قبل 0082)';

-- السطر رقم n (بترتيب line_no) حركته الخارجة 2n − 1 والداخلة 2n (زي الترحيل). بيتنفّذ بعد stock_transfers_post_trg.
CREATE FUNCTION inv.stock_transfers_cost_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    bad record;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM inv.stock_transfers WHERE id = NEW.id AND status = 'posted') THEN
        RETURN NULL;                                     -- اترحّل واتلغى (أو اتمسح) في نفس العملية
    END IF;
    SELECT l.line_no INTO bad
      FROM (SELECT x.line_no, x.item_id, x.layer_cost, row_number() OVER (ORDER BY x.line_no) AS n
              FROM inv.stock_transfer_lines x WHERE x.transfer_id = NEW.id) l
      LEFT JOIN inv.stock_movements o ON o.source_type = 'transfer' AND o.source_id = NEW.id AND o.line_no = 2 * l.n - 1
      LEFT JOIN inv.stock_movements i ON i.source_type = 'transfer' AND i.source_id = NEW.id AND i.line_no = 2 * l.n
     WHERE o.item_id IS DISTINCT FROM l.item_id OR i.item_id IS DISTINCT FROM l.item_id
        OR (NOT o.is_virtual AND o.layer_cost IS DISTINCT FROM l.layer_cost)
        OR (NOT i.is_virtual AND i.layer_cost IS DISTINCT FROM l.layer_cost)
     ORDER BY l.line_no LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'التحويل % سطر %: حركة المخزون مش بسعر التكلفة اللي على السطر.', NEW.transfer_no, bad.line_no;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER stock_transfers_stock_cost_trg AFTER UPDATE ON inv.stock_transfers
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    WHEN (NEW.status = 'posted' AND OLD.status <> 'posted') EXECUTE FUNCTION inv.stock_transfers_cost_check();
