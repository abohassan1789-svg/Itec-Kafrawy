"""«فروق التكلفة» (المرحلة 8 — آخر بند · سكريبت 0056 · النموذج 1 من mockups/phase8/02_cost_differences.html).

دفتر المخزون بيعيد حساب تكلفة الحركات لما مستند بتاريخ قديم يتسجّل أو يتلغى ترحيله، أو بيع «من غير رصيد» يتصلّح بسعر
الشراء اللي غطّاه — فالقيمة الصح (``value``) بتبعد عن اللي اتقيّد في قيد المستند نفسه (``booked_value``).
الشاشة دي بتجيب المستندات دي وبتقيّد الفرق:

* **قيد لكل مستند** (``CV-2026-00001`` …) بدوسة واحدة لكل المستندات المختارة — بتاريخ القيد (في سنة مفتوحة ومش قبل
  تاريخ المستند): فواتير البيع ومرتجعاتها ← **تكلفة المبيعات** · الباقي (جرد · تحويل للوهمي · مرتجع مشتريات …) ←
  **«فروق تكلفة المخزون»** / **المخزون** من نوع الصنف (التكلفة زادت = التكلفة مدين · قلّت = العكس).
* المستند اللي **صافي فرقه صفر** (تحويل بين مخزنين بنفس النوع) مالوش قيد — مابيأثرش على حساب المخزون، فبيتخبّى إلا
  بـ «إظهار اللي صافيه صفر».
* ``booked_value`` **مابيتغيّرش** (قيود الفواتير والجرد بتتراجع عليه في القاعدة) — اللي اتقيّد بيتسجّل في سطور القيد،
  والمستني = الصح − قيد المستند − قيود فروقه. لو التكلفة اتغيّرت تاني بيظهر **الفرق الجديد بس**.
* **إلغاء القيد** بالصلاحية: قيد اليومية بيتمسح والقيد بيتعلّم ملغي (الرقم بيفضل) والفرق بيرجع يستنى.
* **إلغاء ترحيل المستند الأصلي** (أو إعادة ترحيله): دفتر المخزون بينادي ``release_for_source`` — قيود فروقه بتتلغي
  وتتمسح معاه في نفس العملية.
* **جهازين**: القيد بيقفل الأصناف بنفس قفل دفتر المخزون، وبيقارن الفرق باللي الشاشة شافته — لو اتغيّر (جهاز تاني قيّده
  أو مستند اترحّل) ← رسالة «⟳ تحديث» ومفيش حاجة بتتقيّد.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.cost_difference_repository import CostDifferenceRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService
from app.services.stock_ledger_service import KINDS, fmt_qty, item_code

PERM = "inv.cost_differences"
DOC_TYPE = "cost_adjustment"                  # القيد (acc.posting_doc_types) + الترقيم CV
ENTITY, ENTITY_LABEL = "inv.cost_adjustments", "قيد فروق تكلفة"
COGS_SOURCES = ("sales_invoice", "sales_return")   # الفرق على «تكلفة المبيعات» — والباقي على «فروق تكلفة المخزون»
ZERO = Decimal("0")
CENT = Decimal("0.01")
REASONS = {"manual": "اتلغى بالصلاحية", "source": "المستند اتلغى ترحيله"}


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


def _dec(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT)


def account_label(source_type: str) -> str:
    return "تكلفة المبيعات" if source_type in COGS_SOURCES else "فروق تكلفة المخزون"


class CostDifferenceService:
    def __init__(self, db: Database | None = None, repository: CostDifferenceRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or CostDifferenceRepository(self.db)
        self.posting = PostingService(self.db)
        self.audit = AuditService(self.db)
        self.guard = ConcurrencyGuard(self.db)

    # ---- قراية ----------------------------------------------------------------------
    def pending(self, *, date_from: dt.date | None = None, date_to: dt.date | None = None,
                source_type: str | None = None, item_id: int | None = None, show_zero: bool = False) -> list[dict]:
        """المستندات اللي تكلفتها اتغيّرت ومستنية القيد — ``diff`` موجب = التكلفة زادت."""
        PermissionService.require(f"{PERM}.view")
        rows = self.repository.pending_documents(date_from=date_from, date_to=date_to, source_type=source_type or None,
                                                 item_id=item_id, show_zero=show_zero)
        for r in rows:
            r["id"] = f"{r['source_type']}:{r['source_id']}"
            r["booked"], r["current"], r["diff"] = _dec(r["booked"]), _dec(r["current"]), _dec(r["diff"])
            r["account"] = account_label(r["source_type"]) if r["diff"] else "من غير قيد (صافيه صفر)"
            more = int(r["items"]) - 1
            r["items_label"] = r["item_name"] + (f" +{more}" if more > 0 else "")
        return rows

    def summary(self) -> dict[str, Decimal]:
        """مطابقة «المخزون» في الحسابات مع قيمة دفتر المخزون — الفرق = المستني القيد (لو مفيش قيود يدوي عليه)."""
        PermissionService.require(f"{PERM}.view")
        accounts = _dec(self.repository.inventory_accounts_balance())
        ledger = _dec(self.repository.ledger_value())
        return {"accounts": accounts, "ledger": ledger, "gap": accounts - ledger,
                "pending": _dec(self.repository.pending_total())}

    def detail(self, source_type: str, source_id: int) -> dict[str, Any]:
        """حركات المستند (اللي اتقيّد · الصح · الفرق لكل صنف) + الحركات اللي ممكن تكون غيّرت تكلفته + قيود فروقه."""
        PermissionService.require(f"{PERM}.view")
        lines = []
        for m in self.repository.source_movements(source_type, int(source_id)):
            if m["is_virtual"]:
                continue
            qty = abs(Decimal(m["qty"]))
            posted, value, pending = -_dec(m["posted_value"]), -_dec(m["value"]), -_dec(m["pending"])
            lines.append({**m, "item_code": item_code(m["item_seq"]), "kind_name": KINDS.get(m["stock_kind"], ""),
                          "qty_label": f"{fmt_qty(qty)} {m['unit_name']}", "direction": "خارج" if m["qty"] < 0 else "داخل",
                          "posted_cost": posted, "current_cost": value, "diff": pending,
                          "posted_unit": (posted / qty).quantize(Decimal("0.0001")) if qty else ZERO,
                          "current_unit": (value / qty).quantize(Decimal("0.0001")) if qty else ZERO})
        causes = self.repository.possible_causes(source_type, int(source_id))
        return {"lines": lines, "causes": causes,
                "adjustments": self.repository.source_adjustments(source_type, int(source_id)),
                "total_diff": sum((l["diff"] for l in lines), ZERO), "account": account_label(source_type)}

    def adjustments(self, *, date_from: dt.date | None = None, date_to: dt.date | None = None,
                    source_type: str | None = None, include_cancelled: bool = True) -> list[dict]:
        PermissionService.require(f"{PERM}.view")
        rows = self.repository.adjustments(date_from=date_from, date_to=date_to, source_type=source_type or None,
                                           include_cancelled=include_cancelled)
        for r in rows:
            r["status_label"] = "مرحّل" if r["status"] == "posted" else f"ملغي — {REASONS.get(r['cancel_reason'], '')}"
            r["account"] = account_label(r["source_type"])
        return rows

    def doc_types(self) -> list[dict]:
        PermissionService.require(f"{PERM}.view")
        return self.repository.doc_types()

    def items(self) -> list[dict]:
        PermissionService.require(f"{PERM}.view")
        return [{**r, "code": item_code(r["seq"])} for r in self.repository.items()]

    # ---- القيد ------------------------------------------------------------------------
    def book(self, selections: list[dict[str, Any]], entry_date: dt.date) -> list[dict[str, Any]]:
        """يقيّد فروق المستندات المختارة (قيد لكل مستند) ← [{source_no, adj_no, amount}].

        ``selections``: ``source_type`` · ``source_id`` · ``diff`` (اللي الشاشة عرضته — لو اتغيّر ← رسالة «تحديث»).
        """
        PermissionService.require(f"{PERM}.post")
        if isinstance(entry_date, dt.datetime):
            entry_date = entry_date.date()
        if not isinstance(entry_date, dt.date):
            raise BusinessError("اختار تاريخ القيد.")
        wanted: dict[tuple[str, int], Decimal] = {}
        for s in selections or []:
            wanted[(str(s["source_type"]), int(s["source_id"]))] = _dec(s.get("diff"))
        if not wanted:
            raise BusinessError("علّم على المستندات اللي عايز تقيّد فروقها.")
        sources = sorted(wanted)
        made: list[dict[str, Any]] = []
        try:
            with self.db.atomic() as tx:
                locked: set[int] = set()
                while True:                       # الأصناف بالترتيب (نفس قفل دفتر المخزون) — لحد ما مفيش جديد
                    items = set(self.repository.source_items(sources, tx)) - locked
                    if not items:
                        break
                    self.repository.lock_items(sorted(items | locked), tx)
                    locked |= items
                rows = self.repository.pending_movements(sources, tx)
                by_source: dict[tuple[str, int], list[dict]] = {}
                for r in rows:
                    by_source.setdefault((r["source_type"], int(r["source_id"])), []).append(r)
                for key in sources:
                    moves = by_source.get(key, [])
                    diff = -sum((_dec(m["pending"]) for m in moves), ZERO)
                    if diff != wanted[key]:
                        no = moves[0]["source_no"] if moves else self._source_no(tx, key)
                        raise BusinessError(
                            f"فرق تكلفة {no} اتغيّر من ساعة ما فتحت الشاشة ({wanted[key]:,.2f} ← {diff:,.2f}) — "
                            "جهاز تاني قيّده أو مستند اترحّل بعدها. دوس «⟳ تحديث» وراجع ومفيش حاجة اتقيّدت.")
                    if diff == ZERO:
                        continue                  # صافيه صفر (تحويل بين مخزنين) — مالوش قيد
                    made.append(self._book_source(tx, key, moves, diff, entry_date))
                if not made:
                    raise BusinessError("المستندات المختارة صافي فرقها صفر — مفيش حاجة تتقيّد.")
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return made

    def _source_no(self, tx: Executor, key: tuple[str, int]) -> str:
        return tx.fetch_value("SELECT max(source_no) FROM inv.stock_movements WHERE source_type = %s "
                              "AND source_id = %s", [key[0], key[1]]) or f"{key[0]} {key[1]}"

    def _book_source(self, tx: Executor, key: tuple[str, int], moves: list[dict], diff: Decimal,
                     entry_date: dt.date) -> dict[str, Any]:
        source_type, source_id = key
        source_no = moves[0]["source_no"]
        source_date = self.repository.source_date(source_type, source_id, tx)
        if entry_date < source_date:
            raise BusinessError(f"تاريخ القيد {entry_date:%d/%m/%Y} قبل تاريخ {source_no} ({source_date:%d/%m/%Y}).")
        head = self.repository.insert_adjustment({
            "adj_date": entry_date, "source_type": source_type, "source_id": source_id, "source_no": source_no,
            "source_date": source_date, "amount": diff, "created_by": SESSION.user_id}, tx)
        adj_id, adj_no = int(head["id"]), head["adj_no"]
        self.repository.insert_lines(adj_id, moves, tx)
        by_category: dict[int | None, Decimal] = {}
        for m in moves:                           # من ناحية التكلفة: موجب = التكلفة زادت (المخزون دائن)
            cat = int(m["category_id"]) if m["category_id"] is not None else None
            by_category[cat] = by_category.get(cat, ZERO) - _dec(m["pending"])
        lines: list[PostingLine] = []
        for cat, amount in sorted(by_category.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)):
            if amount == ZERO:
                continue
            lines.append(PostingLine("inventory", amount, category_id=cat))
            if source_type in COGS_SOURCES:
                lines.append(PostingLine("cogs", amount, category_id=cat))
        if source_type not in COGS_SOURCES:
            lines.append(PostingLine("variance", diff))
        self.posting.post_document(tx, doc_type=DOC_TYPE, source_id=adj_id, source_no=adj_no, entry_date=entry_date,
                                   description=f"فرق تكلفة {source_no}", lines=lines, reference=source_no)
        after = self.repository.get_adjustment(adj_id, tx)
        self.audit.record(tx, action="post", entity=ENTITY, entity_id=adj_id, entity_label=ENTITY_LABEL,
                          record_label=f"{adj_no} — فرق تكلفة {source_no}", before=None, after=after,
                          lines={"inv.cost_adjustment_lines": {"before": [], "after": moves}})
        return {"adj_no": adj_no, "source_no": source_no, "amount": diff, "id": adj_id}

    # ---- الإلغاء ----------------------------------------------------------------------
    def cancel(self, adjustment_id: int, expected_version: int | None = None) -> None:
        """إلغاء قيد الفروق (بالصلاحية): قيد اليومية بيتمسح والقيد بيتعلّم ملغي والفرق بيرجع يستنى."""
        PermissionService.require(f"{PERM}.unpost")
        try:
            with self.db.atomic() as tx:
                before = self.repository.get_adjustment(int(adjustment_id), tx, lock=True)
                self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=adjustment_id)
                if before is None:
                    raise BusinessError("قيد الفروق ده مش موجود.")
                if before["status"] != "posted":
                    raise BusinessError(f"قيد الفروق {before['adj_no']} ملغي قبل كده.")
                self._cancel(tx, before, "manual", expected_version)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def _cancel(self, tx: Executor, row: dict, reason: str, expected_version: int | None = None) -> None:
        self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=int(row["id"]))
        updated = self.repository.cancel(int(row["id"]), reason, SESSION.user_id, tx, expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=row["id"])
        self.audit.record(tx, action="unpost", entity=ENTITY, entity_id=int(row["id"]), entity_label=ENTITY_LABEL,
                          record_label=f"{row['adj_no']} — فرق تكلفة {row['source_no']} ({REASONS[reason]})",
                          before=row, after=self.repository.get_adjustment(int(row["id"]), tx))

    def release_for_source(self, tx: Executor, source_type: str, source_id: int) -> int:
        """المستند الأصلي بيتلغي ترحيله أو بيترحّل تاني (دفتر المخزون بيمسح حركاته): قيود فروقه بتتلغي معاه.

        من غير صلاحية «فروق التكلفة» — جزء من إلغاء ترحيل المستند اللي صلاحيته اتراجعت قبل كده.
        """
        rows = self.repository.posted_for_source(source_type, int(source_id), tx)
        for row in rows:
            self._cancel(tx, row, "source")
        return len(rows)
