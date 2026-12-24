-- 0080: «نوع البضاعة وسعر التكلفة» على سطر فاتورة البيع (البيع بسعر التكلفة المختار زي الأكسس — المرحلة 3 من 11،
--       طلب المستخدم 2026-12-24).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * stock_kind = رصيد «فاتورة» ولا «بيان» اللي الصنف بيطلع منه، **لكل سطر لوحده** (قرار ق1). ض.ق.م تفضل على نوع
--     الفاتورة نفسها. السطور القديمة = نوع فاتورتها.
--   * layer_cost = سعر التكلفة المختار بالجنيه للوحدة الأساسية. فاضي في المسودة لحد ما يتختار، وفي الخدمي،
--     وفي الفواتير القديمة اللي اترحّلت بالمتوسط.
--   * الفاتورة وقت ترحيلها: كل سطر مخزني حركته بنفس النوع والسعر. القديمة مابتتفحصش غير لو اترحّلت تاني.

-- الافتراضي «فاتورة» وبعده البيان بس: من غير كتابة السطور كلها من جديد.
ALTER TABLE sales.sales_invoice_lines
    ADD COLUMN stock_kind varchar(10) NOT NULL DEFAULT 'invoice',
    ADD COLUMN layer_cost numeric(18,6);
ALTER TABLE sales.sales_invoice_lines DISABLE TRIGGER USER;       -- السطور المرحّلة مقفولة، والنوع ده وصف للي حصل فعلاً
UPDATE sales.sales_invoice_lines l SET stock_kind = v.stock_kind
  FROM sales.sales_invoices v WHERE v.id = l.invoice_id AND v.stock_kind <> 'invoice';
ALTER TABLE sales.sales_invoice_lines ENABLE TRIGGER USER;
ALTER TABLE sales.sales_invoice_lines
    ALTER COLUMN stock_kind DROP DEFAULT,
    ADD CONSTRAINT sales_invoice_lines_kind_chk CHECK (stock_kind IN ('invoice', 'statement')),
    ADD CONSTRAINT sales_invoice_lines_cost_chk CHECK (layer_cost >= 0);
COMMENT ON COLUMN sales.sales_invoice_lines.stock_kind IS
    'نوع البضاعة: السطر بيطلع من رصيد «فاتورة» ولا «بيان» (ض.ق.م على نوع الفاتورة مش السطر)';
COMMENT ON COLUMN sales.sales_invoice_lines.layer_cost IS
    'سعر التكلفة المختار بالجنيه للوحدة الأساسية (NULL: لسه مااتختارش · خدمي · مترحّلة بالمتوسط قبل 0080)';

CREATE FUNCTION sales.sales_invoice_lines_cost_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM inv.items WHERE id = NEW.item_id AND is_service) THEN
        RAISE EXCEPTION 'الصنف خدمي — مالوش سعر تكلفة.';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER sales_invoice_lines_guard_cost_trg BEFORE INSERT OR UPDATE ON sales.sales_invoice_lines
    FOR EACH ROW WHEN (NEW.layer_cost IS NOT NULL) EXECUTE FUNCTION sales.sales_invoice_lines_cost_guard();

-- رقم الحركة = ترتيب السطر بين السطور المخزنية (زي الترحيل). بيتنفّذ بعد sales_invoices_post_trg (بترتيب الاسم).
CREATE FUNCTION sales.sales_invoices_cost_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    bad record;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sales.sales_invoices WHERE id = NEW.id AND status = 'posted') THEN
        RETURN NULL;                                     -- اترحّلت واتلغت (أو اتمسحت) في نفس العملية
    END IF;
    SELECT l.line_no, l.item_id INTO bad
      FROM (SELECT x.line_no, x.item_id, x.stock_kind, x.layer_cost, row_number() OVER (ORDER BY x.line_no) AS n
              FROM sales.sales_invoice_lines x JOIN inv.items i ON i.id = x.item_id
             WHERE x.invoice_id = NEW.id AND NOT i.is_service) l
      LEFT JOIN inv.stock_movements m ON m.source_type = 'sales_invoice' AND m.source_id = NEW.id AND m.line_no = l.n
     WHERE (m.item_id, m.stock_kind, m.layer_cost) IS DISTINCT FROM (l.item_id, l.stock_kind, l.layer_cost)
     ORDER BY l.line_no LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'فاتورة البيع % سطر %: حركة المخزون مش بنوع البضاعة وسعر التكلفة اللي على السطر.',
            NEW.invoice_no, bad.line_no;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER sales_invoices_stock_cost_trg AFTER UPDATE ON sales.sales_invoices
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    WHEN (NEW.status = 'posted' AND OLD.status <> 'posted') EXECUTE FUNCTION sales.sales_invoices_cost_check();
