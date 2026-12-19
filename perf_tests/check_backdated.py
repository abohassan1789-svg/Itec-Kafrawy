"""الحفظ بتاريخ قديم (المرحلة 10): إعادة حساب التكلفة بعد التعديل بتكتب نفس اللي الأصلي بيكتبه؟ وبقت أسرع قد إيه؟

    py -3.11 perf_tests/check_backdated.py [rounds]

كل حالة بتتعمل بدفتر المخزون الأصلي (git show HEAD) وبالجديد **من نفس حالة القاعدة بالظبط**: جوه transaction بترجع
بعد القراية (مابيسيبش أثر في erp_perf_test) · كل قياس على اتصال جديد · المقارنة على كل حركات الأصناف (كل الأعمدة)
والأرصدة ومتوسطات التكلفة، ومع فاتورة البيع: المستند والسطور والقيود والسجل كمان.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

import psycopg  # noqa: E402

import check_stock_docs as base  # noqa: E402

OLD_DAY = dt.date(2022, 6, 1)
_count = [0]
_real_execute = psycopg.Cursor.execute


def _counting(self, query, params=None, **kw):
    _count[0] += 1
    return _real_execute(self, query, params, **kw)


psycopg.Cursor.execute = _counting


def ledgers(db):
    from app.services.stock_ledger_service import StockLedgerService
    old_service = base.original("app/services/stock_ledger_service.py", "StockLedgerService")
    old_repo = base.original("app/repositories/stock_ledger_repository.py", "StockLedgerRepository")
    return {"الأصلي": lambda: old_service(db, repository=old_repo(db)), "الجديد": lambda: StockLedgerService(db)}


def chain(db, items):
    """كل حركات الأصناف + الأرصدة + المتوسطات ← بصمة (الحركة الجديدة من غير رقمها التعريفي ووقتها)."""
    moves = db.fetch_all(
        "SELECT CASE WHEN created_at >= now() THEN NULL ELSE id END AS id, source_type, "
        "CASE WHEN created_at >= now() THEN NULL ELSE source_id END AS source_id, line_no, movement_date, item_id, "
        "warehouse_id, stock_kind, qty, cost_mode, given_cost, is_virtual, unit_cost, value, booked_value, "
        "kind_qty_after, kind_value_after, avg_cost_after, wh_qty_after, day_seq FROM inv.stock_movements "
        "WHERE item_id = ANY(%s) ORDER BY item_id, movement_date, day_seq, stock_movements.id", [items])
    balances = db.fetch_all("SELECT item_id, warehouse_id, stock_kind, qty FROM inv.stock_balances WHERE item_id = ANY(%s) "
                            "ORDER BY 1, 2, 3", [items])
    costs = db.fetch_all("SELECT item_id, stock_kind, qty, value, avg_cost, last_date FROM inv.item_costs "
                         "WHERE item_id = ANY(%s) ORDER BY 1, 2", [items])
    return {"حركات الأصناف": moves, "أرصدة الأصناف": balances, "متوسطات التكلفة": costs}


def fingerprint(rows) -> str:
    return f"{len(rows)} صف · " + hashlib.sha1(repr(rows).encode("utf-8")).hexdigest()[:12]


def run(db, make_ledger, case):
    """الحالة على اتصال جديد جوه transaction بترجع ← (اللي اتكتب، الثواني، عدد الاستعلامات، كام حركة اتغيّرت)."""
    db.close()
    db.execute("SET statement_timeout = 0")
    before = {r["id"]: r for r in db.fetch_all(
        "SELECT id, unit_cost, value, kind_qty_after, kind_value_after, avg_cost_after, wh_qty_after, day_seq "
        "FROM inv.stock_movements WHERE item_id = ANY(%s)", [case["items"]])}
    ledger = make_ledger()
    with db.transaction():
        _count[0] = 0
        start = time.perf_counter()
        read = case["run"](db, ledger)
        secs, queries = time.perf_counter() - start, _count[0]
        got = {**chain(db, case["items"]), **read()}
        changed = sum(1 for r in db.fetch_all(
            "SELECT id, unit_cost, value, kind_qty_after, kind_value_after, avg_cost_after, wh_qty_after, day_seq "
            "FROM inv.stock_movements WHERE item_id = ANY(%s)", [case["items"]]) if before.get(r["id"], r) != r)
        raise psycopg.Rollback
    return got, secs, queries, changed


class _Tx:
    """نفس واجهة ``Tx`` فوق الـ transaction المفتوحة (الدفتر بيتنادى جوه transaction المستند)."""

    def __init__(self, db):
        self.execute, self.fetch_all, self.fetch_one, self.fetch_value = db.execute, db.fetch_all, db.fetch_one, db.fetch_value


def cases(db):
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.services.stock_ledger_service import StockLine

    wh = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
    top = [r["item_id"] for r in db.fetch_all(
        "SELECT item_id FROM inv.stock_movements WHERE warehouse_id = %s GROUP BY 1 ORDER BY count(*) DESC LIMIT 3", [wh])]
    vat = db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
    customer = db.fetch_value("SELECT id FROM party.customers WHERE NOT is_system ORDER BY id LIMIT 1")
    sale = {"invoice_date": OLD_DAY, "customer_id": customer, "warehouse_id": wh, "currency_code": "EGP",
            "pay_kind": "credit", "due_date": OLD_DAY,
            "lines": [{"item_id": top[0], "qty": "1", "unit_price": "100", "tax_code_id": vat}]}

    def save_sale(db, ledger):
        audit_from = db.fetch_value("SELECT coalesce(max(id), 0) FROM sec.audit_log")
        doc = SalesInvoiceService(db, ledger=ledger).save_draft(None, sale, post=True)

        def read():
            got = base.written(db, "sale", doc, audit_from, top[:1])
            got.pop("أرصدة الأصناف")
            return got
        return read

    def purchase(items):
        def go(db, ledger):
            lines = [StockLine(i, wh, 7, "invoice", unit_cost="12.345678") for i in items]
            out = ledger.post(_Tx(db), doc_type="purchase_invoice", source_id=2_000_000_000, source_no="PERF-OLD",
                              movement_date=OLD_DAY, lines=lines, allow_negative=True)
            return lambda: {"اللي رجع للمستند": [{k: v for k, v in r.items() if k != "movement_id"} for r in out]}
        return go

    old_doc = db.fetch_one(
        "SELECT source_id FROM inv.stock_movements WHERE item_id = %s AND source_type = 'purchase_invoice' "
        "AND movement_date < %s ORDER BY movement_date, id LIMIT 1", [top[0], OLD_DAY])
    doc_items = [r["item_id"] for r in db.fetch_all(
        "SELECT DISTINCT item_id FROM inv.stock_movements WHERE source_type = 'purchase_invoice' AND source_id = %s",
        [old_doc["source_id"]])]

    def remove(db, ledger):
        done = ledger.remove(_Tx(db), doc_type="purchase_invoice", source_id=old_doc["source_id"], allow_negative=True)
        return lambda: {"اتمسح": [done]}

    return [{"name": "فاتورة بيع بتاريخ قديم (2022) لأكتر صنف حركة", "items": top[:1], "run": save_sale},
            {"name": "شراء بتاريخ قديم لنفس الصنف (المتوسط كله بيتغيّر)", "items": top[:1], "run": purchase(top[:1])},
            {"name": "شراء بتاريخ قديم لأكتر 3 أصناف حركة", "items": top, "run": purchase(top)},
            {"name": "إلغاء شراء قديم (مسح حركاته)", "items": doc_items, "run": remove}]


def main() -> int:
    rounds = int(next((a for a in sys.argv[1:] if a.isdigit()), 3))
    common.banner()
    db = common.open_db()
    common.login_admin(db)
    makers = ledgers(db)
    bad = 0
    for case in cases(db):
        times: dict[str, list[float]] = {k: [] for k in makers}
        info: dict[str, tuple] = {}
        got: dict[str, dict] = {}
        for _ in range(rounds):
            for label, make in makers.items():
                result, secs, queries, changed = run(db, make, case)
                times[label].append(secs)
                info[label] = (queries, changed)
                got[label] = {part: fingerprint(rows) for part, rows in result.items()}
                detail = result
                if label == "الأصلي":
                    reference = detail
                elif detail != reference:
                    for part in detail:
                        if detail[part] != reference[part]:
                            diffs = [(a, b) for a, b in zip(reference[part], detail[part]) if a != b][:3]
                            print(f"  ❌ {case['name']} · {part}: {len(reference[part])} / {len(detail[part])} صف", diffs)
                del result, detail
        same = got["الأصلي"] == got["الجديد"] and all(not v.startswith("0 صف") for k, v in got["الأصلي"].items()
                                                         if k in ("حركات الأصناف", "متوسطات التكلفة"))
        bad += not same
        old, new = (statistics.median(times[k]) for k in ("الأصلي", "الجديد"))
        print(f"{'✅' if same else '❌'} {case['name']}\n"
              f"     الأصلي {old:.3f}ث ({info['الأصلي'][0]} استعلام) ← الجديد {new:.3f}ث ({info['الجديد'][0]} استعلام)"
              f" · حركات اتغيّرت {info['الأصلي'][1]} / {info['الجديد'][1]} · كل المرات: "
              + " | ".join(f"{k} " + " ".join(f"{t:.2f}" for t in v) for k, v in times.items()), flush=True)
        print("     " + " · ".join(f"{k}: {v}" for k, v in got["الأصلي"].items()), flush=True)
    print("كله مطابق ✅" if not bad else f"فيه {bad} حالة مش مطابقة ❌")
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
