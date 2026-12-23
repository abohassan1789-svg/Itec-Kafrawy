"""صرف نسب المهندسين (12ب، المرحلة 7): الترحيل بقيده وتوضيحه · الأرقام اللي اتغيّرت بعد المسودة · إلغاء الترحيل والإلغاء
والمسح · القايمة · جهازين في نفس اللحظة · أثرها في حساب المهندس. الحساب نفسه في ``test_engineer_commissions``."""
from __future__ import annotations

import datetime as dt
import threading

import pytest

from app.security.session import SESSION
from app.services.engineer_commission_service import FiguresChanged
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied
from app.services.general_ledger_service import GeneralLedgerService
from app.services.sales_engineer_service import SalesEngineerService
from app.services.statement_service import StatementService
from tests.helpers import raw_close_year
from tests.test_engineer_commissions import (  # noqa: F401
    D, DOC, FEB, JAN, MAR, cost, device2, draft, env, job, one, order, qapp, sale, service, while_open,
)
from tests.test_sales_engineers import default, engineer

DAY = D(2026, 6, 30)


def lines(db, cid):
    """سطور قيد الحركة: (الحساب، المهندس، مدين، دائن)."""
    return [(r["key"], r["engineer_id"], r["debit"], r["credit"]) for r in db.fetch_all(
        "SELECT d.key, l.engineer_id, l.debit, l.credit FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id "
        "JOIN acc.default_accounts d ON d.account_id = l.account_id AND d.key LIKE 'eng_%%' "
        "WHERE j.source_type = %s AND j.source_id = %s AND j.status = 'posted' ORDER BY l.line_no", [DOC, cid])]


def head(db, cid):
    return db.fetch_one("SELECT * FROM acc.journal_entries WHERE source_type = %s AND source_id = %s", [DOC, cid])


def paid(db, pid, period, **extra):
    cid = draft(db, pid, period, **extra)
    service(db).post(cid)
    return cid


def version(db, cid):
    return one(db, "SELECT row_version FROM sales.engineer_commissions WHERE id = %s", cid)


def left(db):
    return {r["id"]: r["left"] for r in SalesEngineerService(db).overview()["rows"]}


def at_once(*actions):
    """الأوامر في نفس اللحظة من خيوط مختلفة ← نتيجة كل واحد أو غلطه (ومحدش يعلّق)."""
    barrier, out = threading.Barrier(len(actions)), [None] * len(actions)

    def run(n, action):
        barrier.wait()
        try:
            out[n] = action()
        except Exception as exc:  # noqa: BLE001
            out[n] = exc

    threads = [threading.Thread(target=run, args=(n, a)) for n, a in enumerate(actions)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert not any(t.is_alive() for t in threads)
    return out


# ---- الترحيل وقيده --------------------------------------------------------------------------------
def test_post_books_the_commission_on_the_engineer(job):
    db, pid, e = job["db"], job["pid"], job["eng"]
    cid = draft(db, pid, JAN)
    assert service(db).post(cid, version(db, cid)) == "EC-2026-00001"
    assert lines(db, cid) == [("eng_commission", None, 15000, 0), ("eng_payable", e, 0, 15000)]
    entry = head(db, cid)
    assert (entry["source_no"], entry["entry_date"], entry["status"]) == ("EC-2026-00001", DAY, "posted")
    assert all(t in entry["description"] for t in ("أحمد علي", "A-1", "01/01/2026", "31/01/2026"))
    row = db.fetch_one("SELECT l.project_id, l.cost_center_id FROM acc.journal_lines l WHERE l.entry_id = %s AND l.debit > 0", [entry["id"]])
    assert (row["project_id"], row["cost_center_id"]) == (pid, job["cc_b"])
    got = service(db).get_commission(cid)
    assert (got["status"], got["posted_by_name"], got["year_code"]) == ("posted", SESSION.username, "2026")
    assert left(db) == {e: 15000}
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity = 'sales.engineer_commissions' AND action = 'post'") == 1


def test_negative_commission_turns_the_entry_around_with_its_reason(job):
    db, pid, e = job["db"], job["pid"], job["eng"]
    paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 20000)
    cid = paid(db, pid, FEB)                                                               # 600 − 1,500
    assert lines(db, cid) == [("eng_commission", None, 0, 900), ("eng_payable", e, 900, 0)]
    text = head(db, cid)["description"]
    assert "خصم 1,500.00" in text and "EC-2026-00001" in text and "رصيد" in text
    on_him = db.fetch_value("SELECT l.description FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id "
                            "WHERE j.source_id = %s AND j.source_type = %s AND l.engineer_id = %s", [cid, DOC, e])
    assert "خصم 1,500.00" in on_him and "EC-2026-00001" in on_him                          # بيبان في كشف حسابه
    assert left(db) == {e: 14100}


def test_old_engineer_takes_his_difference_in_the_same_entry(job):
    db, pid, old = job["db"], job["pid"], job["eng"]
    paid(db, pid, JAN)
    new = engineer(db, "محمد سعيد")
    db.execute("UPDATE acc.projects SET engineer_id = %s, commission_percent = 2 WHERE id = %s", [new, pid])
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 200000)
    cid = paid(db, pid, FEB)
    assert sorted(lines(db, cid), key=str) == sorted([
        ("eng_commission", None, 4000, 0), ("eng_payable", new, 0, 4000),
        ("eng_commission", None, 0, 1500), ("eng_payable", old, 1500, 0)], key=str)
    assert left(db) == {old: 13500, new: 4000}


def test_zero_commission_is_posted_without_an_entry(job):
    db, pid = job["db"], job["pid"]
    cid = paid(db, pid, FEB)                                                               # فترة من غير حركات
    assert head(db, cid) is None and service(db).get_commission(cid)["status"] == "posted"
    service(db).unpost(cid)
    assert service(db).get_commission(cid)["status"] == "draft"


def test_long_explanation_fits_the_entry(job):
    """12 فترة عليها فروق ← البيان مابيزيدش عن المسموح، والحركة فيها التفصيل كامل."""
    db, pid = job["db"], job["pid"]
    days = [(D(2026, 1, n), D(2026, 1, n)) for n in range(1, 13)]
    for period in days:
        paid(db, pid, period)
    for period in days:
        sale(job, pid, str(period[0]), 1000)
    cid = paid(db, pid, FEB)
    assert len(service(db).get_commission(cid)["explanation"]) == 12
    assert lines(db, cid)[0][2] == 360 and len(head(db, cid)["description"]) <= 500


def test_closed_order_is_posted_and_cancelled_is_not(job):
    db, pid = job["db"], job["pid"]
    late = draft(db, pid, FEB)
    db.execute("UPDATE acc.projects SET status = 'closed' WHERE id = %s", [pid])
    jan = paid(db, pid, JAN)
    db.execute("UPDATE acc.projects SET status = 'cancelled' WHERE id = %s", [pid])
    with pytest.raises(BusinessError, match="ملغي"):
        service(db).post(late)
    service(db).unpost(jan)                                                                # بعد إلغاء الأمر: ترجع وتتلغي عادي
    service(db).cancel_commission(jan)
    assert left(db) == {job["eng"]: 0}


# ---- الأرقام اتغيّرت بعد المسودة --------------------------------------------------------------------
def test_changed_figures_are_shown_not_posted(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    cid = draft(db, pid, JAN)
    sale(job, pid, "2026-01-28", 100000)
    with pytest.raises(FiguresChanged) as caught:
        s.post(cid, version(db, cid))
    assert (caught.value.before["total_amount"], caught.value.after["total_amount"]) == (15000, 18000)
    assert [(r["label"], r["before"], r["after"]) for r in caught.value.changes] == [
        ("الإيراد", 500000, 600000), ("ربح الفترة", 120000, 220000), ("نسبة الفترة", 15000, 18000), ("القيمة", 15000, 18000)]
    row = s.get_commission(cid)
    assert (row["status"], row["commission_no"], row["total_amount"]) == ("draft", None, 15000)   # ولا حاجة اتغيّرت
    s.refresh_draft(cid, row["row_version"])
    assert s.get_commission(cid)["total_amount"] == 18000
    assert s.post(cid) == "EC-2026-00001"


def test_changed_rate_engineer_or_cost_stop_the_posting_too(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    cid = draft(db, pid, JAN)
    cost(job, pid, "2026-01-28", 1000)                                                     # القيمة زي ما هي بس الربح اتغيّر
    with pytest.raises(FiguresChanged):
        s.post(cid)
    s.refresh_draft(cid)
    db.execute("UPDATE acc.projects SET commission_percent = 5 WHERE id = %s", [pid])
    with pytest.raises(FiguresChanged) as caught:
        s.post(cid)
    assert ("النسبة", "3% من إجمالي الإيرادات", "5% من إجمالي الإيرادات") in [
        (r["label"], r["before"], r["after"]) for r in caught.value.changes]
    s.refresh_draft(cid)
    new = engineer(db, "محمد سعيد")
    db.execute("UPDATE acc.projects SET engineer_id = %s WHERE id = %s", [new, pid])
    with pytest.raises(FiguresChanged) as caught:
        s.post(cid)
    assert ("المهندس", "أحمد علي", "محمد سعيد") in [(r["label"], r["before"], r["after"]) for r in caught.value.changes]
    s.refresh_draft(cid)
    s.post(cid)
    assert left(db) == {job["eng"]: 0, new: 25000}


def test_save_and_post_compares_with_what_the_screen_showed(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    data = {"project_id": pid, "date_from": JAN[0], "date_to": JAN[1], "commission_date": DAY}
    seen = s.calculate(pid, *JAN)
    sale(job, pid, "2026-01-28", 100000)
    with pytest.raises(FiguresChanged):
        s.save_draft(None, {**data, "seen": seen}, post=True)
    assert one(db, "SELECT count(*) FROM sales.engineer_commissions") == 0                 # ولا مسودة اتسجلت
    cid = s.save_draft(None, {**data, "seen": s.calculate(pid, *JAN)}, post=True)
    row = s.get_commission(cid)
    assert (row["status"], row["commission_no"], row["total_amount"]) == ("posted", "EC-2026-00001", 18000)


def test_two_drafts_with_the_same_difference(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    feb, mar = draft(db, pid, FEB), draft(db, pid, MAR)
    s.post(feb)
    with pytest.raises(FiguresChanged) as caught:
        s.post(mar)
    assert (caught.value.before["total_amount"], caught.value.after["total_amount"]) == (-1500, 0)
    s.refresh_draft(mar)
    s.post(mar)
    assert left(db) == {job["eng"]: 13500}


# ---- إلغاء الترحيل والإلغاء والمسح ---------------------------------------------------------------------
def test_unpost_keeps_the_number_and_the_period(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    cid = paid(db, pid, JAN)
    s.unpost(cid, version(db, cid))
    row = s.get_commission(cid)
    assert (row["status"], row["commission_no"], row["posted_at"], head(db, cid), left(db)) == \
           ("draft", "EC-2026-00001", None, None, {job["eng"]: 0})
    with pytest.raises(BusinessError, match="EC-2026-00001"):
        draft(db, pid, JAN)
    with pytest.raises(BusinessError, match="رقم رسمي"):
        s.delete_commission(cid)
    assert s.post(cid) == "EC-2026-00001"
    with pytest.raises(BusinessError, match="مرحّلة"):
        s.post(cid)
    for action in (s.cancel_commission, s.delete_commission):
        with pytest.raises(BusinessError, match="الغي ترحيلها"):
            action(cid)
    s.unpost(cid)
    with pytest.raises(BusinessError, match="مش مرحّلة"):
        s.unpost(cid)
    s.cancel_commission(cid, version(db, cid))
    assert s.get_commission(cid)["status"] == "cancelled"
    for action in (s.post, s.unpost, s.cancel_commission, s.delete_commission, s.refresh_draft):
        with pytest.raises(BusinessError, match="ملغية|مش مرحّلة"):
            action(cid)
    fresh = draft(db, pid, JAN)                                                            # الفترة فضيت
    assert s.post(fresh) == "EC-2026-00002"                                                # والرقم القديم مابيرجعش
    assert [a["action"] for a in db.fetch_all("SELECT action FROM sec.audit_log WHERE entity = 'sales.engineer_commissions' "
                                              "AND entity_id = %s ORDER BY id", [str(cid)])] == \
           ["create", "post", "unpost", "post", "unpost", "update"]


def test_draft_without_a_number_is_deleted_with_its_differences(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    cid = draft(db, pid, FEB)
    with pytest.raises(BusinessError, match="امسحها"):
        s.cancel_commission(cid)
    s.delete_commission(cid, version(db, cid))
    assert s.get_commission(cid) is None
    assert one(db, "SELECT count(*) FROM sales.engineer_commission_adjustments") == 0
    with pytest.raises(BusinessError, match="مش موجودة"):
        s.delete_commission(cid)


def test_source_of_a_posted_difference_is_not_unposted(job):
    db, pid = job["db"], job["pid"]
    jan = paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    feb = paid(db, pid, FEB)
    with pytest.raises(BusinessError, match="EC-2026-00002"):
        service(db).unpost(jan)
    service(db).unpost(feb)
    service(db).unpost(jan)
    assert left(db) == {job["eng"]: 0}


def test_stopped_engineer_can_still_be_unposted(job):
    db, pid = job["db"], job["pid"]
    cid, later = paid(db, pid, JAN), draft(db, pid, FEB)
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [job["eng"]])
    with pytest.raises(BusinessError, match="موقوف"):
        service(db).post(later)
    service(db).unpost(cid)
    assert left(db) == {job["eng"]: 0}


def test_closed_year_is_refused(job):
    db, pid = job["db"], job["pid"]
    cid = paid(db, pid, JAN, commission_date=D(2025, 12, 31))
    raw_close_year(db, "2025")
    assert service(db).get_commission(cid)["year_status"] == "closed"
    with pytest.raises(BusinessError, match="مقفولة"):
        service(db).unpost(cid)


# ---- الأجهزة ---------------------------------------------------------------------------------------
def test_old_version_is_refused_in_every_action(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    cid = draft(db, pid, JAN)
    old = version(db, cid)
    s.refresh_draft(cid)
    for action in (s.post, s.delete_commission, s.refresh_draft):
        with pytest.raises(ConcurrentEditError):
            action(cid, old)
    s.post(cid)
    with pytest.raises(ConcurrentEditError):
        s.unpost(cid, old)
    s.unpost(cid)
    with pytest.raises(ConcurrentEditError):
        s.cancel_commission(cid, old)


def test_two_devices_post_the_same_draft_at_once(job, device2):
    db, pid = job["db"], job["pid"]
    cid = draft(db, pid, JAN)
    v = version(db, cid)
    out = at_once(lambda: service(db).post(cid, v), lambda: service(device2).post(cid, v))
    assert sorted(type(x).__name__ for x in out) == ["ConcurrentEditError", "str"], out
    assert one(db, "SELECT count(*) FROM acc.journal_entries WHERE source_type = %s", DOC) == 1
    assert left(db) == {job["eng"]: 15000}


def test_two_devices_post_two_drafts_with_the_same_difference_at_once(job, device2):
    db, pid = job["db"], job["pid"]
    paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    feb, mar = draft(db, pid, FEB), draft(db, pid, MAR)
    out = at_once(lambda: service(db).post(feb), lambda: service(device2).post(mar))
    assert sorted(type(x).__name__ for x in out) == ["FiguresChanged", "str"], out
    assert left(db) == {job["eng"]: 13500}                                                 # الفرق اتخصم مرة واحدة


def test_changing_the_engineer_while_posting(job, device2):
    """الأمر بيتنقل لمهندس تاني ولسه ماخلّصش ← الترحيل بيستنى ويتنبّه، ومحدش ياخد نسبة غيره."""
    db, pid = job["db"], job["pid"]
    cid = draft(db, pid, JAN)
    new = engineer(db, "محمد سعيد")
    error = while_open(db, lambda tx: tx.execute("UPDATE acc.projects SET engineer_id = %s WHERE id = %s", [new, pid]),
                       lambda: service(device2).post(cid))
    assert isinstance(error, BusinessError) and "اتغيّر" in str(error)
    assert left(db) == {job["eng"]: 0, new: 0}
    service(db).refresh_draft(cid)
    # والعكس: الترحيل ماشي ولسه ماخلّصش ← التغيير بيستنى، والمترحّل يفضل على صاحبه
    assert while_open(db, lambda tx: service(db)._post_saved(tx, cid, None),
                      lambda: device2.execute("UPDATE acc.projects SET engineer_id = %s WHERE id = %s", [job["eng"], pid])) is None
    assert left(db) == {job["eng"]: 0, new: 15000}


def test_renaming_the_old_engineer_while_posting_does_not_deadlock(job, device2):
    """فرق على المهندس القديم: التاني بيغيّر اسمه (المهندس ← أوامره) في نفس لحظة الترحيل ← واحد يستنى التاني وبس."""
    db, pid, old = job["db"], job["pid"], job["eng"]
    order(job, "A-2", old)
    paid(db, pid, JAN)
    db.execute("UPDATE acc.projects SET engineer_id = %s WHERE id = %s", [engineer(db, "محمد سعيد"), pid])
    sale(job, pid, "2026-01-25", -50000)
    cid = draft(db, pid, FEB)

    def rename(tx):
        tx.execute("SELECT 1 FROM party.sales_engineers WHERE id = %s FOR UPDATE", [old])
        moving.start()
        moving.join(0.7)
        assert moving.is_alive()                                                           # واقف على المهندس من غير ما يمسك الأمر
        tx.execute("UPDATE acc.projects SET notes = 'x' WHERE id = %s", [pid])

    out = []
    moving = threading.Thread(target=lambda: out.append(at_once(lambda: service(device2).post(cid))[0]))
    with db.atomic() as tx:
        rename(tx)
    moving.join(15)
    assert out == ["EC-2026-00002"]


# ---- القايمة والاختيارات ------------------------------------------------------------------------------
def test_list_filters_and_pages(job):
    db, pid, e = job["db"], job["pid"], job["eng"]
    s = service(db)
    other = engineer(db, "محمد سعيد")
    b = order(job, "B-7", other)
    jan = paid(db, pid, JAN, commission_date=D(2026, 2, 1))
    feb = draft(db, pid, FEB, commission_date=D(2026, 3, 1))
    gone = paid(db, b, JAN, commission_date=D(2026, 4, 1))
    s.unpost(gone)
    s.cancel_commission(gone)
    ids = lambda *a, **k: [r["id"] for r in s.list_commissions(*a, **k)]  # noqa: E731
    assert ids(None, None) == [gone, feb, jan]                                             # الأحدث الأول
    assert ids(D(2026, 2, 1), D(2026, 3, 1)) == [feb, jan]
    assert [ids(None, None, st) for st in ("draft", "posted", "cancelled")] == [[feb], [jan], [gone]]
    for word, found in (("EC-2026-00001", [jan]), ("ec-2026-00001", [jan]), ("احمد", [feb, jan]), ("B-7", [gone]),
                        (f"ENG-00{1}", [feb, jan]), ("%", []), ("مسودة 2", [feb])):
        assert ids(None, None, "all", word) == found, word
    assert (ids(None, None, page=1, page_size=2), ids(None, None, page=2, page_size=2)) == ([gone, feb], [jan])
    assert ids(None, None, project_id=pid) == [feb, jan]
    assert s.count_commissions(None, None) == {"total": 3, "draft": 1, "posted": 1, "cancelled": 1, "posted_amount": 15000}
    row = s.list_commissions(None, None)[2]
    assert (row["label"], row["engineer_name"], row["project_code"], row["total_amount"]) == ("EC-2026-00001", "أحمد علي", "A-1", 15000)
    assert e and "" == ("".join(k for k in ("status", "date_from", "date_to", "percent", "basis", "adjustment_amount") if k not in row))


def test_choices_hide_cancelled_orders_only(job):
    db, pid, e = job["db"], job["pid"], job["eng"]
    s = service(db)
    order(job, "B-1", e, status="cancelled")
    order(job, "B-2", e, 0)
    closed = order(job, "B-3", e, status="closed")
    order(job, "B-4")
    stopped = engineer(db, "موقوف", is_active=False)
    paid(db, pid, JAN)
    draft(db, pid, FEB)
    assert [(r["id"], r["is_active"], r["orders"]) for r in s.engineers()] == [(e, True, 3), (stopped, False, 0)]
    rows = {r["code"]: r for r in s.orders(e)}
    assert set(rows) == {"A-1", "B-2", "B-3"}
    assert (rows["A-1"]["paid_to"], rows["B-3"]["paid_to"], rows["B-2"]["percent"]) == (FEB[1], None, 0)
    today = dt.date(2026, 6, 15)
    assert s.next_period(pid, today) == (D(2026, 3, 1), D(2026, 5, 31))                    # من بعد آخر فترة لآخر الشهر اللي فات
    assert s.next_period(closed, today) == (D(2025, 1, 1), D(2026, 5, 31))                 # أول مرة ← أول السنة المفتوحة
    assert s.next_period(pid, D(2026, 3, 5)) == (D(2026, 3, 1), D(2026, 3, 31))            # مفيش شهر كامل لسه


def test_side_figures(job):
    """ربح الأمر من أوله (للعلم بس) · القيد قبل الترحيل · الرصيد قبل وبعد."""
    db, pid, e = job["db"], job["pid"], job["eng"]
    s = service(db)
    sale(job, pid, "2025-11-05", 7000)
    cid = paid(db, pid, JAN)
    sale(job, pid, "2026-02-10", 1000)
    r = s.calculate(pid, *FEB)
    assert (r["order_revenue"], r["order_cost"], r["order_profit"]) == (508000, 380000, 128000)
    assert s.order_figures(pid, JAN[1]) == {"order_revenue": 507000, "order_cost": 380000, "order_profit": 127000}
    payable = default(db, "eng_payable")
    assert [(x["account_code"], x["engineer_name"], x["project_code"], x["debit"], x["credit"]) for x in s.preview(r)] == [
        (default(db, "eng_commission")["code"], None, "A-1", 30, 0), (payable["code"], "أحمد علي", "A-1", 0, 30)]
    assert s.preview(s.calculate(pid, *MAR)) == []
    assert s.balances([e]) == {e: 15000}
    assert [(x["debit"], x["credit"]) for x in s.entry_lines(cid)] == [(15000, 0), (0, 15000)]


def test_permissions(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    cid, ready = paid(db, pid, JAN), draft(db, pid, FEB)

    def only(*actions):
        SESSION.start({"id": 1}, {f"{s.PERM}.{a}" for a in actions})

    only("view", "create", "edit", "save", "export")
    for action in (lambda: s.post(ready), lambda: s.unpost(cid), lambda: s.delete_commission(ready), lambda: s.cancel_commission(cid),
                   lambda: s.save_draft(ready, s.get_commission(ready), post=True)):
        with pytest.raises(PermissionDenied):
            action()
    only("view", "post")                                                                   # الترحيل لوحده مايلغيش
    s.post(ready)
    with pytest.raises(PermissionDenied):
        s.unpost(ready)
    only("unpost")
    s.unpost(ready)
    for action in (lambda: s.list_commissions(None, None), lambda: s.engineers(), lambda: s.orders(job["eng"]),
                   lambda: s.get_commission(cid)):
        with pytest.raises(PermissionDenied):
            action()


# ---- أثرها في الدفاتر -----------------------------------------------------------------------------------
def test_statement_and_ledger_show_the_commission(job):
    db, pid, e = job["db"], job["pid"], job["eng"]
    paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    paid(db, pid, FEB)
    start, end = D(2026, 1, 1), D(2026, 12, 31)
    res = StatementService(db).statement("engineer", e, start, end)
    assert (res["debit"], res["credit"], res["end"]) == (1500, 15000, -13500)
    assert GeneralLedgerService(db).statement(date_from=start, date_to=end, party_kind="engineer", party_id=e)["end"] == -13500
    totals = SalesEngineerService(db).overview()["totals"]
    assert (totals["due"], totals["paid"], totals["left"]) == (13500, 0, 13500)            # السالب خصم من المستحق مش مدفوع
