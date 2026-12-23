"""شاشة «سداد مهندسين المبيعات» على المليون مستند: الفتح واختيار المهندس والأرقام وإنت بتكتب والترحيل وإلغاؤه والبحث.

كله (0075–0078 ومهندسين ونسب وسداد وهميين) جوه transaction واحدة بترجع (ROLLBACK) ← قاعدة الاختبار زي ما هي.
    PYTHONUTF8=1 py -3.11 perf_tests/check_engineer_payment_screen.py
"""
from __future__ import annotations

import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
from check_engineer_commissions import show  # noqa: E402
from check_sales_engineers_screen import Rollback  # noqa: E402

ENGINEERS, HISTORY, HIS, ROUNDS = 50, 5000, 300, 15
DAY = date(2026, 12, 31)


def main() -> None:
    began = time.perf_counter()
    common.banner()
    from PySide6.QtWidgets import QApplication

    from app.database.db import Tx
    from app.security.session import SESSION
    from app.services.engineer_payment_service import EngineerPaymentService
    from app.services.posting_service import PostingLine
    from app.ui.screens.engineer_payments_screen import EngineerPaymentsScreen, PaymentSearchDialog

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
            for path in sorted((HERE.parent / "app/database/migrations").glob("00*.sql")):
                if 75 <= int(path.name[:4]) <= 78 and int(path.name[:4]) > version:
                    cur.execute(path.read_text(encoding="utf-8"))
            cur.execute("INSERT INTO party.sales_engineers (seq, name_ar) SELECT (SELECT coalesce(max(seq), 0) FROM party.sales_engineers) "
                        "+ n, 'مهندس وهمي ' || n FROM generate_series(1, %s) n", [ENGINEERS])
            ids = [r["id"] for r in cur.execute("SELECT id FROM party.sales_engineers WHERE name_ar LIKE 'مهندس وهمي %' ORDER BY id").fetchall()]
            source = {**cur.execute("SELECT t.id, t.name_ar, (SELECT count(*) FROM acc.journal_lines l WHERE l.account_id = t.account_id) AS lines "
                                    "FROM cash.treasuries t WHERE t.is_active AND t.currency_code = 'EGP' ORDER BY 3 DESC LIMIT 1").fetchone()}
            print(f"أكبر خزنة عليها {source['lines']:,} سطر")
            cur.execute("INSERT INTO cash.engineer_payments (payment_date, engineer_id, source_kind, treasury_id, amount, description) "
                        "SELECT date '2026-01-01' + n %% 300, (%s::int[])[1 + n %% %s], 'treasury', %s, 100 + n, 'دفعة وهمية ' || n "
                        "FROM generate_series(1, %s) n", [ids, ENGINEERS, source["id"], HISTORY])
            service, busy = EngineerPaymentService(db), ids[0]
            # حساب مهندس عليه مئات الحركات: قيود رصيد وسداد مترحّلة
            data = {"payment_date": DAY, "engineer_id": busy, "source_kind": "treasury", "source_id": source["id"], "amount": 10}
            for n in range(HIS):
                service.posting.post_document(Tx(cur), doc_type="engineer_opening", source_id=9_000_000 + n, source_no=f"وهمي {n}", entry_date=DAY,
                                              description="مستحق وهمي", lines=[PostingLine("payable", Decimal(1000), party=("engineer", busy)),
                                                                               PostingLine("opening", Decimal(1000))])
            cur.execute("ANALYZE cash.engineer_payments, party.sales_engineers")

            saves, posts, unposts = [], [], []
            for _ in range(ROUNDS):
                pid, ms = timed(lambda: service.save_payment(None, data))
                saves.append(ms)
                posts.append(timed(lambda: service.post(pid, accepted=service.figures(data, pid)))[1])
                unposts.append(timed(lambda: service.unpost(pid))[1])
                service.post(pid, accepted=service.figures(data, pid))
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE; SET CONSTRAINTS ALL DEFERRED")          # فحوص آخر الـ transaction كلها
            f = service.figures(data)
            if (f["due"], f["paid"]) != (HIS * 1000, ROUNDS * 10) or sum(r["rest"] for r in service.movements(busy)) != f["left"]:
                wrong.append(f)
            print("\nService:")
            show("حفظ مسودة", saves)
            show("ترحيل (بالأرقام والتنبيهات)", posts)
            show("إلغاء ترحيل", unposts)
            show("أرقام الكروت", [timed(lambda: service.figures(data))[1] for _ in range(12)])
            show(f"حساب المهندس ({HIS} حركة)", [timed(lambda: service.movements(busy))[1] for _ in range(12)])

            print("\nالشاشة:")
            opens = []
            for _ in range(6):
                screen, ms = timed(lambda: (lambda w: (w.show(), app.processEvents(), w)[2])(EngineerPaymentsScreen(service)))
                opens.append(ms)
                screen.close()
            show("فتح الشاشة", opens)
            screen = EngineerPaymentsScreen(service)
            screen.new_record()
            show("اختيار المهندس وكل الأرقام", [timed(lambda: (screen.engineer.set_value(i), screen._refresh_side()))[1] for i in ids[1:13]])
            show("مهندس عليه مئات الحركات", [timed(lambda: (screen.engineer.set_value(busy), screen.amount_edit.setText(str(n)),
                                                           screen._refresh_side()))[1] for n in range(100, 112)])
            screen.mode = "view"
            show("نافذة البحث", [timed(lambda: PaymentSearchDialog(service, screen.format_cell, screen).close())[1] for _ in range(8)])
            show("بحث بكلمة: العدد", [timed(lambda: service.count_payments(None, None, "all", "وهمي 7"))[1] for _ in range(12)])
            show("بحث بكلمة: الصفحة", [timed(lambda: service.list_payments(None, None, "all", "وهمي 7"))[1] for _ in range(12)])
            screen.close()
            raise Rollback
    except Rollback:
        pass
    assert db.fetch_value("SELECT max(version) FROM core.schema_migrations") == version
    assert version >= 78 or db.fetch_value("SELECT to_regclass('cash.engineer_payments')") is None
    print("\nرجعت زي ما كانت ·", "الأرقام مظبوطة ✅" if not wrong else f"⚠️ مختلف: {wrong}", f"· الوقت كله {time.perf_counter() - began:.0f} ث")


if __name__ == "__main__":
    main()
