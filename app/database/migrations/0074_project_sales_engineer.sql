-- 0074: «مهندس المبيعات» على أمر التوريد (طلب المستخدم 2026-12-23).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * نص حر بيتكتب بالإيد (مش من قايمة الموظفين) · اختياري · لحد 255 حرف · الأوامر القديمة بتفضل فاضية.

ALTER TABLE acc.projects ADD COLUMN sales_engineer varchar(255);
ALTER TABLE acc.projects ADD CONSTRAINT projects_sales_engineer_chk
    CHECK (sales_engineer IS NULL OR btrim(sales_engineer) <> '');
COMMENT ON COLUMN acc.projects.sales_engineer IS 'مهندس المبيعات — نص حر اختياري';
