"""تأكيد إن البيانات الوهمية مترابطة ومتوازنة (قراءة بس).

    py -3.11 perf_tests/verify.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

CHECKS = [
    ("القيود المرحّلة متوازنة (مدين = دائن لكل قيد)",
     "SELECT count(*) FROM (SELECT e.id FROM acc.journal_entries e JOIN acc.journal_lines l ON l.entry_id = e.id "
     "WHERE e.status = 'posted' GROUP BY e.id HAVING sum(l.debit) <> sum(l.credit)) x", 0),
    ("إجمالي دفتر اليومية متوازن (الفرق)",
     "SELECT coalesce(sum(l.debit) - sum(l.credit), 0) FROM acc.journal_lines l "
     "JOIN acc.journal_entries e ON e.id = l.entry_id WHERE e.status = 'posted'", 0),
    ("فواتير البيع المرحّلة من غير قيد",
     "SELECT count(*) FROM sales.sales_invoices s WHERE s.status = 'posted' AND NOT EXISTS (SELECT 1 FROM "
     "acc.journal_entries e WHERE e.source_type = 'sales_invoice' AND e.source_id = s.id AND e.status = 'posted')", 0),
    ("فواتير الشراء المرحّلة من غير قيد",
     "SELECT count(*) FROM purch.purchase_invoices s WHERE s.status = 'posted' AND NOT EXISTS (SELECT 1 FROM "
     "acc.journal_entries e WHERE e.source_type = 'purchase_invoice' AND e.source_id = s.id AND e.status = 'posted')", 0),
    ("سطور فواتير بيع من غير حركة مخزن",
     "SELECT count(*) FROM sales.sales_invoice_lines l JOIN sales.sales_invoices s ON s.id = l.invoice_id "
     "WHERE s.status = 'posted' AND NOT EXISTS (SELECT 1 FROM inv.stock_movements m WHERE m.item_id = l.item_id "
     "AND m.source_id = s.id AND m.source_type = 'sales_invoice')", 0),
    ("أرصدة مخزن بالسالب", "SELECT count(*) FROM inv.stock_balances WHERE qty < 0", 0),
    ("رصيد المخزن = مجموع الحركات",
     "SELECT count(*) FROM (SELECT b.item_id, b.warehouse_id, b.stock_kind, b.qty, coalesce(sum(m.qty), 0) AS mv "
     "FROM inv.stock_balances b LEFT JOIN inv.stock_movements m ON m.item_id = b.item_id AND "
     "m.warehouse_id = b.warehouse_id AND m.stock_kind = b.stock_kind GROUP BY 1, 2, 3, 4) x WHERE qty <> mv", 0),
    ("مسودات متبقية (المفروض كله مترحّل)",
     "SELECT (SELECT count(*) FROM sales.sales_invoices WHERE status <> 'posted') + "
     "(SELECT count(*) FROM purch.purchase_invoices WHERE status <> 'posted')", 0),
]

INFO = [
    ("المستندات حسب السنة",
     "SELECT extract(year FROM entry_date)::int AS y, count(*) FROM acc.journal_entries WHERE status = 'posted' "
     "GROUP BY 1 ORDER BY 1"),
    ("القيود حسب المصدر",
     "SELECT source_type, count(*) FROM acc.journal_entries GROUP BY 1 ORDER BY 2 DESC"),
    ("أعلى 3 عملاء رصيداً (مدين)",
     "SELECT c.name_ar, sum(l.debit - l.credit)::numeric(14,2) FROM acc.journal_lines l JOIN party.customers c "
     "ON c.id = l.customer_id GROUP BY 1 ORDER BY 2 DESC LIMIT 3"),
]


def main() -> None:
    common.banner()
    db = common.open_db()
    print("متصل بـ:", db.fetch_value("SELECT current_database()"))
    bad = 0
    for label, sql, want in CHECKS:
        try:
            got = db.fetch_value(sql)
        except Exception as exc:  # noqa: BLE001
            print(f"  ؟ {label}: {type(exc).__name__} {str(exc)[:150]}")
            continue
        ok = got == want
        bad += not ok
        print(f"  {'✅' if ok else '❌'} {label}: {got}")
    for label, sql in INFO:
        try:
            rows = db.fetch_all(sql)
            print(f"  · {label}: " + " · ".join(" ".join(str(v) for v in r.values()) for r in rows))
        except Exception as exc:  # noqa: BLE001
            print(f"  ؟ {label}: {type(exc).__name__} {str(exc)[:150]}")
    print("كله سليم ✅" if not bad else f"فيه {bad} مشكلة ❌")


if __name__ == "__main__":
    main()
