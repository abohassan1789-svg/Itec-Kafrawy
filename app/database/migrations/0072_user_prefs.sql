-- 0072: تفضيلات المستخدم (المرحلة 12 «التقارير» — 2026-12-10).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * أول استخدام: «⚙ الأعمدة» في تقرير «📒 دفتر الأستاذ» — المستخدم بيختار الأعمدة اللي تظهر واختياره بيتحفظ
--     له هو (على أي جهاز يدخل منه) — قرار المستخدم: هنا الأول وبعدين في باقي التقارير.
--   * سطر لكل (مستخدم، مفتاح) والقيمة JSON · الحفظ upsert (آخر حفظ هو اللي بيفضل — تفضيلات شخصية، مفيش
--     تعارض بين أجهزة على حاجة مشتركة) · بيتمسح مع المستخدم.

CREATE TABLE sec.user_prefs (
    user_id     integer      NOT NULL REFERENCES sec.app_users (id) ON DELETE CASCADE,
    pref_key    varchar(100) NOT NULL,
    value       jsonb        NOT NULL,
    updated_at  timestamptz  NOT NULL DEFAULT now(),
    CONSTRAINT user_prefs_pk PRIMARY KEY (user_id, pref_key)
);
COMMENT ON TABLE sec.user_prefs IS 'تفضيلات كل مستخدم (زي الأعمدة الظاهرة في التقارير) — مفتاح + قيمة JSON';
