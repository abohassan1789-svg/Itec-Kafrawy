"""المهندس في دفتر الأستاذ وكشف الحساب وكشف الخزينة والبنك على المليون مستند: نفس الأرقام؟ وبقد إيه؟

الكود القديم (``BASE``) والجديد ورا بعض على نفس البيانات: مرة واحدة لكل حالة من غير أي حركة على مهندسين (الأرقام)، وبعدها
بحركات وهمية عليهم (الأرقام والوقت — حالات ``ONCE`` التقيلة أرقامها في المرة الأولى بس، عشان القياس مايطوّلش).
كله (0075 و0076 والحركات) جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار زي ما هي.
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_statements.py
"""
from __future__ import annotations

import subprocess
import sys
import time
import types
from datetime import date
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

BASE = "288b13b"                                   # آخر نسخة قبل المهندس في الكشوف
ENGINEERS, ACCRUALS, PAYMENTS, ROUNDS = 500, 10_000, 2000, 2
TWO, YEAR = (date(2026, 11, 1), date(2026, 12, 31)), (date(2026, 1, 1), date(2026, 12, 31))
PARTY = ("party", "party_kind", "party_kind_name")
ONCE = ("صفحة 40", "الكل سنة")


def before(rel: str, name: str):
    """الكلاس زي ما كان في ``BASE``، متحمّل في الذاكرة."""
    source = subprocess.run(["git", "show", f"{BASE}:{rel}"], cwd=common.ROOT, capture_output=True, check=True).stdout
    module = types.ModuleType("before_" + Path(rel).stem)
    sys.modules[module.__name__] = module
    exec(compile(source.decode("utf-8"), "before:" + rel, "exec"), module.__dict__)
    return getattr(module, name)


def timed(action, rounds: int = ROUNDS):
    runs = []
    for _ in range(rounds + 1):
        start = time.perf_counter()
        got = action()
        runs.append((time.perf_counter() - start) * 1000)
    return got, runs[0], median(runs[1:] or runs)


def without_party(result: dict, entries: set) -> dict:
    """النتيجة من غير خانة الطرف في قيود المهندسين (الفرق الوحيد المسموح)."""
    return {**result, "rows": [{k: v for k, v in r.items() if k not in PARTY} if r.get("entry_id") in entries else r
                               for r in result["rows"]]}


def add_moves(cur) -> tuple[set, list[int]]:
    """مهندسين وهميين عليهم استحقاق (قيد بسطرين لكل نسبة زي الحقيقي)، وسداد من الخزنة والبنك في آخر شهرين."""
    account = lambda sql: cur.execute(sql).fetchone()["id"]  # noqa: E731
    due = account("SELECT account_id AS id FROM acc.default_accounts WHERE key = 'eng_payable'")
    cost = account("SELECT account_id AS id FROM acc.default_accounts WHERE key = 'eng_commission'")
    center = account("SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY id LIMIT 1")
    cash = account("SELECT account_id AS id FROM cash.treasuries ORDER BY id LIMIT 1")
    bank = account("SELECT account_id AS id FROM cash.bank_accounts ORDER BY id LIMIT 1")
    cur.execute("INSERT INTO party.sales_engineers (seq, name_ar) SELECT (SELECT coalesce(max(seq), 0) FROM party.sales_engineers) + n, "
                "'مهندس وهمي ' || n FROM generate_series(1, %s) n", [ENGINEERS])
    ids = [r["id"] for r in cur.execute("SELECT id FROM party.sales_engineers WHERE name_ar LIKE 'مهندس وهمي %' ORDER BY seq").fetchall()]
    entries = [r["id"] for r in cur.execute(
        "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) SELECT '2026-11-01'::date + n %% 55, "
        "(SELECT id FROM core.fiscal_years WHERE '2026-11-01' BETWEEN start_date AND end_date), 'حركة قياس' "
        "FROM generate_series(1, %s) n RETURNING id", [ACCRUALS + PAYMENTS]).fetchall()]
    line = ("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, engineer_id, cost_center_id) "
            "SELECT * FROM unnest(%s::int[], %s::int[], %s::int[], %s::numeric[], %s::numeric[], %s::int[], %s::int[])")
    rows = []
    for k, e in enumerate(entries[:ACCRUALS]):
        rows += [(e, 1, cost, 10 + k % 9, 0, None, center), (e, 2, due, 0, 10 + k % 9, ids[k % ENGINEERS], None)]
    for k, e in enumerate(entries[ACCRUALS:]):
        rows += [(e, 1, bank if k % 2 else cash, 0, 5 + k % 9, None, None),
                 (e, 2, due, 5 + k % 9, 0, ids[k % ENGINEERS], None)]
    cur.execute(line, [list(c) for c in zip(*rows)])
    cur.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = ANY(%s)", [entries])
    cur.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [ids[1]])
    cur.execute("ANALYZE acc.journal_lines, party.sales_engineers")
    return set(entries), ids


def main() -> None:
    common.banner()
    from app.database.db import Tx
    from app.repositories.sales_engineer_repository import SalesEngineerRepository
    from app.security.session import SESSION
    from app.services.bank_statement_service import BankStatementService
    from app.services.general_ledger_service import GeneralLedgerService
    from app.services.statement_service import StatementService
    from app.services.treasury_statement_service import TreasuryStatementService

    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())              # (من غير ``login_admin``: بيكتب صلاحيات في القاعدة)
    real = Tx.execute                             # جوه transaction مفتوحة ماينفعش يتغيّر مستوى العزل
    Tx.execute = lambda self, q, p=None: 0 if str(q).startswith("SET TRANSACTION") else real(self, q, p)
    cash_repo = before("app/repositories/cash_statement_repository.py", "CashStatementRepository")
    old = {"دفتر": GeneralLedgerService(db, before("app/repositories/general_ledger_repository.py", "GeneralLedgerRepository")(db)),
           "كشف": StatementService(db, before("app/repositories/statement_repository.py", "StatementRepository")(db)),
           "خزينة": TreasuryStatementService(db, cash_repo("treasury", db)), "بنك": BankStatementService(db, cash_repo("bank", db))}
    new = {"دفتر": GeneralLedgerService(db), "كشف": StatementService(db), "خزينة": TreasuryStatementService(db),
           "بنك": BankStatementService(db)}
    client = db.fetch_one("SELECT c.id, c.name_ar AS name FROM sales.sales_invoices s JOIN party.customers c ON c.id = s.customer_id "
                          "WHERE NOT c.is_system GROUP BY 1, 2 ORDER BY count(*) DESC, 1 LIMIT 1")
    supplier = db.fetch_value("SELECT supplier_id FROM purch.purchase_invoices GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1")
    cash = db.fetch_value("SELECT account_id FROM cash.treasuries ORDER BY id LIMIT 1")
    two, year = dict(date_from=TWO[0], date_to=TWO[1]), dict(date_from=YEAR[0], date_to=YEAR[1])
    word = client["name"][:12]
    cases = {
        "دفتر الأستاذ · كل الدليل شهرين": ("دفتر", (), two),
        "دفتر الأستاذ · صفحة 40": ("دفتر", (), {**two, "page": 40}),
        "دفتر الأستاذ · حساب الخزنة سنة": ("دفتر", (), {**year, "account_ids": [cash]}),
        "دفتر الأستاذ · عميل سنة": ("دفتر", (), {**year, "party_kind": "customer", "party_id": client["id"]}),
        "دفتر الأستاذ · بحث باسم عميل": ("دفتر", (), {**two, "search": word}),
        "كشف الحساب · عميل سنة": ("كشف", ("customer", client["id"], *YEAR), {}),
        "كشف الحساب · مورد سنة": ("كشف", ("supplier", supplier, *YEAR), {}),
        "كشف الحساب · حساب الخزنة شهرين": ("كشف", ("account", cash, *TWO), {}),
        "كشف الخزينة · الكل شهرين": ("خزينة", (None, *TWO), {}),
        "كشف الخزينة · الكل سنة": ("خزينة", (None, *YEAR), {}),
        "كشف الخزينة · بحث باسم عميل": ("خزينة", (None, *TWO), {"search": word}),
        "كشف البنك · الكل شهرين": ("بنك", (None, *TWO), {}),
        "كشف البنك · الكل سنة": ("بنك", (None, *YEAR), {}),
    }
    wrong = []

    def compare(entries: set) -> None:
        rounds = ROUNDS if entries else 0
        for label, (which, args, kw) in cases.items():
            if rounds and label.endswith(ONCE):
                continue
            if rounds:
                new[which].statement(*args, **kw)              # تسخين: البيانات في الذاكرة للاتنين
            a, first_a, again_a = timed(lambda: old[which].statement(*args, **kw), rounds)
            b, first_b, again_b = timed(lambda: new[which].statement(*args, **kw), rounds)
            same = without_party(a, entries) == without_party(b, entries)
            if not same:
                wrong.append(label)
            print(f"  {'✅' if same else '❌'} {label:32} قبل {first_a:5.0f} · {again_a:5.0f}  ← بعد {first_b:5.0f} · {again_b:5.0f} "
                  f"مللي · {b['lines']:,} حركة", flush=True)

    version = db.fetch_value("SELECT max(version) FROM core.schema_migrations")
    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '120s'; SET LOCAL lock_timeout = '3s'; "
                        "SET LOCAL idle_in_transaction_session_timeout = '10min'")
            for name in ("0075_sales_engineers", "0076_project_engineer"):
                if int(name[:4]) > version:
                    cur.execute((HERE.parent / f"app/database/migrations/{name}.sql").read_text(encoding="utf-8"))
            print("من غير حركات على مهندسين (أول مرة · التكرار):", flush=True)
            compare(set())
            entries, ids = add_moves(cur)
            print(f"بحركات على {ENGINEERS} مهندس ({2 * (ACCRUALS + PAYMENTS):,} سطر):", flush=True)
            compare(entries)
            balances = {r["id"]: r for r in SalesEngineerRepository(db).list_balances()}
            pick = ids[0]
            print("بالمهندس (أول مرة · التكرار):")
            for label, action in {
                "دفتر الأستاذ · مهندس شهرين": lambda: new["دفتر"].statement(**two, party_kind="engineer", party_id=pick),
                "دفتر الأستاذ · مهندس سنة": lambda: new["دفتر"].statement(**year, party_kind="engineer", party_id=pick),
                "دفتر الأستاذ · بحث «مهندس وهمي»": lambda: new["دفتر"].statement(**two, search="مهندس وهمي"),
                "كشف الحساب · مهندس سنة": lambda: new["كشف"].statement("engineer", pick, *YEAR),
                "كشف الخزينة · بحث «مهندس وهمي»": lambda: new["خزينة"].statement(None, *TWO, search="مهندس وهمي"),
                "كشف البنك · بحث «مهندس وهمي»": lambda: new["بنك"].statement(None, *TWO, search="مهندس وهمي"),
                "نافذة البحث (كل المهندسين)": lambda: new["دفتر"].parties("engineer"),
            }.items():
                got, first, again = timed(action)
                print(f"  {label:34} {first:5.0f} · {again:5.0f} مللي · {len(got) if isinstance(got, list) else got['lines']:,}", flush=True)
            for side in ("خزينة", "بنك"):
                rows = [r for r in new[side].statement(None, *TWO, page_size=None)["rows"] if r.get("entry_id") in entries]
                if len(rows) != PAYMENTS // 2 or {r["party_kind"] for r in rows} != {"engineer"}:
                    wrong.append(f"اسم المهندس في كشف ال{side}")
            due = [r for r in balances.values() if -r["left"] != new["كشف"].statement("engineer", r["id"], *YEAR)["end"]]
            ledger = [i for i in (*ids[:20], ids[-1])
                      if -balances[i]["left"] != new["دفتر"].statement(**year, party_kind="engineer", party_id=i)["end"]]
            print(f"رصيد الشاشة = كشف الحساب ({len(balances)} مهندس):", "✅" if not due else f"❌ {len(due)}",
                  "· = دفتر الأستاذ (21 مهندس):", "✅" if not ledger else f"❌ {ledger}")
            wrong += [1] * len(due) + ledger
            raise Rollback
    except Rollback:
        pass
    finally:
        Tx.execute = real
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    print("رجعت زي ما كانت" if version >= 75 or db.fetch_value("SELECT to_regclass('party.sales_engineers')") is None
          else "⚠️ الجدول لسه موجود")
    print("كل الأرقام متطابقة ✅" if not wrong else f"⚠️ مختلف: {wrong}")


if __name__ == "__main__":
    main()
