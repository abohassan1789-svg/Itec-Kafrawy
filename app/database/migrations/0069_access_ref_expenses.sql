-- 0069: مرجع الأكسس على المصروفات والعهد (المرحلة 11 «نقل بيانات الأكسس» — 2026-12-10).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * `access_ref` = «جدول الأكسس:الرقم»:  exp.expenses ← expen:<id> · cash.custody_disbursements ← Tb3hoda:<id> ·
--     cash.custody_settlements ← TbTAswia:<id> — النقل لو اتشغّل تاني بيعدّي اللي اتنقل.

ALTER TABLE exp.expenses ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX expenses_access_ref_unique ON exp.expenses (access_ref) WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN exp.expenses.access_ref IS 'مرجع الأكسس (expen:id) — للنقل';

ALTER TABLE cash.custody_disbursements ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX custody_disbursements_access_ref_unique ON cash.custody_disbursements (access_ref)
    WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN cash.custody_disbursements.access_ref IS 'مرجع الأكسس (Tb3hoda:id) — للنقل';

ALTER TABLE cash.custody_settlements ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX custody_settlements_access_ref_unique ON cash.custody_settlements (access_ref)
    WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN cash.custody_settlements.access_ref IS 'مرجع الأكسس (TbTAswia:id) — للنقل';
