"""رصيد الخزن والبنوك الجاهز (0087): زي دفتر اليومية بعد أي ترحيل وإلغاء وعملة · الأجهزة ماتستناش بعضها ·
السطور بتتضغط · والخزنة الجديدة على حساب عليه حركات."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.database.db import Database
from app.repositories.voucher_repository import VoucherRepository
from app.services.expense_service import ExpenseService
from app.services.voucher_service import VoucherService
from tests.helpers import cash_balance_gaps, random_cash_entries
from tests.test_expenses import D, bank, env, etype, fund, one, qapp, treasury  # noqa: F401


def expense(db, amount="100", **kw):
    return {"expense_date": D, "expense_type_id": etype(db), "source_kind": "treasury", "treasury_id": treasury(db),
            "bank_account_id": None, "amount": amount, "description": "تجربة", "alloc_mode": "none", **kw}


def account(db, tid=None):
    return one(db, "SELECT account_id FROM cash.treasuries WHERE id = %s", tid or treasury(db))


def moves(db, acc):
    return one(db, "SELECT count(*) FROM acc.cash_balance_moves WHERE account_id = %s", acc)


def test_post_unpost_and_rollback_follow_the_ledger(env):  # noqa: F811
    db, svc, cash = env["db"], env["svc"], VoucherRepository(env["db"])
    acc = account(db)
    fund(db, "1000")
    assert cash.account_balance(acc) == 1000
    draft = svc.save_draft(None, expense(db, "300"))
    assert cash.account_balance(acc) == 1000                                   # المسودة مالهاش أثر
    svc.post(draft)
    assert cash.account_balance(acc) == 700
    with pytest.raises(RuntimeError), db.atomic() as tx:
        svc.posting.unpost_document(tx, doc_type="expense", source_id=draft)
        assert cash.account_balance(acc, ex=tx) == 1000                        # جوه العملية نفسها
        raise RuntimeError
    assert cash.account_balance(acc) == 700
    svc.unpost(draft)
    assert cash.account_balance(acc) == 1000
    with pytest.raises(ValueError):
        cash.account_balance(one(db, "SELECT id FROM acc.accounts WHERE code = '4101'"))


def test_foreign_treasury_keeps_both_amounts(env):  # noqa: F811
    db, cash = env["db"], VoucherRepository(env["db"])
    parent = one(db, "SELECT parent_id FROM acc.accounts WHERE id = %s", account(db))
    acc = one(db, "INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, classification, "
                  "role_code, currency_code) SELECT '110199', 'خزنة دولار', %s, true, account_type, nature, classification, "
                  "'cash', 'USD' FROM acc.accounts WHERE id = %s "
                  "RETURNING id", parent, account(db))
    year = one(db, "SELECT id FROM core.fiscal_years WHERE year_code = '2026'")
    other = one(db, "SELECT id FROM acc.accounts WHERE code = '4101'")

    def entry(fc, rate, sign=1):
        eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, %s, 'x') "
                      "RETURNING id", D, year)
        base = Decimal(fc) * Decimal(rate)
        for no, (a, amount, cur) in enumerate(((acc, sign * base, "USD"), (other, -sign * base, None)), 1):
            db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, currency_code, "
                       "fx_rate, amount_fc) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                       [eid, no, a, max(amount, 0), max(-amount, 0), cur, rate if cur else None, fc if cur else None])
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])

    entry("100", "48")
    assert moves(db, acc) == 0                                                 # لسه مش خزنة
    db.execute("INSERT INTO cash.treasuries (seq, name_ar, account_id, currency_code) VALUES "
               "((SELECT max(seq) + 1 FROM cash.treasuries), 'خزنة دولار', %s, 'USD')", [acc])
    entry("40", "50", -1)
    assert cash.account_balance(acc) == 4800 - 2000
    assert cash.account_balance(acc, currency="USD", base=False) == 60
    assert not cash_balance_gaps(db)


def test_random_entries_match_and_moves_stay_few(env):  # noqa: F811
    db = env["db"]
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, classification) VALUES "
               "('36', 'تمويل تجريبي', (SELECT id FROM acc.accounts WHERE code = '3'), true, 'equity', 'cr', "
               "(SELECT classification FROM acc.accounts WHERE code = '34'))")
    random_cash_entries(db, count=420)
    ids = [r["id"] for r in db.fetch_all("SELECT id FROM acc.journal_entries WHERE status = 'posted' AND id % 3 = 0")]
    db.execute("UPDATE acc.journal_entries SET status = 'draft' WHERE id = ANY(%s)", [ids])
    assert not cash_balance_gaps(db)
    used = db.fetch_all("SELECT account_id, count(*) AS n FROM acc.cash_balance_moves GROUP BY 1")
    assert used and max(r["n"] for r in used) <= 201
    assert one(db, "SELECT count(*) FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
                   "WHERE l.account_id = %s", account(db)) > 201               # يعني الضغط اشتغل فعلاً


def test_receipts_on_one_treasury_do_not_wait(env):  # noqa: F811
    """سند لسه جوه عمليته على نفس الخزنة ← جهاز تاني يرحّل عليها ويخلص، حتى والسطور بتتضغط."""
    db = env["db"]
    other = Database(db.settings)
    acc = account(db)
    try:
        db.execute("INSERT INTO acc.cash_balance_moves (account_id, amount) SELECT %s, 0 FROM generate_series(1, 205)", [acc])
        fund(db, "1000")
        db.execute("INSERT INTO acc.cash_balance_moves (account_id, amount) SELECT %s, 0 FROM generate_series(1, 205)", [acc])
        other.execute("SET lock_timeout = 1000")
        with db.atomic() as tx:
            for sid, device in ((901, tx), (902, None)):
                args = {"doc_type": "expense", "source_id": sid, "source_no": f"T-{sid}", "entry_date": D,
                        "description": "تجربة", "lines": env["svc"]._posting_lines(
                            env["svc"]._clean(expense(db, "50")))}
                if device is not None:
                    env["svc"].posting.post_document(device, **args)
                else:
                    with other.atomic() as second:
                        ExpenseService(other).posting.post_document(second, **args)
        assert VoucherRepository(db).account_balance(acc) == 900 and moves(db, acc) < 10
    finally:
        other.close()


def test_two_devices_cannot_spend_the_same_money(env, monkeypatch):  # noqa: F811
    """القفل لسه بيحمي: الخزنة فيها 100 وجهازين بيصرفوا 80 ← واحد بس يعدّي."""
    from tests.helpers import run_two_devices

    db = env["db"]
    fund(db, "100")
    other = Database(db.settings)
    a, b = env["svc"], ExpenseService(other)
    monkeypatch.setattr(ExpenseService, "can_overdraw", lambda self: False)
    try:
        results = run_two_devices((lambda: a.save_draft(None, expense(db, "80"), post=True), a.repository, "insert_expense"),
                                  (lambda: b.save_draft(None, expense(db, "80"), post=True), b.repository, "insert_expense"))
    finally:
        other.close()
    assert sorted(r.split(":")[0] for r in results) == ["BusinessError", "ok"], results
    assert VoucherRepository(db).account_balance(account(db)) == 20
