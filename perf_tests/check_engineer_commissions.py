"""حساب نسبة المهندس على المليون مستند: نفس أرقام تقرير الربحية؟ وبقد إيه؟

كله (0075–0077 ومهندسين وهميين على الأوامر وحركات صرف) جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار زي ما هي.
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_commissions.py
"""
from __future__ import annotations

import sys
import time
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

ENGINEERS, COMPARED, HISTORY, SAVES = 50, 1000, 12, 30
YEAR = (date(2026, 1, 1), date(2026, 12, 31))
MONTHS = [(date(2026, m, 1), date(2026, m, last)) for m, last in zip(range(1, 13), (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31))]


def show(label: str, times: list[float]) -> None:
    again = sorted(times[1:])
    print(f"  {label:38} أول مرة {times[0]:6.0f} · التكرار {median(again):6.1f} · الأبطأ {again[-1]:6.0f} مللي ({len(times)} مرة)", flush=True)


def main() -> None:
    began = time.perf_counter()
    common.banner()
    from app.security.session import SESSION
    from app.services.engineer_commission_service import EngineerCommissionService
    from app.services.project_profitability_service import ProjectProfitabilityService

    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())              # (من غير ``login_admin``: بيكتب صلاحيات في القاعدة)
    version = db.fetch_value("SELECT max(version) FROM core.schema_migrations")
    wrong = []

    def timed(action):
        start = time.perf_counter()
        got = action()
        return got, (time.perf_counter() - start) * 1000

    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '120s'; SET LOCAL lock_timeout = '3s'; "
                        "SET LOCAL idle_in_transaction_session_timeout = '10min'")
            for name in ("0075_sales_engineers", "0076_project_engineer", "0077_engineer_commissions"):
                if int(name[:4]) > version:
                    start = time.perf_counter()
                    cur.execute((HERE.parent / f"app/database/migrations/{name}.sql").read_text(encoding="utf-8"))
                    print(f"  سكريبت {name}: {time.perf_counter() - start:.2f} ث", flush=True)
            cur.execute("INSERT INTO party.sales_engineers (seq, name_ar) SELECT (SELECT coalesce(max(seq), 0) FROM party.sales_engineers) "
                        "+ n, 'مهندس وهمي ' || n FROM generate_series(1, %s) n", [ENGINEERS])
            ids = [r["id"] for r in cur.execute("SELECT id FROM party.sales_engineers WHERE name_ar LIKE 'مهندس وهمي %' ORDER BY id").fetchall()]
            cur.execute("UPDATE acc.projects SET engineer_id = (%s::int[])[1 + id %% %s], commission_percent = 1 + (id %% 900) / 100.0, "
                        "commission_basis = CASE WHEN id %% 2 = 0 THEN 'revenue' ELSE 'profit' END WHERE status <> 'cancelled'",
                        [ids, ENGINEERS])
            cur.execute("ANALYZE acc.projects, party.sales_engineers")
            service = EngineerCommissionService(db)

            # 1) الأرقام: التقرير بيتحسب مرة واحدة لكل الأوامر، والنسبة لكل أمر لوحده.
            report, took = timed(lambda: ProjectProfitabilityService(db).report(*YEAR))
            rows = {r["id"]: r for r in report["rows"]}
            info = {r["id"]: r for r in cur.execute(
                "SELECT p.id, p.status, p.commission_percent AS percent, p.commission_basis AS basis, count(l.id) AS lines "
                "FROM acc.projects p JOIN acc.journal_lines l ON l.project_id = p.id WHERE p.id = ANY(%s) GROUP BY p.id",
                [list(rows)]).fetchall()}
            usable = sorted((i for i in rows if info[i]["status"] != "cancelled"), key=lambda i: (-info[i]["lines"], i))
            losing = [i for i in usable if rows[i]["profit"] < 0]
            step = max(1, len(usable) // COMPARED)
            picked = list(dict.fromkeys(usable[:20] + losing[:200] + usable[::step]))[:COMPARED + 220]
            times = []
            for pid in picked:
                got, ms = timed(lambda: service.calculate(pid, *YEAR))
                times.append(ms)
                r, p = rows[pid], info[pid]
                base = r["revenue"] if p["basis"] == "revenue" else max(r["profit"], Decimal(0))
                expected = (base * p["percent"] / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if (got["revenue"], got["cost"], got["profit"], got["total_amount"]) != (r["revenue"], r["cost"], r["profit"], expected):
                    wrong.append(pid)
            print(f"\nالأرقام: {len(picked):,} أمر من {len(usable):,} (منهم {sum(1 for i in picked if i in set(losing))} خسران) ← "
                  f"{'كلها = تقرير الربحية ✅' if not wrong else f'❌ {len(wrong)} مختلف'} · التقرير كله {took / 1000:.1f} ث")
            show("حساب أمر واحد (سنة)", times)

            # 2) أكبر أمر، وأمر عليه 12 فترة مترحّلة بفروق (أوحش حالة للحساب).
            big = usable[0]
            print(f"\nأكبر أمر ({info[big]['lines']:,} سطر):")
            show("حساب السنة", [timed(lambda: service.calculate(big, *YEAR))[1] for _ in range(11)])
            for m in MONTHS[:HISTORY - 1]:
                service.save_draft(None, {"project_id": big, "date_from": m[0], "date_to": m[1], "commission_date": YEAR[1]})
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE; SET CONSTRAINTS ALL DEFERRED")
            # ترحيل من غير قيود (القياس على الحساب بس، والكل بيرجع قبل فحص آخر الـ transaction).
            cur.execute("UPDATE sales.engineer_commissions SET status = 'posted' WHERE project_id = %s", [big])
            cur.execute("UPDATE acc.projects SET commission_basis = 'revenue', commission_percent = 3, status = 'open' WHERE id = %s", [big])
            got, first = timed(lambda: service.calculate(big, *MONTHS[-1]))
            if got["adjustments"]:                                 # مفيش حركة متأخرة ← مفيش فرق
                wrong.append("فرق من غير حركة متأخرة")
            center = cur.execute("SELECT cost_center_id AS id FROM acc.projects WHERE id = %s", [big]).fetchone()["id"]
            entry = cur.execute("INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) SELECT %s, id, 'متأخرة' "
                                "FROM core.fiscal_years WHERE %s BETWEEN start_date AND end_date RETURNING id",
                                [MONTHS[4][0], MONTHS[4][0]]).fetchone()["id"]
            cur.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, project_id, cost_center_id) VALUES "
                        "(%s, 1, (SELECT id FROM acc.accounts WHERE code = '4101'), 0, 100000, %s, %s), "
                        "(%s, 2, (SELECT id FROM acc.accounts WHERE code = '110101'), 100000, 0, NULL, NULL)", [entry, big, center, entry])
            cur.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [entry])
            times = []
            for _ in range(11):
                got, ms = timed(lambda: service.calculate(big, *MONTHS[-1]))
                times.append(ms)
            show(f"شهر جديد بعد {HISTORY - 1} شهر مترحّلين", [first, *times])
            if [a["date_from"] for a in got["adjustments"]] != [MONTHS[4][0]]:
                wrong.append("فرق الحركة المتأخرة")
            print(f"  فروق الحركات المتأخرة: {[(str(a['date_from']), str(a['amount'])) for a in got['adjustments']]}")

            # 3) حفظ المسودة كامل (أقفال وحساب وسجل تعديلات).
            others = [i for i in usable[20:] if i != big][:SAVES]
            show("حفظ مسودة", [timed(lambda: service.save_draft(None, {
                "project_id": pid, "date_from": YEAR[0], "date_to": YEAR[1], "commission_date": YEAR[1]}))[1] for pid in others])
            raise Rollback
    except Rollback:
        pass
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    print("\nرجعت زي ما كانت" if version >= 77 or db.fetch_value("SELECT to_regclass('sales.engineer_commissions')") is None
          else "\n⚠️ الجدول لسه موجود")
    print("كل الأرقام متطابقة ✅" if not wrong else f"⚠️ مختلف: {wrong[:20]}", f"· الوقت كله {time.perf_counter() - began:.0f} ث")


if __name__ == "__main__":
    main()
