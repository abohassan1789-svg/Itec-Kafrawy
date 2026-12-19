"""تقرير «💳 تقرير المصروفات» — المرحلة 12 «التقارير» (قرار المستخدم 2026-12-13: «زي تصميم تقرير السندات» ← من غير
نماذج — نفس شكل «💸 تقرير سندات الصرف»: سطر لكل مصروف، و«نوع المصروف» بدل المورد).

* **بيفتح على «📂 كل الأنواع» وآخر شهرين** (من أول الشهر اللي فات لحد آخر الشهر ده) من غير ما تختار حاجة.
* سطر لكل مصروف (النوع · صرف من خزنة أو بنك · الإجمالي بالجنيه · البيان) وفي الآخر: **إجمالي الخزائن · إجمالي
  البنوك · إجمالي المصروفات** — والكروت فوق (المصروفات · من الخزائن · من البنوك · ض.ق.م · الإجمالي).
* **المبالغ بالجنيه**: «الإجمالي» = اللي خرج من الخزنة / البنك (المصروف + ض.ق.م) · «قبل الضريبة» و«ض.ق.م» والعملة
  والمبلغ بالعملة والسعر والمستلم ورقم الإيصال وأمر التوريد — أعمدة في «⚙ الأعمدة» مقفولة افتراضياً.
* **الفلاتر:** النوع (الرئيسي بيجيب اللي تحته) · صرف من (خزائن / بنوك) · الخزنة أو الحساب البنكي · العملة · أمر
  التوريد (اللي المصروف محمّل عليه — المبلغ كامل حتى لو موزّع) · ☑ «عليها ض.ق.م» · ☑ المسودات · البحث (رقم المصروف /
  النوع / البيان / المستلم / رقم الإيصال / أمر التوريد).
* **الشبكة:** قراية بس من غير قفل · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY) · السطور بصفحات.
* صلاحيات لوحدها: ``rep.expenses_report.view`` · ``.export`` — في «📈 التقارير ← 🏦 الخزينة والسندات».
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.expense_report_repository import ExpenseReportRepository
from app.services.errors import BusinessError
from app.services.general_ledger_service import last_two_months
from app.services.permission_service import PermissionService

PERM = "rep.expenses_report"
PAGE_SIZE = 1000
SOURCE_KINDS = {"treasury": "خزنة", "bank": "بنك"}
MONEY = ("net", "vat", "amount")


def _money(x: Any) -> Decimal:
    return Decimal(x or 0)


class ExpenseReportService:
    PERM = PERM

    def __init__(self, db: Database | None = None, repository: ExpenseReportRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or ExpenseReportRepository(self.db)

    # ---- الاختيارات --------------------------------------------------------------
    def _view(self) -> None:
        PermissionService.require(f"{PERM}.view")

    def expense_types(self) -> list[dict[str, Any]]:
        self._view()
        return self.repository.expense_types()

    def sources(self) -> list[dict[str, Any]]:
        """الخزائن ثم الحسابات البنكية: ``kind`` · ``id`` · ``code`` · ``name`` · ``currency_code``."""
        self._view()
        return ([{"kind": "treasury", **t} for t in self.repository.treasuries()]
                + [{"kind": "bank", **b} for b in self.repository.bank_accounts()])

    def currencies(self) -> list[str]:
        self._view()
        return [r["code"] for r in self.repository.currencies()]

    def projects(self) -> list[dict[str, Any]]:
        self._view()
        return self.repository.projects()

    def default_period(self, today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        return last_two_months(today)

    def year_start(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["start_date"] if year else d.replace(month=1, day=1)

    def year_end(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["end_date"] if year else d.replace(month=12, day=31)

    # ---- التقرير -----------------------------------------------------------------
    def report(self, date_from: dt.date | None = None, date_to: dt.date | None = None, *,
               expense_type_id: int | None = None, source_kind: str | None = None, treasury_id: int | None = None,
               bank_account_id: int | None = None, currency_code: str | None = None,
               project_id: int | None = None, with_vat: bool = False, include_drafts: bool = False,
               search: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """التقرير (صفحة واحدة من المصروفات) في لقطة واحدة من القاعدة.

        بيرجّع: ``treasury`` / ``bank`` (لكل واحد: docs · net · vat · amount) · الإجمالي (``docs`` · ``net`` · ``vat`` ·
        ``amount``) · ``expense_type`` (النوع المختار أو None = كل الأنواع) · الصفحات و``rows`` = صفوف العرض بالترتيب،
        كل صف ``kind`` واحد من: line · total_treasury · total_bank · grand. ``page_size=None`` = كله.
        """
        self._view()
        default_from, default_to = self.default_period()
        date_from, date_to = date_from or default_from, date_to or default_to
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        if source_kind and source_kind not in SOURCE_KINDS:
            raise BusinessError("قيمة «صرف من» مش معروفة.")
        search = (search or "").strip()
        pick = lambda v: int(v) if v else None  # noqa: E731
        params: dict[str, Any] = {
            "f": date_from, "t": date_to, "st": ["posted", "draft"] if include_drafts else ["posted"],
            "typ": pick(expense_type_id), "kind": source_kind or None, "tre": pick(treasury_id),
            "bnk": pick(bank_account_id), "cur": currency_code or None, "prj": pick(project_id),
            "vat": bool(with_vat), "q": search}
        with self.db.atomic() as tx:
            # لقطة واحدة: الإجماليات والسطور من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")       # التكرار مايتحوّلش لخطة عامة أبطأ
            etype = None
            if params["typ"]:
                etype = next((t for t in self.repository.expense_types(tx) if int(t["id"]) == params["typ"]), None)
                if etype is None:
                    raise BusinessError("نوع المصروف ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
            kinds = {r["source_kind"]: r for r in self.repository.summary(params, tx)}
            offset = (max(1, int(page)) - 1) * page_size if page_size else 0
            lines = self.repository.lines(params, page_size, offset, tx)
            if not lines and page_size and page > 1:            # الصفحة اتشالت (الفلتر قلّل السطور) ← أول صفحة
                page = 1
                lines = self.repository.lines(params, page_size, 0, tx)
        total_rows = sum(int(k["docs"]) for k in kinds.values())
        pages = max(1, -(-total_rows // page_size)) if page_size else 1
        page = max(1, min(int(page), pages))
        result: dict[str, Any] = {
            "date_from": date_from, "date_to": date_to, "expense_type": etype, "is_all": etype is None,
            "include_drafts": include_drafts, "with_vat": bool(with_vat), "search": search, "page": page,
            "pages": pages,
            "filtered": bool(source_kind or treasury_id or bank_account_id or currency_code or project_id
                             or with_vat or search)}
        for kind in SOURCE_KINDS:
            k = kinds.get(kind, {})
            result[kind] = {"docs": int(k.get("docs") or 0), **{m: _money(k.get(m)) for m in MONEY}}
        for m in MONEY:
            result[m] = result["treasury"][m] + result["bank"][m]
        result["docs"] = result["treasury"]["docs"] + result["bank"]["docs"]
        result["rows"] = self._rows(result, lines, last_page=page == pages)
        return result

    # ---- صفوف العرض ---------------------------------------------------------------
    @staticmethod
    def _rows(result: dict, lines: list[dict], last_page: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = [{"id": n, "kind": "line", **_line(ln)} for n, ln in enumerate(lines, start=1)]
        if not last_page or not result["docs"]:
            return rows

        def add(kind: str, label: str, data: dict) -> None:
            rows.append({"id": len(rows) + 1, "kind": kind, "label": label, **{m: data[m] for m in MONEY}})

        tre, bank = result["treasury"], result["bank"]
        if tre["docs"] and bank["docs"]:
            add("total_treasury", f"💵 إجمالي الخزائن ({tre['docs']:,} مصروف)", tre)
            add("total_bank", f"🏦 إجمالي البنوك ({bank['docs']:,} مصروف)", bank)
        add("grand", f"إجمالي المصروفات — {result['docs']:,} مصروف", result)
        return rows


def _line(ln: dict[str, Any]) -> dict[str, Any]:
    kind = ln["source_kind"]
    foreign = ln["currency_code"] != "EGP"
    fx = Decimal(ln["fx_rate"]).normalize()
    return {
        "doc_date": ln["expense_date"], "doc_no": ln["expense_no"] or f"مسودة {ln['draft_no']}",
        "doc_id": int(ln["id"]), "is_draft": ln["status"] == "draft",
        "expense_type": ln["type_name"], "expense_type_id": int(ln["expense_type_id"]),
        "source_kind": kind, "source": f"{'💵' if kind == 'treasury' else '🏦'} {ln['source_name']}",
        "source_name": ln["source_name"], "currency": ln["currency_code"],
        "amount_fc": Decimal(ln["total_amount"]) if foreign else None, "fx_rate": f"{fx:f}" if foreign else "",
        "net": _money(ln["net_bs"]), "vat": _money(ln["vat_bs"]), "amount": _money(ln["amount_bs"]),
        "payee": ln["payee"] or "", "receipt_no": ln["receipt_no"] or "",
        "description": ln["description"] or "", "project": ln["projects"] or "",
        "fc": f"{Decimal(ln['total_amount']):,.2f} {ln['currency_code']} × {fx:f}" if foreign else ""}
