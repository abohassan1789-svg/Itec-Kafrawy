"""«التحويل بين المخازن» — المرحلة 6، النموذج 8 «لوحة المراجعة قبل الترحيل» (اختيار المستخدم 2026-11-27).

* **خطوة واحدة**: من مخزن + نوع (فاتورة / بيان) ← إلى مخزن + نوع، والنوعين **في الرأس** للتحويل كله · نفس المخزن
  مسموح لو النوع اتغيّر · السطر = صنف + سعر تكلفة + وحدة من وحداته + كمية (نفس الصنف بنفس السعر بيتجمّع).
* **سعر التكلفة المختار زي الأكسس** (0083 — طلب المستخدم 2026-12-24): البضاعة بتطلع من السعر اللي على السطر وبتوصل المخزن أو
  النوع التاني **بنفس السعر**. من وهمي لحقيقي = المستخدم بيختار تكلفة الرجوع · بين وهميين مالوش سعر. ``cost_choices_many`` =
  القايمة · المسودة تتحفظ من غيره والترحيل بيطلبه.
* **«حفظ مسودة»** · **«ترحيل»** (أو حفظ + ترحيل في نفس الـ transaction) ← القاعدة بتصرف رقم ``TR-2026-00001`` أول
  مرة بس، و**دفتر المخزون** بيسجّل لكل سطر خارج من «من» بسعر تكلفته وداخل «إلى» بنفس السعر والقيمة (``transfer_of``)، ولو
  المخزن الوهمي داخل فيه **محرك الترحيل** بيعمل القيد بقيمة الحركات: حقيقي ← وهمي = مدين «بضاعة المخزن الوهمي» /
  دائن المخزون · وهمي ← حقيقي = العكس. بين مخزنين حقيقيين (أو فاتورة ↔ بيان) **مفيش قيد**.
* الرصيد مش مكفي ← **ممنوع إلا بصلاحية «من غير رصيد»** للشاشة دي (``inv.stock_transfers.negative``) · فاتورة ↔ بيان
  مايعدّيش رصيد السعر ده من النوع في الشركة حتى بالصلاحية (المحرك).
* **«إلغاء الترحيل»** بالصلاحية في السنة المفتوحة: الحركات والقيد بيتمسحوا والتحويل يرجع مسودة **برقمه** — ولو اللي
  اتصرف بعده هيخلّي «إلى» بالسالب محتاج «من غير رصيد».
* ``review`` (المكتوب) و``review_saved`` (المحفوظ) = المراجعة: كل الشروط ✔ / ✖ / ⚠ / ℹ + «قبل / بعد» للمخزنين + القيد اللي هيتعمل ·
  وسعر التكلفة وقيمتها مخفيين عن اللي بيعرض أو بيرحّل بس (``CostAccess``).
* كل حاجة في ``sec.audit_log`` قبل/بعد (بالسطور) + ``row_version`` (جهازين على نفس التحويل).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.stock_transfer_repository import STATUSES, StockTransferRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.cost_access import CostAccess
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService
from app.services.purchase_invoice_service import parse_number
from app.services.stock_ledger_service import (
    KINDS,
    MAX_COST,
    NO_COST,
    StockCostError,
    StockLedgerService,
    StockLine,
    fmt_qty,
)

PAGE_SIZE = 50
ZERO = Decimal("0")
CENT = Decimal("0.01")
QTY_STEP = Decimal("0.000001")
MAX_QTY = Decimal("999999999999")
MAX_LINES = 2000
DOC_TYPE = "stock_transfer"          # القيد (acc.posting_doc_types)
STOCK_DOC = "transfer"               # دفتر المخزون (inv.stock_doc_types)
ENTITY, ENTITY_LABEL = "inv.stock_transfers", "تحويل بين المخازن"
PERM = "inv.stock_transfers"
# نوع التحويل للعرض: (الاسم، اللون)
ROUTE_TYPES: dict[str, tuple[str, str]] = {
    "wh": ("بين مخزنين", "#137A38"),
    "kind": ("فاتورة ↔ بيان", "#B45309"),
    "virtual": ("للوهمي / من الوهمي", "#6D28D9"),
}


def transfer_label(row: dict[str, Any]) -> str:
    """«TR-2026-00012» أو «مسودة 7»."""
    return row.get("transfer_no") or f"مسودة {row.get('draft_no')}"


def route_type(from_id: Any, to_id: Any, from_virtual: bool, to_virtual: bool) -> str:
    if from_virtual or to_virtual:
        return "virtual"
    return "kind" if from_id == to_id else "wh"


def fmt(amount: Decimal) -> str:
    return f"{amount:,.2f}"


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


def parse_qty(value: Any, label: str = "الكمية") -> Decimal:
    text = str(value if value is not None else "").strip().replace(",", "").replace("٫", ".")
    if not text:
        return ZERO
    try:
        qty = Decimal(text)
    except InvalidOperation:
        raise BusinessError(f"«{label}»: «{value}» ليس رقمًا.") from None
    if not qty.is_finite():
        raise BusinessError(f"«{label}»: «{value}» ليس رقمًا.")
    if qty != qty.quantize(QTY_STEP):
        raise BusinessError(f"«{label}»: الكمية فيها كسور أكثر من 6 أرقام.")
    if abs(qty) > MAX_QTY:
        raise BusinessError(f"«{label}»: الكمية أكبر من المسموح.")
    return qty


def _rows_text(numbers: list[int]) -> str:
    """«في السطر 3» · «في السطور 1، 3، 7…»."""
    if len(numbers) == 1:
        return f"في السطر {numbers[0]}"
    return f"في السطور {'، '.join(map(str, numbers[:8]))}{'…' if len(numbers) > 8 else ''}"


class StockTransferService(CostAccess):
    PERM = PERM

    def __init__(self, db: Database | None = None, repository: StockTransferRepository | None = None,
                 ledger: StockLedgerService | None = None, audit: AuditService | None = None,
                 posting: PostingService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or StockTransferRepository(self.db)
        self.ledger = ledger or StockLedgerService(self.db)
        self.audit = audit or AuditService(self.db)
        self.posting = posting or PostingService(self.db)
        self.guard = ConcurrencyGuard(self.db)

    # ---- قراية -------------------------------------------------------------
    def list_transfers(self, date_from: dt.date | None, date_to: dt.date | None, status: str = "all",
                       keyword: str = "", warehouse_id: int | None = None, page: int = 1,
                       page_size: int | None = PAGE_SIZE) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        status = status if status in STATUSES else "all"
        offset = (max(1, int(page)) - 1) * page_size if page_size else 0
        rows = self.repository.list_transfers(date_from, date_to, status, keyword.strip(), warehouse_id,
                                              limit=page_size, offset=offset)
        for row in rows:
            row["route_type"] = route_type(row["from_warehouse_id"], row["to_warehouse_id"], row["from_virtual"],
                                           row["to_virtual"])
        return rows

    def count_transfers(self, date_from: dt.date | None, date_to: dt.date | None, status: str = "all",
                        keyword: str = "", warehouse_id: int | None = None) -> dict[str, int]:
        PermissionService.require(f"{PERM}.view")
        status = status if status in STATUSES else "all"
        row = self.repository.count_transfers(date_from, date_to, status, keyword.strip(), warehouse_id)
        return {k: int(row[k]) for k in ("total", "drafts", "posted")}

    def search_period(self) -> tuple[dt.date, dt.date]:
        """كل السنين المالية — «🔍 بحث» بيفتح على التحويلات كلها."""
        PermissionService.require(f"{PERM}.view")
        return self.repository.years_span()

    def get_transfer(self, transfer_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{PERM}.view")
        row = self.repository.get_transfer(int(transfer_id))
        if row is not None:
            row["label"] = transfer_label(row)
            row["lines"] = self._hide_costs(self.repository.lines(int(transfer_id)), "layer_cost")
            row["route_type"] = route_type(row["from_warehouse_id"], row["to_warehouse_id"], row["from_virtual"],
                                           row["to_virtual"])
        return row

    def choices(self) -> dict[str, Any]:
        """المخازن والأصناف (مش الخدمية) بوحداتها: ``units[item_id]`` = [(unit_id, الاسم، المعامل)] — الأساسية الأول."""
        PermissionService.require(f"{PERM}.view")
        items = self.repository.item_choices()
        units: dict[int, list[tuple[int, str, Decimal]]] = {
            int(i["id"]): [(int(i["unit_id"]), i["unit_name"], Decimal(1))] for i in items}
        for u in self.repository.item_units():
            units.setdefault(int(u["item_id"]), []).append((int(u["unit_id"]), u["unit_name"], Decimal(u["factor"])))
        return {"warehouses": self.repository.warehouse_choices(), "items": items, "units": units}

    def cost_choices_many(self, item_ids: list[int], *, from_warehouse_id: int, to_warehouse_id: int, from_kind: str,
                          to_kind: str, transfer_date: dt.date) -> dict[int, list[dict[str, Any]]]:
        """قايمة «سعر التكلفة» لكل صنف ``[{"cost", "qty"}]`` — لأي حد بيسجّل التحويل. من مخزن حقيقي: الأسعار اللي عليها
        رصيد في «من» بتاريخه · من وهمي لحقيقي: كل أسعار الصنف ورصيدها في «إلى» (تكلفة الرجوع) · بين وهميين: فاضية."""
        PermissionService.require_any(f"{PERM}.view", f"{PERM}.create", f"{PERM}.edit")
        fw, tw = self._warehouses(from_warehouse_id, to_warehouse_id)
        ids = [int(i) for i in item_ids]
        if self._costless(fw, tw):
            return {i: [] for i in ids}
        if fw["is_virtual"]:
            found = self.ledger.all_costs_many([(i, int(to_warehouse_id), to_kind) for i in ids])
        else:
            found = self.ledger.issue_costs_many([(i, int(from_warehouse_id), from_kind) for i in ids], transfer_date,
                                                 self.can_negative())
        return {place[0]: rows for place, rows in found.items()}

    def _warehouses(self, from_id: int, to_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
        found = self.repository.warehouses([from_id, to_id])
        if int(from_id) not in found or int(to_id) not in found:
            raise BusinessError("المخزن غير موجود (ربما حُذف) — اضغط «تحديث» ثم اختر مخزنًا آخر.")
        return found[int(from_id)], found[int(to_id)]

    @staticmethod
    def _costless(fw: dict[str, Any], tw: dict[str, Any]) -> bool:
        """بين مخزنين وهميين: كميات بس."""
        return bool(fw["is_virtual"] and tw["is_virtual"])

    # ---- التحقق --------------------------------------------------------------
    @staticmethod
    def _id(value: Any) -> int | None:
        return int(value) if value not in (None, "", 0) else None

    def _header(self, data: dict[str, Any]) -> dict[str, Any]:
        transfer_date = data.get("transfer_date")
        if isinstance(transfer_date, dt.datetime):
            transfer_date = transfer_date.date()
        if not isinstance(transfer_date, dt.date):
            raise BusinessError("تاريخ التحويل مطلوب.")
        from_wh, to_wh = self._id(data.get("from_warehouse_id")), self._id(data.get("to_warehouse_id"))
        if from_wh is None:
            raise BusinessError("اختر المخزن «من».")
        if to_wh is None:
            raise BusinessError("اختر المخزن «إلى».")
        from_kind, to_kind = data.get("from_kind") or "invoice", data.get("to_kind") or "invoice"
        if from_kind not in KINDS or to_kind not in KINDS:
            raise BusinessError("نوع البضاعة إما «فاتورة» أو «بيان».")
        if from_wh == to_wh and from_kind == to_kind:
            raise BusinessError("«من» و«إلى» نفس المخزن ونفس النوع — اختر مخزنًا آخر أو غيّر النوع (فاتورة ↔ بيان).")
        description = " ".join(str(data.get("description") or "").split()) or None
        if description and len(description) > 500:
            raise BusinessError("الملاحظات أطول من المسموح (500 حرف).")
        return {"transfer_date": transfer_date, "from_warehouse_id": from_wh, "to_warehouse_id": to_wh,
                "from_kind": from_kind, "to_kind": to_kind, "description": description}

    def _lines(self, raw: list[dict[str, Any]], *, costless: bool = False,
               errors: dict[int, str] | None = None, saved: bool = False) -> list[dict[str, Any]]:
        """السطور: الصنف + سعر التكلفة + الوحدة (من وحداته) + الكمية · السطر الفاضي بيتشال · **نفس الصنف بنفس السعر
        بيتجمّع** (بنفس الوحدة، ولو الوحدات مختلفة بالوحدة الأساسية) و``rows`` = أرقام سطوره. ``errors`` (المعاينة) = غلط
        السطر بيتكتب فيها برقمه بدل ما يقف · ``costless`` = بين مخزنين وهميين (السعر المكتوب بيتساب) · ``saved`` = السطور زي ما
        هي محفوظة: بمعامل وحدتها المحفوظ (اللي الترحيل بيمشي عليه)، ومن غير سؤال عن الإيقاف (الترحيل مابيمنعوش)."""
        rows = [r for r in (raw or []) if self._id(r.get("item_id")) or str(r.get("qty") or "").strip()]
        if len(rows) > MAX_LINES:
            raise BusinessError(f"الحد الأقصى للتحويل الواحد {MAX_LINES:,} صنف.")
        items = self.repository.items([self._id(r.get("item_id")) for r in rows if self._id(r.get("item_id"))])
        units: dict[int, dict[int, Decimal]] = {}
        for u in self.repository.item_units(list(items)):
            units.setdefault(int(u["item_id"]), {})[int(u["unit_id"])] = Decimal(u["factor"])
        merged: dict[tuple[int, Decimal | None], dict[str, Any]] = {}
        for n, r in enumerate(rows, start=1):
            item = items.get(self._id(r.get("item_id")))
            try:
                line = self._line(r, item, units, costless, saved)
            except BusinessError as exc:
                if errors is None:
                    label = f" ({item['code']} {item['name']})" if item else ""
                    raise BusinessError(f"سطر {n}{label}: {exc}") from None
                errors[n] = str(exc)
                continue
            key = (line["item_id"], line["layer_cost"])
            row = merged.setdefault(key, {**line, "qty": ZERO, "rows": []})
            row["rows"].append(n)
            if row["unit_id"] != line["unit_id"]:                   # وحدات مختلفة ← بالوحدة الأساسية
                row["qty"], line["qty"] = row["qty"] * row["factor"], line["qty"] * line["factor"]
                row["unit_id"], row["factor"] = int(item["unit_id"]), Decimal(1)
            row["qty"] += line["qty"]
        out = list(merged.values())
        for row in out:
            row["base_qty"] = (row["qty"] * row["factor"]).quantize(QTY_STEP, rounding=ROUND_HALF_UP)
            if row["qty"] > MAX_QTY or row["base_qty"] > MAX_QTY:
                raise BusinessError(f"الصنف {row['item']['code']}: الكمية أكبر من المسموح.")
        if errors is None and not out:
            raise BusinessError("أضف صنفًا واحدًا على الأقل إلى التحويل.")
        return out

    def _line(self, r: dict[str, Any], item: dict[str, Any] | None, units: dict[int, dict[int, Decimal]],
              costless: bool, saved: bool) -> dict[str, Any]:
        """سطر واحد بعد مراجعته."""
        if item is None:
            raise BusinessError("اختر الصنف.")
        if item["is_service"]:
            raise BusinessError("الصنف خدمي — لا رصيد له يُحوَّل.")
        if not item["is_active"] and not saved:
            raise BusinessError("الصنف موقوف — احذف سطره أو أعد تنشيطه.")
        item_id = int(r["item_id"])
        unit_id = self._id(r.get("unit_id")) or int(item["unit_id"])
        factor = Decimal(r["factor"]) if saved else Decimal(1) if unit_id == int(item["unit_id"]) else units.get(item_id, {}).get(unit_id)
        if factor is None:
            raise BusinessError("هذه الوحدة ليست من وحدات الصنف.")
        qty = parse_qty(r.get("qty"))
        if qty <= 0:
            raise BusinessError("اكتب كمية أكبر من صفر.")
        if (qty * factor).quantize(QTY_STEP, rounding=ROUND_HALF_UP) <= 0:
            raise BusinessError("الكمية أصغر من المسموح.")
        cost = r.get("layer_cost")
        cost = None if costless or cost in (None, "") else parse_number(cost, "سعر التكلفة", maximum=MAX_COST)
        return {"item_id": item_id, "layer_cost": cost, "unit_id": unit_id, "factor": factor, "qty": qty, "item": item}

    def _clean(self, data: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        header = self._header(data)
        fw, tw = self._warehouses(header["from_warehouse_id"], header["to_warehouse_id"])
        return header, self._lines(data.get("lines") or [], costless=self._costless(fw, tw))

    # ---- المعاينة: لوحة المراجعة (النموذج 8) ---------------------------------------------
    @staticmethod
    def _value_lines(from_virtual: bool, to_virtual: bool, lines: list[dict[str, Any]],
                     values: list[Decimal]) -> list[PostingLine]:
        """سطور القيد بقيمة كل سطر (``values`` بترتيب ``lines``) لو الوهمي داخل: حقيقي ← وهمي بمبلغ موجب · وهمي ← حقيقي
        بالسالب (الجنب بيتقلب)."""
        if from_virtual == to_virtual:
            return []
        sign = Decimal(1) if to_virtual else Decimal(-1)
        out: list[PostingLine] = []
        for line, value in zip(lines, values):
            if value:
                out.append(PostingLine("virtual", sign * value))
                out.append(PostingLine("inventory", sign * value, category_id=line["item"].get("category_id")))
        return out

    def review(self, data: dict[str, Any]) -> dict[str, Any]:
        """لوحة المراجعة للي مكتوب في الشاشة قبل حفظه أو ترحيله (من غير كتابة):

        ``checks`` = [(الحالة ok / no / warn / info، النص)] · ``lines`` = {رقم السطر: (no / warn، النص)} · ``stock`` = لكل
        (صنف + سعر تكلفة) بأرقام سطوره ``rows``: رصيد السعر في «من» يوم التحويل وبعده · رصيده في «إلى» وبعده (``None`` =
        لسه من غير سعر) · القيمة · ``entry`` = سطور القيد (أو ``None``) و``entry_note`` = (الحالة، كلامه) · ``ready`` = مفيش ✖
        (والرصيد الناقص محسوب بصلاحية «من غير رصيد»). اللي مالوش يشوف سعر التكلفة: الناتج من غيرها.
        """
        PermissionService.require(f"{PERM}.view")
        return self._review(data, data.get("lines") or [])

    def review_saved(self, transfer_id: int) -> dict[str, Any]:
        """``review`` للتحويل زي ما هو محفوظ (العرض): المسودة بنفس الأسعار والكميات اللي هتترحّل، والمرحّل برصيده دلوقتي
        وقيده."""
        PermissionService.require(f"{PERM}.view")
        rec = self.repository.get_transfer(int(transfer_id))
        if rec is None:
            raise BusinessError("التحويل غير موجود (ربما حُذف).")
        return self._review(rec, self.repository.lines(int(transfer_id)), rec)

    def _review(self, data: dict[str, Any], raw: list[dict[str, Any]], rec: dict[str, Any] | None = None) -> dict[str, Any]:
        see_cost, posted = self.can_see_cost_price(), rec is not None and rec["status"] == "posted"
        checks: list[tuple[str, str]] = []
        out: dict[str, Any] = {"checks": checks, "lines": {}, "stock": [], "entry": None, "entry_note": ("info", ""),
                               "ready": False, "value": ZERO if see_cost else None, "route_type": "wh"}
        errors: dict[int, str] = {}
        try:
            header = self._header(data)
            fw, tw = self._warehouses(header["from_warehouse_id"], header["to_warehouse_id"])
            lines = self._lines(raw, costless=self._costless(fw, tw), errors=errors, saved=rec is not None)
        except BusinessError as exc:
            checks.append(("no", str(exc)))
            return out
        out["route_type"] = route_type(fw["id"], tw["id"], fw["is_virtual"], tw["is_virtual"])
        stop = "info" if posted else "no"                    # المرحّل خلاص: المخزن الموقوف والسنة المقفولة للعلم بس
        fk, tk = header["from_kind"], header["to_kind"]
        checks.append(("ok", f"«{fw['name_ar']}»: {KINDS[fk]} ← {KINDS[tk]}" if fw["id"] == tw["id"] else
                       f"«{fw['name_ar']}» ← «{tw['name_ar']}»" + ("" if fk == tk else f" ({KINDS[fk]} ← {KINDS[tk]})")))
        checks += [(stop, f"المخزن «{name}» موقوف" + ("" if posted else " — اختر مخزنًا نشطًا."))
                   for name in dict.fromkeys(w["name_ar"] for w in (fw, tw) if not w["is_active"])]
        for n, text in errors.items():
            out["lines"][n] = ("no", text)
            checks.append(("no", f"سطر {n}: {text}"))
        if not lines and not errors:
            checks.append(("no", "أضف صنفًا واحدًا على الأقل إلى التحويل."))

        if posted:
            values = self._moved_values(self.repository.movements(int(rec["id"])))
        else:
            values = [(ln["base_qty"] * (ln["layer_cost"] or ZERO)).quantize(CENT, rounding=ROUND_HALF_UP) for ln in lines]
        stock = self._stock_effect(header, lines, fw, tw, posted)
        if not posted and lines:
            self._check_balances(out, header, lines, stock, fw, tw)
        out["stock"] = self._hide_costs([
            {"rows": ln["rows"], "item_id": ln["item_id"], "layer_cost": ln["layer_cost"], "item_code": ln["item"]["code"],
             "item_name": ln["item"]["name"], "unit_name": ln["item"]["unit_name"], "qty": ln["base_qty"], "value": value,
             **effect} for ln, value, effect in zip(lines, values, stock)], "layer_cost", "value")
        if see_cost:
            out["value"] = sum(values, ZERO)
        year = self.repository.year_of(header["transfer_date"])
        if year is None:
            checks.append((stop, f"لا توجد سنة مالية تشمل تاريخ {header['transfer_date']:%d/%m/%Y}."))
        elif year["status"] == "closed":
            checks.append((stop, f"السنة المالية {year['year_code']} مقفلة."))
        else:
            checks.append(("ok", f"التاريخ في السنة المالية {year['year_code']} المفتوحة"))
        self._review_entry(out, int(rec["id"]) if posted else None,
                           self._value_lines(fw["is_virtual"], tw["is_virtual"], lines, values), fw, tw, see_cost)
        out["ready"] = bool(lines) and not any(c[0] == "no" for c in checks)
        return out

    def _stock_effect(self, header: dict[str, Any], lines: list[dict[str, Any]], fw: dict[str, Any], tw: dict[str, Any],
                      posted: bool) -> list[dict[str, Decimal | None]]:
        """رصيد كل سطر في «من» (يوم التحويل = المتاح من اليوم ده لقدّام) و«إلى» قبل وبعد — رصيد سعر التكلفة، والوهمي رصيد
        الصنف كله. المرحّل: الرصيد دلوقتي."""
        day = None if posted else header["transfer_date"]
        sides = []
        for wh, kind, sign, on_date in ((fw, header["from_kind"], -1, day), (tw, header["to_kind"], 1, None)):
            places = {ln["item_id"]: (ln["item_id"], int(wh["id"]), kind) for ln in lines}
            if wh["is_virtual"]:
                found: dict[Any, Any] = self.ledger.available_many(list(places), wh["id"], kind, on_date)
            elif on_date is None:
                found = self.ledger.balances_many(list(places.values()))
            else:
                found = {place: {r["cost"]: r["qty"] for r in rows}
                         for place, rows in self.ledger.layers_many(list(places.values()), on_date).items()}
            sides.append((wh, sign, places, found))
        out = []
        for ln in lines:
            row: list[Decimal | None] = []
            for wh, sign, places, found in sides:
                item_id, move = ln["item_id"], ZERO if posted else sign * ln["base_qty"]
                if wh["is_virtual"]:                         # الصنف ممكن يتكرر بأسعار مختلفة ورصيده في الوهمي واحد
                    before = found[item_id]
                    found[item_id] = before + move
                else:
                    before = None if ln["layer_cost"] is None else found[places[item_id]].get(ln["layer_cost"], ZERO)
                row += [before, None if before is None else before + move]
            out.append(dict(zip(("from_before", "from_after", "to_before", "to_after"), row)))
        return out

    def _check_balances(self, out: dict[str, Any], header: dict[str, Any], lines: list[dict[str, Any]],
                        stock: list[dict[str, Decimal | None]], fw: dict[str, Any], tw: dict[str, Any]) -> None:
        """علامة كل سطر ناقصه السعر أو الرصيد، وسطر في المراجعة لكل نوع مشكلة."""
        fk, tk, day = header["from_kind"], header["to_kind"], header["transfer_date"]
        costless = self._costless(fw, tw)
        negative, see_cost = self.can_negative(), self.can_see_cost_price()
        crossing = fk != tk and not fw["is_virtual"] and not tw["is_virtual"]
        ids = [ln["item_id"] for ln in lines]
        company = self.ledger.company_layers(ids, fk, day) if crossing else {}
        later = self.ledger.crossing_limits(ids, fk, day) if crossing or tw["is_virtual"] and not fw["is_virtual"] else {}
        missing: list[int] = []
        over: list[int] = []
        short: list[int] = []
        for ln, effect in zip(lines, stock):
            cost, unit = ln["layer_cost"], ln["item"]["unit_name"]
            of_cost = f"سعر التكلفة {fmt_qty(cost)}" if see_cost and cost is not None else "سعر التكلفة"
            if cost is None and not costless:
                rows, mark = missing, ("no", NO_COST)
            elif crossing and ln["base_qty"] > (most := company.get((ln["item_id"], cost), ZERO)):
                rows, mark = over, ("no", f"أكبر من رصيد {of_cost} من «{KINDS[fk]}» في الشركة كلها يوم {day:%d/%m/%Y} "
                                          f"({fmt_qty(most)} {unit})")
            elif ln["base_qty"] > (most := later.get((ln["item_id"], cost), ln["base_qty"])):
                rows, mark = over, ("no", f"المتاح {fmt_qty(max(most, ZERO))} {unit} من {of_cost}: الباقي حُوّل من "
                                          f"«{KINDS[fk]}» إلى النوع الآخر في تحويل مرحّل بعد هذا التاريخ")
            elif effect["from_after"] < 0:
                of = f"الصنف في «{fw['name_ar']}»" if fw["is_virtual"] else of_cost
                rows, mark = short, ("warn" if negative else "no",
                                     f"رصيد {of} هو {fmt_qty(effect['from_before'])} {unit} فقط")
            else:
                continue
            rows += ln["rows"]
            out["lines"].update(dict.fromkeys(ln["rows"], mark))
        checks = out["checks"]
        if missing:
            checks.append(("no", f"سعر التكلفة ناقص {_rows_text(missing)}"))
        if over:
            checks.append(("no", f"الكمية أكبر من رصيد «{KINDS[fk]}» في الشركة {_rows_text(over)} — غير مسموح حتى بصلاحية "
                                 "«من غير رصيد»"))
        if short:
            checks.append(("warn" if negative else "no",
                           f"الرصيد لا يكفي في «{fw['name_ar']}» يوم {day:%d/%m/%Y} {_rows_text(short)} — " +
                           ("يصبح بالسالب، ومسموح بصلاحيتك" if negative else "يحتاج إلى صلاحية «من غير رصيد»")))
        if not (missing or over or short):
            checks.append(("ok", f"الرصيد كافٍ في «{fw['name_ar']}» يوم {day:%d/%m/%Y}"))

    def _review_entry(self, out: dict[str, Any], posted_id: int | None, posting: list[PostingLine], fw: dict[str, Any],
                      tw: dict[str, Any], see_cost: bool) -> None:
        """القيد اللي هيتعمل (أو اللي اتعمل لو مرحّل): بقيمة البضاعة، فاللي مالوش يشوف التكلفة بيعرف إن فيه قيد بس."""
        if fw["is_virtual"] == tw["is_virtual"]:
            out["entry_note"] = ("info", "بين مخزنين وهميين: تنتقل الكميات فقط — لا يُنشأ قيد." if fw["is_virtual"] else
                                 "لا يُنشأ قيد — المخزنان على نفس حساب المخزون. يُنشأ القيد عند دخول المخزن الوهمي في التحويل.")
            return
        if not posting:
            out["entry_note"] = ("info", "القيمة صفر — لا يُنشأ قيد.")
            return
        try:
            entry = (self.posting.entry_for(DOC_TYPE, posted_id) or {}).get("lines") if posted_id else \
                self._named(self.posting.build(DOC_TYPE, posting))
        except BusinessError as exc:
            out["entry_note"] = ("no", str(exc))
            out["checks"].append(("no", f"القيد: {exc}"))
            return
        what = "مصروف ← المخزون" if tw["is_virtual"] else "المخزون ← مصروف"
        amount = f"بقيمة {fmt(out['value'])}" if see_cost else "بقيمة البضاعة"
        out["entry_note"] = ("ok", f"{'أُنشئ' if posted_id else 'يُنشأ'} قيد {amount} ({what})")
        if see_cost:
            out["entry"] = entry

    def _named(self, built: list[dict[str, Any]]) -> list[dict[str, Any]]:
        names = self.posting_accounts([ln["account_id"] for ln in built])
        return [{"account_code": names.get(ln["account_id"], {}).get("code", ""),
                 "account_name": names.get(ln["account_id"], {}).get("name_ar", ""),
                 "debit": ln["debit"], "credit": ln["credit"]} for ln in built]

    def posting_accounts(self, ids: list[int]) -> dict[int, dict]:
        rows = self.repository.posting_accounts(sorted(set(ids)))
        return {int(r["id"]): r for r in rows}

    @staticmethod
    def _moved_values(moves: list[dict[str, Any]]) -> list[Decimal]:
        """قيمة كل سطر من حركتينه (الخارج ثم الداخل): الحركة الحقيقية منهم — وبين وهميين صفر."""
        return [next((abs(Decimal(m["booked_value"] or m["value"] or 0)) for m in pair if not m["is_virtual"]), ZERO)
                for pair in zip(moves[::2], moves[1::2])]

    # ---- مساعدات الكتابة ----------------------------------------------------------
    @contextmanager
    def _writing(self) -> Iterator[Executor]:
        """transaction الكتابة: رسالة القاعدة بنصها، ورفض دفتر المخزون من غير سعر التكلفة للي مالوش يشوفه."""
        try:
            with self.db.atomic() as tx:
                yield tx
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        except StockCostError as exc:
            if self.can_see_cost_price():
                raise
            raise BusinessError(exc.hidden) from None

    def _lock(self, tx: Executor, transfer_id: int, expected_version: int | None, *, draft_only: bool = False,
              posted_only: bool = False) -> dict[str, Any]:
        before = self.repository.get_transfer(int(transfer_id), ex=tx, for_update=True)
        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=transfer_id)
        if before is None:
            raise BusinessError("التحويل غير موجود (ربما حُذف).")
        if before["year_status"] == "closed":
            raise BusinessError(f"السنة المالية {before['year_code']} مقفلة — لا يمكن تعديل تحويلاتها.")
        if draft_only and before["status"] != "draft":
            raise BusinessError(f"التحويل {transfer_label(before)} مرحّل — ألغِ ترحيله أولًا لتعديله.")
        if posted_only and before["status"] != "posted":
            raise BusinessError(f"التحويل {transfer_label(before)} غير مرحّل.")
        before["lines"] = self.repository.lines(int(transfer_id), ex=tx)
        return before

    def _snapshot(self, tx: Executor, transfer_id: int) -> dict[str, Any]:
        row = self.repository.get_transfer(int(transfer_id), ex=tx)
        row["lines"] = self.repository.lines(int(transfer_id), ex=tx)
        return row

    def _record(self, tx: Executor, action: str, transfer_id: int, before: dict | None, after: dict | None) -> None:
        row = after or before or {}
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=transfer_id, entity_label=ENTITY_LABEL,
                          record_label=f"{transfer_label(row)} — {row.get('from_name') or ''} ← "
                                       f"{row.get('to_name') or ''} — {len(row.get('lines') or [])} صنف",
                          before=before, after=after)

    def _post(self, tx: Executor, transfer_id: int, before: dict[str, Any],
              expected_version: int | None = None) -> dict[str, Any]:
        """الحالة ← مرحّل (القاعدة بتصرف الرقم) ← حركات دفتر المخزون ← القيد لو الوهمي داخل — كله في نفس الـ transaction."""
        from_v, to_v = bool(before["from_virtual"]), bool(before["to_virtual"])
        for line in before["lines"]:
            if line["layer_cost"] is None and not (from_v and to_v):
                raise BusinessError(f"سطر {line['line_no']} ({line['item_code']} {line['item_name']}): {NO_COST}.")
        updated = self.repository.set_status(transfer_id, "posted", SESSION.user_id, ex=tx,
                                             expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=transfer_id)
        v = self._snapshot(tx, transfer_id)
        stock: list[StockLine] = []
        for line in v["lines"]:
            qty = Decimal(line["base_qty"])
            out_index = len(stock)
            stock.append(StockLine(line["item_id"], v["from_warehouse_id"], -qty, v["from_kind"],
                                   unit_cost=None if from_v else line["layer_cost"]))
            stock.append(StockLine(line["item_id"], v["to_warehouse_id"], qty, v["to_kind"], transfer_of=out_index,
                                   unit_cost=line["layer_cost"] if from_v and not to_v else None))
        self.ledger.post(tx, doc_type=STOCK_DOC, source_id=transfer_id, source_no=v["transfer_no"],
                         movement_date=v["transfer_date"], lines=stock, allow_negative=self.can_negative())
        if from_v != to_v:
            values = self._moved_values(self.repository.movements(transfer_id, ex=tx))
            lines = [{"item": {"category_id": ln["category_id"]}} for ln in v["lines"]]
            posting = self._value_lines(from_v, to_v, lines, values)
            if posting:
                note = v["description"] or f"تحويل {v['from_name']} ← {v['to_name']}"
                self.posting.post_document(tx, doc_type=DOC_TYPE, source_id=transfer_id, source_no=v["transfer_no"],
                                           entry_date=v["transfer_date"],
                                           description=f"{note} — {v['from_name']} ← {v['to_name']}",
                                           lines=posting)
        self._record(tx, "post", transfer_id, before, v)
        return v

    # ---- حفظ مسودة / ترحيل / إلغاء ترحيل / مسح -------------------------------------
    def save_draft(self, transfer_id: int | None, data: dict[str, Any], expected_version: int | None = None,
                   post: bool = False) -> int:
        """يحفظ المسودة بسطورها (ولو ``post`` يرحّلها في نفس الـ transaction — يا الاتنين يا ولا حاجة)."""
        PermissionService.require(f"{PERM}.create" if transfer_id is None else f"{PERM}.edit")
        PermissionService.require(f"{PERM}.save")
        if post:
            PermissionService.require(f"{PERM}.post")
        header, lines = self._clean(data)
        with self._writing() as tx:
            before = None
            if transfer_id is None:
                transfer_id = self.repository.insert_transfer({**header, "user_id": SESSION.user_id}, ex=tx)
            else:
                before = self._lock(tx, int(transfer_id), expected_version, draft_only=True)
                updated = self.repository.update_transfer(int(transfer_id), header, ex=tx,
                                                          expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=transfer_id)
            self.repository.replace_lines(int(transfer_id), lines, ex=tx)
            after = self._snapshot(tx, int(transfer_id))
            self._record(tx, "create" if before is None else "update", int(transfer_id), before, after)
            if post:
                self._post(tx, int(transfer_id), after)
        return int(transfer_id)

    def post(self, transfer_id: int, expected_version: int | None = None) -> str:
        """ترحيل مسودة محفوظة ← بيرجّع الرقم الرسمي."""
        PermissionService.require(f"{PERM}.post")
        with self._writing() as tx:
            before = self._lock(tx, int(transfer_id), expected_version, draft_only=True)
            after = self._post(tx, int(transfer_id), before, expected_version)
        return after["transfer_no"]

    def unpost(self, transfer_id: int, expected_version: int | None = None) -> None:
        """إلغاء الترحيل (بالصلاحية بس): الحركات والقيد بيتمسحوا والتحويل بيرجع مسودة برقمه."""
        PermissionService.require(f"{PERM}.unpost")
        with self._writing() as tx:
            before = self._lock(tx, int(transfer_id), expected_version, posted_only=True)
            self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=int(transfer_id))
            self.ledger.remove(tx, doc_type=STOCK_DOC, source_id=int(transfer_id),
                               allow_negative=self.can_negative())
            updated = self.repository.set_status(int(transfer_id), "draft", None, ex=tx,
                                                 expected_version=expected_version)
            self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=transfer_id)
            self._record(tx, "unpost", int(transfer_id), before, self._snapshot(tx, int(transfer_id)))

    def delete_transfer(self, transfer_id: int, expected_version: int | None = None) -> None:
        PermissionService.require(f"{PERM}.delete")
        with self._writing() as tx:
            before = self._lock(tx, int(transfer_id), expected_version, draft_only=True)
            if before["transfer_no"]:
                raise BusinessError(f"التحويل {before['transfer_no']} له رقم رسمي — لا يُحذف حتى لا "
                                    "تنقطع الأرقام (عدّله ثم رحّله من جديد).")
            deleted = self.repository.delete_transfer(int(transfer_id), ex=tx, expected_version=expected_version)
            self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=transfer_id)
            self._record(tx, "delete", int(transfer_id), before, None)
