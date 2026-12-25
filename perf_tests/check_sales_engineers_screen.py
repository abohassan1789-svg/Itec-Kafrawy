"""شاشة «مهندسين المبيعات» على المليون مستند: الفتح والبحث والحفظ بقيد رصيد أول المدة.

كله (سكريبتات 0075–0077 وحركات على المهندسين و``ENGINEERS`` مهندس وهمي) جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار زي ما هي.
    py -3.11 perf_tests/check_sales_engineers_screen.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

ENGINEERS, ROUNDS = 500, 15
ENTRIES, LINES = 20, 1000               # حركات وهمية مترحّلة على المهندسين


class Rollback(Exception):
    pass


def timed(label: str, action, rounds: int = ROUNDS) -> None:
    """أول مرة لوحدها، وبعدها وسيط التكرار وأبطأ مرة (بالمللي)."""
    times = []
    for i in range(rounds + 1):
        start = time.perf_counter()
        action(i)
        times.append((time.perf_counter() - start) * 1000)
    print(f"{label}: أول مرة {times[0]:.0f} · التكرار {median(times[1:]):.0f} · الأبطأ {max(times[1:]):.0f} مللي", flush=True)


def main() -> None:
    common.banner()
    from PySide6.QtWidgets import QApplication

    from app.security.session import SESSION
    from app.services.sales_engineer_service import SalesEngineerService
    from app.ui.dialogs.lookup_dialog import LookupDialog
    from app.ui.screens.sales_engineers_screen import SalesEngineersScreen

    app = QApplication.instance() or QApplication([])
    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())
    try:
        with db.transaction() as cur:
            cur.execute("SET LOCAL statement_timeout = '60s'; SET LOCAL lock_timeout = '3s'")
            cur.execute("SELECT max(version) AS v FROM core.schema_migrations")
            version = cur.fetchone()["v"]
            for name in ("0075_sales_engineers", "0076_project_engineer", "0077_engineer_commissions"):
                if int(name[:4]) > version:
                    cur.execute((HERE.parent / f"app/database/migrations/{name}.sql").read_text(encoding="utf-8"))
            service, ids = SalesEngineerService(db), []
            day = service.new_defaults()["opening_date"]

            def data(i: int, amount: int) -> dict:
                return {"name_ar": f"مهندس قياس {i}", "phone": f"010{i:08d}", "opening_amount": str(amount),
                        "opening_side": "cr", "opening_date": day}

            timed("حفظ مهندس جديد بقيد رصيده", lambda i: ids.append(service.save_engineer(None, data(i, 100))))
            timed("تعديل الرصيد (إلغاء القيد وترحيل الجديد)", lambda i: service.save_engineer(ids[i], data(i, 250)))
            timed("تعديل البيانات بس", lambda i: service.save_engineer(ids[i], {**data(i, 250), "address": "عنوان"}))
            extra = [service.save_engineer(None, data(1000 + i, 100)) for i in range(ROUNDS + 1)]
            timed("حذف مهندس بقيده", lambda i: service.delete_engineer(extra[i]))
            cur.execute("INSERT INTO party.sales_engineers (seq, name_ar, phone) SELECT 1000 + n, 'مهندس وهمي ' || n, "
                        "'0111' || n FROM generate_series(1, %s) n", [ENGINEERS - len(ids)])
            cur.execute("UPDATE acc.projects p SET engineer_id = e.id, commission_percent = 2.5 FROM (SELECT id, row_number() "
                        "OVER (ORDER BY id) AS n FROM party.sales_engineers) e WHERE e.n = p.id %% %s + 1", [40])
            for k in range(ENTRIES):                      # نص السطور له ونصها مدفوع
                cur.execute("INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) SELECT start_date, id, "
                            "'قياس' FROM core.fiscal_years WHERE status = 'open' ORDER BY id DESC LIMIT 1 RETURNING id")
                entry = cur.fetchone()["id"]
                cur.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, engineer_id) "
                            "SELECT %s, n, (SELECT account_id FROM acc.default_accounts WHERE key = 'eng_payable'), "
                            "(n %% 2) * 10, (1 - n %% 2) * 10, e.id FROM generate_series(1, %s) n JOIN (SELECT id, row_number() "
                            "OVER (ORDER BY id) AS r FROM party.sales_engineers) e ON e.r = (n / 2 + %s) %% %s + 1",
                            [entry, LINES, k * 7, ENGINEERS])
                cur.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [entry])
            timed(f"أرقام الكروت والقايمة ({ENTRIES * LINES:,} سطر)", lambda _i: service.overview())
            screens = []

            def open_screen(_i: int) -> None:
                screens.append(SalesEngineersScreen(service))
                app.processEvents()

            timed("فتح الشاشة", open_screen)
            screen = screens[-1]
            timed(f"نافذة البحث بـ {ENGINEERS} مهندس", lambda _i: LookupDialog(
                screen.TITLE, screen.LOOKUP_COLUMNS, screen.lookup_rows(), screen.format_cell, screen))
            dialog = LookupDialog(screen.TITLE, screen.LOOKUP_COLUMNS, screen.lookup_rows(), screen.format_cell, screen)
            timed("كتابة في البحث", lambda i: dialog.search.setText(f"وهمي {i}"))
            timed("كتابة في بحث القايمة", lambda i: screen.search.setText(f"وهمي {i}"))
            screen.search.clear()
            timed("اختيار مهندس بأوامره", lambda i: screen.load(ids[i]))
            raise Rollback
    except Rollback:
        pass
    left = db.fetch_value("SELECT to_regclass('party.sales_engineers')")
    print("رجعت زي ما كانت" if left is None or version >= 75 else "⚠️ الجدول لسه موجود")


if __name__ == "__main__":
    main()
