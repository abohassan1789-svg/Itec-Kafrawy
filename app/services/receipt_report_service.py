"""تقرير «💰 تقرير سندات القبض» — المرحلة 12 «التقارير» (قرار المستخدم 2026-12-13: «زي تصميم
تقرير سندات الصرف» ← من غير نماذج — نفس النموذج 1 «سطر لكل سند»، والعميل بدل المورد و«قبض في» بدل «صرف من»).

* **بيفتح على «👥 كل العملاء» وآخر شهرين** (من أول الشهر اللي فات لحد آخر الشهر ده) من غير ما تختار حاجة.
* سطر لكل سند قبض (العميل · قبض في خزنة أو بنك · المبلغ بالجنيه · البيان) وفي الآخر: **إجمالي الخزائن · إجمالي
  البنوك · إجمالي المقبوض** — والكروت فوق (زي سندات الصرف).
* **السندات بس** (زي سندات الصرف): **مفيش شيكات عملاء ولا فواتير بيع نقدي** في التقرير.
* **المبالغ بالجنيه** (المبلغ بعملة السند وسعره للعلم) · الفواتير اللي اتسددت · الدفعة المقدمة (اللي مااتوزّعش) ·
  فرق العملة — أعمدة في «⚙ الأعمدة» مقفولة افتراضياً (زي سندات الصرف: «الفواتير من ضمن الأعمدة، مش افتراضي»).
* **فرق العملة في سند القبض: الموجب = مكسب** (استلمنا بالجنيه أكتر من سعر الفواتير ← «فروق عملة دائنة») والسالب =
  خسارة — عكس سند الصرف (هناك الموجب خسارة) · نفس المعادلة: المبلغ بالجنيه − الموزّع بسعر الفواتير − الدفعة المقدمة.
* **الفلاتر:** العميل · قبض في (خزائن / بنوك) · الخزنة أو الحساب البنكي · العملة · أمر التوريد · ☑ «فيها دفعة
  مقدمة» · ☑ المسودات · البحث (رقم السند / العميل / البيان / رقم الدفتر / رقم الفاتورة).
* **الشبكة:** قراية بس من غير قفل · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY) · السطور بصفحات.
* صلاحيات لوحدها: ``rep.receipt_vouchers_report.view`` · ``.export`` — في «📈 التقارير ← 🏦 الخزينة والسندات».
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.receipt_report_repository import ReceiptReportRepository
from app.services.errors import BusinessError
from app.services.general_ledger_service import last_two_months
from app.services.permission_service import PermissionService

PERM = "rep.receipt_vouchers_report"
PAGE_SIZE = 200                 # رسم الصفحة سريع — الإجماليات والطباعة والتصدير على كل السطور (2026-12-22)
SOURCE_KINDS = {"treasury": "خزنة", "bank": "بنك"}
MONEY = ("amount", "advance", "fx_diff")


def _money(x: Any) -> Decimal:
    return Decimal(x or 0)


class ReceiptReportService:
    PERM = PERM

    def __init__(self, db: Database | None = None, repository: ReceiptReportRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or ReceiptReportRepository(self.db)

    # ---- الاختيارات --------------------------------------------------------------
    def _view(self) -> None:
        PermissionService.require(f"{PERM}.view")

    def customers(self, customer_id: int | None = None) -> list[dict[str, Any]]:
        """خانة العميل: كلهم (وقت البحث بس) أو واحد."""
        self._view()
        return self.repository.customers(customer_id=customer_id)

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
               customer_id: int | None = None, source_kind: str | None = None, treasury_id: int | None = None,
               bank_account_id: int | None = None, currency_code: str | None = None,
               project_id: int | None = None, with_advance: bool = False, include_drafts: bool = False,
               search: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """التقرير (صفحة واحدة من السندات) في لقطة واحدة من القاعدة.

        بيرجّع: ``treasury`` / ``bank`` (لكل واحد: docs · amount · advance · fx_diff) · الإجمالي (``docs`` · ``amount``
        · ``advance`` · ``fx_diff``) · الصفحات و``rows`` = صفوف العرض بالترتيب، كل صف ``kind`` واحد من: line ·
        total_treasury · total_bank · grand. ``page_size=None`` = كله.
        """
        self._view()
        default_from, default_to = self.default_period()
        date_from, date_to = date_from or default_from, date_to or default_to
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        if source_kind and source_kind not in SOURCE_KINDS:
            raise BusinessError("قيمة «قبض في» مش معروفة.")
        search = (search or "").strip()
        pick = lambda v: int(v) if v else None  # noqa: E731
        params: dict[str, Any] = {
            "f": date_from, "t": date_to, "st": ["posted", "draft"] if include_drafts else ["posted"],
            "cus": pick(customer_id), "kind": source_kind or None, "tre": pick(treasury_id),
            "bnk": pick(bank_account_id), "cur": currency_code or None, "prj": pick(project_id),
            "adv": bool(with_advance), "q": search}
        with self.db.atomic() as tx:
            # لقطة واحدة: الإجماليات والسطور من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")       # التكرار مايتحوّلش لخطة عامة أبطأ
            customer = None
            if params["cus"]:
                customer = next(iter(self.repository.customers(tx, params["cus"])), None)
                if customer is None:
                    raise BusinessError("العميل ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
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
            "date_from": date_from, "date_to": date_to, "customer": customer, "is_all": customer is None,
            "include_drafts": include_drafts, "with_advance": bool(with_advance), "search": search, "page": page,
            "pages": pages,
            "filtered": bool(source_kind or treasury_id or bank_account_id or currency_code or project_id
                             or with_advance or search)}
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
            add("total_treasury", f"💵 إجمالي الخزائن ({tre['docs']:,} سند)", tre)
            add("total_bank", f"🏦 إجمالي البنوك ({bank['docs']:,} سند)", bank)
        add("grand", f"إجمالي المقبوض من العملاء — {result['docs']:,} سند", result)
        return rows


def _line(ln: dict[str, Any]) -> dict[str, Any]:
    kind = ln["source_kind"]
    foreign = ln["currency_code"] != "EGP"
    fx = Decimal(ln["fx_rate"]).normalize()
    return {
        "doc_date": ln["voucher_date"], "doc_no": ln["voucher_no"] or f"مسودة {ln['draft_no']}",
        "doc_id": int(ln["id"]), "is_draft": ln["status"] == "draft",
        "customer": ln["customer_name"], "customer_id": int(ln["customer_id"]),
        "source_kind": kind, "source": f"{'💵' if kind == 'treasury' else '🏦'} {ln['source_name']}",
        "source_name": ln["source_name"], "currency": ln["currency_code"],
        "amount_fc": Decimal(ln["amount"]) if foreign else None, "fx_rate": f"{fx:f}" if foreign else "",
        "amount": _money(ln["amount_bs"]), "invoices": ln["invoices"] or "",
        "advance": _money(ln["advance"]), "fx_diff": _money(ln["fx_diff"]),
        "description": ln["description"] or "", "paper_no": ln["paper_no"] or "",
        "project": ln.get("project_code") or "", "project_name": ln.get("project_name") or "",
        "fc": f"{Decimal(ln['amount']):,.2f} {ln['currency_code']} × {fx:f}" if foreign else ""}
