-- 0082: «نوع البضاعة وسعر التكلفة» على سطر مرتجع المبيعات (البيع بسعر التكلفة المختار زي الأكسس — المرحلة 5أ من 11،
--       طلب المستخدم 2026-12-24).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * stock_kind = رصيد «فاتورة» ولا «بيان» اللي البضاعة بترجعله. المربوط: نفس نوع سطر البيع (مش نوع الفاتورة)، والحر:
--     الافتراضي نوع المرتجع. ض.ق.م وشرط «نفس النوع» (0053) لسه على نوع المستند نفسه.
--   * unit_cost (من 0053) = سعر التكلفة اللي البضاعة بترجع عليه. المربوط: layer_cost بتاع سطر البيع بالظبط. الحر: المستخدم
--     بيختاره، وفاضي في المسودة لحد ما يتختار. الخدمي: فاضي.
--   * المرتجع وقت ترحيله: حركة كل سطر مخزني بنفس النوع والسعر اللي على السطر.

-- الافتراضي «فاتورة» وبعده الباقي بس: من غير كتابة السطور كلها من جديد.
ALTER TABLE sales.sales_return_lines
    ADD COLUMN stock_kind varchar(10) NOT NULL DEFAULT 'invoice',
    ALTER COLUMN unit_cost DROP NOT NULL,
    ALTER COLUMN unit_cost DROP DEFAULT;
ALTER TABLE sales.sales_return_lines DISABLE TRIGGER USER;        -- السطور المرحّلة مقفولة، والنوع ده وصف للي حصل فعلاً
UPDATE sales.sales_return_lines l SET stock_kind = v.stock_kind
  FROM sales.sales_returns v WHERE v.id = l.return_id AND v.stock_kind <> 'invoice';
-- المسودات: تكلفتها كانت متوسط متوقّع ← من سطر البيع، والحر المستخدم بيختاره.
UPDATE sales.sales_return_lines l
   SET unit_cost = (SELECT sl.layer_cost FROM sales.sales_invoice_lines sl WHERE sl.id = l.source_line_id),
       stock_kind = coalesce((SELECT sl.stock_kind FROM sales.sales_invoice_lines sl WHERE sl.id = l.source_line_id),
                             l.stock_kind)
  FROM sales.sales_returns v WHERE v.id = l.return_id AND v.status = 'draft';
ALTER TABLE sales.sales_return_lines ENABLE TRIGGER USER;
ALTER TABLE sales.sales_return_lines
    ALTER COLUMN stock_kind DROP DEFAULT,
    ADD CONSTRAINT sales_return_lines_kind_chk CHECK (stock_kind IN ('invoice', 'statement'));
COMMENT ON COLUMN sales.sales_return_lines.stock_kind IS
    'نوع البضاعة: السطر بيرجع لرصيد «فاتورة» ولا «بيان» (المربوط زي سطر البيع · ض.ق.م على نوع المرتجع)';
COMMENT ON COLUMN sales.sales_return_lines.unit_cost IS
    'سعر التكلفة اللي البضاعة بترجع عليه بالجنيه للوحدة الأساسية (NULL: لسه مااتختارش · خدمي)';

-- بيتنفّذ بعد sales_return_lines_guard_trg (بترتيب الاسم).
CREATE FUNCTION sales.sales_return_lines_source_cost() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    s record;
BEGIN
    IF NEW.unit_cost IS NOT NULL AND EXISTS (SELECT 1 FROM inv.items WHERE id = NEW.item_id AND is_service) THEN
        RAISE EXCEPTION 'الصنف خدمي — مالوش سعر تكلفة.';
    END IF;
    IF NEW.source_line_id IS NOT NULL THEN
        SELECT stock_kind, layer_cost INTO s FROM sales.sales_invoice_lines WHERE id = NEW.source_line_id;
        IF (NEW.stock_kind, NEW.unit_cost) IS DISTINCT FROM (s.stock_kind, s.layer_cost) THEN
            RAISE EXCEPTION 'نوع البضاعة وسعر التكلفة لازم زي سطر فاتورة البيع اللي المرتجع منه.';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER sales_return_lines_source_cost_trg
    BEFORE INSERT OR UPDATE OF item_id, source_line_id, stock_kind, unit_cost ON sales.sales_return_lines
    FOR EACH ROW EXECUTE FUNCTION sales.sales_return_lines_source_cost();

-- رقم الحركة = ترتيب السطر بين السطور المخزنية (زي الترحيل). بيتنفّذ بعد sales_returns_post_trg (بترتيب الاسم).
CREATE FUNCTION sales.sales_returns_cost_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    bad record;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sales.sales_returns WHERE id = NEW.id AND status = 'posted') THEN
        RETURN NULL;                                     -- اترحّل واتلغى (أو اتمسح) في نفس العملية
    END IF;
    SELECT l.line_no INTO bad
      FROM (SELECT x.line_no, x.item_id, x.stock_kind, x.unit_cost, row_number() OVER (ORDER BY x.line_no) AS n
              FROM sales.sales_return_lines x JOIN inv.items i ON i.id = x.item_id
             WHERE x.return_id = NEW.id AND NOT i.is_service) l
      LEFT JOIN inv.stock_movements m ON m.source_type = 'sales_return' AND m.source_id = NEW.id AND m.line_no = l.n
     WHERE (m.item_id, m.stock_kind, m.layer_cost) IS DISTINCT FROM (l.item_id, l.stock_kind, l.unit_cost)
     ORDER BY l.line_no LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'مرتجع المبيعات % سطر %: حركة المخزون مش بنوع البضاعة وسعر التكلفة اللي على السطر.',
            NEW.return_no, bad.line_no;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER sales_returns_stock_cost_trg AFTER UPDATE ON sales.sales_returns
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    WHEN (NEW.status = 'posted' AND OLD.status <> 'posted') EXECUTE FUNCTION sales.sales_returns_cost_check();
