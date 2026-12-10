"""تقريرين «👤 كشف حساب عميل إجمالي» و«👤 كشف حساب عميل تفصيلي» — المرحلة 12 «التقارير» (قرارات المستخدم
2026-12-10 — ``mockups/phase12/02_customer_statement.html``).

الكود مشترك مع «💵 كشف حساب خزينة» و«🏦 كشف حساب بنك» (:mod:`app.services.cash_statement_service`) — هنا الفروق:
* **كل العملاء** (``customer_id=None`` — الافتراضي) أو عميل واحد (قرار المستخدم 2026-12-10: «العميل مش شرط»)
  · الفترة الافتراضية **آخر شهرين** (من أول الشهر اللي فات لحد آخر الشهر ده) · فلتر **العملة** = الحركات بالعملة دي
  بس · فلتر **أمر التوريد**. في «كل العملاء» التحويل من عميل لعميل (صافيه صفر) مابيظهرش.
* الأرقام **بالجنيه** زي دفتر الأستاذ (المبلغ بالعملة وسعره للعلم في البيان) · «عليه (مدين)» / «له (دائن)».
* **بيانات العميل** (المجموعة · مدة السداد · حد الائتمان ومستخدم كام %) و**الشيكات اللي لسه في الحافظة** للعلم.
* **التفصيلي** (``CustomerDetailStatementService``): نفس الكشف بأعمدة الأكسس — التاريخ · نوع العملية · البيان ·
  الكمية · السعر · القيمة · تحصيل نقدي · تحصيل بشيك / بنك · الرصيد التراكمي. فاتورة البيع سطر لكل صنف + «ض.ق.م» +
  «خصم» · المرتجع بأصنافه وقيمته في «تحصيل نقدي» · التحويل البنكي والشيكات في «تحصيل بشيك / بنك» (الشيك الراجع
  بالسالب) · الخصم المسموح به (قيد يدوي دائن) في «تحصيل نقدي».
* **شرط أساسي:** رصيد العميل في الإجمالي = في التفصيلي = دفتر الأستاذ بنفس الفلاتر — التفصيلي بيوزّع كل سطر قيد
  على أعمدته (القيمة − النقدي − البنك = المدين − الدائن) ولو أصناف المستند مش مكمّلة مبلغه بيتضاف سطر «فرق».
* الصلاحيات: ``rep.customer_statement.view`` / ``.export`` · ``rep.customer_statement_detail.view`` / ``.export``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database
from app.repositories.customer_statement_repository import CustomerStatementRepository
from app.services.cash_statement_service import PAGE_SIZE, ZERO, CashStatementService
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.statement_service import doc_label, fc_note

__all__ = ["DETAIL_PERM", "PAGE_SIZE", "PERM", "CustomerDetailStatementService", "CustomerStatementService"]

PERM = "rep.customer_statement"
DETAIL_PERM = "rep.customer_statement_detail"
CHEQUE_STATUS = {"portfolio": "في الحافظة", "under_collection": "تحت التحصيل"}


class CustomerStatementService(CashStatementService):
    PERM = PERM
    HOLDER = "customer"
    HOLDERS = "customers"
    NOT_FOUND = "العميل ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث»."
    NO_HOLDERS = "مفيش عملاء متسجّلين — ضيف عميل من «العملاء» الأول."

    def __init__(self, db: Database | None = None, repository: CustomerStatementRepository | None = None) -> None:
        super().__init__(db, repository)

    @staticmethod
    def make_repository(db: Database) -> CustomerStatementRepository:
        return CustomerStatementRepository(db)

    # ---- الاختيارات --------------------------------------------------------------
    def customers(self) -> list[dict[str, Any]]:
        return self.holders()

    def currencies(self, customer_id: int | None = None) -> list[str]:  # type: ignore[override]
        """عملات حركات العميل أو كل العملاء (الأساسية الأول) — فلتر العملة بيفلتر الحركات مش العملاء."""
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.currencies(int(customer_id) if customer_id else None)

    def projects(self, customer_id: int | None = None) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.projects(int(customer_id) if customer_id else None)

    def default_period(self, today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        """آخر شهرين: من أول الشهر اللي فات لحد آخر الشهر ده (قرار المستخدم 2026-12-10 — لحد آخر الشهر مش النهارده
        عشان المستند المتسجّل بتاريخ بعد النهارده في نفس الشهر يظهر)."""
        today = today or dt.date.today()
        first = today.replace(day=1)
        start = first.replace(year=first.year - 1, month=12) if first.month == 1 else first.replace(month=first.month - 1)
        nxt = first.replace(year=first.year + 1, month=1) if first.month == 12 else first.replace(month=first.month + 1)
        return start, nxt - dt.timedelta(days=1)

    # ---- الكشف -------------------------------------------------------------------
    def statement(self, customer_id: int | None, date_from: dt.date, date_to: dt.date, currency: str | None = None,
                  project_id: int | None = None, include_drafts: bool = False, source_type: str | None = None,
                  search: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """``customer_id=None`` = كل العملاء."""
        return self._statement(customer_id, date_from, date_to, currency, project_id, include_drafts, source_type,
                               search, page, page_size)

    def _resolve(self, holder_id: int | None, currency: str | None, group_id: int | None,
                 tx) -> tuple[list[dict], Any, bool]:
        scope = {"customer_id": None if holder_id is None else int(holder_id), "currency": currency or None,
                 "project_id": group_id}
        if holder_id is None:                                  # كل العملاء
            return [], scope, True
        row = self.repository.customer(int(holder_id), tx)
        if row is None:
            raise BusinessError(self.NOT_FOUND)
        return [row], scope, False

    def _extra(self, scope: Any, date_from: dt.date, date_to: dt.date, statuses: list[str], lines: list[dict],
               tx) -> dict[str, Any]:
        cheques = [dict(c, status_name=CHEQUE_STATUS.get(c["status"], c["status"]))
                   for c in self.repository.open_cheques(scope["customer_id"], scope["project_id"], tx)]
        # مفيش حركة في الفترة ← تاريخ آخر حركة (عشان الكشف مايبانش فاضي من غير سبب)
        last = None if lines else self.repository.last_move(scope, statuses, tx)
        return {"currency": scope["currency"], "project_id": scope["project_id"], "cheques": cheques,
                "cheques_total": sum((Decimal(c["amount"]) for c in cheques), ZERO), "last_move": last}

    def _statement(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        result = super()._statement(*args, **kwargs)
        customer = result["holders"][0] if result["holders"] else None
        result["customer"] = customer
        result["customer_id"] = int(customer["id"]) if customer else None
        limit = Decimal(customer["credit_limit"] or 0) if customer else ZERO
        result["credit_limit"] = limit
        result["credit_used"] = (result["end"] / limit * 100) if limit else None
        return result

    def _line(self, ln: dict[str, Any], prev: Decimal) -> dict[str, Any]:
        row = super()._line(ln, prev)
        row.update(project_code=ln.get("project_code") or "", project_name=ln.get("project_name") or "",
                   customer_code=ln.get("customer_code"), customer_name=ln.get("customer_name") or "")
        return row


class CustomerDetailStatementService(CustomerStatementService):
    """«كشف حساب عميل تفصيلي» — نفس الكشف بأعمدة الأكسس (الأصناف · نقدي · بشيك / بنك)."""

    PERM = DETAIL_PERM

    def _extra(self, scope: Any, date_from: dt.date, date_to: dt.date, statuses: list[str], lines: list[dict],
               tx) -> dict[str, Any]:
        out = super()._extra(scope, date_from, date_to, statuses, lines, tx)
        totals = self.repository.detail_totals(scope, date_from, date_to, statuses,
                                               scope["customer_id"] is None, tx)
        ids = {kind: sorted({int(ln["source_id"]) for ln in lines
                             if ln["source_type"] == kind and ln.get("source_id") is not None})
               for kind in ("sales_invoice", "sales_return")}
        items: dict[tuple[str, int], list[dict]] = {}
        for kind, rows in (("sales_invoice", self.repository.invoice_items(ids["sales_invoice"], scope["currency"],
                                                                           tx)),
                           ("sales_return", self.repository.return_items(ids["sales_return"], scope["currency"],
                                                                         tx))):
            for r in rows:
                items.setdefault((kind, int(r["doc_id"])), []).append(r)
        out.update(value=Decimal(totals["value"]), cash=Decimal(totals["cash"]), bank=Decimal(totals["bank"]),
                   value_count=int(totals["value_count"]), cash_count=int(totals["cash_count"]),
                   bank_count=int(totals["bank_count"]), items=items)
        return out

    # ---- صفوف العرض ---------------------------------------------------------------
    def _rows(self, result: dict, lines: list[dict], first_page: bool, last_page: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []

        def add(kind: str, **data: Any) -> None:
            rows.append({"id": len(rows) + 1, "kind": kind, **data})

        prev = result["prev"]
        if first_page:
            add("prev", label=f"⏮ رصيد سابق (قبل {result['date_from'].strftime('%d-%m-%Y')})", balance=prev)
        elif lines:
            first = lines[0]
            carry = prev + Decimal(first["run"]) - Decimal(first["debit"]) + Decimal(first["credit"])
            add("carry", label="⏮ رصيد منقول من الصفحة اللي قبلها", balance=carry)
        block: list[dict] = []
        for ln in lines:
            if block and block[-1]["entry_id"] != ln["entry_id"]:
                for sub in self._block(block, prev, result["items"]):
                    add("line", **sub)
                block = []
            block.append(ln)
        if block:
            for sub in self._block(block, prev, result["items"]):
                add("line", **sub)
        if last_page:
            label = f"إجمالي حركة الفترة ({result['lines']:,} حركة)"
            if result["filtered"]:
                label += " — كل الحركات من غير الفلتر"
            add("total", label=label, value=result["value"], cash=result["cash"], bank=result["bank"])
            add("end", label=f"⏭ رصيد آخر المدة ({result['date_to'].strftime('%d-%m-%Y')})", balance=result["end"])
        return rows

    def _block(self, block: list[dict], prev: Decimal, items: dict) -> list[dict[str, Any]]:
        """سطور مستند واحد (سطور القيد اللي على العميل): أصناف الفاتورة / المرتجع + «ض.ق.م» + «خصم» + «فرق» لو
        الأصناف مش مكمّلة المبلغ — وباقي المستندات سطر لكل سطر قيد. الرصيد تراكمي سطر بسطر وآخره = رصيد القيد."""
        first, last = block[0], block[-1]
        start = prev + Decimal(first["run"]) - Decimal(first["debit"]) + Decimal(first["credit"])
        end = prev + Decimal(last["run"])
        st = first["source_type"]
        draft = first["status"] == "draft"
        base = {"entry_date": first["entry_date"], "doc_no": doc_label(first),
                "customer_code": first.get("customer_code"), "customer_name": first.get("customer_name") or "",
                "doc_type_name": ("مسودة — " if draft else "") + (first.get("doc_type_name") or ""),
                "entry_id": int(first["entry_id"]), "source_type": st, "is_draft": draft,
                "project_code": first.get("project_code") or ""}
        subs: list[dict[str, Any]] = []

        def sub(description: str, value: Any = ZERO, cash: Any = ZERO, bank: Any = ZERO, qty: Any = None,
                price: Any = None, is_item: bool = False) -> None:
            subs.append(base | {"description": description, "qty": qty, "price": price, "value": Decimal(value),
                                "cash": Decimal(cash), "bank": Decimal(bank), "is_item": is_item})

        doc_items = items.get((st, int(first["source_id"]))) if first.get("source_id") is not None else None
        if st in ("sales_invoice", "sales_return") and doc_items:
            col = "value" if st == "sales_invoice" else "cash"
            target = sum((Decimal(ln["v_value"] if col == "value" else ln["v_cash"]) for ln in block), ZERO)
            for it in doc_items:
                sub(it["item_name"], qty=Decimal(it["qty"]), price=Decimal(it["price"]), is_item=True,
                    **{col: Decimal(it["value"])})
            vat = sum((Decimal(it["vat"]) for it in doc_items), ZERO)
            disc = sum((Decimal(it["discount"]) for it in doc_items), ZERO)
            if vat:
                sub("ض.ق.م", **{col: vat})
            if disc:
                sub("خصم", **{col: -disc})
            diff = target - sum((s[col] for s in subs), ZERO)
            if diff:
                sub("فرق (مش في الأصناف)", **{col: diff})
        else:
            for ln in block:
                note = fc_note(ln)
                text = ln["description"] or ""
                sub(f"{text}  ({note})" if note else text, ln["v_value"], ln["v_cash"], ln["v_bank"])
                subs[-1].update(customer_code=ln.get("customer_code"), customer_name=ln.get("customer_name") or "")
        balance = start
        for s in subs:
            balance += s["value"] - s["cash"] - s["bank"]
            s["balance"] = balance
        subs[-1]["balance"] = end                     # (بيطلع نفس الرقم — القيمة − النقدي − البنك = مدين − دائن)
        for i, s in enumerate(subs):
            s["first"] = i == 0
        return subs
