"""«الجرد والتسويات» — المرحلة 6، النموذج 1 «الكلاسيك» (اختيار المستخدم 2026-11-27).

* **الجرد مستند لمخزن واحد**: لكل (صنف + نوع فاتورة / بيان) «الفعلي» بالوحدة الأساسية قصاد **الرصيد الدفتري**
  (من دفتر المخزون آخر يوم الجرد). الفرق = الفعلي − الدفتري: **عجز** خروج · **زيادة** دخول · المطابق مالوش حركة.
* **الفرق بيتوزّع على أسعار التكلفة** (0084 — قرار المستخدم ق4 2026-12-24): العدّ للصنف كله زي ما هو، ومجموع التوزيع لازم
  = الفرق. لوحده لو الصنف ليه سعر واحد أو الرصيد هيبقى صفر (كل سعر بيتصفّر بسعره، حتى لو فيه سعر مكتوب)؛ وإلا
  المستخدم بيكتب سعر واحد للفرق كله (``unit_cost``) أو بيقسّمه (``costs``) — ومنه سعر جديد للزيادة، وقفل سعر رصيده
  بالسالب من سعر تاني. المسودة بتتحفظ من غيره والترحيل بيطلبه.
* **اللي مااتعدّش بيفضل برصيده** — إلا لو «اللي مااتعدّش = صفر» (الجرد الشامل): الترحيل بيعمله سطر بصفر لوحده.
* **«تسوية مباشرة»** (نوع من أنواع المستند، من غير جرد): السطر = صنف + نوع + كمية ± + السبب (تالف · كسر · عينات ·
  فرق عد · منتهي).
* **«حفظ مسودة»**: السطور اللي اتغيّرت بس، **كل سطر بإصداره** (جهازين بيعدّوا أصناف مختلفة في نفس الجرد الاتنين
  بيتحفظوا · نفس السطر التاني بيترفض بتعارض)، والرأس بيتعدّل (بإصداره) بس لو بياناته اتغيّرت.
* **«ترحيل»**: الأصناف بتتقفل ← الدفتري بيتحسب لحظتها ← الدفتري والفرق بيتكتبوا على السطور ← القاعدة بتصرف رقم
  ``SC-2026-00001`` ← **دفتر المخزون** بيسجّل حركة «تسوية جرد» لكل فرق ← **محرك الترحيل** بيعمل القيد بقيمة
  الحركات: الزيادة مدين المخزون / دائن «تسوية جرد المخزون» والعجز العكس. **المخزن الوهمي كميات بس من غير قيد.**
* الرصيد هيبقى بالسالب (جرد بتاريخ قديم واتصرف بعده) ← **ممنوع إلا بصلاحية «من غير رصيد»** للشاشة دي.
* **«إلغاء الترحيل»** بالصلاحية في السنة المفتوحة: الحركات والقيد بيتمسحوا والجرد يرجع مسودة **برقمه**.
* **«إظهار الدفتري»** (صلاحية): اللي مالوش الصلاحية بيعدّ «أعمى» — الخدمة مابترجّعلوش الدفتري ولا أسعار التكلفة ·
  واللي معاه وبيعرض أو بيرحّل بس بيشوف الكميات، وسعر التكلفة والقيمة والقيد بشرط باقي المستندات (``CostAccess``).
  اللي مايشوفش السعر، التوزيع المحفوظ بيفضل زي ما هو طول ما الكمية مااتغيّرتش.
* كل حاجة في ``sec.audit_log`` (الرأس + السطور اللي اتغيّرت).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Sequence

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.stock_count_repository import FIELDS, LINES, STATUSES, STOCK_DOC, StockCountRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.cost_access import CostAccess
from app.services.errors import BusinessError, ConcurrentEditError
from app.services.permission_service import PermissionService, guarded_output
from app.services.posting_service import PostingLine, PostingService
from app.services.stock_ledger_service import KINDS, StockCostError, StockLedgerService, StockLine, fmt_qty

PAGE_SIZE = 50
ZERO = Decimal("0")
CENT = Decimal("0.01")
QTY_STEP = Decimal("0.000001")
MAX_QTY = Decimal("999999999999")
MAX_COST = Decimal("999999999999")
MAX_LINES = 20000
WHOLE_WAREHOUSE = 1000               # أصناف أكتر من كده ← أرصدة المخزن كله أسرع من البحث صنف صنف
MAX_IMPORT = 200000                 # صفوف ملف الاستيراد (الصنف بصف لكل سعر تكلفة) — والأصناف نفسها بحد MAX_LINES
BIG_DIFF = Decimal("0.2")            # فرق أكبر من 20% من الرصيد ← تنبيه
DOC_TYPE = STOCK_DOC                 # القيد (acc.posting_doc_types) ودفتر المخزون (inv.stock_doc_types)
ENTITY, ENTITY_LABEL = "inv.stock_counts", "جرد وتسوية مخزون"
PERM = "inv.stock_counts"
BLIND_ERROR = "توزيع الفرق على أسعار التكلفة يحتاج إلى مستخدم له صلاحية «إظهار الدفتري»"
COUNT_TYPES: dict[str, str] = {"periodic": "دوري", "annual": "سنوي", "partial": "جزئي", "direct": "تسوية مباشرة"}
REASONS: dict[str, str] = {"damaged": "تالف", "broken": "كسر", "samples": "عينات", "count_diff": "فرق عد",
                           "expired": "منتهي الصلاحية"}
KIND_WORDS = {"فاتورة": "invoice", "invoice": "invoice", "بيان": "statement", "statement": "statement", "": "invoice"}
SHEET_COLUMNS = ("كود الصنف", "اسم الصنف", "النوع", "الوحدة", "سعر التكلفة", "الدفتري", "الفعلي")
SHEET_WIDTHS = {"اسم الصنف": 40, "النوع": 12, "الوحدة": 12}
_HEADER_WORDS = {"code": ("كود الصنف", "الكود", "كود", "code"), "kind": ("النوع", "فاتورة / بيان", "kind"),
                 "cost": ("سعر التكلفة", "التكلفة", "cost"),
                 "counted": ("الفعلي", "العدّ", "العد", "الكمية", "counted", "qty")}


def count_label(row: dict[str, Any]) -> str:
    """«SC-2026-00012» أو «مسودة 7»."""
    return row.get("count_no") or f"مسودة {row.get('draft_no')}"


def fmt(amount: Decimal) -> str:
    return f"{amount:,.2f}"


def _plain(qty: Decimal) -> str:
    """كمية جوه جملة عربي (من غير العلامة دي «-5» بتبان «5-»)."""
    return f"\u200e{fmt_qty(qty)}"


def _number(value: Any, label: str) -> Decimal | None:
    """الفاضي ← ``None`` · غير كده رقم بـ 6 كسور بالكتير."""
    if isinstance(value, Decimal):
        number = value
    else:
        text = str(value if value is not None else "").strip().replace(",", "").replace("٫", ".")
        if not text:
            return None
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise BusinessError(f"«{label}»: «{value}» ليس رقمًا.") from None
    if not number.is_finite():
        raise BusinessError(f"«{label}»: «{value}» ليس رقمًا.")
    if number != number.quantize(QTY_STEP):
        raise BusinessError(f"«{label}»: الكسور أكثر من 6 أرقام.")
    return number


def parse_counted(value: Any, label: str = "الفعلي") -> Decimal | None:
    """الفعلي: الفاضي = مااتعدّش (``None``) · الصفر مسموح (الصنف مش موجود) · السالب ممنوع."""
    qty = _number(value, label)
    if qty is None:
        return None
    if qty < 0:
        raise BusinessError(f"«{label}»: لا يمكن أن يكون الفعلي بالسالب.")
    if qty > MAX_QTY:
        raise BusinessError(f"«{label}»: الكمية أكبر من المسموح.")
    return qty


def parse_adjust(value: Any, label: str = "التسوية") -> Decimal | None:
    """كمية التسوية المباشرة: + زيادة · − عجز · الفاضي / الصفر = مفيش تسوية (``None``)."""
    qty = _number(value, label)
    if qty is None or qty == 0:
        return None
    if abs(qty) > MAX_QTY:
        raise BusinessError(f"«{label}»: الكمية أكبر من المسموح.")
    return qty


def parse_cost(value: Any, label: str = "التكلفة") -> Decimal | None:
    cost = _number(value, label)
    if cost is None:
        return None
    if cost < 0:
        raise BusinessError(f"«{label}»: لا يمكن أن تكون التكلفة بالسالب.")
    if cost > MAX_COST:
        raise BusinessError(f"«{label}»: التكلفة أكبر من المسموح.")
    return cost


def _distribute(diff: Decimal, after: Decimal, layers: Sequence[dict[str, Any]],
                known: Sequence[Decimal]) -> list[tuple[Decimal, Decimal]] | None:
    """توزيع الفرق لوحده: الرصيد هيبقى صفر ← كل سعر بيتصفّر · سعر واحد (في المخزن، ولو مش فيه: في الشركة) ← الفرق
    كله عليه · غير كده ``None`` (المستخدم بيختار)."""
    if after == 0 and layers:
        return [(r["cost"], -r["qty"]) for r in layers]
    options = [r["cost"] for r in layers] or list(known)
    return [(options[0], diff)] if len(options) == 1 else None


def line_state(*, direct: bool, book: Decimal, counted: Decimal | None = None, adjust: Decimal | None = None,
               layers: Sequence[dict[str, Any]] = (), known: Sequence[Decimal] = (), typed_cost: Decimal | None = None,
               split: Sequence[dict[str, Any]] = (), seen: Decimal | None = None, is_virtual: bool = False,
               zero_uncounted: bool = False) -> dict[str, Any]:
    """حالة سطر (للشاشة والمعاينة والترحيل — نفس الحسبة):

    ``layers`` = رصيد كل سعر تكلفة في المخزن · ``known`` = أسعار الصنف في الشركة (لو مالوش رصيد في المخزن) ·
    ``split`` = توزيع المستخدم · ``typed_cost`` = سعر واحد مكتوب للفرق كله (مابيتبصّلوش لو الرصيد هيبقى صفر: كل سعر
    بيتصفّر بسعره، وإلا سعر يفضل بالموجب وسعر بالسالب).

    ``state`` = none (مااتعدّش) · match (مطابق) · short (عجز) · over (زيادة) · ``diff`` · ``after`` (الرصيد بعد
    الترحيل) · ``costs`` = توزيع الفرق ``[{"cost", "qty", "value"}]`` · ``cost`` (لو سعر واحد) و ``value`` (القيمة
    بالإشارة) · ``need_cost`` = المستخدم لازم يختار السعر (خانة التكلفة بتتفتح) · ``clears`` = كل الأسعار
    بتتصفّر لوحدها · ``error`` (بيمنع الترحيل) · ``warning`` · ``auto`` = اتحسب صفر من «اللي مااتعدّش».
    """
    out: dict[str, Any] = {"state": "none", "diff": None, "after": book, "costs": [], "cost": None, "value": ZERO,
                           "need_cost": False, "clears": False, "error": "", "warning": "", "auto": False}
    if direct:
        if adjust is None:
            return out
        diff = adjust
    elif counted is None:
        if not zero_uncounted or not book:
            return out
        diff, out["auto"] = -book, True
    else:
        diff = counted - book
    out["diff"], out["after"] = diff, book + diff
    out["state"] = "match" if diff == 0 else ("short" if diff < 0 else "over")
    if not is_virtual and (diff or split):
        pairs: list[tuple[Decimal, Decimal]] | None
        if split:
            pairs = [(c["cost"], c["qty"]) for c in split]
            total = sum((q for _c, q in pairs), ZERO)
            if total != diff:
                out["error"] = (f"مجموع التوزيع على أسعار التكلفة ({_plain(total)}) يجب أن يساوي الفرق "
                                f"({_plain(diff)})")
        else:
            pairs = _distribute(diff, out["after"], layers, known)
            out["need_cost"] = pairs is None
            out["clears"] = out["after"] == 0 and bool(layers)
            if typed_cost is not None and not out["clears"]:
                pairs = [(typed_cost, diff)]
            if pairs is None:
                options = len(layers) or len(known)
                out["error"] = (f"للصنف أكثر من سعر تكلفة ({options}) — وزّع الفرق عليها" if options else
                                f"{'زيادة' if diff > 0 else 'عجز'} لصنف بلا سعر تكلفة — اكتب سعر التكلفة")
        out["costs"] = [{"cost": c, "qty": q, "value": (q * c).quantize(CENT, rounding=ROUND_HALF_UP)}
                        for c, q in pairs or []]
        out["cost"] = out["costs"][0]["cost"] if len(out["costs"]) == 1 else None
        out["value"] = sum((c["value"] for c in out["costs"]), ZERO)
    if not out["auto"] and not direct:
        if seen is not None and seen != book:
            out["warning"] = f"الدفتري تغيّر بعد العدّ (كان {_plain(seen)} وأصبح {_plain(book)}) — راجع العدّ"
        elif diff and book > 0 and abs(diff) > book * BIG_DIFF:
            out["warning"] = "الفرق أكبر من 20% من الرصيد — راجع العدّ"
    return out


def counts_of(layers: Sequence[dict[str, Any]], shares: dict[Decimal, Decimal]) -> dict[Decimal, Decimal | None]:
    """الفعلي لكل سعر من توزيع الفرق (لورقة العدّ) — السعر اللي لسه بالسالب ``None`` (الفاضي يفضل برصيده)."""
    out: dict[Decimal, Decimal | None] = {layer["cost"]: layer["qty"] for layer in layers}
    for cost, qty in shares.items():
        out[cost] = (out.get(cost) or ZERO) + qty
    return {cost: None if qty is not None and qty < 0 else qty for cost, qty in out.items()}


def split_counts(counts: dict[Decimal, Decimal], layers: Sequence[dict[str, Any]], zero_uncounted: bool = False
                 ) -> tuple[Decimal, list[dict[str, Decimal]]]:
    """الفعلي المكتوب لكل سعر ← (فعلي الصنف كله، توزيع الفرق على الأسعار). السعر اللي مااتكتبش يفضل برصيده الدفتري،
    ومع «غير المعدود = صفر» يتحسب صفر."""
    book = {layer["cost"]: layer["qty"] for layer in layers}
    final = {**({cost: ZERO for cost in book} if zero_uncounted else book), **counts}
    split = [{"cost": cost, "qty": qty - book.get(cost, ZERO)} for cost, qty in sorted(final.items())]
    return sum(final.values(), ZERO), [c for c in split if c["qty"]]


def book_of(layers: Sequence[dict[str, Any]]) -> Decimal:
    """الرصيد الدفتري = مجموع أرصدة أسعار التكلفة."""
    return sum((r["qty"] for r in layers), ZERO)


def _key(text: Any) -> str:
    return " ".join(str(text if text is not None else "").split()).lower()


class StockCountService(CostAccess):
    PERM = PERM

    def __init__(self, db: Database | None = None, repository: StockCountRepository | None = None,
                 ledger: StockLedgerService | None = None, audit: AuditService | None = None,
                 posting: PostingService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or StockCountRepository(self.db)
        self.ledger = ledger or StockLedgerService(self.db)
        self.audit = audit or AuditService(self.db)
        self.posting = posting or PostingService(self.db)
        self.guard = ConcurrencyGuard(self.db)

    @staticmethod
    def can_show_book() -> bool:
        """المستخدم يشوف الرصيد الدفتري والفروق؟ (من غيرها = جرد أعمى)."""
        return SESSION.can(f"{PERM}.show_book")

    @classmethod
    def can_see_cost_price(cls) -> bool:
        """سعر التكلفة هنا بيبيّن الدفتري ← «إظهار الدفتري» الأول، وبعدها نفس شرط باقي المستندات."""
        return cls.can_show_book() and super().can_see_cost_price()

    def search_period(self) -> tuple[dt.date, dt.date]:
        """كل السنين المالية — «🔍 بحث» بيفتح على الجرود كلها."""
        PermissionService.require(f"{PERM}.view")
        return self.repository.years_span()

    # ---- قراية -------------------------------------------------------------
    def list_counts(self, date_from: dt.date | None, date_to: dt.date | None, status: str = "all",
                    keyword: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        status = status if status in STATUSES else "all"
        offset = (max(1, int(page)) - 1) * page_size if page_size else 0
        rows = self.repository.list_counts(date_from, date_to, status, keyword.strip(), limit=page_size,
                                           offset=offset)
        if not self.can_see_cost_price():
            for row in rows:
                row["net_value"] = None
        return rows

    def count_counts(self, date_from: dt.date | None, date_to: dt.date | None, status: str = "all",
                     keyword: str = "") -> dict[str, int]:
        PermissionService.require(f"{PERM}.view")
        status = status if status in STATUSES else "all"
        row = self.repository.count_counts(date_from, date_to, status, keyword.strip())
        return {k: int(row[k]) for k in ("total", "drafts", "posted")}

    def get_count(self, count_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{PERM}.view")
        row = self.repository.get_count(int(count_id))
        if row is not None:
            row["label"] = count_label(row)
        return row

    def choices(self) -> dict[str, Any]:
        PermissionService.require(f"{PERM}.view")
        return {"warehouses": self.repository.warehouse_choices(), "items": self.repository.item_choices()}

    def sheet(self, warehouse_id: int | None, count_date: dt.date, count_id: int | None = None,
              count_type: str = "periodic") -> list[dict[str, Any]]:
        """صفوف جدول العدّ: كل (صنف + نوع) ليه رصيد دفتري في المخزن آخر يوم الجرد + السطور المحفوظة (التسوية
        المباشرة: المحفوظ بس) · الجرد المرحّل: سطوره بالدفتري والفرق والقيمة اللي اترحّلت."""
        PermissionService.require(f"{PERM}.view")
        rec = self.repository.get_count(int(count_id)) if count_id else None
        saved = self.repository.lines(int(count_id)) if count_id else []
        show = self._shown()
        if rec is not None and rec["status"] == "posted":
            moves = self._posted_costs(int(count_id))
            return [self._row(line, line, None, (), show, posted={
                "diff_qty": line["diff_qty"], "book_qty": line["book_qty"],
                **moves.get((int(line["item_id"]), line["stock_kind"]), self._sum_costs([]))}) for line in saved]
        if not warehouse_id:
            return []
        direct = count_type == "direct"
        usable = rec is not None and int(rec["warehouse_id"]) == int(warehouse_id) and \
            (rec["count_type"] == "direct") == direct
        lines = {(int(l["item_id"]), l["stock_kind"]): l for l in saved} if usable else {}
        book = self.repository.book_layers(int(warehouse_id), count_date, [k[0] for k in lines] if direct else None)
        keys = set(lines) | (set() if direct else set(book))
        items = self.repository.items([k[0] for k in keys])
        known = self._known(keys, book)
        rows = []
        for key in keys:
            item = items.get(key[0])
            if item is None or item["is_service"]:
                continue
            base = {"item_id": key[0], "stock_kind": key[1], "item_code": item["code"], "item_name": item["name"],
                    "item_active": item["is_active"], "unit_name": item["unit_name"],
                    "category_name": item["category_name"]}
            rows.append(self._row(base, lines.get(key), book.get(key, []), known.get(key[0], ()), show))
        rows.sort(key=lambda r: (str(r["item_code"]), r["stock_kind"]))
        return rows

    def _known(self, keys: Any, book: dict[tuple[int, str], list[dict[str, Any]]],
               ex: Executor | None = None) -> dict[int, list[Decimal]]:
        """أسعار الأصناف اللي مالهاش رصيد في المخزن (سعر الزيادة بيتاخد منها لو واحد بس)."""
        return self.ledger.layer_repository.known_costs([k[0] for k in keys if k not in book], ex=ex)

    @classmethod
    def _shown(cls) -> tuple[bool, bool]:
        """(الدفتري، سعر التكلفة) — المستخدم يشوف إيه."""
        return cls.can_show_book(), cls.can_see_cost_price()

    @staticmethod
    def _sum_costs(moves: list[dict[str, Any]]) -> dict[str, Any]:
        costs = [{"cost": m["unit_cost"], "qty": m["qty"], "value": Decimal(m["value"])} for m in moves
                 if not m["is_virtual"]]
        return {"costs": costs, "cost": costs[0]["cost"] if len(costs) == 1 else None,
                "value": sum((c["value"] for c in costs), ZERO)}

    def _posted_costs(self, count_id: int) -> dict[tuple[int, str], dict[str, Any]]:
        """الجرد المرحّل: ``costs`` · ``cost`` · ``value`` لكل (صنف + نوع) من حركاته."""
        moves: dict[tuple[int, str], list[dict[str, Any]]] = {}
        for m in self.repository.movements(count_id):
            moves.setdefault((int(m["item_id"]), m["stock_kind"]), []).append(m)
        return {key: self._sum_costs(rows) for key, rows in moves.items()}

    @staticmethod
    def _row(base: dict[str, Any], line: dict[str, Any] | None, layers: Any, known: Sequence[Decimal],
             shown: tuple[bool, bool], posted: dict[str, Any] | None = None) -> dict[str, Any]:
        line = line or {}
        show, cost = shown
        book = posted["book_qty"] if posted is not None else book_of(layers)
        row = {"item_id": int(base["item_id"]), "stock_kind": base["stock_kind"], "item_code": base["item_code"],
               "item_name": base["item_name"], "item_active": base.get("item_active", True),
               "unit_name": base.get("unit_name") or "", "category_name": base.get("category_name") or "",
               "book_qty": Decimal(book or 0) if show else None,
               "layers": layers if cost and posted is None else None, "known_costs": known if cost else (),
               "costs": [{"cost": c["cost"], "qty": c["qty"]} for c in (line.get("costs") or [] if cost else [])],
               "line_id": line.get("id"), "row_version": line.get("row_version"),
               "counted_qty": line.get("counted_qty"), "adjust_qty": line.get("adjust_qty"),
               "reason": line.get("reason"), "unit_cost": line.get("unit_cost") if cost else None,
               "seen_book_qty": line.get("seen_book_qty") if show else None,
               "auto_zero": bool(line.get("auto_zero")), "posted": posted is not None}
        if posted is not None:
            row["diff_qty"] = posted["diff_qty"] if show else None
            row["costs"] = posted["costs"] if cost else []
            row["cost"] = posted["cost"] if cost else None
            row["value"] = posted["value"] if cost else None
        return row

    def item_states(self, keys: list[tuple[int, str]], warehouse_id: int, count_date: dt.date) -> list[dict]:
        """صفوف جديدة في جدول العدّ (أصناف مش في الدفتر / سطور تسوية مباشرة): بيانات الصنف + الدفتري وأسعار التكلفة."""
        PermissionService.require(f"{PERM}.view")
        ids = [int(i) for i, _ in keys]
        items = self.repository.items(ids)
        book = self.repository.book_layers(int(warehouse_id), count_date, ids if len(ids) <= WHOLE_WAREHOUSE else None)
        known = self._known([(int(i), kind) for i, kind in keys], book)
        return [self._item_state(int(i), kind, items, book, known) for i, kind in keys]

    def _item_state(self, item_id: int, stock_kind: str, items: dict[int, dict],
                    book: dict[tuple[int, str], list[dict[str, Any]]], known: dict[int, list[Decimal]]) -> dict[str, Any]:
        item = items.get(item_id)
        if item is None:
            raise BusinessError("الصنف غير موجود (ربما حُذف).")
        if item["is_service"]:
            raise BusinessError(f"الصنف {item['code']} «{item['name']}» خدمي — لا رصيد له يُجرد.")
        if stock_kind not in KINDS:
            raise BusinessError("نوع البضاعة إما «فاتورة» أو «بيان».")
        key = (item_id, stock_kind)
        base = {"item_id": item_id, "stock_kind": stock_kind, "item_code": item["code"],
                "item_name": item["name"], "item_active": item["is_active"], "unit_name": item["unit_name"],
                "category_name": item["category_name"]}
        layers = book.get(key, [])
        return self._row(base, None, layers, () if layers else known.get(item_id, ()), self._shown())

    def cost_choices(self, item_id: int, stock_kind: str, warehouse_id: int, count_date: dt.date) -> list[dict[str, Any]]:
        """أسعار التكلفة اللي الفرق ممكن يتوزّع عليها ``[{"cost", "qty"}]``: رصيد كل سعر في المخزن آخر يوم الجرد (ومنه
        السالب عشان يتقفل)، وباقي أسعار الصنف برصيد صفر — للي بيشوف الدفتري بس."""
        PermissionService.require(f"{PERM}.view", f"{PERM}.show_book")
        PermissionService.require_any(f"{PERM}.view", self.SHOW_COST, f"{PERM}.create", f"{PERM}.edit")
        rows = self.repository.book_layers(int(warehouse_id), count_date, [int(item_id)]).get((int(item_id), stock_kind), [])
        have = {r["cost"] for r in rows}
        rest = self.ledger.layer_repository.known_costs([int(item_id)]).get(int(item_id), [])
        return sorted([*rows, *({"cost": c, "qty": ZERO} for c in rest if c not in have)], key=lambda r: r["cost"])

    # ---- التحقق --------------------------------------------------------------
    @staticmethod
    def _id(value: Any) -> int | None:
        return int(value) if value not in (None, "", 0) else None

    def _header(self, data: dict[str, Any]) -> dict[str, Any]:
        count_date = data.get("count_date")
        if isinstance(count_date, dt.datetime):
            count_date = count_date.date()
        if not isinstance(count_date, dt.date):
            raise BusinessError("تاريخ الجرد مطلوب.")
        warehouse_id = self._id(data.get("warehouse_id"))
        if warehouse_id is None:
            raise BusinessError("اختر المخزن.")
        count_type = data.get("count_type") or "periodic"
        if count_type not in COUNT_TYPES:
            raise BusinessError("نوع الجرد: دوري أو سنوي أو جزئي أو تسوية مباشرة.")
        description = " ".join(str(data.get("description") or "").split()) or None
        if description and len(description) > 500:
            raise BusinessError("الملاحظات أطول من المسموح (500 حرف).")
        return {"count_date": count_date, "warehouse_id": warehouse_id, "count_type": count_type,
                "zero_uncounted": bool(data.get("zero_uncounted")) and count_type != "direct",
                "description": description}

    def _line(self, raw: dict[str, Any], direct: bool, n: int) -> dict[str, Any]:
        """سطر من الشاشة ← قيم نضيفة · ``delete`` = الخانة فاضية (السطر يتشال)."""
        item_id = self._id(raw.get("item_id"))
        label = raw.get("label") or f"سطر {n}"
        if item_id is None:
            raise BusinessError(f"{label}: اختر الصنف.")
        kind = str(raw.get("stock_kind") or "invoice")
        if kind not in KINDS:
            raise BusinessError(f"{label}: النوع إما «فاتورة» أو «بيان».")
        out: dict[str, Any] = {"item_id": item_id, "stock_kind": kind, "label": label, "counted_qty": None,
                               "adjust_qty": None, "reason": None,
                               "unit_cost": parse_cost(raw.get("unit_cost"), f"تكلفة {label}"),
                               "costs": self._costs(raw.get("costs"), label),
                               "row_version": self._id(raw.get("row_version"))}
        if direct:
            out["adjust_qty"] = parse_adjust(raw.get("adjust_qty"), f"تسوية {label}")
            if out["adjust_qty"] is not None:
                reason = raw.get("reason") or ""
                if reason not in REASONS:
                    raise BusinessError(f"{label}: اختر سبب التسوية.")
                out["reason"] = reason
        else:
            out["counted_qty"] = parse_counted(raw.get("counted_qty"), f"فعلي {label}")
        out["delete"] = out["counted_qty"] is None and out["adjust_qty"] is None
        if out["delete"]:
            out["unit_cost"], out["costs"] = None, []
        return out

    @staticmethod
    def _costs(raw: Any, label: str) -> list[dict[str, Decimal]]:
        """توزيع الفرق من الشاشة: السعر المتكرر بيتجمّع والصفر بيتشال — من الأرخص للأغلى."""
        merged: dict[Decimal, Decimal] = {}
        for c in raw or []:
            cost = parse_cost(c.get("cost"), f"تكلفة {label}")
            qty = parse_adjust(c.get("qty"), f"توزيع {label}")
            if qty is None:
                continue
            if cost is None:
                raise BusinessError(f"{label}: اختر سعر التكلفة لكل كمية في التوزيع.")
            merged[cost] = merged.get(cost, ZERO) + qty
        return [{"cost": c, "qty": q} for c, q in sorted(merged.items()) if q]

    def _lines(self, raw: list[dict[str, Any]], direct: bool, *, strict: bool = True) -> list[dict[str, Any]]:
        rows = list(raw or [])
        if len(rows) > MAX_LINES:
            raise BusinessError(f"الحد الأقصى للجرد الواحد {MAX_LINES:,} سطر.")
        out: list[dict[str, Any]] = []
        seen: set[tuple[int, str]] = set()
        for n, r in enumerate(rows, start=1):
            try:
                line = self._line(r, direct, n)
            except BusinessError:
                if strict:
                    raise
                continue
            key = (line["item_id"], line["stock_kind"])
            if key in seen:
                if strict:
                    raise BusinessError(f"{line['label']}: الصنف مكرر بنفس النوع في الجرد.")
                continue
            seen.add(key)
            out.append(line)
        return out

    # ---- المعاينة (الإجماليات · الأخطاء · القيد اللي هيتعمل) ------------------------------------
    def review(self, data: dict[str, Any], count_id: int | None = None) -> dict[str, Any]:
        """معاينة من غير كتابة — ``data["lines"]`` = **كل** السطور اللي على الشاشة (مش اللي اتغيّر بس).

        ``checks`` = [(ok / no / warn / info، النص)] · ``lines`` = {(الصنف، النوع): حالة السطر} · ``totals`` ·
        ``entry`` = سطور القيد اللي هيتعمل (أو ``None``) · ``ready`` = مفيش ✖. للجرد المرحّل (``count_id``):
        الإجماليات والقيد اللي اترحّلوا.
        """
        PermissionService.require(f"{PERM}.view")
        checks: list[tuple[str, str]] = []
        totals = {"rows": 0, "counted": 0, "uncounted": 0, "match": 0, "short_n": 0, "short_value": ZERO,
                  "over_n": 0, "over_value": ZERO, "net": ZERO}
        out: dict[str, Any] = {"checks": checks, "lines": {}, "totals": totals, "entry": None, "entry_error": "",
                               "ready": False, "show_book": self.can_show_book()}
        rec = self.repository.get_count(int(count_id)) if count_id else None
        if rec is not None and rec["status"] == "posted":
            return self._posted_review(rec, out)
        try:
            header = self._header(data)
            direct = header["count_type"] == "direct"
            lines = self._lines(data.get("lines") or [], direct, strict=False)
        except BusinessError as exc:
            checks.append(("no", str(exc)))
            return out
        line_error = ""
        try:
            self._lines(data.get("lines") or [], direct)
        except BusinessError as exc:
            line_error = str(exc)
        wh = self.repository.warehouse(header["warehouse_id"])
        if wh is None:
            checks.append(("no", "المخزن غير موجود (ربما حُذف)."))
            return out
        if not wh["is_active"]:
            checks.append(("no", f"المخزن «{wh['name_ar']}» موقوف — اختر مخزنًا نشطًا."))
        day = header["count_date"]
        virtual = bool(wh["is_virtual"])
        entered = {(l["item_id"], l["stock_kind"]): l for l in lines if not l["delete"]}
        book = self.repository.book_layers(header["warehouse_id"], day, [k[0] for k in entered] if direct else None)
        keys = set(entered) | (set() if direct else set(book))
        items = self.repository.items([k[0] for k in keys])
        known = self._known(entered, book)
        saved = {(int(l["item_id"]), l["stock_kind"]): l for l in self.repository.lines(int(count_id))} \
            if count_id else {}
        show, see = self._shown()
        errors, changed, big = [], 0, 0
        values: list[tuple[Decimal, Any]] = []
        for key in sorted(keys):
            item = items.get(key[0])
            if item is None or item["is_service"]:
                continue
            old = saved.get(key)
            line = self._with_saved_costs(entered[key], old) if key in entered else None
            state = line_state(
                direct=direct, book=book_of(book.get(key, [])), counted=line["counted_qty"] if line else None,
                adjust=line["adjust_qty"] if line else None, layers=book.get(key, []), known=known.get(key[0], ()),
                typed_cost=line["unit_cost"] if line else None, split=line["costs"] if line else (),
                seen=old["seen_book_qty"] if old is not None and line is not None
                and old["counted_qty"] is not None and Decimal(old["counted_qty"]) == line["counted_qty"]
                else None,                                      # اتعدّ تاني دلوقتي ← مفيش تنبيه قديم
                is_virtual=virtual, zero_uncounted=header["zero_uncounted"])
            state["category_id"] = item["category_id"]
            state["label"] = f"{item['code']} «{item['name']}» ({KINDS[key[1]]})"
            out["lines"][key] = state
            totals["rows"] += 1
            if line is None:
                totals["uncounted"] += 1
            else:
                totals["counted"] += 1
            if state["state"] == "match":
                totals["match"] += 1
            elif state["state"] == "short":
                totals["short_n"] += 1
                totals["short_value"] += -state["value"]
            elif state["state"] == "over":
                totals["over_n"] += 1
                totals["over_value"] += state["value"]
            if state["error"] and show:                         # ظهورها واختفاؤها بيقول للأعمى الدفتري كام
                errors.append(f"{state['label']}: {state['error']}")
            if state["warning"].startswith("الدفتري"):
                changed += 1
            elif state["warning"]:
                big += 1
            values += [(c["value"], item["category_id"]) for c in state["costs"] if c["value"]]
        totals["net"] = sum((v for v, _c in values), ZERO)

        if line_error:
            checks.append(("no", line_error))
        if not totals["counted"] and not (header["zero_uncounted"] and totals["rows"]):
            checks.append(("no", "لا توجد سطور تسوية — أضف صنفًا واكتب الكمية." if direct else
                           "لم يُعدّ أي صنف — اكتب الفعلي لصنف واحد على الأقل."))
        elif direct:
            checks.append(("ok", f"سطور التسوية في «{wh['name_ar']}»: {totals['counted']}"))
        else:
            checks.append(("ok", f"تم عدّ {totals['counted']} من {totals['rows']} أصناف في "
                                 f"«{wh['name_ar']}»"))
        for text in errors[:5]:
            checks.append(("no", text))
        if len(errors) > 5:
            checks.append(("no", f"وسطور أخرى فيها المشكلة نفسها: {len(errors) - 5}"))
        if changed:
            checks.append(("warn", f"أصناف تغيّر رصيدها الدفتري بعد العدّ (حركة من جهاز آخر): {changed} — "
                                   "راجع العدّ؛ يُحسب الفرق على الدفتري وقت الترحيل."))
        if big:
            checks.append(("warn", f"أصناف فرقها أكبر من 20% من الرصيد: {big} — راجع العدّ."))
        if not direct and totals["uncounted"]:
            checks.append(("warn", f"أصناف لم تُعدّ: {totals['uncounted']} — ستُحسب صفرًا (عجز بكل رصيدها) لأن "
                                   "«غير المعدود = صفر» محدد.") if header["zero_uncounted"] else
                          ("info", f"أصناف لم تُعدّ: {totals['uncounted']} — يبقى رصيدها كما هو."))
        if totals["match"]:
            checks.append(("ok", f"أصناف مطابقة: {totals['match']}"))
        if totals["short_n"]:
            checks.append(("info", f"أصناف فيها عجز: {totals['short_n']}" +
                           ("" if virtual or not see else f" بقيمة {fmt(totals['short_value'])}")))
        if totals["over_n"]:
            checks.append(("info", f"أصناف فيها زيادة: {totals['over_n']}" +
                           ("" if virtual or not see else f" بقيمة {fmt(totals['over_value'])}")))
        if show:
            self._negative_check(checks, out["lines"], header, wh, count_id)
        year = self.repository.year_of(day)
        if year is None:
            checks.append(("no", f"لا توجد سنة مالية تشمل تاريخ {day:%d/%m/%Y}."))
        elif year["status"] == "closed":
            checks.append(("no", f"السنة المالية {year['year_code']} مقفلة."))
        else:
            checks.append(("ok", f"التاريخ في سنة {year['year_code']} المفتوحة"))

        if virtual:
            checks.append(("info", "المخزن الوهمي: تُصحَّح الكميات فقط بدون قيد"))
        elif not values:
            checks.append(("info", "لا توجد فروق لها قيمة، فلا قيد"))
        else:
            try:
                built = self.posting.build(DOC_TYPE, self._posting_lines(values))
                out["entry"] = self._named(built)
            except BusinessError as exc:
                out["entry_error"] = str(exc)
                checks.append(("no", f"القيد: {exc}"))
        out["ready"] = not any(c[0] == "no" for c in checks)
        return self._hide_book(out)

    def _hide_book(self, out: dict[str, Any]) -> dict[str, Any]:
        """من غير صلاحية «إظهار الدفتري»: المعاينة بترجّع عدد اللي اتعدّ والأغلاط بس (من غير فروق ولا قيم ولا قيد)."""
        totals = out["totals"]
        if out["show_book"]:
            if not self.can_see_cost_price():
                for key in ("short_value", "over_value", "net"):
                    totals[key] = None
                out["entry"], out["entry_error"] = None, ""
                out["lines"] = {key: {**state, "costs": [], "cost": None, "value": ZERO}
                                for key, state in out["lines"].items()}
            return out
        for key in ("match", "short_n", "over_n"):
            totals[key] = 0
        for key in ("short_value", "over_value", "net"):
            totals[key] = ZERO
        out["lines"], out["entry"], out["entry_error"] = {}, None, ""
        out["checks"][:] = [c for c in out["checks"] if c[0] == "no"]
        return out

    def _negative_check(self, checks: list[tuple[str, str]], states: dict[tuple[int, str], dict[str, Any]],
                        header: dict[str, Any], wh: dict[str, Any], count_id: int | None) -> None:
        """العجز بتاريخ الجرد هيخلّي يوم بعده بالسالب؟ (اتصرف من الصنف بعد يوم الجرد)."""
        virtual = bool(wh["is_virtual"])
        shorts = [(k, s) for k, s in states.items()
                  if (s["state"] == "short" if virtual else any(c["qty"] < 0 for c in s["costs"]))]
        if not shorts:
            return
        warehouse_id, day = header["warehouse_id"], header["count_date"]
        if virtual:
            have = {kind: self.ledger.available_many([k[0] for k, _s in shorts if k[1] == kind], warehouse_id, kind, day)
                    for kind in {k[1] for k, _s in shorts}}
            bad = [s["label"] for k, s in shorts if -s["diff"] > have[k[1]][k[0]]]
        else:
            layers = self.ledger.layers_many([(k[0], warehouse_id, k[1]) for k, _s in shorts], day)
            bad = []
            for key, state in shorts:
                left = {r["cost"]: r["qty"] for r in layers.get((key[0], warehouse_id, key[1]), ())}
                if any(-c["qty"] > left.get(c["cost"], ZERO) for c in state["costs"] if c["qty"] < 0):
                    bad.append(state["label"])
        if not bad:
            return
        can = SESSION.can(f"{PERM}.negative")
        tail = "يُرحَّل بصلاحية «من غير رصيد»" if can else "يحتاج إلى صلاحية «من غير رصيد»"
        checks.append(("warn" if can else "no",
                       f"أصناف يجعل عجزها رصيد «{wh['name_ar']}» بالسالب: {len(bad)} ({bad[0]}"
                       f"{' …' if len(bad) > 1 else ''}) — {tail}"))

    def _posted_review(self, rec: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
        totals, checks = out["totals"], out["checks"]
        lines = self.repository.lines(int(rec["id"]))
        moves = self._posted_costs(int(rec["id"]))
        for line in lines:
            key = (int(line["item_id"]), line["stock_kind"])
            diff = Decimal(line["diff_qty"] or 0)
            moved = moves.get(key) or self._sum_costs([])
            value = moved["value"]
            totals["net"] += value
            totals["rows"] += 1
            totals["counted"] += 1
            if diff == 0:
                totals["match"] += 1
            elif diff < 0:
                totals["short_n"] += 1
                totals["short_value"] += -value
            else:
                totals["over_n"] += 1
                totals["over_value"] += value
            out["lines"][key] = {"state": "match" if diff == 0 else ("short" if diff < 0 else "over"),
                                 "diff": diff, "after": Decimal(line["book_qty"] or 0) + diff,
                                 **moved, "need_cost": False, "error": "", "warning": "", "auto": bool(line["auto_zero"])}
        entry = self.posting.entry_for(DOC_TYPE, int(rec["id"]))
        if entry:
            out["entry"] = [{"account_code": ln["account_code"], "account_name": ln["account_name"],
                             "debit": ln["debit"], "credit": ln["credit"]} for ln in entry.get("lines") or []]
        checks.append(("ok", f"مرحّل برقم {rec['count_no']} — {totals['short_n']} عجز · {totals['over_n']} زيادة · "
                             f"{totals['match']} مطابق"))
        out["ready"] = True
        return self._hide_book(out)

    @staticmethod
    def _posting_lines(values: list[tuple[Decimal, Any]]) -> list[PostingLine]:
        """الزيادة بمبلغ موجب (مدين المخزون / دائن التسوية) · العجز بالسالب (الجنب بيتقلب)."""
        lines: list[PostingLine] = []
        for value, category_id in values:
            if value:
                lines.append(PostingLine("inventory", value, category_id=category_id))
                lines.append(PostingLine("adjustment", value))
        return lines

    def _named(self, built: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ids = sorted({ln["account_id"] for ln in built})
        names = {int(r["id"]): r for r in self.db.fetch_all(
            "SELECT id, code, name_ar FROM acc.accounts WHERE id = ANY(%s)", [ids])}
        return [{"account_code": names.get(ln["account_id"], {}).get("code", ""),
                 "account_name": names.get(ln["account_id"], {}).get("name_ar", ""),
                 "debit": ln["debit"], "credit": ln["credit"]} for ln in built]

    # ---- مساعدات الكتابة ----------------------------------------------------------
    def _lock(self, tx: Executor, count_id: int, expected_version: int | None, *, draft_only: bool = False,
              posted_only: bool = False) -> dict[str, Any]:
        before = self.repository.get_count(int(count_id), ex=tx, for_update=True)
        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=count_id)
        if before is None:
            raise BusinessError("الجرد غير موجود (ربما حُذف).")
        if before["year_status"] == "closed":
            raise BusinessError(f"السنة المالية {before['year_code']} مقفلة — لا يمكن تعديل جرودها.")
        if draft_only and before["status"] != "draft":
            raise BusinessError(f"الجرد {count_label(before)} مرحّل — ألغِ ترحيله أولًا لتعديله.")
        if posted_only and before["status"] != "posted":
            raise BusinessError(f"الجرد {count_label(before)} غير مرحّل.")
        return before

    @staticmethod
    def _line_audit(line: dict[str, Any] | None) -> dict[str, Any] | None:
        if line is None:
            return None
        return {k: line.get(k) for k in ("id", "item_id", "item_code", "item_name", "stock_kind", "counted_qty",
                                         "adjust_qty", "reason", "unit_cost", "costs", "book_qty", "diff_qty", "auto_zero")}

    def _record(self, tx: Executor, action: str, count_id: int, before: dict | None, after: dict | None,
                changes: list[tuple[dict | None, dict | None]] | None = None) -> None:
        row = after or before or {}
        lines = None
        if changes:
            lines = {LINES: {"before": [self._line_audit(b) for b, _a in changes if b is not None],
                             "after": [self._line_audit(a) for _b, a in changes if a is not None]}}
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=count_id, entity_label=ENTITY_LABEL,
                          record_label=f"{count_label(row)} — {row.get('warehouse_name') or ''} — "
                                       f"{COUNT_TYPES.get(row.get('count_type'), '')}",
                          before=before, after=after, lines=lines)

    @staticmethod
    def _line_conflict(label: str, deleted: bool = False) -> ConcurrentEditError:
        if deleted:
            return ConcurrentEditError(f"{label}: حُذف السطر من جهاز آخر بعد فتح الجرد — اضغط «تحديث» "
                                       "لعرض العدّ الجديد.", deleted=False)
        return ConcurrentEditError(f"{label}: عُدّ الصنف (أو عُدِّل) من جهاز آخر بعد فتح الجرد — اضغط "
                                   "«تحديث» لعرض العدّ الجديد.")

    @classmethod
    def _with_saved_costs(cls, line: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
        """اللي مايشوفش سعر التكلفة شاشته مابيجيلهاش السعر ولا التوزيع: السعر الواحد المحفوظ بيفضل، والتوزيع بيفضل طول ما
        الكمية (الفعلي أو التسوية) زي المحفوظ."""
        if cls.can_see_cost_price() or saved is None:
            return line
        same = all(saved[k] == line[k] for k in ("counted_qty", "adjust_qty"))
        return {**line, "unit_cost": saved["unit_cost"],
                "costs": [{"cost": c["cost"], "qty": c["qty"]} for c in saved["costs"]] if same else []}

    @staticmethod
    def _by_key(lines: list[dict[str, Any]]) -> dict[tuple[int, str], dict[str, Any]]:
        return {(int(line["item_id"]), line["stock_kind"]): line for line in lines}

    def _apply_lines(self, tx: Executor, count_id: int, changes: list[dict[str, Any]],
                     saved: dict[tuple[int, str], dict[str, Any]],
                     book: dict[tuple[int, str], list[dict[str, Any]]]) -> list[tuple[dict | None, dict | None]]:
        """السطور اللي اتغيّرت ← ``[(قبل، بعد)]`` للسجل — قراية السطور مرة قبل ومرة بعد مش لكل سطر."""
        done = [key for key in (self._apply_line(tx, count_id, c, saved, book) for c in changes) if key is not None]
        after = self._by_key(self.repository.lines(count_id, ex=tx)) if done else {}
        return [(saved.get(key), after.get(key)) for key in done]

    def _apply_line(self, tx: Executor, count_id: int, change: dict[str, Any],
                    saved: dict[tuple[int, str], dict[str, Any]],
                    book: dict[tuple[int, str], list[dict[str, Any]]]) -> tuple[int, str] | None:
        """تغيير سطر واحد بالإصدار اللي الشاشة شافته ← مفتاحه، أو ``None`` لو مفيش حاجة اتغيّرت."""
        key = (change["item_id"], change["stock_kind"])
        label, version, existing = change["label"], change["row_version"], saved.get(key)
        change = self._with_saved_costs(change, existing)
        values = {k: change[k] for k in ("counted_qty", "adjust_qty", "reason", "unit_cost")}
        seen, costs = book_of(book.get(key, [])), change["costs"]
        if existing is None:
            if change["delete"]:
                return None                                       # الشاشة شايفاه فاضي (أو اتمسح خلاص)
            if version:
                raise self._line_conflict(label, deleted=True)
            line_id = self.repository.insert_line(
                count_id, {**values, "item_id": key[0], "stock_kind": key[1], "seen_book_qty": seen},
                SESSION.user_id, tx)
            if costs:
                self.repository.replace_costs(line_id, costs, tx)
            return key
        old_costs = [{"cost": c["cost"], "qty": c["qty"]} for c in existing["costs"]]
        same = not change["delete"] and costs == old_costs and all(
            (existing[k] is None) == (v is None) and (v is None or (
                Decimal(existing[k]) == v if isinstance(v, Decimal) else existing[k] == v))
            for k, v in values.items())
        if not version or int(version) != int(existing["row_version"]):
            if same:
                return None                                       # الجهاز التاني كتب نفس القيمة — مفيش تعارض
            raise self._line_conflict(label)
        if same:
            return None
        if change["delete"]:
            touched = self.repository.delete_line(int(existing["id"]), tx, expected_version=existing["row_version"])
        else:
            touched = self.repository.update_line(int(existing["id"]), {**values, "seen_book_qty": seen},
                                                  SESSION.user_id, tx, expected_version=existing["row_version"])
        if not touched:
            raise self._line_conflict(label)
        if not change["delete"] and (costs or old_costs):
            self.repository.replace_costs(int(existing["id"]), costs, tx)
        return key

    @contextmanager
    def _blind_refusal(self) -> Iterator[None]:
        """رفض دفتر المخزون فيه الأصناف وأرصدتها ← رسالة عامة للي مالوش «إظهار الدفتري»."""
        try:
            yield
        except StockCostError:
            if self.can_show_book():
                raise
            raise BusinessError("الجرد يجعل رصيد أصناف بالسالب — يراجعه مستخدم له صلاحية «إظهار الدفتري».") from None

    def _check_seen(self, tx: Executor, count_id: int, seen: dict[tuple[int, str], int] | None) -> None:
        """السطور اللي الشاشة عرضتها على المستخدم (``seen`` = إصدار كل سطر) لسه هي اللي هتترحّل؟ سطر جهاز تاني مابيغيّرش
        إصدار الرأس."""
        if seen is None:
            return
        now = {(int(l["item_id"]), l["stock_kind"]): int(l["row_version"]) for l in self.repository.lines(count_id, ex=tx)}
        if now != seen:
            raise ConcurrentEditError("عُدّت أصناف في الجرد (أو عُدِّلت) من جهاز آخر بعد فتحه — اضغط «تحديث» وراجع العدّ "
                                      "الجديد قبل الترحيل.")

    def _post(self, tx: Executor, count_id: int, before: dict[str, Any],
              expected_version: int | None = None) -> dict[str, Any]:
        """قفل الأصناف ← الدفتري والفرق وتوزيعه على السطور ← الحالة مرحّل (القاعدة بتصرف الرقم) ← حركات «تسوية جرد» ←
        القيد بقيمتها — كله في نفس الـ transaction."""
        v = self.repository.get_count(count_id, ex=tx)
        direct = v["count_type"] == "direct"
        wh, day, virtual = int(v["warehouse_id"]), v["count_date"], bool(v["is_virtual"])
        lines = self.repository.lines(count_id, ex=tx)
        item_ids = {int(l["item_id"]) for l in lines}
        book: dict[tuple[int, str], list[dict[str, Any]]] = {}
        for _ in range(4):                 # الأصناف بتتقفل وبعدين الدفتري يتقرا — محدش يحرّكها وإحنا بنحسب
            if item_ids:
                self.ledger.repository.lock_items(sorted(item_ids), tx)
            book = self.repository.book_layers(wh, day, None if v["zero_uncounted"] else sorted(item_ids), ex=tx)
            extra = {k[0] for k in book} - item_ids if v["zero_uncounted"] else set()
            if not extra:
                break
            item_ids |= extra
        if v["zero_uncounted"]:
            have = {(int(l["item_id"]), l["stock_kind"]) for l in lines}
            for key in sorted(k for k in set(book) - have if book_of(book[k])):
                self.repository.insert_line(count_id, {"item_id": key[0], "stock_kind": key[1], "counted_qty": ZERO,
                                                       "seen_book_qty": book_of(book[key]), "auto_zero": True},
                                            SESSION.user_id, tx)
            lines = self.repository.lines(count_id, ex=tx)
        if not lines:
            raise BusinessError("لم يُعدّ أي صنف — اكتب الفعلي لصنف واحد على الأقل قبل الترحيل.")
        if len(lines) > MAX_LINES:
            raise BusinessError(f"الحد الأقصى للجرد الواحد {MAX_LINES:,} سطر.")
        known = self._known([(int(l["item_id"]), l["stock_kind"]) for l in lines], book, ex=tx)
        stock: list[StockLine] = []
        categories: list[Any] = []
        for line in lines:
            key = (int(line["item_id"]), line["stock_kind"])
            state = line_state(direct=direct, book=book_of(book.get(key, [])), counted=line["counted_qty"],
                               adjust=line["adjust_qty"], layers=book.get(key, []), known=known.get(key[0], ()),
                               typed_cost=line["unit_cost"], split=line["costs"], is_virtual=virtual)
            if state["error"]:
                raise BusinessError(f"الصنف {line['item_code']} «{line['item_name']}» ({KINDS[line['stock_kind']]}): "
                                    f"{state['error']}." if self.can_show_book() else f"{BLIND_ERROR}.")
            self.repository.set_posted_values(int(line["id"]), state["after"] - state["diff"], state["diff"], tx)
            if virtual:
                moves = [(None, state["diff"])] if state["diff"] else []
            else:
                moves = [(c["cost"], c["qty"]) for c in state["costs"]]
                if not line["costs"]:
                    self.repository.replace_costs(int(line["id"]), state["costs"], tx, is_auto=True)
            stock += [StockLine(key[0], wh, qty, key[1], unit_cost=cost) for cost, qty in moves]
            categories += [line["category_id"]] * len(moves)
        updated = self.repository.set_status(count_id, "posted", SESSION.user_id, ex=tx,
                                             expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=count_id)
        v = self.repository.get_count(count_id, ex=tx)
        if stock:
            with self._blind_refusal():
                moved = self.ledger.post(tx, doc_type=STOCK_DOC, source_id=count_id, source_no=v["count_no"],
                                         movement_date=day, lines=stock,
                                         allow_negative=SESSION.can(f"{PERM}.negative"))
            values: list[tuple[Decimal, Any]] = []
            if not virtual:
                for m in moved:
                    amount = abs(Decimal(m["booked_value"] or m["value"] or 0))
                    if amount:
                        values.append((amount if m["qty"] > 0 else -amount, categories[int(m["line_no"]) - 1]))
            posting = self._posting_lines(values)
            if posting:
                kind = "تسوية مباشرة" if direct else f"جرد {COUNT_TYPES[v['count_type']]}"
                note = v["description"] or kind
                self.posting.post_document(tx, doc_type=DOC_TYPE, source_id=count_id, source_no=v["count_no"],
                                           entry_date=day, description=f"{note} — {v['warehouse_name']}",
                                           lines=posting)
        self._record(tx, "post", count_id, before, v,
                     [(None, l) for l in self.repository.lines(count_id, ex=tx) if l["diff_qty"] or l["costs"]])
        return v

    # ---- حفظ مسودة / ترحيل / إلغاء ترحيل / مسح -------------------------------------
    def save_draft(self, count_id: int | None, data: dict[str, Any], expected_version: int | None = None,
                   post: bool = False, seen: dict[tuple[int, str], int] | None = None) -> int:
        """يحفظ المسودة: الرأس (بإصداره لو اتغيّر) + **السطور اللي اتغيّرت بس** (``data["lines"]`` — كل سطر
        بالإصدار اللي الشاشة شافته) · ولو ``post`` يرحّلها في نفس الـ transaction (يا الاتنين يا ولا حاجة)، و``seen``
        زي ``post``."""
        PermissionService.require(f"{PERM}.create" if count_id is None else f"{PERM}.edit")
        PermissionService.require(f"{PERM}.save")
        if post:
            PermissionService.require(f"{PERM}.post")
        header = self._header(data)
        direct = header["count_type"] == "direct"
        changes = self._lines(data.get("lines") or [], direct)
        try:
            with self._writing() as tx:
                before, saved = None, {}
                if count_id is None:
                    count_id = self.repository.insert_count({**header, "user_id": SESSION.user_id}, ex=tx)
                else:
                    count_id = int(count_id)
                    before = self._lock(tx, count_id, None, draft_only=True)     # كل اللي بيعدّوا بيستنوا القفل ده
                    if any(before[k] != header[k] for k in FIELDS):
                        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=count_id)
                        if int(before["warehouse_id"]) != header["warehouse_id"] or \
                                (before["count_type"] == "direct") != direct:
                            self.repository.delete_lines(count_id, tx)          # عدّ مخزن تاني / شكل تاني
                        updated = self.repository.update_count(count_id, header, ex=tx,
                                                               expected_version=expected_version)
                        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=count_id)
                    if post:                                      # بعد مسح سطور المخزن أو النوع القديم
                        self._check_seen(tx, count_id, seen)
                book = self.repository.book_layers(header["warehouse_id"], header["count_date"],
                                                   [c["item_id"] for c in changes if not c["delete"]], ex=tx)
                if before is not None and changes:
                    saved = self._by_key(self.repository.lines(count_id, ex=tx))
                applied = self._apply_lines(tx, count_id, changes, saved, book)
                after = self.repository.get_count(count_id, ex=tx)
                if before is None or applied or any(before[k] != after[k] for k in FIELDS):
                    self._record(tx, "create" if before is None else "update", count_id, before, after, applied)
                if post:
                    self._post(tx, count_id, after)
        except psycopg.errors.UniqueViolation as exc:
            raise ConcurrentEditError("عُدّ صنف في الجرد من جهاز آخر في اللحظة نفسها — اضغط «تحديث» لعرض "
                                      "العدّ الجديد.") from exc
        return int(count_id)

    def post(self, count_id: int, expected_version: int | None = None,
             seen: dict[tuple[int, str], int] | None = None) -> str:
        """ترحيل مسودة محفوظة ← بيرجّع الرقم الرسمي. ``seen`` = ``{(الصنف، النوع): إصدار السطر}`` اللي المستخدم راجعه."""
        PermissionService.require(f"{PERM}.post")
        with self._writing() as tx:
            before = self._lock(tx, int(count_id), expected_version, draft_only=True)
            self._check_seen(tx, int(count_id), seen)
            after = self._post(tx, int(count_id), before, expected_version)
        return after["count_no"]

    def unpost(self, count_id: int, expected_version: int | None = None) -> None:
        """إلغاء الترحيل (بالصلاحية بس): الحركات والقيد بيتمسحوا والجرد بيرجع مسودة برقمه."""
        PermissionService.require(f"{PERM}.unpost")
        with self._writing() as tx:
            before = self._lock(tx, int(count_id), expected_version, posted_only=True)
            self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=int(count_id))
            with self._blind_refusal():
                self.ledger.remove(tx, doc_type=STOCK_DOC, source_id=int(count_id),
                                   allow_negative=SESSION.can(f"{PERM}.negative"))
            updated = self.repository.set_status(int(count_id), "draft", None, ex=tx,
                                                 expected_version=expected_version)
            self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=count_id)
            self.repository.clear_posted_values(int(count_id), tx)
            self._record(tx, "unpost", int(count_id), before, self.repository.get_count(int(count_id), ex=tx))

    def delete_count(self, count_id: int, expected_version: int | None = None) -> None:
        PermissionService.require(f"{PERM}.delete")
        with self._writing() as tx:
            before = self._lock(tx, int(count_id), expected_version, draft_only=True)
            if before["count_no"]:
                raise BusinessError(f"الجرد {before['count_no']} صدر له رقم رسمي — لا يمكن حذفه "
                                    "حتى لا تنقطع الأرقام (عدّله ورحّله من جديد).")
            old = self.repository.lines(int(count_id), ex=tx)
            deleted = self.repository.delete_count(int(count_id), ex=tx, expected_version=expected_version)
            self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=count_id)
            self._record(tx, "delete", int(count_id), before, None, [(l, None) for l in old])

    def entry_for(self, count_id: int) -> dict[str, Any] | None:
        """قيد الجرد المرحّل بسطوره."""
        PermissionService.require(f"{PERM}.view")
        return self.posting.entry_for(DOC_TYPE, int(count_id))

    # ---- إكسل: نموذج العدّ + استيراد الفعلي ------------------------------------------------
    @staticmethod
    def _sheet_lines(row: dict[str, Any], by_cost: bool) -> Iterator[tuple[Any, Any, Any]]:
        """سطور الصنف في الورقة (سعر التكلفة · الدفتري · الفعلي): سطر لكل سعر، أو سطر واحد للصنف كله."""
        layers = row.get("layers") or []
        if not by_cost or not layers:
            yield None, row.get("book_qty"), row.get("counted_qty")
            return
        book, counted = {layer["cost"]: layer["qty"] for layer in layers}, row.get("counted_costs") or {}
        for cost in sorted({*book, *counted}):
            yield cost, book.get(cost, ZERO), counted.get(cost)

    def export_sheet(self, path: str | Path, rows: list[dict[str, Any]], blind: bool = False,
                     by_cost: bool = False) -> int:
        """ورقة العدّ: الكود · الاسم · النوع · الوحدة · (سعر التكلفة) · (الدفتري) · الفعلي ← عدد السطور. ``blind`` (أو من
        غير صلاحية «إظهار الدفتري») = من غير الدفتري ولا الأسعار · ``by_cost`` = سطر لكل سعر تكلفة عليه رصيد (للي يشوف
        السعر)، والفعلي من ``counted_costs``. نفس الملف بيتملى ويتستورد تاني."""
        owner = SESSION.identity
        PermissionService.require(f"{PERM}.view", f"{PERM}.export", owner=owner)
        from openpyxl import Workbook  # noqa: PLC0415
        from openpyxl.styles import Alignment, Font, PatternFill  # noqa: PLC0415

        with_book = not blind and self.can_show_book()
        with_cost = by_cost and with_book and self.can_see_cost_price()
        hidden = {c for c, shown in (("الدفتري", with_book), ("سعر التكلفة", with_cost)) if not shown}
        heads = [c for c in SHEET_COLUMNS if c not in hidden]
        wb = Workbook()
        ws = wb.active
        ws.title = "ورقة العدّ"
        ws.sheet_view.rightToLeft = True
        ws.append(heads)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E79")
            cell.alignment = Alignment(horizontal="center")
        for r in rows:
            for cost, book, counted in self._sheet_lines(r, with_cost):
                numbers = [*([cost] if with_cost else []), *([book] if with_book else []), counted]
                ws.append([r["item_code"], r["item_name"], KINDS[r["stock_kind"]], r.get("unit_name") or "",
                           *(None if n is None else float(n) for n in numbers)])
        for col, head in zip("ABCDEFG", heads, strict=False):
            ws.column_dimensions[col].width = SHEET_WIDTHS.get(head, 14)
        written = ws.max_row - 1
        info = wb.create_sheet("طريقة الملء")
        info.sheet_view.rightToLeft = True
        info.append(["اكتب الكمية المعدودة في عمود «الفعلي» بالوحدة الأساسية · الفارغ = لم يُعدّ · "
                     "النوع: فاتورة / بيان (الفارغ = فاتورة) · يمكنك إضافة صفوف بأكواد أصناف غير موجودة في الورقة."])
        if with_cost:
            info.append(["لكل سعر تكلفة صف: اكتب الموجود فعلًا من هذا السعر، ويحسب البرنامج إجمالي الصنف والفرق · السعر "
                         "الفارغ يبقى برصيده الدفتري (أو صفرًا مع «غير المعدود = صفر») · لسعر جديد أضف صفًا بكود الصنف وسعره."])
        info.column_dimensions["A"].width = 110
        def authorize():
            PermissionService.require(f"{PERM}.view", f"{PERM}.export", owner=owner,
                                      scope=((f"{PERM}.show_book", True),) if with_book else ())
            if with_cost:
                PermissionService.require_any(f"{PERM}.view", self.SHOW_COST, f"{PERM}.create", f"{PERM}.edit")

        with guarded_output(path, authorize) as staged:
            wb.save(staged)
        return written

    def read_sheet(self, path: str | Path) -> list[dict[str, Any]]:
        """يقرا ورقة العدّ ← صفوف (رقم الصف + الكود + النوع + السعر + الفعلي زي ما هم) — أول صف فيه العناوين."""
        PermissionService.require(f"{PERM}.import")
        from openpyxl import load_workbook  # noqa: PLC0415

        try:
            wb = load_workbook(Path(path), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001 - ملف بايظ / مش إكسل
            raise BusinessError(f"الملف ليس ملف إكسل سليمًا ({type(exc).__name__}).") from None
        try:
            rows = wb.worksheets[0].iter_rows(values_only=True)
            head = next(rows, None)
            if not head:
                raise BusinessError("الملف فارغ.")
            cols: dict[str, int] = {}
            for i, title in enumerate(head):
                t = _key(title)
                for field, words in _HEADER_WORDS.items():
                    if field not in cols and t in {_key(w) for w in words}:
                        cols[field] = i
            missing = [name for field, name in (("code", "كود الصنف"), ("counted", "الفعلي")) if field not in cols]
            if missing:
                raise BusinessError("ينقص الملف عمود: " + " · ".join(f"«{m}»" for m in missing)
                                    + " — استخدم «ورقة العدّ».")
            out: list[dict[str, Any]] = []
            for n, values in enumerate(rows, start=2):
                def cell(field: str) -> Any:
                    i = cols.get(field)
                    return values[i] if i is not None and i < len(values) else None
                if all(v in (None, "") for v in values):
                    continue
                out.append({"row": n, "code": cell("code"), "kind": cell("kind"), "cost": cell("cost"),
                            "counted": cell("counted")})
                if len(out) > MAX_IMPORT:
                    raise BusinessError(f"في الملف أكثر من {MAX_IMPORT:,} صف.")
            return out
        finally:
            wb.close()

    @staticmethod
    def _sheet_number(value: Any) -> Any:
        """رقم إكسل العشري ← نصه من غير صيغة الأس (1e-05)."""
        return format(Decimal(str(value)), "f") if isinstance(value, float) else value

    def match_sheet(self, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
        """صفوف الملف ← (السطور السليمة بالصنف والفعلي، الأغلاط) · الصف اللي «الفعلي» فيه فاضي بيتساب (مااتعدّش) ·
        الصفوف اللي فيها سعر تكلفة: سطر واحد للصنف بـ ``counts`` = الفعلي لكل سعر (إجماليه من ``split_counts``)."""
        if any(r.get("cost") not in (None, "") and r.get("counted") not in (None, "") for r in rows) \
                and not self.can_see_cost_price():
            raise BusinessError("في الملف أسعار تكلفة، واستيرادها يحتاج إلى صلاحية «إظهار الدفتري» وسعر التكلفة.")
        items = self.repository.items_by_code()
        good: list[dict[str, Any]] = []
        errors: list[str] = []
        seen: dict[tuple[int, str], dict[Decimal | None, int]] = {}
        lines: dict[tuple[int, str], dict[str, Any]] = {}
        for r in rows:
            where = f"صف {r['row']}"
            if r.get("counted") in (None, ""):
                continue
            code = str(r.get("code") if r.get("code") is not None else "").strip().upper()
            item = items.get(code)
            if not code:
                errors.append(f"{where}: كود الصنف فارغ.")
                continue
            if item is None:
                errors.append(f"{where}: الكود «{code}» غير موجود (أو صنف خدمي).")
                continue
            kind = KIND_WORDS.get(_key(r.get("kind")))
            if kind is None:
                errors.append(f"{where}: النوع «{r.get('kind')}» يجب أن يكون «فاتورة» أو «بيان».")
                continue
            try:
                counted = parse_counted(self._sheet_number(r["counted"]), f"{where} — الفعلي")
                cost = parse_cost(self._sheet_number(r.get("cost")), f"{where} — سعر التكلفة")
            except BusinessError as exc:
                errors.append(str(exc))
                continue
            key = (int(item["id"]), kind)
            before = seen.setdefault(key, {})
            if cost in before:
                price = "" if cost is None else f" بسعر التكلفة {_plain(cost)}"
                errors.append(f"{where}: الصنف «{code}» ({KINDS[kind]}){price} مكرر في الملف (صف {before[cost]}).")
                continue
            if before and (cost is None or None in before):
                errors.append(f"{where}: الصنف «{code}» ({KINDS[kind]}) له صف بسعر تكلفة وصف بدون سعر "
                              f"(صف {next(iter(before.values()))}) — اكتب السعر في كل صفوفه.")
                continue
            before[cost] = r["row"]
            if key not in lines:
                lines[key] = {"item_id": int(item["id"]), "item_code": item["code"], "item_name": item["name"],
                              "stock_kind": kind, "counted_qty": counted if cost is None else None, "counts": {}}
                good.append(lines[key])
            if cost is not None:
                lines[key]["counts"][cost] = counted
        if len(good) > MAX_LINES:
            raise BusinessError(f"الحد الأقصى للجرد الواحد {MAX_LINES:,} سطر، وفي الملف {len(good):,} صنف.")
        return good, errors
