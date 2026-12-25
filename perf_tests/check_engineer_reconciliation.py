"""المهندسين في «مطابقة حسابات الرقابة» على المليون مستند (12ب، المرحلة 12): السطر الجديد بيزوّد كام، والرقم مطابق لشاشة المهندسين.

كله (0075–0078 والحركات الوهمية) جوه transaction واحدة بترجع (ROLLBACK). المخزون برّه القياس: مااتلمسش، وقاعدة القياس لسه عند 0074.
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_reconciliation.py
"""
from __future__ import annotations

import datetime as dt
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_engineer_commissions import show  # noqa: E402
from check_engineer_commissions_report import seed  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

END, ROUNDS = dt.date(2026, 12, 31), 5
OLD = ["customers", "suppliers", "cash"]


def main() -> int:
    common.banner()
    from app.database.db import Tx
    from app.security.session import SESSION
    from app.services.control_reconciliation_service import ControlReconciliationService
    from app.services.sales_engineer_service import SalesEngineerService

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

    def measure(label, action):                   # noqa: ANN001, ANN202
        runs = [timed(action) for _ in range(ROUNDS)]
        show(label, [ms for _, ms in runs])
        return runs[-1][0]

    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '120s'; SET LOCAL lock_timeout = '3s'; "
                        "SET LOCAL idle_in_transaction_session_timeout = '10min'")
            for path in sorted((HERE.parent / "app/database/migrations").glob("00*.sql")):
                if 75 <= int(path.name[:4]) <= 78 and int(path.name[:4]) > version:
                    cur.execute(path.read_text(encoding="utf-8"))
            _, took = timed(lambda: seed(cur))
            print(f"التجهيز {took / 1000:.0f} ث", flush=True)
            service = ControlReconciliationService(db)
            took = {"من غير المهندسين": [], "بالمهندسين": []}
            for turn in range(ROUNDS * 2 + 2):    # بالتبادل: الذاكرة والحمل على الجهاز واحد للاتنين (وأول لفة تسخين)
                with_them = turn % 2
                groups = [*OLD[:2], "engineers", OLD[2]] if with_them else OLD
                got, ms = timed(lambda: service._rows(END, groups, "", False))
                if turn > 1:
                    took["بالمهندسين" if with_them else "من غير المهندسين"].append(ms)
                old, new = (old, got) if with_them else (got, None)
            for label, values in took.items():
                show(f"الملخص {label}", values)
            if [r for r in new if r["kind"] != "engineers"] != old:
                wrong.append("باقي الأقسام اتغيّرت")
            row = measure("قسم المهندسين بس", lambda: service.report(END, group="engineers"))["rows"][0]
            full = measure("تفاصيل حساب المهندسين", lambda: service.details(END, row))
            left = SalesEngineerService(db).overview()["totals"]["left"]
            print(f"    {len(full['lines']):,} سطر · {len(row['balances'])} مهندس · الرصيد {row['ledger']:,.2f} · شاشة المهندسين {left:,.2f}")
            if not row["ledger"] == row["detail"] == full["ledger"] == left or row["state"] != "ok":
                wrong.append("رصيد المهندسين")
            raise Rollback
    except Rollback:
        pass
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    print("رجعت زي ما كانت ·", "مطابق ✅" if not wrong else f"⚠️ مختلف: {wrong}")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
