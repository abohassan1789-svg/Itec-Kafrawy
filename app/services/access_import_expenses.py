"""نقل المصروفات والعهد من الأكسس (المرحلة 11 — ردود المستخدم 2026-12-10: «انقلها» · «اعمل أنواع جديدة بالأسامي دي» ·
«اربطه» بأمر التوريد المكتوب في البيان).

* ``expen`` (كلها كاش من «الخزينة الرئيسية» زي ``Q_kaz_Acc11``): ``TypeEXP`` 1–10 ← الأنواع العشرة اللي اتنقلت
  (EXT-001…010 بنفس الترتيب) · 11–21 (اتمسحت من ``typeExpens`` في الأكسس) ← **أنواع جديدة** بالأسامي اللي تحت، كل نوع
  على حساب مصروف جديد (العمولات تحت 53 والباقي تحت 52) · من غير نوع ← «مصاريف عامة» · المستلم = ``type12`` ·
  رقم الإيصال = ``NumberEx`` · من غير ض.ق.م · أمر التوريد لو رقمه (``IC99-001``) مكتوب في البيان وموجود ومش متكرر ·
  النوع اللي حسابه بيطلب مركز تكلفة (أمر توريد) ومالقيناش أمر ← «مصاريف عامة» (ويتكتب في التقرير).
* ``Tb3hoda`` ← **صرف عهدة** من الخزينة للموظف · ``TbTAswia`` ← **تسوية** على العهد المفتوحة للموظف: «رد باقي العهدة»
  (أو ``AmountADD``) = فلوس راجعة للخزينة · غير كده بند مصروف («ضيافة» ← إكراميات · الباقي ← مستلزمات الورشة والتشغيل).
* كله بالترتيب الزمني وكل مستند في transaction لوحده بيتعلّم بـ ``access_ref``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from app.database.db import Database, get_db
from app.repositories.access_expenses_repository import AccessExpensesRepository
from app.services.access_import_cash import money
from app.services.access_import_docs import as_int, fix_date
from app.services.brand_service import clean_name

# رقم النوع في الأكسس ← (الاسم، كود الحساب الأب)
NEW_TYPES = {11: ("عمولات", "53"), 12: ("أجور تركيبات وعمالة", "52"), 13: ("مرتبات وبدلات", "52"),
             14: ("أدوات مكتبية ومستلزمات كمبيوتر", "52"), 15: ("مصاريف إدارية وعمومية", "52"),
             16: ("تأمين طبي", "52"), 17: ("تأمينات اجتماعية", "52"), 18: ("رسوم حكومية", "52"),
             19: ("تحويلات ومقاولين", "52"), 20: ("مكافآت", "52"), 21: ("مستلزمات ورشة وتشغيل", "52")}
# الأكسس رجّع بعد كده أرقام 11–14 بأسامي تانية ← المصروف اللي بتاريخ النوع الجديد أو بعده بياخد الاسم الجديد
RENUMBERED = {"فواتير مياه": 7, "مرتبات": 13, "عمولات": 11, "رسوم": 18}
GENERAL_TYPE = 3                       # «مصاريف عامة» (EXT-003)
HOSPITALITY_TYPE = 6                   # «إكراميات» (EXT-006)
PROJECT_RE = re.compile(r"\b(IC\d{2}-\d{3})\b", re.IGNORECASE)


def read_access_expenses(path: str) -> dict[str, list[dict[str, Any]]]:
    import pyodbc  # noqa: PLC0415 - مطلوب للنقل بس

    conn = pyodbc.connect(f"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};ReadOnly=1")
    try:
        cur = conn.cursor()

        def rows(sql: str) -> list[dict[str, Any]]:
            cur.execute(sql)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        return {"types": rows("SELECT id, [date] AS d, [expenses typeH] AS name FROM typeExpens WHERE id > 10"),
                "expen": rows("SELECT id, [date] AS d, Amount, data, type12, TypeEXP, NumberEx FROM expen"),
                "Tb3hoda": rows("SELECT id, date123, Emp_id, Amount, bian FROM Tb3hoda"),
                "TbTAswia": rows("SELECT id, date123, Emp_id, Amount, bian, AmountADD FROM TbTAswia")}
    finally:
        conn.close()


@dataclass
class ExpensesReport:
    expenses: int = 0
    expenses_total: Decimal = Decimal(0)
    types_created: list[str] = field(default_factory=list)
    linked_projects: int = 0
    disbursements: int = 0
    settlements: int = 0
    skipped_done: int = 0
    moved_to_general: list[str] = field(default_factory=list)
    not_imported: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"المصروفات: {self.expenses} ({self.expenses_total:,.2f}) · مربوطة بأمر توريد: {self.linked_projects}",
               f"أنواع مصروفات جديدة: {len(self.types_created)}" + (" — " + " · ".join(self.types_created)
                                                                     if self.types_created else ""),
               f"العهد: صرف {self.disbursements} · تسوية {self.settlements}"]
        if self.moved_to_general:
            out.append("نوعها بيطلب أمر توريد ومالهاش ← «مصاريف عامة»: " + " · ".join(self.moved_to_general))
        if self.skipped_done:
            out.append(f"اتعدّوا (اتنقلوا قبل كده): {self.skipped_done}")
        if self.not_imported:
            out.append(f"مااتنقلش: {len(self.not_imported)} — " + " · ".join(self.not_imported[:20]))
        return out


class AccessExpensesImport:
    def __init__(self, db: Database | None = None, repository: AccessExpensesRepository | None = None,
                 progress: Callable[[str], None] | None = None) -> None:
        from app.services.custody_service import CustodyService  # noqa: PLC0415
        from app.services.expense_service import ExpenseService  # noqa: PLC0415
        from app.services.expense_type_service import ExpenseTypeService  # noqa: PLC0415

        self.db = db or get_db()
        self.repo = repository or AccessExpensesRepository()
        self.progress = progress or (lambda _m: None)
        self.expenses, self.types, self.custody = ExpenseService(self.db), ExpenseTypeService(self.db), \
            CustodyService(self.db)

    def _type_map(self, report: ExpensesReport) -> dict[int, int]:
        """رقم النوع في الأكسس ← نوع المصروف في البرنامج (والجديد بيتعمل بحسابه)."""
        out = {n: tid for n, tid in self.repo.types_by_seq(self.db).items() if 1 <= n <= 10}
        for n, (name, parent) in NEW_TYPES.items():
            tid = self.repo.type_by_name(self.db, name)
            if tid is None:
                tid = self.types.save_type(None, {"name_ar": name, "account_mode": "auto",
                                                  "account_parent_id": self.repo.account_id(self.db, parent)})
                report.types_created.append(name)
            out[n] = tid
        return out

    def run(self, data: dict[str, list[dict]]) -> ExpensesReport:
        report = ExpensesReport()
        types = self._type_map(report)
        done = self.repo.done_refs(self.db)
        renumbered = {int(t["id"]): (fix_date(t.get("d"))[0], RENUMBERED.get(clean_name(t.get("name")), GENERAL_TYPE))
                      for t in data.get("types", [])}
        treasury = self.repo.main_treasury(self.db)
        projects = self.repo.project_codes(self.db)
        employees = self.repo.employees(self.db)
        needs_center = self.repo.types_needing_cost_center(self.db)
        queue = []
        for r in data.get("expen", []):
            queue.append((fix_date(r.get("d"))[0], 0, f"expen:{r['id']}", r))
        for r in data.get("Tb3hoda", []):
            queue.append((fix_date(r.get("date123"))[0], 1, f"Tb3hoda:{r['id']}", r))
        for r in data.get("TbTAswia", []):
            queue.append((fix_date(r.get("date123"))[0], 2, f"TbTAswia:{r['id']}", r))
        queue = [q for q in queue if q[0] is not None or report.not_imported.append(f"{q[2]} (من غير تاريخ)")]
        queue.sort(key=lambda q: (q[0], q[1], q[2]))
        for day, order, ref, r in queue:
            if ref in done:
                report.skipped_done += 1
                continue
            text = clean_name(r.get("data") or r.get("bian"))
            amount = money(r.get("Amount"))
            if amount <= 0:
                report.not_imported.append(f"{ref} (مبلغ)")
                continue
            try:
                with self.db.atomic() as tx:
                    if order == 0:
                        type_no = as_int(r.get("TypeEXP"))
                        since, now = renumbered.get(type_no, (None, None))
                        type_id = types.get(now if since and day >= since else type_no, types[GENERAL_TYPE])
                        codes = {c.upper() for c in PROJECT_RE.findall(text)}
                        project = projects.get(codes.pop()) if len(codes) == 1 else None
                        if project is None and type_id in needs_center:     # حسابه بيطلب أمر توريد ← «مصاريف عامة»
                            type_id = types[GENERAL_TYPE]
                            report.moved_to_general.append(ref)
                        payload = {"expense_date": day, "expense_type_id": type_id, "amount": str(amount),
                                   "has_vat": False, "currency_code": "EGP", "source_kind": "treasury",
                                   "treasury_id": treasury, "payee": (clean_name(r.get("type12")) or None),
                                   "receipt_no": clean_name(str(r.get("NumberEx") or "")) or None,
                                   "description": (f"من الأكسس — expen {r['id']}" + (f" — {text}" if text else ""))[:500],
                                   "alloc_mode": "single" if project else "none", "project_id": project}
                        doc = self.expenses.save_draft(None, payload)
                        self.repo.set_ref(tx, "exp.expenses", doc, ref)
                        self.expenses.post(doc)
                        report.expenses += 1
                        report.expenses_total += amount
                        report.linked_projects += bool(project)
                        continue
                    emp = employees.get(as_int(r.get("Emp_id")))
                    if emp is None:
                        raise RuntimeError(f"الموظف {r.get('Emp_id')} مش موجود")
                    desc = (f"من الأكسس — {ref}" + (f" — {text}" if text else ""))[:300]
                    if order == 1:
                        doc = self.custody.save_disbursement(None, {
                            "disb_date": day, "employee_id": emp, "amount": str(amount), "source_kind": "treasury",
                            "treasury_id": treasury, "purpose": "custody", "description": desc})
                        self.repo.set_ref(tx, "cash.custody_disbursements", doc, ref)
                        self.custody.post_disbursement(doc)
                        report.disbursements += 1
                    else:
                        if "رد" in text and "خزين" in text:
                            line = {"line_kind": "return", "amount": str(amount), "return_kind": "treasury",
                                    "treasury_id": treasury, "description": desc}
                        else:
                            kind = HOSPITALITY_TYPE if "ضياف" in text else 21
                            line = {"line_kind": "expense", "amount": str(amount), "expense_type_id": types[kind],
                                    "description": desc}
                        lines, back = [line], money(r.get("AmountADD"))
                        if back > 0:                                   # الباقي اللي رجع الخزينة مع نفس التسوية
                            lines.append({"line_kind": "return", "amount": str(back), "return_kind": "treasury",
                                          "treasury_id": treasury, "description": desc})
                        custody_ids = [c["id"] for c in self.custody.open_custodies(emp)]
                        doc = self.custody.save_settlement(None, {
                            "settle_date": day, "employee_id": emp, "custody_ids": custody_ids, "lines": lines,
                            "description": desc})
                        self.repo.set_ref(tx, "cash.custody_settlements", doc, ref)
                        self.custody.post_settlement(doc)
                        report.settlements += 1
            except Exception as exc:
                raise RuntimeError(f"{ref} بتاريخ {day}: {exc}") from exc
        return report
