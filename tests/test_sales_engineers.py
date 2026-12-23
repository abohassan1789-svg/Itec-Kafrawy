"""«مهندسين المبيعات» — المرحلة 12ب.

المرحلة 1 (0075): الجدول وحمايته · المهندس طرف خامس في القيود · الحسابين الافتراضيين · محرك الترحيل · القيد اليدوي ·
الأرصدة الافتتاحية بترفضه (رصيده من شاشته) · ترقية قاعدة عليها قيود ودليلها متغيّر.
"""
from __future__ import annotations

import datetime as dt
import shutil
from decimal import Decimal

import psycopg
import pytest

from app.database import migrator
from app.services.account_service import PARTY_KINDS
from app.services.errors import BusinessError
from app.services.journal_service import JournalService
from app.services.opening_balance_service import OpeningBalanceService
from app.services.posting_service import PostingLine as L, PostingService
from tests.test_journal_entries import acc, env, make_screen, one, qapp, raw_entry, set_line

D = dt.date(2026, 10, 1)


def engineer(db, name="مهندس اختبار", **extra):
    data = {"name_ar": name, **extra}
    return one(db, f"INSERT INTO party.sales_engineers (seq, {', '.join(data)}) VALUES "
                   f"((SELECT coalesce(max(seq), 0) + 1 FROM party.sales_engineers), {', '.join(['%s'] * len(data))}) "
                   "RETURNING id", *data.values())


def default(db, key):
    return db.fetch_one("SELECT a.id, a.code, a.name_ar, a.account_type, a.party_kind, a.role_code, a.is_active, a.is_leaf, "
                        "a.is_system, p.code AS parent FROM acc.default_accounts d JOIN acc.accounts a ON a.id = d.account_id "
                        "LEFT JOIN acc.accounts p ON p.id = a.parent_id WHERE d.key = %s", [key])


def entry_line(db, account_id, engineer_id=None, credit=100, **party):
    """سطر دائن على حساب في قيد مسودة، بالـ SQL على طول."""
    eid = raw_entry(db, D, lines=(("110101", credit, 0),))
    data = {"entry_id": eid, "line_no": 2, "account_id": account_id, "credit": credit, "engineer_id": engineer_id, **party}
    db.execute(f"INSERT INTO acc.journal_lines ({', '.join(data)}) VALUES ({', '.join(['%s'] * len(data))})", list(data.values()))
    return eid


# ---- الجدول -----------------------------------------------------------------------------
def test_table_rules(env):
    db = env["db"]
    a = engineer(db, "أحمد علي", phone="01000000000", address="عنوان وهمي")
    row = db.fetch_one("SELECT * FROM party.sales_engineers WHERE id = %s", [a])
    assert (row["code"], row["opening_balance"], row["opening_date"], row["is_active"]) == ("ENG-001", 0, None, True)
    assert one(db, "SELECT code FROM party.sales_engineers WHERE id = %s", engineer(db, "مهندس تاني")) == "ENG-002"
    for name in ("احمد علي", " أحمد علي "):                                       # الهمزة والمسافات مابتفرقش
        with pytest.raises(psycopg.errors.UniqueViolation):
            engineer(db, name)
    with pytest.raises(psycopg.errors.CheckViolation):
        engineer(db, "  ")
    with pytest.raises(psycopg.errors.CheckViolation):                             # رصيد من غير تاريخ
        engineer(db, "تالت", opening_balance=500)
    owes = engineer(db, "عليه رصيد", opening_balance=-500, opening_date=D)          # السالب = عليه
    assert one(db, "SELECT opening_balance FROM party.sales_engineers WHERE id = %s", owes) == Decimal("-500.00")
    with pytest.raises(psycopg.Error, match="ثابت"):
        db.execute("UPDATE party.sales_engineers SET seq = 99 WHERE id = %s", [a])
    db.execute("UPDATE party.sales_engineers SET phone = '1' WHERE id = %s", [a])
    assert one(db, "SELECT row_version FROM party.sales_engineers WHERE id = %s", a) == 2


def test_default_accounts(env):
    db = env["db"]
    due, cost = default(db, "eng_payable"), default(db, "eng_commission")
    assert (due["name_ar"], due["parent"], due["account_type"], due["party_kind"], due["role_code"]) == \
           ("مستحقات مهندسين المبيعات", "21", "liability", "engineer", "eng_payable")
    assert due["is_active"] and due["is_leaf"] and due["is_system"]
    assert (cost["code"], cost["is_active"], cost["party_kind"]) == ("5302", True, None)
    assert PARTY_KINDS["engineer"] == "مهندس مبيعات"
    order = [r["sort_order"] for r in db.fetch_all("SELECT sort_order FROM acc.default_accounts ORDER BY sort_order")]
    assert len(order) == len(set(order))


# ---- طرف القيد ----------------------------------------------------------------------------
def test_line_needs_the_engineer(env):
    db = env["db"]
    e, due = engineer(db), default(db, "eng_payable")["id"]
    entry_line(db, due, e)
    with pytest.raises(psycopg.Error, match="لازم تختار مهندس المبيعات"):
        entry_line(db, due)
    with pytest.raises(psycopg.Error, match="طرفه مهندس المبيعات — مش المورد"):
        entry_line(db, due, supplier_id=one(db, "SELECT min(id) FROM party.suppliers"))
    with pytest.raises(psycopg.Error, match="طرفه المورد — مش مهندس المبيعات"):
        entry_line(db, acc(db, "2101"), e)
    with pytest.raises(psycopg.Error, match="مالوش طرف"):
        entry_line(db, acc(db, "110101"), e)
    with pytest.raises(psycopg.Error):                                               # طرف واحد بس للسطر
        entry_line(db, due, e, supplier_id=one(db, "SELECT min(id) FROM party.suppliers"))
    with pytest.raises(psycopg.errors.RestrictViolation):
        db.execute("DELETE FROM party.sales_engineers WHERE id = %s", [e])            # عليه قيد ← مايتمسحش
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [e])
    with pytest.raises(psycopg.Error, match="موقوف"):
        entry_line(db, due, e)


def test_other_parties_still_work(env):
    """نفس الدالة اتكتبت من جديد ← العميل والمورد والموظف والشريك زي ما هم."""
    db = env["db"]
    raw_entry(db, D, lines=(("1103", 100, 0), ("110101", 0, 100)))
    with pytest.raises(psycopg.Error, match="لازم تختار المورد"):
        entry_line(db, acc(db, "2101"))
    entry_line(db, acc(db, "2101"), supplier_id=one(db, "SELECT min(id) FROM party.suppliers"))


# ---- محرك الترحيل ---------------------------------------------------------------------------
def post(db, amount, e, source_id=1):
    with db.atomic() as tx:
        return PostingService(db).post_document(
            tx, doc_type="engineer_opening", source_id=source_id, source_no="ENG-001", entry_date=dt.date(2026, 1, 1),
            description="رصيد أول المدة", lines=[L("payable", amount, party=("engineer", e)), L("opening", amount)])


@pytest.mark.parametrize("amount, debit, credit", [("500", "34", "eng"), ("-500", "eng", "34")])
def test_posting_engine_takes_engineers(env, amount, debit, credit):
    db = env["db"]
    e, due = engineer(db), default(db, "eng_payable")
    post(db, Decimal(amount), e)
    rows = db.fetch_all("SELECT a.code, l.debit, l.credit, l.engineer_id FROM acc.journal_lines l JOIN acc.journal_entries j "
                        "ON j.id = l.entry_id AND j.status = 'posted' JOIN acc.accounts a ON a.id = l.account_id")
    got = {("eng" if r["code"] == due["code"] else r["code"]): r for r in rows}
    assert (got[debit]["debit"], got[credit]["credit"]) == (500, 500)
    assert got["eng"]["engineer_id"] == e and got["34"]["engineer_id"] is None


def test_posting_engine_errors(env):
    db = env["db"]
    with pytest.raises(BusinessError, match="مهندس المبيعات مش موجود"):
        post(db, Decimal(5), 999)
    with pytest.raises(BusinessError, match="لازم يتحدد مهندس المبيعات"), db.atomic() as tx:
        PostingService(db).post_document(tx, doc_type="engineer_opening", source_id=1, source_no="x", entry_date=D,
                                         description="x", lines=[L("payable", 5), L("opening", 5)])


# ---- القيد اليدوي -----------------------------------------------------------------------------
def test_manual_entry_and_screen(env):
    from app.ui.screens.journal_entries_screen import C_PARTY

    db, service = env["db"], JournalService(env["db"])
    e, due = engineer(db, "مهندس القيد"), default(db, "eng_payable")
    lines = [{"account_id": acc(db, "110101"), "debit": "70"}, {"account_id": due["id"], "credit": "70", "party_id": e}]
    eid = service.save_draft(None, {"entry_date": D, "description": "تسوية", "lines": lines})
    line = next(ln for ln in service.repository.entry_lines(eid) if ln["engineer_id"])
    assert (line["engineer_id"], line["party_code"], line["party_name"]) == (e, "ENG-001", "مهندس القيد")
    with pytest.raises(BusinessError, match="لازم تختار مهندس المبيعات"):
        service.save_draft(None, {"entry_date": D, "description": "x", "lines": [lines[0], {**lines[1], "party_id": None}]})
    assert [p["id"] for p in service.parties("engineer")] == [e]
    screen = make_screen(db)
    try:
        screen.new_record()
        set_line(screen, 0, due["id"], party=e)
        cell = screen.lines_table.cellWidget(0, C_PARTY)
        assert cell.currentData() == e and "مهندس المبيعات" in cell.placeholderText()
    finally:
        screen.close()


# ---- الأرصدة الافتتاحية -------------------------------------------------------------------------
def test_opening_document_leaves_engineers_out(env):
    """رصيد المهندس من شاشته بقيد لوحده ← مستند الأرصدة الافتتاحية مابيعرضش حسابه ولا بيقبله."""
    db, due = env["db"], default(env["db"], "eng_payable")
    assert due["id"] not in {a["id"] for a in OpeningBalanceService(db).repository.account_choices()}
    with pytest.raises(psycopg.Error, match="شاشة «مهندسين المبيعات»"):
        db.execute("INSERT INTO acc.opening_balance_lines (account_id, credit) VALUES (%s, 5)", [due["id"]])


# ---- الترقية -------------------------------------------------------------------------------------
@pytest.mark.empty_db               # سكريبتات جزئية ← محتاج قاعدة فاضية خالص
@pytest.mark.parametrize("changed", [False, True])
def test_upgrade_keeps_entries_and_a_changed_chart(temp_db, tmp_path, changed):
    """قاعدة عليها قيود. ``changed`` = كود 2106 مشغول و5302 اتمسح (المستخدم غيّر الدليل)."""
    db, old = temp_db, tmp_path / "migrations"
    old.mkdir()
    for f in migrator.migrations_dir().glob("*.sql"):
        if int(f.name[:4]) <= 74:
            shutil.copy(f, old / f.name)
    migrator.migrate(db, old)
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES ('2026', '2026-01-01', '2026-12-31')")
    if changed:
        db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, classification, cash_flow) "
                   "SELECT '2106', 'حساب المستخدم', id, true, 'liability', 'cr', 'current', 'op' FROM acc.accounts WHERE code = '21'")
        db.execute("DELETE FROM acc.accounts WHERE code = '5302'")
    eid = raw_entry(db, D, lines=(("1103", 100, 0), ("110101", 0, 100)))
    db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    before = db.fetch_all("SELECT * FROM acc.journal_lines ORDER BY id")
    migrator.migrate(db)
    after = db.fetch_all("SELECT * FROM acc.journal_lines ORDER BY id")
    assert [{k: v for k, v in r.items() if k != "engineer_id"} for r in after] == [dict(r) for r in before]
    assert all(r["engineer_id"] is None for r in after)
    due, cost = default(db, "eng_payable"), default(db, "eng_commission")
    assert (due["code"], due["party_kind"], due["parent"]) == ("2107" if changed else "2106", "engineer", "21")
    assert cost["name_ar"] == "عمولات بيع" and cost["parent"] == "53" and cost["is_active"]
    if changed:
        assert one(db, "SELECT name_ar FROM acc.accounts WHERE code = '2106'") == "حساب المستخدم"
