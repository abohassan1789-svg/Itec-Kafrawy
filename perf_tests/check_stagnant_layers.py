"""المرحلة 9: «الأصناف الراكدة» بقيمة أسعار التكلفة — قبل وبعد على قاعدة الاختبار (كله جوه transaction بترجع).

    PYTHONUTF8=1 py -3.11 perf_tests/check_stagnant_layers.py [عدد الأسعار = 2] [commit الأصلي = f5f9fd0]

نفس تجهيز ``check_balances_layers.py``، وقيمة كل صنف بعد التعديل لازم تساوي قيمته في تقييم المخزون لنفس اليوم.
"""

from __future__ import annotations

import datetime as dt
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_balances_layers import compare, show, valuation  # noqa: E402


def main() -> None:
    def cases(day, main_wh, item):
        every = dict(limit=None)
        return {"الفتح العادي (90 يوم)": (day, dict(days=90)), "كل الأصناف · 30 يوم": (day, dict(every, days=30)),
                "أكبر مخزن": (day, dict(every, days=30, warehouse_id=main_wh)),
                "نص 2024": (dt.date(2024, 6, 30), dict(every, days=30))}

    def check(db, tx, label, when, filters, result):
        values = defaultdict(int)
        scope = {k: v for k, v in filters.items() if k not in ("days", "limit")}
        for row in valuation(db, tx, when, scope)["rows"]:
            values[row["item_id"]] += row["value"]
        assert all(row["value"] == values[row["item_id"]] for row in result["rows"]), label

    show(*compare("stagnant_items", "StagnantItems", "f5f9fd0", cases, check), lambda r: len(r["prices"]))


if __name__ == "__main__":
    main()
