-- 0066: رقم السجل في الأكسس على البيانات الأساسية (المرحلة 11 «نقل بيانات الأكسس» — طلب المستخدم 2026-12-10).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * `access_id` = رقم السجل في جدوله في الأكسس: النقل مايتكررش لو اتشغّل تاني (اللي اتنقل بيتعدّى)،
--     وحركات الأكسس (الفواتير · السندات · الشيكات · المصروفات · العهد) هتتربط بيه وقت نقلها.
--       party.customers   ← customer.id          party.suppliers  ← supplier.id
--       party.employees   ← TbEMP.id             cash.bank_accounts ← TBANK.id
--       acc.projects      ← TBAMR.ID
--   * السجلات الجديدة من البرنامج `access_id` بتاعها فاضي.
--   * بيانات الأكسس نفسها مش في السكريبت ده — بتتقري وقت التشغيل (`app/tools/import_access.py`).

ALTER TABLE party.customers ADD COLUMN access_id integer;
ALTER TABLE party.customers ADD CONSTRAINT customers_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX customers_access_id_unique ON party.customers (access_id) WHERE access_id IS NOT NULL;
COMMENT ON COLUMN party.customers.access_id IS 'رقم العميل في الأكسس (customer.id) — للنقل وربط الحركات القديمة';

ALTER TABLE party.suppliers ADD COLUMN access_id integer;
ALTER TABLE party.suppliers ADD CONSTRAINT suppliers_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX suppliers_access_id_unique ON party.suppliers (access_id) WHERE access_id IS NOT NULL;
COMMENT ON COLUMN party.suppliers.access_id IS 'رقم المورد في الأكسس (supplier.id) — للنقل وربط الحركات القديمة';

ALTER TABLE party.employees ADD COLUMN access_id integer;
ALTER TABLE party.employees ADD CONSTRAINT employees_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX employees_access_id_unique ON party.employees (access_id) WHERE access_id IS NOT NULL;
COMMENT ON COLUMN party.employees.access_id IS 'رقم الموظف في الأكسس (TbEMP.id) — للنقل وربط الحركات القديمة';

ALTER TABLE cash.bank_accounts ADD COLUMN access_id integer;
ALTER TABLE cash.bank_accounts ADD CONSTRAINT bank_accounts_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX bank_accounts_access_id_unique ON cash.bank_accounts (access_id) WHERE access_id IS NOT NULL;
COMMENT ON COLUMN cash.bank_accounts.access_id IS 'رقم البنك في الأكسس (TBANK.id) — للنقل وربط الشيكات القديمة';

ALTER TABLE acc.projects ADD COLUMN access_id integer;
ALTER TABLE acc.projects ADD CONSTRAINT projects_access_id_chk CHECK (access_id IS NULL OR access_id > 0);
CREATE UNIQUE INDEX projects_access_id_unique ON acc.projects (access_id) WHERE access_id IS NOT NULL;
COMMENT ON COLUMN acc.projects.access_id IS 'رقم أمر التوريد في الأكسس (TBAMR.ID) — للنقل وربط الفواتير والمصروفات القديمة';
