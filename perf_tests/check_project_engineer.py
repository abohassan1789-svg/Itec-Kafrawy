"""ربط أمر التوريد بالمهندس على المليون مستند: وقت سكريبت 0076، وشاشة الأوامر والتقارير قبله وبعده بنفس الأرقام.

كله (0075 و0076 وأسماء وهمية على كل الأوامر) جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار زي ما هي.
    py -3.11 perf_tests/check_project_engineer.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_sales_engineers_screen import Rollback, timed  # noqa: E402

NAMES = 40


def main() -> None:
    common.banner()
    from PySide6.QtWidgets import QApplication

    from app.repositories.project_profitability_repository import ProjectProfitabilityRepository
    from app.repositories.project_repository import ProjectRepository
    from app.security.session import SESSION
    from app.services.project_service import ProjectService
    from app.services.sales_engineer_service import SalesEngineerService
    from app.ui.screens.projects_screen import ProjectsScreen

    app = QApplication.instance() or QApplication([])
    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())
    before_sql = ("0074_project_sales_engineer", "0075_sales_engineers")
    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '60s'; SET LOCAL lock_timeout = '3s'")
            script = lambda n: cur.execute((HERE.parent / f"app/database/migrations/{n}.sql").read_text(encoding="utf-8"))  # noqa: E731
            cur.execute("SELECT max(version) AS v FROM core.schema_migrations")
            version = cur.fetchone()["v"]
            print("آخر سكريبت على قاعدة الاختبار:", version)
            for name in before_sql:
                if int(name[:4]) > version:
                    script(name)
            # كل اسم مكتوب بطريقتين (بالهمزة ومن غيرها)
            cur.execute("UPDATE acc.projects SET sales_engineer = CASE WHEN id %% 3 = 0 THEN 'أحمد وهمي ' ELSE 'احمد وهمي ' END "
                        "|| id %% %s WHERE id %% 10 > 0", [NAMES])
            reports = ProjectProfitabilityRepository(db)
            year = cur.execute("SELECT min(start_date) AS f, max(end_date) AS t FROM core.fiscal_years").fetchone()

            def snapshot() -> tuple:
                rows = reports.engineers()
                sums = []
                for name in [r["name"] for r in rows[:5]] + [""]:
                    start = time.perf_counter()
                    lines = reports.lines(year["f"], year["t"], None, None, engineer=name)
                    sums.append((len(lines), sum(x["effect"] for x in lines), round((time.perf_counter() - start) * 1000)))
                return [(r["id"], r["name"], r["orders"]) for r in rows], [s[:2] for s in sums], [s[2] for s in sums]

            snapshot()
            before = snapshot()
            start = time.perf_counter()
            script("0076_project_engineer")
            print(f"سكريبت 0076: {time.perf_counter() - start:.2f} ث", flush=True)
            snapshot()
            after = snapshot()
            print("المهندسين وأرقام الربحية قبل وبعد:", "متطابقين ✅" if before[:2] == after[:2] else "⚠️ مختلفين",
                  "· سطور:", [n for n, _s in after[1]])
            print("تقرير الربحية بفلتر المهندس (مللي):", before[2], "←", after[2], flush=True)
            cur.execute("SELECT count(*) AS n, count(engineer_id) AS e, count(DISTINCT engineer_id) AS d FROM acc.projects")
            print("أوامر · عليها مهندس · مهندسين:", tuple(cur.fetchone().values()))

            service, repo = ProjectService(db), ProjectRepository(db)
            screens = []

            def open_screen(_i: int) -> None:
                screens.append(ProjectsScreen(service))
                app.processEvents()

            timed("فتح شاشة أوامر التوريد", open_screen)
            screen = screens[-1]
            chip = {b.property("status"): b for b in screen.status_buttons.buttons()}
            timed("فلتر «من غير نسبة»", lambda i: chip["no_rate" if i % 2 == 0 else "all"].click())
            rows = repo.list_projects(limit=16)
            timed("فتح أمر", lambda i: screen.load(rows[i]["id"]))
            engineers = service.engineer_choices()

            def save(i: int) -> None:
                row = service.get_project(rows[i]["id"])
                service.save_project(row["id"], {**row, "engineer_id": engineers[i]["id"], "commission_percent": "2.5"},
                                     row["row_version"])

            timed("حفظ أمر بمهندس ونسبة", save)
            people, day = SalesEngineerService(db), None

            def rename(i: int) -> None:
                row = people.get_engineer(engineers[i]["id"])
                people.save_engineer(row["id"], {**row, "name_ar": f"اسم جديد {i}", "opening_amount": "", "opening_date": day},
                                     row["row_version"])

            timed("تغيير اسم مهندس (وأوامره)", rename)
            raise Rollback
    except Rollback:
        pass
    left = db.fetch_value("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'acc' "
                          "AND table_name = 'projects' AND column_name = 'engineer_id'")
    print("رجعت زي ما كانت" if not left else "⚠️ العمود لسه موجود")


if __name__ == "__main__":
    main()
