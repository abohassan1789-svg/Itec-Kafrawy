"""تقرير «صرف نسب مهندسين المبيعات» (12ب، المرحلة 10 — النموذج 1 بتعديل المستخدم 2026-12-23).

* الحركات المترحّلة بس، والفترة بـ **تاريخ الصرف** (تاريخ القيد). بيفتح على كل المهندسين وآخر شهرين.
* سطر لكل مهندس في الحركة: فرق الفترة القديمة على صاحبها في سطر لوحده من غير إيراد ولا تكلفة (اتحسبوا في حركتها).
* **المسدد** لكل حركة = المدفوع والخصومات على حساب المهندس كله **لحد النهارده**، موزّعين على الأقدم الأول
  (``oldest_first`` — نفس تبويب «حساب المهندس» في شاشة السداد). حركة الخصم نفسها مالهاش مسدد.
* الإجمالي = بند «نسبة مهندس المبيعات» في تقرير الربحية لنفس الفترة، والقيود اليدوي على الحساب بتبان لوحدها (``manual``).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from itertools import groupby
from typing import Any

from app.database.db import Database, get_db
from app.repositories.engineer_commission_report_repository import EngineerCommissionReportRepository
from app.repositories.engineer_commission_repository import EngineerCommissionRepository
from app.repositories.project_profitability_repository import COMMISSION_DOC
from app.services.engineer_commission_service import explain, rate
from app.services.engineer_payment_service import oldest_first
from app.services.errors import BusinessError
from app.services.general_ledger_service import last_two_months
from app.services.permission_service import PermissionService
from app.services.posting_service import fmt

ZERO = Decimal("0.00")
MONEY = ("revenue", "cost", "profit", "value", "settled")
SHORT_BASIS = {"revenue": "من الإيراد", "profit": "من الربح"}


def value_note(row: dict[str, Any], ltr=str) -> str:
    """الكلام اللي تحت القيمة: فرق فترة قديمة أو أمر خسران."""
    if row["old"]:
        return f"فرق {ltr(row['sources'])}"
    if row["sources"]:
        return f"منها فرق {ltr(fmt(row['adjustment']))}"
    return "الأمر خسران" if not row["value"] and row["profit"] < 0 else ""


def cell_text(key: str, row: dict[str, Any], shown, ltr=str) -> str:
    """نص الخانة في الشاشة والطباعة، وتاريخ الصرف والعميل سطر تاني لو ظاهرين. ``ltr`` = حماية اتجاه الأرقام وسط العربي."""
    day = lambda value: ltr(f"{value:%d/%m/%Y}")  # noqa: E731
    value = row.get(key)
    if key == "number":
        return ltr(value) + (f"\n{day(row['commission_date'])}" if "commission_date" in shown else "")
    if key == "commission_date":
        return day(value)
    if key == "order":
        return f"{ltr(row['order_code'])} — {row['order_name']}" + (f"\n{row['customer']}" if "customer" in shown else "")
    if key == "period":
        return f"{day(row['date_from'])}\nلـ {day(row['date_to'])}"
    if key == "rate":
        return "—" if row["old"] else f"{ltr(format(row['percent'].normalize(), 'f') + '%')}\n{SHORT_BASIS[row['basis']]}"
    if key == "value":
        return "\n".join(filter(None, (ltr(fmt(value)), value_note(row, ltr))))
    if key == "settled" and row["value"] < 0:
        return "اتخصم"
    if key in MONEY:
        return "—" if value is None or (key == "settled" and not value) else ltr(fmt(value)) + (
            "\nبالكامل" if key == "settled" and row["full"] else "")
    return "" if value is None else str(value)


class EngineerCommissionReportService:
    PERM = "rep.engineer_commissions_report"

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.repository = EngineerCommissionReportRepository(self.db)

    @classmethod
    def require_access(cls, *, export: bool = False) -> None:
        PermissionService.require(cls.PERM + ".view")
        if export:
            PermissionService.require(cls.PERM + ".export")

    @staticmethod
    def default_period(today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        return last_two_months(today)

    def engineers(self, engineer_id: int | None = None) -> list[dict[str, Any]]:
        self.require_access()
        return self.repository.engineers(engineer_id)

    def orders(self, project_id: int | None = None) -> list[dict[str, Any]]:
        self.require_access()
        return self.repository.orders(project_id)

    def report(self, date_from: dt.date, date_to: dt.date, *, engineer_id: int | None = None,
               project_id: int | None = None) -> dict[str, Any]:
        self.require_access()
        if not date_from or not date_to or date_from > date_to:
            raise BusinessError("تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.")
        engineer = self._chosen(self.repository.engineers, engineer_id, "المهندس المختار")
        order = self._chosen(self.repository.orders, project_id, "أمر التوريد المختار")
        with self.db.atomic() as tx:                 # قراية واحدة: المسدد والمطابقة على نفس اللحظة
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            rows = self.repository.rows(date_from, date_to, engineer_id, project_id, tx)
            ids = sorted({r["engineer_id"] for r in rows})
            settled = self._settled(self.repository.accounts(ids, tx)) if ids else {}
            # تقرير الربحية بيفلتر بمهندس الأمر دلوقتي مش بصاحب النسبة ← مع فلتر المهندس مفيش مقارنة.
            item = self.repository.profit_item(date_from, date_to, project_id, tx) if engineer_id is None else {}
        for row in rows:
            row["settled"] = settled[row["engineer_id"], row["commission_id"]] if row["value"] > 0 else None
            row["full"] = row["settled"] == row["value"]
        total = lambda key: sum((r[key] for r in rows if r[key] is not None), ZERO)  # noqa: E731
        return {"rows": rows, "date_from": date_from, "date_to": date_to, "engineer_id": engineer_id, "project_id": project_id,
                "engineer": engineer and engineer["name"], "order": order and f"{order['code']} — {order['name']}",
                **{key: total(key) for key in ("revenue", "cost", "profit", "value", "settled")},
                "deducted": -sum((r["value"] for r in rows if r["value"] < 0), ZERO),
                "commissions": len({r["commission_id"] for r in rows}), "engineers": len(ids),
                "orders": len({r["project_id"] for r in rows}), "profit_item": item.get("total"), "manual": item.get("manual")}

    @staticmethod
    def _chosen(fetch, record_id: int | None, name: str) -> dict[str, Any] | None:
        if record_id is None:
            return None
        rows = fetch(record_id)
        if not rows:
            raise BusinessError(f"{name} مش موجود (ممكن يكون اتمسح).")
        return rows[0]

    @staticmethod
    def _settled(entries: list[dict[str, Any]]) -> dict[tuple[int, int], Decimal]:
        """(المهندس، الحركة) ← المسدد منها."""
        out = {}
        for engineer_id, group in groupby(entries, key=lambda e: e["engineer_id"]):
            account = list(group)
            oldest_first(account, sum((e["paid"] for e in account), ZERO))
            out |= {(engineer_id, e["source_id"]): e["settled"] for e in account if e["source_type"] == COMMISSION_DOC}
        return out

    def detail(self, row: dict[str, Any]) -> list[str]:
        """السطر اتحسب إزاي بالكلام: حساب الفترة، والفروق اللي على مهندسه هو بس، والمسدد."""
        self.require_access()
        out = []
        if not row["old"]:
            out.append(f"إيراد المبيعات {fmt(row['revenue'])} − التكلفة {fmt(row['cost'])} = ربح الفترة {fmt(row['profit'])}.")
            out.append(f"النسبة {rate(row)} = {fmt(row['period_amount'])}.")
        differences = [a for a in EngineerCommissionRepository(self.db).adjustments(row["commission_id"])
                       if a["engineer_id"] == row["engineer_id"]] if row["sources"] else []
        figures = row if not row["old"] else {"basis": None, "profit": ZERO, "period_amount": ZERO, "revenue": ZERO}
        out += explain({**figures, "adjustments": differences, "shares": []})
        if row["value"] > 0:
            out.append(f"اتسدد منها {fmt(row['settled'])}. الدفعة بتنزل على حساب المهندس كله، والتوزيع على الأقدم للعرض بس.")
        elif row["value"] < 0:
            out.append(f"{fmt(-row['value'])} اتخصمت من حساب المهندس.")
        return out
