"""صرف نسب المهندسين وسدادهم من كذا جهاز في نفس اللحظة، على المليون مستند (12ب، المرحلة 13).

كل «جهاز» عملية لوحدها باتصالها، وكله بيتحفظ بجد ← على نسخة مؤقتة من قاعدة الاختبار بس (``perf_copy.py``):
    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_devices.py

1. جهازين على نفس الحاجة: نفس المسودة · نفس الفترة · نفس المهندس · سداد مع إلغاء صرف · نفس الخزنة وهي مش مكفية.
2. 1 و3 و10 و20 جهاز بيصرفوا ويسددوا مع بعض (كل جهاز بمهندسه، والخزنة واحدة).
3. الآخر: رصيد كل مهندس في شاشته = دفتر الأستاذ = المطابقة، ومفيش رقم متكرر ولا مستند بقيدين.
"""
from __future__ import annotations

import datetime as dt
import multiprocessing as mp
import sys
import time
from collections import Counter
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

DAY = dt.date(2026, 12, 16)
ROUNDS, EACH, DEVICES = 10, 6, (1, 3, 10, 20)
MONTHS = [(dt.date(2026, m, 1), dt.date(2026, m + 1, 1) - dt.timedelta(days=1)) for m in range(1, 12)]


def services(db):                                 # noqa: ANN001, ANN201
    from app.services.engineer_commission_service import EngineerCommissionService
    from app.services.engineer_payment_service import EngineerPaymentService
    return {"commission": EngineerCommissionService(db), "payment": EngineerPaymentService(db)}


def session(db) -> None:                          # noqa: ANN001
    from app.security.session import SESSION
    SESSION.start({**db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1"), "is_admin": True}, set())


def device(pipe) -> None:                         # noqa: ANN001
    """جهاز: بيستنى أوامر [(الخدمة، الدالة، args، kwargs)] وميعاد البداية، ويرجّع نتيجة كل واحد ووقته."""
    db = common.open_db()
    session(db)
    svc = services(db)
    pipe.send("ready")
    while (job := pipe.recv()) is not None:
        at, actions = job
        while time.time() < at:
            pass
        out = []
        for name, method, args, kwargs in actions:
            start = time.perf_counter()
            try:
                got = ("ok", getattr(svc[name], method)(*args, **kwargs))
            except Exception as exc:  # noqa: BLE001
                got = (type(exc).__name__, " ".join(str(exc).split())[:160])
            out.append((*got, (time.perf_counter() - start) * 1000))
        pipe.send(out)
    db.close()


class Office:
    """الأجهزة المفتوحة."""

    def __init__(self, count: int) -> None:
        self.pipes, self.jobs = [], []
        for _ in range(count):
            mine, his = mp.Pipe()
            job = mp.Process(target=device, args=(his,), daemon=True)
            job.start()
            self.pipes.append(mine)
            self.jobs.append(job)
        for n, _ in enumerate(self.pipes):
            self._get(n)

    def _get(self, n: int):                       # noqa: ANN202
        if not self.pipes[n].poll(120):
            sys.exit(f"وقف: جهاز {n + 1} علّق أكتر من دقيقتين.")
        return self.pipes[n].recv()

    def together(self, *work: list) -> list:
        at = time.time() + 0.03
        for pipe, actions in zip(self.pipes, work):
            pipe.send((at, actions))
        return [self._get(n) for n in range(len(work))]

    def close(self) -> None:
        for pipe, job in zip(self.pipes, self.jobs):
            pipe.send(None)
            job.join(10)


def main() -> int:                                # noqa: PLR0915
    if common.TEST_DB == "erp_perf_test":
        sys.exit("وقف: التجربة دي بتحفظ بجد ← شغّلها على نسخة (ITEC_PERF_DB=erp_perf_copy).")
    began = time.perf_counter()
    common.banner()
    db = common.open_db()
    common.need_version(db, 78)
    session(db)
    from app.services.control_reconciliation_service import ControlReconciliationService
    from app.services.sales_engineer_service import SalesEngineerService

    team, svc, wrong = SalesEngineerService(db), services(db), []
    tag = f"{dt.datetime.now():%H%M%S}"

    def engineer(name: str, opening: int) -> int:
        return team.save_engineer(None, {"name_ar": f"جهاز {tag} {name}", "phone": "", "address": "", "opening_amount": str(opening),
                                         "opening_side": "cr", "opening_date": dt.date(2026, 1, 1)})

    busiest = [r["project_id"] for r in db.fetch_all(
        "SELECT l.project_id, count(*) FROM acc.journal_lines l JOIN acc.projects p ON p.id = l.project_id WHERE p.status <> 'cancelled' "
        "AND NOT EXISTS (SELECT 1 FROM sales.engineer_commissions c WHERE c.project_id = p.id) GROUP BY 1 ORDER BY 2 DESC LIMIT %s",
        [ROUNDS * 4 + 2 + sum(DEVICES)])]
    orders = iter(busiest)

    def order(engineer_id: int) -> int:
        """أمر من الأوامر المليانة على المهندس، بنسبة 2% من الإيراد (الأمر اللي مش جاري بيتفتح)."""
        pid = next(orders)
        db.execute("UPDATE acc.projects SET engineer_id = %s, commission_percent = 2, commission_basis = 'revenue', status = 'open' "
                   "WHERE id = %s", [engineer_id, pid])
        return pid

    def month(pid: int, n: int) -> dict:
        return {"project_id": pid, "date_from": MONTHS[n][0], "date_to": MONTHS[n][1], "commission_date": DAY}

    def pay(engineer_id: int, amount, treasury: int) -> dict:  # noqa: ANN001
        return {"payment_date": DAY, "engineer_id": engineer_id, "source_kind": "treasury", "source_id": treasury, "amount": amount}

    def balance(treasury: int):                   # noqa: ANN202
        return svc["payment"].figures(pay(None, 1, treasury))["source_balance"]

    treasuries = db.fetch_all("SELECT t.id, t.name_ar, (SELECT count(*) FROM acc.journal_lines l WHERE l.account_id = t.account_id) AS lines "
                              "FROM cash.treasuries t WHERE t.is_active AND t.currency_code = 'EGP' ORDER BY 3 DESC")
    big = treasuries[0]["id"]
    print(f"الخزنة: {treasuries[0]['lines']:,} سطر · رصيدها {balance(big):,.2f}", flush=True)

    office = Office(2)

    def pairs(label: str, make, right) -> None:   # noqa: ANN001
        """``make`` بيجهّز شغل الجهازين، و``right(النتيجتين)`` = الحالة سليمة؟"""
        seen, times = Counter(), []
        for n in range(ROUNDS):
            jobs, check = make(n)
            a, b = (r[0] for r in office.together([jobs[0]], [jobs[1]]))
            times += [a[2], b[2]]
            seen[" + ".join(sorted((a[0], b[0])))] += 1
            if not (right(a, b) and check()):
                wrong.append((label, a, b))
        print(f"  {'❌' if any(w[0] == label for w in wrong) else '✅'} {label:44} {dict(seen)} · وسيط {median(times):.0f} · الأبطأ {max(times):.0f} مللي", flush=True)

    one = lambda a, b: (a[0] == "ok") + (b[0] == "ok") == 1  # noqa: E731
    both = lambda a, b: a[0] == b[0] == "ok"      # noqa: E731
    clean = lambda *names: lambda a, b: one(a, b) and {a[0], b[0]} <= {"ok", *names}  # noqa: E731

    print(f"\nجهازين في نفس اللحظة ({ROUNDS} مرة لكل حالة):")
    e1, e2 = engineer("أ", 0), engineer("ب", 0)
    p1, p2 = order(e1), order(e2)
    entries = "SELECT count(*) FROM acc.journal_entries WHERE source_type = %s AND source_id = %s AND status = 'posted'"

    def same_commission(n: int):                  # noqa: ANN202
        pid = order(e1)
        cid = svc["commission"].save_draft(None, month(pid, n % 11))
        v = svc["commission"].get_commission(cid)["row_version"]
        job = ("commission", "post", (cid, v), {})
        return (job, job), lambda: db.fetch_value(entries, ["engineer_commission", cid]) <= 1 \
            and svc["commission"].get_commission(cid)["status"] == "posted"

    pairs("ترحيل نفس مسودة الصرف", same_commission, clean("ConcurrentEditError"))

    def same_period(n: int):                      # noqa: ANN202
        pid = order(e2)
        job = ("commission", "save_draft", (None, month(pid, n % 11)), {"post": True})
        return (job, job), lambda: db.fetch_value("SELECT count(*) FROM sales.engineer_commissions WHERE project_id = %s", [pid]) == 1

    pairs("صرف نفس الأمر ونفس الفترة", same_period, clean("BusinessError"))

    def two_orders(n: int):                       # noqa: ANN202
        if n >= 11:                               # السنة خلصت على الأمرين ← نلغي حركة ونصرفها تاني
            for pid in (p1, p2):
                row = db.fetch_one("SELECT id, row_version FROM sales.engineer_commissions WHERE project_id = %s AND date_from = %s AND status <> 'cancelled'",
                                   [pid, MONTHS[21 - n][0]])
                svc["commission"].unpost(row["id"])
                svc["commission"].cancel_commission(row["id"])
        at = n if n < 11 else 21 - n
        return [("commission", "save_draft", (None, month(pid, at)), {"post": True}) for pid in (p1, p2)], lambda: True

    pairs("صرف أمرين مختلفين (الاتنين يعدّوا)", two_orders, both)

    e3 = engineer("ج", 10_000_000)

    def same_payment(n: int):                     # noqa: ANN202
        pid = svc["payment"].save_payment(None, pay(e3, 100 + n, big))
        v = svc["payment"].get_payment(pid)["row_version"]
        job = ("payment", "post", (pid, v), {"accepted": svc["payment"].figures(pay(e3, 100 + n, big), pid)})
        return (job, job), lambda: db.fetch_value(entries, ["engineer_payment", pid]) == 1

    pairs("ترحيل نفس مسودة السداد", same_payment, clean("ConcurrentEditError"))

    def same_engineer(n: int):                    # noqa: ANN202
        """له 1,000، وكل جهاز شايفها كاملة وبيدفع 700."""
        eng = engineer(f"مشترك {n}", 1000)
        seen = {**svc["payment"].figures(pay(eng, 700, big)), "short": 10 ** 12}
        job = ("payment", "save_payment", (None, pay(eng, 700, big)), {"post": True, "accepted": seen})
        return (job, job), lambda: owed(eng) == 300

    def owed(eng: int):                           # noqa: ANN202
        return db.fetch_value("SELECT coalesce(sum(l.credit - l.debit), 0) FROM acc.journal_lines l JOIN acc.journal_entries j "
                              "ON j.id = l.entry_id AND j.status = 'posted' WHERE l.engineer_id = %s", [eng])

    pairs("سداد نفس المهندس أكتر من حقه", same_engineer, clean("PaymentWarnings"))

    def pay_and_unpost(n: int):                   # noqa: ANN202
        """نسبة الأمر كلها بتتسدد والجهاز التاني بيلغي صرفها."""
        while True:
            eng = engineer(f"إلغاء {n} {time.perf_counter_ns()}", 0)
            cid = svc["commission"].save_draft(None, {**month(order(eng), 0), "date_to": DAY}, post=True)
            if owed(eng) > 0:
                break
        data = pay(eng, owed(eng), big)
        seen = {**svc["payment"].figures(data), "short": 10 ** 12}
        return (("payment", "save_payment", (None, data), {"post": True, "accepted": seen}), ("commission", "unpost", (cid,), {})), \
            lambda: owed(eng) == 0

    pairs("سداد مهندس وإلغاء صرفه", pay_and_unpost, clean("PaymentWarnings", "BusinessError"))

    small = db.fetch_one("SELECT id FROM cash.treasuries WHERE is_active AND currency_code = 'EGP' AND id <> %s ORDER BY id LIMIT 1", [big])
    if small:
        def fill(treasury: int):                  # noqa: ANN202
            """قيد يرجّع رصيد الخزنة 100,000."""
            need = 100_000 - balance(treasury)
            eid = db.fetch_value("INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, (SELECT id FROM "
                                 "core.fiscal_years WHERE %s BETWEEN start_date AND end_date), 'رصيد للتجربة') RETURNING id", [DAY, DAY])
            for n, (account, debit, credit) in enumerate((
                    ("(SELECT account_id FROM cash.treasuries WHERE id = %s)", max(need, 0), max(-need, 0)),
                    ("(SELECT account_id FROM acc.default_accounts WHERE key = 'opening' AND %s > 0)", max(-need, 0), max(need, 0))), 1):
                db.execute(f"INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit) VALUES (%s, %s, {account}, %s, %s)",
                           [eid, n, treasury, debit, credit])
            db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
            return balance(treasury)

        def same_treasury(_n: int):               # noqa: ANN202
            """كل جهاز بيدفع أكتر من نص اللي في الخزنة لمهندس مختلف."""
            have = balance(small["id"])
            if have < 1000:
                have = fill(small["id"])
            amount = round(have * 6 / 10, 2)
            jobs = [("payment", "save_payment", (None, pay(e, amount, small["id"])), {"post": True}) for e in rich]
            return jobs, lambda: balance(small["id"]) == have - amount

        rich = [engineer("غني 1", 10 ** 12), engineer("غني 2", 10 ** 12)]
        fill(small["id"])
        pairs("نفس الخزنة ومش مكفية الاتنين", same_treasury, clean("PaymentWarnings"))
    office.close()

    print(f"\nأجهزة كتير مع بعض (كل جهاز {EACH} حركة، والخزنة واحدة):")
    for count in DEVICES:
        office, crew = Office(count), []
        for n in range(count):
            eng = engineer(f"زحمة {count}-{n}", 1_000_000)
            crew.append((eng, order(eng)))
        seen = {**svc["payment"].figures(pay(e3, 1, big)), "short": 10 ** 12, "after": -10 ** 12}
        for label, jobs in (
                ("صرف", lambda e, p: [("commission", "save_draft", (None, month(p, m)), {"post": True}) for m in range(EACH)]),
                ("سداد", lambda e, p: [("payment", "save_payment", (None, pay(e, 10 + m, big)), {"post": True, "accepted": seen}) for m in range(EACH)])):
            start = time.perf_counter()
            results = [r for out in office.together(*[jobs(e, p) for e, p in crew]) for r in out]
            took, ms = time.perf_counter() - start, sorted(r[2] for r in results)
            bad = [r[:2] for r in results if r[0] != "ok"]
            wrong.extend((label, count, b) for b in bad)
            print(f"  {'✅' if not bad else '❌'} {count:2} جهاز · {label:5} وسيط {median(ms):5.0f} · 95% {ms[int(len(ms) * .95) - 1]:5.0f} · الأبطأ {ms[-1]:5.0f} مللي · "
                  f"{len(ms) / took:4.0f} في الثانية · فشل {len(bad)}", flush=True)
        office.close()

    # ---- الأرقام بعد الزحمة ----
    cards = {r["id"]: r["left"] for r in team.overview()["rows"]}
    ledger = {r["engineer_id"]: r["v"] for r in db.fetch_all(
        "SELECT l.engineer_id, sum(l.credit - l.debit) AS v FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id "
        "AND j.status = 'posted' WHERE l.engineer_id IS NOT NULL GROUP BY 1")}
    if any(cards[e] != ledger.get(e, 0) for e in cards):
        wrong.append("رصيد الشاشة غير دفتر الأستاذ")
    row = ControlReconciliationService(db).report(dt.date(2026, 12, 31), group="engineers")["rows"][0]
    if row["state"] != "ok" or row["ledger"] != sum(cards.values()):
        wrong.append(("المطابقة", row["state"], row["ledger"]))
    for table, no, doc in (("sales.engineer_commissions", "commission_no", "engineer_commission"), ("cash.engineer_payments", "payment_no", "engineer_payment")):
        r = db.fetch_one(f"""
            SELECT count(*) FILTER (WHERE status = 'posted') AS posted, count({no}) - count(DISTINCT {no}) AS twice,
                   count({no}) AS numbered, max(substring({no} from '\\d+$')::int) - min(substring({no} from '\\d+$')::int) + 1 AS span,
                   (SELECT count(*) FROM (SELECT 1 FROM acc.journal_entries WHERE source_type = %s GROUP BY source_id HAVING count(*) > 1) x) AS doubled
              FROM {table}""", [doc])
        if r["twice"] or r["doubled"] or r["span"] != r["numbered"]:
            wrong.append((table, dict(r)))
        print(f"  {table}: {r['posted']:,} مترحّل · أرقام متكررة {r['twice']} · ناقصة {r['span'] - r['numbered']} · مستند بقيدين {r['doubled']}")
    if db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type LIKE 'engineer%%' AND total_debit <> total_credit", []):
        wrong.append("قيد مش متوازن")
    print(f"\n{len(cards)} مهندس · الرصيد {row['ledger']:,.2f}")
    for w in wrong[:12]:
        print("   ❌", w)
    print("كله سليم ✅" if not wrong else f"⚠️ فيه {len(wrong)} مشكلة", f"· الوقت كله {time.perf_counter() - began:.0f} ث")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
