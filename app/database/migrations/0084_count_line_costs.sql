-- 0084: توزيع فرق الجرد على أسعار التكلفة (البيع بسعر التكلفة المختار زي الأكسس — المرحلة 5د من 11،
--       طلب المستخدم 2026-12-24).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * العدّ للصنف كله زي ما هو، والفرق بيتوزّع على سعر تكلفة أو أكتر (قرار ق4): كل صف = سعر وكمية ± ومجموعهم = الفرق.
--     الإشارات ممكن تختلف (سعر رصيده بالسالب بيتقفل من سعر تاني)، وساعتها ممكن الفرق نفسه يبقى صفر.
--   * is_auto = اتوزّع لوحده وقت الترحيل (سعر واحد · أو الفعلي صفر فكل الأسعار بتتصفّر) ← بيتمسح مع إلغاء الترحيل.
--   * الجرد المرحّل: لكل صف توزيع حركة مخزون بنفس السعر والكمية. المخزن الوهمي كميات بس من غير توزيع.

CREATE TABLE inv.stock_count_line_costs (
    line_id   integer        NOT NULL REFERENCES inv.stock_count_lines (id) ON DELETE CASCADE,
    cost      numeric(18,6)  NOT NULL,
    qty       numeric(18,6)  NOT NULL,                             -- + زيادة · − عجز (بالوحدة الأساسية)
    is_auto   boolean        NOT NULL DEFAULT false,
    PRIMARY KEY (line_id, cost),
    CONSTRAINT stock_count_line_costs_cost_chk CHECK (cost >= 0),
    CONSTRAINT stock_count_line_costs_qty_chk CHECK (qty <> 0)
);
COMMENT ON TABLE inv.stock_count_line_costs IS
    'توزيع فرق سطر الجرد على أسعار التكلفة (بالجنيه للوحدة الأساسية) — مجموع الكميات = الفرق';
COMMENT ON COLUMN inv.stock_count_lines.unit_cost IS
    'سعر تكلفة واحد مكتوب للفرق كله (من غير توزيع في stock_count_line_costs)';

CREATE FUNCTION inv.stock_count_line_costs_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    h record;
BEGIN
    SELECT c.status, c.count_no INTO h FROM inv.stock_count_lines l JOIN inv.stock_counts c ON c.id = l.count_id
     WHERE l.id = CASE WHEN TG_OP = 'DELETE' THEN OLD.line_id ELSE NEW.line_id END;
    IF h.status <> 'draft' THEN                                    -- (NULL = السطر نفسه اتمسح — CASCADE)
        RAISE EXCEPTION 'الجرد % مرحّل — توزيع فروقه مايتعدّلش (الغي ترحيله الأول).', h.count_no;
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER stock_count_line_costs_guard_trg BEFORE INSERT OR UPDATE OR DELETE ON inv.stock_count_line_costs
    FOR EACH ROW EXECUTE FUNCTION inv.stock_count_line_costs_guard();

-- نفس فحص 0047، والفرق: الحركات بعدد صفوف التوزيع وبنفس أسعارها وكمياتها (الوهمي: حركة لكل فرق زي ما هو).
CREATE OR REPLACE FUNCTION inv.stock_counts_post_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v      record;
    e      record;
    bad    record;
    nd     integer;
    nb     integer;
    na     integer;
    nm     integer;
    total  numeric;
    lbl    text;
BEGIN
    SELECT c.id, c.status, c.count_no, c.draft_no, w.is_virtual INTO v
      FROM inv.stock_counts c JOIN inv.warehouses w ON w.id = c.warehouse_id WHERE c.id = NEW.id;
    IF v.id IS NULL THEN
        RETURN NULL;                                     -- اتمسح في نفس الـ transaction
    END IF;
    lbl := coalesce(v.count_no, 'مسودة ' || v.draft_no);
    SELECT count(*) FILTER (WHERE diff_qty IS DISTINCT FROM 0 AND diff_qty IS NOT NULL),
           count(*) FILTER (WHERE book_qty IS NULL), count(*) FILTER (WHERE auto_zero)
      INTO nd, nb, na FROM inv.stock_count_lines WHERE count_id = v.id;
    IF NOT v.is_virtual THEN
        SELECT count(*) INTO nd FROM inv.stock_count_line_costs x JOIN inv.stock_count_lines l ON l.id = x.line_id
         WHERE l.count_id = v.id;
    END IF;
    SELECT count(*), coalesce(sum(abs(booked_value)) FILTER (WHERE NOT is_virtual), 0) INTO nm, total
      FROM inv.stock_movements WHERE source_type = 'stock_adjustment' AND source_id = v.id;
    SELECT status, total_debit INTO e FROM acc.journal_entries
     WHERE source_type = 'stock_adjustment' AND source_id = v.id;
    IF v.status = 'posted' THEN
        IF nb > 0 THEN
            RAISE EXCEPTION 'الجرد % مرحّل وفيه سطور من غير الرصيد الدفتري — الترحيل لازم يحسبه في نفس العملية.', lbl;
        END IF;
        IF NOT v.is_virtual THEN
            SELECT i.code, i.name INTO bad
              FROM inv.stock_count_lines l JOIN inv.items i ON i.id = l.item_id
             WHERE l.count_id = v.id AND l.diff_qty <> (SELECT coalesce(sum(x.qty), 0)
                                                          FROM inv.stock_count_line_costs x WHERE x.line_id = l.id)
             LIMIT 1;
            IF FOUND THEN
                RAISE EXCEPTION 'الجرد % — الصنف % «%»: مجموع توزيع الفرق على أسعار التكلفة لازم يساوي الفرق.',
                    lbl, bad.code, bad.name;
            END IF;
        END IF;
        IF nm <> nd THEN
            RAISE EXCEPTION 'الجرد % مرحّل من غير حركات المخزون بتاعة فروقه — الترحيل لازم يعملها في نفس العملية.', lbl;
        END IF;
        IF NOT v.is_virtual AND EXISTS (
            SELECT 1 FROM inv.stock_count_line_costs x JOIN inv.stock_count_lines l ON l.id = x.line_id
             WHERE l.count_id = v.id AND NOT EXISTS (
                SELECT 1 FROM inv.stock_movements m WHERE m.source_type = 'stock_adjustment' AND m.source_id = v.id
                   AND (m.item_id, m.stock_kind, m.layer_cost, m.qty) = (l.item_id, l.stock_kind, x.cost, x.qty))) THEN
            RAISE EXCEPTION 'الجرد %: حركات المخزون مش زي توزيع الفروق على أسعار التكلفة.', lbl;
        END IF;
        IF total <> 0 AND e.status IS DISTINCT FROM 'posted' THEN
            RAISE EXCEPTION 'الجرد % مرحّل من غير قيد — الترحيل لازم يعمل القيد في نفس العملية.', lbl;
        END IF;
        IF e.status IS NOT NULL AND e.total_debit <> total THEN
            RAISE EXCEPTION 'قيد الجرد % مبلغه % مش زي قيمة الحركات %.', lbl, e.total_debit, total;
        END IF;
    ELSIF nm > 0 OR e.status IS NOT NULL OR nb < (SELECT count(*) FROM inv.stock_count_lines WHERE count_id = v.id)
          OR na > 0 THEN
        RAISE EXCEPTION 'الجرد % مسودة وليه حركات مخزون أو قيد أو فروق مترحّلة — إلغاء الترحيل لازم يمسحهم في نفس العملية.',
            lbl;
    END IF;
    RETURN NULL;
END $$;
