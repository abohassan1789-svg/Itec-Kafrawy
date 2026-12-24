"""نقل تسويات الجرد من الأكسس (المرحلة 11 — ردود المستخدم 2026-12-10) زي رصيد المخزون في الأكسس («Q-store»):

* ``Gard2`` (عجز / زيادة بنوع فاتورة / بيان وتكلفة — **من غير تاريخ**) ← **تسوية مباشرة واحدة بتاريخ 2026-03-24**
  (اليوم اللي قبل أول جرد متسجّل بتاريخ) · ``GARD`` نسخة قديمة منه والأكسس ماكانش بيحسبه ← مابيتنقلش.
* ``3hoda`` (الجرد بالتاريخ — السطور اللي فيها فرق بس) ← **تسوية مباشرة لكل تاريخ** بالفرق ±.
* السطر = الصنف + النوع (الفاضي = فاتورة) + الكمية (الصنف المتكرر بنفس النوع بيتجمع، وكل سعر
  تكلفة لوحده في توزيع الفرق) · السبب «فرق عد» · التكلفة من الأكسس (ولو مفيش ← آخر تكلفة شراء للصنف، ولو مااتشراش خالص ←
  صفر زي الأكسس) · المخزن الرئيسي · العجز / الزيادة على 5205 بتكلفتهم (خدمة الجرد نفسها).
* الصنف الممسوح من الأكسس مابيتنقلش (زي الفواتير) · الموقوف بيتنشّط جوه transaction المستند بس.
* **شراء «وهمي»** (``purchaseHead.Raassy`` = وهمى — الأكسس كان بيحطه في المخزن الوهمي): الفاتورة اتنقلت على الرئيسي ←
  **تحويل للمخزن الوهمي بتاريخ الفاتورة** بنفس الأصناف والكميات وتكلفة الشراء (رد المستخدم) — قيد التحويل (محرك الترحيل):
  مدين «بضاعة المخزن الوهمي» / دائن المخزون. التحويلات قبل التسويات.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.access_stock_repository import AccessStockRepository
from app.services.access_import_docs import KIND, as_int, fix_date
from app.services.brand_service import clean_name

GARD2_DATE = dt.date(2026, 3, 24)
Q4 = Decimal("0.0001")
Q6 = Decimal("0.000001")


def read_access_stock(path: str) -> dict[str, list[dict[str, Any]]]:
    import pyodbc  # noqa: PLC0415 - مطلوب للنقل بس

    conn = pyodbc.connect(f"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};ReadOnly=1")
    try:
        cur = conn.cursor()

        def rows(sql: str) -> list[dict[str, Any]]:
            cur.execute(sql)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        return {"virtual": [int(r[0]) for r in cur.execute(
                    "SELECT id FROM purchaseHead WHERE Raassy = 'وهمى'").fetchall()],
                "Gard2": rows("SELECT id, codeID AS item, qTY2 AS qty, TypeFatora AS kind, PriceCost AS cost "
                              "FROM Gard2"),
                "3hoda": rows("SELECT id, date123 AS d, partNumber AS item, count1 AS qty, TypeInv AS kind, "
                              "priceCost AS cost FROM [3hoda] WHERE count1 <> 0")}
    finally:
        conn.close()


@dataclass
class StockReport:
    counts: int = 0
    lines: int = 0
    transfers: int = 0
    skipped_done: int = 0
    deleted_items: set[int] = field(default_factory=set)

    def lines_text(self) -> list[str]:
        out = [f"تحويلات للمخزن الوهمي (شراء «وهمي»): {self.transfers}",
               f"تسويات جرد اتنقلت: {self.counts} مستند ({self.lines} سطر)"]
        if self.skipped_done:
            out.append(f"اتعدّوا (اتنقلوا قبل كده): {self.skipped_done}")
        if self.deleted_items:
            out.append(f"أصناف ممسوحة من الأكسس (سطورها اتسابت): {len(self.deleted_items)}")
        return out


class AccessStockImport:
    def __init__(self, db: Database | None = None, repository: AccessStockRepository | None = None) -> None:
        from app.services.stock_count_service import StockCountService  # noqa: PLC0415
        from app.services.stock_transfer_service import StockTransferService  # noqa: PLC0415

        self.db = db or get_db()
        self.repo = repository or AccessStockRepository()
        self.service = StockCountService(self.db)
        self.transfers = StockTransferService(self.db)

    def _virtual(self, access_ids: list[int], report: StockReport) -> None:
        """بضاعة الشراء «الوهمي» ← تحويل من الرئيسي للوهمي بتاريخ الفاتورة (تحويل لكل فاتورة ونوع)."""
        done = self.repo.done_transfers(self.db)
        main, virtual = self.repo.main_warehouse(self.db), self.repo.virtual_warehouse(self.db)
        inactive = self.repo.inactive_items(self.db)
        docs: dict[tuple, list[dict]] = defaultdict(list)
        for r in self.repo.purchase_lines(self.db, access_ids):
            docs[(r["invoice_date"], int(r["access_id"]), r["stock_kind"])].append(r)
        for (day, aid, kind), rows in sorted(docs.items()):
            ref = f"purchaseHead:{aid}:{kind}"
            if ref in done:
                report.skipped_done += 1
                continue
            wake = sorted({int(r["item_id"]) for r in rows} & inactive)
            try:
                with self.db.atomic() as tx:
                    self.repo.set_items_active(tx, wake, True)
                    tid = self.transfers.save_draft(None, {
                        "transfer_date": day, "from_warehouse_id": main, "to_warehouse_id": virtual,
                        "from_kind": kind, "to_kind": kind,
                        "description": f"من الأكسس — بضاعة شراء «وهمي» (purchaseHead {aid})",
                        "lines": [{"item_id": int(r["item_id"]), "qty": str(r["qty"]), "layer_cost": r["unit_cost"]}
                                  for r in rows]})
                    self.repo.set_transfer_ref(tx, tid, ref)
                    self.transfers.post(tid)
                    self.repo.set_items_active(tx, wake, False)
            except Exception as exc:
                raise RuntimeError(f"{ref} بتاريخ {day}: {exc}") from exc
            report.transfers += 1

    def _group(self, rows: list[dict], items: dict[int, int], report: StockReport,
               fallback: dict[int, str]) -> list[dict[str, Any]]:
        split: dict[tuple[int, str], dict[Decimal, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
        for r in rows:
            item = items.get(as_int(r.get("item")) or 0)
            if item is None:
                report.deleted_items.add(as_int(r.get("item")) or 0)
                continue
            cost = Decimal(str(r.get("cost") or 0)).quantize(Q6, rounding=ROUND_HALF_UP)       # زي سطور الشراء
            if cost <= 0:
                cost = Decimal(fallback.get(item, "0"))
            key = (item, KIND.get(clean_name(r.get("kind")), "invoice"))
            split[key][cost] += Decimal(str(r.get("qty") or 0)).quantize(Q4, rounding=ROUND_HALF_UP)
        return [{"item_id": k[0], "stock_kind": k[1], "adjust_qty": str(sum(costs.values())), "reason": "count_diff",
                 "costs": [{"cost": c, "qty": q} for c, q in costs.items() if q]}
                for k, costs in sorted(split.items()) if sum(costs.values()) != 0]

    def run(self, data: dict[str, list[dict]]) -> StockReport:
        report = StockReport()
        self._virtual(list(data.get("virtual", [])), report)
        items = self.repo.items(self.db)
        inactive = self.repo.inactive_items(self.db)
        warehouse = self.repo.main_warehouse(self.db)
        done = self.repo.done_refs(self.db)
        docs: list[tuple[dt.date, str, list[dict], str]] = [
            (GARD2_DATE, "Gard2", data.get("Gard2", []), "تسويات الأكسس (Gard2 — من غير تاريخ في الأكسس)")]
        by_day: dict[dt.date, list[dict]] = defaultdict(list)
        for r in data.get("3hoda", []):
            day = fix_date(r.get("d"))[0]
            if day is not None:
                by_day[day].append(r)
        docs += [(d, f"3hoda:{d.isoformat()}", rows, f"فروق جرد الأكسس (3hoda) بتاريخ {d:%Y-%m-%d}")
                 for d, rows in sorted(by_day.items())]
        for day, ref, rows, note in docs:
            if ref in done:
                report.skipped_done += 1
                continue
            lines = self._group(rows, items, report, self.repo.last_purchase_costs(self.db))
            if not lines:
                continue
            wake = sorted({ln["item_id"] for ln in lines} & inactive)
            try:
                with self.db.atomic() as tx:
                    self.repo.set_items_active(tx, wake, True)
                    cid = self.service.save_draft(None, {"count_date": day, "warehouse_id": warehouse,
                                                          "count_type": "direct", "description": f"من الأكسس — {note}",
                                                          "lines": lines})
                    self.repo.set_ref(tx, cid, ref)
                    self.service.post(cid)
                    self.repo.set_items_active(tx, wake, False)
            except Exception as exc:
                raise RuntimeError(f"{ref} بتاريخ {day}: {exc}") from exc
            report.counts += 1
            report.lines += len(lines)
        return report
