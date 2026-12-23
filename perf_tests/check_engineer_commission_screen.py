"""شاشة «صرف نسب مهندسين المبيعات» على المليون مستند: الفتح والحساب والحفظ والترحيل وإلغاؤه والبحث.

كله (0075–0077 ومهندسين وحركات صرف وهمية) جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار زي ما هي.
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_commission_screen.py
"""
from __future__ import annotations

import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_engineer_commissions import show  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

ENGINEERS, HISTORY, ROUNDS = 50, 5000, 15
YEAR = (date(2026, 1, 1), date(2026, 12, 31))


def main() -> None:
    began = time.perf_counter()
    common.banner()
    from PySide6.QtWidgets import QApplication

    from app.security.session import SESSION
    from app.services.engineer_commission_service import EngineerCommissionService
    from app.ui.screens.engineer_commissions_screen import CommissionSearchDialog, EngineerCommissionsScreen

    app = QApplication.instance() or QApplication([])
    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())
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
                    cur.execute((HERE.parent / f"app/database/migrations/{name}.sql").read_text(encoding="utf-8"))
            cur.execute("INSERT INTO party.sales_engineers (seq, name_ar) SELECT (SELECT coalesce(max(seq), 0) FROM party.sales_engineers) "
                        "+ n, 'مهندس وهمي ' || n FROM generate_series(1, %s) n", [ENGINEERS])
            ids = [r["id"] for r in cur.execute("SELECT id FROM party.sales_engineers WHERE name_ar LIKE 'مهندس وهمي %' ORDER BY id").fetchall()]
            cur.execute("UPDATE acc.projects SET engineer_id = (%s::int[])[1 + id %% %s], commission_percent = 2, "
                        "commission_basis = 'revenue', status = CASE status WHEN 'cancelled' THEN 'open' ELSE status END", [ids, ENGINEERS])
            orders = [r["project_id"] for r in cur.execute(
                "SELECT l.project_id, count(*) FROM acc.journal_lines l JOIN acc.projects p ON p.id = l.project_id "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 200").fetchall()]
            # تاريخ: مسودات قديمة على أوامر تانية (يوم لكل حركة) عشان القايمة والبحث يبقى فيهم آلاف.
            cur.execute("INSERT INTO sales.engineer_commissions (commission_date, project_id, engineer_id, date_from, date_to, basis, "
                        "percent, revenue, cost, profit, period_amount, total_amount) "
                        "SELECT '2026-06-30', p.id, p.engineer_id, d, d, 'revenue', 2, 0, 0, 0, 0, 0 FROM (SELECT id, engineer_id, "
                        "row_number() OVER (ORDER BY id) n FROM acc.projects WHERE id <> ALL(%s)) p "
                        "CROSS JOIN LATERAL (SELECT date '2025-01-01' + g AS d FROM generate_series(0, 24) g) x LIMIT %s", [orders, HISTORY])
            print(f"حركات قديمة: {cur.rowcount:,}")
            cur.execute("ANALYZE acc.projects, party.sales_engineers, sales.engineer_commissions")
            service = EngineerCommissionService(db)

            # 1) الترحيل والإلغاء من الـ Service (أكبر أمر الأول)
            posts, unposts, saves = [], [], []
            for pid in orders[:ROUNDS]:
                cid, ms = timed(lambda: service.save_draft(None, {"project_id": pid, "date_from": YEAR[0], "date_to": YEAR[1],
                                                                  "commission_date": YEAR[1]}))
                saves.append(ms)
                posts.append(timed(lambda: service.post(cid))[1])
                row = service.get_commission(cid)
                credit = sum(x["credit"] - x["debit"] for x in service.entry_lines(cid) if x["engineer_name"])
                if credit != row["total_amount"] or row["status"] != "posted":
                    wrong.append(pid)
                unposts.append(timed(lambda: service.unpost(cid))[1])
                service.post(cid)
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE; SET CONSTRAINTS ALL DEFERRED")          # فحوص آخر الـ transaction كلها
            print("\nService:")
            show("حفظ مسودة", saves)
            show("ترحيل (حساب من جديد وقيد)", posts)
            show("إلغاء ترحيل", unposts)

            # 2) الشاشة
            print("\nالشاشة:")
            opens = []
            for _ in range(6):
                screen, ms = timed(lambda: (lambda w: (w.show(), app.processEvents(), w)[2])(EngineerCommissionsScreen(service)))
                opens.append(ms)
                screen.close()
            show("فتح الشاشة", opens)
            screen = EngineerCommissionsScreen(service)
            screen.new_record()
            picks, sums = [], []
            for pid in orders[20:20 + ROUNDS]:
                engineer = db.fetch_value("SELECT engineer_id FROM acc.projects WHERE id = %s", [pid])
                picks.append(timed(lambda: (screen.engineer.set_value(engineer), screen.order.set_value(pid)))[1])
                sums.append(timed(lambda: (screen.set_period(*YEAR), screen._refresh_side()))[1])
            show("اختيار المهندس والأمر", picks)
            show("حساب الكروت والقيد والرصيد", sums)
            big = orders[0]
            screen.engineer.set_value(db.fetch_value("SELECT engineer_id FROM acc.projects WHERE id = %s", [big]))
            screen.order.set_value(big)
            show("أكبر أمر", [timed(lambda: (screen.set_period(date(2027, 1, 1), date(2027, 1, 31)), screen._refresh_side()))[1]
                              for _ in range(8)])
            screen.mode = "view"
            show("نافذة البحث", [timed(lambda: CommissionSearchDialog(service, screen.format_cell, screen).close())[1] for _ in range(8)])
            show("بحث بكلمة: العدد", [timed(lambda: service.count_commissions(None, None, "all", "وهمي 7"))[1] for _ in range(12)])
            show("بحث بكلمة: الصفحة", [timed(lambda: service.list_commissions(None, None, "all", "وهمي 7"))[1] for _ in range(12)])
            screen.close()
            raise Rollback
    except Rollback:
        pass
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    assert version >= 77 or db.fetch_value("SELECT to_regclass('sales.engineer_commissions')") is None
    print("\nرجعت زي ما كانت ·", "القيود = النسب ✅" if not wrong else f"⚠️ مختلف: {wrong}", f"· الوقت كله {time.perf_counter() - began:.0f} ث")


if __name__ == "__main__":
    main()
