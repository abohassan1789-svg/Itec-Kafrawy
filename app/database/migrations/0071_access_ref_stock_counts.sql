-- 0071: مرجع الأكسس على الجرد والتسويات والتحويل للمخزن الوهمي (المرحلة 11 «نقل بيانات الأكسس» — 2026-12-10).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * `access_ref` = Gard2 (تسويات الأكسس اللي مالهاش تاريخ ← 2026-03-24 برد المستخدم) · 3hoda:<التاريخ>
--     (فروق الجرد بالتاريخ) — النقل لو اتشغّل تاني بيعدّي اللي اتنقل. (جدول GARD نسخة قديمة من Gard2 والأكسس
--     ماكانش بيحسبه في الرصيد ← مابيتنقلش.)
--   * `inv.stock_transfers.access_ref` = purchaseHead:<id>:<النوع> — بضاعة فواتير الشراء «الوهمي» في الأكسس اتنقلت
--     على المخزن الرئيسي (البرنامج مابيشتريش على الوهمي) ← تحويل بتاريخ الفاتورة للمخزن الوهمي (رد المستخدم).

ALTER TABLE inv.stock_counts ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX stock_counts_access_ref_unique ON inv.stock_counts (access_ref) WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN inv.stock_counts.access_ref IS 'مرجع الأكسس (Gard2 / 3hoda:YYYY-MM-DD) — للنقل';

ALTER TABLE inv.stock_transfers ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX stock_transfers_access_ref_unique ON inv.stock_transfers (access_ref) WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN inv.stock_transfers.access_ref IS 'مرجع الأكسس (purchaseHead:id:kind — شراء «وهمي» اتحوّل للمخزن الوهمي)';
