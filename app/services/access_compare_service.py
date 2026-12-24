"""المطابقة بعد نقل الأكسس بسعر التكلفة المختار (المرحلتين 6 و10) — **قراية بس**.

* ``stock``: رصيد كل (صنف + فاتورة/بيان + سعر تكلفة) في البرنامج قصاد استعلام الأكسس «Q-store»، وكل فرق معاه سببه من أثر
  سطور النقل نفسها (``StockTrace``). فرق مالوش سبب = ``unexplained`` ولازم يبقى فاضي.
* ``books`` و``differences``: أرصدة العملاء والموردين والخزينة والبنوك وربح كل سنة قصاد قاعدة تانية (قبل النقل الجديد).
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.access_compare_repository import AccessCompareRepository
from app.services.access_cost_match import HOW
from app.services.access_import_docs import Q4, Q6, AccessDocsImport, exact, kind_of
from app.services.access_import_stock import NO_COST, AccessStockImport
from app.services.permission_service import PermissionService

ZERO = Decimal(0)
VIEW = "rep.stock_valuation.view"
REASONS = {**HOW, "kind": "نوع البضاعة مختلف", NO_COST: "جرد من غير سعر أو نوع في الأكسس ← آخر تكلفة شراء",
           "virtual": "شراء للمخزن الوهمي", "discount_line": "سطر خصم (سعر سالب) الأكسس بيعدّه بضاعة",
           "account_close": "«تقفيل حساب» مورد (قيد تسوية مش بضاعة)", "dropped": "كمية صفر أو سالبة", "not_imported": "المستند مااتنقلش", "deleted": "صنف ممسوح من الأكسس", "uncounted": "الأكسس مابيعدّوش في الرصيد"}
Key = tuple[int, str | None, Decimal]


def read_q_store(path: str) -> list[tuple[Any, Any, Any, Any]]:
    """استعلام رصيد الأكسس نفسه (الصنف · النوع · السعر · الرصيد) — بـ DAO، لأن درايفر ODBC مابيفهمش نص «q05»."""
    import win32com.client  # noqa: PLC0415 - مطلوب للمطابقة بس

    db = win32com.client.Dispatch("DAO.DBEngine.120").OpenDatabase(path, False, True)          # قراية بس
    try:
        rs = db.OpenRecordset("SELECT code_id, type123, price, bal FROM [Q-store]", 4)         # 4 = لقطة
        rows: list[tuple[Any, Any, Any, Any]] = []
        while not rs.EOF:
            rows += zip(*rs.GetRows(5000))
        rs.Close()
        return rows
    finally:
        db.Close()


class AccessCompareService:
    def __init__(self, db: Database | None = None, repository: AccessCompareRepository | None = None) -> None:
        self.db = db or get_db()
        self.repo = repository or AccessCompareRepository()

    def stock(self, docs: dict[str, list[dict]], stock: dict[str, list[dict]],
              q_store: list[tuple[Any, Any, Any, Any]]) -> dict[str, Any]:
        PermissionService.require(VIEW)
        items = self.repo.items(self.db)
        traces = [*AccessDocsImport(self.db).plan(docs)[1], *AccessStockImport(self.db).plan(stock)[1]]
        access: dict[Key, Decimal] = defaultdict(Decimal)
        program: dict[Key, Decimal] = defaultdict(Decimal)
        for item, kind, price, balance in q_store:
            access[(int(item), kind_of(kind), exact(price, Q6))] += exact(balance, Q4)
        for r in self.repo.layers(self.db):
            program[(int(r["access_id"]), r["stock_kind"], r["cost"])] += r["qty"]
        planned_access: dict[Key, Decimal] = defaultdict(Decimal)
        planned_program: dict[Key, Decimal] = defaultdict(Decimal)
        reasons: dict[Key, set[str]] = defaultdict(set)
        for t in traces:
            a, p = (t.item, *t.access[:2]), (t.item, *t.program[:2])
            planned_access[a] += t.access[2]
            planned_program[p] += t.program[2]
            if (a, t.access[2]) != (p, t.program[2]) and (t.access[2] or t.program[2]):
                why = self._reason(t)
                reasons[a].add(why)
                reasons[p].add(why)
        rows, unexplained = [], []
        for key in sorted({*access, *program, *planned_access, *planned_program}, key=lambda k: (k[0], k[1] or "", k[2])):
            a, p = access.get(key, ZERO), program.get(key, ZERO)
            row = {**self._item(items, key[0]), "kind": key[1], "cost": key[2], "access": a, "program": p, "diff": p - a,
                   "planned": planned_program.get(key, ZERO), "value": (p * key[2]).quantize(Decimal("0.01")), "reasons": sorted(reasons.get(key, ())) if p != a else []}
            if a or p:
                rows.append(row)
            # الكميات float في الأكسس ← فرق أقل من 0.001 في المجموع تقريب مش حركة
            if abs(a - planned_access.get(key, ZERO)) >= Decimal("0.001") or p != planned_program.get(key, ZERO):
                unexplained.append(row)
        totals: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
        for r in rows:
            totals[r["access_id"]][0] += r["access"]
            totals[r["access_id"]][1] += r["program"]
        return {"rows": rows, "unexplained": unexplained,
                "same": sum(1 for r in rows if r["diff"] == 0),
                "different": [r for r in rows if r["diff"]],
                "negatives": [r for r in rows if r["program"] < 0],
                "access_negatives": sum(1 for r in rows if r["access"] < 0),
                "items_total": len(totals),
                "items": [{**self._item(items, i), "access": a, "program": p, "diff": p - a}
                          for i, (a, p) in sorted(totals.items()) if a != p],
                "unmatched": [{**self._item(items, t.item), "ref": t.ref, "line": t.line, "kind": t.program[0],
                               "cost": t.program[1], "qty": t.program[2], "reasons": [t.how]}
                              for t in traces if t.how in ("other", "none", NO_COST)]}

    @staticmethod
    def _reason(t: Any) -> str:
        if t.how in (NO_COST, "virtual", "discount_line", "account_close", "dropped", "not_imported", "deleted"):
            return t.how
        if not t.access[2]:
            return "uncounted"
        return "kind" if t.access[0] != t.program[0] else t.how

    @staticmethod
    def _item(items: dict[int, dict], access_id: int) -> dict[str, Any]:
        item = items.get(access_id, {})
        return {"access_id": access_id, "code": item.get("code", ""), "name": item.get("name", "")}

    # ------------------------------------------------------------------ الحسابات
    def books(self, access_only: bool = False) -> dict[str, Any]:
        """أرصدة الأطراف والنقدية وربح كل سنة. ``access_only`` = من غير اللي اتعمل من البرنامج نفسه (مالوش أصل في الأكسس)."""
        PermissionService.require(VIEW)
        profit: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"revenue": ZERO, "cogs": ZERO, "other": ZERO})
        for r in self.repo.profit(self.db, access_only):
            profit[r["year_code"]][r["part"]] = r["amount"] if r["part"] == "revenue" else -r["amount"]
        for year in profit.values():
            year["net"] = year["revenue"] - year["cogs"] - year["other"]
        return {"balances": self.repo.balances(self.db, access_only), "profit": dict(profit),
                "health": self.repo.health(self.db)}

    @staticmethod
    def differences(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
        old, new = ({(r["type"], r["code"]): r for r in books["balances"]} for books in (before, after))
        out = []
        for key in sorted({*old, *new}):
            b, a = (side[key]["balance"] if key in side else ZERO for side in (old, new))
            if a != b:
                out.append({"type": key[0], "code": key[1], "name": (new.get(key) or old[key])["name"], "before": b,
                            "after": a, "diff": a - b})
        return out
