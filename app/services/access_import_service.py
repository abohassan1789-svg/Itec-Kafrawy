"""نقل الماركات والأصناف من الأكسس (طلب المستخدم 2026-11-16: «جيب الأصناف اللي في الأكسس»).

القراية من ملف الأكسس وقت التشغيل (``read_access`` — pyodbc، قراية بس) والكتابة في القاعدة في **transaction واحد**
(يا كله يا مفيش). بيانات الأكسس نفسها عمرها ما بتتكتب في ملف في المشروع.

التنضيف (النموذج 9 في mockups/phase3/13_items.html + ردود المستخدم):
* **الماركات** (``tb-Company``): الاسم بيتنضف (``clean_name``) والمكرر (HIMEL مرتين) بيبقى ماركة واحدة · الموجودة
  بنفس الاسم بتتستخدم زي ما هي.
* **النوع** (``TypeShop`` ← ``tb-Shopes``): بالاسم في ``inv.item_categories.access_name`` (Panel/ABB ← Panel / ABB) ·
  «zxxxxxxx» واللي من غير قسم ← من غير نوع.
* **الوحدة** (نص بـ 9 كتابات): Unit/unit/ك ← عدد (PCS) · Meter ← متر (M) · KGM/كيلو ← كيلو جرام (KG) · الفاضي ← عدد.
* **الاسم** = ``matrialname`` (ولو فاضي ← الوصف ← «صنف بدون اسم») · **المتكرر في نفس النوع** بياخد « (2)» « (3)»…
  (الاسم مايتكررش في نفس النوع) · الصنف من غير اسم ولا وصف بيتنقل **موقوف**.
* **الوصف** = ``descriptien`` لو مختلف عن الاسم · **الملاحظات** = ``code`` القديم لو مختلف عن الاسم.
* ``number1`` (رقم الكتالوج) **مابيتنقلش** (رد المستخدم: «احذفه») · ض.ق.م 14% · بضاعة (مش خدمي) · نشط.
* ``access_id`` = ``pruduct.id`` ← النقل لو اتشغّل تاني بيعدّي اللي اتنقل، والفواتير القديمة هتتربط بيه.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.database.db import Database, get_db
from app.repositories.access_import_repository import AccessImportRepository
from app.repositories.item_repository import format_code
from app.services.audit_service import AuditService
from app.services.brand_service import clean_name

UNIT_MAP = {"unit": "PCS", "ك": "PCS", "meter": "M", "kgm": "KG", "كيلو": "KG"}
DROP_CATEGORIES = {"zxxxxxxx"}
NO_NAME = "صنف بدون اسم"
DEFAULT_TAX = "VAT14"


@dataclass
class ImportReport:
    brands_created: int = 0
    brands_existing: int = 0
    items_created: int = 0
    items_skipped: int = 0            # اتنقلوا قبل كده (access_id موجود)
    renamed: list[tuple[int, str]] = field(default_factory=list)      # (access_id، الاسم الجديد)
    no_name: list[int] = field(default_factory=list)
    no_category: int = 0
    units: dict[str, int] = field(default_factory=dict)
    first_code: str = ""
    last_code: str = ""

    def lines(self) -> list[str]:
        out = [f"الماركات: {self.brands_created} جديدة · {self.brands_existing} كانت موجودة",
               f"الأصناف: {self.items_created} اتنقلت ({self.first_code} ← {self.last_code})"
               if self.items_created else "الأصناف: مفيش جديد",
               f"اتعدّوا (اتنقلوا قبل كده): {self.items_skipped}",
               f"من غير نوع: {self.no_category} · الوحدات: "
               + " · ".join(f"{k} {v}" for k, v in sorted(self.units.items())),
               f"أسماء متكررة في نفس النوع اتزوّد عليها رقم: {len(self.renamed)}",
               f"من غير اسم ولا وصف (اتنقلوا موقوفين): {len(self.no_name)}"]
        return out


def map_unit(text: Any) -> str:
    key = " ".join(str(text or "").split()).lower()
    return UNIT_MAP.get(key, "PCS")


def _clip(text: str | None, size: int) -> str | None:
    if not text:
        return None
    return text if len(text) <= size else text[: size - 1] + "…"


def read_access(path: str) -> dict[str, list[dict[str, Any]]]:
    """يقرا الماركات والأقسام والأصناف من ملف الأكسس (قراية بس)."""
    import pyodbc  # noqa: PLC0415 - مطلوب للنقل بس

    conn = pyodbc.connect(f"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};ReadOnly=1")
    try:
        cur = conn.cursor()

        def rows(sql: str) -> list[dict[str, Any]]:
            cur.execute(sql)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        return {
            "brands": rows("SELECT id, CompanyN AS name FROM [tb-Company] ORDER BY id"),
            "shops": rows("SELECT id, Shope1 AS name FROM [tb-Shopes] ORDER BY id"),
            "items": rows("SELECT id, code, matrialname AS name, descriptien AS description, unit, TypeShop AS shop_id, "
                          "COmpanYNAm AS brand_id FROM pruduct ORDER BY id"),
        }
    finally:
        conn.close()


class AccessImportService:
    def __init__(self, db: Database | None = None, repository: AccessImportRepository | None = None,
                 audit: AuditService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or AccessImportRepository()
        self.audit = audit or AuditService(self.db)

    def import_master(self, data: dict[str, Any]) -> "MasterReport":
        """العملاء والموردين والموظفين والخزينة والبنوك وأوامر التوريد — transaction واحد (المرحلة 11)."""
        return _import_master(self, data)

    def import_items(self, data: dict[str, list[dict[str, Any]]]) -> ImportReport:
        report = ImportReport()
        repo = self.repository
        with self.db.atomic() as tx:
            repo.lock(tx)
            # ---- الماركات
            brand_by_name = {r["name"].lower(): int(r["id"]) for r in repo.brands(tx)}
            brand_map: dict[int, int] = {}
            before_names, counted = set(brand_by_name), set()
            seq = repo.next_brand_seq(tx)
            for b in data.get("brands", []):
                name = clean_name(b.get("name"))[:120]
                if not name:
                    continue
                key = name.lower()
                if key in brand_by_name:
                    if key in before_names and key not in counted:
                        counted.add(key)
                        report.brands_existing += 1
                else:
                    brand_by_name[key] = repo.insert_brand(tx, seq, name, "من الأكسس")
                    seq += 1
                    report.brands_created += 1
                brand_map[int(b["id"])] = brand_by_name[key]
            # ---- الأنواع والوحدات والضريبة
            cats = repo.categories(tx)
            cat_by_access = {(c["access_name"] or "").lower(): int(c["id"]) for c in cats if c["access_name"]}
            shop_map: dict[int, int | None] = {}
            for s in data.get("shops", []):
                name = " ".join(str(s.get("name") or "").split())
                shop_map[int(s["id"])] = None if name.lower() in DROP_CATEGORIES else cat_by_access.get(name.lower())
            units = repo.units(tx)
            tax_id = repo.tax_id(tx, DEFAULT_TAX)
            if tax_id is None:
                raise RuntimeError("كود الضريبة VAT14 مش موجود — مينفعش أنقل الأصناف.")
            # ---- الأصناف
            existing = repo.items(tx)
            done = {int(r["access_id"]) for r in existing if r["access_id"] is not None}
            taken = {(r["category_id"], r["name"].lower()) for r in existing}
            seq = repo.next_item_seq(tx)
            for it in sorted(data.get("items", []), key=lambda r: int(r["id"])):
                access_id = int(it["id"])
                if access_id in done:
                    report.items_skipped += 1
                    continue
                name = clean_name(it.get("name"))
                description = clean_name(it.get("description")) or None
                old_code = clean_name(it.get("code")) or None
                active = True
                if not name:
                    name = description or ""
                if not name:
                    name, active = f"{NO_NAME} — أكسس {access_id}", False
                    report.no_name.append(access_id)
                name = _clip(name, 200)
                category_id = shop_map.get(int(it["shop_id"])) if it.get("shop_id") is not None else None
                if category_id is None:
                    report.no_category += 1
                base, n = name, 1
                while (category_id, name.lower()) in taken:
                    n += 1
                    suffix = f" ({n})"
                    name = base[: 200 - len(suffix)] + suffix
                if n > 1:
                    report.renamed.append((access_id, name))
                taken.add((category_id, name.lower()))
                if description and description.lower() == base.lower():
                    description = None
                notes = None
                if old_code and old_code.lower() not in (base.lower(), (description or "").lower()):
                    notes = f"الكود القديم في الأكسس: {old_code}"
                unit_code = map_unit(it.get("unit"))
                report.units[unit_code] = report.units.get(unit_code, 0) + 1
                brand = it.get("brand_id")
                repo.insert_item(tx, {
                    "seq": seq, "name": name, "description": _clip(description, 500),
                    "category_id": category_id, "brand_id": brand_map.get(int(brand)) if brand is not None else None,
                    "unit_id": units[unit_code], "tax_code_id": tax_id, "notes": _clip(notes, 500),
                    "is_active": active, "access_id": access_id})
                if not report.first_code:
                    report.first_code = format_code(seq)
                report.last_code = format_code(seq)
                seq += 1
                report.items_created += 1
            if report.items_created or report.brands_created:
                self.audit.record(tx, action="create", entity="inv.items", entity_id=None,
                                  entity_label="نقل من الأكسس",
                                  record_label=f"نقل {report.items_created} صنف و{report.brands_created} ماركة من الأكسس",
                                  extra={"report": report.lines()})
        return report


# ======================================================================================================
# المرحلة 11 — البيانات الأساسية (طلب المستخدم 2026-12-10: «امسح التجريبي وانقل بيانات الأكسس»)
#
# * **العملاء** (``customer``) و**الموردين** (``supplier``): على المجموعة النظامية («عملاء — عام» / «موردين — عام»)
#   بشروطها (الضريبة · مدة السداد · العملة) · الكود بالترتيب من آخر كود · ``VAT Number`` ← رقم التسجيل الضريبي ·
#   الإيميل الغلط بيروح للملاحظات · الاسم المتكرر بياخد « (2)» · المورد ``Freaze`` ← موقوف.
#   (أرصدة أول المدة في الأكسس كلها صفر — مابتتنقلش هنا.)
# * **الموظفين** (``TbEMP``): «مندوب» لو عليه فواتير · «بياخد عهدة» لو عليه عهدة في الأكسس.
# * **الخزينة**: الأكسس فيه خزنة واحدة من غير جدول ← «الخزينة الرئيسية» على حساب 110101 (اللي في الدليل).
# * **البنوك** (``TBANK``): كل سطر بنك + حساب جاري بالجنيه برقم حسابه (والحساب في الدليل بيتعمل لوحده تحت 1102)
#   ← «البنك الافتراضي» بيتنقل على أول حساب لو الافتراضي مش حساب بنكي.
# * **أوامر التوريد** (``TBAMR``): الرقم = ``NAMR`` (المتكرر « (2)» · الفاضي ``AMR-<id>``) · الاسم = ``proje`` ·
#   العميل · القيمة · العملة (مصري/دولار/يورو) · شامل/غير شامل · فاتورة/بيان · **مركز التكلفة «23 التركيبات»**
#   (رد المستخدم 2026-12-10) · مفتوح.
# ======================================================================================================

CURRENCY_MAP = {"مصرى": "EGP", "مصري": "EGP", "دولار": "USD", "يورو": "EUR"}
PROJECTS_COST_CENTER = "23"
MAIN_TREASURY = "الخزينة الرئيسية"
MAIN_TREASURY_ACCOUNT = "110101"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def read_access_master(path: str) -> dict[str, Any]:
    """يقرا البيانات الأساسية من ملف الأكسس (قراية بس)."""
    import pyodbc  # noqa: PLC0415 - مطلوب للنقل بس

    conn = pyodbc.connect(f"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};ReadOnly=1")
    try:
        cur = conn.cursor()

        def rows(sql: str) -> list[dict[str, Any]]:
            cur.execute(sql)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        def renamed(data: list[dict[str, Any]], extra: dict[str, str]) -> list[dict[str, Any]]:
            names = {"adress": "address", "VAT Number": "vat", "Contact": "contact", "Mail": "email", **extra}
            return [{names.get(k, k): v for k, v in r.items()} for r in data]

        def ids(sql: str) -> set[int]:
            return {int(r[0]) for r in cur.execute(sql).fetchall() if r[0] is not None}

        return {
            # الأكسس بيرفض alias بنفس اسم العمود («Contact AS contact») ← بنغيّر الأسماء هنا
            "customers": renamed(rows("SELECT id, customer, mobile, adress, [VAT Number], Contact, Mail "
                                      "FROM customer ORDER BY id"), {"customer": "name"}),
            "suppliers": renamed(rows("SELECT id, companyname, mobile, adress, [VAT Number], Contact, Mail, Freaze "
                                      "FROM supplier ORDER BY id"), {"companyname": "name", "Freaze": "frozen"}),
            "employees": renamed(rows("SELECT id, Name123, Phone, adress FROM TbEMP ORDER BY id"),
                                 {"Name123": "name", "Phone": "phone"}),
            "rep_ids": ids("SELECT DISTINCT Empid FROM sallesHead") | ids("SELECT DISTINCT Empid FROM purchaseHead"),
            "custody_ids": ids("SELECT DISTINCT Emp_id FROM Tb3hoda") | ids("SELECT DISTINCT Emp_id FROM TbTAswia"),
            "banks": rows("SELECT id, BANAKNAM AS name, adress AS address, NUMBERHISSAb AS account_number, "
                          "Numberiban AS iban, NUMSOFTCODE AS swift FROM TBANK ORDER BY id"),
            "projects": renamed(rows("SELECT ID, NAMR, cus_id, Qimat, Notes, Currancy1, TypDar, type123, proje "
                                     "FROM TBAMR ORDER BY ID"),
                                {"ID": "id", "NAMR": "code", "cus_id": "customer_id", "Qimat": "amount",
                                 "Notes": "notes", "Currancy1": "currency", "TypDar": "inclusive",
                                 "type123": "doc_kind", "proje": "name"}),
        }
    finally:
        conn.close()


def tax_text(value: Any) -> str | None:
    """رقم التسجيل الضريبي من الأكسس (متخزن Double ← 123456789.0) ← «123456789» (والصفر = مفيش)."""
    if value in (None, ""):
        return None
    if isinstance(value, float):
        if value <= 0:
            return None
        value = int(value) if value.is_integer() else value
    text = "".join(str(value).split())
    return text[:30] or None


def _unique_name(name: str, taken: set[str], size: int) -> str:
    base, n = name, 1
    while name.lower() in taken:
        n += 1
        suffix = f" ({n})"
        name = base[: size - len(suffix)] + suffix
    taken.add(name.lower())
    return name


@dataclass
class MasterReport:
    customers: int = 0
    suppliers: int = 0
    employees: int = 0
    banks: int = 0
    treasury: bool = False
    projects: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    renamed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"العملاء: {self.customers} · الموردين: {self.suppliers} · الموظفين: {self.employees}",
               f"الخزينة: {'اتعملت' if self.treasury else 'كانت موجودة'} · البنوك: {self.banks} · "
               f"أوامر التوريد: {self.projects}"]
        if self.skipped:
            out.append("اتعدّوا (اتنقلوا قبل كده): " + " · ".join(f"{k} {v}" for k, v in self.skipped.items()))
        if self.renamed:
            out.append(f"أسماء / أرقام متكررة اتزوّد عليها رقم: {len(self.renamed)}")
        out.extend(self.notes)
        return out


class _MasterImport:
    """نقل البيانات الأساسية جوه ``Tx`` واحد (الخزينة والبنوك من خلال خدماتهم = savepoint جوه نفس الـ Tx)."""

    def __init__(self, service: "AccessImportService", tx, data: dict[str, Any], report: MasterReport) -> None:
        self.s, self.tx, self.data, self.report = service, tx, data, report
        self.repo = service.repository

    def _skip(self, key: str) -> None:
        self.report.skipped[key] = self.report.skipped.get(key, 0) + 1

    def _contact(self, r: dict[str, Any], label: str) -> dict[str, Any]:
        email = clean_name(r.get("email")) or None
        notes = None
        if email and (len(email) > 120 or not _EMAIL_RE.match(email)):
            notes, email = f"الإيميل في الأكسس: {email}", None
        return {"mobile": _clip(clean_name(r.get("mobile")) or None, 30),
                "address": _clip(clean_name(r.get("address")) or None, 300),
                "contact_person": _clip(clean_name(r.get("contact")) or None, 120),
                "email": email, "notes": _clip(notes, 500)}

    def _tax(self, value: Any, taken: set[str], who: str) -> tuple[str | None, str | None]:
        tax = tax_text(value)
        if tax is None:
            return None, None
        norm = "".join(ch for ch in tax.lower() if ch.isalnum())
        if norm in taken:
            self.report.notes.append(f"رقم ضريبي متكرر ({who}) اتحط في الملاحظات")
            return None, f"الرقم الضريبي في الأكسس: {tax} (متكرر)"
        taken.add(norm)
        return tax, None

    def customers(self) -> None:
        repo, tx = self.repo, self.tx
        done = repo.access_ids(tx, "party.customers")
        names, taxes = repo.names(tx, "party.customers"), repo.tax_numbers(tx, "party.customers")
        group = repo.system_group(tx, "party.customer_groups")
        code = repo.next_customer_code(tx)
        for r in self.data.get("customers", []):
            if int(r["id"]) in done:
                self._skip("عملاء")
                continue
            name = _clip(clean_name(r.get("name")) or f"عميل أكسس {r['id']}", 200)
            final = _unique_name(name, names, 200)
            if final != name:
                self.report.renamed.append(final)
            row = {"code": str(code), "name_ar": final, "group_id": group["id"],
                   "payment_terms_days": group["payment_terms_days"], "credit_limit": 0,
                   "currency_code": group["currency_code"], "vat_tax_code_id": group["vat_tax_code_id"],
                   "wht_tax_code_id": group["wht_tax_code_id"], "access_id": int(r["id"]), **self._contact(r, "عميل")}
            row["tax_reg_no"], extra = self._tax(r.get("vat"), taxes, "عميل")
            if extra:
                row["notes"] = _clip("\n".join(x for x in (row["notes"], extra) if x), 500)
            repo.insert_customer(tx, row)
            code += 1
            self.report.customers += 1

    def suppliers(self) -> None:
        repo, tx = self.repo, self.tx
        done = repo.access_ids(tx, "party.suppliers")
        names, taxes = repo.names(tx, "party.suppliers"), repo.tax_numbers(tx, "party.suppliers")
        group = repo.system_group(tx, "party.supplier_groups")
        seq = repo.next_seq(tx, "party.suppliers")
        for r in self.data.get("suppliers", []):
            if int(r["id"]) in done:
                self._skip("موردين")
                continue
            name = _clip(clean_name(r.get("name")) or f"مورد أكسس {r['id']}", 200)
            final = _unique_name(name, names, 200)
            if final != name:
                self.report.renamed.append(final)
            row = {"seq": seq, "name_ar": final, "group_id": group["id"],
                   "payment_terms_days": group["payment_terms_days"], "currency_code": group["currency_code"],
                   "vat_tax_code_id": group["vat_tax_code_id"], "wht_tax_code_id": group["wht_tax_code_id"],
                   "is_active": not bool(r.get("frozen")), "access_id": int(r["id"]), **self._contact(r, "مورد")}
            row["tax_reg_no"], extra = self._tax(r.get("vat"), taxes, "مورد")
            if extra:
                row["notes"] = _clip("\n".join(x for x in (row["notes"], extra) if x), 500)
            repo.insert_supplier(tx, row)
            seq += 1
            self.report.suppliers += 1

    def employees(self) -> None:
        repo, tx = self.repo, self.tx
        done = repo.access_ids(tx, "party.employees")
        names = repo.names(tx, "party.employees")
        seq = repo.next_seq(tx, "party.employees")
        reps, custody = set(self.data.get("rep_ids", ())), set(self.data.get("custody_ids", ()))
        for r in self.data.get("employees", []):
            aid = int(r["id"])
            if aid in done:
                self._skip("موظفين")
                continue
            name = _clip(clean_name(r.get("name")) or f"موظف أكسس {aid}", 120)
            final = _unique_name(name, names, 120)
            if final != name:
                self.report.renamed.append(final)
            repo.insert_employee(tx, {
                "seq": seq, "name_ar": final, "mobile": _clip(clean_name(r.get("phone")) or None, 30),
                "address": _clip(clean_name(r.get("address")) or None, 300),
                "is_sales_rep": aid in reps, "takes_custody": aid in custody, "access_id": aid})
            seq += 1
            self.report.employees += 1

    def treasury(self) -> None:
        from app.services.treasury_service import TreasuryService  # noqa: PLC0415

        if self.repo.treasury_by_name(self.tx, MAIN_TREASURY):
            return
        account = self.repo.account_id_by_code(self.tx, MAIN_TREASURY_ACCOUNT)
        data = {"name_ar": MAIN_TREASURY, "name_en": "Main Cash Box", "currency_code": "EGP", "is_active": True,
                "notes": "خزينة الأكسس (كانت خزنة واحدة من غير جدول)"}
        data.update({"account_mode": "pick", "account_id": account} if account else {"account_mode": "auto"})
        TreasuryService(self.s.db).save_treasury(None, data)
        self.report.treasury = True

    def banks(self) -> None:
        from app.services.bank_service import BankService  # noqa: PLC0415

        repo, tx = self.repo, self.tx
        service = BankService(self.s.db)
        done = repo.access_ids(tx, "cash.bank_accounts")
        for r in self.data.get("banks", []):
            aid = int(r["id"])
            if aid in done:
                self._skip("بنوك")
                continue
            name = clean_name(r.get("name")) or f"بنك أكسس {aid}"
            bank = repo.bank_by_name(tx, name)
            bank_id = int(bank["id"]) if bank else service.save_bank(None, {
                "name_ar": name, "address": clean_name(r.get("address")) or None,
                "swift_code": clean_name(r.get("swift")) or None, "is_active": True})
            number = clean_name(r.get("account_number")) or f"ACCESS-{aid}"
            account_id = service.save_account(None, {
                "bank_id": bank_id, "account_type": "current", "currency_code": "EGP", "account_number": number,
                "iban": clean_name(r.get("iban")) or None, "is_active": True, "account_mode": "auto",
                "notes": "من الأكسس"})
            repo.set_bank_account_access_id(tx, account_id, aid)
            self.report.banks += 1
        current = repo.default_account(tx, "bank")
        if not repo.is_bank_account_gl(tx, current):
            first = repo.access_map(tx, "cash.bank_accounts")
            if first:
                repo.set_default_account(tx, "bank", repo.bank_account_gl(tx, first[min(first)]))
                self.report.notes.append("«البنك الافتراضي» اتنقل على أول بنك من الأكسس")

    def projects(self) -> None:
        repo, tx = self.repo, self.tx
        done = repo.access_ids(tx, "acc.projects")
        codes = repo.project_codes(tx)
        center = repo.cost_center_id(tx, PROJECTS_COST_CENTER)
        if center is None:
            raise RuntimeError(f"مركز التكلفة {PROJECTS_COST_CENTER} مش موجود — مينفعش أنقل أوامر التوريد.")
        customers = repo.access_map(tx, "party.customers")
        for r in self.data.get("projects", []):
            aid = int(r["id"])
            if aid in done:
                self._skip("أوامر توريد")
                continue
            code = clean_name(r.get("code")) or f"AMR-{aid}"
            final = _unique_name(_clip(code, 30), codes, 30)
            if final != code:
                self.report.renamed.append(final)
            name = _clip(clean_name(r.get("name")) or code, 200)
            currency = CURRENCY_MAP.get(clean_name(r.get("currency")), "EGP")
            inclusive = clean_name(r.get("inclusive"))
            kind = clean_name(r.get("doc_kind"))
            cust = r.get("customer_id")
            repo.insert_project(tx, {
                "code": final, "name": name, "customer_id": customers.get(int(cust)) if cust is not None else None,
                "cost_center_id": center, "amount": abs(round(float(r.get("amount") or 0), 2)),
                "currency_code": currency, "tax_inclusive": inclusive != "غير شامل",
                "doc_kind": "statement" if kind == "بيان" else "invoice",
                "notes": _clip(clean_name(r.get("notes")) or None, 500), "status": "open", "access_id": aid})
            self.report.projects += 1


def _import_master(self: "AccessImportService", data: dict[str, Any]) -> MasterReport:
    report = MasterReport()
    with self.db.atomic() as tx:
        self.repository.lock_master(tx)
        job = _MasterImport(self, tx, data, report)
        job.employees()
        job.customers()
        job.suppliers()
        job.treasury()
        job.banks()
        job.projects()
        if any((report.customers, report.suppliers, report.employees, report.banks, report.projects,
                report.treasury)):
            self.audit.record(tx, action="create", entity="party.customers", entity_id=None,
                              entity_label="نقل من الأكسس", record_label="نقل البيانات الأساسية من الأكسس",
                              extra={"report": report.lines()})
    return report
