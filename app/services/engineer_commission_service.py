"""حساب نسبة مهندس المبيعات وحفظ مسودتها (المرحلة 12ب — البند 6 · سكريبت 0077). الشاشة والترحيل في البند 7.

* الإيراد والتكلفة والربح من **نفس سطور وتصنيف تقرير الربحية** (``bucket`` و``summarize``)، من غير قيود النسبة نفسها.
* ``revenue`` = النسبة × صافي الإيراد (قبل الضريبة وبعد المرتجعات) · ``profit`` = النسبة × صافي ربح **الفترة**،
  والخسران بصفر.
* **فروق الفترات السابقة:** كل فترة مترحّلة على الأمر بتتحسب من جديد **بنسبتها وأساسها هي**، والفرق عن اللي اتصرف عنها
  فعلاً (نسبتها + فروقها المترحّلة) بينزل في الحركة دي على **مهندس الفترة القديمة** ← مايتحسبش مرتين، ولو الحركة اللي
  شايلاه اتلغى ترحيلها بيرجع لوحده.
* السالب (فرق أكبر من نسبة الفترة أو مرتجعات أكبر من المبيعات) بيتخصم من رصيد المهندس، و``notes`` فيها السبب بالكلام.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.engineer_commission_repository import EngineerCommissionRepository
from app.repositories.project_profitability_repository import ProjectProfitabilityRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.posting_service import fmt
from app.services.project_profitability_service import bucket, summarize

ENTITY, ENTITY_LABEL = "sales.engineer_commissions", "صرف نسبة مهندس مبيعات"
CENT, ZERO = Decimal("0.01"), Decimal("0.00")
CHANGED = "مهندس أمر التوريد «{}» اتغيّر من جهاز تاني — دوس «تحديث» واختار الأمر من جديد."


def commission_amount(basis: str, percent: Decimal, figures: dict[str, Decimal]) -> Decimal:
    base = figures["revenue"] if basis == "revenue" else max(figures["profit"], ZERO)
    return (base * percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def label(row: dict[str, Any]) -> str:
    return row["commission_no"] or f"مسودة {row['draft_no']}"


def _period(row: dict[str, Any]) -> str:
    return f"من ⁦{row['date_from']:%d/%m/%Y}⁩ لـ ⁦{row['date_to']:%d/%m/%Y}⁩"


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


class EngineerCommissionService:
    PERM = "sales.engineer_commissions"

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.repository = EngineerCommissionRepository(self.db)
        self.audit = AuditService(self.db)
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
        # استعلام واحد لكل الفترات (الجديدة واللي اتصرفت).
        lines = ProjectProfitabilityRepository(ex).lines(
            min([start, *(p["date_from"] for p in paid)]), max([end, *(p["date_to"] for p in paid)]), None, None,
            orders=[project["id"]], before_commission=True)
        for line in lines:
            line["bucket"] = bucket(line)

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
                  "adjustments": adjustments, "adjustment_amount": difference, "total_amount": amount + difference}
        return self._explained(result)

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
    def save_draft(self, commission_id: int | None, data: dict[str, Any], expected_version: int | None = None) -> int:
        """بيحسب من جديد جوه قفل الأمر ويحفظ (الأرقام من القاعدة مش من الشاشة)."""
        PermissionService.require(f"{self.PERM}.create" if commission_id is None else f"{self.PERM}.edit")
        PermissionService.require(f"{self.PERM}.save")
        clean = {k: data.get(k) for k in ("project_id", "engineer_id", "date_from", "date_to")}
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
                return self._save(tx, commission_id, clean, expected_version)
        except psycopg.errors.ExclusionViolation as exc:             # القاعدة نفسها (لو حد سجّل من برّه قفل الأمر)
            raise BusinessError("الفترة دي اتسجلت عليها حركة من جهاز تاني دلوقتي — دوس «تحديث».") from exc
        except psycopg.errors.RaiseException as exc:                 # رسايل الـ trigger (عربي أصلاً)
            raise BusinessError(exc.diag.message_primary or str(exc)) from exc

    def _save(self, tx: Executor, commission_id: int | None, clean: dict[str, Any], expected_version: int | None) -> int:
        seen = self.repository.project(int(clean["project_id"]), ex=tx)
        self._check_project(seen, clean.get("engineer_id"))
        self.repository.lock_engineer(seen["engineer_id"], tx)
        project = self.repository.project(seen["id"], ex=tx, lock=True)
        if project is None or project["engineer_id"] != seen["engineer_id"]:
            raise BusinessError(CHANGED.format(seen["code"]))
        before = None
        if commission_id is not None:
            commission_id = int(commission_id)
            locked = self.repository.get_commission(commission_id, ex=tx, for_update=True)
            self.guard.check(tx, locked, expected_version, entity=ENTITY, entity_id=commission_id)
            if locked is None:
                raise BusinessError("حركة صرف النسبة دي مش موجودة (ممكن تكون اتمسحت).")
            if locked["status"] != "draft":
                state = "مرحّلة (الغي ترحيلها الأول)" if locked["status"] == "posted" else "ملغية"
                raise BusinessError(f"حركة صرف النسبة «⁦{label(locked)}⁩» {state} — ماتتعدّلش.")
            before = self._load(commission_id, tx)
        result = self._calculate(tx, project, clean["date_from"], clean["date_to"], None, commission_id)
        row = {**result, "commission_date": clean["commission_date"], "notes": clean["notes"]}
        if commission_id is None:
            commission_id = self.repository.insert_commission(row, SESSION.user_id, ex=tx)
        else:
            updated = self.repository.update_commission(commission_id, row, ex=tx, expected_version=expected_version)
            self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=commission_id)
        self.repository.replace_adjustments(commission_id, result["adjustments"], ex=tx)
        self._record(tx, commission_id, before, self._load(commission_id, tx))
        return commission_id

    def _record(self, tx: Executor, commission_id: int, before: dict | None, after: dict[str, Any]) -> None:
        extra = ("adjustments", "shares", "explanation", "label")

        def head(row: dict | None) -> dict | None:
            return {k: v for k, v in row.items() if k not in extra} if row else None

        self.audit.record(tx, action="create" if before is None else "update", entity=ENTITY, entity_id=commission_id,
                          entity_label=ENTITY_LABEL,
                          record_label=f"{after['label']} — {after['project_code']} — {after['engineer_name']}",
                          before=head(before), after=head(after),
                          lines={"sales.engineer_commission_adjustments": {"before": (before or {}).get("adjustments") or [],
                                                                           "after": after["adjustments"]}})
