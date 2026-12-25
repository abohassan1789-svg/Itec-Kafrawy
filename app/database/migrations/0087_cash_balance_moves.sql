-- 0087: رصيد الخزن والبنوك جاهز بدل جمع كل حركاتها من أول يوم مع كل حفظ (1ج — رصيد الخزنة وقت الحفظ).
-- ممنوع تعديل الملف ده بعد ما يتنفذ؛ أي تغيير يبقى في سكريبت جديد.
--
--   * الرصيد = جمع سطور الحساب في acc.cash_balance_moves، وعددهم دايماً قليل. مصدر الحقيقة لسه دفتر اليومية.
--   * كل ترحيل بيضيف سطر بأثره، وكل إلغاء ترحيل بيضيف عكسه، جوه نفس العملية ← لو العملية رجعت السطر بيرجع معاها.
--     سطر جديد مش تعديل صف رصيد واحد: الأجهزة اللي بترحّل على نفس الخزنة ماتستناش بعضها عشان الرصيد.
--   * لما السطور تزيد عن 200 العملية اللي بترحّل بتضغطهم في سطر لكل عملة (جهاز واحد بس، والباقي مايستناش).
--   * حسابات cash.treasuries وcash.bank_accounts بس: حسابها ثابت ومايتفرّعش (0023 · 0024). الخزنة الجديدة على حساب
--     عليه حركات قديمة بيتحسب رصيدها من الدفتر أول ما تتضاف.
--   * سكريبت جاي بيعطّل triggers القيود ويغيّر مبالغها أو حالتها لازم ينادي acc.rebuild_cash_balance لكل حساب.

LOCK TABLE acc.journal_entries, acc.journal_lines, cash.treasuries, cash.bank_accounts IN SHARE ROW EXCLUSIVE MODE;

CREATE TABLE acc.cash_balance_moves (
    id             bigserial      PRIMARY KEY,
    account_id     integer        NOT NULL REFERENCES acc.accounts (id) ON DELETE CASCADE,
    currency_code  char(3),                                    -- زي سطر القيد: NULL = بالعملة الأساسية
    amount         numeric(18,2)  NOT NULL,                    -- بالجنيه (مدين − دائن)
    amount_fc      numeric(18,2)  NOT NULL DEFAULT 0           -- بعملة السطر، بنفس الإشارة
);
CREATE INDEX cash_balance_moves_account_idx ON acc.cash_balance_moves (account_id);
COMMENT ON TABLE acc.cash_balance_moves IS
    'أثر الترحيل على رصيد الخزن والبنوك (رصيد الحساب = جمع سطوره) — القاعدة بتكتبه بس، ومصدر الحقيقة دفتر اليومية';

-- يحسب سطور الحساب من دفتر اليومية من جديد. قفل الحساب بيستنى أي قيد لسه بيترحّل عليه.
CREATE FUNCTION acc.rebuild_cash_balance(p_account_id integer) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM acc.accounts WHERE id = p_account_id FOR UPDATE;
    DELETE FROM acc.cash_balance_moves WHERE account_id = p_account_id;
    INSERT INTO acc.cash_balance_moves (account_id, currency_code, amount, amount_fc)
    SELECT l.account_id, l.currency_code, sum(l.debit - l.credit),
           coalesce(sum(sign(l.debit - l.credit) * l.amount_fc), 0)
      FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted'
     WHERE l.account_id = p_account_id
     GROUP BY l.account_id, l.currency_code;
END $$;

CREATE FUNCTION acc.journal_entries_cash_moves() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    side    integer := CASE WHEN NEW.status = 'posted' THEN 1 ELSE -1 END;
    r       record;
BEGIN
    -- الخزنة اللي بتتضاف على الحساب في نفس اللحظة: واحد يستنى التاني (rebuild بياخد FOR UPDATE)، وبعدها الأمر الجاي يشوفها.
    PERFORM 1 FROM acc.accounts
      WHERE id IN (SELECT account_id FROM acc.journal_lines WHERE entry_id = NEW.id) ORDER BY id FOR KEY SHARE;
    FOR r IN
        INSERT INTO acc.cash_balance_moves (account_id, currency_code, amount, amount_fc)
        SELECT l.account_id, l.currency_code, side * sum(l.debit - l.credit),
               side * coalesce(sum(sign(l.debit - l.credit) * l.amount_fc), 0)
          FROM acc.journal_lines l
         WHERE l.entry_id = NEW.id
           AND (EXISTS (SELECT 1 FROM cash.treasuries t WHERE t.account_id = l.account_id)
                OR EXISTS (SELECT 1 FROM cash.bank_accounts b WHERE b.account_id = l.account_id))
         GROUP BY l.account_id, l.currency_code
        RETURNING account_id
    LOOP
        IF (SELECT count(*) FROM acc.cash_balance_moves WHERE account_id = r.account_id) > 200
           AND pg_try_advisory_xact_lock(hashtext('acc.cash_balance_moves'), r.account_id) THEN
            -- اللي بيتجمّع هو اللي اتمسح فعلاً ← سطر جهاز تاني لسه ماخلصش بيفضل زي ما هو.
            WITH gone AS (DELETE FROM acc.cash_balance_moves WHERE account_id = r.account_id
                          RETURNING currency_code, amount, amount_fc)
            INSERT INTO acc.cash_balance_moves (account_id, currency_code, amount, amount_fc)
            SELECT r.account_id, currency_code, sum(amount), sum(amount_fc) FROM gone GROUP BY currency_code;
        END IF;
    END LOOP;
    RETURN NULL;
END $$;
CREATE TRIGGER journal_entries_cash_moves_trg AFTER UPDATE OF status ON acc.journal_entries
    FOR EACH ROW WHEN ((NEW.status = 'posted') IS DISTINCT FROM (OLD.status = 'posted'))
    EXECUTE FUNCTION acc.journal_entries_cash_moves();

CREATE FUNCTION cash.source_cash_balance() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        DELETE FROM acc.cash_balance_moves WHERE account_id = OLD.account_id;
    ELSE
        PERFORM acc.rebuild_cash_balance(NEW.account_id);
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER treasuries_cash_balance_trg AFTER INSERT OR DELETE ON cash.treasuries
    FOR EACH ROW EXECUTE FUNCTION cash.source_cash_balance();
CREATE TRIGGER bank_accounts_cash_balance_trg AFTER INSERT OR DELETE ON cash.bank_accounts
    FOR EACH ROW EXECUTE FUNCTION cash.source_cash_balance();

SELECT acc.rebuild_cash_balance(account_id)
  FROM (SELECT account_id FROM cash.treasuries UNION ALL SELECT account_id FROM cash.bank_accounts) s ORDER BY account_id;
