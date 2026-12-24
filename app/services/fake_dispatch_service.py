"""«الصرف الوهمي» (إذن صرف وهمي) — المرحلة 8 (قرار المستخدم 2026-11-29 — سكريبت 0055).

«خلّي الصرف الوهمي زي فاتورة المبيعات أو الصرف في التصميم» ← نفس ``SalesInvoiceService`` (الحسبة · الأسعار الافتراضية ·
العملات · الوحدات · أمر التوريد · المسودة والترحيل والرقم · row_version) بالفرق ده («نفس الأكسس حالياً»):

* الأصناف **من المخزن الوهمي بس** (والأصناف المخزنية بس — الخدمي مالوش رصيد في الوهمي) · الكمية أكتر من رصيد الوهمي
  ممنوعة إلا بصلاحية «من غير رصيد» بتاعة الشاشة دي.
* **«ترحيل»** = رقم ``FD-2026-00001`` + حركة «خروج» في دفتر المخزون على المخزن الوهمي (**كمية بس** — مابتدخلش في المتوسط
  ولا قيمة المخزون) · **مفيش قيد خالص** ورصيد العميل مابيتأثرش (الأسعار والإجمالي للطباعة والمتابعة زي الأكسس).
* **«حوّل لفاتورة بيع»** (رد المستخدم): مسودة فاتورة بيع بنفس العميل والأصناف والأسعار (المخزن الحقيقي الافتراضي ·
  النهارده · آجل بمدة العميل — «عميل نقدي» نقدي في أول خزنة) **في نفس الـ transaction** مع علامة «اتحوّل» على الإذن ·
  مرة واحدة بس · الوهمي مالوش تكلفة، فالمسودة من غير سعر تكلفة والمستخدم بيختاره قبل ترحيلها (0081) · الإذن المتحوّل مايتلغيش ترحيله (لو مسودة الفاتورة اتمسحت العلامة بتتشال لوحدها).
* «إلغاء الترحيل» بالصلاحية: الحركات بتتمسح (الكمية بترجع الوهمي) والإذن يرجع مسودة **برقمه**.
* **«التأثير على الحسابات»** (خانة — طلب المستخدم 2026-12-02 — سكريبت 0059 · «تفضل من الوهمي»): من غير العلامة كل اللي
  فوق زي ما هو. بالعلامة: الكمية **برضه من الوهمي من غير تكلفة** (تكلفتها اتحمّلت وقت التحويل للوهمي — مفيش «تكلفة
  مبيعات» وأسعار التكلفة مابتتأثرش) + **قيد** «fake_dispatch»: مدين العميل · مدين «خصم مسموح به» · دائن المبيعات · دائن ض.ق.م
  مخرجات · **آجل** (رصيد العميل + حد الائتمان جوه قفل صف العميل بصلاحية «تجاوز حد الائتمان» بتاعة الشاشة دي) أو **نقدي**
  (قيد قبض «fake_dispatch_receipt» في خزنة / بنك) · «عميل نقدي» نقدي بس · **مايتحوّلش لفاتورة بيع** (هيتحسب مرتين) ·
  إلغاء الترحيل بيمسح القيدين.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor
from app.repositories.fake_dispatch_repository import STATUSES, FakeDispatchRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingService
from app.services.purchase_invoice_service import fmt, fmt_rate
from app.services.sales_invoice_service import PAGE_SIZE, SalesInvoiceService, invoice_label
from app.services.sales_invoice_service import PERM as SALES_PERM
from app.services.stock_ledger_service import StockLedgerService, StockLine, fmt_qty

DOC_TYPE = "fake_dispatch"               # دفتر المخزون (inv.stock_doc_types) + القيد لو «التأثير على الحسابات»
RECEIPT_DOC = "fake_dispatch_receipt"    # قيد القبض النقدي (المأثّر على الحسابات بس)
PERM = "sales.fake_dispatches"
ZERO = Decimal("0")


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


class FakeDispatchService(SalesInvoiceService):
    PERM = PERM
    DOC_TYPE = DOC_TYPE
    ENTITY, ENTITY_LABEL = "sales.fake_dispatches", "إذن صرف وهمي"
    WORD = "الإذن"

    def __init__(self, db: Database | None = None, repository: FakeDispatchRepository | None = None,
                 ledger: StockLedgerService | None = None, audit: AuditService | None = None,
                 posting: PostingService | None = None) -> None:
        super().__init__(db, repository or FakeDispatchRepository(db), ledger, audit, posting)
        self.sales = SalesInvoiceService(self.db, ledger=self.ledger, audit=self.audit, posting=self.posting)

    # ---- الصلاحيات --------------------------------------------------------------
    @classmethod
    def can_show_cost(cls) -> bool:
        return False                         # الوهمي كميات بس (مالوش تكلفة)

    # «تجاوز حد الائتمان» = صلاحية الشاشة دي (``sales.fake_dispatches.over_credit``) — للإذن المأثّر على الحسابات بس.

    @staticmethod
    def can_convert() -> bool:
        return SESSION.can(f"{SALES_PERM}.create") and SESSION.can(f"{SALES_PERM}.save")

    # ---- التحقق --------------------------------------------------------------------
    def _header_strict(self, data: dict[str, Any]) -> dict[str, Any]:
        """زي فاتورة البيع من غير رقم إلكتروني · المخزن الافتراضي (لو اتختار) وهمي · **الدفع** (آجل / نقدي) للإذن
        المأثّر على الحسابات بس — من غير العلامة أعمدة الدفع فاضية."""
        affects = bool(data.get("affects_accounts"))
        if affects:
            header = super()._header_strict({**data, "e_invoice_no": None})
        else:
            day = data.get("invoice_date")
            header = super()._header_strict({**data, "pay_kind": "credit", "due_date": day, "e_invoice_no": None})
            header.update(pay_kind=None, due_date=None, source_kind=None, treasury_id=None, bank_account_id=None)
        header.pop("e_invoice_no", None)
        header["affects_accounts"] = affects
        wh = header["warehouse_id"]
        if wh is not None:
            row = self.repository.warehouses([wh]).get(wh)
            if row is None:
                raise BusinessError("المخزن مش موجود (ممكن يكون اتمسح).")
            if not row["is_virtual"]:
                raise BusinessError(f"المخزن «{row['name_ar']}» مش وهمي — الصرف الوهمي من المخزن الوهمي بس "
                                    "(البيع من الحقيقي في «فاتورة البيع»).")
        return header

    def _line_warehouse(self, label: str, item: dict[str, Any], row: dict[str, Any], header: dict[str, Any],
                        whs: dict[int, dict]) -> int | None:
        if item["is_service"]:
            raise BusinessError(f"{label}: خدمي — الصرف الوهمي للأصناف المخزنية بس.")
        warehouse_id = self._id(row.get("warehouse_id")) or header["warehouse_id"]
        if warehouse_id is None or warehouse_id not in whs:
            raise BusinessError(f"{label}: اختار المخزن الوهمي.")
        if not whs[warehouse_id]["is_virtual"]:
            raise BusinessError(f"{label}: المخزن «{whs[warehouse_id]['name_ar']}» مش وهمي — الصرف الوهمي من "
                                "المخزن الوهمي بس.")
        return warehouse_id

    def _line_stock(self, label: str, item: dict[str, Any], row: dict[str, Any],
                    header: dict[str, Any]) -> tuple[str, Decimal | None]:
        """الوهمي كميات بس: من رصيد نوع الإذن ومن غير سعر تكلفة."""
        return header["stock_kind"], None

    # ---- المراجعة قبل الترحيل -------------------------------------------------------
    def review(self, data: dict[str, Any], invoice_id: int | None = None) -> dict[str, Any]:
        """زي فاتورة البيع: ``checks`` · ``lines`` · ``stock`` (رصيد الوهمي قبل / بعد) · ``calc`` · ``ready`` —
        ومفيش تكلفة · القيد (``entry`` / ``receipt``) وحد الائتمان (``customer``) للإذن المأثّر على الحسابات بس."""
        PermissionService.require(f"{self.PERM}.view")
        checks: list[tuple[str, str]] = []
        out: dict[str, Any] = {"checks": checks, "lines": {}, "stock": [], "entry": None, "receipt": None,
                               "customer": None, "profit": None, "calc": None, "ready": False}
        try:
            header = self._header(data)
        except BusinessError as exc:
            checks.append(("no", str(exc)))
            try:
                out["calc"] = self.totals(data)
            except BusinessError:
                pass
            return out
        errors: dict[int, str] = {}
        try:
            lines = self._lines(data.get("lines") or [], header, strict=False, errors=errors)
            calc = self._compute(header, lines)
        except BusinessError as exc:
            checks.append(("no", str(exc)))
            return out
        out["calc"] = calc
        for n, text in errors.items():
            out["lines"][n] = ("no", text)
        rec = self.repository.get_invoice(int(invoice_id)) if invoice_id else None
        posted = bool(rec and rec["status"] == "posted")
        customer = self.repository.customer(header["customer_id"])
        if customer is None:
            checks.append(("no", "العميل مش موجود (ممكن يكون اتمسح)."))
            return out
        checks.append(("ok", f"العميل: {customer['code']} «{customer['name_ar']}»") if customer["is_active"] else
                      ("no", f"العميل «{customer['code']} {customer['name_ar']}» موقوف — اختار عميل نشط."))
        affects = bool(header["affects_accounts"])
        if affects and customer["is_system"] and header["pay_kind"] != "cash":
            checks.append(("no", f"«{customer['name_ar']}» للبيع الكاش — الإذن المأثّر على الحسابات بتاعه نقدي بس."))
        try:
            self._lines(data.get("lines") or [], header)
        except BusinessError as exc:
            checks.append(("no", str(exc)))
        kind = header["stock_kind"]
        if not posted:
            need: dict[tuple[int, int], dict[str, Any]] = {}
            for ln in calc["lines"]:
                key = (ln["item_id"], ln["warehouse_id"])
                m = need.setdefault(key, {"item_id": ln["item_id"], "warehouse_id": ln["warehouse_id"],
                                          "item_code": ln["item"]["code"], "item_name": ln["item"]["name"],
                                          "unit_name": ln["item"]["unit_name"], "qty": ZERO, "lines": []})
                m["qty"] += Decimal(ln["base_qty"])
                m["lines"].append(ln["line"])
            negative = self.can_negative()
            for m in need.values():
                have = self.ledger.available(m["item_id"], m["warehouse_id"], kind)
                out["stock"].append({**m, "qty_before": have, "qty_after": have - m["qty"]})
                if m["qty"] > have:
                    short = f"رصيد الوهمي {fmt_qty(have)} {m['unit_name']} بس (مطلوب {fmt_qty(m['qty'])})"
                    mark = ("warn", short + " — هيتصرف من غير رصيد بالصلاحية") if negative else (
                        "no", short + " — الصرف أكتر من الرصيد محتاج صلاحية «من غير رصيد»")
                    for n in m["lines"]:
                        out["lines"].setdefault(n, mark)
        for ln in calc["lines"]:
            if Decimal(ln["unit_price"]) == 0:
                out["lines"].setdefault(ln["line"], ("warn", "السعر صفر"))
        for n in sorted(out["lines"]):
            ln = next((x for x in calc["lines"] if x["line"] == n), None)
            code = ln["item"]["code"] if ln else ""
            checks.append((out["lines"][n][0], f"سطر {n}" + (f" ({code})" if code else "") +
                           f": {out['lines'][n][1]}"))
        base = self.repository.base_currency()
        if header["currency_mode"] == "multi":
            parts = " · ".join(f"{c} {fmt(v['total'])}" for c, v in calc["by_currency"].items())
            checks.append(("info", f"متعدد العملات: {parts} — الإجمالي {fmt(calc['total_base'])} {base}"))
        elif header["currency_code"] != base:
            checks.append(("info", f"العملة {header['currency_code']} بسعر {fmt_rate(header['fx_rate'])}"))
        if kind == "statement":
            checks.append(("info", "«بيان»: من غير ض.ق.م، والكمية بتطلع من رصيد «بيان» في الوهمي"))
        if affects:
            checks.append(("info", "«التأثير على الحسابات»: قيد على العميل والمبيعات وض.ق.م — والكمية من المخزن الوهمي "
                                   "من غير تكلفة مبيعات (تكلفتها اتحمّلت وقت التحويل للوهمي)"))
            if header["pay_kind"] == "credit":
                checks.append(("info", f"آجل — الاستحقاق {header['due_date']:%d/%m/%Y}"))
            else:
                checks.append(("info", "نقدي — قيد قبض لوحده في " +
                               ("الخزنة" if header["source_kind"] == "treasury" else "البنك") + " بيترحّل مع الإذن"))
            if calc["discount_base"]:
                checks.append(("info", f"الخصم {fmt(calc['discount_base'])} ج على «خصم مسموح به» والمبيعات بالإجمالي"))
        else:
            checks.append(("info", "مستند متابعة: الكمية بس بتطلع من المخزن الوهمي — مفيش قيد ورصيد العميل مابيتأثرش"))
        if header["project_id"]:
            project = self.repository.project(header["project_id"])
            if project and project["customer_id"] and int(project["customer_id"]) != header["customer_id"]:
                checks.append(("no", f"أمر التوريد {project['code']} لعميل تاني."))
            elif project and project["status"] != "open":
                checks.append(("no", f"أمر التوريد {project['code']} مش جاري."))
        year = self.repository.year_of(header["invoice_date"])
        if year is None:
            checks.append(("no", f"مفيش سنة مالية فيها تاريخ {header['invoice_date']:%d/%m/%Y}."))
        elif year["status"] == "closed":
            checks.append(("no", f"السنة المالية {year['year_code']} مقفولة."))
        if rec and rec.get("converted_invoice_id"):
            checks.append(("info", f"اتحوّل لفاتورة البيع {self.converted_label(rec)}"))
        if affects:
            # حد الائتمان (الآجل بس — والمرحّل اتحسب خلاص) + القيد المتوقع (+ القبض النقدي).
            bal = self.repository.customer_balance(header["customer_id"])
            effect = ZERO if posted or header["pay_kind"] == "cash" else calc["total_base"]
            limit = Decimal(customer["credit_limit"] or 0)
            out["customer"] = {"before": bal, "after": bal + effect, "limit": limit}
            if effect and limit > 0 and bal + effect > limit:
                text = f"رصيد العميل بعد الإذن {fmt(bal + effect)} أكبر من حد الائتمان {fmt(limit)}"
                checks.append(("warn", text + " — هيعدّي بصلاحية «تجاوز حد الائتمان»") if self.can_over_credit() else
                              ("no", text + " — محتاج صلاحية «تجاوز حد الائتمان»"))
            if calc["lines"] and (calc["total_base"] or calc["discount_base"]):
                try:
                    out["entry"] = self._named(self.posting.build(
                        self.DOC_TYPE, self._posting_lines(header, calc["lines"], []),
                        cost_center_id=self._cost_center(header), project_id=header["project_id"]))
                    if header["pay_kind"] == "cash" and calc["total_base"]:
                        out["receipt"] = self._named(self.posting.build(
                            RECEIPT_DOC, self._receipt_lines(header, calc["lines"]), project_id=header["project_id"]))
                except BusinessError as exc:
                    checks.append(("no", f"القيد: {exc}"))
        if not posted:
            checks.append(("info", "وقت الترحيل الأصناف" + (" والعميل" if affects else "") +
                           " بتتقفل — جهاز تاني بيصرف نفس الصنف بيستنى ثواني"))
        out["ready"] = bool(calc["lines"]) and not any(c[0] == "no" for c in checks)
        return out

    @staticmethod
    def converted_label(rec: dict[str, Any]) -> str:
        if rec.get("converted_invoice_no"):
            return str(rec["converted_invoice_no"])
        return f"مسودة {rec.get('converted_draft_no')}" if rec.get("converted_draft_no") else ""

    # ---- الترحيل / إلغاء الترحيل ---------------------------------------------------
    def _post(self, tx: Executor, invoice_id: int, before: dict[str, Any],
              expected_version: int | None = None) -> dict[str, Any]:
        """[حد الائتمان جوه قفل صف العميل — المأثّر على الحسابات] ← الحالة ← مرحّل (القاعدة بتصرف الرقم) ← حركات
        «خروج» على المخزن الوهمي (كمية بس) ← [القيد + قيد القبض لو نقدي — المأثّر على الحسابات] · غير كده من غير قيد."""
        affects = bool(before.get("affects_accounts"))
        if affects:
            self._check_credit(tx, before)
        updated = self.repository.set_status(invoice_id, "posted", SESSION.user_id, ex=tx,
                                             expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=self.ENTITY, entity_id=invoice_id)
        v = self._snapshot(tx, invoice_id)
        self.ledger.post(tx, doc_type=self.DOC_TYPE, source_id=invoice_id, source_no=v["invoice_no"],
                         movement_date=v["invoice_date"],
                         lines=[StockLine(ln["item_id"], ln["warehouse_id"], -Decimal(ln["base_qty"]), v["stock_kind"])
                                for ln in v["lines"]],
                         allow_negative=self.can_negative())
        if affects and (Decimal(v["total_base"]) or Decimal(v["discount_base"])):
            note = v["description"] or "إذن صرف وهمي"
            self.posting.post_document(tx, doc_type=self.DOC_TYPE, source_id=invoice_id, source_no=v["invoice_no"],
                                       entry_date=v["invoice_date"], description=f"{note} — {v['customer_name']}",
                                       reference=v["customer_ref"], lines=self._posting_lines(v, v["lines"], []),
                                       cost_center_id=v["project_cost_center_id"], project_id=v["project_id"])
            if v["pay_kind"] == "cash" and Decimal(v["total_base"]):
                self.posting.post_document(
                    tx, doc_type=RECEIPT_DOC, source_id=invoice_id, source_no=v["invoice_no"],
                    entry_date=v["invoice_date"],
                    description=f"قبض نقدي لإذن الصرف الوهمي {v['invoice_no']} — {v['customer_name']}",
                    reference=v["customer_ref"], lines=self._receipt_lines(v, v["lines"]), project_id=v["project_id"])
        self._record(tx, "post", invoice_id, before, v)
        return v

    def unpost(self, invoice_id: int, expected_version: int | None = None) -> None:
        """إلغاء الترحيل: الحركات (والقيدين لو مأثّر على الحسابات) بيتمسحوا — الكمية بترجع الوهمي والإذن مسودة برقمه ·
        المتحوّل لفاتورة ممنوع."""
        PermissionService.require(f"{self.PERM}.unpost")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(invoice_id), expected_version, posted_only=True)
                if before.get("converted_invoice_id"):
                    raise BusinessError(f"الإذن {invoice_label(before)} اتحوّل لفاتورة البيع "
                                        f"{self.converted_label(before)} — مايتلغيش ترحيله (امسح مسودة الفاتورة "
                                        "الأول لو عايز تلغيه).")
                self.posting.unpost_document(tx, doc_type=RECEIPT_DOC, source_id=int(invoice_id))
                self.posting.unpost_document(tx, doc_type=self.DOC_TYPE, source_id=int(invoice_id))
                self.ledger.remove(tx, doc_type=self.DOC_TYPE, source_id=int(invoice_id),
                                   allow_negative=self.can_negative())
                updated = self.repository.set_status(int(invoice_id), "draft", None, ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=self.ENTITY, entity_id=invoice_id)
                self._record(tx, "unpost", int(invoice_id), before, self._snapshot(tx, int(invoice_id)))
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def set_e_invoice_no(self, invoice_id: int, value: Any, expected_version: int | None = None) -> None:
        raise BusinessError("الإذن الوهمي مالوش رقم إلكتروني.")

    def receipt_entry_for(self, invoice_id: int) -> dict[str, Any] | None:
        """قيد القبض النقدي (للإذن المأثّر على الحسابات — غير كده ``None`` زي ``entry_for``)."""
        PermissionService.require(f"{self.PERM}.view")
        return self.posting.entry_for(RECEIPT_DOC, int(invoice_id))

    # ---- «حوّل لفاتورة بيع» ------------------------------------------------------------
    def conversion_data(self, rec: dict[str, Any], tx: Executor | None = None,
                        day: dt.date | None = None) -> dict[str, Any]:
        """بيانات مسودة فاتورة البيع من الإذن: نفس العميل والأصناف والأسعار والعملة · المخزن الحقيقي الافتراضي ·
        النهارده · آجل بمدة العميل («عميل نقدي» ← نقدي في أول خزنة بالجنيه)."""
        day = day or dt.date.today()
        customer = self.repository.customer(int(rec["customer_id"]), ex=tx)
        cash = bool(customer and customer["is_system"])
        project = self.repository.project(int(rec["project_id"]), ex=tx) if rec.get("project_id") else None
        note = f"من إذن الصرف الوهمي {invoice_label(rec)}" + (f" — {rec['description']}" if rec.get("description")
                                                               else "")
        return {"invoice_date": day, "customer_id": int(rec["customer_id"]), "customer_ref": rec.get("customer_ref"),
                "stock_kind": rec["stock_kind"], "prices_include_vat": bool(rec["prices_include_vat"]),
                "pay_kind": "cash" if cash else "credit",
                "due_date": day + dt.timedelta(days=int((customer or {}).get("payment_terms_days") or 0)),
                "source_kind": "treasury" if cash else None,
                "treasury_id": self.repository.first_base_treasury(ex=tx) if cash else None,
                "warehouse_id": self.repository.default_real_warehouse(ex=tx),
                "project_id": rec["project_id"] if project and project["status"] == "open" else None,
                "employee_id": rec.get("employee_id"), "currency_mode": rec["currency_mode"],
                "currency_code": rec["currency_code"], "fx_rate": rec["fx_rate"],
                "discount_amount": rec["discount_amount"], "description": note[:500],
                "lines": [{"item_id": ln["item_id"], "warehouse_id": None, "unit_id": ln["unit_id"], "qty": ln["qty"],
                           "unit_price": ln["unit_price"], "discount_pct": ln["discount_pct"],
                           "tax_code_id": ln["tax_code_id"], "currency_code": ln["currency_code"],
                           "fx_rate": ln["fx_rate"]} for ln in rec["lines"]]}

    def convert_to_invoice(self, dispatch_id: int, expected_version: int | None = None) -> dict[str, Any]:
        """مسودة فاتورة بيع من الإذن المرحّل + علامة «اتحوّل» — في transaction واحدة ← ``{"invoice_id", "draft_no"}``."""
        PermissionService.require(f"{PERM}.view", f"{SALES_PERM}.create", f"{SALES_PERM}.save")
        try:
            with self.db.atomic() as tx:
                before = self._lock(tx, int(dispatch_id), expected_version, posted_only=True)
                if before.get("affects_accounts"):
                    raise BusinessError(f"الإذن {invoice_label(before)} مأثّر على الحسابات (ليه قيد على العميل "
                                        "والمبيعات) — مايتحوّلش لفاتورة بيع عشان مايتحسبش مرتين.")
                if before.get("converted_invoice_id"):
                    raise BusinessError(f"الإذن {invoice_label(before)} اتحوّل قبل كده لفاتورة البيع "
                                        f"{self.converted_label(before)}.")
                invoice_id = self.sales.save_draft(None, self.conversion_data(before, tx))
                updated = self.repository.set_converted(int(dispatch_id), invoice_id, ex=tx,
                                                        expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=self.ENTITY, entity_id=dispatch_id)
                self._record(tx, "update", int(dispatch_id), before, self._snapshot(tx, int(dispatch_id)))
                draft_no = self.repository.invoice_draft_no(invoice_id, ex=tx)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return {"invoice_id": int(invoice_id), "draft_no": int(draft_no)}


__all__ = ["FakeDispatchService", "PAGE_SIZE", "PERM", "DOC_TYPE", "STATUSES"]
