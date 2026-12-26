"""كروت الأرصدة في الواجهة الرئيسية على قاعدة الاختبار: أول فتح · التكرار · فتح النافذة · والمطابقة مع كشوف الحسابات.

    py -3.11 perf_tests/check_home_cards.py

الواجهة نفسها مابتستناش الحساب (في الخلفية) ← «الواجهة ظهرت» هو اللي المستخدم بيحس بيه. قراية بس.
الصلاحيات الجديدة مش محتاجة سكريبت القاعدة هنا: المدير مسموح له بكل حاجة.
"""
import common

from time import perf_counter as clock

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def main():
    app = QApplication.instance() or QApplication([])
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    from app.services.customer_statement_service import CustomerStatementService
    from app.services.home_cards_service import HomeCardsService
    from app.services.supplier_statement_service import SupplierStatementService
    from app.ui.main_window import MainWindow

    def settle(panel, start):
        first = None
        while panel.feed.running:
            QTest.qWait(5)
            if first is None and panel._got:
                first = clock()-start
        return first, clock()-start

    for label, service in (("من غير كروت", None), ("بالكروت", HomeCardsService(db)), ("من غير كروت", None),
                           ("بالكروت", HomeCardsService(db))):
        start = clock()
        window = MainWindow(photo_provider=lambda: None, cards_service=service)
        window.resize(1366, 700)
        window.show()
        app.processEvents()
        text = f"{label}: الواجهة ظهرت {clock()-start:.3f} ث"
        if service is not None:
            panel = window.home_page.cards
            text += " · أول كارت {:.2f} · التلاتة {:.2f}".format(*settle(panel, start))
            times = []
            for _ in range(3):
                start = clock()
                panel.refresh()
                times.append(round(settle(panel, start)[1], 2))
            text += f" · التكرار {times}"
        print(text, flush=True)
        if service is None:
            window._quitting = True
            window.close()
    for key in panel.cards:
        start = clock()
        panel.open_details(key)
        app.processEvents()
        opened = clock()-start
        start = clock()
        panel.dialog.search.setText("1")
        app.processEvents()
        print(key, f"{len(panel.data[key]['rows']):,} سطر · النافذة {opened:.3f} ث · البحث {clock()-start:.3f} ث", flush=True)
        panel.dialog.close()
    day = panel.data["customers_due"]["day"]
    for key, service in (("customers_due", CustomerStatementService), ("suppliers_due", SupplierStatementService)):
        assert panel.data[key]["total"] == service(db).statement(None, day, day)["end"], key
    ledger = db.fetch_value("SELECT coalesce(sum(l.debit-l.credit), 0) FROM acc.journal_lines l JOIN acc.journal_entries e "
                            "ON e.id = l.entry_id WHERE e.status = 'posted' AND l.employee_id IS NOT NULL "
                            "AND e.entry_date <= %s", [day])
    assert panel.data["employees_custody"]["total"] == ledger
    print("كله مطابق لكشوف الحسابات ودفتر اليومية")
    window._quitting = True
    window.close()
    db.close()


if __name__ == "__main__":
    main()
