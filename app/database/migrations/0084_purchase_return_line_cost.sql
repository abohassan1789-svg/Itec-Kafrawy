-- 0084: «سعر التكلفة» على سطر مرتجع المشتريات (البيع بسعر التكلفة المختار زي الأكسس — المرحلة 5ب من 11،
--       طلب المستخدم 2026-12-24).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * unit_cost (من 0049) كان = سعر المرتجع نفسه. من هنا = سعر التكلفة اللي البضاعة بتطلع منه: المربوط زي سطر فاتورة
--     الشراء بالظبط، والحر المستخدم بيختاره من الأسعار اللي عليها رصيد (فاضي في المسودة لحد ما يتختار)، والخدمي فاضي.
--   * الفرق بين سعر المرتجع والتكلفة على «فروق تكلفة المخزون» (cost_var) زي ما هو.
--   * المرتجع وقت ترحيله: حركة كل سطر مخزني من نفس السعر اللي على السطر.

ALTER TABLE purch.purchase_return_lines
    ALTER COLUMN unit_cost DROP NOT NULL,
    ALTER COLUMN unit_cost DROP DEFAULT;
ALTER TABLE purch.purchase_return_lines DISABLE TRIGGER USER;
UPDATE purch.purchase_return_lines l
   SET unit_cost = (SELECT pl.unit_cost FROM purch.purchase_invoice_lines pl
                      JOIN inv.items i ON i.id = pl.item_id AND NOT i.is_service WHERE pl.id = l.source_line_id)
  FROM purch.purchase_returns v WHERE v.id = l.return_id AND v.status = 'draft';
ALTER TABLE purch.purchase_return_lines ENABLE TRIGGER USER;
COMMENT ON COLUMN purch.purchase_return_lines.unit_cost IS
    'سعر التكلفة اللي البضاعة بتطلع منه بالجنيه للوحدة الأساسية (NULL: لسه مااتختارش · خدمي) — غير سعر المرتجع';

-- بيتنفّذ بعد purchase_return_lines_guard_trg (بترتيب الاسم).
CREATE FUNCTION purch.purchase_return_lines_source_cost() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM inv.items WHERE id = NEW.item_id AND is_service) THEN
        IF NEW.unit_cost IS NOT NULL THEN
            RAISE EXCEPTION 'الصنف خدمي — مالوش سعر تكلفة.';
        END IF;
    ELSIF NEW.source_line_id IS NOT NULL AND NEW.unit_cost IS DISTINCT FROM
          (SELECT unit_cost FROM purch.purchase_invoice_lines WHERE id = NEW.source_line_id) THEN
        RAISE EXCEPTION 'سعر التكلفة لازم زي سطر فاتورة الشراء اللي المرتجع منه.';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER purchase_return_lines_source_cost_trg
    BEFORE INSERT OR UPDATE OF item_id, source_line_id, unit_cost ON purch.purchase_return_lines
    FOR EACH ROW EXECUTE FUNCTION purch.purchase_return_lines_source_cost();

-- رقم الحركة = ترتيب السطر بين السطور المخزنية (زي الترحيل). بيتنفّذ بعد purchase_returns_post_trg (بترتيب الاسم).
CREATE FUNCTION purch.purchase_returns_cost_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    bad record;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM purch.purchase_returns WHERE id = NEW.id AND status = 'posted') THEN
        RETURN NULL;                                     -- اترحّل واتلغى (أو اتمسح) في نفس العملية
    END IF;
    SELECT l.line_no INTO bad
      FROM (SELECT x.line_no, x.item_id, x.unit_cost, row_number() OVER (ORDER BY x.line_no) AS n
              FROM purch.purchase_return_lines x JOIN inv.items i ON i.id = x.item_id
             WHERE x.return_id = NEW.id AND NOT i.is_service) l
      LEFT JOIN inv.stock_movements m ON m.source_type = 'purchase_return' AND m.source_id = NEW.id AND m.line_no = l.n
     WHERE (m.item_id, m.stock_kind, m.layer_cost) IS DISTINCT FROM (l.item_id, NEW.stock_kind, l.unit_cost)
     ORDER BY l.line_no LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'مرتجع المشتريات % سطر %: حركة المخزون مش بسعر التكلفة اللي على السطر.', NEW.return_no, bad.line_no;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER purchase_returns_stock_cost_trg AFTER UPDATE ON purch.purchase_returns
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    WHEN (NEW.status = 'posted' AND OLD.status <> 'posted') EXECUTE FUNCTION purch.purchase_returns_cost_check();
