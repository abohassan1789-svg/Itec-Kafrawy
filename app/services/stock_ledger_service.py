"""«دفتر المخزون» — محرك حركة المخزون (المرحلة 6 · من غير شاشة · سكريبت 0043 + 0044 + 0080).

كل مستند بيحرّك مخزون (بضاعة أول المدة · فاتورة / مردود شراء · إذن صرف / مردود بيع · تحويل · تسوية جرد) بيبعت
سطور ``StockLine`` (الصنف · المخزن · فاتورة/بيان · الكمية بالوحدة الأساسية + داخل / − خارج · **وسعر التكلفة**)،
والمحرك جوه transaction المستند:

1. بيقفل صفوف الأصناف (``FOR NO KEY UPDATE`` بالترتيب) — جهازين بيبيعوا نفس الصنف بيتصفّوا ورا بعض.
2. بيمسح حركات المستند القديمة (لو بيتعدّل) ويسجّل الجديدة — **التاريخ القديم مسموح** (رد المستخدم).
3. **بيعيد حساب** الصنف من أقدم يوم اتأثر لحد آخر حركة:
   * **التكلفة المختارة زي الأكسس** (طلب المستخدم 2026-12-24 — كان متوسط مرجّح): كل حركة على «طبقة» = (الصنف +
     فاتورة/بيان + سعر التكلفة). الداخل بيزوّد طبقته، والخارج بيطلع من الطبقة اللي المستند اختارها **بسعرها هي**،
     والأسعار التانية مالهاش دخل. قيمة الخارج = الكمية × السعر مقرّبة لقرشين.
   * آخر خروج بيصفّر الطبقة بياخد **كل القيمة الباقية** فيها. الدخول اللي بيقفل طبقة بالسالب **لأ**: قيمته هي فلوس
     الفاتورة وقيدها، فممكن يفضل قرش تقريب على كمية صفر (بيع 3 × 33.333333 بالسالب = 100.00 وبعده 3 مشتريات × 33.33).
     القرش ده في الأستاذ كمان (المخزون = الأستاذ)، وبيتصفّر لوحده مع أول خروج يصفّر الطبقة بعد كده.
   * ترتيب نفس اليوم: **بترتيب الترحيل الفعلي** (رد المستخدم 2026-11-28) · داخل التحويل ورا خارجه على طول.
   * التحويل: الخارج بالتكلفة المختارة والداخل **بنفس السعر والقيمة** في المخزن أو النوع التاني.
   * **الرصيد السالب بالصلاحية بس** (صلاحية «من غير رصيد» في كل شاشة لوحدها، والمستند بيبعت ``allow_negative``)،
     وبيتفحص **على مستوى سعر التكلفة**: من غيرها أي يوم في أي مخزن رصيد السعر ده يبقى آخره بالسالب **أكتر من الأول**
     ← ``NegativeStockError``، حتى لو الصنف عليه رصيد بأسعار تانية. السالب بيتقفل بشراء **بنفس السعر** بس.
   * **المخزن الوهمي** كميات بس (من غير تكلفة ولا قيمة) · حقيقي ← وهمي = خروج بالتكلفة المختارة · وهمي ← حقيقي =
     دخول بتكلفة المستخدم بيختارها (على سطر الداخل).
   * التحويل **من فاتورة لبيان (أو العكس)** مايعدّيش رصيد السعر ده في الشركة حتى بالصلاحية.
4. بيرجّع لكل سطر **تكلفته وقيمته** (المستند بيعمل بيهم سطور «المخزون» و«تكلفة المبيعات» في محرك الترحيل).
   القيمة اللي اتقيّدت بتتحفظ (``booked_value``). حركة بتاريخ قديم مابتغيّرش تكلفة اللي بعدها، غير **قروش التقريب**
   لو اللي صفّر الطبقة مابقاش الأخير — والفرق بيتقيّد من شاشة «فروق التكلفة» (0056 — ``CostDifferenceService``) ·
   ولما حركات مستند تتمسح، قيود فروقه بتتلغي معاها.

``avg_cost`` بقى **للعرض بس** = قيمة النوع ÷ كميته. الصلاحيات بتاعة المستند نفسه (المحرك بيتنادى من Service المستند
بعد ما يتأكد منها) · سجل التعديلات بتاع المستند.
"""

from __future__ import annotations

import bisect
import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.stock_layer_repository import StockLayerRepository
from app.repositories.stock_ledger_repository import StockLedgerRepository
from app.security.session import SESSION
from app.services.errors import BusinessError

KINDS = {"invoice": "فاتورة", "statement": "بيان"}
CENT = Decimal("0.01")
QTY_STEP = Decimal("0.000001")
COST_STEP = Decimal("0.000001")
MAX_QTY = Decimal("999999999999")
MAX_COST = Decimal("999999999999")
MAX_LINES = 30000
ZERO = Decimal("0")
NO_COST = "اختر سعر التكلفة"
_SAVED = ("unit_cost", "value", "kind_qty_after", "kind_value_after", "avg_cost_after", "wh_qty_after", "day_seq")


@dataclass(frozen=True)
class StockLine:
    """سطر حركة من المستند: الكمية **بالوحدة الأساسية** (+ داخل · − خارج)."""

    item_id: int
    warehouse_id: int
    qty: Any
    stock_kind: str = "invoice"
    unit_cost: Any = None            # سعر التكلفة: إجباري لأي حركة حقيقية ما عدا الداخل في تحويل من مخزن حقيقي
    transfer_of: int | None = None   # الداخل في التحويل ← رقم سطر الخارج (من 0) في نفس المستند


class StockCostError(BusinessError):
    """رفض من دفتر المخزون في كلامه سعر تكلفة · ``hidden`` = نفس الكلام من غير السعر، للي مالوش يشوفه."""

    def __init__(self, text: str, cost_text: str) -> None:
        self.hidden = text.replace(cost_text, "")
        super().__init__(text)


class NegativeStockError(StockCostError):
    """الرصيد هيبقى بالسالب والمستخدم مالوش صلاحية «من غير رصيد» — ``shortages`` فيها كل صنف ومخزن وسعر تكلفة ويوم
    (``cost`` = ``None`` للمخزن الوهمي)."""

    def __init__(self, shortages: list[dict[str, Any]]) -> None:
        self.shortages = shortages
        first = shortages[0]
        at = "" if first["cost"] is None else f" بسعر التكلفة {fmt_qty(first['cost'])}"
        text = (f"الصنف {first['item_code']} «{first['item_name']}»: رصيد «{KINDS[first['stock_kind']]}»{at} في المخزن "
                f"«{first['warehouse_name']}» يصبح بالسالب آخر يوم {first['date']:%d/%m/%Y} "
                f"(ناقص {fmt_qty(first['short'])} {first['unit_name']})")
        if len(shortages) > 1:
            text += f" — ومعه {len(shortages) - 1} غيره"
        super().__init__(text + " — الصرف بدون رصيد يحتاج إلى صلاحية «من غير رصيد».", at)


def item_code(seq: int) -> str:
    return f"ITM-{int(seq):04d}"


def fmt_qty(qty: Decimal) -> str:
    text = f"{qty:,.6f}".rstrip("0").rstrip(".")
    return text or "0"


def price_count(n: int) -> str:
    """«سعر واحد» · «سعران» · «5 أسعار» · «30 سعرًا»."""
    return {1: "سعر واحد", 2: "سعران"}.get(n) or (f"{n} أسعار" if 3 <= n % 100 <= 10 else
                                                  f"{n} سعر" if n % 100 < 3 else f"{n} سعرًا")


def _decimal(value: Any, label: str) -> Decimal:
    if isinstance(value, Decimal):
        number = value
    else:
        try:
            number = Decimal(str(value).strip().replace(",", ""))
        except (InvalidOperation, ValueError):
            raise BusinessError(f"{label} «{value}» مش رقم.") from None
    if not number.is_finite():
        raise BusinessError(f"{label} «{value}» مش رقم.")
    return number


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


Key = tuple[int, str, Decimal | None]      # (المخزن · النوع · سعر التكلفة — None للوهمي)


def _key(row: dict[str, Any]) -> Key:
    return int(row["warehouse_id"]), row["stock_kind"], row["layer_cost"]


class _History:
    """رصيد كل (مخزن + نوع + سعر تكلفة) آخر أي يوم **قبل التعديل** — عشان السالب اللي كان موجود (بصلاحية)
    مايترفضش تاني."""

    def __init__(self, rows: list[dict]) -> None:
        self.days: dict[Key, list[dt.date]] = {}
        self.totals: dict[Key, list[Decimal]] = {}
        for r in rows:                                       # مترتبين بالتاريخ
            key = _key(r)
            total = (self.totals.get(key) or [ZERO])[-1] + r["qty"]
            self.days.setdefault(key, []).append(r["movement_date"])
            self.totals.setdefault(key, []).append(total)

    def balance(self, key: Key, day: dt.date) -> Decimal:
        days = self.days.get(key)
        if not days:
            return ZERO
        n = bisect.bisect_right(days, day)
        return self.totals[key][n - 1] if n else ZERO


@dataclass
class _Stock:
    """كمية وقيمة (طبقة أو نوع كامل) على مستوى الشركة أثناء إعادة الحساب."""

    qty: Decimal = ZERO
    value: Decimal = ZERO

    def add(self, qty: Decimal, value: Decimal) -> None:
        self.qty += qty
        self.value += value


class _State:
    """حالة الصنف في الشركة بين حركة والتانية: كل طبقة (نوع + سعر تكلفة) ومجموع كل نوع."""

    def __init__(self) -> None:
        self.layers: dict[tuple[str, Decimal], _Stock] = {}
        self.kinds: dict[str, _Stock] = {}

    def layer(self, kind: str, cost: Decimal) -> _Stock:
        return self.layers.setdefault((kind, cost), _Stock())

    def add(self, kind: str, cost: Decimal, qty: Decimal, value: Decimal) -> None:
        self.layer(kind, cost).add(qty, value)
        self.kinds.setdefault(kind, _Stock()).add(qty, value)

    def result(self, kind: str, cost: Decimal, value: Decimal) -> dict[str, Any]:
        """اللي بيتحفظ على الحركة: تكلفتها وقيمتها والرصيد بعدها (والمتوسط للعرض — من غير رصيد = تكلفة الحركة)."""
        total = self.kinds.setdefault(kind, _Stock())
        avg = cost
        if total.qty > 0:
            avg = max(ZERO, (total.value / total.qty).quantize(COST_STEP, rounding=ROUND_HALF_UP))
        return {"unit_cost": cost, "value": value, "kind_qty_after": total.qty, "kind_value_after": total.value,
                "avg_cost_after": avg}


_VIRTUAL = {"unit_cost": None, "value": ZERO, "kind_qty_after": None, "kind_value_after": None, "avg_cost_after": None}


class StockLedgerService:
    def __init__(self, db: Database | None = None, repository: StockLedgerRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or StockLedgerRepository(self.db)
        self.layer_repository = StockLayerRepository(self.db)

    # ---- التحقق من السطور -----------------------------------------------------------
    @staticmethod
    def _cost(line: StockLine, label: str) -> Decimal:
        if line.unit_cost in (None, ""):
            raise BusinessError(f"{label}: {NO_COST}.")
        cost = _decimal(line.unit_cost, "سعر التكلفة")
        if cost < 0:
            raise BusinessError(f"{label}: سعر التكلفة مينفعش يبقى بالسالب.")
        if cost > MAX_COST:
            raise BusinessError(f"{label}: سعر التكلفة أكبر من المسموح.")
        return cost.quantize(COST_STEP, rounding=ROUND_HALF_UP)

    def _clean(self, tx: Executor, lines: list[StockLine], items: dict[int, dict]) -> list[dict[str, Any]]:
        warehouses = self.repository.warehouses([int(l.warehouse_id) for l in lines], ex=tx)
        clean: list[dict[str, Any]] = []
        for n, line in enumerate(lines, start=1):
            where = f"سطر {n}"
            item = items.get(int(line.item_id))
            if item is None:
                raise BusinessError(f"{where}: الصنف مش موجود (ممكن يكون اتمسح).")
            label = f"{where} ({item_code(item['seq'])} {item['name']})"
            if item["is_service"]:
                raise BusinessError(f"{label}: الصنف خدمي — مالوش حركة مخزون.")
            wh = warehouses.get(int(line.warehouse_id))
            if wh is None:
                raise BusinessError(f"{label}: المخزن مش موجود (ممكن يكون اتمسح).")
            kind = str(line.stock_kind or "")
            if kind not in KINDS:
                raise BusinessError(f"{label}: نوع المخزون لازم «فاتورة» أو «بيان».")
            qty = _decimal(line.qty, "الكمية")
            if qty != qty.quantize(QTY_STEP):
                raise BusinessError(f"{label}: الكمية فيها كسور أكتر من 6 أرقام.")
            if qty == 0:
                raise BusinessError(f"{label}: الكمية صفر.")
            if abs(qty) > MAX_QTY:
                raise BusinessError(f"{label}: الكمية أكبر من المسموح.")
            row = {"line": n, "label": label, "item_id": int(line.item_id), "warehouse_id": int(line.warehouse_id),
                   "stock_kind": kind, "qty": qty, "pair": None, "pair_of": None,
                   "is_virtual": bool(wh["is_virtual"]), "given_cost": None, "mode": None}
            if line.transfer_of is not None:
                src = int(line.transfer_of)
                if not 0 <= src < len(lines) or src == n - 1:
                    raise BusinessError(f"{label}: سطر الخارج بتاع التحويل مش موجود.")
                if src >= n - 1:
                    raise BusinessError(f"{label}: سطر الخارج بتاع التحويل لازم ييجي قبل الداخل.")
                out = clean[src]
                if qty <= 0 or out["qty"] != -qty or out["item_id"] != row["item_id"] or out["pair_of"] is not None:
                    raise BusinessError(f"{label}: الداخل في التحويل لازم نفس الصنف والكمية بتاعة سطر الخارج.")
                if (out["warehouse_id"], out["stock_kind"]) == (row["warehouse_id"], kind):
                    raise BusinessError(f"{label}: التحويل لنفس المخزن ونفس النوع مالوش معنى.")
                row["pair"] = src
                out["pair_of"] = n - 1
                if out["is_virtual"] and not row["is_virtual"]:        # وهمي ← حقيقي: المستخدم بيختار تكلفة الرجوع
                    row["given_cost"] = self._cost(line, label)
                    row["mode"] = "given"
                elif line.unit_cost not in (None, ""):
                    raise BusinessError(f"{label}: الداخل في التحويل بياخد تكلفته من سطر الخارج — ماتكتبلوش تكلفة.")
                else:
                    row["mode"] = "none" if row["is_virtual"] else "transfer"
            elif row["is_virtual"]:
                if line.unit_cost not in (None, ""):
                    raise BusinessError(f"{label}: المخزن الوهمي كميات بس — ماتكتبلوش تكلفة.")
                row["mode"] = "none"
            else:
                row["given_cost"] = self._cost(line, label)
                row["mode"] = "given" if qty > 0 else "given_out"
            clean.append(row)
        return clean

    # ---- الكتابة (جوه transaction المستند) -------------------------------------------
    def post(self, tx: Executor, *, doc_type: str, source_id: int, source_no: str, movement_date: dt.date,
             lines: list[StockLine], allow_negative: bool = False) -> list[dict[str, Any]]:
        """يسجّل حركات المستند (أو يبدّل حركاته القديمة) ← لكل سطر: التكلفة والقيمة بعد إعادة الحساب.

        لازم يتنادى جوه ``db.atomic()`` بتاع المستند. ``allow_negative`` = المستخدم عنده صلاحية «من غير رصيد»
        في شاشة المستند. أي غلط ← ``BusinessError`` (والسالب من غير صلاحية ← ``NegativeStockError``) والمستند
        كله بيرجع.
        """
        doc = self._doc(tx, doc_type)
        if isinstance(movement_date, dt.datetime):
            movement_date = movement_date.date()
        if not isinstance(movement_date, dt.date):
            raise BusinessError("تاريخ المستند مطلوب عشان حركة المخزون.")
        source_no = " ".join(str(source_no or "").split())[:40]
        if not source_no:
            raise BusinessError("رقم المستند مطلوب عشان حركة المخزون.")
        lines = list(lines or [])
        if not lines:
            raise BusinessError("المستند مافيهوش أصناف تتحرك في المخزون.")
        if len(lines) > MAX_LINES:
            raise BusinessError("عدد السطور أكبر من المسموح في مستند واحد.")
        try:
            old = self.repository.source_movements(doc["code"], int(source_id), ex=tx)
            items = self.repository.lock_items([int(l.item_id) for l in lines] + [int(m["item_id"]) for m in old], tx)
            clean = self._clean(tx, lines, items)
            start = self._starts(old)
            for row in clean:
                start[row["item_id"]] = min(start.get(row["item_id"], movement_date), movement_date)
            history = {i: _History(self.repository.daily_qty(i, ex=tx)) for i in start}
            if old:
                self._release_cost_adjustments(tx, doc["code"], int(source_id))
                self.repository.delete_source(doc["code"], int(source_id), ex=tx)
            ids: list[int] = []
            for row in clean:
                pair_id = ids[row["pair"]] if row["pair"] is not None else None
                ids.append(self.repository.insert_movement({
                    "source_type": doc["code"], "source_id": int(source_id), "source_no": source_no,
                    "line_no": row["line"], "movement_date": movement_date, "item_id": row["item_id"],
                    "warehouse_id": row["warehouse_id"], "stock_kind": row["stock_kind"], "qty": row["qty"],
                    "cost_mode": row["mode"], "given_cost": row["given_cost"], "pair_id": pair_id,
                    "is_virtual": row["is_virtual"], "created_by": SESSION.user_id}, ex=tx))
            self._replay_all(tx, items, start, history, allow_negative)
            self.repository.book(ids, ex=tx)
            return self.repository.source_lines(doc["code"], int(source_id), ex=tx)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def rename_source(self, tx: Executor, *, doc_type: str, source_id: int, source_no: str) -> None:
        """الرقم الرسمي مكان المؤقت على حركات المستند (0086: القاعدة بتسمح بالتغيير ده بس)."""
        self.repository.rename_source(doc_type, int(source_id), source_no, ex=tx)

    def remove(self, tx: Executor, *, doc_type: str, source_id: int, allow_negative: bool = False) -> bool:
        """يمسح حركات المستند (إلغاء الترحيل / المسح) ويعيد الحساب ← ``False`` لو مالوش حركات.

        لو اللي اتصرف بعده هيخلّي الرصيد بالسالب ومفيش صلاحية «من غير رصيد» ← ``NegativeStockError`` ومابيتمسحش.
        """
        doc = self._doc(tx, doc_type)
        try:
            old = self.repository.source_movements(doc["code"], int(source_id), ex=tx)
            if not old:
                return False
            items = self.repository.lock_items([int(m["item_id"]) for m in old], tx)
            start = self._starts(old)
            history = {i: _History(self.repository.daily_qty(i, ex=tx)) for i in start}
            self._release_cost_adjustments(tx, doc["code"], int(source_id))
            self.repository.delete_source(doc["code"], int(source_id), ex=tx)
            self._replay_all(tx, items, start, history, allow_negative)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return True

    def _release_cost_adjustments(self, tx: Executor, source_type: str, source_id: int) -> None:
        """حركات المستند هتتمسح: قيود «فروق التكلفة» بتاعته بتتلغي وتتمسح معاه (0056)."""
        from app.services.cost_difference_service import CostDifferenceService   # مفيش import دايري

        CostDifferenceService(self.db).release_for_source(tx, source_type, source_id)

    def _doc(self, tx: Executor, doc_type: str) -> dict:
        doc = self.repository.doc_type(str(doc_type), ex=tx)
        if doc is None:
            raise BusinessError(f"نوع المستند «{doc_type}» مالوش حركة مخزون.")
        return doc

    @staticmethod
    def _starts(movements: list[dict]) -> dict[int, dt.date]:
        start: dict[int, dt.date] = {}
        for m in movements:
            item_id = int(m["item_id"])
            start[item_id] = min(start.get(item_id, m["movement_date"]), m["movement_date"])
        return start

    def _replay_all(self, tx: Executor, items: dict[int, dict], start: dict[int, dt.date],
                    history: dict[int, _History], allow_negative: bool) -> None:
        shortages: list[dict[str, Any]] = []
        for item_id in sorted(start):
            shortages += self._replay(tx, items[item_id], start[item_id], history[item_id])
        if shortages and not allow_negative:
            raise NegativeStockError(shortages)

    # ---- إعادة الحساب -----------------------------------------------------------------
    @staticmethod
    def _need_layers(item: dict[str, Any], rows: list[dict]) -> None:
        """حركات المتوسط القديمة (قبل النقل بالتكلفة المختارة) مالهاش طبقة ← نقف بدل ما نحسب غلط."""
        if any(r["layer_cost"] is None and not r["is_virtual"] for r in rows):
            raise BusinessError(f"الصنف {item_code(item['seq'])} «{item['name']}» عليه حركات قديمة من غير سعر تكلفة — "
                                "لازم البيانات تتنقل بالطريقة الجديدة الأول.")

    def _replay(self, tx: Executor, item: dict[str, Any], day: dt.date, history: _History) -> list[dict[str, Any]]:
        item_id = int(item["id"])
        opening = self.repository.layers_before(item_id, day, ex=tx)
        movements = self.repository.movements_from(item_id, day, ex=tx)
        self._need_layers(item, opening)
        self._need_layers(item, movements)
        state = _State()
        wh_qty: dict[tuple[int, str], Decimal] = {}
        for r in opening:
            key = (int(r["warehouse_id"]), r["stock_kind"])
            wh_qty[key] = wh_qty.get(key, ZERO) + r["qty"]
            if not r["is_virtual"]:
                state.add(r["stock_kind"], r["layer_cost"], r["qty"], r["value"])
        by_day: dict[dt.date, list[dict]] = {}
        for m in movements:
            by_day.setdefault(m["movement_date"], []).append(m)
        results: dict[int, dict[str, Any]] = {}
        for rows in by_day.values():
            # بترتيب الترحيل الفعلي (الـ id — الصفوف جاية مترتبة بيه) · داخل التحويل ورا خارجه على طول.
            ins = {int(m["pair_id"]): m for m in rows if m["pair_id"] is not None}
            ordered = []
            for m in rows:
                if m["pair_id"] is None:
                    ordered.append(m)
                    if int(m["id"]) in ins:
                        ordered.append(ins[int(m["id"])])
            for seq, m in enumerate(ordered, start=1):
                if int(m["id"]) not in results:
                    self._apply(item, m, ins.get(int(m["id"])), state, results)
                key = (int(m["warehouse_id"]), m["stock_kind"])
                wh_qty[key] = wh_qty.get(key, ZERO) + m["qty"]
                results[int(m["id"])]["wh_qty_after"] = wh_qty[key]
                results[int(m["id"])]["day_seq"] = seq
        changed = [(int(m["id"]), results[int(m["id"])]) for m in movements
                   if any(results[int(m["id"])][c] != m[c] for c in _SAVED)]
        self.repository.save_all_computed(changed, ex=tx)       # كل اللي اتغيّر في أمر واحد (بترتيب الحركات)
        self.repository.refresh_balances(item_id, ex=tx)
        return self._shortages(tx, item, day, history)

    def _shortages(self, tx: Executor, item: dict[str, Any], day: dt.date, before: _History) -> list[dict[str, Any]]:
        """كل (مخزن + نوع + سعر تكلفة) آخره بالسالب **أكتر من قبل التعديل** في أي يوم من ``day`` (أيام الحركات القديمة
        والجديدة)."""
        after = _History(self.repository.daily_qty(int(item["id"]), ex=tx))
        found: list[dict[str, Any]] = []
        for key in sorted(set(before.days) | set(after.days), key=lambda k: (k[0], k[1], k[2] or ZERO)):
            days = sorted({d for d in before.days.get(key, []) + after.days.get(key, []) if d >= day})
            for current in days:
                balance = after.balance(key, current)
                if balance < 0 and balance < before.balance(key, current):
                    found.append({"item_id": int(item["id"]), "item_code": item_code(item["seq"]),
                                  "item_name": item["name"], "unit_name": item["unit_name"], "warehouse_id": key[0],
                                  "stock_kind": key[1], "cost": key[2], "date": current, "short": -balance})
                    break
        if found:
            names = self.repository.warehouses([f["warehouse_id"] for f in found], ex=tx)
            for f in found:
                f["warehouse_name"] = names[f["warehouse_id"]]["name_ar"]
        return found

    def _apply(self, item: dict, m: dict[str, Any], pair: dict[str, Any] | None, state: _State,
               results: dict[int, dict]) -> None:
        """يحسب الحركة (ولو خارج تحويل، الداخل اللي قصاده معاه)."""
        mid, kind, cost, qty = int(m["id"]), m["stock_kind"], m["layer_cost"], m["qty"]
        if m["is_virtual"]:
            results[mid] = dict(_VIRTUAL)
            if pair is not None:                                      # وهمي ← حقيقي: الداخل بتكلفته المختارة
                self._apply(item, pair, None, state, results)
            return
        if qty > 0:
            value = _money(qty * cost)
            state.add(kind, cost, qty, value)
            results[mid] = state.result(kind, cost, value)
            return
        if pair is not None and not pair["is_virtual"] and pair["stock_kind"] == kind:
            # تحويل بين مخزنين حقيقيين بنفس النوع: الشركة مااتغيّرش — الداخل بنفس تكلفة وقيمة الخارج.
            value = _money(qty * cost)
            results[mid] = state.result(kind, cost, value)
            results[int(pair["id"])] = state.result(kind, cost, -value)
            return
        layer = state.layer(kind, cost)
        if pair is not None and not pair["is_virtual"] and layer.qty + qty < 0:
            at = f" بسعر التكلفة {fmt_qty(cost)}"
            raise StockCostError(
                f"الصنف {item_code(item['seq'])} «{item['name']}»: التحويل من «{KINDS[kind]}» إلى "
                f"«{KINDS[pair['stock_kind']]}» أكبر من رصيد «{KINDS[kind]}»{at} في الشركة يوم "
                f"{m['movement_date']:%d/%m/%Y} — غير مسموح حتى بصلاحية «من غير رصيد».", at)
        value = self._issue_value(layer, qty, cost)
        state.add(kind, cost, qty, value)
        results[mid] = state.result(kind, cost, value)
        if pair is None:
            return
        if pair["is_virtual"]:                                        # حقيقي ← وهمي: الداخل كمية بس
            results[int(pair["id"])] = dict(_VIRTUAL)
            return
        state.add(pair["stock_kind"], cost, -qty, -value)             # فاتورة ↔ بيان: نفس السعر والقيمة في النوع التاني
        results[int(pair["id"])] = state.result(pair["stock_kind"], cost, -value)

    @staticmethod
    def _issue_value(layer: _Stock, qty: Decimal, cost: Decimal) -> Decimal:
        """قيمة الخارج (بالسالب) = الكمية × سعر التكلفة · اللي بيصفّر الطبقة بياخد الباقي كله · وطول ما فيها رصيد
        التقريب مايخلّيش قيمتها بالسالب (وحدة بأقل من قرش)."""
        left = layer.qty + qty
        if left == 0:
            return -layer.value
        value = _money(qty * cost)
        if left > 0 and layer.value + value < 0:
            return -max(ZERO, layer.value)
        return value

    # ---- إعادة حساب كل الأصناف (بعد تغيير قاعدة الحساب — 0052) ------------------------------
    def run_recompute_requests(self) -> int:
        """ينفّذ طلبات إعادة الحساب المتسجلة (وقت فتح البرنامج) ← عدد الأصناف اللي اتعاد حسابها (صفر لو مفيش طلب).

        كل الأصناف اللي ليها حركات بتتقفل وتتحسب من أول حركة — في transaction واحدة · الطلب مقفول ``SKIP LOCKED``
        (جهاز تاني بيفتح في نفس اللحظة مابيستناش ولا بيكرّر) · السالب مابيوقفش إعادة الحساب (الحركات اترحّلت قبل كده
        بصلاحياتها) · ``booked_value`` مابيتغيّرش — الفرق في «فروق التكلفة»."""
        with self.db.atomic() as tx:
            requests = self.repository.pending_recompute(tx)
            if not requests:
                return 0
            start = self.repository.first_movement_dates(tx)
            if start:
                items = self.repository.lock_items(list(start), tx)
                history = {i: _History(self.repository.daily_qty(i, ex=tx)) for i in start}
                try:
                    self._replay_all(tx, items, start, history, allow_negative=True)
                except psycopg.errors.RaiseException as exc:
                    raise _db_message(exc) from exc
            self.repository.finish_recompute([int(r["id"]) for r in requests], len(start), tx)
            return len(start)

    # ---- قراية --------------------------------------------------------------------
    def available(self, item_id: int, warehouse_id: int | None = None, stock_kind: str | None = None, *,
                  on_date: dt.date | None = None, ex: Executor | None = None) -> Decimal:
        """الكمية المتاحة. من غير تاريخ = الرصيد دلوقتي (المخزن المحدد أو كل المخازن الحقيقية) ·
        بتاريخ (لمخزن + نوع) = أقل رصيد من اليوم ده لقدّام — اللي ينفع يخرج من غير ما يوم بعده يبقى بالسالب."""
        if on_date is None:
            return self.repository.balance_now(int(item_id), warehouse_id, stock_kind, ex=ex)
        if warehouse_id is None or stock_kind not in KINDS:
            raise BusinessError("المتاح بتاريخ محتاج المخزن ونوع المخزون (فاتورة / بيان).")
        found = self.repository.balances_in([int(item_id)], int(warehouse_id), stock_kind, on_date, ex=ex)
        return max(ZERO, found.get(int(item_id), ZERO))

    def layers(self, item_id: int, warehouse_id: int, stock_kind: str, on_date: dt.date | None = None,
               ex: Executor | None = None) -> list[dict[str, Any]]:
        """أسعار التكلفة اللي عليها رصيد في المخزن ``[{"cost", "qty"}]`` من الأرخص للأغلى. بتاريخ: ``qty`` = أقل رصيد
        للسعر من اليوم ده لقدّام."""
        if stock_kind not in KINDS:
            raise BusinessError("نوع المخزون لازم «فاتورة» أو «بيان».")
        return self.layer_repository.layers(int(item_id), int(warehouse_id), stock_kind, on_date, ex=ex)

    def layers_many(self, places: list[tuple[int, int, str]], on_date: dt.date) -> dict[tuple, list[dict[str, Any]]]:
        """``layers`` لكل (صنف، مخزن، نوع) باستعلام واحد — لسطور المستند كلها."""
        return self.layer_repository.layers_many(sorted(set(places)), on_date) if places else {}

    def balances_many(self, places: list[tuple[int, int, str]]) -> dict[tuple, dict[Decimal, Decimal]]:
        """رصيد كل سعر دلوقتي ``{(صنف، مخزن، نوع): {السعر: الرصيد}}`` — ومنه السالب."""
        return self.layer_repository.balances_many(sorted(set(places)))

    def company_layers(self, item_ids: list[int], stock_kind: str, on_date: dt.date) -> dict[tuple[int, Decimal], Decimal]:
        """رصيد كل (صنف، سعر) من النوع في الشركة آخر اليوم ده — حد التحويل من نوع لنوع."""
        return self.layer_repository.company_layers(sorted(set(item_ids)), stock_kind, on_date)

    def crossing_limits(self, item_ids: list[int], stock_kind: str, on_date: dt.date) -> dict[tuple[int, Decimal], Decimal]:
        """اللي ينفع يخرج من رصيد الشركة من النوع يوم ``on_date`` من غير ما يكسر تحويل نوع لنوع **مترحّل بعده** (المحرك
        بيعيد حسابه) — (الصنف، السعر) اللي عليه تحويل زي ده بس."""
        return self.layer_repository.crossing_limits(sorted(set(item_ids)), stock_kind, on_date)

    def all_costs_many(self, places: list[tuple[int, int, str]]) -> dict[tuple, list[dict[str, Any]]]:
        """``all_costs`` لكل (صنف، مخزن، نوع) باستعلامين."""
        known, now = self.layer_repository.known_costs([place[0] for place in places]), self.balances_many(places)
        return {place: [{"cost": cost, "qty": now[place].get(cost, ZERO)} for cost in known.get(place[0], [])]
                for place in places}

    def available_many(self, item_ids: list[int], warehouse_id: int, stock_kind: str,
                       on_date: dt.date | None = None) -> dict[int, Decimal]:
        """``available`` لأصناف في مخزن ونوع واحد باستعلام واحد."""
        found = self.repository.balances_in(sorted(set(item_ids)), int(warehouse_id), stock_kind, on_date)
        return {i: found.get(i, ZERO) if on_date is None else max(ZERO, found.get(i, ZERO)) for i in item_ids}

    def issue_costs_many(self, places: list[tuple[int, int, str]], on_date: dt.date,
                         allow_negative: bool = False) -> dict[tuple, list[dict[str, Any]]]:
        """``issue_costs`` لكل (صنف، مخزن، نوع)."""
        out = self.layers_many(places, on_date)
        if allow_negative:
            empty = [place for place, rows in out.items() if not rows]
            last = self.layer_repository.last_purchase_costs([place[0] for place in empty])
            for place in empty:
                out[place] = [{"cost": last[place[0]], "qty": ZERO}] if place[0] in last else []
        return out

    def issue_costs(self, item_id: int, warehouse_id: int, stock_kind: str, on_date: dt.date,
                    allow_negative: bool = False) -> list[dict[str, Any]]:
        """قايمة «سعر التكلفة» لبضاعة خارجة: ``layers`` بتاريخ المستند. مفيش رصيد خالص ← اللي معاه «من غير رصيد»
        (``allow_negative``) بيظهرله آخر سعر شراء للصنف برصيد صفر."""
        rows = self.layers(item_id, warehouse_id, stock_kind, on_date)
        if not rows and allow_negative:
            last = self.last_purchase_cost(item_id)
            rows = [] if last is None else [{"cost": last, "qty": ZERO}]
        return rows

    def all_costs(self, item_id: int, warehouse_id: int, stock_kind: str,
                  ex: Executor | None = None) -> list[dict[str, Any]]:
        """كل أسعار تكلفة الصنف في الشركة ورصيد كل سعر في المخزن والنوع دول (ومنها الصفر) — لاختيار سعر بضاعة داخلة."""
        if stock_kind not in KINDS:
            raise BusinessError("نوع المخزون لازم «فاتورة» أو «بيان».")
        return self.layer_repository.all_costs(int(item_id), int(warehouse_id), stock_kind, ex=ex)

    def last_purchase_cost(self, item_id: int, ex: Executor | None = None) -> Decimal | None:
        return self.layer_repository.last_purchase_costs([int(item_id)], ex=ex).get(int(item_id))

    def average_cost(self, item_id: int, stock_kind: str = "invoice", *, on_date: dt.date | None = None,
                     ex: Executor | None = None) -> Decimal:
        """متوسط التكلفة للعرض = قيمة النوع ÷ كميته (دلوقتي أو آخر يوم معيّن) — صفر لو مفيش حركة."""
        return self.repository.avg_cost(int(item_id), stock_kind, on_date, ex=ex) or ZERO

    def item_summary(self, item_id: int) -> dict[str, Any]:
        """رصيد الصنف لشاشة الأصناف: الإجمالي (المخازن الحقيقية) · القيمة · ``prices`` رصيد كل سعر تكلفة · لكل مخزن."""
        data = self.repository.item_summary(int(item_id))
        data["qty"] = sum((r["qty"] for r in data["warehouses"] if not r["is_virtual"]), ZERO)
        data["value"] = sum((r["value"] for r in data["prices"]), ZERO)
        return data

    def below_reorder_count(self) -> int:
        return self.repository.below_reorder_count()

    def total_value(self) -> Decimal:
        return self.repository.total_value()

    def warehouse_summary(self) -> dict[int, dict]:
        return self.repository.warehouse_summary()

    def cost_differences(self) -> list[dict]:
        """المستندات اللي قيمة حركاتها اتغيّرت بعد ما اتقيّدت (حركة بتاريخ قديم) — لبند «فروق التكلفة»."""
        return self.repository.cost_differences()

    def movements_of(self, doc_type: str, source_id: int) -> list[dict]:
        return self.repository.source_lines(str(doc_type), int(source_id))
