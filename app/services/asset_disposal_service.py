"""«بيع / استبعاد الأصول» — المرحلة 10ب البند التالت، النموذج 1 «شاشة لوحدها بشكل الفاتورة» (قرارات المستخدم 2026-12-09).

* **المستند**: النوع (💵 بيع نقدي من خزنة / بنك · 🧾 بيع آجل على عميل · 🗑 استبعاد / تكهين بالسبب) + التاريخ + ض.ق.م
  (تشيك بوكس — كود ضريبة إضافة للمبيعات) + **كذا أصل** (كل أصل بسعره — **مفيش بيع جزئي**). الأصل في مستند واحد بس.
* **الإهلاك لحد البيع** (``compute``): **شهر البيع كامل** + الشهور اللي لسه مااترحّلتش للأصل (المتأخرة) — كلها بالترتيب
  من الصف الجاي في جدول الأصل (زي «📉 الإهلاك») · **اختيارية** بالتشيك بوكس ``catch_up`` (لو اتشالت: المجمع = لحد آخر
  شهر مترحّل ومفيش إهلاك في المستند) · الموقوف مؤقتاً مالوش إهلاك · **البيع بتاريخ قبل آخر شهر اترحّل للأصل ممنوع**.
* «💾 حفظ مسودة» = الأرقام بتتحسب وتتحفظ برقم ``DSP-2026-00001`` · «✔ ترحيل» = **قيد واحد** (جزء الإهلاك + جزء البيع)
  + سطور «إهلاك لحد البيع» في سطور الإهلاك (فـ«📉 الإهلاك» مابيحسبهاش تاني) + الأصل بيخرج من الإهلاك + مسودة الإهلاك
  اللي فيها الأصل بتتعلّم «الأرقام اتغيّرت» — ولو حاجة اتغيّرت بعد حفظ المسودة (إهلاك اترحّل من جهاز تاني …) الترحيل
  **بيرفض** («الأرقام اتغيّرت — دوس إعادة حساب») · «↩ إلغاء الترحيل» بالصلاحية (الأصول بترجع «في الخدمة») · المسودة
  بتتمسح ورقمها بيرجع.
* البيع الآجل: حد ائتمان العميل جوه قفل صفه وبصلاحية «تجاوز حد الائتمان» · البيع بخسارة عادي (الشاشة بتأكّد بس).
* كله **جوه advisory lock «الإهلاك» + قفل الأصول ``FOR UPDATE``** في نفس الـ transaction · row_version · ``sec.audit_log``.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.asset_disposal_repository import LINE_FIELDS, STATUSES, AssetDisposalRepository
from app.repositories.voucher_repository import VoucherRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.depreciation_service import asset_rows, month_name, month_start
from app.services.errors import BusinessError
from app.services.fixed_asset_service import add_months
from app.services.journal_service import parse_money
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService

ZERO = Decimal("0")
CENT = Decimal("0.01")
PAGE_SIZE = 50
DOC_TYPE = "asset_disposal"
ENTITY, ENTITY_LABEL = "acc.asset_disposals", "بيع / استبعاد أصول ثابتة"
KINDS = ("cash", "credit", "scrap")
KIND_NAMES = {"cash": "💵 بيع نقدي", "credit": "🧾 بيع آجل", "scrap": "🗑 استبعاد / تكهين"}
SOURCE_KINDS = ("treasury", "bank")
REASONS = ("تالف — مايتصلحش", "مفقود / سرقة", "تقادم — مابقاش بيتستخدم", "أخرى")
STALE = "الأرقام اتغيّرت بعد حفظ المسودة ({why}) — دوس «🔄 إعادة حساب» قبل الترحيل."
# مفاتيح المقارنة بين المحفوظ والمحسوب من جديد (الأرقام اتغيّرت؟).
_KEY = ("asset_id", "category_id", "asset_account_id", "accum_account_id", "expense_account_id", "cost",
        "accum_before", "depr_from", "depr_to", "depr_months", "depr_amount", "price", "vat_amount")


def fmt(amount: Any) -> str:
    return f"{Decimal(amount or 0):,.2f}"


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


def _id(value: Any) -> int | None:
    return int(value) if value not in (None, "", 0) else None


def _months(first: dt.date, last: dt.date) -> list[dt.date]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = add_months(m, 1)
    return out


def _key(line: dict[str, Any]) -> tuple:
    out = []
    for k in _KEY:
        v = line.get(k)
        if k.endswith("_id"):
            v = int(v) if v is not None else None
        elif k in ("cost", "accum_before", "depr_amount", "price", "vat_amount"):
            v = Decimal(v or 0)
        elif k == "depr_months":
            v = int(v or 0)
        out.append(v)
    return tuple(out)


def doc_label(doc: dict[str, Any]) -> str:
    word = "استبعاد" if doc.get("kind") == "scrap" else "بيع"
    return f"مستند {word} {doc.get('doc_no') or ''}".strip()


class AssetDisposalService:
    PERM = "acc.asset_disposals"

    def __init__(self, db: Database | None = None, repository: AssetDisposalRepository | None = None,
                 audit: AuditService | None = None, posting: PostingService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or AssetDisposalRepository(self.db)
        self.cash = VoucherRepository(self.db)                 # الخزن · البنوك · أسماء الحسابات
        self.audit = audit or AuditService(self.db)
        self.posting = posting or PostingService(self.db)
        self.guard = ConcurrencyGuard(self.db)

    @classmethod
    def can_over_credit(cls) -> bool:
        return SESSION.can(f"{cls.PERM}.over_credit")

    # ---- قراية للشاشة --------------------------------------------------------------
    def choices(self, disposal_id: int | None = None) -> dict[str, Any]:
        """الخزائن والبنوك بالعملة الأساسية · كود ض.ق.م · الأسباب · الأصول المتاحة."""
        PermissionService.require(f"{self.PERM}.view")
        return {"treasuries": [t for t in self.cash.treasury_choices() if t["is_base_currency"] and t["is_active"]],
                "banks": [b for b in self.cash.bank_account_choices() if b["is_base_currency"] and b["is_active"]],
                "vat": self.repository.vat_code(), "reasons": REASONS,
                "assets": self.available_assets(disposal_id)}

    def customers(self, customer_id: int | None = None) -> list[dict[str, Any]]:
        """عميل البيع الآجل: كلهم (وقت البحث بس) أو واحد."""
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.customer_choices(customer_id=customer_id)

    def available_assets(self, disposal_id: int | None = None) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.available_assets(disposal_id)

    def list_docs(self, date_from: dt.date | None = None, date_to: dt.date | None = None, status: str = "all",
                  keyword: str = "", kind: str | None = None, page: int = 1,
                  page_size: int | None = PAGE_SIZE) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        status = status if status in STATUSES else "all"
        offset = (max(1, int(page)) - 1) * page_size if page_size else 0
        return self.repository.list_docs(date_from, date_to, status, keyword.strip(), kind, limit=page_size,
                                         offset=offset)

    def count_docs(self, date_from: dt.date | None = None, date_to: dt.date | None = None, status: str = "all",
                   keyword: str = "", kind: str | None = None) -> int:
        PermissionService.require(f"{self.PERM}.view")
        status = status if status in STATUSES else "all"
        return self.repository.count_docs(date_from, date_to, status, keyword.strip(), kind)

    def get_doc(self, disposal_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        row = self.repository.get_doc(int(disposal_id))
        if row is not None:
            row["lines"] = self.repository.lines(int(disposal_id))
            row["has_vat"] = row["tax_code_id"] is not None
        return row

    def latest_id(self) -> int | None:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.latest_id()

    def customer_info(self, customer_id: int | None) -> dict[str, Any] | None:
        if not customer_id:
            return None
        c = self.repository.customer(int(customer_id))
        if c is None:
            return None
        return {"balance": self.repository.customer_balance(int(customer_id)),
                "limit": Decimal(c["credit_limit"] or 0), "name": c["name_ar"], "code": c["code"]}

    @staticmethod
    def record_data(doc: dict[str, Any]) -> dict[str, Any]:
        """مستند محفوظ بشكل ``save_draft`` (لإعادة الحساب والترحيل)."""
        return {"kind": doc["kind"], "disposal_date": doc["disposal_date"], "source_kind": doc["source_kind"],
                "treasury_id": doc["treasury_id"], "bank_account_id": doc["bank_account_id"],
                "customer_id": doc["customer_id"], "reason": doc["reason"], "has_vat": doc["tax_code_id"] is not None,
                "tax_code_id": doc["tax_code_id"], "catch_up": doc["catch_up"], "description": doc["description"],
                "lines": [{"asset_id": ln["asset_id"], "price": ln["price"]} for ln in doc.get("lines") or []]}

    # ---- التحقق --------------------------------------------------------------
    def _clean(self, data: dict[str, Any], ex: Executor | None = None, strict: bool = True) -> dict[str, Any]:
        """بيانات المستند نضيفة (نفس شروط القاعدة بالعربي) — من غير حساب الأصول.

        ``strict=False`` (الشاشة وانت بتكتب): مشاكل البيانات بتتجمّع في ``problems`` بدل ما ترفع خطأ، عشان أرقام الأصول
        تفضل ظاهرة."""
        problems: list[str] = []
        try:
            return self._clean_strict(data, ex, problems if not strict else None)
        except BusinessError as exc:
            if strict:
                raise
            problems.append(str(exc))
            # البيانات ناقصة (العميل لسه مااتختارش …): الأرقام بتتحسب برضه — والضريبة من الكود الافتراضي.
            kind = data.get("kind") if data.get("kind") in KINDS else "cash"
            out = {**self._clean_strict({**data, "kind": "scrap", "reason": "-", "lines": []}, ex, problems),
                   "kind": kind, "lines": self._lines(data, kind, problems), "problems": problems}
            vat = self.repository.vat_code(ex=ex) if kind != "scrap" and data.get("has_vat") else None
            if vat is not None:
                out.update(tax_code_id=int(vat["id"]), vat_rate=Decimal(vat["rate"]))
            return out

    def _lines(self, data: dict[str, Any], kind: Any, problems: list[str] | None) -> list[dict[str, Any]]:
        seen: set[int] = set()
        out = []
        for raw in data.get("lines") or []:
            aid = _id(raw.get("asset_id"))
            if aid is None:
                continue
            if aid in seen:
                raise BusinessError("الأصل موجود في المستند مرتين.")
            seen.add(aid)
            try:
                price = ZERO if kind == "scrap" else parse_money(raw.get("price"), "سعر البيع")
            except BusinessError as exc:
                if problems is None:
                    raise
                problems.append(str(exc))
                price = ZERO
            out.append({"asset_id": aid, "price": price})
        return out

    def _clean_strict(self, data: dict[str, Any], ex: Executor | None,
                      problems: list[str] | None) -> dict[str, Any]:
        kind = data.get("kind") or "cash"
        if kind not in KINDS:
            raise BusinessError("اختار النوع (بيع نقدي · بيع آجل · استبعاد).")
        day = data.get("disposal_date")
        if isinstance(day, dt.datetime):
            day = day.date()
        if not isinstance(day, dt.date):
            raise BusinessError("«التاريخ» مطلوب.")
        out: dict[str, Any] = {"kind": kind, "disposal_date": day, "source_kind": None, "treasury_id": None,
                               "bank_account_id": None, "customer_id": None, "reason": None, "tax_code_id": None,
                               "vat_rate": ZERO, "catch_up": bool(data.get("catch_up", True)),
                               "description": _text(data.get("description"), "البيان", 300)}
        if kind == "cash":
            source_kind = data.get("source_kind") or "treasury"
            if source_kind not in SOURCE_KINDS:
                raise BusinessError("اختار خزنة أو بنك.")
            sid = _id(data.get("treasury_id") if source_kind == "treasury" else data.get("bank_account_id"))
            rows = self.cash.treasury_choices(ex=ex) if source_kind == "treasury" else self.cash.bank_account_choices(ex=ex)
            source = next((r for r in rows if sid and r["id"] == sid), None)
            if source is None:
                raise BusinessError("اختار الخزنة." if source_kind == "treasury" else "اختار الحساب البنكي.")
            if not source["is_base_currency"]:
                raise BusinessError(f"«{source.get('name_ar') or source.get('bank_name')}» بعملة "
                                    f"{source['currency_code']} — الأصل بيتباع بالعملة الأساسية بس.")
            out.update(source_kind=source_kind, treasury_id=sid if source_kind == "treasury" else None,
                       bank_account_id=sid if source_kind == "bank" else None,
                       source_name=source.get("name_ar") or f"{source.get('bank_name')} — {source.get('code')}")
        elif kind == "credit":
            customer_id = _id(data.get("customer_id"))
            if customer_id is None:
                raise BusinessError("اختار العميل (البيع الآجل).")
            c = self.repository.customer(customer_id, ex=ex)
            if c is None:
                raise BusinessError("العميل مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
            if c["is_system"]:
                raise BusinessError(f"«{c['name_ar']}» عميل نقدي — البيع الآجل لازم على عميل باسمه.")
            out.update(customer_id=customer_id, customer_name=c["name_ar"])
        else:
            reason = _text(data.get("reason"), "السبب", 200)
            if not reason:
                raise BusinessError("اختار سبب الاستبعاد.")
            out["reason"] = reason
        if kind != "scrap" and data.get("has_vat"):
            tax_id = _id(data.get("tax_code_id"))
            tax = self.repository.tax_code(tax_id, ex=ex) if tax_id else self.repository.vat_code(ex=ex)
            if tax is None:
                raise BusinessError("مفيش كود «ضريبة قيمة مضافة» نشط للمبيعات — راجع شاشة «أكواد الضريبة».")
            out["tax_code_id"] = int(tax["id"])
            out["vat_rate"] = Decimal(tax["rate"])
        out["lines"] = self._lines(data, kind, problems)
        out["problems"] = problems or []
        return out

    # ---- الحساب -------------------------------------------------------------------
    def compute(self, v: dict[str, Any], *, ex: Executor | None = None) -> dict[str, Any]:
        """أرقام كل أصل: المجمع قبل · الإهلاك لحد البيع (الشهور) · المجمع عند البيع · الدفترية · السعر · الضريبة ·
        المكسب / الخسارة + ``errors`` (بتمنع الترحيل) + ``depr`` (سطور الإهلاك اللي هتتسجّل)."""
        sale = month_start(v["disposal_date"])
        ids = [ln["asset_id"] for ln in v["lines"]]
        assets = self.repository.assets(ids, ex=ex) if ids else {}
        posted = self.repository.posted_depreciation(ids, ex=ex) if ids else {}
        first_year = self.repository.first_year_start(ex=ex)
        rate = Decimal(v.get("vat_rate") or 0)
        out_lines: list[dict[str, Any]] = []
        depr_lines: list[dict[str, Any]] = []
        errors: list[str] = []
        for n, raw in enumerate(v["lines"], start=1):
            a = assets.get(int(raw["asset_id"]))
            if a is None:
                errors.append("فيه أصل اتمسح من السجل — دوس «تحديث».")
                continue
            done = posted.get(int(a["id"])) or {}
            used = Decimal(done.get("used") or 0)
            accum_before = Decimal(a["opening_accum"]) + used
            cost = Decimal(a["cost"])
            line: dict[str, Any] = {
                "line_no": n, "asset_id": int(a["id"]), "code": a["code"], "name_ar": a["name_ar"], "seq": a["seq"],
                "category_id": int(a["category_id"]), "category_name": a["category_name"],
                "asset_account_id": int(a["asset_account_id"]), "accum_account_id": int(a["accum_account_id"]),
                "expense_account_id": int(a["expense_account_id"]), "cost": cost, "accum_before": accum_before,
                "depr_from": None, "depr_to": None, "depr_months": 0, "depr_amount": ZERO, "rows": [],
                "note": "", "error": "", "last_period": done.get("last_period")}
            if a["status"] != "posted":
                line["error"] = "الأصل مش مرحّل («في الخدمة» بس بيتباع)."
            elif a["disposal_id"] is not None and int(a["disposal_id"]) != int(v.get("id") or 0):
                line["error"] = f"الأصل في مستند تاني {a['disposal_no']}."
            elif v["disposal_date"] < a["purchase_date"]:
                line["error"] = f"الأصل اتشرى {a['purchase_date']:%d/%m/%Y} — بعد تاريخ المستند."
            elif done.get("last_period") is not None and done["last_period"] > sale:
                last = done["last_period"]
                line["error"] = (f"اترحّل له إهلاك لحد {month_name(last)} — بعد تاريخ {v['disposal_date']:%d/%m/%Y}. "
                                 f"الغي ترحيل إهلاك {month_name(last)} الأول.")
            else:
                self._catch_up(a, done, sale, first_year, bool(v["catch_up"]), line)
            for row in line["rows"]:
                depr_lines.append({"asset_id": line["asset_id"], "category_id": line["category_id"],
                                   "period": row["period"], "kind": "depr", "row_no": row["row_no"],
                                   "amount": row["amount"], "expense_account_id": line["expense_account_id"],
                                   "accum_account_id": line["accum_account_id"]})
            line["accum_total"] = accum_before + line["depr_amount"]
            line["book_value"] = cost - line["accum_total"]
            price = ZERO if v["kind"] == "scrap" else Decimal(raw["price"] or 0)
            line["price"] = price
            line["vat_amount"] = _money2(price * rate / 100)
            line["gain_loss"] = price - line["book_value"]
            if line["error"]:
                errors.append(f"{a['code']}: {line['error']}")
            elif v["kind"] != "scrap" and price <= 0:
                errors.append(f"{a['code']}: اكتب سعر البيع.")
            out_lines.append(line)
        total = {k: sum((Decimal(ln[k]) for ln in out_lines), ZERO)
                 for k in ("cost", "depr_amount", "accum_total", "book_value", "price", "vat_amount")}
        gain = sum((ln["gain_loss"] for ln in out_lines if ln["gain_loss"] > 0), ZERO)
        loss = sum((-ln["gain_loss"] for ln in out_lines if ln["gain_loss"] < 0), ZERO)
        totals = {"asset_count": len(out_lines), "total_cost": total["cost"], "total_depr": total["depr_amount"],
                  "total_accum": total["accum_total"], "total_book": total["book_value"],
                  "total_price": total["price"], "vat_amount": total["vat_amount"],
                  "total_amount": total["price"] + total["vat_amount"], "gain_amount": gain, "loss_amount": loss}
        return {"lines": out_lines, "depr": depr_lines, "totals": totals, "errors": errors, "sale_period": sale}

    @staticmethod
    def _catch_up(a: dict[str, Any], done: dict[str, Any], sale: dt.date, first_year: dt.date | None,
                  catch_up: bool, line: dict[str, Any]) -> None:
        """الإهلاك لحد البيع للأصل: من الصف الجاي في جدوله لكل شهر لسه مااتغطّاش لحد شهر البيع (كامل)."""
        rows = asset_rows(a, first_year)
        next_row = int(done["last_row"]) + 1 if done.get("last_row") is not None else 0
        last = done.get("last_period")
        if a["depreciation_frozen"]:
            line["note"] = "⏸ الإهلاك موقوف مؤقتاً — مفيش إهلاك لحد البيع"
            return
        if next_row >= len(rows):
            line["note"] = "اتهلك بالكامل — القيمة الدفترية = الخردة"
            return
        first = rows[0]["period"]
        if first > sale:
            line["note"] = f"بداية الإهلاك {month_name(first)} — بعد شهر البيع (مفيش إهلاك)"
            return
        if last is not None and last == sale:
            line["note"] = f"إهلاك {month_name(sale)} (شهر البيع) اترحّل قبل كده"
            return
        if not catch_up:
            line["note"] = ("المجمع لحد آخر شهر اترحّل" + (f" ({month_name(last)})" if last else "")
                            + " — من غير إهلاك لحد البيع (التشيك بوكس متشال)")
            return
        seen = set(done.get("periods") or [])
        todo = [m for m in _months(first, sale) if m not in seen]
        out = []
        for m, row in zip(todo, rows[next_row:]):
            out.append({"period": m, "row_no": next_row, "amount": Decimal(row["amount"]),
                        "late": m < sale})
            next_row += 1
        if not out:
            return
        line["rows"] = out
        line["depr_from"], line["depr_to"] = out[0]["period"], out[-1]["period"]
        line["depr_months"] = len(out)
        line["depr_amount"] = sum((r["amount"] for r in out), ZERO)
        late = sum(1 for r in out if r["late"])
        if late:
            line["note"] = f"⚠ {late} شهر إهلاك لسه مااترحّلوش — بيتحسبوا مع البيع"

    def _posting_lines(self, v: dict[str, Any], calc: dict[str, Any]) -> list[PostingLine]:
        """قيد واحد: (الإهلاك لحد البيع) مدين مصروف الفئة / دائن مجمعها + (البيع) مدين النقدية أو العميل · مدين المجمع
        كله · مدين الخسارة / دائن الأصل بالتكلفة · دائن ض.ق.م · دائن المكسب."""
        lines: list[PostingLine] = []
        for ln in calc["lines"]:
            if ln["depr_amount"] > 0:
                lines.append(PostingLine("depr_expense", ln["depr_amount"], account_id=ln["expense_account_id"]))
                lines.append(PostingLine("depr_accum", ln["depr_amount"], account_id=ln["accum_account_id"]))
        t = calc["totals"]
        if t["total_amount"] > 0:
            if v["kind"] == "credit":
                lines.append(PostingLine("receivable", t["total_amount"], party=("customer", int(v["customer_id"]))))
            elif v["source_kind"] == "treasury":
                lines.append(PostingLine("cash", t["total_amount"], treasury_id=int(v["treasury_id"])))
            else:
                lines.append(PostingLine("bank", t["total_amount"], bank_account_id=int(v["bank_account_id"])))
        for ln in calc["lines"]:
            lines.append(PostingLine("accum", ln["accum_total"], account_id=ln["accum_account_id"]))
        if t["loss_amount"] > 0:
            lines.append(PostingLine("loss", t["loss_amount"]))
        for ln in calc["lines"]:
            lines.append(PostingLine("asset", ln["cost"], account_id=ln["asset_account_id"]))
        if t["vat_amount"] > 0:
            lines.append(PostingLine("vat", t["vat_amount"], tax_code_id=v["tax_code_id"]))
        if t["gain_amount"] > 0:
            lines.append(PostingLine("gain", t["gain_amount"]))
        return lines

    def _named(self, built: list[dict[str, Any]]) -> list[dict[str, Any]]:
        names = self.cash.accounts([ln["account_id"] for ln in built])
        return [{"account_code": names[ln["account_id"]]["code"], "account_name": names[ln["account_id"]]["name_ar"],
                 "debit": ln["debit"], "credit": ln["credit"], "role": ln["role"],
                 "section": "الإهلاك لحد البيع" if ln["role"].startswith("depr_") else None}
                for ln in built]

    def state(self, data: dict[str, Any], disposal_id: int | None = None) -> dict[str, Any]:
        """كل اللي الشاشة محتاجاه وانت بتكتب: الأرقام · الإهلاك لحد البيع · القيد · «جاهز؟» · رصيد العميل."""
        PermissionService.require(f"{self.PERM}.view")
        v = self._clean(data, strict=False)
        v["id"] = disposal_id
        calc = self.compute(v)
        checks: list[tuple[str, str]] = [("no", p) for p in v["problems"]]
        if not v["lines"]:
            checks.append(("no", "ضيف أصل واحد على الأقل"))
        checks += [("no", e) for e in calc["errors"]]
        year = self.repository.year_of(v["disposal_date"])
        if year is None:
            checks.append(("no", f"مفيش سنة مالية فيها تاريخ {v['disposal_date']:%d/%m/%Y}."))
        elif year["status"] == "closed":
            checks.append(("no", f"السنة المالية {year['year_code']} مقفولة."))
        customer = None
        t = calc["totals"]
        if v["kind"] == "credit":
            customer = self.customer_info(v["customer_id"])
            if customer is not None:
                after = customer["balance"] + t["total_amount"]
                customer["after"] = after
                if customer["limit"] > 0 and after > customer["limit"]:
                    text = (f"حد ائتمان «{customer['name']}» {fmt(customer['limit'])} — الرصيد بعد البيع {fmt(after)}")
                    checks.append(("warn", text + " — هيعدّي بصلاحية «تجاوز حد الائتمان»") if self.can_over_credit()
                                  else ("no", text + " — محتاج صلاحية «تجاوز حد الائتمان»"))
        if t["loss_amount"] > 0:
            checks.append(("warn", f"فيه خسارة {fmt(t['loss_amount'])} — هتظهر في رسالة تأكيد"))
        if any(r["late"] for ln in calc["lines"] for r in ln["rows"]):
            checks.append(("info", "فيه شهور إهلاك متأخرة مااترحّلتش — بتتحسب مع البيع"))
        drafts = self.repository.draft_run_lines([ln["asset_id"] for ln in calc["lines"]]) if calc["lines"] else []
        if drafts:
            docs = sorted({d["doc_no"] for d in drafts})
            checks.append(("info", f"الأصل داخل في مسودة «📉 الإهلاك» {'، '.join(docs)} — مع الترحيل بيتشال منها "
                                   "وهي بتحتاج «🔄 إعادة حساب»"))
        entry: list[dict[str, Any]] = []
        if v["lines"] and not calc["errors"] and not v["problems"]:
            try:
                entry = self._named(self.posting.build(DOC_TYPE, self._posting_lines(v, calc)))
            except BusinessError as exc:
                checks.append(("no", f"القيد: {exc}"))
        if not any(c[0] == "no" for c in checks):
            checks.insert(0, ("ok", "جاهز للترحيل"))
        last = self.repository.last_posted_run()
        return {"clean": v, "calc": calc, "checks": checks, "entry": entry, "customer": customer,
                "ready": not any(c[0] == "no" for c in checks), "last_run": last,
                "exit_period": add_months(calc["sale_period"], 1)}

    def stale_message(self, doc: dict[str, Any]) -> str:
        """مسودة محفوظة: الأرقام اتغيّرت من ساعة الحفظ؟ ← الرسالة (أو "")."""
        if doc["status"] != "draft":
            return ""
        v = self._clean(self.record_data(doc))
        v["id"] = doc["id"]
        live = self.compute(v)
        if sorted(map(_key, live["lines"])) != sorted(map(_key, doc["lines"])):
            return STALE.format(why="إهلاك اترحّل أو أصل اتغيّر من ساعة الحفظ")
        return ""

    def entry_for(self, disposal_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        return self.posting.entry_for(DOC_TYPE, int(disposal_id))

    def posted_entry(self, disposal_id: int) -> list[dict[str, Any]]:
        entry = self.entry_for(disposal_id) or {}
        return [{"account_code": ln["account_code"], "account_name": ln["account_name"], "debit": ln["debit"],
                 "credit": ln["credit"], "role": None, "section": None} for ln in entry.get("lines") or []]

    def depreciation_of(self, disposal_id: int) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.depreciation_of(int(disposal_id))

    # ---- مساعدات الكتابة ---------------------------------------------------------------
    def _lock(self, tx: Executor, disposal_id: int, expected_version: int | None, *, draft_only: bool = False,
              posted_only: bool = False) -> dict[str, Any]:
        before = self.repository.get_doc(int(disposal_id), ex=tx, for_update=True)
        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=disposal_id)
        if before is None:
            raise BusinessError("المستند ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        label = doc_label(before)
        if before["year_status"] == "closed":
            raise BusinessError(f"السنة المالية {before['year_code']} مقفولة — {label} مايتغيّرش.")
        if draft_only and before["status"] != "draft":
            raise BusinessError(f"{label} مرحّل — الغي ترحيله الأول.")
        if posted_only and before["status"] != "posted":
            raise BusinessError(f"{label} مش مرحّل.")
        before["lines"] = self.repository.lines(int(disposal_id), ex=tx)
        return before

    def _snapshot(self, tx: Executor, disposal_id: int) -> dict[str, Any]:
        row = self.repository.get_doc(int(disposal_id), ex=tx)
        row["lines"] = self.repository.lines(int(disposal_id), ex=tx)
        return row

    def _record(self, tx: Executor, action: str, disposal_id: int, before: dict | None, after: dict | None,
                extra_lines: dict | None = None) -> None:
        row = after or before or {}
        strip = (lambda d: {k: v for k, v in d.items() if k != "lines"} if d else None)
        lines = {"acc.asset_disposal_lines": {"before": (before or {}).get("lines") or [],
                                              "after": (after or {}).get("lines") or []}}
        lines.update(extra_lines or {})
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=disposal_id, entity_label=ENTITY_LABEL,
                          record_label=f"{row.get('doc_no') or ''} — {KIND_NAMES.get(row.get('kind'), '')} — "
                                       f"{row.get('asset_count') or 0} أصل — {fmt(row.get('total_amount'))}",
                          before=strip(before), after=strip(after), lines=lines)

    @staticmethod
    def _row(v: dict[str, Any], calc: dict[str, Any]) -> dict[str, Any]:
        return {**{k: v[k] for k in ("disposal_date", "kind", "source_kind", "treasury_id", "bank_account_id",
                                     "customer_id", "reason", "tax_code_id", "catch_up", "description")},
                **calc["totals"]}

    def _write(self, tx: Executor, disposal_id: int | None, v: dict[str, Any],
               expected_version: int | None) -> tuple[int, dict[str, Any]]:
        """يحسب جوه قفل «الإهلاك» والأصول ويكتب المستند والسطور ← (id، الحساب)."""
        self.repository.lock_depreciation(tx)
        self.repository.lock_assets([ln["asset_id"] for ln in v["lines"]], tx)
        v["id"] = disposal_id
        calc = self.compute(v, ex=tx)
        row = self._row(v, calc)
        if disposal_id is None:
            disposal_id = self.repository.insert_doc(row, SESSION.user_id, ex=tx)
        else:
            updated = self.repository.update_doc(int(disposal_id), row, ex=tx, expected_version=expected_version)
            self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=disposal_id)
        self.repository.replace_lines(int(disposal_id), [{k: ln[k] for k in LINE_FIELDS} for ln in calc["lines"]],
                                      ex=tx)
        return int(disposal_id), calc

    # ---- حفظ مسودة / إعادة حساب / ترحيل / إلغاء ترحيل / مسح -------------------------------
    def save_draft(self, disposal_id: int | None, data: dict[str, Any], expected_version: int | None = None) -> int:
        """يحسب ويحفظ المسودة (الرقم من القاعدة مع أول حفظ) ← id المستند."""
        PermissionService.require(f"{self.PERM}.create" if disposal_id is None else f"{self.PERM}.edit")
        PermissionService.require(f"{self.PERM}.save")
        v = self._clean(data)
        if not v["lines"]:
            raise BusinessError("ضيف أصل واحد على الأقل.")
        try:
            with self.db.atomic() as tx:
                before = None
                if disposal_id is not None:
                    before = self._lock(tx, int(disposal_id), expected_version, draft_only=True)
                disposal_id, _calc = self._write(tx, disposal_id, v, expected_version)
                self._record(tx, "create" if before is None else "update", disposal_id, before,
                             self._snapshot(tx, disposal_id))
        except psycopg.errors.UniqueViolation as exc:
            raise BusinessError("أصل من الأصول اتحط في مستند بيع / استبعاد تاني من جهاز تاني في نفس اللحظة — "
                                "دوس «تحديث».") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return int(disposal_id)

    def recalculate(self, disposal_id: int, expected_version: int | None = None) -> None:
        """إعادة حساب المسودة (إهلاك اترحّل أو أصل اتغيّر من ساعة الحفظ) بنفس الأسعار."""
        PermissionService.require(f"{self.PERM}.save")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(disposal_id), expected_version, draft_only=True)
                v = self._clean(self.record_data(before), ex=tx)
                self._write(tx, int(disposal_id), v, expected_version)
                self._record(tx, "update", int(disposal_id), before, self._snapshot(tx, int(disposal_id)))
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def _check_credit(self, tx: Executor, v: dict[str, Any], amount: Decimal) -> None:
        """حد الائتمان جوه قفل صف العميل (جهازين بيبيعوا لنفس العميل بيتصفّوا ورا بعض)."""
        customer = self.repository.customer(int(v["customer_id"]), ex=tx, for_update=True)
        if customer is None:
            raise BusinessError("العميل مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        limit = Decimal(customer["credit_limit"] or 0)
        if limit <= 0 or self.can_over_credit():
            return
        bal = self.repository.customer_balance(int(v["customer_id"]), ex=tx)
        if bal + amount > limit:
            raise BusinessError(f"حد ائتمان العميل «{customer['name_ar']}» {fmt(limit)} — رصيده {fmt(bal)} + البيع "
                                f"{fmt(amount)} = {fmt(bal + amount)} — الترحيل محتاج صلاحية «تجاوز حد الائتمان».")

    def post(self, disposal_id: int, expected_version: int | None = None) -> str:
        """ترحيل المسودة: يحسب من جديد جوه القفل (اتغيّر ← «الأرقام اتغيّرت») ← يشيل الأصول من مسودة الإهلاك ←
        مرحّل ← سطور إهلاك البيع ← القيد الواحد ← رقم المستند."""
        PermissionService.require(f"{self.PERM}.post")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_depreciation(tx)
                before = self._lock(tx, int(disposal_id), expected_version, draft_only=True)
                v = self._clean(self.record_data(before), ex=tx)
                v["id"] = int(disposal_id)
                ids = [ln["asset_id"] for ln in v["lines"]]
                if not ids:
                    raise BusinessError(f"{doc_label(before)} مافيهوش أصول.")
                self.repository.lock_assets(ids, tx)
                calc = self.compute(v, ex=tx)
                if calc["errors"]:
                    raise BusinessError(calc["errors"][0])
                if sorted(map(_key, calc["lines"])) != sorted(map(_key, before["lines"])):
                    raise BusinessError(STALE.format(why="إهلاك اترحّل أو أصل اتغيّر من جهاز تاني"))
                if v["kind"] == "credit":
                    self._check_credit(tx, v, calc["totals"]["total_amount"])
                codes = "، ".join(ln["code"] for ln in calc["lines"])
                word = "اتستبعد" if v["kind"] == "scrap" else "اتباع"
                runs = self.repository.drop_from_draft_runs(ids, f"{codes} {word} بالمستند {before['doc_no']}", tx)
                updated = self.repository.set_status(int(disposal_id), "posted", SESSION.user_id, ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=disposal_id)
                self.repository.insert_depreciation(int(disposal_id), calc["depr"], tx)
                after = self._snapshot(tx, int(disposal_id))
                who = (f" — {v.get('customer_name')}" if v["kind"] == "credit"
                       else f" — {v['reason']}" if v["kind"] == "scrap" else "")
                self.posting.post_document(
                    tx, doc_type=DOC_TYPE, source_id=int(disposal_id), source_no=after["doc_no"],
                    entry_date=after["disposal_date"],
                    description=(after["description"] or ("استبعاد أصول ثابتة" if v["kind"] == "scrap"
                                                          else "بيع أصول ثابتة")) + f"{who} ({codes})",
                    lines=self._posting_lines(v, calc))
                self._record(tx, "post", int(disposal_id), before, after,
                             {"acc.depreciation_lines": {"before": [], "after": calc["depr"]}})
                if runs:
                    self.audit.record(tx, action="update", entity="acc.depreciation_runs", entity_id=runs[0],
                                      entity_label="إهلاك الأصول الثابتة",
                                      record_label=f"اتشال منها {codes} ({after['doc_no']}) — محتاجة إعادة حساب",
                                      extra={"runs": runs})
        except psycopg.errors.UniqueViolation as exc:
            raise BusinessError("المستند ده اترحّل من جهاز تاني في نفس اللحظة — دوس «تحديث».") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return after["doc_no"]

    def unpost(self, disposal_id: int, expected_version: int | None = None) -> None:
        """إلغاء الترحيل (بالصلاحية): القيد وسطور إهلاك البيع بيتمسحوا والأصول بترجع «في الخدمة» — والمستند مسودة."""
        PermissionService.require(f"{self.PERM}.unpost")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_depreciation(tx)
                before = self._lock(tx, int(disposal_id), expected_version, posted_only=True)
                self.repository.lock_assets([ln["asset_id"] for ln in before["lines"]], tx)
                self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=int(disposal_id))
                updated = self.repository.set_status(int(disposal_id), "draft", None, ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=disposal_id)
                old = self.repository.delete_depreciation(int(disposal_id), tx)
                after = self._snapshot(tx, int(disposal_id))
                self._record(tx, "unpost", int(disposal_id), before, after,
                             {"acc.depreciation_lines": {"before": old, "after": []}})
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def delete_draft(self, disposal_id: int, expected_version: int | None = None) -> None:
        """مسح المسودة (رقمها بيرجع للمسودة الجاية — القاعدة)."""
        PermissionService.require(f"{self.PERM}.delete")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(disposal_id), expected_version, draft_only=True)
                deleted = self.repository.delete_doc(int(disposal_id), ex=tx, expected_version=expected_version)
                self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=disposal_id)
                self._record(tx, "delete", int(disposal_id), before, None)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    # ---- «سجل الأصول الثابتة» --------------------------------------------------------
    def asset_disposal(self, asset_id: int) -> dict[str, Any] | None:
        return self.repository.asset_disposal(int(asset_id))

    def disposed_map(self) -> dict[int, dict[str, Any]]:
        return self.repository.disposed_ids()
