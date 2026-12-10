-- 0068: مرجع الأكسس على السندات والقيود اليدوية (المرحلة 11 «نقل بيانات الأكسس» — 2026-12-10).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * `access_ref` = «جدول الأكسس:الرقم» للسجل اللي اتنقل منه السند أو القيد:
--       cash.customer_receipts ← sanadQapd:<id> (سند قبض كاش) · shikatCus:<id> (شيك / تحويل عميل مدفوع)
--       cash.supplier_payments ← sanadpaid:<id> (سند صرف كاش) · shikatres:<id> (شيك / تحويل مورد مدفوع)
--       acc.journal_entries    ← sanadQapd:<id> (صرف لعميل) · sanadpaid:<id> (قبض من مورد) — مالهمش شاشة سند
--   * النقل لو اتشغّل تاني بيعدّي اللي اتنقل · السندات والقيود الجديدة من البرنامج `access_ref` فاضي.

ALTER TABLE cash.customer_receipts ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX customer_receipts_access_ref_unique ON cash.customer_receipts (access_ref)
    WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN cash.customer_receipts.access_ref IS 'مرجع الأكسس (sanadQapd:id / shikatCus:id) — للنقل';

ALTER TABLE cash.supplier_payments ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX supplier_payments_access_ref_unique ON cash.supplier_payments (access_ref)
    WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN cash.supplier_payments.access_ref IS 'مرجع الأكسس (sanadpaid:id / shikatres:id) — للنقل';

ALTER TABLE acc.journal_entries ADD COLUMN access_ref varchar(40);
CREATE UNIQUE INDEX journal_entries_access_ref_unique ON acc.journal_entries (access_ref)
    WHERE access_ref IS NOT NULL;
COMMENT ON COLUMN acc.journal_entries.access_ref IS 'مرجع الأكسس للقيود اليدوية اللي اتنقلت (sanadQapd:id / sanadpaid:id)';
