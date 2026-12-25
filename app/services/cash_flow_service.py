"""قائمة التدفقات النقدية، النموذج الخامس. الفلاتر للعرض فقط والرصيد للشركة كلها."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.cash_flow_repository import CashFlowRepository
from app.services.balance_sheet_service import is_cash_account
from app.services.errors import BusinessError
from app.services.income_statement_service import end_of_month
from app.services.permission_service import PermissionService

PAGE_SIZE = 1000
ACTIVITIES = {"op": "تشغيل", "inv": "استثمار", "fin": "تمويل", "mixed": "نشاط مختلط",
              "none": "غير مصنّف", "fx": "أثر تقييم العملات", "opening": "تسوية افتتاحية"}
DIRECTIONS = {"in": "قبض", "out": "صرف", "adjustment": "تسويات غير نقدية"}
SOURCE_NAMES = {
    "customer_receipt": "تحصيلات العملاء", "sales_receipt": "تحصيل مبيعات نقدية",
    "sales_refund": "رد مبالغ للعملاء", "supplier_payment": "سداد الموردين",
    "purchase_payment": "مشتريات نقدية", "purchase_refund": "استرداد من الموردين",
    "expense": "مصروفات", "custody_disb": "صرف عهدة", "custody_settle": "تسوية عهدة",
    "fixed_asset": "شراء أصول ثابتة", "asset_disposal": "متحصلات بيع أصول",
    "engineer_payment": "سداد مهندسين المبيعات",
}


def cash_accounts(accounts: list[dict]) -> dict[int, dict]:
    by_id = {a["id"]: a for a in accounts}
    return {key: a for key, a in by_id.items() if is_cash_account(a, by_id)}


def item_name(line: dict) -> str:
    if line["activity"] in ("opening", "fx"):
        return ACTIVITIES[line["activity"]]
    source = line["source_type"]
    if source in SOURCE_NAMES:
        return SOURCE_NAMES[source]
    if line["accounts"] == 1:
        incoming = line["movement"] > 0
        if line["role_code"] == "customers":
            return "تحصيلات العملاء" if incoming else "رد مبالغ للعملاء"
        if line["role_code"] == "suppliers":
            return "استرداد من الموردين" if incoming else "سداد الموردين"
    return line["counterpart"] or line["description"] or ACTIVITIES[line["activity"]]


class CashFlowService:
    PERM = "rep.cash_flow"

    def __init__(self, db: Database | None = None, repository: CashFlowRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or CashFlowRepository(self.db)

    def accounts(self) -> list[dict]:
        PermissionService.require(f"{self.PERM}.view")
        return list(cash_accounts(self.repository.accounts()).values())

    def default_period(self, today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        today = today or dt.date.today()
        year = self.repository.year_for(today)
        return (year["start_date"] if year else today.replace(month=1, day=1)), end_of_month(today)

    def report(self, date_from: dt.date | None = None, date_to: dt.date | None = None, *,
               activity: str | None = None, account_id: int | None = None, direction: str | None = None,
               search: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        PermissionService.require(f"{self.PERM}.view")
        if not date_from or not date_to:
            start, end = self.default_period()
            date_from, date_to = date_from or start, date_to or end
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        if activity is not None and activity not in ACTIVITIES:
            raise BusinessError("نشاط التدفقات غير معروف.")
        if direction is not None and direction not in DIRECTIONS:
            raise BusinessError("نوع الحركة غير معروف.")
        if page_size is not None and page_size < 1:
            raise BusinessError("حجم الصفحة لازم يكون أكبر من صفر.")
        search = search.strip()
        page = max(1, int(page)) if page_size else 1
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            # خطة تنفيذ على قد الفلاتر المطلوبة كل مرة (بعد كذا استخدام القاعدة بتتحول لخطة عامة محفوظة أبطأ).
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            accounts = cash_accounts(self.repository.accounts(tx))
            if account_id is not None and account_id not in accounts:
                raise BusinessError("الحساب مش ضمن حسابات النقدية. دوس «تحديث».")
            params = {"f": date_from, "t": date_to, "cash": list(accounts), "account": account_id,
                      "activity": activity, "direction": direction, "q": search}
            balances = self.repository.balances(params, tx)
            days = self.repository.days(params, tx)
            totals = {k: sum((d[k] for d in days), Decimal(0)) for k in (
                "receipts", "payments", "adjustments", "shown_in", "shown_out", "shown_adjustment")}
            totals["matches"] = sum(d["matches"] for d in days)
            if page_size and (page - 1) * page_size >= totals["matches"]:   # الصفحة اتشالت (الفلتر قلّل الحركات)
                page = 1
            lines = self.repository.movements(params, days, balances["opening"], page_size,
                                              (page - 1) * (page_size or 0), tx)
        pages = max(1, -(-totals["matches"] // page_size)) if page_size else 1
        net = totals["receipts"] - totals["payments"]
        shown_net = totals["shown_in"] - totals["shown_out"]
        filtered = bool(search or account_id is not None or direction or activity)
        result = {**balances, **totals, "net": net, "shown_net": shown_net,
                  "difference": balances["closing"] - balances["opening"] - net - totals["adjustments"],
                  "page": page, "pages": pages, "date_from": date_from, "date_to": date_to, "filtered": filtered}
        rows = []
        if page == 1 and not filtered:
            rows.append({"kind": "opening", "label": "رصيد أول المدة", "balance": balances["opening"]})
        for line in lines:
            rows.append({"kind": "line", "item": item_name(line), "activity_name": ACTIVITIES[line["activity"]],
                         **line})
        if page == pages:
            rows.append({"kind": "grand", "label": f"إجمالي المعروض · {totals['matches']:,} حركة",
                         "receipt": totals["shown_in"], "payment": totals["shown_out"],
                         "adjustment": totals["shown_adjustment"], "balance": shown_net})
        for n, row in enumerate(rows, 1):
            row["id"] = n
        return {**result, "rows": rows}
