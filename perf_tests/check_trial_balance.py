"""المرحلة 2: ميزان المراجعة (تقرير) قبل وبعد تعديل سطر الربط — نفس النتيجة بالظبط؟ وأسرع بقد إيه؟ (قراءة بس).

    py -3.11 perf_tests/check_trial_balance.py

النسخة الأصلية من آخر commit (git show HEAD). المقارنة على التقرير كله: كل حساب وكل عميل والإجماليات.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

REL = "app/repositories/trial_balance_report_repository.py"
D = dt.date


def original_repo():
    source = subprocess.run(["git", "show", f"HEAD:{REL}"], cwd=common.ROOT, capture_output=True, check=True).stdout
    module = types.ModuleType("trial_balance_report_repository_original")
    exec(compile(source.decode("utf-8"), "original:" + REL, "exec"), module.__dict__)
    return module.TrialBalanceReportRepository


def main() -> int:
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    from app.services.trial_balance_report_service import TrialBalanceReportService

    db.execute("SET statement_timeout = 0")                 # الأصلي ممكن يعدّي الـ 30 ثانية
    old, new = TrialBalanceReportService(db), TrialBalanceReportService(db)
    old.repository = original_repo()(db)
    cases = [("5 سنين", D(2022, 1, 1), D(2026, 12, 31), False), ("5 سنين مع قيود الإقفال", D(2022, 1, 1), D(2026, 12, 31), True),
             ("سنة 2026", D(2026, 1, 1), D(2026, 12, 31), False), ("شهر", D(2025, 6, 1), D(2025, 6, 30), False),
             ("قبل أي حركة", D(2021, 1, 1), D(2021, 12, 31), False)]
    out, bad = [], 0
    for label, start, end, closing in cases:
        t = time.perf_counter()
        a = old.report(start, end, include_closing=closing)
        t1 = time.perf_counter()
        b = new.report(start, end, include_closing=closing)
        t2 = time.perf_counter()
        b = new.report(start, end, include_closing=closing)      # مرة تانية (البيانات في الذاكرة زي الأصلي)
        t3 = time.perf_counter()
        people = sum(len(v) for v in a["parties"].values())
        orphans = sum(1 for v in a["parties"].values() for c in v if c["customer_id"] is None)
        same = a == b
        bad += not same
        out.append({"case": label, "same": same, "before": t1 - t, "after_first": t2 - t1, "after": t3 - t2,
                    "customers": people, "without_customer": orphans})
        print(f"  {'✅' if same else '❌'} {label:24} قبل {t1 - t:6.2f}ث ← بعد {t2 - t1:5.2f} / {t3 - t2:5.2f}ث · "
              f"{people} عميل · {orphans} غير منسوب · مدين {a['grand']['debit']} = {b['grand']['debit']}", flush=True)
    (HERE / "results" / "trial_balance_p2.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("كله مطابق ✅" if not bad else f"فيه {bad} فرق ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
