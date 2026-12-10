-- 0070: مرجع الأكسس على الشيكات (المرحلة 11 «نقل بيانات الأكسس» — 2026-12-10).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * `access_ref` = shikatCus:<id> (شيك عميل غير مدفوع ← «في الحافظة») · shikatres:<id> (شيك مورد غير مدفوع ← «مصدر»)
--     — الشيكات المدفوعة اتنقلت سندات قبض / صرف في البنك (0068) · النقل لو اتشغّل تاني بيعدّي اللي اتنقل.

ALTER TABLE cash.cheques ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX cheques_access_ref_unique ON cash.cheques (access_ref) WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN cash.cheques.access_ref IS 'مرجع الأكسس (shikatCus:id / shikatres:id) — للنقل';
