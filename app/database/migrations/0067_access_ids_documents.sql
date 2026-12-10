-- 0067: رقم المستند في الأكسس على فواتير الشراء والبيع ومرتجعاتهم (المرحلة 11 «نقل بيانات الأكسس» — 2026-12-10).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * `access_id` = رقم الرأس في الأكسس:
--       purch.purchase_invoices ← purchaseHead.id     purch.purchase_returns ← PurchaseHead2.id
--       sales.sales_invoices    ← sallesHead.id       sales.sales_returns    ← sallesHead1.id
--   * مستند الأكسس الواحد ممكن يبقى فيه أصناف «فاتورة» وأصناف «بيان» (نوع المخزون على السطر في الأكسس، وفي
--     البرنامج على الرأس) ← بيتنقل **مستند لكل نوع**، فالـ unique على (access_id، stock_kind).
--   * النقل لو اتشغّل تاني بيعدّي اللي اتنقل · المستندات الجديدة من البرنامج `access_id` فاضي.

ALTER TABLE purch.purchase_invoices ADD COLUMN access_id integer;
ALTER TABLE purch.purchase_invoices ADD CONSTRAINT purchase_invoices_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX purchase_invoices_access_id_unique ON purch.purchase_invoices (access_id, stock_kind)
    WHERE access_id IS NOT NULL;
COMMENT ON COLUMN purch.purchase_invoices.access_id IS 'رقم فاتورة الشراء في الأكسس (purchaseHead.id)';

ALTER TABLE purch.purchase_returns ADD COLUMN access_id integer;
ALTER TABLE purch.purchase_returns ADD CONSTRAINT purchase_returns_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX purchase_returns_access_id_unique ON purch.purchase_returns (access_id, stock_kind)
    WHERE access_id IS NOT NULL;
COMMENT ON COLUMN purch.purchase_returns.access_id IS 'رقم مرتجع المشتريات في الأكسس (PurchaseHead2.id)';

ALTER TABLE sales.sales_invoices ADD COLUMN access_id integer;
ALTER TABLE sales.sales_invoices ADD CONSTRAINT sales_invoices_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX sales_invoices_access_id_unique ON sales.sales_invoices (access_id, stock_kind)
    WHERE access_id IS NOT NULL;
COMMENT ON COLUMN sales.sales_invoices.access_id IS 'رقم إذن الصرف في الأكسس (sallesHead.id)';

ALTER TABLE sales.sales_returns ADD COLUMN access_id integer;
ALTER TABLE sales.sales_returns ADD CONSTRAINT sales_returns_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX sales_returns_access_id_unique ON sales.sales_returns (access_id, stock_kind)
    WHERE access_id IS NOT NULL;
COMMENT ON COLUMN sales.sales_returns.access_id IS 'رقم مرتجع إذن الصرف في الأكسس (sallesHead1.id)';
