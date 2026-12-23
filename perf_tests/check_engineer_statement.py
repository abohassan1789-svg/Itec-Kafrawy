"""«كشف حساب مهندسي المبيعات» على المليون مستند: السرعة (الشاشة وزرار «طباعة / PDF»)، ومطابقة رصيد كل مهندس لشاشة المهندسين ودفتر الأستاذ.

كله (0075–0078 ومهندسين وحركات الصرف والسداد الوهمية بقيودها) جوه transaction واحدة بترجع (ROLLBACK).
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_statement.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_engineer_commissions import show  # noqa: E402
from check_engineer_commissions_report import TODAY, TWO, YEAR, print_click, seed  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

ROUNDS = 8


def main() -> None:
    began = time.perf_counter()
    common.banner()
    from PySide6.QtWidgets import QApplication

    from app.database.db import Tx
    from app.security.session import SESSION
    from app.services.company_service import CompanyService
    from app.services.engineer_statement_service import EngineerStatementService
    from app.ui.common.theme import apply_app_theme
    from app.ui.screens.engineer_statement_screen import EngineerStatementScreen

    app = QApplication.instance() or QApplication([])
    apply_app_theme(app)
    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())
    version = db.fetch_value("SELECT max(version) FROM core.schema_migrations")
    real = Tx.execute                             # جوه transaction مفتوحة ماينفعش يتغيّر مستوى العزل
    Tx.execute = lambda self, q, p=None: 0 if str(q).startswith("SET TRANSACTION") else real(self, q, p)
    wrong = []

    def timed(action):                            # noqa: ANN001, ANN202
        start = time.perf_counter()
        got = action()
        return got, (time.perf_counter() - start) * 1000

    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '120s'; SET LOCAL lock_timeout = '3s'; "
                        "SET LOCAL idle_in_transaction_session_timeout = '10min'")
            for path in sorted((HERE.parent / "app/database/migrations").glob("00*.sql")):
                if 75 <= int(path.name[:4]) <= 78 and int(path.name[:4]) > version:
                    cur.execute(path.read_text(encoding="utf-8"))
            ids, took = timed(lambda: seed(cur))
            print(f"التجهيز {took / 1000:.0f} ث", flush=True)
            service = EngineerStatementService(db)

            print("\nالشاشة:")
            opens = []
            for _ in range(5):
                screen, ms = timed(lambda: (lambda w: (w.resize(1366, 700), w.show(), app.processEvents(), w)[3])(
                    EngineerStatementScreen(service, today=TODAY)))
                opens.append(ms)
                rows = len(screen.result["rows"])
                screen.close()
            show(f"فتح الشاشة ({rows:,} سطر)", opens)
            screen = EngineerStatementScreen(service, today=TODAY)
            show("السنة كاملة، الجميع", [timed(lambda: screen._set_period("full"))[1] for _ in range(ROUNDS)])
            print(f"    {len(screen.result['rows']):,} سطر")
            show("الصفحة الجاية", [timed(lambda: screen._page(1))[1] for _ in range(ROUNDS)])
            one = service.engineers(ids[3])[0]
            show("اختيار مهندس، السنة", [timed(lambda: (screen.engineer_edit.set_party(ids[3], one), screen.run()))[1] for _ in range(ROUNDS)])
            print(f"    {len(screen.result['rows']):,} سطر")

            print("\nزرار «طباعة / PDF»:", flush=True)
            CompanyService(db).seed_logo()
            for label, key, who, rounds in (("مهندس، السنة", "full", ids[3], 3), ("الجميع، شهرين", "two", None, 4), ("الجميع، السنة", "full", None, 2)):
                screen.engineer_edit.set_party(ids[3] if who else -1, one if who else None)
                screen._set_period(key)
                clicks = [print_click(app, screen, db) for _ in range(rounds)]
                name = f"{label} ({len(screen.result['rows']):,} سطر · {clicks[0][2]:,} صفحة)"
                show(f"{name} أول صفحة", [c[0] for c in clicks])
                show(f"{name} الملف كله", [c[1] for c in clicks])
                if any(f"{screen.result[k]:,.2f}" not in c[3] for c in clicks for k in ("opening", "due", "paid", "balance")):
                    wrong.append(f"إجمالي الورقة ({label})")
            screen.close()

            print("\nService:")
            for label, period, who in (("الجميع شهرين", TWO, None), ("الجميع سنة", YEAR, None), ("مهندس سنة", YEAR, ids[3])):
                show(label, [timed(lambda: service.report(*period, engineer_id=who))[1] for _ in range(ROUNDS)])
            show("قايمة البحث", [timed(service.engineers)[1] for _ in range(ROUNDS)])
            for name, call in (("رصيد أول المدة", lambda: service.repository.openings(*TWO, None, db)),
                               ("الحركات", lambda: service.repository.moves(*TWO, None, db)),
                               ("دفتر الأستاذ", lambda: service.repository.ledger(TWO[1], None, db))):
                show(f"  استعلام {name}", [timed(call)[1] for _ in range(5)])

            team = {e["id"]: e for e in service.engineers()}
            for label, period in (("شهرين", TWO), ("سنة", YEAR)):
                r = service.report(*period)
                if not r["rows"] or r["balance"] != r["ledger"] or r["balance"] != sum(e["left"] for e in team.values()):
                    wrong.append(f"الجميع {label}")
            for e in ids:
                r = service.report(*YEAR, engineer_id=e)
                if not r["rows"] or (r["opening"] + r["due"], r["paid"], r["balance"], r["ledger"]) != tuple(
                        team[e][k] for k in ("due", "paid", "left", "left")):
                    wrong.append(e)
            print(f"\nاتقارن {len(ids)} مهندس")
            raise Rollback
    except Rollback:
        pass
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    assert version >= 78 or db.fetch_value("SELECT to_regclass('cash.engineer_payments')") is None
    print("رجعت زي ما كانت ·", "مطابق لشاشة المهندسين ودفتر الأستاذ ✅" if not wrong else f"⚠️ مختلف: {wrong}",
          f"· الوقت كله {time.perf_counter() - began:.0f} ث")


if __name__ == "__main__":
    main()
