"""تحديث البيانات الأساسية لما ييجي ملف أكسس أحدث (المرحلة 11): النقل بيعدّي اللي اتنقل قبل كده، فاللي **اتعدّل أو
اتمسح في الأكسس نفسه** بين الملفين بيتطبّق من هنا.

* المقارنة بين **الملفين** مش بين الأكسس والقاعدة ← اللي المستخدم عدّله من البرنامج مابيتلمسش.
* **الأصناف:** الاسم والوصف والنوع والماركة بنفس قواعد النقل · **الموردين والعملاء:** الاسم والموبايل والعنوان والمسؤول
  والرقم الضريبي · **أوامر التوريد:** العميل · **الموظفين:** اللي بقى عليه عهدة أو فواتير بياخد الدور (مابيتشالش).
* **الصنف الممسوح من الأكسس** بيتمسح (سطوره بتتساب برّه زي الأكسس) — ولازم الحركات تكون اتمسحت الأول
  (``reset_movements``)، ولو عليه أي حركة بيفضل ويتكتب في التقرير.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.database.db import Database, get_db
from app.repositories.access_import_repository import AccessImportRepository
from app.services.access_import_service import DROP_CATEGORIES, _clip, tax_text
from app.services.audit_service import AuditService
from app.services.brand_service import clean_name

PARTY_FIELDS = {"name": ("name_ar", 200), "mobile": ("mobile", 30), "address": ("address", 300),
                "contact": ("contact_person", 120)}


@dataclass
class RefreshReport:
    updated: dict[str, int] = field(default_factory=dict)
    deleted_items: list[str] = field(default_factory=list)
    kept_items: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = ["اتعدّل زي الأكسس: " + (" · ".join(f"{k} {v}" for k, v in self.updated.items()) or "مفيش"),
               f"أصناف اتمسحت من الأكسس واتمسحت: {len(self.deleted_items)}"]
        if self.kept_items:
            out.append(f"⚠ أصناف اتمسحت من الأكسس وعليها حركة هنا (فضلت): {' · '.join(self.kept_items)}")
        if self.gone:
            out.append(f"⚠ اتمسحوا من الأكسس وفضلوا هنا: {' · '.join(self.gone)}")
        return out


def _pairs(old: list[dict], new: list[dict]) -> list[tuple[dict, dict]]:
    """السجلات الموجودة في الملفين واتغيّر فيها حاجة: [(القديم، الجديد)]."""
    before = {int(r["id"]): r for r in old}
    return [(before[int(r["id"])], r) for r in new if int(r["id"]) in before and before[int(r["id"])] != r]


class AccessRefresh:
    def __init__(self, db: Database | None = None, repository: AccessImportRepository | None = None) -> None:
        self.db = db or get_db()
        self.repo = repository or AccessImportRepository()
        self.audit = AuditService(self.db)

    def run(self, old: dict[str, Any], new: dict[str, Any]) -> RefreshReport:
        """``old`` و``new`` = ``read_access`` + ``read_access_master`` لكل ملف. transaction واحد (يا كله يا مفيش)."""
        report = RefreshReport()
        with self.db.atomic() as tx:
            self.repo.lock(tx)
            self.repo.lock_master(tx)
            self._items(tx, old, new, report)
            for key, table, title in (("customers", "party.customers", "عملاء"),
                                      ("suppliers", "party.suppliers", "موردين")):
                self._parties(tx, table, title, old[key], new[key], report)
            self._projects(tx, old["projects"], new["projects"], report)
            self._roles(tx, old, new, report)
            if report.updated or report.deleted_items:
                self.audit.record(tx, action="update", entity="inv.items", entity_id=None, entity_label="نقل من الأكسس",
                                  record_label="تحديث البيانات الأساسية من ملف أكسس أحدث", extra={"report": report.lines()})
        return report

    def _count(self, report: RefreshReport, title: str) -> None:
        report.updated[title] = report.updated.get(title, 0) + 1

    def _items(self, tx, old: dict, new: dict, report: RefreshReport) -> None:
        rows = {int(r["access_id"]): r for r in self.repo.items(tx) if r["access_id"] is not None}
        taken = {(r["category_id"], r["name"].lower()): r["id"] for r in self.repo.items(tx)}
        for access_id in sorted({int(r["id"]) for r in old["items"]} - {int(r["id"]) for r in new["items"]}):
            row = rows.pop(access_id, None)
            if row is None:
                continue
            if self.repo.delete_unused_item(tx, int(row["id"])):
                taken.pop((row["category_id"], row["name"].lower()), None)
                report.deleted_items.append(row["name"])
            else:
                report.kept_items.append(row["name"])
        cats = {(c["access_name"] or "").lower(): int(c["id"]) for c in self.repo.categories(tx) if c["access_name"]}
        shops = {int(s["id"]): " ".join(str(s.get("name") or "").split()).lower() for s in new["shops"]}
        brands = {r["name"].lower(): int(r["id"]) for r in self.repo.brands(tx)}
        brand_names = {int(b["id"]): clean_name(b.get("name"))[:120].lower() for b in new["brands"]}
        for before, after in _pairs(old["items"], new["items"]):
            row = rows.get(int(after["id"]))
            if row is None:
                continue
            values: dict[str, Any] = {}
            shop = shops.get(int(after["shop_id"])) if after.get("shop_id") is not None else None
            category = cats.get(shop) if shop and shop not in DROP_CATEGORIES else None
            if before.get("shop_id") != after.get("shop_id"):
                values["category_id"] = category
            else:
                category = row["category_id"]
            name = _clip(clean_name(after.get("name")) or clean_name(after.get("description")), 200)
            old_name = _clip(clean_name(before.get("name")) or clean_name(before.get("description")), 200)
            if name and (name != old_name or category != row["category_id"]):
                final, n = name, 1
                while taken.get((category, final.lower()), row["id"]) != row["id"]:
                    n += 1
                    final = f"{name[:200 - len(f' ({n})')]} ({n})"
                taken.pop((row["category_id"], row["name"].lower()), None)
                taken[(category, final.lower())] = row["id"]
                values["name"] = final
            if name != old_name or clean_name(before.get("description")) != clean_name(after.get("description")):
                text = clean_name(after.get("description")) or None
                values["description"] = None if text and name and text.lower() == name.lower() else _clip(text, 500)
            if before.get("brand_id") != after.get("brand_id"):
                brand = after.get("brand_id")
                name_key = brand_names.get(int(brand)) if brand is not None else None
                if name_key and name_key not in brands:                 # ماركة جديدة في نفس الملف
                    label = next(clean_name(b["name"])[:120] for b in new["brands"] if int(b["id"]) == int(brand))
                    brands[name_key] = self.repo.insert_brand(tx, self.repo.next_brand_seq(tx), label, "من الأكسس")
                values["brand_id"] = brands.get(name_key)
            if values:
                self.repo.update_row(tx, "inv.items", int(row["id"]), values)
                self._count(report, "أصناف")

    def _parties(self, tx, table: str, title: str, old: list[dict], new: list[dict], report: RefreshReport) -> None:
        ids = self.repo.access_map(tx, table)
        names, taxes = self.repo.names(tx, table), self.repo.tax_numbers(tx, table)
        for before, after in _pairs(old, new):
            row_id = ids.get(int(after["id"]))
            if row_id is None:
                continue
            values = {col: _clip(clean_name(after.get(key)) or None, size) for key, (col, size) in PARTY_FIELDS.items()
                      if clean_name(before.get(key)) != clean_name(after.get(key))}
            name = values.pop("name_ar", None)
            if name and name.lower() not in names:
                values["name_ar"] = name
            tax = tax_text(after.get("vat"))
            if tax != tax_text(before.get("vat")) and (tax is None or tax not in taxes):
                values["tax_reg_no"] = tax
            if values:
                self.repo.update_row(tx, table, row_id, values)
                self._count(report, title)
        here = {int(r["id"]) for r in new}
        report.gone += [f"{title} {i}" for i in sorted({int(r["id"]) for r in old} - here) if i in ids]

    def _projects(self, tx, old: list[dict], new: list[dict], report: RefreshReport) -> None:
        ids, customers = self.repo.access_map(tx, "acc.projects"), self.repo.access_map(tx, "party.customers")
        for before, after in _pairs(old, new):
            row_id, customer = ids.get(int(after["id"])), after.get("customer_id")
            if row_id is None or before.get("customer_id") == customer:
                continue
            self.repo.update_row(tx, "acc.projects", row_id,
                                 {"customer_id": customers.get(int(customer)) if customer is not None else None})
            self._count(report, "أوامر توريد")

    def _roles(self, tx, old: dict, new: dict, report: RefreshReport) -> None:
        ids = self.repo.access_map(tx, "party.employees")
        for key, column in (("custody_ids", "takes_custody"), ("rep_ids", "is_sales_rep")):
            for access_id in sorted(set(new[key]) - set(old[key])):
                if access_id in ids:                                   # الموظف الجديد بياخد دوره مع ``master``
                    self.repo.update_row(tx, "party.employees", ids[access_id], {column: True})
                    self._count(report, "أدوار موظفين")
