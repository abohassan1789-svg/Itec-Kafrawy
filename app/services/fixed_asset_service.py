"""«سجل الأصول الثابتة» — المرحلة 10ب، النموذج 1 «فورم بعرض الشاشة + 🔍 بحث منبثق» (اختيار المستخدم 2026-12-06).

* **الأصل**: الاسم + الفئة (حساب الأصل ومجمعه ومصروف إهلاكه) + تاريخ الشراء وبداية الإهلاك + التكلفة والخردة
  والعمر بالسنين + **طريقة الإهلاك** (قسط ثابت · **قسط متناقص** بنسبة في السنة من القيمة الدفترية — رد المستخدم:
  «يبقى في الاتنين») + البيانات الإدارية (المسؤول من الموظفين · المكان · المسلسل · رقم الفاتورة · ملاحظات ·
  إيقاف الإهلاك).
* **طرق الإضافة** (``acquisition_kind``): ``cash`` شراء نقدي من خزنة / بنك · ``credit`` آجل على مورد (**الأصل نفسه
  بيترحّل على المورد** من غير فاتورة مشتريات) · ``opening`` أصل قديم: قيد افتتاحي من الشاشة **أو** تشيك بوكس
  «رصيده متسجّل في الأرصدة الافتتاحية» (من غير قيد — والبرنامج بيقارن بمجموع رصيد الحساب).
* **القيد** (محرك الترحيل): مدين حساب الفئة [+ ض.ق.م مدخلات] / دائن الخزنة أو البنك أو المورد ·
  القديم: مدين حساب الفئة / دائن مجمع الفئة (المجمع لحد أول سنة) + «أرصدة افتتاحية».
* **الإهلاك يبدأ من شهر «بداية الإهلاك» كامل** (``first_period`` — مكان واحد يتغيّر لو العميل طلب) · جدول الإهلاك
  محسوب هنا (القيد الشهري نفسه = البند الجاي «الإهلاك»).
* **التعديل بعد الترحيل** (رد المستخدم: «بصلاحية»): البيانات الإدارية بس بصلاحية «تعديل بعد الترحيل» — المالية
  بإلغاء الترحيل.
* الرصيد (النقدي): الخزنة / البنك بيتقفل ``FOR UPDATE`` وقت الترحيل ← أكبر من الرصيد ← ممنوع إلا بصلاحية
  «من غير رصيد» (زي المصروفات) · الحذف للمسودة اللي **ماخدتش رقم** بس · كل حاجة في ``sec.audit_log``.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.asset_disposal_repository import AssetDisposalRepository
from app.repositories.depreciation_repository import DepreciationRepository
from app.repositories.fixed_asset_repository import ADMIN_FIELDS, FIELDS, STATUSES, FixedAssetRepository
from app.repositories.voucher_repository import VoucherRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.journal_service import parse_money
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService

PAGE_SIZE = 50
ZERO = Decimal("0")
CENT = Decimal("0.01")
DOC_TYPE = "fixed_asset"
ENTITY, ENTITY_LABEL = "acc.fixed_assets", "أصل ثابت"
KINDS = ("cash", "credit", "opening")
KIND_NAMES = {"cash": "شراء نقدي — خزنة / بنك", "credit": "شراء آجل — على مورد", "opening": "أصل قديم"}
METHODS = ("straight", "declining")
METHOD_NAMES = {"straight": "قسط ثابت", "declining": "قسط متناقص"}
SOURCE_KINDS = ("treasury", "bank")
MAX_LIFE = Decimal("100")
_MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر",
           "ديسمبر")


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


def _decimal(value: Any, label: str) -> Decimal:
    if isinstance(value, Decimal):
        out = value
    else:
        try:
            out = Decimal(str(value).strip().replace(",", "")) if value not in (None, "") else ZERO
        except InvalidOperation:
            raise BusinessError(f"«{label}» لازم يبقى رقم.") from None
    if not out.is_finite():
        raise BusinessError(f"«{label}» لازم يبقى رقم.")
    return out


# ---- جدول الإهلاك ------------------------------------------------------------------------------
def months_of(life_years: Any) -> int:
    """شهور العمر = السنين × 12 مقرّبة (نفس شرط القاعدة)."""
    return int((Decimal(str(life_years)) * 12).to_integral_value(rounding=ROUND_HALF_UP))


def first_period(start: dt.date) -> dt.date:
    """أول شهر إهلاك: **شهر «بداية الإهلاك» كامل** حتى لو اتشرى يوم 25 (قرار المستخدم 2026-12-06 — «ممكن نغيّره
    بعدين لو العميل طلب»: التغيير هنا بس)."""
    return dt.date(start.year, start.month, 1)


def add_months(day: dt.date, n: int) -> dt.date:
    m = day.year * 12 + day.month - 1 + n
    return dt.date(m // 12, m % 12 + 1, 1)


def month_index(start: dt.date, day: dt.date) -> int:
    """رقم الشهر (من 0) بتاع ``day`` في عمر أصل أوله ``start``."""
    return (day.year * 12 + day.month) - (start.year * 12 + start.month)


def default_declining_rate(life_years: Any) -> Decimal:
    """النسبة المقترحة للقسط المتناقص = ضعف نسبة القسط الثابت (100 ÷ العمر × 2) بحد أقصى 100%."""
    life = Decimal(str(life_years or 0))
    if life <= 0:
        return ZERO
    return min(Decimal("100"), (Decimal("200") / life).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def depreciation_schedule(cost: Any, salvage: Any, life_years: Any, method: str, rate: Any,
                          start: dt.date, *, opening_until: dt.date | None = None,
                          opening_accum: Any = None) -> list[dict[str, Any]]:
    """صف لكل شهر: ``period`` (أول يوم في الشهر) · ``amount`` · ``accumulated`` · ``book_value``.

    * **قسط ثابت**: (التكلفة − الخردة) ÷ الشهور — وفرق القروش على آخر شهر.
    * **قسط متناقص**: النسبة في السنة × القيمة الدفترية أول كل سنة من عمر الأصل ÷ 12 — مايتعدّاش الخردة، وآخر شهر
      بينزل القيمة الدفترية للخردة بالظبط.
    * ``opening_until`` + ``opening_accum`` (الأصل القديم): الشهور لحد ``opening_until`` بتتجمّع في صف واحد
      ``opening=True`` بالمجمع ده، والباقي (التكلفة − الخردة − المجمع) بيتوزّع على الشهور الفاضلة.
    """
    cost, salvage = Decimal(str(cost)), Decimal(str(salvage or 0))
    n = months_of(life_years)
    depreciable = cost - salvage
    p0 = first_period(start)
    if n <= 0 or depreciable <= 0:
        return []
    rows: list[dict[str, Any]] = []
    k, accumulated = 0, ZERO
    if opening_until is not None:
        k = max(0, min(n, month_index(p0, opening_until) + 1))
        if k > 0:
            if opening_accum in (None, ""):
                full = depreciation_schedule(cost, salvage, life_years, method, rate, start)
                accumulated = full[k - 1]["accumulated"]
            else:
                accumulated = min(depreciable, max(ZERO, Decimal(str(opening_accum))))
            rows.append({"period": add_months(p0, k - 1), "amount": accumulated, "accumulated": accumulated,
                         "book_value": cost - accumulated, "opening": True, "months": k})
    remaining_months = n - k
    left = depreciable - accumulated
    if remaining_months <= 0 or left <= 0:
        return rows
    monthly = _money2(left / remaining_months)
    annual_rate = Decimal(str(rate or 0)) / 100
    year_total = year_used = ZERO
    block_left = 0
    for i in range(k, n):
        book = cost - accumulated
        if method == "declining":
            if i == k or i % 12 == 0:
                # أول كل سنة من عمر الأصل (أو أول شهر بعد القديم): إهلاك السنة = النسبة × القيمة الدفترية دلوقتي
                # (لباقي شهور السنة بس) — بيتوزّع بالتساوي وفرق القروش على آخر شهر في السنة.
                block_left = min(12 - i % 12, n - i)
                year_total = _money2(book * annual_rate * block_left / 12)
                year_used = ZERO
                block = block_left
            amount = (year_total - year_used) if block_left == 1 else _money2(year_total / block)
            block_left -= 1
        else:
            amount = monthly
        if i == n - 1 or book - amount < salvage:
            amount = book - salvage                               # آخر شهر (أو وصلنا للخردة) ← الخردة بالظبط
        amount = max(ZERO, amount)
        year_used += amount
        accumulated += amount
        rows.append({"period": add_months(p0, i), "amount": amount, "accumulated": accumulated,
                     "book_value": cost - accumulated, "opening": False, "months": 1})
        if cost - accumulated <= salvage:
            break
    return rows


def yearly_schedule(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """تجميع الجدول بالسنة: السنة · الشهور · إهلاك السنة · المجمع آخر السنة · القيمة الدفترية آخر السنة."""
    out: list[dict[str, Any]] = []
    for r in rows:
        if r["opening"]:
            out.append({"year": None, "months": r["months"], "amount": r["amount"], "accumulated": r["accumulated"],
                        "book_value": r["book_value"], "opening": True, "until": r["period"]})
            continue
        y = r["period"].year
        if not out or out[-1]["opening"] or out[-1]["year"] != y:
            out.append({"year": y, "months": 0, "amount": ZERO, "accumulated": ZERO, "book_value": ZERO,
                        "opening": False})
        g = out[-1]
        g["months"] += 1
        g["amount"] += r["amount"]
        g["accumulated"], g["book_value"] = r["accumulated"], r["book_value"]
    return out


class FixedAssetService:
    PERM = "acc.fixed_assets"

    def __init__(self, db: Database | None = None, repository: FixedAssetRepository | None = None,
                 audit: AuditService | None = None, posting: PostingService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or FixedAssetRepository(self.db)
        self.cash = VoucherRepository(self.db)             # الخزن · البنوك · أرصدة الحسابات
        self.audit = audit or AuditService(self.db)
        self.posting = posting or PostingService(self.db)
        self.guard = ConcurrencyGuard(self.db)
        self.depreciation = DepreciationRepository(self.db)   # قيود الإهلاك المرحّلة (0063)
        self.disposals = AssetDisposalRepository(self.db)     # بيع / استبعاد الأصول (0064)

    @classmethod
    def can_overdraw(cls) -> bool:
        return SESSION.can(f"{cls.PERM}.negative")

    @classmethod
    def can_edit_posted(cls) -> bool:
        return SESSION.can(f"{cls.PERM}.edit_posted")

    # ---- قراية -------------------------------------------------------------
    def list_assets(self, category_id: int | None = None, status: str = "all", keyword: str = "",
                    page: int = 1, page_size: int | None = PAGE_SIZE) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        status = status if status in STATUSES else "all"
        offset = (max(1, int(page)) - 1) * page_size if page_size else 0
        return self.repository.list_assets(category_id, status, keyword.strip(), limit=page_size, offset=offset)

    def count_assets(self, category_id: int | None = None, status: str = "all", keyword: str = "") -> dict[str, Any]:
        PermissionService.require(f"{self.PERM}.view")
        status = status if status in STATUSES else "all"
        row = self.repository.count_assets(category_id, status, keyword.strip())
        return {"total": int(row["total"]), "drafts": int(row["drafts"]), "posted": int(row["posted"]),
                "posted_cost": Decimal(row["posted_cost"])}

    def get_asset(self, asset_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        row = self.repository.get_asset(int(asset_id))
        if row is not None:
            row["has_vat"] = row["tax_code_id"] is not None
        return row

    def latest_id(self) -> int | None:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.latest_id()

    def next_code(self) -> str:
        return self.repository.next_code()

    def choices(self) -> dict[str, Any]:
        """الفئات · الخزائن والحسابات البنكية بالعملة الأساسية · الموظفين · كود ض.ق.م · أول سنة
        (الموقوف بيرجع عشان الأصل القديم يتعرض)."""
        PermissionService.require(f"{self.PERM}.view")
        return {"categories": self.repository.categories(),
                "treasuries": [t for t in self.cash.treasury_choices() if t["is_base_currency"]],
                "banks": [b for b in self.cash.bank_account_choices() if b["is_base_currency"]],
                "employees": self.repository.employee_choices(),
                "vat": self.repository.vat_code(),
                "first_year_start": self.repository.first_year_start()}

    def suppliers(self, supplier_id: int | None = None) -> list[dict[str, Any]]:
        """خانة المورد: كل الموردين (وقت البحث بس) أو مورد واحد."""
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.supplier_choices(supplier_id=supplier_id)

    # ---- التحقق --------------------------------------------------------------
    @staticmethod
    def _id(value: Any) -> int | None:
        return int(value) if value not in (None, "", 0) else None

    @staticmethod
    def _date(value: Any, label: str) -> dt.date:
        if isinstance(value, dt.datetime):
            value = value.date()
        if not isinstance(value, dt.date):
            raise BusinessError(f"«{label}» مطلوب.")
        return value

    def _admin(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"custodian_employee_id": self._id(data.get("custodian_employee_id")),
                "location": _text(data.get("location"), "المكان", 150),
                "serial_no": _text(data.get("serial_no"), "الرقم المسلسل", 60),
                "invoice_ref": _text(data.get("invoice_ref"), "رقم فاتورة الشراء", 40),
                "notes": _text(data.get("notes"), "ملاحظات", 500),
                "depreciation_frozen": bool(data.get("depreciation_frozen"))}

    def _clean(self, data: dict[str, Any], ex: Executor | None = None) -> dict[str, Any]:
        """البيانات نضيفة ومتراجعة (نفس شروط القاعدة بالعربي قبل ما نوصلها)."""
        name = _text(data.get("name_ar"), "اسم الأصل", 150)
        if not name:
            raise BusinessError("اكتب اسم الأصل.")
        category_id = self._id(data.get("category_id"))
        if category_id is None:
            raise BusinessError("اختار فئة الأصل.")
        cat = self.repository.category(category_id, ex=ex)
        if cat is None:
            raise BusinessError("فئة الأصل مش موجودة (ممكن تكون اتمسحت) — دوس «تحديث».")
        if not cat["is_active"]:
            raise BusinessError(f"الفئة «{cat['name_ar']}» موقوفة — اختار فئة نشطة.")
        kind = data.get("acquisition_kind") or "cash"
        if kind not in KINDS:
            raise BusinessError("اختار طريقة الإضافة.")
        purchase = self._date(data.get("purchase_date"), "تاريخ الشراء")
        start = self._date(data.get("depreciation_start") or purchase, "بداية الإهلاك")
        if start < purchase:
            raise BusinessError("بداية الإهلاك قبل تاريخ الشراء.")
        cost = parse_money(data.get("cost"), "التكلفة")
        if cost <= 0:
            raise BusinessError("اكتب تكلفة الأصل.")
        salvage = parse_money(data.get("salvage_value"), "قيمة الخردة")
        if salvage < 0 or salvage >= cost:
            raise BusinessError(f"قيمة الخردة ({fmt(salvage)}) لازم تبقى أقل من التكلفة ({fmt(cost)}).")
        life = _decimal(data.get("life_years"), "العمر الإنتاجي").quantize(CENT, rounding=ROUND_HALF_UP)
        if life <= 0 or life > MAX_LIFE or months_of(life) < 1:
            raise BusinessError("اكتب العمر الإنتاجي بالسنين (أكبر من صفر ولحد 100 سنة).")
        method = data.get("method") or "straight"
        if method not in METHODS:
            raise BusinessError("اختار طريقة الإهلاك.")
        rate = None
        if method == "declining":
            rate = _decimal(data.get("declining_rate"), "نسبة القسط المتناقص").quantize(Decimal("0.0001"),
                                                                                       rounding=ROUND_HALF_UP)
            if rate <= 0 or rate > 100:
                raise BusinessError("اكتب نسبة القسط المتناقص في السنة (أكبر من صفر ولحد 100%).")
        out: dict[str, Any] = {
            "name_ar": name, "category_id": category_id, "acquisition_kind": kind, "purchase_date": purchase,
            "depreciation_start": start, "cost": cost, "salvage_value": salvage, "life_years": life,
            "method": method, "declining_rate": rate, "opening_registered": False, "opening_accum": ZERO,
            "source_kind": None, "treasury_id": None, "bank_account_id": None, "supplier_id": None,
            "tax_code_id": None, "category": cat}
        out.update(self._admin(data))
        if kind == "opening":
            first = self.repository.first_year_start(ex=ex)
            if first is None:
                raise BusinessError("مفيش سنين مالية — ضيف السنة الأولى من شاشة «السنة المالية والفترات».")
            if purchase >= first:
                raise BusinessError(f"الأصل القديم لازم يكون اتشرى قبل {first:%d/%m/%Y} (أول سنة في البرنامج) — "
                                    "الأصل ده اختار له «شراء».")
            out["opening_registered"] = bool(data.get("opening_registered"))
            raw = data.get("opening_accum")
            accum = (self.suggested_opening_accum({**out, "opening_accum": None}) if raw in (None, "")
                     else parse_money(raw, "مجمع الإهلاك أول المدة"))
            if accum < 0 or accum > cost - salvage:
                raise BusinessError(f"مجمع الإهلاك أول المدة ({fmt(accum)}) لازم بين صفر و{fmt(cost - salvage)} "
                                    "(التكلفة − الخردة).")
            out["opening_accum"] = accum
            out["entry_date"] = first
        else:
            out["entry_date"] = purchase
            if kind == "cash":
                source_kind = data.get("source_kind") or "treasury"
                if source_kind not in SOURCE_KINDS:
                    raise BusinessError("اختار خزنة أو بنك.")
                sid = self._id(data.get("treasury_id") if source_kind == "treasury" else data.get("bank_account_id"))
                rows = self.cash.treasury_choices() if source_kind == "treasury" else self.cash.bank_account_choices()
                source = next((r for r in rows if sid and r["id"] == sid), None)
                if source is None:
                    raise BusinessError("اختار الخزنة." if source_kind == "treasury" else "اختار الحساب البنكي.")
                if not source["is_base_currency"]:
                    raise BusinessError(f"«{source.get('name_ar') or source.get('bank_name')}» بعملة "
                                        f"{source['currency_code']} — الأصل بيتشترى بالعملة الأساسية بس.")
                out.update(source_kind=source_kind, treasury_id=sid if source_kind == "treasury" else None,
                           bank_account_id=sid if source_kind == "bank" else None,
                           source_account_id=int(source["account_id"]),
                           source_name=source.get("name_ar") or f"{source.get('bank_name')} — {source.get('code')}",
                           overdraft_limit=Decimal(source.get("overdraft_limit") or 0))
            else:
                supplier_id = self._id(data.get("supplier_id"))
                if supplier_id is None:
                    raise BusinessError("اختار المورد اللي الأصل اتشرى منه آجل.")
                out["supplier_id"] = supplier_id
            if data.get("has_vat"):
                tax_id = self._id(data.get("tax_code_id"))
                tax = self.repository.tax_code(tax_id, ex=ex) if tax_id else self.repository.vat_code(ex=ex)
                if tax is None:
                    raise BusinessError("مفيش كود «ضريبة قيمة مضافة» نشط للمشتريات — راجع شاشة «أكواد الضريبة».")
                out["tax_code_id"] = int(tax["id"])
                out["vat_rate"] = Decimal(tax["rate"])
        rate_vat = out.get("vat_rate") or ZERO
        out["vat_amount"] = _money2(cost * rate_vat / 100)
        out["total_amount"] = cost + out["vat_amount"]
        return out

    # ---- الحساب ---------------------------------------------------------------
    def suggested_opening_accum(self, data: dict[str, Any]) -> Decimal:
        """المجمع المحسوب للأصل القديم لحد آخر شهر قبل أول سنة في البرنامج (من جدول الإهلاك)."""
        first = self.repository.first_year_start()
        try:
            cost = parse_money(data.get("cost"), "التكلفة")
            salvage = parse_money(data.get("salvage_value"), "الخردة")
            life = _decimal(data.get("life_years"), "العمر")
        except BusinessError:
            return ZERO
        start = data.get("depreciation_start") or data.get("purchase_date")
        if first is None or not isinstance(start, dt.date) or cost <= 0 or life <= 0 or salvage >= cost:
            return ZERO
        rows = depreciation_schedule(cost, salvage, life, data.get("method") or "straight",
                                     data.get("declining_rate"), start,
                                     opening_until=add_months(dt.date(first.year, first.month, 1), -1))
        return rows[0]["accumulated"] if rows and rows[0]["opening"] else ZERO

    def schedule(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        """جدول الإهلاك الشهري (الأصل القديم: أول صف = المجمع لحد أول سنة)."""
        try:
            cost = parse_money(data.get("cost"), "التكلفة")
            salvage = parse_money(data.get("salvage_value"), "الخردة")
            life = _decimal(data.get("life_years"), "العمر")
        except BusinessError:
            return []
        start = data.get("depreciation_start") or data.get("purchase_date")
        if not isinstance(start, dt.date) or cost <= 0 or life <= 0 or salvage < 0 or salvage >= cost:
            return []
        method = data.get("method") or "straight"
        rate = data.get("declining_rate") if method == "declining" else None
        if method == "declining" and not rate:
            return []
        opening_until, accum = None, None
        if data.get("acquisition_kind") == "opening":
            first = self.repository.first_year_start()
            if first is not None:
                opening_until = add_months(dt.date(first.year, first.month, 1), -1)
                accum = data.get("opening_accum")
        return depreciation_schedule(cost, salvage, life, method, rate, start, opening_until=opening_until,
                                     opening_accum=accum)

    def side_info(self, data: dict[str, Any], posted: bool = False, asset_id: int | None = None) -> dict[str, Any]:
        """أرقام الكروت (للعرض بس): التكلفة · الضريبة · القسط الشهري · مجمع الإهلاك (المرحّل: مجمع أول المدة + قيود
        «الإهلاك» المرحّلة) · القيمة الدفترية · نسبة الإهلاك · الشهور الفاضلة."""
        PermissionService.require(f"{self.PERM}.view")
        try:
            cost = max(parse_money(data.get("cost"), "التكلفة"), ZERO)
        except BusinessError:
            cost = ZERO
        vat = ZERO
        if data.get("has_vat") and data.get("acquisition_kind") in ("cash", "credit"):
            code = self.repository.vat_code()
            vat = _money2(cost * Decimal(code["rate"]) / 100) if code else ZERO
        rows = self.schedule(data)
        first_month = next((r["amount"] for r in rows if not r["opening"]), ZERO)
        accum = ZERO
        if posted and data.get("acquisition_kind") == "opening":
            accum = Decimal(data.get("opening_accum") or 0)
        months = months_of(data.get("life_years")) if rows else 0
        used = sum(r["months"] for r in rows if r["opening"]) if posted else 0
        if posted and asset_id is not None:
            done = self.depreciation.posted_summary(int(asset_id))     # قيود «الإهلاك» المرحّلة (0063)
            accum += Decimal(done["total"])
            used += int(done["months"])
        return {"cost": cost, "vat": vat, "total": cost + vat, "monthly": first_month, "accumulated": accum,
                "book_value": cost - accum, "percent": int((accum / cost * 100) if cost else 0),
                "months": months, "months_left": max(0, months - used), "rows": rows}

    def depreciation_progress(self, asset_id: int, rows: list[dict[str, Any]],
                              frozen: bool = False) -> list[dict[str, Any]]:
        """جدول الإهلاك **الشهري** لأصل مرحّل مع حالة كل شهر (تبويب «📉 جدول الإهلاك»): ``state`` =
        opening (مجمع أول المدة) · posted (✔ رقم القيد) · draft (مسودة) · frozen (⏸ اتخطّى) · due (⏳ مستحق) · future.
        الشهر = الشهر اللي الصف اتهلك فيه فعلاً (المتأخر والموقوف بيزحّلوا الجدول) — والباقي متوقّع بعده."""
        PermissionService.require(f"{self.PERM}.view")
        history = self.depreciation.asset_history(int(asset_id))
        sold = self.disposals.asset_disposal(int(asset_id))
        sold = sold if sold is not None and sold["status"] == "posted" else None
        by_row = {int(h["row_no"]): h for h in history if h["kind"] == "depr"}
        skipped = {h["period"]: h for h in history if h["kind"] == "frozen"}
        due = self.depreciation.next_due_period()
        out: list[dict[str, Any]] = []
        for r in rows:
            if r["opening"]:
                out.append({"period": r["period"], "no": r["months"], "amount": r["amount"],
                            "accumulated": r["accumulated"], "book_value": r["book_value"], "state": "opening",
                            "doc_no": None})
        events: list[dict[str, Any]] = [
            {"period": p, "no": None, "amount": ZERO, "accumulated": None, "book_value": None, "state": "frozen",
             "doc_no": h["doc_no"]} for p, h in skipped.items()]
        last = None
        for i, r in enumerate(x for x in rows if not x["opening"]):
            h = by_row.get(i)
            if h is not None:
                period, doc_no = h["period"], h["doc_no"]
                state = ("disposal" if h.get("disposal") else "posted" if h["status"] == "posted" else "draft")
            else:
                period = r["period"] if last is None else add_months(last, 1)
                while period in skipped or (last is None and period in {x["period"] for x in history}):
                    period = add_months(period, 1)
                state = "sold" if sold is not None else (
                    "frozen" if frozen and due is not None and period <= due else (
                        "due" if due is not None and period <= due else "future"))
                doc_no = None
            last = period
            events.append({"period": period, "no": i + 1, "amount": r["amount"], "accumulated": r["accumulated"],
                           "book_value": r["book_value"], "state": state, "doc_no": doc_no})
        events.sort(key=lambda e: (e["period"], e["no"] or 0))
        return out + events

    def disposal_info(self, asset_id: int) -> dict[str, Any] | None:
        """مستند البيع / الاستبعاد بتاع الأصل (مسودة أو مرحّل) بأرقام سطره — لتبويب «🏷️ البيع / الاستبعاد»."""
        PermissionService.require(f"{self.PERM}.view")
        return self.disposals.asset_disposal(int(asset_id))

    def _posting_lines(self, v: dict[str, Any]) -> list[PostingLine]:
        """مدين حساب الفئة [+ ض.ق.م] / دائن الخزنة أو البنك أو المورد · القديم: دائن المجمع + أرصدة افتتاحية."""
        cat = v.get("category") or self.repository.category(int(v["category_id"]))
        cost, vat = Decimal(v["cost"]), Decimal(v["vat_amount"])
        lines = [PostingLine("asset", cost, account_id=int(cat["asset_account_id"]))]
        if vat > 0:
            lines.append(PostingLine("vat", vat, tax_code_id=v["tax_code_id"]))
        total = cost + vat
        kind = v["acquisition_kind"]
        if kind == "cash":
            lines.append(PostingLine("cash", total, treasury_id=v["treasury_id"]) if v["source_kind"] == "treasury"
                         else PostingLine("bank", total, bank_account_id=v["bank_account_id"]))
        elif kind == "credit":
            lines.append(PostingLine("supplier", total, party=("supplier", int(v["supplier_id"]))))
        else:
            accum = Decimal(v["opening_accum"] or 0)
            if accum > 0:
                lines.append(PostingLine("accum", accum, account_id=int(cat["accum_account_id"])))
            lines.append(PostingLine("opening", cost - accum))
        return lines

    def preview(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        """سطور القيد اللي هيتعمل (الحساب · مدين · دائن) — «متسجّل في الأرصدة الافتتاحية» ← مفيش قيد (``[]``)."""
        PermissionService.require(f"{self.PERM}.view")
        v = self._clean(data)
        if v["acquisition_kind"] == "opening" and v["opening_registered"]:
            return []
        lines = self.posting.build(DOC_TYPE, self._posting_lines(v))
        names = self.cash.accounts([ln["account_id"] for ln in lines])
        return [{"account_id": ln["account_id"], "account_code": names[ln["account_id"]]["code"],
                 "account_name": names[ln["account_id"]]["name_ar"], "debit": ln["debit"], "credit": ln["credit"],
                 "role": ln["role"]} for ln in lines]

    # ---- الأرصدة والتنبيهات -----------------------------------------------------------
    def _funds(self, v: dict[str, Any], ex: Executor | None = None) -> dict[str, Any]:
        balance = self.cash.account_balance(v["source_account_id"], ex=ex)
        limit = Decimal(v.get("overdraft_limit") or 0)
        after = balance - Decimal(v["total_amount"])
        return {"balance": balance, "after": after, "limit": limit, "short": after + limit < 0}

    def _funds_message(self, v: dict[str, Any], f: dict[str, Any]) -> str:
        what = "الخزنة" if v["source_kind"] == "treasury" else "الحساب البنكي"
        extra = f" (+ حد الجاري المدين {fmt(f['limit'])})" if f["limit"] else ""
        return (f"رصيد {what} «{v['source_name']}» {fmt(f['balance'])}{extra} — والأصل {fmt(v['total_amount'])}، "
                f"فالرصيد هيبقى {fmt(f['after'])}.")

    def funds_state(self, data: dict[str, Any]) -> dict[str, Any] | None:
        """الشراء النقدي أكبر من رصيد الخزنة / البنك ← ``{"message", "blocked"}`` · غير كده ``None``."""
        PermissionService.require(f"{self.PERM}.view")
        v = self._clean(data)
        if v["acquisition_kind"] != "cash":
            return None
        f = self._funds(v)
        if not f["short"]:
            return None
        return {"message": self._funds_message(v, f), "blocked": not self.can_overdraw()}

    def warnings(self, data: dict[str, Any], asset_id: int | None = None) -> list[str]:
        """تحذيرات مابتمنعش الترحيل: مسلسل متكرر · العمر غير الافتراضي · الأصول «المتسجّلة» أكتر من رصيد الحساب."""
        PermissionService.require(f"{self.PERM}.view")
        v = self._clean(data)
        out: list[str] = []
        if v["serial_no"]:
            dup = self.repository.serial_owner(v["serial_no"], exclude_id=asset_id)
            if dup is not None:
                out.append(f"الرقم المسلسل «{v['serial_no']}» متسجّل على الأصل {dup['code']} «{dup['name_ar']}».")
        cat = v["category"]
        if Decimal(v["life_years"]) != Decimal(cat["default_life_years"]):
            out.append(f"العمر الافتراضي لفئة «{cat['name_ar']}» {Decimal(cat['default_life_years']).normalize():f} "
                       f"سنة — والأصل ده {Decimal(v['life_years']).normalize():f}.")
        if v["acquisition_kind"] == "opening" and v["opening_registered"]:
            out += self.registered_check(v["category_id"], extra_cost=v["cost"], extra_accum=v["opening_accum"],
                                         asset_id=asset_id)
        return out

    def registered_check(self, category_id: int, extra_cost: Decimal = ZERO, extra_accum: Decimal = ZERO,
                         asset_id: int | None = None) -> list[str]:
        """مقارنة الأصول القديمة «المتسجّلة في الأرصدة الافتتاحية» في الفئة برصيد حسابها ومجمعها في قيد الأرصدة
        الافتتاحية — الفرق ← تنبيه (القرار: «البرنامج يقارن مجموع أصول كل فئة برصيد حسابها»)."""
        PermissionService.require(f"{self.PERM}.view")
        cat = self.repository.category(int(category_id))
        if cat is None:
            return []
        totals = self.repository.registered_totals(int(category_id))
        cost = Decimal(totals["cost"]) + Decimal(extra_cost)
        accum = Decimal(totals["accum"]) + Decimal(extra_accum)
        if asset_id is not None:
            row = self.repository.get_asset(int(asset_id))
            if row and row["status"] == "posted" and row["opening_registered"]:
                cost -= Decimal(row["cost"])
                accum -= Decimal(row["opening_accum"])
        out: list[str] = []
        balance = self.repository.opening_balance(int(cat["asset_account_id"]))
        if cost != balance:
            out.append(f"أصول «{cat['name_ar']}» المتسجّلة في الأرصدة الافتتاحية تكلفتها {fmt(cost)} — ورصيد "
                       f"«{cat['asset_account_code']} {cat['asset_account_name']}» في الأرصدة الافتتاحية "
                       f"{fmt(balance)} (فرق {fmt(cost - balance)}).")
        accum_balance = -self.repository.opening_balance(int(cat["accum_account_id"]))
        if accum != accum_balance:
            out.append(f"ومجمعها {fmt(accum)} — ورصيد «{cat['accum_account_code']} {cat['accum_account_name']}» "
                       f"{fmt(accum_balance)} (فرق {fmt(accum - accum_balance)}).")
        return out

    # ---- مساعدات الكتابة ----------------------------------------------------------
    def _lock(self, tx: Executor, asset_id: int, expected_version: int | None, *, draft_only: bool = False,
              posted_only: bool = False) -> dict[str, Any]:
        before = self.repository.get_asset(int(asset_id), ex=tx, for_update=True)
        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=asset_id)
        if before is None:
            raise BusinessError("الأصل ده مش موجود (ممكن يكون اتمسح).")
        if before["year_status"] == "closed" and not posted_only:
            raise BusinessError(f"السنة المالية {before['year_code']} مقفولة — الأصل ده مايتعدّلش.")
        if draft_only and before["status"] != "draft":
            raise BusinessError(f"الأصل {before['code']} مرحّل — الغي ترحيله الأول عشان تعدّل بياناته المالية.")
        if posted_only and before["status"] != "posted":
            raise BusinessError(f"الأصل {before['code']} مش مرحّل.")
        return before

    def _record(self, tx: Executor, action: str, asset_id: int, before: dict | None, after: dict | None) -> None:
        row = after or before or {}
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=asset_id, entity_label=ENTITY_LABEL,
                          record_label=f"{row.get('code') or ''} — {row.get('name_ar') or ''} — "
                                       f"{fmt(Decimal(row.get('cost') or 0))}",
                          before=before, after=after)

    @staticmethod
    def record_data(rec: dict[str, Any]) -> dict[str, Any]:
        """بيانات أصل محفوظ بشكل ``save_draft`` (للترحيل والتحذيرات من غير تعديل)."""
        data = {k: rec.get(k) for k in (*FIELDS, *ADMIN_FIELDS)}
        data["has_vat"] = rec.get("tax_code_id") is not None
        return data

    def _post(self, tx: Executor, asset_id: int, before: dict[str, Any],
              expected_version: int | None = None) -> dict[str, Any]:
        """شروط الترحيل ← قفل الخزنة / البنك وفحص الرصيد (النقدي) ← الحالة مرحّل (القاعدة بتصرف الرقم) ← القيد."""
        v = self._clean(self.record_data(before), ex=tx)
        if v["acquisition_kind"] == "cash":
            source_id = v["treasury_id"] or v["bank_account_id"]
            if self.repository.lock_source(v["source_kind"], int(source_id), tx) is None:
                raise BusinessError("الخزنة / الحساب البنكي مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
            funds = self._funds(v, ex=tx)                      # جوه القفل: آخر رصيد مرحّل
            if funds["short"] and not self.can_overdraw():
                raise BusinessError(self._funds_message(v, funds) + " مالكش صلاحية «من غير رصيد» على الأصول.")
        updated = self.repository.set_status(asset_id, "posted", SESSION.user_id, ex=tx,
                                             expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=asset_id)
        after = self.repository.get_asset(asset_id, ex=tx)
        if not (v["acquisition_kind"] == "opening" and v["opening_registered"]):
            self.posting.post_document(tx, doc_type=DOC_TYPE, source_id=asset_id, source_no=after["entry_no"],
                                       entry_date=after["entry_date"],
                                       description=f"إضافة أصل ثابت {after['code']} — {after['name_ar']}",
                                       reference=after["invoice_ref"], lines=self._posting_lines(v))
        self._record(tx, "post", asset_id, before, after)
        return after

    # ---- حفظ مسودة / ترحيل / إلغاء ترحيل / مسح -------------------------------------
    def save_draft(self, asset_id: int | None, data: dict[str, Any], expected_version: int | None = None,
                   post: bool = False) -> int:
        """يحفظ المسودة (ولو ``post`` يرحّلها في نفس الـ transaction — يا الاتنين يا ولا حاجة)."""
        PermissionService.require(f"{self.PERM}.create" if asset_id is None else f"{self.PERM}.edit")
        PermissionService.require(f"{self.PERM}.save")
        if post:
            PermissionService.require(f"{self.PERM}.post")
        clean = self._clean(data)
        try:
            with self.db.atomic() as tx:
                before = None
                if asset_id is not None:
                    before = self._lock(tx, int(asset_id), expected_version, draft_only=True)
                if post and clean["acquisition_kind"] == "cash":
                    # قفل الخزنة / البنك **قبل** أي كتابة (تريجر الحفظ بياخد عليها FOR SHARE — زي المصروفات).
                    self.repository.lock_source(clean["source_kind"],
                                                int(clean["treasury_id"] or clean["bank_account_id"]), tx)
                if asset_id is None:
                    asset_id = self.repository.insert_asset({**clean, "user_id": SESSION.user_id}, ex=tx)
                else:
                    updated = self.repository.update_asset(int(asset_id), clean, ex=tx,
                                                           expected_version=expected_version)
                    self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=asset_id)
                after = self.repository.get_asset(int(asset_id), ex=tx)
                self._record(tx, "create" if before is None else "update", int(asset_id), before, after)
                if post:
                    self._post(tx, int(asset_id), after)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return int(asset_id)

    def save_admin(self, asset_id: int, data: dict[str, Any], expected_version: int | None = None) -> None:
        """البيانات الإدارية لأصل **مرحّل** (المسؤول · المكان · المسلسل · الفاتورة · الملاحظات · إيقاف الإهلاك) —
        بصلاحية «تعديل بعد الترحيل» (رد المستخدم)."""
        PermissionService.require(f"{self.PERM}.edit_posted")
        clean = self._admin(data)
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(asset_id), expected_version, posted_only=True)
                updated = self.repository.update_admin(int(asset_id), clean, ex=tx, expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=asset_id)
                after = self.repository.get_asset(int(asset_id), ex=tx)
                self._record(tx, "update", int(asset_id), before, after)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def post(self, asset_id: int, expected_version: int | None = None) -> str:
        """ترحيل مسودة محفوظة ← بيرجّع رقم القيد."""
        PermissionService.require(f"{self.PERM}.post")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(asset_id), expected_version, draft_only=True)
                after = self._post(tx, int(asset_id), before, expected_version)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return after["entry_no"]

    def unpost(self, asset_id: int, expected_version: int | None = None) -> None:
        """إلغاء الترحيل (بالصلاحية بس): القيد بيتمسح والأصل بيرجع مسودة برقم قيده.
        **ممنوع لو عليه إهلاك مرحّل** (البند «الإهلاك» — والقاعدة بتمنع كمان: 0063)."""
        PermissionService.require(f"{self.PERM}.unpost")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(asset_id), expected_version, posted_only=True)
                if before["year_status"] == "closed":
                    raise BusinessError(f"السنة المالية {before['year_code']} مقفولة — ترحيل الأصل مايتلغيش.")
                sold = self.repository.disposal_doc(int(asset_id), ex=tx)        # بيع / استبعاد (0064)
                if sold is not None:
                    word = "استبعاد" if sold["kind"] == "scrap" else "بيع"
                    raise BusinessError(f"الأصل {before['code']} في مستند {word} {sold['doc_no']} "
                                        f"({'مرحّل' if sold['status'] == 'posted' else 'مسودة'}) — ترحيله مايتلغيش. "
                                        + ("الغي ترحيل البيع الأول." if sold["status"] == "posted"
                                           else "شيله من المستند الأول."))
                last = self.depreciation.last_posted_period(int(asset_id), ex=tx)
                if last is not None:
                    raise BusinessError(f"الأصل {before['code']} عليه إهلاك مرحّل لحد "
                                        f"{_MONTHS[last.month - 1]} {last.year} — ترحيله مايتلغيش. الغي ترحيل شهور "
                                        "الإهلاك الأول من شاشة «📉 الإهلاك» (من الآخر للأول).")
                self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=int(asset_id))
                updated = self.repository.set_status(int(asset_id), "draft", None, ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=asset_id)
                after = self.repository.get_asset(int(asset_id), ex=tx)
                self._record(tx, "unpost", int(asset_id), before, after)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def delete_asset(self, asset_id: int, expected_version: int | None = None) -> None:
        PermissionService.require(f"{self.PERM}.delete")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(asset_id), expected_version, draft_only=True)
                if before["entry_no"]:
                    raise BusinessError(f"الأصل {before['code']} خد رقم قيد {before['entry_no']} قبل كده — "
                                        "مايتمسحش عشان الأرقام ماتعملش فجوة (عدّله ورحّله تاني).")
                deleted = self.repository.delete_asset(int(asset_id), ex=tx, expected_version=expected_version)
                self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=asset_id)
                self._record(tx, "delete", int(asset_id), before, None)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def entry_for(self, asset_id: int) -> dict[str, Any] | None:
        """قيد إضافة الأصل المرحّل بسطوره (لمعاينة القيد في الشاشة)."""
        PermissionService.require(f"{self.PERM}.view")
        return self.posting.entry_for(DOC_TYPE, int(asset_id))
