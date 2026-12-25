"""«المصروفات» — المرحلة 9، النموذج 1 «زي سند الصرف + تبويب التوزيع» (اختيار المستخدم 2026-12-01 + ردوده).

* **المستند = مصروف واحد**: نوع المصروف (الفرعي بس) + المبلغ (+ «عليه ض.ق.م») + خزنة أو حساب بنك + البيان
  (+ المستلم ورقم الإيصال اختياري) · **العملة = عملة الخزنة / البنك** بسعرها بتاريخ المصروف (ويتعدّل).
* **التحميل** (``alloc_mode``): ``none`` مصروف عام · ``single`` أمر توريد واحد · ``multi`` **توزيع على أكتر من أمر
  توريد** — ``split`` بيوزّع بالتساوي أو بنسبة قيمة الأمر (بالقرش، والفرق على آخر أمر) أو يدوي — والمجموع لازم
  = المصروف **بالظبط** وقت الترحيل. مركز التكلفة بيتاخد من أمر التوريد لوحده.
* **«حفظ مسودة»** · **«ترحيل»** (أو حفظ + ترحيل في نفس الـ transaction) ← القاعدة بتصرف رقم ``EXP-2026-00001``
  **أول مرة بس**، و**محرك الترحيل** بيعمل القيد: مدين حساب النوع (سطر لكل أمر توريد) [+ ض.ق.م مدخلات] /
  دائن الخزنة أو البنك.
* **الرصيد** (رد المستخدم: «لو ليه صلاحية إنه يصرف بدون رصيد يصرف»): وقت الترحيل صف الخزنة / البنك بيتقفل
  ``FOR UPDATE`` ← الرصيد بيتحسب من القيود المرحّلة ← المصروف أكبر من المتاح ← **ممنوع إلا بصلاحية «من غير رصيد»**
  (جهازين بيصرفوا من نفس الخزنة ← التاني بيستنى ويشوف الرصيد الجديد).
* أمر التوريد لازم **جاري** (المقفول والملغي مايتحمّلش عليهم — دفتر اليومية نفسه بيرفضهم زي باقي المستندات).
* تحذير بس: مصروف مرحّل بنفس النوع والمبلغ والتاريخ («ممكن يكون متكرر»).
* **«إلغاء الترحيل»** بالصلاحية في السنة المفتوحة: القيد بيتمسح والمصروف يرجع مسودة **برقمه** ويتعدّل.
* الحذف للمسودة اللي **ماخدتش رقم** بس · كل حاجة في ``sec.audit_log`` قبل/بعد + ``row_version``.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.expense_repository import STATUSES, ExpenseRepository
from app.repositories.voucher_repository import VoucherRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.journal_service import parse_money
from app.services.late_number import LateNumber
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService

PAGE_SIZE = 50
ZERO = Decimal("0")
CENT = Decimal("0.01")
RATE = Decimal("0.000001")
DOC_TYPE = "expense"
ENTITY, ENTITY_LABEL = "exp.expenses", "مصروف"
SOURCE_KINDS = ("treasury", "bank")
MODES = ("none", "single", "multi")
SPLITS = ("equal", "ratio", "manual")


def expense_label(row: dict[str, Any]) -> str:
    """«EXP-2026-00012» أو «مسودة 7»."""
    return row.get("expense_no") or f"مسودة {row.get('draft_no')}"


def fmt(amount: Decimal) -> str:
    return f"{amount:,.2f}"


def _money2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


def _text(value: Any, label: str, limit: int) -> str | None:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        raise BusinessError(f"«{label}» أطول من المسموح ({limit} حرف).")
    return text or None


def split_amount(amount: Decimal, count: int, weights: list[Decimal] | None = None) -> list[Decimal]:
    """توزيع المبلغ على ``count`` سطر **بالقرش**: بالتساوي (من غير ``weights``) أو بالنسبة — وفرق القروش على آخر
    سطر، فالمجموع = المبلغ بالظبط (1,000 على 3 = 333.33 + 333.33 + 333.34)."""
    if count <= 0:
        return []
    cents = int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))
    if weights is None:
        base = cents // count
        parts = [base] * (count - 1) + [cents - base * (count - 1)]
    else:
        total = sum(weights, ZERO)
        parts, used = [], 0
        for i, w in enumerate(weights):
            part = (cents - used) if i == count - 1 else int((Decimal(cents) * w / total)
                                                              .to_integral_value(rounding=ROUND_HALF_UP))
            used += part
            parts.append(part)
    return [Decimal(p) / 100 for p in parts]


class ExpenseService:
    PERM = "acc.expenses"

    def __init__(self, db: Database | None = None, repository: ExpenseRepository | None = None,
                 audit: AuditService | None = None, posting: PostingService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or ExpenseRepository(self.db)
        self.cash = VoucherRepository(self.db)             # الخزن · البنوك · العملات · أرصدة الحسابات
        self.audit = audit or AuditService(self.db)
        self.posting = posting or PostingService(self.db)
        self.guard = ConcurrencyGuard(self.db)
        self._base: str | None = None

    @classmethod
    def can_overdraw(cls) -> bool:
        """صلاحية «من غير رصيد»: يرحّل مصروف أكبر من رصيد الخزنة / البنك."""
        return SESSION.can(f"{cls.PERM}.negative")

    @property
    def base_currency(self) -> str:
        if self._base is None:
            self._base = self.cash.base_currency()
        return self._base

    # ---- قراية -------------------------------------------------------------
    def list_expenses(self, date_from: dt.date | None, date_to: dt.date | None, status: str = "all",
                      keyword: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        status = status if status in STATUSES else "all"
        offset = (max(1, int(page)) - 1) * page_size if page_size else 0
        return self.repository.list_expenses(date_from, date_to, status, keyword.strip(), limit=page_size,
                                             offset=offset)

    def count_expenses(self, date_from: dt.date | None, date_to: dt.date | None, status: str = "all",
                       keyword: str = "") -> dict[str, Any]:
        PermissionService.require(f"{self.PERM}.view")
        status = status if status in STATUSES else "all"
        row = self.repository.count_expenses(date_from, date_to, status, keyword.strip())
        return {"total": int(row["total"]), "drafts": int(row["drafts"]), "posted": int(row["posted"]),
                "posted_amount": Decimal(row["posted_amount"])}

    def _load(self, expense_id: int, ex: Executor | None = None, for_update: bool = False) -> dict[str, Any] | None:
        row = self.repository.get_expense(int(expense_id), ex=ex, for_update=for_update)
        if row is not None:
            row["allocations"] = self.repository.allocations(int(expense_id), ex=ex)
        return row

    def get_expense(self, expense_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        row = self._load(int(expense_id))
        if row is not None:
            row["label"] = expense_label(row)
            row["has_vat"] = row["tax_code_id"] is not None
        return row

    def choices(self) -> dict[str, Any]:
        """أنواع المصروفات · الخزائن · الحسابات البنكية · أوامر التوريد · كود ض.ق.م · آخر المستلمين
        (الموقوف بيرجع عشان المصروف القديم يتعرض)."""
        PermissionService.require(f"{self.PERM}.view")
        return {"types": self.repository.type_choices(),
                "treasuries": self.cash.treasury_choices(),
                "banks": self.cash.bank_account_choices(),
                "projects": self.repository.project_choices(),
                "vat": self.repository.vat_code(),
                "payees": self.repository.payees(),
                "currencies": {c["code"]: c["name_ar"] for c in self.cash.currencies()},   # خانة العملة جنب الخزنة
                "base_currency": self.base_currency}

    def rate_for(self, currency_code: str, day: dt.date) -> Decimal | None:
        """سعر العملة بتاريخ المصروف (الأساسية = 1 · مفيش سعر متسجل = ``None``)."""
        PermissionService.require(f"{self.PERM}.view")
        code = str(currency_code or "").strip().upper()
        if not code or code == self.base_currency:
            return Decimal("1")
        return self.cash.rate_on(code, day)

    # ---- التوزيع ------------------------------------------------------------
    def split(self, amount: Any, project_ids: list[Any], method: str = "equal",
              day: dt.date | None = None) -> list[Decimal]:
        """نصيب كل أمر توريد من المصروف: ``equal`` بالتساوي · ``ratio`` بنسبة قيمة الأمر (بالجنيه بسعر اليوم)."""
        value = parse_money(amount, "المبلغ")
        ids = [int(i) for i in project_ids if i]
        if not ids or value <= 0:
            return [ZERO for _ in ids]
        if method != "ratio":
            return split_amount(value, len(ids))
        projects = self.repository.projects_by_id(ids)
        weights: list[Decimal] = []
        for pid in ids:
            p = projects.get(pid)
            if p is None:
                raise BusinessError("أمر توريد في التوزيع مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
            worth = Decimal(p["amount"] or 0)
            if worth <= 0:
                raise BusinessError(f"أمر التوريد «{p['code']}» قيمته صفر — التوزيع بالنسبة محتاج قيمة لكل أمر "
                                    "(وزّع بالتساوي أو يدوي).")
            if p["currency_code"] != self.base_currency:
                rate = self.cash.rate_on(p["currency_code"], day or dt.date.today())
                if rate is None or rate <= 0:
                    raise BusinessError(f"أمر التوريد «{p['code']}» بعملة {p['currency_code']} ومالهاش سعر صرف "
                                        "متسجل — وزّع بالتساوي أو يدوي.")
                worth *= Decimal(rate)
            weights.append(worth)
        return split_amount(value, len(ids), weights)

    # ---- التحقق --------------------------------------------------------------
    @staticmethod
    def _id(value: Any) -> int | None:
        return int(value) if value not in (None, "", 0) else None

    def _source(self, source_kind: str, source_id: int | None) -> dict[str, Any] | None:
        if not source_id:
            return None
        rows = self.cash.treasury_choices() if source_kind == "treasury" else self.cash.bank_account_choices()
        return next((r for r in rows if r["id"] == int(source_id)), None)

    @staticmethod
    def _source_name(source: dict[str, Any]) -> str:
        return source.get("name_ar") or f"{source.get('bank_name')} — {source.get('code')}"

    def _clean(self, data: dict[str, Any], strict: bool = False, ex: Executor | None = None) -> dict[str, Any]:
        """البيانات نضيفة ومتراجعة. ``strict`` = شروط الترحيل كمان (التوزيع كامل · أمر التوريد · مركز التكلفة)."""
        day = data.get("expense_date")
        if isinstance(day, dt.datetime):
            day = day.date()
        if not isinstance(day, dt.date):
            raise BusinessError("تاريخ المصروف مطلوب.")
        type_id = self._id(data.get("expense_type_id"))
        if type_id is None:
            raise BusinessError("اختار نوع المصروف.")
        etype = self.repository.expense_type(type_id, ex=ex)
        if etype is None:
            raise BusinessError("نوع المصروف مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        if not etype["is_active"]:
            raise BusinessError(f"نوع المصروف «{etype['name_ar']}» موقوف — اختار نوع نشط.")
        if etype["has_children"]:
            raise BusinessError(f"نوع المصروف «{etype['name_ar']}» تحته أنواع — المصروف بيتسجل على النوع الفرعي بس.")
        source_kind = data.get("source_kind") or "treasury"
        if source_kind not in SOURCE_KINDS:
            raise BusinessError("اختار خزنة أو بنك.")
        treasury_id = self._id(data.get("treasury_id")) if source_kind == "treasury" else None
        bank_account_id = self._id(data.get("bank_account_id")) if source_kind == "bank" else None
        source = self._source(source_kind, treasury_id or bank_account_id)
        if source is None:
            raise BusinessError("اختار الخزنة." if source_kind == "treasury" else "اختار الحساب البنكي.")
        amount = parse_money(data.get("amount"), "المبلغ")
        if amount <= 0:
            raise BusinessError("اكتب مبلغ المصروف.")
        description = _text(data.get("description"), "البيان", 500)
        if not description:
            raise BusinessError("البيان مطلوب (المصروف ده عن إيه).")
        out: dict[str, Any] = {
            "expense_date": day, "expense_type_id": type_id, "source_kind": source_kind,
            "treasury_id": treasury_id, "bank_account_id": bank_account_id, "amount": amount,
            "description": description, "payee": _text(data.get("payee"), "المستلم", 150),
            "receipt_no": _text(data.get("receipt_no"), "رقم الإيصال", 40),
            "type_name": etype["name_ar"], "account_code": etype["account_code"],
            "account_name": etype["account_name"], "source_name": self._source_name(source),
            "source_account_id": int(source["account_id"]),
            "overdraft_limit": Decimal(source.get("overdraft_limit") or 0)}
        # العملة = عملة الخزنة / البنك · السعر من الجدول بتاريخ المصروف (أو اللي المستخدم كتبه).
        currency = source["currency_code"]
        out.update(currency_code=currency, fx_rate=self._clean_rate(data, currency, day))
        # ض.ق.م: الكود المحفوظ (مصروف قديم) أو كود ض.ق.م الافتراضي.
        tax_id = self._id(data.get("tax_code_id")) if data.get("has_vat") else None
        tax = None
        if data.get("has_vat"):
            tax = self.repository.tax_code(tax_id, ex=ex) if tax_id else self.repository.vat_code(ex=ex)
            if tax is None:
                raise BusinessError("مفيش كود «ضريبة قيمة مضافة» نشط للمشتريات — راجع شاشة «أكواد الضريبة».")
        rate = Decimal(tax["rate"]) if tax else ZERO
        vat = _money2(amount * rate / 100)
        out.update(tax_code_id=int(tax["id"]) if tax else None, vat_rate=rate, vat_amount=vat,
                   total_amount=amount + vat)
        out.update(self._clean_allocations(data, amount, strict, ex))
        if strict and etype["requires_cost_center"] and out["alloc_mode"] == "none":
            raise BusinessError(f"حساب «{etype['account_code']} {etype['account_name']}» لازم يتكتب عليه مركز تكلفة "
                                "— حمّل المصروف على أمر توريد.")
        return out

    def _clean_rate(self, data: dict[str, Any], currency: str, day: dt.date) -> Decimal:
        if currency == self.base_currency:
            return Decimal("1")
        raw = data.get("fx_rate")
        if raw in (None, ""):
            rate = self.cash.rate_on(currency, day)
        else:
            try:
                rate = Decimal(str(raw).strip().replace(",", ""))
            except InvalidOperation:
                raise BusinessError("«سعر الصرف» لازم يبقى رقم.") from None
        if rate is None or not rate.is_finite() or rate <= 0:
            raise BusinessError(f"اكتب سعر صرف {currency} بتاريخ المصروف (مفيش سعر متسجل).")
        return rate.quantize(RATE, rounding=ROUND_HALF_UP)

    def _clean_allocations(self, data: dict[str, Any], amount: Decimal, strict: bool,
                           ex: Executor | None) -> dict[str, Any]:
        """``alloc_mode`` + ``split_method`` + سطور التحميل [{project_id, amount}] (أوامر التوريد الجارية بس)."""
        mode = data.get("alloc_mode") or "none"
        if mode not in MODES:
            raise BusinessError("طريقة التحميل مش معروفة.")
        rows: list[dict[str, Any]] = []
        method = None
        if mode == "single":
            raw = data.get("allocations") or []
            pid = self._id(data.get("project_id")) or (self._id(raw[0].get("project_id")) if raw else None)
            if pid is None:
                raise BusinessError("اختار أمر التوريد اللي المصروف محمّل عليه.")
            rows = [{"project_id": pid, "amount": amount}]
        elif mode == "multi":
            method = data.get("split_method") if data.get("split_method") in SPLITS else "manual"
            seen: set[int] = set()
            for n, item in enumerate(data.get("allocations") or [], start=1):
                pid = self._id(item.get("project_id"))
                if pid is None:
                    continue
                value = parse_money(item.get("amount"), f"مبلغ السطر {n}")
                if value < 0:
                    raise BusinessError(f"السطر {n}: المبلغ مينفعش بالسالب.")
                if pid in seen:
                    raise BusinessError("أمر توريد متكرر في التوزيع — كل أمر سطر واحد.")
                seen.add(pid)
                if value == 0 and not strict:
                    continue                                   # المسودة: السطر اللي لسه من غير مبلغ مابيتحفظش
                rows.append({"project_id": pid, "amount": value})
            total = sum((r["amount"] for r in rows), ZERO)
            if total > amount:
                raise BusinessError(f"التوزيع ({fmt(total)}) زايد {fmt(total - amount)} عن المصروف ({fmt(amount)}).")
        projects = self.repository.projects_by_id([r["project_id"] for r in rows], ex=ex)
        for r in rows:
            p = projects.get(r["project_id"])
            if p is None:
                raise BusinessError("أمر توريد في التحميل مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
            if p["status"] != "open":
                state = "ملغي" if p["status"] == "cancelled" else "مقفول"
                raise BusinessError(f"أمر التوريد «{p['code']}» {state} — المصروف بيتحمّل على أمر توريد جاري بس.")
            r.update(project_code=p["code"], project_name=p["name"], cost_center_id=p["cost_center_id"])
        if strict and mode == "multi":
            if len(rows) < 2:
                raise BusinessError("التوزيع محتاج أمرين توريد على الأقل (أو اختار «أمر توريد واحد»).")
            zero = next((r for r in rows if r["amount"] <= 0), None)
            if zero is not None:
                raise BusinessError(f"أمر التوريد «{zero['project_code']}» مبلغه صفر — اكتب نصيبه أو شيله من التوزيع.")
            total = sum((r["amount"] for r in rows), ZERO)
            if total != amount:
                raise BusinessError(f"فاضل {fmt(amount - total)} من المصروف مااتوزّعش — المجموع لازم = المصروف "
                                    f"بالظبط ({fmt(amount)}).")
        return {"alloc_mode": mode, "split_method": method, "allocations": rows}

    # ---- سطور القيد ---------------------------------------------------------------
    def _posting_lines(self, v: dict[str, Any]) -> list[PostingLine]:
        """مدين حساب النوع (سطر لكل أمر توريد ببُعده ومركز تكلفته — واللي مااتحمّلش من غير أمر) + ض.ق.م مدخلات /
        دائن الخزنة أو البنك. بالجنيه: الدائن = الإجمالي × السعر · الضريبة × السعر · والباقي مصروف (فرق القروش على
        آخر سطر) فالقيد متوازن بالظبط."""
        currency, base = v["currency_code"], self.base_currency
        rate = Decimal(v["fx_rate"])
        amount, vat = Decimal(v["amount"]), Decimal(v["vat_amount"])

        def fc(value: Decimal) -> dict[str, Any]:
            return {} if currency == base else {"currency_code": currency, "fx_rate": rate, "amount_fc": value}

        total_base = _money2((amount + vat) * rate)
        vat_base = _money2(vat * rate)
        expense_base = total_base - vat_base
        rows = list(v.get("allocations") or [])
        allocated = sum((Decimal(r["amount"]) for r in rows), ZERO)
        rest = amount - allocated
        lines: list[PostingLine] = []
        used = ZERO
        for i, r in enumerate(rows):
            value = Decimal(r["amount"])
            last = i == len(rows) - 1 and rest <= 0
            value_base = (expense_base - used) if last else _money2(value * rate)
            used += value_base
            lines.append(PostingLine("expense", value_base, expense_type_id=v["expense_type_id"],
                                     project_id=r["project_id"], cost_center_id=r.get("cost_center_id"),
                                     **fc(value)))
        if rest > 0:
            lines.append(PostingLine("expense", expense_base - used, expense_type_id=v["expense_type_id"],
                                     **fc(rest)))
        if vat > 0:
            lines.append(PostingLine("vat", vat_base, tax_code_id=v["tax_code_id"], **fc(vat)))
        lines.append(PostingLine("cash", total_base, treasury_id=v["treasury_id"], **fc(amount + vat))
                     if v["source_kind"] == "treasury"
                     else PostingLine("bank", total_base, bank_account_id=v["bank_account_id"], **fc(amount + vat)))
        return lines

    def preview(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        """سطور القيد اللي هيتعمل (الحساب · أمر التوريد · مدين · دائن) — أي نقص ← ``BusinessError`` بالعربي."""
        PermissionService.require(f"{self.PERM}.view")
        v = self._clean(data)
        lines = self.posting.build(DOC_TYPE, self._posting_lines(v))
        names = self.cash.accounts([ln["account_id"] for ln in lines])
        codes = {r["project_id"]: r["project_code"] for r in v["allocations"]}
        return [{"account_id": ln["account_id"], "account_code": names[ln["account_id"]]["code"],
                 "account_name": names[ln["account_id"]]["name_ar"], "debit": ln["debit"], "credit": ln["credit"],
                 "role": ln["role"], "project_id": ln["project_id"], "project_code": codes.get(ln["project_id"]),
                 "currency_code": ln.get("currency_code"), "fx_rate": ln.get("fx_rate"),
                 "amount_fc": ln.get("amount_fc")} for ln in lines]

    # ---- الأرصدة والتنبيهات -----------------------------------------------------------
    def _funds(self, v: dict[str, Any], ex: Executor | None = None) -> dict[str, Any]:
        """رصيد الخزنة / البنك **بعملته** قبل وبعد المصروف (+ حد الجاري المدين) — ``short`` = مش هيكفي."""
        foreign = v["currency_code"] != self.base_currency
        balance = (self.cash.account_balance(v["source_account_id"], ex=ex, currency=v["currency_code"], base=False)
                   if foreign else self.cash.account_balance(v["source_account_id"], ex=ex))
        limit = Decimal(v.get("overdraft_limit") or 0)
        after = balance - Decimal(v["total_amount"])
        return {"balance": balance, "after": after, "limit": limit, "short": after + limit < 0,
                "currency_code": v["currency_code"], "foreign": foreign}

    def _funds_message(self, v: dict[str, Any], f: dict[str, Any]) -> str:
        what = "الخزنة" if v["source_kind"] == "treasury" else "الحساب البنكي"
        unit = f" {v['currency_code']}" if f["foreign"] else ""
        extra = f" (+ حد الجاري المدين {fmt(f['limit'])})" if f["limit"] else ""
        return (f"رصيد {what} «{v['source_name']}» {fmt(f['balance'])}{unit}{extra} — والمصروف "
                f"{fmt(Decimal(v['total_amount']))}{unit}، فالرصيد هيبقى {fmt(f['after'])}{unit}.")

    def funds_state(self, data: dict[str, Any]) -> dict[str, Any] | None:
        """المصروف أكبر من رصيد الخزنة / البنك ← ``{"message", "blocked"}`` (``blocked`` = مالوش صلاحية
        «من غير رصيد») · الرصيد كفاية ← ``None``."""
        PermissionService.require(f"{self.PERM}.view")
        v = self._clean(data)
        f = self._funds(v)
        if not f["short"]:
            return None
        return {"message": self._funds_message(v, f), "blocked": not self.can_overdraw()}

    def warnings(self, data: dict[str, Any], expense_id: int | None = None) -> list[str]:
        """تحذيرات مابتمنعش الترحيل: مصروف مرحّل بنفس النوع والمبلغ والتاريخ («ممكن يكون متكرر»)."""
        PermissionService.require(f"{self.PERM}.view")
        v = self._clean(data)
        out: list[str] = []
        dup = self.repository.duplicate(v["expense_type_id"], v["expense_date"], v["amount"], v["currency_code"],
                                        exclude_id=expense_id)
        if dup is not None:
            out.append(f"فيه مصروف مرحّل بنفس النوع والمبلغ والتاريخ ({dup['expense_no']}) — ممكن يكون متكرر.")
        return out

    def side_info(self, data: dict[str, Any], posted: bool = False, expense_id: int | None = None) -> dict[str, Any]:
        """أرقام الكروت (للعرض بس — من غير ما ترمي غلط): الإجمالي · رصيد الخزنة / البنك قبل وبعد · مصروفات النوع
        في الشهر قبل وبعد. ``posted`` = المصروف نفسه مرحّل وجوه الأرصدة خلاص."""
        PermissionService.require(f"{self.PERM}.view")
        try:
            amount = parse_money(data.get("amount"), "المبلغ")
        except BusinessError:
            amount = ZERO
        amount = max(amount, ZERO)
        out: dict[str, Any] = {"amount": amount, "vat": ZERO, "total": amount, "total_base": amount,
                               "currency_code": self.base_currency, "foreign": False, "source": None,
                               "source_after": None, "source_fc": None, "source_fc_after": None, "source_name": "",
                               "short": False, "month": None, "month_after": None}
        vat = self.repository.vat_code() if data.get("has_vat") else None
        if data.get("has_vat") and data.get("tax_code_id"):
            vat = self.repository.tax_code(int(data["tax_code_id"])) or vat
        out["vat"] = _money2(amount * Decimal(vat["rate"]) / 100) if vat else ZERO
        out["total"] = amount + out["vat"]
        kind = data.get("source_kind") or "treasury"
        source = self._source(kind, self._id(data.get("treasury_id") if kind == "treasury"
                                             else data.get("bank_account_id")))
        rate = Decimal("1")
        if source is not None:
            currency = source["currency_code"]
            foreign = currency != self.base_currency
            if foreign:
                try:
                    rate = self._clean_rate(data, currency, data.get("expense_date") or dt.date.today())
                except BusinessError:
                    rate = ZERO
            out.update(currency_code=currency, foreign=foreign, source_name=self._source_name(source))
            move = ZERO if posted else out["total"]
            balance = self.cash.account_balance(int(source["account_id"]))          # بالجنيه — زي دفتر الأستاذ
            out.update(source=balance, source_after=balance - _money2(move * rate))
            limit = Decimal(source.get("overdraft_limit") or 0)
            if foreign:
                fc = self.cash.account_balance(int(source["account_id"]), currency=currency, base=False)
                out.update(source_fc=fc, source_fc_after=fc - move)
                out["short"] = not posted and amount > 0 and fc - move + limit < 0
            else:
                out["short"] = not posted and amount > 0 and balance - move + limit < 0
        out["total_base"] = _money2(out["total"] * rate)
        type_id, day = self._id(data.get("expense_type_id")), data.get("expense_date")
        if type_id and isinstance(day, dt.date):
            month = self.repository.month_total(type_id, day, exclude_id=None if posted else expense_id)
            out.update(month=month, month_after=month + (ZERO if posted else _money2(amount * rate)))
        return out

    # ---- مساعدات الكتابة ----------------------------------------------------------
    def _lock(self, tx: Executor, expense_id: int, expected_version: int | None, *, draft_only: bool = False,
              posted_only: bool = False) -> dict[str, Any]:
        before = self._load(int(expense_id), ex=tx, for_update=True)
        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=expense_id)
        if before is None:
            raise BusinessError("المصروف ده مش موجود (ممكن يكون اتمسح).")
        if before["year_status"] == "closed":
            raise BusinessError(f"السنة المالية {before['year_code']} مقفولة — مصروفاتها ماتتعدّلش.")
        if draft_only and before["status"] != "draft":
            raise BusinessError(f"المصروف {expense_label(before)} مرحّل — الغي ترحيله الأول عشان تعدّله.")
        if posted_only and before["status"] != "posted":
            raise BusinessError(f"المصروف {expense_label(before)} مش مرحّل.")
        return before

    def _record(self, tx: Executor, action: str, expense_id: int, before: dict | None, after: dict | None) -> None:
        row = after or before or {}

        def head(r: dict | None) -> dict | None:
            return {k: v for k, v in r.items() if k != "allocations"} if r else None

        lines = {"exp.expense_allocations": {"before": (before or {}).get("allocations") or [],
                                             "after": (after or {}).get("allocations") or []}}
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=expense_id, entity_label=ENTITY_LABEL,
                          record_label=f"{expense_label(row)} — {row.get('type_name') or ''} — "
                                       f"{fmt(Decimal(row.get('total_amount') or 0))}",
                          before=head(before), after=head(after), lines=lines)

    @staticmethod
    def record_data(rec: dict[str, Any]) -> dict[str, Any]:
        """بيانات مصروف محفوظ بشكل ``save_draft`` (للترحيل والتحذيرات من غير تعديل)."""
        data = {k: rec.get(k) for k in ("expense_date", "expense_type_id", "source_kind", "treasury_id",
                                        "bank_account_id", "amount", "fx_rate", "tax_code_id", "payee",
                                        "receipt_no", "description", "alloc_mode", "split_method")}
        data["has_vat"] = rec.get("tax_code_id") is not None
        data["allocations"] = [{"project_id": a["project_id"], "amount": a["amount"]}
                               for a in rec.get("allocations") or []]
        return data

    def _post(self, tx: Executor, expense_id: int, before: dict[str, Any],
              expected_version: int | None = None) -> dict[str, Any]:
        """شروط الترحيل ← **قفل الخزنة / البنك وفحص الرصيد** ← القيد مسودة ← الحالة مرحّل (القاعدة بتصرف الرقم) ← الرقم
        الرسمي على القيد وترحيله — كله في نفس الـ transaction (``LateNumber``)."""
        v = self._clean(self.record_data(before), strict=True, ex=tx)
        source_id = v["treasury_id"] or v["bank_account_id"]
        if self.repository.lock_source(v["source_kind"], int(source_id), tx) is None:
            raise BusinessError("الخزنة / الحساب البنكي مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        funds = self._funds(v, ex=tx)                          # جوه القفل: آخر رصيد مرحّل
        if funds["short"] and not self.can_overdraw():
            raise BusinessError(self._funds_message(v, funds) + " مالكش صلاحية «من غير رصيد» على المصروفات.")
        late = LateNumber(tx, self.posting, source_id=expense_id, number=before["expense_no"])
        text = before["description"] + (f" — {before['payee']}" if before.get("payee") else "")
        late.entry(DOC_TYPE, lambda _no: text, entry_date=before["expense_date"], reference=before["receipt_no"],
                   lines=self._posting_lines(before))
        # ---- من هنا بس عدّاد الترقيم مقفول ----
        updated = self.repository.set_status(expense_id, "posted", SESSION.user_id, ex=tx,
                                             expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=expense_id)
        after = self._load(expense_id, ex=tx)
        late.finish(after["expense_no"])
        self._record(tx, "post", expense_id, before, after)
        return after

    # ---- حفظ مسودة / ترحيل / إلغاء ترحيل / مسح -------------------------------------
    def save_draft(self, expense_id: int | None, data: dict[str, Any], expected_version: int | None = None,
                   post: bool = False) -> int:
        """يحفظ المسودة (ولو ``post`` يرحّلها في نفس الـ transaction — يا الاتنين يا ولا حاجة)."""
        PermissionService.require(f"{self.PERM}.create" if expense_id is None else f"{self.PERM}.edit")
        PermissionService.require(f"{self.PERM}.save")
        if post:
            PermissionService.require(f"{self.PERM}.post")
        clean = self._clean(data, strict=post)
        try:
            with self.db.atomic() as tx:
                before = None
                if expense_id is not None:
                    before = self._lock(tx, int(expense_id), expected_version, draft_only=True)
                if post:
                    # قفل الخزنة / البنك **قبل** أي كتابة (تريجر الحفظ بياخد عليها FOR SHARE — لو جهازين خدوه وبعدين
                    # طلبوا FOR UPDATE يبقى deadlock).
                    self.repository.lock_source(clean["source_kind"],
                                                int(clean["treasury_id"] or clean["bank_account_id"]), tx)
                if expense_id is None:
                    expense_id = self.repository.insert_expense({**clean, "user_id": SESSION.user_id}, ex=tx)
                else:
                    updated = self.repository.update_expense(int(expense_id), clean, ex=tx,
                                                             expected_version=expected_version)
                    self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=expense_id)
                self.repository.replace_allocations(int(expense_id), clean["allocations"], ex=tx)
                after = self._load(int(expense_id), ex=tx)
                self._record(tx, "create" if before is None else "update", int(expense_id), before, after)
                if post:
                    self._post(tx, int(expense_id), after)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return int(expense_id)

    def post(self, expense_id: int, expected_version: int | None = None) -> str:
        """ترحيل مسودة محفوظة ← بيرجّع الرقم الرسمي."""
        PermissionService.require(f"{self.PERM}.post")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(expense_id), expected_version, draft_only=True)
                after = self._post(tx, int(expense_id), before, expected_version)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return after["expense_no"]

    def unpost(self, expense_id: int, expected_version: int | None = None) -> None:
        """إلغاء الترحيل (بالصلاحية بس): القيد بيتمسح والمصروف بيرجع مسودة برقمه (والفلوس بترجع الخزنة)."""
        PermissionService.require(f"{self.PERM}.unpost")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(expense_id), expected_version, posted_only=True)
                self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=int(expense_id))
                updated = self.repository.set_status(int(expense_id), "draft", None, ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=expense_id)
                after = self._load(int(expense_id), ex=tx)
                self._record(tx, "unpost", int(expense_id), before, after)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def delete_expense(self, expense_id: int, expected_version: int | None = None) -> None:
        PermissionService.require(f"{self.PERM}.delete")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(expense_id), expected_version, draft_only=True)
                if before["expense_no"]:
                    raise BusinessError(f"المصروف {before['expense_no']} خد رقم رسمي قبل كده — مايتمسحش "
                                        "عشان الأرقام ماتعملش فجوة (عدّله ورحّله تاني).")
                deleted = self.repository.delete_expense(int(expense_id), ex=tx, expected_version=expected_version)
                self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=expense_id)
                self._record(tx, "delete", int(expense_id), before, None)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def entry_for(self, expense_id: int) -> dict[str, Any] | None:
        """قيد المصروف المرحّل بسطوره (لمعاينة القيد في الشاشة)."""
        PermissionService.require(f"{self.PERM}.view")
        return self.posting.entry_for(DOC_TYPE, int(expense_id))
