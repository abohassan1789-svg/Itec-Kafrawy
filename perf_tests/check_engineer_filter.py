"""فلتر المهندس في تقرير الربحية والداشبورد على المليون مستند: الأرقام والوقت، قبل التحويل لـ ``engineer_id`` وبعده.

السكريبت بيشتغل على الكود القديم (المهندس بالاسم) والجديد (بالرقم): شغّله من نسخة قديمة وبعدها من الحالية، والتانية بتقارن.
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_filter.py before.json              # النسخة القديمة
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_filter.py after.json before.json   # الحالية

كله (0075 و0076 وأسماء وهمية على الأوامر) جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار زي ما هي.
"""
from __future__ import annotations

import json
import sys
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

NAMES, ROUNDS = 40, 5
YEAR = date(2026, 1, 1), date(2026, 12, 31)


def plain(value):
    """شكل ثابت للمقارنة من غير المفاتيح اللي شكلها اتغيّر (رقم المهندس نفسه)."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items() if k not in ("engineer_id", "engineer_name", "engineer_active")}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value if value is None or isinstance(value, (bool, int)) else str(value)


def main(out: str, before: str | None = None) -> None:
    common.banner()
    from PySide6.QtWidgets import QApplication

    from app.repositories import project_profitability_repository as profitability
    from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
    from app.security.session import SESSION
    from app.services.kpi_dashboard_service import KpiDashboardService, KpiFilters, KpiOrdersService
    from app.services.project_profitability_service import ProjectProfitabilityService
    from app.ui.screens.project_profitability_screen import ProjectProfitabilityScreen

    by_name = hasattr(profitability, "engineer_key")
    print("الكود:", "القديم (بالاسم)" if by_name else "الجديد (بالرقم)")
    qt = QApplication.instance() or QApplication([])
    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())

    @contextmanager
    def snapshot(self):                      # جوه transaction مفتوحة ماينفعش يتغيّر مستوى العزل
        with self.db.atomic() as tx:
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            yield tx

    KpiDashboardRepository.read_snapshot = snapshot
    numbers, times = {}, {}

    def measure(label: str, action) -> None:
        runs = []
        for _ in range(ROUNDS + 1):
            start = time.perf_counter()
            got = action()
            runs.append((time.perf_counter() - start) * 1000)
        numbers[label], times[label] = plain(got), (runs[0], median(runs[1:]))

    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '60s'; SET LOCAL lock_timeout = '3s'")
            version = cur.execute("SELECT max(version) AS v FROM core.schema_migrations").fetchone()["v"]
            script = lambda n: cur.execute((HERE.parent / f"app/database/migrations/{n}.sql").read_text(encoding="utf-8"))  # noqa: E731
            if version < 75:
                script("0075_sales_engineers")
            cur.execute("UPDATE acc.projects SET sales_engineer = CASE WHEN id %% 3 = 0 THEN 'أحمد وهمي ' ELSE 'احمد وهمي ' END "
                        "|| id %% %s WHERE id %% 10 > 0", [NAMES])
            if version < 76:
                script("0076_project_engineer")
            cur.execute("UPDATE party.sales_engineers SET is_active = false WHERE seq = 2")      # موقوف وعليه أوامر
            reports, cards, orders = ProjectProfitabilityService(db), KpiDashboardService(db), KpiOrdersService(db)
            measure("قايمة المهندسين", lambda: [(r["name"], r["orders"]) for r in reports.engineers()])
            rows = reports.engineers()
            picks = {"الكل": None, "بدون مهندس": "" if by_name else 0}
            picks |= {f"مهندس {i}": rows[i]["name" if by_name else "id"] for i in (0, 1, len(rows) - 1)}

            def report(value):
                got = reports.report(*YEAR, engineer=value)
                return {k: got[k] for k in ("counts", "revenue", "cost", "profit", "margin")} | dict(
                    lines=len(got["lines"]), rows=[(r["code"], r["profit"]) for r in got["rows"]])

            for name, value in picks.items():
                f = KpiFilters(*YEAR, engineer=value)
                measure(f"تقرير الربحية · {name}", lambda v=value: report(v))
                measure(f"أرقام أوامر المهندس · {name}", lambda v=value: sorted(
                    cards.repository.orders(db, None, v) or []))
                measure(f"كارت الأرباح والجدول · {name}", lambda f=f: next(orders.overview(f)))
                measure(f"تفاصيل كارت الأرباح · {name}", lambda f=f: cards.detail("profits", f)["rows"])
                if value is not None:
                    measure(f"كل كروت المؤشرات · {name}", lambda f=f: list(cards.overview(f)))
            SESSION.start({**user, "is_admin": True}, set())
            screen = ProjectProfitabilityScreen(reports, today=YEAR[1])
            pick = rows[0]["id"]

            def choose():
                screen.engineer_edit.set_party(-1)
                screen.engineer_edit.set_value(pick)
                qt.processEvents()
                return [(r["code"], r["profit"]) for r in screen.result["rows"]]

            measure("اختيار مهندس في شاشة الربحية", choose)
            raise Rollback
    except Rollback:
        pass
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    print("رجعت زي ما كانت", flush=True)
    old = json.loads(Path(before).read_text(encoding="utf-8")) if before else None
    for label, (first, again) in times.items():
        was = "" if old is None else "  ← كان {:.0f} · {:.0f}".format(*old["times"][label])
        print(f"{label:42} أول مرة {first:5.0f} · التكرار {again:5.0f} مللي{was}")
    Path(out).write_text(json.dumps(dict(numbers=numbers, times=times), ensure_ascii=False), encoding="utf-8")
    if old is not None:
        # الكارت بيرجّع رقم المهندس في ``id`` ← المقارنة باسمه ورقمه المالي
        def clean(value):
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items() if k not in ("id", "active")}
            return [clean(v) for v in value] if isinstance(value, list) else value

        wrong = [k for k in old["numbers"] if clean(old["numbers"][k]) != clean(json.loads(json.dumps(numbers[k])))]
        print("الأرقام قبل وبعد:", f"متطابقة ✅ ({len(numbers)} مقارنة)" if not wrong else f"⚠️ مختلفة: {wrong}")


if __name__ == "__main__":
    main(*sys.argv[1:])
