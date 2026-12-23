"""بند «نسبة مهندس المبيعات» في الربحية والداشبورد على المليون مستند: الأرقام والوقت قبل البند وبعده.

بيشتغل على الكود القديم (النسبة وسط «مصروف مباشر») والجديد (بند لوحدها)، والتانية بتقارن بالأولى:
    PYTHONUTF8=1 py -3.11 perf_tests/check_commission_in_profit.py before.json               # النسخة القديمة
    PYTHONUTF8=1 py -3.11 perf_tests/check_commission_in_profit.py after.json before.json    # الحالية

كله (0075–0077 ومهندسين وحركات صرف وقيود يدوي على 5302) جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار زي ما هي.
"""
from __future__ import annotations

import json
import sys
import time
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

ENGINEERS, ORDERS, ROUNDS = 50, 300, 7
YEAR = date(2026, 1, 1), date(2026, 12, 31)
JAN, FEB = (date(2026, 1, 1), date(2026, 1, 31)), (date(2026, 2, 1), date(2026, 2, 28))
TWO = date(2026, 11, 1), date(2026, 12, 31)
SAME = ("revenue", "cogs", "buy", "shared", "cost", "profit", "margin")      # البنود اللي ماينفعش تتغيّر


def main(out: str, before: str | None = None) -> None:
    common.banner()
    from app.printing.project_profitability import profitability_pdf
    from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
    from app.security.session import SESSION
    from app.services.company_service import CompanyService
    from app.services.engineer_commission_service import EngineerCommissionService
    from app.services.kpi_dashboard_service import KpiDashboardService, KpiFilters, KpiOrdersService
    from app.services.project_profitability_service import BUCKETS, ProjectProfitabilityService
    from app.ui.screens.project_profitability_screen import ProjectProfitabilityScreen

    print("الكود:", "الجديد (بند لوحده)" if "commission" in BUCKETS else "القديم (وسط المصروف المباشر)")
    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())

    @contextmanager
    def snapshot(self):                      # جوه transaction مفتوحة ماينفعش يتغيّر مستوى العزل
        with self.db.atomic() as tx:
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            yield tx

    KpiDashboardRepository.read_snapshot = snapshot
    numbers, times, wrong = {}, {}, []

    def measure(label, action):
        runs = []
        for _ in range(ROUNDS + 1):
            start = time.perf_counter()
            got = action()
            runs.append((time.perf_counter() - start) * 1000)
        times[label] = runs[0], median(runs[1:])
        return got

    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '120s'; SET LOCAL lock_timeout = '3s'; "
                        "SET LOCAL idle_in_transaction_session_timeout = '10min'")
            version = cur.execute("SELECT max(version) AS v FROM core.schema_migrations").fetchone()["v"]
            for name in ("0075_sales_engineers", "0076_project_engineer", "0077_engineer_commissions"):
                if int(name[:4]) > version:
                    cur.execute((HERE.parent / f"app/database/migrations/{name}.sql").read_text(encoding="utf-8"))
            cur.execute("INSERT INTO party.sales_engineers (seq, name_ar) SELECT (SELECT coalesce(max(seq), 0) FROM party.sales_engineers) "
                        "+ n, 'مهندس وهمي ' || n FROM generate_series(1, %s) n", [ENGINEERS])
            ids = [r["id"] for r in cur.execute("SELECT id FROM party.sales_engineers WHERE name_ar LIKE 'مهندس وهمي %' ORDER BY id").fetchall()]
            cur.execute("UPDATE acc.projects SET engineer_id = (%s::int[])[1 + id %% %s], commission_percent = 2, commission_basis = "
                        "'revenue', status = CASE status WHEN 'cancelled' THEN 'open' ELSE status END", [ids, ENGINEERS])
            orders = cur.execute(
                "SELECT p.id, p.engineer_id, p.cost_center_id, count(*) FROM acc.journal_lines l JOIN acc.projects p ON p.id = l.project_id "
                "WHERE p.status = 'open' GROUP BY 1 ORDER BY 4 DESC, 1 LIMIT %s", [ORDERS]).fetchall()

            def entry(day, text, lines):
                eid = cur.execute("INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) SELECT %s, id, %s FROM "
                                  "core.fiscal_years WHERE %s BETWEEN start_date AND end_date RETURNING id", [day, text, day]).fetchone()["id"]
                for n, (code, debit, credit, order) in enumerate(lines, 1):
                    cur.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, project_id, cost_center_id) "
                                "VALUES (%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), %s, %s, %s, %s)",
                                [eid, n, code, debit, credit, order["id"] if order else None, order["cost_center_id"] if order else None])
                cur.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])

            service, negative, two = EngineerCommissionService(db), 0, 0
            for n, order in enumerate(orders):
                periods = (JAN, FEB) if n % 3 == 0 else (YEAR,)
                for i, period in enumerate(periods):
                    if i:                                  # مرتجع متأخر كبير ← فرق بالسالب، ونصهم على مهندسه القديم
                        entry(JAN[1], "مرتجع متأخر", [("42", 5_000_000, 0, order), ("110101", 0, 5_000_000, None)])
                        if n % 2:
                            cur.execute("UPDATE acc.projects SET engineer_id = %s WHERE id = %s",
                                        [next(e for e in ids if e != order["engineer_id"]), order["id"]])
                    cid = service.save_draft(None, {"project_id": order["id"], "date_from": period[0], "date_to": period[1],
                                                    "commission_date": YEAR[1]})
                    service.post(cid)
                    row = service.get_commission(cid)
                    negative += row["total_amount"] < 0
                    two += len(row["shares"]) > 1
                if n % 5 == 0:
                    entry(TWO[0], "عمولة يدوي على أمر", [("5302", 1234.56, 0, order), ("110101", 0, 1234.56, None)])
            center = cur.execute("SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1").fetchone()["id"]
            entry(TWO[0], "عمولة يدوي من غير أمر", [("5302", 777, 0, dict(id=None, cost_center_id=center)), ("110101", 0, 777, None)])
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE; SET CONSTRAINTS ALL DEFERRED")
            cur.execute("ANALYZE acc.projects, party.sales_engineers, sales.engineer_commissions, acc.journal_entries, acc.journal_lines")
            print(f"حركات صرف: {cur.execute('SELECT count(*) AS n FROM sales.engineer_commissions').fetchone()['n']} "
                  f"(بالسالب {negative} · على مهندسين {two})", flush=True)

            # المرجع: النسبة لكل أمر من القيود على طول، من غير كود التقرير.
            truth = {r["code"]: r["amount"] for r in cur.execute(
                "SELECT p.code, sum(l.debit - l.credit) AS amount FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
                "JOIN acc.projects p ON p.id = l.project_id JOIN acc.accounts a ON a.id = l.account_id "
                "WHERE a.code = '5302' AND e.status = 'posted' AND e.entry_date BETWEEN %s AND %s GROUP BY 1", YEAR).fetchall()}
            reports, cards, board = ProjectProfitabilityService(db), KpiDashboardService(db), KpiOrdersService(db)
            engineer = orders[1]["engineer_id"]
            for label, period, pick in (("سنة", YEAR, None), ("شهرين", TWO, None), ("سنة بمهندس", YEAR, engineer)):
                f = KpiFilters(*period, engineer=pick)
                got = measure(f"تقرير الربحية · {label}", lambda: reports.report(*period, engineer=pick))
                card = measure(f"كارت الأرباح والحلقة · {label}", lambda: next(c for c in board.overview(f) if c["key"] == "profits"))
                if period is TWO:                          # السنة كلها 5.5 ث في المرة، ومالهاش علاقة بالبند
                    measure(f"كل كروت المؤشرات · {label}", lambda: list(cards.overview(f)))
                fold = lambda r: {**{k: str(r[k]) for k in SAME}, "direct": str(r["direct"] + r.get("commission", 0))}  # noqa: E731
                numbers[label] = dict(total=fold(got), rows={r["code"]: fold(r) for r in got["rows"]},
                                      card={k: str(card[k]) for k in ("value", "net", "margin", "count")},
                                      parts={k: str(v) for k, v in card["parts"].items()},
                                      engineers=[(e["name"], str(e["profit"]), e["count"]) for e in card["engineers"]],
                                      orders=[(r["code"], str(r["cost"]), str(r["profit"])) for r in card["orders"]["rows"]])
                parts = card["parts"]
                if sum(parts.values()) != got["revenue"] or parts["profit"] != got["profit"] or \
                        parts["goods"] + parts["expenses"] != got["cost"]:
                    wrong.append(f"الحلقة {label}")
                if label == "سنة" and "commission" in BUCKETS:
                    mine = {r["code"]: r["commission"] for r in got["rows"] if any(l["bucket"] == "commission" for l in r["lines"])}
                    if mine != truth or got["commission"] != sum(truth.values(), Decimal(0)):
                        wrong.append("البند مش زي حساب 5302 في الدفاتر")
                    print(f"البند: {got['commission']:,.2f} على {len(mine)} أمر")
                if label == "سنة":
                    options = dict(customer="كل العملاء", sort="الأعلى ربحًا", cards=ProjectProfitabilityScreen.CARDS)
                    columns = tuple(ProjectProfitabilityScreen.COLUMNS)
                    small = dict(got, rows=got["rows"][:400])
                    measure("طباعة 400 أمر", lambda: profitability_pdf(small, CompanyService(db), columns, **options))
            raise Rollback
    except Rollback:
        pass
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    assert version >= 77 or db.fetch_value("SELECT to_regclass('sales.engineer_commissions')") is None
    print("رجعت زي ما كانت", flush=True)
    old = json.loads(Path(before).read_text(encoding="utf-8")) if before else None
    for label, (first, again) in times.items():
        was = "" if old is None else "  ← كان {:.0f} · {:.0f}".format(*old["times"][label])
        print(f"{label:34} أول مرة {first:6.0f} · التكرار {again:6.0f} مللي{was}")
    Path(out).write_text(json.dumps(dict(numbers=numbers, times=times), ensure_ascii=False), encoding="utf-8")
    if old is not None:
        fresh = json.loads(json.dumps(numbers))
        wrong += [f"{k} · {part}" for k in fresh for part in fresh[k] if fresh[k][part] != old["numbers"][k][part]]
        print(f"أوامر متقارنة: {sum(len(v['rows']) for v in fresh.values()):,}")
    print("كل الأرقام متطابقة ✅" if not wrong else f"⚠️ مختلف: {wrong}")


if __name__ == "__main__":
    main(*sys.argv[1:])
