"""الكود المشترك لكشوف حساب الأطراف — «👤 كشف حساب عميل» و«🏭 كشف حساب مورد» (إجمالي + تفصيلي) — المرحلة 12.

مبني على «💵 كشف حساب خزينة» (:mod:`app.services.cash_statement_service`) — هنا الفروق:
* **كل الأطراف** (``holder_id=None`` — الافتراضي) أو طرف واحد (قرار المستخدم 2026-12-10: «العميل مش شرط»)
  · الفترة الافتراضية **آخر شهرين** (من أول الشهر اللي فات لحد آخر الشهر ده) · فلتر **العملة** = الحركات بالعملة دي
  بس · فلتر **أمر التوريد**. في «الكل» التحويل من طرف لطرف (صافيه صفر) مابيظهرش.
* الأرقام **بالجنيه** زي دفتر الأستاذ (المبلغ بالعملة وسعره للعلم في البيان) · الرصيد بإشارة طبيعة الحساب
  (``SIGN``): العميل المدين − الدائن («عليه») · المورد الدائن − المدين («الرصيد المستحق للمورد» موجب لما يبقى علينا).
* **بيانات الطرف** (المجموعة · مدة السداد · حد الائتمان ومستخدم كام % للعميل) و**الشيكات المفتوحة** للعلم.
* **التفصيلي** (:class:`DetailMixin`): نفس الكشف بأعمدة الأكسس — التاريخ · نوع العملية · البيان · الكمية · السعر ·
  القيمة · نقدي · بشيك / بنك · الرصيد التراكمي. الفاتورة سطر لكل صنف + «ض.ق.م» + «خصم» · المرتجع بأصنافه في
  «نقدي» · الشيكات والتحويل البنكي في «بشيك / بنك» · القيد اليدوي اللي بيقلّل الرصيد في «نقدي».
* **شرط أساسي:** رصيد الطرف في الإجمالي = في التفصيلي = دفتر الأستاذ بنفس الفلاتر — التفصيلي بيوزّع كل سطر قيد
  على أعمدته (القيمة − النقدي − البنك = الزيادة في الرصيد) ولو أصناف المستند مش مكمّلة مبلغه بيتضاف سطر «فرق».
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.services.cash_statement_service import ZERO, CashStatementService
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.statement_service import doc_label, fc_note

__all__ = ["DetailMixin", "PartyStatementService"]


class PartyStatementService(CashStatementService):
    """الأساس — الكلاس اللي بيورث بيحدد ``PERM`` · ``HOLDER`` / ``HOLDERS`` · ``SIGN`` · الرسايل وحالات الشيكات."""

    CHEQUE_STATUS: dict[str, str] = {}

    # ---- الاختيارات --------------------------------------------------------------
    def holders(self, holder_id: int | None = None) -> list[dict[str, Any]]:  # type: ignore[override]
        """الأطراف كلهم (وقت البحث بس) أو واحد بـ ``holder_id``."""
        if holder_id is None:
            return super().holders()
        PermissionService.require(f"{self.PERM}.view")
        row = self.repository.holder(int(holder_id))
        return [row] if row else []

    def currencies(self, holder_id: int | None = None) -> list[str]:  # type: ignore[override]
        """عملات حركات الطرف — أو كل العملات المتسجّلة في «الكل» (الأساسية الأول). الفلتر على الحركات مش الأطراف."""
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.currencies(int(holder_id) if holder_id else None)

    def projects(self, holder_id: int | None = None) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.projects(int(holder_id) if holder_id else None)

    def default_period(self, today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        """آخر شهرين: من أول الشهر اللي فات لحد آخر الشهر ده (قرار المستخدم 2026-12-10 — لحد آخر الشهر مش النهارده
        عشان المستند المتسجّل بتاريخ بعد النهارده في نفس الشهر يظهر)."""
        today = today or dt.date.today()
        first = today.replace(day=1)
        start = first.replace(year=first.year - 1, month=12) if first.month == 1 else first.replace(month=first.month - 1)
        nxt = first.replace(year=first.year + 1, month=1) if first.month == 12 else first.replace(month=first.month + 1)
        return start, nxt - dt.timedelta(days=1)

    # ---- الكشف -------------------------------------------------------------------
    def _resolve(self, holder_id: int | None, currency: str | None, group_id: int | None,
                 tx) -> tuple[list[dict], Any, bool]:
        scope = {"holder_id": None if holder_id is None else int(holder_id), "currency": currency or None,
                 "project_id": group_id}
        if holder_id is None:                                  # كل الأطراف
            return [], scope, True
        row = self.repository.holder(int(holder_id), tx)
        if row is None:
            raise BusinessError(self.NOT_FOUND)
        return [row], scope, False

    def _extra(self, scope: Any, date_from: dt.date, date_to: dt.date, statuses: list[str], lines: list[dict],
               tx) -> dict[str, Any]:
        cheques = [dict(c, status_name=self.CHEQUE_STATUS.get(c["status"], c["status"]))
                   for c in self.repository.open_cheques(scope["holder_id"], scope["project_id"], tx)]
        # مفيش حركة في الفترة ← تاريخ آخر حركة (عشان الكشف مايبانش فاضي من غير سبب)
        last = None if lines else self.repository.last_move(scope, statuses, tx)
        return {"currency": scope["currency"], "project_id": scope["project_id"], "cheques": cheques,
                "cheques_total": sum((Decimal(c["amount"]) for c in cheques), ZERO), "last_move": last}

    def _statement(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        result = super()._statement(*args, **kwargs)
        holder = result["holders"][0] if result["holders"] else None
        result["holder"] = result[self.HOLDER] = holder
        result["holder_id"] = result[f"{self.HOLDER}_id"] = int(holder["id"]) if holder else None
        limit = Decimal(holder["credit_limit"] or 0) if holder else ZERO
        result["credit_limit"] = limit
        result["credit_used"] = (result["end"] / limit * 100) if limit else None
        return result

    def _line(self, ln: dict[str, Any], prev: Decimal) -> dict[str, Any]:
        row = super()._line(ln, prev)
        code, name = f"{self.HOLDER}_code", f"{self.HOLDER}_name"
        row.update(project_code=ln.get("project_code") or "", project_name=ln.get("project_name") or "",
                   **{code: ln.get(code), name: ln.get(name) or ""})
        return row


class DetailMixin:
    """الكشف التفصيلي — بيتحط قبل كلاس الإجمالي: ``class X(DetailMixin, CustomerStatementService)``."""

    def _extra(self, scope: Any, date_from: dt.date, date_to: dt.date, statuses: list[str], lines: list[dict],
               tx) -> dict[str, Any]:
        out = super()._extra(scope, date_from, date_to, statuses, lines, tx)  # type: ignore[misc]
        repo = self.repository  # type: ignore[attr-defined]
        totals = repo.detail_totals(scope, date_from, date_to, statuses, scope["holder_id"] is None, tx)
        ids = {kind: sorted({int(ln["source_id"]) for ln in lines
                             if ln["source_type"] == kind and ln.get("source_id") is not None})
               for kind in (repo.VALUE_DOC, repo.RETURN_DOC)}
        items: dict[tuple[str, int], list[dict]] = {}
        for kind, rows in ((repo.VALUE_DOC, repo.invoice_items(ids[repo.VALUE_DOC], scope["currency"], tx)),
                           (repo.RETURN_DOC, repo.return_items(ids[repo.RETURN_DOC], scope["currency"], tx))):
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
            add("carry", label="⏮ رصيد منقول من الصفحة اللي قبلها",
                balance=self._before(lines[0], prev))  # type: ignore[attr-defined]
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
        """سطور مستند واحد (سطور القيد اللي على الطرف): أصناف الفاتورة / المرتجع + «ض.ق.م» + «خصم» + «فرق» لو
        الأصناف مش مكمّلة المبلغ — وباقي المستندات سطر لكل سطر قيد. الرصيد تراكمي سطر بسطر وآخره = رصيد القيد."""
        repo = self.repository  # type: ignore[attr-defined]
        holder = self.HOLDER  # type: ignore[attr-defined]
        code_key, name_key = f"{holder}_code", f"{holder}_name"
        first, last = block[0], block[-1]
        start = self._before(first, prev)  # type: ignore[attr-defined]
        end = self._after(last, prev)  # type: ignore[attr-defined]
        st = first["source_type"]
        draft = first["status"] == "draft"
        base = {"entry_date": first["entry_date"], "doc_no": doc_label(first),
                code_key: first.get(code_key), name_key: first.get(name_key) or "",
                "doc_type_name": ("مسودة — " if draft else "") + (first.get("doc_type_name") or ""),
                "entry_id": int(first["entry_id"]), "source_type": st, "is_draft": draft,
                "project_code": first.get("project_code") or ""}
        subs: list[dict[str, Any]] = []

        def sub(description: str, value: Any = ZERO, cash: Any = ZERO, bank: Any = ZERO, qty: Any = None,
                price: Any = None, is_item: bool = False) -> None:
            subs.append(base | {"description": description, "qty": qty, "price": price, "value": Decimal(value),
                                "cash": Decimal(cash), "bank": Decimal(bank), "is_item": is_item})

        doc_items = items.get((st, int(first["source_id"]))) if first.get("source_id") is not None else None
        if st in (repo.VALUE_DOC, repo.RETURN_DOC) and doc_items:
            col = "value" if st == repo.VALUE_DOC else "cash"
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
                subs[-1].update({code_key: ln.get(code_key), name_key: ln.get(name_key) or ""})
        balance = start
        for s in subs:
            balance += s["value"] - s["cash"] - s["bank"]
            s["balance"] = balance
        subs[-1]["balance"] = end                     # (بيطلع نفس الرقم — القيمة − النقدي − البنك = الزيادة)
        for i, s in enumerate(subs):
            s["first"] = i == 0
        return subs
