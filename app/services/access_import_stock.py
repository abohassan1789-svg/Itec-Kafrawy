"""نقل تسويات الجرد من الأكسس (المرحلة 11 — ردود المستخدم 2026-12-10) زي رصيد المخزون في الأكسس («Q-store»):

* ``Gard2`` (عجز / زيادة بنوع فاتورة / بيان وتكلفة — **من غير تاريخ**) ← **تسوية مباشرة واحدة بتاريخ 2026-03-24**
  (اليوم اللي قبل أول جرد متسجّل بتاريخ) · ``GARD`` نسخة قديمة منه والأكسس ماكانش بيحسبه ← مابيتنقلش.
* ``3hoda`` (الجرد بالتاريخ — السطور اللي فيها فرق بس) ← **تسوية مباشرة لكل تاريخ** بالفرق ±.
* السطر = الصنف + النوع (الفاضي = فاتورة) + الكمية (الصنف المتكرر بنفس النوع بيتجمع، وكل سعر
  تكلفة لوحده في توزيع الفرق) · السبب «فرق عد» · التكلفة من الأكسس متطابقة مع تكلفة الشراء زي المستندات (``CostMatcher``،
  ولو مفيش ← آخر تكلفة شراء للصنف وبيتكتب في التقرير، ولو مااتشراش خالص ← صفر زي الأكسس) · المخزن الرئيسي · العجز /
  الزيادة على 5205 بتكلفتهم (خدمة الجرد نفسها).
* **الصنف اللي مجموع تسويته صفر على أسعار مختلفة** (+5 بـ 120 و−5 بـ 100): سطر التسوية المباشرة مايقبلش صفر ← الزيادة في
  مستند اليوم، والعجز في مستند تاني بعده (``access_ref`` + ``:-``). نفس السعر وعكس بعض ← مالهاش أثر وبتتكتب في التقرير.
* الصنف الممسوح من الأكسس مابيتنقلش (زي الفواتير) · الموقوف بيتنشّط جوه transaction المستند بس.
* **شراء «وهمي»** (``purchaseHead.Raassy`` = وهمى — الأكسس كان بيحطه في المخزن الوهمي): الفاتورة اتنقلت على الرئيسي ←
  **تحويل للمخزن الوهمي بتاريخ الفاتورة** بنفس الأصناف والكميات وتكلفة الشراء (رد المستخدم) — قيد التحويل (محرك الترحيل):
  مدين «بضاعة المخزن الوهمي» / دائن المخزون. التحويلات قبل التسويات.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.access_stock_repository import AccessStockRepository
from app.services.access_cost_match import HOW, UNMATCHED, CostMatcher
from app.services.access_import_docs import Q4, Q6, StockTrace, as_int, exact, fix_date, kind_of

GARD2_DATE = dt.date(2026, 3, 24)
NO_COST = "no_cost"                      # التكلفة في الأكسس صفر أو فاضية ← آخر تكلفة شراء
OPPOSITE = ":-"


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
    costs: Counter = field(default_factory=Counter)
    unmatched: list[str] = field(default_factory=list)
    cancelled: list[str] = field(default_factory=list)
    not_imported: list[str] = field(default_factory=list)

    def lines_text(self) -> list[str]:
        out = [f"تحويلات للمخزن الوهمي (شراء «وهمي»): {self.transfers}",
               f"تسويات جرد اتنقلت: {self.counts} مستند ({self.lines} سطر)"]
        if self.skipped_done:
            out.append(f"اتعدّوا (اتنقلوا قبل كده): {self.skipped_done}")
        if self.deleted_items:
            out.append(f"أصناف ممسوحة من الأكسس (سطورها اتسابت): {len(self.deleted_items)}")
        names = {**HOW, NO_COST: "من غير تكلفة في الأكسس ← آخر شراء"}
        out.append("تكلفة السطور: " + " · ".join(f"{names[k]} {self.costs[k]}" for k in names))
        for title, items in (("تكلفة مالهاش سعر شراء أو فاضية", self.unmatched),
                             ("تسويات لغت بعضها بنفس السعر (مالهاش أثر)", self.cancelled), ("مااتنقلش", self.not_imported)):
            if items:
                out.append(f"{title}: {len(items)} — " + " · ".join(items[:15]) + (" …" if len(items) > 15 else ""))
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

    def _matcher(self) -> CostMatcher:
        """أسعار الشراء اللي اتنقلت، والأرصدة **من غير تسويات الجرد** (عشان الخطة تطلع هي هي قبل النقل وبعده)."""
        matcher = CostMatcher()
        for r in self.repo.purchase_prices(self.db):
            matcher.add_price(int(r["item_id"]), r["stock_kind"], r["price"], r["unit_cost"])
        for r in self.repo.layers_without_counts(self.db):
            matcher.move(int(r["item_id"]), r["stock_kind"], r["cost"], r["qty"])
        return matcher

    def _lines(self, ref: str, rows: list[dict], items: dict[int, int], matcher: CostMatcher, fallback: dict[int, str],
               report: StockReport, traces: list[StockTrace]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """سطور مستند اليوم، وسطور العجز بتاعة الأصناف اللي مجموعها صفر (مستند تاني)."""
        split: dict[tuple[int, int, str], dict[Decimal, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
        for r in rows:
            aid = as_int(r.get("item")) or 0
            item = items.get(aid)
            price, qty = exact(r.get("cost"), Q6), exact(r.get("qty"), Q4)
            kind = kind_of(r.get("kind")) or "invoice"
            if item is None:
                report.deleted_items.add(aid)
                if ref != "Gard2":                       # رصيد الأكسس بيعدّ فروق 3hoda حتى لو الصنف اتمسح
                    traces.append(StockTrace(ref, int(r["id"]), aid, (kind_of(r.get("kind")), price, qty),
                                             (kind, price, Decimal(0)), "deleted"))
                continue
            if price > 0:
                cost, how = matcher.match(item, kind, price, max(-qty, Decimal(0)))
            else:
                cost, how = Decimal(fallback.get(item, "0")), NO_COST
            matcher.move(item, kind, cost, qty)
            split[(item, aid, kind)][cost] += qty
            report.costs[how] += 1
            if how in (*UNMATCHED, NO_COST):
                report.unmatched.append(f"{ref} صنف {aid} ({cost.normalize():f})")
            traces.append(StockTrace(ref, int(r["id"]), aid, (kind_of(r.get("kind")), price, qty), (kind, cost, qty), how))
        lines, opposite = [], []
        for (item, aid, kind), costs in sorted(split.items()):
            moves = [{"cost": c, "qty": q} for c, q in costs.items() if q]
            if not moves:
                report.cancelled += [f"{ref} صنف {aid} ({c.normalize():f})" for c in costs]
                continue
            parts = [(lines, moves)]
            if sum(m["qty"] for m in moves) == 0:
                parts = [(lines, [m for m in moves if m["qty"] > 0]), (opposite, [m for m in moves if m["qty"] < 0])]
            for target, part in parts:
                target.append({"item_id": item, "stock_kind": kind, "adjust_qty": str(sum(m["qty"] for m in part)),
                               "reason": "count_diff", "costs": part})
        return lines, opposite

    def plan(self, data: dict[str, list[dict]]) -> tuple[list[tuple], list[StockTrace], StockReport]:
        """مستندات التسوية ``[(اليوم، المرجع، البيان، السطور)]`` + أثر كل سطر + التقرير — من غير كتابة. لازم تتنادى بعد نقل
        المستندات وتحويلات «الوهمي»."""
        report, traces, docs = StockReport(), [], []
        items, fallback, matcher = self.repo.items(self.db), self.repo.last_purchase_costs(self.db), self._matcher()
        days = [(GARD2_DATE, "Gard2", data.get("Gard2", []), "تسويات الأكسس (Gard2 — من غير تاريخ في الأكسس)")]
        by_day: dict[dt.date, list[dict]] = defaultdict(list)
        for r in data.get("3hoda", []):
            day = fix_date(r.get("d"))[0]
            if day is not None:
                by_day[day].append(r)
                continue
            report.not_imported.append(f"3hoda {r['id']} (من غير تاريخ)")
            kind, price = kind_of(r.get("kind")), exact(r.get("cost"), Q6)
            traces.append(StockTrace("3hoda", int(r["id"]), as_int(r.get("item")) or 0, (kind, price, exact(r["qty"], Q4)),
                                     (kind or "invoice", price, Decimal(0)), "not_imported"))
        days += [(d, f"3hoda:{d.isoformat()}", rows, f"فروق جرد الأكسس (3hoda) بتاريخ {d:%Y-%m-%d}")
                 for d, rows in sorted(by_day.items())]
        for day, ref, rows, note in days:
            lines, opposite = self._lines(ref, rows, items, matcher, fallback, report, traces)
            docs += [(day, ref, note, lines)] if lines else []
            docs += [(day, ref + OPPOSITE, f"{note} — العجز اللي قصاد زيادة بسعر تاني", opposite)] if opposite else []
        return docs, traces, report

    def run(self, data: dict[str, list[dict]]) -> StockReport:
        moved = StockReport()
        self._virtual(list(data.get("virtual", [])), moved)
        docs, _traces, report = self.plan(data)
        report.transfers, report.skipped_done = moved.transfers, moved.skipped_done
        inactive = self.repo.inactive_items(self.db)
        warehouse = self.repo.main_warehouse(self.db)
        done = self.repo.done_refs(self.db)
        for day, ref, note, lines in docs:
            if ref in done:
                report.skipped_done += 1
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
