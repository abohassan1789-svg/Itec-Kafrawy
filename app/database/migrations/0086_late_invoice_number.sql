-- 0086: رقم فاتورة البيع آخر خطوة في الترحيل بدل أولها (1ج — طابور ترقيم الفواتير).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * صف العدّاد بيفضل مقفول من أول ما الرقم يتصرف لحد آخر الحفظ ← الأجهزة كلها كانت بتستنى الفاتورة كاملة.
--     دلوقتي حركات المخزن والقيد بيتكتبوا برقم مؤقت «~رقم_الفاتورة_الداخلي»، والرقم الرسمي بيتصرف بعدهم في نفس العملية.
--   * الأرقام لسه متسلسلة من غير فجوات: اللي يفشل بيرجّع كله ومعاه الرقم.
--   * حماية حركات المخزن زي ما هي (0080)، والمسموح الجديد تغيير واحد: المؤقت بتاع نفس المستند ← الرقم الرسمي.
--   * الرقم المؤقت عمره ما يتسجل: الحركة بتتراجع آخر العملية، والقيد مايترحّلش بيه. حماية القيود (0031) ماتغيّرتش.

CREATE OR REPLACE FUNCTION inv.stock_movements_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    y   core.fiscal_years%ROWTYPE;
    d   date;
    it  inv.items%ROWTYPE;
    wh  inv.warehouses%ROWTYPE;
    pr  inv.stock_movements%ROWTYPE;
    want text;
    named boolean;
BEGIN
    d := CASE WHEN TG_OP = 'DELETE' THEN OLD.movement_date ELSE NEW.movement_date END;
    IF TG_OP = 'UPDATE' THEN
        named := OLD.source_no = '~' || OLD.source_id AND NEW.source_no NOT LIKE '~%';
        IF (NEW.source_type, NEW.source_id, CASE WHEN named THEN OLD.source_no ELSE NEW.source_no END, NEW.line_no,
            NEW.movement_date, NEW.item_id,
            NEW.warehouse_id, NEW.stock_kind, NEW.qty, NEW.cost_mode, NEW.given_cost, NEW.pair_id, NEW.is_virtual,
            NEW.created_at, NEW.created_by)
           IS DISTINCT FROM
           (OLD.source_type, OLD.source_id, OLD.source_no, OLD.line_no, OLD.movement_date, OLD.item_id,
            OLD.warehouse_id, OLD.stock_kind, OLD.qty, OLD.cost_mode, OLD.given_cost, OLD.pair_id, OLD.is_virtual,
            OLD.created_at, OLD.created_by) THEN
            RAISE EXCEPTION 'حركة المخزون مابتتعدّلش — المستند بيمسح حركاته ويسجّلها تاني.';
        END IF;
        IF (NEW.unit_cost, NEW.value, NEW.booked_value)
           IS NOT DISTINCT FROM (OLD.unit_cost, OLD.value, OLD.booked_value) THEN
            RETURN NEW;                  -- الرصيد بعد الحركة بس اتغيّر (من غير تكلفة) — مسموح
        END IF;
    END IF;

    SELECT * INTO y FROM core.fiscal_years WHERE d BETWEEN start_date AND end_date FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'مفيش سنة مالية فيها تاريخ % — ضيفها الأول من شاشة «السنة المالية والفترات».',
            to_char(d, 'DD/MM/YYYY');
    END IF;
    IF y.status = 'closed' THEN
        IF TG_OP = 'UPDATE' THEN
            RAISE EXCEPTION 'السنة المالية % مقفولة — الحركة دي هتغيّر تكلفة حركات مخزون فيها (يوم %).',
                y.year_code, to_char(d, 'DD/MM/YYYY');
        END IF;
        RAISE EXCEPTION 'السنة المالية % مقفولة — مينفعش تتسجل أو تتلغى فيها حركة مخزون.', y.year_code;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    IF TG_OP = 'INSERT' THEN
        SELECT * INTO it FROM inv.items WHERE id = NEW.item_id;
        IF it.is_service THEN
            RAISE EXCEPTION 'الصنف % «%» خدمي — مالوش حركة مخزون.', 'ITM-' || lpad(it.seq::text, 4, '0'), it.name;
        END IF;
        SELECT * INTO wh FROM inv.warehouses WHERE id = NEW.warehouse_id;
        IF NEW.is_virtual <> wh.is_virtual THEN
            RAISE EXCEPTION 'المخزن «%» % — الحركة لازم تتسجل كده.', wh.name_ar,
                CASE WHEN wh.is_virtual THEN 'وهمي' ELSE 'مش وهمي' END;
        END IF;
        IF NEW.pair_id IS NOT NULL THEN
            SELECT * INTO pr FROM inv.stock_movements WHERE id = NEW.pair_id;
            IF pr.item_id <> NEW.item_id OR pr.qty <> -NEW.qty OR pr.source_type <> NEW.source_type
               OR pr.source_id <> NEW.source_id OR pr.movement_date <> NEW.movement_date THEN
                RAISE EXCEPTION 'الداخل في التحويل لازم يبقى نفس الصنف والكمية والتاريخ والمستند بتاع الخارج.';
            END IF;
            IF (pr.warehouse_id, pr.stock_kind) = (NEW.warehouse_id, NEW.stock_kind) THEN
                RAISE EXCEPTION 'التحويل لنفس المخزن ونفس النوع (فاتورة / بيان) مالوش معنى.';
            END IF;
            -- وهمي ← حقيقي: الداخل بتكلفة مختارة (given) · حقيقي ← وهمي: الداخل كمية بس (none) · حقيقي ← حقيقي: transfer.
            want := CASE WHEN NEW.is_virtual THEN 'none' WHEN pr.is_virtual THEN 'given' ELSE 'transfer' END;
            IF NEW.cost_mode <> want THEN
                RAISE EXCEPTION 'طريقة تكلفة الداخل في التحويل مش مظبوطة.';
            END IF;
        END IF;
        NEW.created_at := now();
    END IF;
    RETURN NEW;
END $$;

-- آخر العملية: مفيش حركة بتتسجل برقم مؤقت (الشرط في WHEN ← الحركات العادية مابتدفعش حاجة).
CREATE FUNCTION inv.stock_movements_named_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM inv.stock_movements WHERE id = NEW.id AND source_no LIKE '~%') THEN
        RAISE EXCEPTION 'حركة المخزون لسه برقم مؤقت — الترحيل لازم يكتب رقم المستند الرسمي في نفس العملية.';
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER stock_movements_named_trg AFTER INSERT ON inv.stock_movements
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    WHEN (NEW.source_no LIKE '~%') EXECUTE FUNCTION inv.stock_movements_named_check();

ALTER TABLE acc.journal_entries ADD CONSTRAINT journal_entries_named_chk
    CHECK (status <> 'posted' OR source_no IS NULL OR source_no NOT LIKE '~%') NOT VALID;
