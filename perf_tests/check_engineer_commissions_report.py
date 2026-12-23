"""تقرير «صرف نسب مهندسين المبيعات» على المليون مستند: السرعة، ومطابقته لتقرير الربحية وشاشة السداد.

كله (0075–0078 ومهندسين وآلاف حركات الصرف والسداد الوهمية بقيودها) جوه transaction واحدة بترجع (ROLLBACK).
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_commissions_report.py
"""
from __future__ import annotations

import sys
import time
from datetime import date
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_engineer_commissions import show  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

ENGINEERS, ORDERS, PAYMENTS, ROUNDS = 50, 500, 2000, 10
DOC = "engineer_commission"
TODAY = date(2026, 12, 23)
TWO, YEAR = (date(2026, 11, 1), date(2026, 12, 31)), (date(2026, 1, 1), date(2026, 12, 31))


def seed(cur) -> list[int]:                    # noqa: ANN001
    """500 أمر × 12 شهر = 6,000 حركة مترحّلة بقيودها، و2,000 دفعة."""
    one = lambda sql: next(iter(cur.execute(sql).fetchone().values()))  # noqa: E731
    cost = one("SELECT account_id FROM acc.default_accounts WHERE key = 'eng_commission'")
    due = one("SELECT account_id FROM acc.default_accounts WHERE key = 'eng_payable'")
    cash = one("SELECT account_id FROM cash.treasuries ORDER BY id LIMIT 1")
    cur.execute("INSERT INTO party.sales_engineers (seq, name_ar) SELECT (SELECT coalesce(max(seq), 0) FROM party.sales_engineers) + n, "
                "'مهندس وهمي ' || n FROM generate_series(1, %s) n", [ENGINEERS])
    ids = [r["id"] for r in cur.execute("SELECT id FROM party.sales_engineers WHERE name_ar LIKE 'مهندس وهمي %' ORDER BY id").fetchall()]
    cur.execute("UPDATE acc.projects SET engineer_id = (%s::int[])[1 + id %% %s], commission_percent = 3, commission_basis = 'revenue' "
                "WHERE id IN (SELECT id FROM acc.projects WHERE status <> 'cancelled' ORDER BY id LIMIT %s)", [ids, ENGINEERS, ORDERS])
    cur.execute("""
        INSERT INTO sales.engineer_commissions (commission_date, project_id, engineer_id, date_from, date_to, basis, percent, revenue,
                                                cost, profit, period_amount, total_amount)
        SELECT (make_date(2026, m, 1) + interval '1 month - 1 day')::date, p.id, p.engineer_id, make_date(2026, m, 1),
               (make_date(2026, m, 1) + interval '1 month - 1 day')::date, 'revenue', 3, r, 0, r, r * 0.03, r * 0.03
          FROM acc.projects p, generate_series(1, 12) m, LATERAL (SELECT ((p.id + m) %% 90 + 10) * 100 AS r) x
         WHERE p.engineer_id = ANY(%s) ORDER BY m, p.id""", [ids])
    # الترحيل بيصرف رقم من العدّاد لكل حركة، وبعده القيود مرة واحدة.
    cur.execute("UPDATE sales.engineer_commissions SET status = 'posted' WHERE engineer_id = ANY(%s)", [ids])
    cur.execute(f"""
        INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description, source_type, source_id, source_no)
        SELECT commission_date, fiscal_year_id, 'نسبة وهمية', '{DOC}', id, commission_no FROM sales.engineer_commissions
         WHERE engineer_id = ANY(%s)""", [ids])
    cur.execute(f"""
        INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, engineer_id, project_id, cost_center_id)
        SELECT j.id, n, CASE n WHEN 1 THEN %s ELSE %s END, CASE n WHEN 1 THEN c.total_amount ELSE 0 END,
               CASE n WHEN 1 THEN 0 ELSE c.total_amount END, CASE n WHEN 2 THEN c.engineer_id END, c.project_id, p.cost_center_id
          FROM acc.journal_entries j JOIN sales.engineer_commissions c ON c.id = j.source_id JOIN acc.projects p ON p.id = c.project_id,
               generate_series(1, 2) n
         WHERE j.source_type = '{DOC}'""", [cost, due])
    cur.execute(f"UPDATE acc.journal_entries SET status = 'posted' WHERE source_type = '{DOC}'")
    paid = [r["id"] for r in cur.execute(
        "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) SELECT date '2026-02-01' + n %% 300, (SELECT id FROM "
        "core.fiscal_years WHERE '2026-02-01' BETWEEN start_date AND end_date), 'دفعة وهمية' FROM generate_series(1, %s) n RETURNING id",
        [PAYMENTS]).fetchall()]
    cur.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, engineer_id) "
                "SELECT e, n, CASE n WHEN 1 THEN %s ELSE %s END, CASE n WHEN 1 THEN 90 ELSE 0 END, CASE n WHEN 1 THEN 0 ELSE 90 END, "
                "CASE n WHEN 1 THEN (%s::int[])[1 + e %% %s] END FROM unnest(%s::int[]) e, generate_series(1, 2) n",
                [due, cash, ids, ENGINEERS, paid])
    cur.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = ANY(%s)", [paid])
    cur.execute("ANALYZE acc.projects, party.sales_engineers, sales.engineer_commissions, acc.journal_entries, acc.journal_lines")
    return ids


class Shared:
    """اتصال الطباعة المستقل مش شايف بيانات الـ transaction المفتوحة ← نفس الاتصال من غير ما يتقفل."""

    def __init__(self, db) -> None:            # noqa: ANN001
        self._db = db

    def __getattr__(self, name):               # noqa: ANN001, ANN204
        return getattr(self._db, name)

    def close(self) -> None:
        pass


def print_click(app, screen, db) -> tuple[float, float, int, str]:                    # noqa: ANN001
    """ضغطة «طباعة / PDF» الحقيقية ← (أول صفحة مرسومة، الملف كله) بالمللي، وعدد الصفحات ونص آخر صفحة."""
    import pymupdf
    from PySide6.QtCore import QSize, QTimer

    from app.printing import statement_job
    from app.ui.common import messages
    from app.ui.common.statement_preview import StatementPreview

    accept, got, errors = StatementPreview.accept_pdf, {}, []

    def receive(dialog, data, complete):       # noqa: ANN001
        accept(dialog, data, complete)
        if "first" not in got:
            assert not dialog.document.render(0, QSize(1122, 794)).isNull()
            got["first"] = (time.perf_counter() - start) * 1000
        if complete:
            got["all"] = (time.perf_counter() - start) * 1000
            assert dialog.output_allowed() and dialog.done_rows == len(screen.result["rows"])
            with pymupdf.open(dialog.store.parts[-1][0]) as doc:
                got["pages"], got["last"] = dialog.pages, doc[-1].get_text()
            QTimer.singleShot(0, dialog.accept)

    with (patch.object(statement_job, "Database", lambda _settings: Shared(db)), patch.object(StatementPreview, "accept_pdf", receive),
          patch.object(messages, "show_error", lambda _p, _t, exc: errors.append(exc))):
        start = time.perf_counter()
        screen.print_button.click()
    assert not errors and "all" in got, errors
    app.processEvents()
    return got["first"], got["all"], got["pages"], got["last"]


def main() -> None:
    began = time.perf_counter()
    common.banner()
    from PySide6.QtWidgets import QApplication

    from app.database.db import Tx
    from app.security.session import SESSION
    from app.services.company_service import CompanyService
    from app.services.engineer_commission_report_service import EngineerCommissionReportService
    from app.services.engineer_payment_service import EngineerPaymentService
    from app.services.project_profitability_service import ProjectProfitabilityService
    from app.ui.screens.engineer_commissions_report_screen import EngineerCommissionsReportScreen

    app = QApplication.instance() or QApplication([])
    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({**user, "is_admin": True}, set())
    version = db.fetch_value("SELECT max(version) FROM core.schema_migrations")
    real = Tx.execute                             # جوه transaction مفتوحة ماينفعش يتغيّر مستوى العزل
    Tx.execute = lambda self, q, p=None: 0 if str(q).startswith("SET TRANSACTION") else real(self, q, p)
    wrong = []

    def timed(action):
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
            service = EngineerCommissionReportService(db)

            print("\nالشاشة (الكل وآخر شهرين):")
            opens = []
            for _ in range(6):
                screen, ms = timed(lambda: (lambda w: (w.resize(1366, 700), w.show(), app.processEvents(), w)[3])(
                    EngineerCommissionsReportScreen(service, today=TODAY)))
                opens.append(ms)
                rows = len(screen.result["rows"])
                screen.close()
            show(f"فتح الشاشة ({rows:,} سطر)", opens)
            screen = EngineerCommissionsReportScreen(service, today=TODAY)
            show("من أول السنة (6,000 سطر)", [timed(lambda: screen._set_period("year"))[1] for _ in range(ROUNDS)])
            show("الصفحة الجاية", [timed(lambda: screen._page(1))[1] for _ in range(ROUNDS)])

            print("\nزرار «طباعة / PDF»:")
            CompanyService(db).seed_logo()
            for label, key, rounds in (("آخر شهرين", "two", 4), ("السنة", "year", 2)):
                screen._set_period(key)
                clicks = [print_click(app, screen, db) for _ in range(rounds)]
                name = f"{label} ({len(screen.result['rows']):,} سطر · {clicks[0][2]:,} صفحة)"
                show(f"{name} أول صفحة", [c[0] for c in clicks])
                show(f"{name} الملف كله", [c[1] for c in clicks])
                if any(f"{screen.result[k]:,.2f}" not in c[3] for c in clicks for k in ("revenue", "value", "settled")):
                    wrong.append(f"إجمالي الورقة ({label})")
            screen.close()

            print("\nService:")
            for label, period, extra in (("الكل شهرين", TWO, {}), ("الكل سنة", YEAR, {}), ("مهندس سنة", YEAR, {"engineer_id": ids[3]})):
                show(label, [timed(lambda: service.report(*period, **extra))[1] for _ in range(ROUNDS)])
            show("قايمة المهندسين", [timed(service.engineers)[1] for _ in range(ROUNDS)])
            show("قايمة الأوامر", [timed(service.orders)[1] for _ in range(ROUNDS)])
            for name, call in (("السطور", lambda: service.repository.rows(*TWO, None, None, db)),
                               ("حسابات المهندسين", lambda: service.repository.accounts(ids, db)),
                               ("بند الربحية", lambda: service.repository.profit_item(*TWO, None, db))):
                show(f"  استعلام {name}", [timed(call)[1] for _ in range(5)])

            r, year = service.report(*TWO), service.report(*YEAR)
            if not r["value"] or r["value"] + r["manual"] != ProjectProfitabilityService(db).report(*TWO)["commission"]:
                wrong.append("الربحية")
            payments = EngineerPaymentService(db)
            for e in ids[:10]:
                mine = {x["commission_id"]: x["settled"] for x in year["rows"] if x["engineer_id"] == e}
                if not any(mine.values()) or mine != {m["source_id"]: m["settled"] for m in payments.movements(e) if m["source_type"] == DOC}:
                    wrong.append(f"المسدد {e}")
            raise Rollback
    except Rollback:
        pass
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    assert version >= 78 or db.fetch_value("SELECT to_regclass('cash.engineer_payments')") is None
    print("\nرجعت زي ما كانت ·", "مطابق للربحية وشاشة السداد ✅" if not wrong else f"⚠️ مختلف: {wrong}",
          f"· الوقت كله {time.perf_counter() - began:.0f} ث")


if __name__ == "__main__":
    main()
