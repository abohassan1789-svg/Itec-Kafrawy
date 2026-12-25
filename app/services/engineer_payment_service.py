"""سداد مهندسين المبيعات (المرحلة 12ب — البند 9 · سكريبت 0078): دفعة من خزنة أو بنك على حساب المهندس.

* **القيد:** مدين «مستحقات مهندسين المبيعات» على المهندس / دائن الخزنة أو البنك. من غير أي سطر على مصروف: النسبة اتسجلت
  مصروف يوم صرفها، فالسداد مابيأثرش على ربحية الأوامر ولا قائمة الدخل.
* الدفعة على **حساب المهندس كله** مش على حركة صرف معينة — ``movements`` بتوزّع المسدد على الأقدم للعرض بس.
* **التنبيهات** (رد المستخدم: مسموح بتنبيه): المبلغ أكبر من المتبقي له (``over``) · الخزنة / البنك مش مكفي (``short``).
  بيتحسبوا جوه قفل المهندس والخزنة وقت الترحيل: لو اللي طلع أكبر من اللي المستخدم وافق عليه (``accepted``) ←
  ``PaymentWarnings`` ومفيش حاجة بتترحّل، فجهازين بيدفعوا لنفس المهندس التاني بيتنبّه بالمتبقي الجديد.
* مسودة ← مرحّل برقم EP ← «إلغاء الترحيل» بيرجّعه مسودة برقمه · المسودة اللي ليها رقم بتتلغي، واللي من غير رقم بتتمسح.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.engineer_payment_repository import PAYMENT_DOC, EngineerPaymentRepository
from app.repositories.expense_repository import ExpenseRepository
from app.repositories.sales_engineer_repository import OPENING_DOC, SalesEngineerRepository
from app.repositories.voucher_repository import VoucherRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.journal_service import parse_money
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService, fmt

DOC = PAYMENT_DOC
ENTITY, ENTITY_LABEL = "cash.engineer_payments", "سداد مهندس مبيعات"
ZERO = Decimal("0.00")
PAGE_SIZE = 50
SOURCES = {"treasury": "الخزنة", "bank": "البنك"}
NOT_FOUND = "السداد ده مش موجود (ممكن يكون اتمسح)."


def label(row: dict[str, Any]) -> str:
    return row["payment_no"] or f"مسودة {row['draft_no']}"


def warnings(f: dict[str, Any]) -> list[str]:
    """اللي محتاج موافقة قبل الترحيل، بالكلام (فاضي = مفيش)."""
    out = []
    if f["over"]:
        name = f["engineer_name"]
        if f["left"] > 0:
            out.append(f"المبلغ أكبر من المتبقي لـ «{name}» بـ {fmt(f['over'])}. الزيادة هتبقى عليه وتتخصم من النسبة الجاية.")
        elif f["left"] < 0:
            out.append(f"«{name}» عليه {fmt(-f['left'])} من قبل الدفعة دي، وبعدها هيبقى عليه {fmt(-f['after'])}.")
        else:
            out.append(f"«{name}» مالوش متبقي، فالدفعة كلها ({fmt(f['over'])}) هتبقى عليه وتتخصم من النسبة الجاية.")
    if f["short"]:
        limit = f" (وحد الجاري المدين {fmt(f['source_limit'])})" if f["source_limit"] else ""
        out.append(f"رصيد «{f['source_name']}» {fmt(f['source_balance'])}{limit} مش مكفي، ناقص {fmt(f['short'])}.")
    return out


class PaymentWarnings(BusinessError):
    """فيه تنبيه المستخدم لسه ماوافقش عليه ← مابيترحّلش غير بـ ``accepted`` = الأرقام دي."""

    def __init__(self, figures: dict[str, Any]) -> None:
        super().__init__("\n".join(warnings(figures)))
        self.figures = figures


def _covered(f: dict[str, Any], accepted: dict[str, Any] | None) -> bool:
    """اللي وافق عليه المستخدم بيغطي التنبيهات دي (مش أكبر منه)؟"""
    if accepted is None:
        return not f["over"] and not f["short"]
    return (not f["over"] or f["after"] >= accepted["after"]) and f["short"] <= accepted["short"]


def oldest_first(rows: list[dict[str, Any]], paid: Decimal) -> None:
    """يوزّع المدفوع والخصومات (السالب) على اللي اتسجل للمهندس، الأقدم الأول ← ``settled`` في كل صف (**للعرض بس**: الدفعة
    على الحساب كله). المكان الوحيد للتوزيع: شاشة السداد وتقرير صرف النسب."""
    pool = paid - sum((r["amount"] for r in rows if r["amount"] < 0), ZERO)
    for row in rows:
        row["settled"] = min(pool, max(row["amount"], ZERO))
        pool -= row["settled"]


class EngineerPaymentService:
    PERM = "sales.engineer_payments"

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.repository = EngineerPaymentRepository(self.db)
        self.engineers = SalesEngineerRepository(self.db)
        self.cash = VoucherRepository(self.db)                       # الخزن والبنوك وأرصدتها
        self.audit = AuditService(self.db)
        self.posting = PostingService(self.db, audit=self.audit)
        self.guard = ConcurrencyGuard(self.db)

    # ---- الاختيارات والقايمة --------------------------------------------------------------
    def choices(self) -> dict[str, list[dict[str, Any]]]:
        """المهندسين بأرصدتهم (الموقوف باين)، والخزن والحسابات البنكية النشطة بالعملة الأساسية."""
        PermissionService.require(f"{self.PERM}.view")
        banks = [{**b, "name_ar": b["bank_name"]} for b in self.cash.bank_account_choices()]
        return {"engineers": self.engineers.list_balances(),
                **{kind: [r for r in rows if r["is_active"] and r["is_base_currency"]]
                   for kind, rows in (("treasury", self.cash.treasury_choices()), ("bank", banks))}}

    def list_payments(self, date_from: date | None, date_to: date | None, status: str = "all", keyword: str = "",
                      page: int = 1, page_size: int | None = PAGE_SIZE, engineer_id: int | None = None) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        offset = (max(1, int(page)) - 1) * page_size if page_size else 0
        rows = self.repository.list_payments(date_from, date_to, status, " ".join(keyword.split()), page_size, offset, engineer_id)
        for row in rows:
            row["label"] = label(row)
        return rows

    def count_payments(self, date_from: date | None, date_to: date | None, status: str = "all", keyword: str = "") -> dict[str, Any]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.count_payments(date_from, date_to, status, " ".join(keyword.split()))

    def get_payment(self, payment_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        return self._load(int(payment_id), self.db)

    def _load(self, payment_id: int, ex: Executor) -> dict[str, Any] | None:
        row = self.repository.get_payment(payment_id, ex=ex)
        return {**row, "label": label(row)} if row else None

    # ---- الأرقام ---------------------------------------------------------------------------
    def figures(self, data: dict[str, Any], payment_id: int | None = None) -> dict[str, Any]:
        """أرقام الكروت والتنبيهات من اللي على الشاشة (الناقص ``None`` أو صفر من غير غلط). السداد المترحّل ``payment_id``
        بيتشال من الرصيدين الأول ← «قبل وبعد» الدفعة دي."""
        PermissionService.require(f"{self.PERM}.view")
        try:
            amount = parse_money(data.get("amount"), "المبلغ")
        except BusinessError:
            amount = ZERO
        source = None
        if data.get("source_id"):
            rows = self.cash.treasury_choices() if data["source_kind"] == "treasury" else self.cash.bank_account_choices()
            source = next((r for r in rows if r["id"] == int(data["source_id"])), None)
        return self._figures(self.db, data.get("engineer_id"), source, amount, payment_id)

    def _figures(self, ex: Executor, engineer_id: Any, source: dict | None, amount: Decimal,
                 payment_id: int | None) -> dict[str, Any]:
        out = dict.fromkeys(("engineer_name", "due", "paid", "left", "after", "source_name", "source_balance", "source_after"))
        out |= {"amount": amount, "payments": 0, "drafts": [], "source_limit": ZERO, "over": ZERO, "short": ZERO}
        old = self.repository.get_payment(payment_id, ex=ex) if payment_id is not None else None
        booked = old["amount"] if old and old["status"] == "posted" else ZERO        # الدفعة نفسها جوه الأرصدة خلاص
        account = next(iter(self.engineers.list_balances(ex, int(engineer_id))), None) if engineer_id is not None else None
        if account:
            paid = account["paid"] - booked
            left = account["due"] - paid
            out |= {"engineer_name": account["name_ar"], "due": account["due"], "paid": paid, "left": left, "after": left - amount,
                    "payments": self.repository.posted_count(account["id"], payment_id, ex=ex),
                    "drafts": [{**d, "label": label(d)} for d in self.repository.other_drafts(account["id"], payment_id, ex=ex)],
                    "over": max(amount - max(left, ZERO), ZERO)}
        if source:
            limit = Decimal(source.get("overdraft_limit") or 0)
            balance = self.cash.account_balance(int(source["account_id"]), ex=ex) + booked
            out |= {"source_name": source.get("name_ar") or source["bank_name"], "source_balance": balance, "source_limit": limit,
                    "source_after": balance - amount, "short": max(amount - balance - limit, ZERO) if amount else ZERO}
        return out

    def movements(self, engineer_id: int, amount: Decimal = ZERO, payment_id: int | None = None) -> list[dict[str, Any]]:
        """اللي اتسجل للمهندس واتسدد منه كام، الأقدم الأول (**للعرض بس**): ``settled`` قبل الدفعة دي · ``now`` منها ·
        ``rest`` الباقي بعدها. الخصم (السالب) والمدفوع بيتاخدوا من الأقدم، ومجموع الباقي = المتبقي في الكروت."""
        PermissionService.require(f"{self.PERM}.view")
        rows = self.repository.earned(int(engineer_id))
        paid = self._figures(self.db, engineer_id, None, amount, payment_id)["paid"] or ZERO
        oldest_first(rows, paid)
        for row in rows:
            left = max(row["amount"], ZERO) - row["settled"]
            row["now"] = min(amount, left)
            row["rest"] = left - row["now"]
            amount -= row["now"]
            row["opening"] = row["source_type"] == OPENING_DOC
        return rows

    # ---- القيد ------------------------------------------------------------------------------
    @staticmethod
    def _posting_lines(row: dict[str, Any]) -> list[PostingLine]:
        source = PostingLine("cash", row["amount"], treasury_id=row["treasury_id"]) if row["source_kind"] == "treasury" else \
            PostingLine("bank", row["amount"], bank_account_id=row["bank_account_id"])
        return [PostingLine("payable", row["amount"], party=("engineer", row["engineer_id"])), source]

    def preview(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        """سطور القيد اللي هيتعمل — أي نقص ← ``BusinessError`` بالعربي."""
        PermissionService.require(f"{self.PERM}.view")
        clean = self._clean(data)
        built = self.posting.build(DOC, self._posting_lines(clean))
        name = (self.engineers.get_engineer(clean["engineer_id"]) or {}).get("name_ar")
        accounts = self.posting.repository.accounts([x["account_id"] for x in built], ex=self.db)
        return [{"account_code": accounts[x["account_id"]]["code"], "account_name": accounts[x["account_id"]]["name_ar"],
                 "engineer_name": name if x["engineer_id"] else None, "debit": x["debit"], "credit": x["credit"]} for x in built]

    def entry_lines(self, payment_id: int) -> list[dict[str, Any]]:
        """سطور القيد المترحّل بنفس شكل ``preview``."""
        PermissionService.require(f"{self.PERM}.view")
        entry = self.posting.entry_for(DOC, int(payment_id))
        return [{**line, "engineer_name": line.get("party_name")} for line in (entry or {}).get("lines") or []]

    # ---- حفظ المسودة --------------------------------------------------------------------------
    @staticmethod
    def _clean(data: dict[str, Any]) -> dict[str, Any]:
        day = data.get("payment_date")
        day = day.date() if isinstance(day, datetime) else day
        kind = data.get("source_kind")
        if kind not in SOURCES:
            raise BusinessError("اختار السداد من خزنة ولا بنك.")
        if not data.get("engineer_id"):
            raise BusinessError("اختار المهندس.")
        if not data.get("source_id"):
            raise BusinessError(f"اختار {SOURCES[kind]} اللي هيتدفع منها." if kind == "treasury" else "اختار البنك اللي هيتدفع منه.")
        amount = parse_money(data.get("amount"), "المبلغ")
        if amount <= 0:
            raise BusinessError("«المبلغ» لازم يبقى أكبر من صفر.")
        if not isinstance(day, date):
            raise BusinessError("تاريخ السداد مطلوب.")
        texts = {}
        for key, name, size in (("reference_no", "المرجع", 40), ("description", "البيان", 500)):
            texts[key] = " ".join((data.get(key) or "").split()) or None
            if texts[key] and len(texts[key]) > size:
                raise BusinessError(f"«{name}» أطول من المسموح ({size} حرف).")
        source = int(data["source_id"])
        return {"payment_date": day, "engineer_id": int(data["engineer_id"]), "source_kind": kind, "amount": amount, **texts,
                "treasury_id": source if kind == "treasury" else None, "bank_account_id": source if kind == "bank" else None}

    def save_payment(self, payment_id: int | None, data: dict[str, Any], expected_version: int | None = None,
                     post: bool = False, accepted: dict[str, Any] | None = None) -> int:
        """يحفظ المسودة، ولو ``post`` يرحّلها في نفس الـ transaction (تنبيه من غير موافقة ← مفيش حاجة بتتحفظ)."""
        PermissionService.require(f"{self.PERM}.create" if payment_id is None else f"{self.PERM}.edit")
        PermissionService.require(f"{self.PERM}.save")
        clean = self._clean(data)

        def work(tx: Executor) -> int:
            self._lock_engineer(tx, clean["engineer_id"])
            before, saved = None, payment_id
            if saved is not None:
                before = self._lock(tx, int(saved), expected_version, "draft")
            if post:
                # قبل أي كتابة: القاعدة بتاخد قفل مشترك على الخزنة مع الحفظ، ولو جهازين خدوه وبعدين طلبوا الكامل يبقى deadlock.
                self._lock_source(tx, clean["source_kind"], clean["treasury_id"] or clean["bank_account_id"])
            if saved is None:
                saved = self.repository.insert_payment(clean, SESSION.user_id, ex=tx)
            else:
                updated = self.repository.update_payment(int(saved), clean, ex=tx, expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=saved)
            after = self._load(int(saved), tx)
            self._record(tx, before, after)
            if post:
                self._post(tx, after, None, accepted)
            return int(saved)
        return self._run("post" if post else "save", work)

    # ---- الأقفال ------------------------------------------------------------------------
    def _lock_engineer(self, tx: Executor, engineer_id: int, active: bool = True) -> None:
        row = self.repository.lock_engineer(engineer_id, tx)
        if row is None:
            raise BusinessError("المهندس مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        if active and not row["is_active"]:
            raise BusinessError(f"المهندس «{row['name_ar']}» موقوف — فعّله الأول من شاشة «مهندسين المبيعات».")

    def _lock_source(self, tx: Executor, kind: str, source_id: int) -> dict[str, Any] | None:
        return ExpenseRepository(self.db).lock_source(kind, int(source_id), tx)

    def _lock(self, tx: Executor, payment_id: int, expected_version: int | None, needed: str) -> dict[str, Any]:
        """السداد نفسه (بعد قفل المهندس): لسه على نفس الإصدار وحالته ``needed``؟"""
        row = self.repository.get_payment(payment_id, ex=tx, for_update=True)
        self.guard.check(tx, row, expected_version, entity=ENTITY, entity_id=payment_id)
        if row is None:
            raise BusinessError(NOT_FOUND)
        name = f"السداد «⁦{label(row)}⁩»"
        if row["status"] != needed:
            raise BusinessError(f"{name} ملغي — ماينفعش يتعمل عليه حاجة." if row["status"] == "cancelled" else
                                f"{name} مرحّل — الغي ترحيله الأول." if needed == "draft" else f"{name} مش مرحّل.")
        return {**row, "label": label(row)}

    def _open(self, tx: Executor, payment_id: int, expected_version: int | None, needed: str, active: bool = False) -> dict[str, Any]:
        """السداد مقفول بعد مهندسه (الترتيب ده في كل العمليات)."""
        seen = self.repository.get_payment(payment_id, ex=tx)
        if seen is None:
            self.guard.check(tx, None, expected_version, entity=ENTITY, entity_id=payment_id)
            raise BusinessError(NOT_FOUND)
        self._lock_engineer(tx, seen["engineer_id"], active and seen["status"] == needed)
        row = self._lock(tx, payment_id, expected_version, needed)
        if row["engineer_id"] != seen["engineer_id"]:                # اتنقل لمهندس تاني في نفس اللحظة
            raise BusinessError("السداد اتعدّل من جهاز تاني دلوقتي — دوس «تحديث».")
        return row

    # ---- الترحيل --------------------------------------------------------------------------
    def _post(self, tx: Executor, row: dict[str, Any], expected_version: int | None, accepted: dict[str, Any] | None) -> dict[str, Any]:
        """المهندس مقفول ← قفل الخزنة / البنك ← الأرصدة والتنبيهات ← الحالة (القاعدة بتصرف الرقم) ← القيد."""
        source = self._lock_source(tx, row["source_kind"], row["source_id"])
        figures = self._figures(tx, row["engineer_id"], source, row["amount"], None)
        if not _covered(figures, accepted):
            raise PaymentWarnings(figures)
        updated = self.repository.set_status(row["id"], "posted", SESSION.user_id, ex=tx, expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=row["id"])
        after = self._load(row["id"], tx)
        text = f"سداد مهندس المبيعات «{after['engineer_name']}» من «{after['source_name']}»"
        self.posting.post_document(
            tx, doc_type=DOC, source_id=after["id"], source_no=after["payment_no"], entry_date=after["payment_date"],
            description=" — ".join(filter(None, (text, after["description"]))), reference=after["reference_no"],
            lines=self._posting_lines(after))
        self._record(tx, row, after, "post")
        return after

    def _run(self, action: str, work: Any) -> Any:
        """الصلاحية ← transaction واحدة، ورسايل القاعدة العربي زي ما هي."""
        PermissionService.require(f"{self.PERM}.{action}")
        try:
            with self.db.atomic() as tx:
                return work(tx)
        except psycopg.errors.RaiseException as exc:
            raise BusinessError(exc.diag.message_primary or str(exc)) from exc

    def post(self, payment_id: int, expected_version: int | None = None, accepted: dict[str, Any] | None = None) -> str:
        """ترحيل مسودة محفوظة ← رقمها EP. ``accepted`` = ``figures`` اللي المستخدم شافها ووافق عليها."""
        def work(tx: Executor) -> str:
            row = self._open(tx, int(payment_id), expected_version, "draft", active=True)
            return self._post(tx, row, expected_version, accepted)["payment_no"]
        return self._run("post", work)

    def unpost(self, payment_id: int, expected_version: int | None = None) -> None:
        """القيد بيتمسح والفلوس بترجع للخزنة وللمتبقي، والسداد بيرجع مسودة برقمه."""
        def work(tx: Executor) -> None:
            row = self._open(tx, int(payment_id), expected_version, "posted")
            self.posting.unpost_document(tx, doc_type=DOC, source_id=row["id"])
            self._change(tx, row, "draft", "unpost", expected_version)
        self._run("unpost", work)

    def cancel_payment(self, payment_id: int, expected_version: int | None = None) -> None:
        """مسودة خدت رقم ومش محتاجينها: الرقم بيفضل وحالتها «ملغي»."""
        def work(tx: Executor) -> None:
            self._change(tx, self._open(tx, int(payment_id), expected_version, "draft"), "cancelled", "update", expected_version)
        self._run("delete", work)

    def delete_payment(self, payment_id: int, expected_version: int | None = None) -> None:
        def work(tx: Executor) -> None:
            row = self._open(tx, int(payment_id), expected_version, "draft")
            deleted = self.repository.delete_payment(row["id"], tx, expected_version)
            self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=row["id"])
            self._record(tx, row, None, "delete")
        self._run("delete", work)

    def _change(self, tx: Executor, row: dict[str, Any], status: str, action: str, expected_version: int | None) -> None:
        updated = self.repository.set_status(row["id"], status, None, ex=tx, expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=row["id"])
        self._record(tx, row, self._load(row["id"], tx), action)

    def _record(self, tx: Executor, before: dict | None, after: dict | None, action: str | None = None) -> None:
        row = after or before or {}
        self.audit.record(tx, action=action or ("create" if before is None else "update"), entity=ENTITY, entity_id=row["id"],
                          entity_label=ENTITY_LABEL, record_label=f"{row['label']} — {row['engineer_name']} — {fmt(row['amount'])}",
                          before=before, after=after)
