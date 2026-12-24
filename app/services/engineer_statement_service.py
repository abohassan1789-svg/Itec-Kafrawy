"""«كشف حساب مهندسي المبيعات» (12ب، المرحلة 11 — النموذج 1 باختيار المستخدم 2026-12-23، وكلامه بالعربية الفصحى).

* القيود المترحّلة بس. بيفتح على جميع المهندسين وآخر شهرين. الرصيد الموجب = له، والسالب = عليه.
* **المستحق** = النسب بعد الخصم (الخصم بالسالب جوه العمود)، و**المسدد** = أي مدين تاني — نفس كروت شاشة المهندسين.
* **رصيد أول المدة** = كل اللي قبل الفترة + قيد الرصيد الافتتاحي حتى لو تاريخه جوه الفترة.
* ``balance`` الرصيد الجاري لكل المعروضين، و``own_balance`` رصيد مهندس السطر لوحده.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.engineer_commission_repository import EngineerCommissionRepository
from app.repositories.engineer_payment_repository import PAYMENT_DOC
from app.repositories.engineer_statement_repository import EngineerStatementRepository
from app.repositories.project_profitability_repository import COMMISSION_DOC
from app.repositories.sales_engineer_repository import SalesEngineerRepository
from app.services.engineer_commission_report_service import SHORT_BASIS
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.posting_service import fmt

ZERO = Decimal("0.00")
EVERYONE = "جميع المهندسين"
KINDS = {"commission": "نسبة أمر توريد", "deduction": "خصم", "cash": "سداد نقدي", "bank": "سداد بنكي", "manual": "قيد يدوي"}
# (العنوان، النوع، المبلغ) — القيود اليدوية بتظهر لو موجودة بس.
SUMMARY = (("نسب أوامر التوريد", "commission", "due"), ("خصومات النسب", "deduction", "due"), ("سداد نقدي", "cash", "paid"),
           ("سداد بنكي", "bank", "paid"), ("قيود يدوية (المستحق)", "manual", "due"), ("قيود يدوية (المسدد)", "manual", "paid"))


def _day(value: dt.date) -> str:
    return f"{value:%d/%m/%Y}"


def _rate(row: dict[str, Any], ltr) -> str:
    return f"{ltr(format(row['percent'].normalize(), 'f') + '%')} {SHORT_BASIS[row['basis']]}"


def _period(row: dict[str, Any], ltr) -> str:
    return f"{ltr(_day(row['date_from']))} إلى {ltr(_day(row['date_to']))}"


def _description(row: dict[str, Any], ltr) -> tuple[str, str]:
    """بيان السطر: الأساسي والتوضيح اللي تحته."""
    if row["kind"] in ("cash", "bank"):
        return f"دفعة من «{row['source_name']}»", " • ".join(filter(None, (row["reference_no"], row["payment_note"])))
    if row["kind"] == "manual":
        return row["note"], ""
    if row["own"]:
        notes = [_rate(row, ltr), _period(row, ltr)]
        if row["sources"]:
            notes.append(f"فرق سابق {ltr(fmt(row['adjustment']))}")
    else:
        notes = [f"فرق سابق عن الحركة {ltr(row['sources'])}"]
    return f"{ltr(row['order_code'])} — {row['order_name']}", " • ".join(notes)


def balance_text(value: Decimal, ltr=str) -> str:
    return ltr(fmt(value)) if value >= 0 else f"{ltr(fmt(-value))} عليه"


def cell_text(key: str, row: dict[str, Any], ltr=str) -> str:
    """نص الخانة. ``ltr`` = حماية اتجاه الأرقام وسط العربي."""
    value = row.get(key)
    if key == "entry_date":
        return ltr(_day(value))
    if key == "kind":
        return KINDS[value]
    if key == "number":
        return ltr(value)
    if key == "description":
        return "\n".join(filter(None, _description(row, ltr)))
    if key in ("due", "paid"):
        return ltr(fmt(value)) if value else "—"
    if key == "balance":
        return balance_text(value, ltr)
    return "" if value is None else str(value)


# ---- كلام الكشف (الشاشة والورقة بيقروه من هنا) ----------------------------------------------------------
def moves_text(count: int) -> str:
    return {1: "حركة واحدة", 2: "حركتان"}.get(count) or f"{count:,} {'حركات' if 3 <= count % 100 <= 10 else 'حركة'}"


def engineers_text(count: int) -> str:
    return {1: "مهندس واحد", 2: "مهندسان"}.get(count) or f"{count:,} {'مهندسين' if 3 <= count % 100 <= 10 else 'مهندسًا'}"


def engineer_info(result: dict[str, Any], ltr=str) -> list[str]:
    engineer = result["engineer"]
    return [ltr(engineer["code"]), *([f"الهاتف: {ltr(engineer['phone'])}"] if engineer["phone"] else []),
            f"عدد أوامر التوريد ذات النسب: {result['orders']}", *([] if engineer["is_active"] else ["موقوف"])]


def opening_text(result: dict[str, Any], ltr=str) -> str:
    return "رصيد أول المدة" + ("" if result["opening_inside"] else f" (قبل {ltr(_day(result['date_from']))})")


def balance_column(result: dict[str, Any]) -> str:
    return "الرصيد" if result["engineer"] else "الرصيد الإجمالي"


def balance_title(result: dict[str, Any]) -> str:
    whom = "ه" if result["engineer"] else "هم"
    return f"المتبقي ل{whom}" if result["balance"] >= 0 else f"المستحق علي{whom}"


def card_notes(result: dict[str, Any], ltr=str) -> dict[str, str]:
    """التوضيح اللي مع كل كارت."""
    return {"opening": "شامل الرصيد الافتتاحي" if result["opening_inside"] else f"قبل {ltr(_day(result['date_from']))}",
            "due": f"بعد خصم {ltr(fmt(result['deducted']))}" if result["deducted"] else "",
            "paid": moves_text(result["payments"]) if result["payments"] else "لا يوجد سداد",
            "balance": f"حتى {ltr(_day(result['date_to']))}"}


def ledger_check(result: dict[str, Any], ltr=str) -> tuple[str, str, bool]:
    """(المعادلة، نتيجة المطابقة مع دفتر الأستاذ، مطابق؟)."""
    opening, due, paid, balance, ledger = (ltr(fmt(result[k])) for k in ("opening", "due", "paid", "balance", "ledger"))
    same = result["balance"] == result["ledger"]
    return f"{opening} + {due} − {paid} = {balance}", "مطابق للرصيد في دفتر الأستاذ" if same else f"≠ الرصيد في دفتر الأستاذ {ledger}", same


class EngineerStatementService:
    PERM = "rep.engineer_statement"

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.repository = EngineerStatementRepository(self.db)
        self.people = SalesEngineerRepository(self.db)

    @classmethod
    def require_access(cls, *, export: bool = False) -> None:
        codes = (cls.PERM + ".view", cls.PERM + ".export") if export else (cls.PERM + ".view",)
        PermissionService.require(*codes)

    def engineers(self, engineer_id: int | None = None) -> list[dict[str, Any]]:
        """اختيارات البحث بالهاتف والمتبقي له دلوقتي (الموقوف معاهم)."""
        self.require_access()
        return self.people.list_balances(engineer_id=engineer_id)

    def report(self, date_from: dt.date, date_to: dt.date, *, engineer_id: int | None = None) -> dict[str, Any]:
        self.require_access()
        if not date_from or not date_to or date_from > date_to:
            raise BusinessError("يجب أن يسبق تاريخ البداية تاريخ النهاية أو يساويه.")
        with self.db.atomic() as tx:                 # قراية واحدة: السطور والمطابقة على نفس اللحظة
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")      # الخطة على الفترة نفسها: المحفوظة لشهرين بتبطّأ السنة
            engineer = self.people.get_engineer(engineer_id, tx) if engineer_id is not None else None
            if engineer_id is not None and engineer is None:
                raise BusinessError("المهندس المختار غير موجود، وقد يكون حُذف.")
            openings = self.repository.openings(date_from, date_to, engineer_id, tx)
            rows = self.repository.moves(date_from, date_to, engineer_id, tx)
            ledger = self.repository.ledger(date_to, engineer_id, tx)
            orders = self.repository.orders_count(engineer_id, tx) if engineer else None
        own = {o["engineer_id"]: o["balance"] for o in openings}
        opening = balance = sum(own.values(), ZERO)
        for row in rows:
            row["kind"] = self._kind(row)
            change = row["due"] - row["paid"]
            balance += change
            own[row["engineer_id"]] = own.get(row["engineer_id"], ZERO) + change
            row["balance"], row["own_balance"] = balance, own[row["engineer_id"]]
        return {"rows": rows, "date_from": date_from, "date_to": date_to, "engineer_id": engineer_id, "engineer": engineer,
                "orders": orders, "opening": opening, "opening_inside": any(o["inside"] for o in openings),
                "due": sum((r["due"] for r in rows), ZERO), "paid": sum((r["paid"] for r in rows), ZERO),
                "deducted": -sum((r["due"] for r in rows if r["kind"] == "deduction"), ZERO), "balance": balance, "ledger": ledger,
                "payments": sum(bool(r["paid"]) for r in rows), "engineers": len(own), "summary": self._summary(rows)}

    @staticmethod
    def _kind(row: dict[str, Any]) -> str:
        if row["source_type"] == COMMISSION_DOC:
            return "deduction" if row["due"] < 0 else "commission"
        if row["source_type"] == PAYMENT_DOC:
            return "cash" if row["source_kind"] == "treasury" else "bank"
        return "manual"

    @staticmethod
    def _summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for title, kind, key in SUMMARY:
            values = [r[key] for r in rows if r["kind"] == kind and r[key]]
            if values or kind != "manual":
                out.append({"title": title, "count": len(values), "value": sum(values, ZERO), "paid": key == "paid"})
        return out

    def detail(self, row: dict[str, Any]) -> list[str]:
        """توضيح السطر بالكلام: النسبة اتحسبت إزاي وفروق مهندسه هو بس، أو الدفعة، وبعدهم رصيده."""
        self.require_access()
        out = []
        if row["kind"] in ("cash", "bank"):
            out.append(f"تم سداد {fmt(row['paid'])} من «{row['source_name']}».")
            out += filter(None, (row["reference_no"], row["payment_note"]))
        elif row["kind"] == "manual":
            out.append(row["note"])
        else:
            if row["own"]:
                base = row["revenue"] if row["basis"] == "revenue" else row["profit"]
                period = f"عن الفترة من {_period(row, str)}"
                out.append(f"خسر الأمر {fmt(-base)} {period}، فنسبته صفر." if row["basis"] == "profit" and base < 0 else
                           f"النسبة: {fmt(base)} × {_rate(row, str)} = {fmt(row['period_amount'])}، {period}.")
            out += self._differences(row)
        return [*out, f"رصيد «{row['engineer']}» بعد الحركة: {balance_text(row['own_balance'])}"]

    def _differences(self, row: dict[str, Any]) -> list[str]:
        if not row["sources"]:
            return []
        out = []
        for a in EngineerCommissionRepository(self.db).adjustments(row["source_id"]):
            if a["engineer_id"] == row["engineer_id"]:
                change = f"فخُصم {fmt(-a['amount'])}" if a["amount"] < 0 else f"فأُضيف {fmt(a['amount'])}"
                out.append(f"فرق الحركة {a['source_no']}: كانت نسبتها {fmt(a['previous_amount'])} وأصبحت {fmt(a['current_amount'])} "
                           f"بعد حركات سُجّلت بتاريخها، {change}.")
        if not row["own"]:
            out.append(f"سُجّل الفرق على «{row['engineer']}» لأن الفترة السابقة تخصّه، رغم انتقال الأمر إلى مهندس آخر.")
        return out
