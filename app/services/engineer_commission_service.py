"""صرف نسب مهندسين المبيعات (المرحلة 12ب — البند 6 الحساب والمسودة، والبند 7 الترحيل · سكريبت 0077).

* الإيراد والتكلفة والربح من **نفس سطور وتصنيف تقرير الربحية** (``bucket`` و``summarize``)، من غير قيود النسبة نفسها.
* ``revenue`` = النسبة × صافي الإيراد (قبل الضريبة وبعد المرتجعات) · ``profit`` = النسبة × صافي ربح **الفترة**،
  والخسران بصفر.
* **فروق الفترات السابقة:** كل فترة مترحّلة على الأمر بتتحسب من جديد **بنسبتها وأساسها هي**، والفرق عن اللي اتصرف عنها
  فعلاً (نسبتها + فروقها المترحّلة) بينزل في الحركة دي على **مهندس الفترة القديمة** ← مايتحسبش مرتين، ولو الحركة اللي
  شايلاه اتلغى ترحيلها بيرجع لوحده.
* السالب (فرق أكبر من نسبة الفترة أو مرتجعات أكبر من المبيعات) بيتخصم من رصيد المهندس، و``explanation`` فيها السبب بالكلام.
* **الترحيل** (استحقاق — لسه مفيش فلوس خرجت): مدين «عمولات بيع» على الأمر ومركز تكلفته / دائن «مستحقات مهندسين المبيعات»
  على كل مهندس بنصيبه (السالب بيقلب الجنبين)، وبيان القيد فيه التوضيح. الحركة الصفر من غير قيد.
* الترحيل بيحسب من جديد جوه القفل: لو الأرقام مابقتش زي اللي المستخدم شافه ← ``FiguresChanged`` ومفيش حاجة بتترحّل.
* إلغاء الترحيل بيمسح القيد ويرجّعها مسودة برقمها (والفترة محجوزة)، ومابيعديش لو المهندس اتسدد له أكتر من اللي هيفضل له · المسودة اللي ليها رقم بتتلغي (الفترة بتفضى والرقم
  بيفضل)، واللي من غير رقم بتتمسح.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.engineer_commission_repository import EngineerCommissionRepository
from app.repositories.engineer_payment_repository import EngineerPaymentRepository
from app.repositories.project_profitability_repository import COMMISSION_DOC, ProjectProfitabilityRepository
from app.repositories.sales_engineer_repository import SalesEngineerRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService, fmt
from app.services.project_profitability_service import bucket, summarize
from app.services.project_service import COMMISSION_BASES

ENTITY, ENTITY_LABEL = "sales.engineer_commissions", "صرف نسبة مهندس مبيعات"
CENT, ZERO = Decimal("0.01"), Decimal("0.00")
PAGE_SIZE = 50
FIRST_DAY = date(1900, 1, 1)                     # «الأمر من أوله»
NOT_FOUND = "حركة صرف النسبة دي مش موجودة (ممكن تكون اتمسحت)."
CHANGED = "مهندس أمر التوريد «{}» اتغيّر من جهاز تاني — دوس «تحديث» واختار الأمر من جديد."


def commission_amount(basis: str, percent: Decimal, figures: dict[str, Decimal]) -> Decimal:
    base = figures["revenue"] if basis == "revenue" else max(figures["profit"], ZERO)
    return (base * percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def label(row: dict[str, Any]) -> str:
    return row["commission_no"] or f"مسودة {row['draft_no']}"


def _period(row: dict[str, Any]) -> str:
    return f"من ⁦{row['date_from']:%d/%m/%Y}⁩ لـ ⁦{row['date_to']:%d/%m/%Y}⁩"


def rate(row: dict[str, Any]) -> str:
    """«7.5% من صافي الربح»."""
    return f"{Decimal(row['percent']).normalize():f}% من {COMMISSION_BASES[row['basis']]}"


# (المفتاح، الاسم) للأرقام اللي بتتقارن بين اللي المستخدم شافه واللي طلع دلوقتي
_COMPARED = (("revenue", "الإيراد"), ("cost", "التكلفة"), ("profit", "ربح الفترة"), ("period_amount", "نسبة الفترة"),
             ("adjustment_amount", "فروق فترات سابقة"), ("total_amount", "القيمة"))


def _differences(row: dict[str, Any]) -> list[tuple]:
    return sorted((a["source_id"], a["previous_amount"], a["current_amount"]) for a in row["adjustments"])


def figure_changes(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """اللي اتغيّر بس: [{label, before, after}] — فاضي = نفس الأرقام."""
    out = []
    if before["engineer_id"] != after["engineer_id"]:
        out.append({"label": "المهندس", "before": before["engineer_name"], "after": after["engineer_name"]})
    if rate(before) != rate(after):
        out.append({"label": "النسبة", "before": rate(before), "after": rate(after)})
    moved = _differences(before) != _differences(after)
    for key, name in _COMPARED:
        if before[key] != after[key] or (key == "adjustment_amount" and moved):
            out.append({"label": name, "before": before[key], "after": after[key]})
    return out


class FiguresChanged(BusinessError):
    """أرقام الحركة مابقتش زي اللي المستخدم شافه ← مابتترحّلش غير بعد ما يشوف الجديد."""

    def __init__(self, before: dict[str, Any], after: dict[str, Any], changes: list[dict[str, Any]]) -> None:
        super().__init__("أرقام الحركة اتغيّرت بعد ما اتحسبت (" + "، ".join(c["label"] for c in changes)
                         + ") — مااترحّلتش. راجع الأرقام الجديدة الأول.")
        self.before, self.after, self.changes = before, after, changes


def _day(value: Any) -> date | None:
    return value.date() if isinstance(value, datetime) else value or None


def shares(engineer_id: int, engineer_name: str, period_amount: Decimal, adjustments: list[dict]) -> list[dict[str, Any]]:
    """نصيب كل مهندس من الحركة: مهندس الأمر الأول، وبعده أصحاب الفترات القديمة لو غيره."""
    out = {engineer_id: {"engineer_id": engineer_id, "name": engineer_name, "amount": period_amount}}
    for a in adjustments:
        share = out.setdefault(a["engineer_id"], {"engineer_id": a["engineer_id"], "name": a["engineer_name"], "amount": ZERO})
        share["amount"] += a["amount"]
    return list(out.values())


def explain(row: dict[str, Any]) -> list[str]:
    """توضيح الحركة بالكلام (رد المستخدم 2026-12-23: الخصم يبقى بتوضيح)."""
    notes = []
    if row["basis"] == "profit" and row["profit"] < 0:
        notes.append(f"الأمر خسران {fmt(-row['profit'])} في الفترة دي، فنسبتها صفر.")
    if row["period_amount"] < 0:
        notes.append(f"المرتجعات أكبر من المبيعات في الفترة دي بـ {fmt(-row['revenue'])}، فنسبتها بالسالب "
                     f"{fmt(-row['period_amount'])}.")
    for a in row["adjustments"]:
        kind = "خصم" if a["amount"] < 0 else "زيادة"
        notes.append(f"{kind} {fmt(abs(a['amount']))} على «{a['engineer_name']}»: فرق الحركة ⁦{a['source_no']}⁩ ({_period(a)})، "
                     f"نسبتها كانت {fmt(a['previous_amount'])} وبقت {fmt(a['current_amount'])} بعد حركات اتسجلت بتاريخها.")
    for s in row["shares"]:
        if s["amount"] < 0:
            notes.append(f"الصافي على «{s['name']}» بالسالب، فـ {fmt(-s['amount'])} هتتخصم من رصيده.")
    return notes


def _cut(text: str, size: int) -> str:
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def entry_text(row: dict[str, Any]) -> str:
    """بيان القيد: لمين وعلى إيه والتوضيح (بالمختصر لو طويل — التفصيل كامل في الحركة نفسها)."""
    head = f"نسبة «{row['engineer_name']}» على أمر التوريد «⁦{row['project_code']}⁩» {_period(row)}"
    notes = [row["notes"]] if row.get("notes") else []
    text = " — ".join([head, *row["explanation"], *notes])
    if len(text) > 500:
        text = " — ".join([head, *(_difference_text(a) for a in row["adjustments"]), *notes])
    return _cut(text, 500)


def _difference_text(a: dict[str, Any]) -> str:
    return f"{'خصم' if a['amount'] < 0 else 'زيادة'} {fmt(abs(a['amount']))} فرق الحركة ⁦{a['source_no']}⁩"


def share_text(row: dict[str, Any], engineer_id: int) -> str:
    """بيان سطر المهندس (بيبان في كشف حسابه): نسبة فترته وفروقه هو بس."""
    parts = [f"نسبة {rate(row)} على «⁦{row['project_code']}⁩» {_period(row)}: {fmt(row['period_amount'])}"] \
        if engineer_id == row["engineer_id"] else [f"أمر التوريد «⁦{row['project_code']}⁩»"]
    return _cut(" · ".join(parts + [_difference_text(a) for a in row["adjustments"] if a["engineer_id"] == engineer_id]), 300)


class EngineerCommissionService:
    PERM = "sales.engineer_commissions"

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.repository = EngineerCommissionRepository(self.db)
        self.audit = AuditService(self.db)
        self.posting = PostingService(self.db, audit=self.audit)
        self.guard = ConcurrencyGuard(self.db)

    # ---- الحساب ----------------------------------------------------------------------
    def calculate(self, project_id: int, date_from: date, date_to: date, *, engineer_id: int | None = None,
                  commission_id: int | None = None) -> dict[str, Any]:
        """أرقام الحركة من غير حفظ. ``engineer_id`` = المهندس المختار في الشاشة (لو الأمر اتنقل لغيره ← رسالة) ·
        ``commission_id`` = الحركة المفتوحة للتعديل (فترتها هي مابتتحسبش تداخل)."""
        PermissionService.require(f"{self.PERM}.view")
        return self._calculate(self.db, self.repository.project(int(project_id)), date_from, date_to, engineer_id, commission_id)

    def _calculate(self, ex: Executor, project: dict | None, date_from: date, date_to: date, engineer_id: int | None,
                   commission_id: int | None) -> dict[str, Any]:
        start, end = _day(date_from), _day(date_to)
        if start is None or end is None:
            raise BusinessError("اختار الفترة: من تاريخ ولحد تاريخ.")
        if start > end:
            raise BusinessError("تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.")
        self._check_project(project, engineer_id)
        other = self.repository.overlapping(project["id"], start, end, commission_id, ex=ex)
        if other:
            raise self._overlap(project, other)
        paid = [p for p in self.repository.paid_periods(project["id"], ex=ex) if p["id"] != commission_id]
        # استعلام واحد لكل الفترات: الجديدة، واللي اتصرفت، والأمر من أوله (للعلم).
        lines = self._lines(ex, project["id"], max([end, *(p["date_to"] for p in paid)]))

        def figures(first: date, last: date) -> dict[str, Decimal]:
            totals = summarize([line for line in lines if first <= line["entry_date"] <= last])
            return {k: totals[k] for k in ("revenue", "cost", "profit")}

        now = figures(start, end)
        adjustments = []
        for p in paid:
            then = figures(p["date_from"], p["date_to"])
            current = commission_amount(p["basis"], p["percent"], then)
            if current == p["paid"]:
                continue
            if not p["engineer_active"]:
                raise BusinessError(f"الحركة ⁦{p['commission_no']}⁩ ليها فرق على مهندسها، والمهندس «{p['engineer_name']}» موقوف — "
                                    "فعّله الأول من شاشة «مهندسين المبيعات».")
            adjustments.append({**{k: p[k] for k in ("engineer_id", "engineer_name", "date_from", "date_to", "basis", "percent")},
                                **then, "source_id": p["id"], "source_no": p["commission_no"], "previous_amount": p["paid"],
                                "current_amount": current, "amount": current - p["paid"]})
        amount = commission_amount(project["basis"], project["percent"], now)
        difference = sum((a["amount"] for a in adjustments), ZERO)
        result = {"project_id": project["id"], "project_code": project["code"], "project_name": project["name"],
                  "engineer_id": project["engineer_id"], "engineer_name": project["engineer_name"], "date_from": start,
                  "date_to": end, "basis": project["basis"], "percent": project["percent"], **now, "period_amount": amount,
                  "adjustments": adjustments, "adjustment_amount": difference, "total_amount": amount + difference,
                  "cost_center_id": project["cost_center_id"],
                  **{f"order_{k}": v for k, v in figures(FIRST_DAY, end).items()}}
        return self._explained(result)

    @staticmethod
    def _lines(ex: Executor, project_id: int, date_to: date) -> list[dict[str, Any]]:
        lines = ProjectProfitabilityRepository(ex).lines(FIRST_DAY, date_to, None, None, orders=[project_id], before_commission=True)
        for line in lines:
            line["bucket"] = bucket(line)
        return lines

    def order_figures(self, project_id: int, date_to: date) -> dict[str, Decimal]:
        """الأمر من أوله لحد يوم (للعلم بس جنب أرقام حركة محفوظة)."""
        PermissionService.require(f"{self.PERM}.view")
        totals = summarize(self._lines(self.db, int(project_id), date_to))
        return {f"order_{k}": totals[k] for k in ("revenue", "cost", "profit")}

    @staticmethod
    def _explained(row: dict[str, Any]) -> dict[str, Any]:
        row["shares"] = shares(row["engineer_id"], row["engineer_name"], row["period_amount"], row["adjustments"])
        row["explanation"] = explain(row)
        return row

    @staticmethod
    def _check_project(project: dict | None, engineer_id: int | None) -> None:
        if project is None:
            raise BusinessError("أمر التوريد مش موجود (ممكن يكون اتمسح).")
        code = project["code"]
        if project["status"] == "cancelled":
            raise BusinessError(f"أمر التوريد «{code}» ملغي — مايتصرفش عليه نسبة.")
        if project["engineer_id"] is None:
            raise BusinessError(f"أمر التوريد «{code}» مالوش مهندس مبيعات — اختاره من شاشة «أوامر التوريد» الأول.")
        if engineer_id is not None and int(engineer_id) != project["engineer_id"]:
            raise BusinessError(f"أمر التوريد «{code}» بقى على مهندس تاني («{project['engineer_name']}») — دوس «تحديث».")
        if not project["engineer_active"]:
            raise BusinessError(f"المهندس «{project['engineer_name']}» موقوف — فعّله الأول من شاشة «مهندسين المبيعات».")
        if not project["percent"]:
            raise BusinessError(f"أمر التوريد «{code}» لسه نسبة المهندس عليه ماتحددتش — اكتبها في شاشة «أوامر التوريد».")

    @staticmethod
    def _overlap(project: dict, other: dict) -> BusinessError:
        return BusinessError(f"أمر التوريد «{project['code']}» عليه الحركة «⁦{label(other)}⁩» {_period(other)}، وفيها أيام من الفترة "
                             "دي — اختار فترة مالهاش حركة.")

    # ---- الاختيارات والقايمة --------------------------------------------------------------
    def engineers(self) -> list[dict[str, Any]]:
        """كل المهندسين بعدد أوامرهم (الموقوف باين عشان يتعرف إنه محتاج تفعيل)."""
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.engineers()

    def orders(self, engineer_id: int) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.orders(int(engineer_id))

    def next_period(self, project_id: int, today: date | None = None) -> tuple[date, date]:
        """الفترة الجاهزة: من بعد آخر حركة (أو أول السنة المفتوحة) لآخر الشهر اللي فات."""
        PermissionService.require(f"{self.PERM}.view")
        today = today or date.today()
        last = self.repository.paid_to(int(project_id))
        start = last + timedelta(days=1) if last else \
            SalesEngineerRepository(self.db).first_open_day() or date(today.year, 1, 1)
        end = today.replace(day=1) - timedelta(days=1)
        if end < start:                                              # لسه مفيش شهر كامل بعدها
            end = (start.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        return start, end

    def balances(self, engineer_ids: list[int]) -> dict[int, Decimal]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.balances([int(i) for i in engineer_ids])

    def list_commissions(self, date_from: date | None, date_to: date | None, status: str = "all", keyword: str = "",
                         page: int = 1, page_size: int | None = PAGE_SIZE, project_id: int | None = None) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        offset = (max(1, int(page)) - 1) * page_size if page_size else 0
        rows = self.repository.list_commissions(date_from, date_to, status, " ".join(keyword.split()), page_size, offset, project_id)
        for row in rows:
            row["label"] = label(row)
        return rows

    def count_commissions(self, date_from: date | None, date_to: date | None, status: str = "all", keyword: str = "") -> dict[str, Any]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.count_commissions(date_from, date_to, status, " ".join(keyword.split()))

    # ---- القراية -----------------------------------------------------------------------
    def get_commission(self, commission_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        return self._load(int(commission_id), self.db)

    def _load(self, commission_id: int, ex: Executor) -> dict[str, Any] | None:
        row = self.repository.get_commission(commission_id, ex=ex)
        if row is None:
            return None
        row["label"] = label(row)
        row["adjustments"] = self.repository.adjustments(commission_id, ex=ex)
        return self._explained(row)

    # ---- حفظ المسودة --------------------------------------------------------------------
    def save_draft(self, commission_id: int | None, data: dict[str, Any], expected_version: int | None = None,
                   post: bool = False) -> int:
        """بيحسب من جديد جوه قفل الأمر ويحفظ (الأرقام من القاعدة مش من الشاشة). ``post`` = وترحيل في نفس الـ transaction،
        و``seen`` في البيانات = الأرقام اللي على الشاشة: لو مابقتش هي ← ``FiguresChanged`` ومفيش حاجة بتتحفظ."""
        PermissionService.require(f"{self.PERM}.create" if commission_id is None else f"{self.PERM}.edit")
        PermissionService.require(f"{self.PERM}.save")
        if post:
            PermissionService.require(f"{self.PERM}.post")
        clean = {k: data.get(k) for k in ("project_id", "engineer_id", "date_from", "date_to")}
        clean["seen"] = data.get("seen") if post else None
        clean["commission_date"] = _day(data.get("commission_date"))
        clean["notes"] = " ".join((data.get("notes") or "").split()) or None
        if not clean["project_id"]:
            raise BusinessError("اختار أمر التوريد.")
        if clean["commission_date"] is None:
            raise BusinessError("تاريخ الحركة مطلوب.")
        if clean["notes"] and len(clean["notes"]) > 500:
            raise BusinessError("«الملاحظات» أطول من المسموح (500 حرف).")
        try:
            with self.db.atomic() as tx:
                saved = self._save(tx, commission_id, clean, expected_version)
                if post:
                    self._post(tx, self._load(saved, tx), None)
                return saved
        except psycopg.errors.ExclusionViolation as exc:             # القاعدة نفسها (لو حد سجّل من برّه قفل الأمر)
            raise BusinessError("الفترة دي اتسجلت عليها حركة من جهاز تاني دلوقتي — دوس «تحديث».") from exc
        except psycopg.errors.RaiseException as exc:                 # رسايل الـ trigger (عربي أصلاً)
            raise BusinessError(exc.diag.message_primary or str(exc)) from exc

    def _save(self, tx: Executor, commission_id: int | None, clean: dict[str, Any], expected_version: int | None) -> int:
        seen = self.repository.project(int(clean["project_id"]), ex=tx)
        self._check_project(seen, clean.get("engineer_id"))
        project = self._lock_order(tx, seen["id"])
        if project["engineer_id"] != seen["engineer_id"]:
            raise BusinessError(CHANGED.format(seen["code"]))
        before = None
        if commission_id is not None:
            commission_id = int(commission_id)
            before = self._lock(tx, commission_id, expected_version, "draft")
        result = self._calculate(tx, project, clean["date_from"], clean["date_to"], None, commission_id)
        if clean.get("seen"):
            self._same_figures(clean["seen"], result)
        row = {**result, "commission_date": clean["commission_date"], "notes": clean["notes"]}
        if commission_id is None:
            commission_id = self.repository.insert_commission(row, SESSION.user_id, ex=tx)
        else:
            updated = self.repository.update_commission(commission_id, row, ex=tx, expected_version=expected_version)
            self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=commission_id)
        self.repository.replace_adjustments(commission_id, result["adjustments"], ex=tx)
        self._record(tx, commission_id, before, self._load(commission_id, tx))
        return commission_id

    def refresh_draft(self, commission_id: int, expected_version: int | None = None) -> int:
        """«حدّث المسودة بالأرقام الجديدة»: نفس الأمر والفترة والتاريخ، وبمهندس الأمر ونسبته دلوقتي."""
        PermissionService.require(f"{self.PERM}.edit")
        row = self.repository.get_commission(int(commission_id))
        if row is None:
            raise BusinessError(NOT_FOUND)
        return self.save_draft(int(commission_id), {k: row[k] for k in ("project_id", "date_from", "date_to", "commission_date", "notes")},
                               expected_version)

    # ---- الأقفال ------------------------------------------------------------------------
    def _lock_order(self, tx: Executor, project_id: int, alone: bool = False) -> dict[str, Any]:
        """المهندسين كلهم (صاحب الأمر وأصحاب الفترات القديمة) ← الأمر. لو اتغيّروا واحنا مستنيين القفل ← رسالة."""
        locked = self.repository.involved_engineers(project_id, tx)
        self.repository.lock_engineers(locked, tx, alone)
        project = self.repository.project(project_id, ex=tx, lock=True)
        if project is None:
            raise BusinessError("أمر التوريد مش موجود (ممكن يكون اتمسح).")
        if not set(self.repository.involved_engineers(project_id, tx)) <= set(locked):
            raise BusinessError(CHANGED.format(project["code"]))
        return project

    def _lock(self, tx: Executor, commission_id: int, expected_version: int | None, needed: str) -> dict[str, Any]:
        """الحركة نفسها (بعد ``_lock_order``): لسه على نفس الإصدار وحالتها ``needed``؟"""
        locked = self.repository.get_commission(commission_id, ex=tx, for_update=True)
        self.guard.check(tx, locked, expected_version, entity=ENTITY, entity_id=commission_id)
        if locked is None:
            raise BusinessError(NOT_FOUND)
        name, status = f"حركة صرف النسبة «⁦{label(locked)}⁩»", locked["status"]
        if status != needed:
            if status == "cancelled":
                raise BusinessError(f"{name} ملغية — ماينفعش يتعمل عليها حاجة.")
            raise BusinessError(f"{name} مرحّلة — الغي ترحيلها الأول." if needed == "draft" else f"{name} مش مرحّلة.")
        return self._load(commission_id, tx)

    def _open(self, tx: Executor, commission_id: int, expected_version: int | None, needed: str) -> tuple[dict, dict]:
        """(أمر التوريد، الحركة) مقفولين بالترتيب."""
        seen = self.repository.get_commission(commission_id, ex=tx)
        if seen is None:
            self.guard.check(tx, None, expected_version, entity=ENTITY, entity_id=commission_id)
            raise BusinessError(NOT_FOUND)
        project = self._lock_order(tx, seen["project_id"], alone=needed == "posted")
        row = self._lock(tx, commission_id, expected_version, needed)
        if row["project_id"] != seen["project_id"]:                  # اتنقلت لأمر تاني في نفس اللحظة
            raise BusinessError("الحركة اتعدّلت من جهاز تاني دلوقتي — دوس «تحديث».")
        return project, row

    # ---- الترحيل --------------------------------------------------------------------------
    @staticmethod
    def _same_figures(before: dict[str, Any], after: dict[str, Any]) -> None:
        changes = figure_changes(before, after)
        if changes:
            raise FiguresChanged(before, after, changes)

    @staticmethod
    def _posting_lines(row: dict[str, Any]) -> list[PostingLine]:
        lines = []
        for share in row["shares"]:
            text = share_text(row, share["engineer_id"])
            lines += [PostingLine("commission", share["amount"], description=text),
                      PostingLine("payable", share["amount"], description=text, party=("engineer", share["engineer_id"]))]
        return lines

    def preview(self, row: dict[str, Any]) -> list[dict[str, Any]]:
        """سطور القيد اللي هيتعمل من ناتج ``calculate`` — فاضي لو مفيش قيد (كله أصفار)."""
        PermissionService.require(f"{self.PERM}.view")
        if not any(s["amount"] for s in row["shares"]):
            return []
        built = self.posting.build(COMMISSION_DOC, self._posting_lines(row), project_id=row["project_id"],
                                   cost_center_id=row["cost_center_id"])
        accounts = self.posting.repository.accounts([x["account_id"] for x in built], ex=self.db)
        names = {s["engineer_id"]: s["name"] for s in row["shares"]}
        return [{"account_code": accounts[x["account_id"]]["code"], "account_name": accounts[x["account_id"]]["name_ar"],
                 "engineer_name": names.get(x["engineer_id"]), "project_code": row["project_code"], "debit": x["debit"],
                 "credit": x["credit"]} for x in built]

    def entry_lines(self, commission_id: int) -> list[dict[str, Any]]:
        """سطور القيد المترحّل بنفس شكل ``preview`` (فاضي = اترحّلت من غير قيد)."""
        PermissionService.require(f"{self.PERM}.view")
        entry = self.posting.entry_for(COMMISSION_DOC, int(commission_id))
        return [{**line, "engineer_name": line.get("party_name")} for line in (entry or {}).get("lines") or []]

    def _post(self, tx: Executor, row: dict[str, Any], expected_version: int | None) -> dict[str, Any]:
        """الحالة مرحّلة (القاعدة بتصرف الرقم وبتراجع الفروق) ← القيد — والأمر والمهندسين مقفولين."""
        cid = row["id"]
        updated = self.repository.set_status(cid, "posted", SESSION.user_id, ex=tx, expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=cid)
        after = self._load(cid, tx)
        if any(s["amount"] for s in after["shares"]):
            center = self.repository.project(after["project_id"], ex=tx)["cost_center_id"]
            self.posting.post_document(
                tx, doc_type=COMMISSION_DOC, source_id=cid, source_no=after["commission_no"], entry_date=after["commission_date"],
                description=entry_text(after), lines=self._posting_lines(after), project_id=after["project_id"], cost_center_id=center)
        self._record(tx, cid, row, after, "post")
        return after

    def _post_saved(self, tx: Executor, commission_id: int, expected_version: int | None) -> str:
        project, row = self._open(tx, commission_id, expected_version, "draft")
        self._same_figures(row, self._calculate(tx, project, row["date_from"], row["date_to"], None, commission_id))
        return self._post(tx, row, expected_version)["commission_no"]

    def _run(self, action: str, work: Any) -> Any:
        """الصلاحية ← transaction واحدة، ورسايل القاعدة العربي زي ما هي."""
        PermissionService.require(f"{self.PERM}.{action}")
        try:
            with self.db.atomic() as tx:
                return work(tx)
        except psycopg.errors.RaiseException as exc:
            raise BusinessError(exc.diag.message_primary or str(exc)) from exc

    def post(self, commission_id: int, expected_version: int | None = None) -> str:
        """ترحيل مسودة محفوظة ← رقمها EC. لو أرقامها اتغيّرت ← ``FiguresChanged`` ومفيش حاجة بتتغيّر."""
        return self._run("post", lambda tx: self._post_saved(tx, int(commission_id), expected_version))

    def unpost(self, commission_id: int, expected_version: int | None = None) -> None:
        def work(tx: Executor) -> None:
            _project, row = self._open(tx, int(commission_id), expected_version, "posted")
            self._check_paid(tx, row)
            self.posting.unpost_document(tx, doc_type=COMMISSION_DOC, source_id=row["id"])
            self._change(tx, row, "draft", "unpost", expected_version)
        self._run("unpost", work)

    def _check_paid(self, tx: Executor, row: dict[str, Any]) -> None:
        """اتسدد منها؟ ماتتلغيش لو الباقي للمهندس بعدها مابيغطيش اللي اتدفعله (الاتفاق في خطة المهندسين + مثال المرحلة 9)."""
        payments = EngineerPaymentRepository(self.db)
        balances = self.repository.balances([s["engineer_id"] for s in row["shares"]], ex=tx)
        for share in row["shares"]:
            after = balances[share["engineer_id"]] - share["amount"]
            if share["amount"] <= 0 or after >= 0:
                continue
            paid = payments.paid_by_payments(share["engineer_id"], tx)
            if paid["amount"]:
                raise BusinessError(f"المهندس «{share['name']}» اتسدد له {fmt(paid['amount'])}، ولو الحركة «⁦{label(row)}⁩» اتلغى "
                                    f"ترحيلها هيبقى عليه {fmt(-after)} — الغي ترحيل السداد «⁦{paid['last_no']}⁩» الأول من شاشة "
                                    "«سداد مهندسين المبيعات».")

    def cancel_commission(self, commission_id: int, expected_version: int | None = None) -> None:
        """مسودة خدت رقم ومش محتاجينها: الفترة بتفضى والرقم بيفضل."""
        def work(tx: Executor) -> None:
            _project, row = self._open(tx, int(commission_id), expected_version, "draft")
            self._change(tx, row, "cancelled", "update", expected_version)
        self._run("delete", work)

    def delete_commission(self, commission_id: int, expected_version: int | None = None) -> None:
        def work(tx: Executor) -> None:
            _project, row = self._open(tx, int(commission_id), expected_version, "draft")
            deleted = self.repository.delete_commission(row["id"], tx, expected_version)
            self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=row["id"])
            self._record(tx, row["id"], row, None, "delete")
        self._run("delete", work)

    def _change(self, tx: Executor, row: dict[str, Any], status: str, action: str, expected_version: int | None) -> None:
        updated = self.repository.set_status(row["id"], status, None, ex=tx, expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=row["id"])
        self._record(tx, row["id"], row, self._load(row["id"], tx), action)

    def _record(self, tx: Executor, commission_id: int, before: dict | None, after: dict | None, action: str | None = None) -> None:
        extra = ("adjustments", "shares", "explanation", "label")

        def head(row: dict | None) -> dict | None:
            return {k: v for k, v in row.items() if k not in extra} if row else None

        row = after or before
        self.audit.record(tx, action=action or ("create" if before is None else "update"), entity=ENTITY, entity_id=commission_id,
                          entity_label=ENTITY_LABEL,
                          record_label=f"{row['label']} — {row['project_code']} — {row['engineer_name']}",
                          before=head(before), after=head(after),
                          lines={"sales.engineer_commission_adjustments": {"before": (before or {}).get("adjustments") or [],
                                                                           "after": (after or {}).get("adjustments") or []}})
