"""نقل الشيكات / التحويلات **غير المدفوعة** من الأكسس (المرحلة 11 — رد المستخدم 2026-12-10: «سجّلها في شاشة الشيكات»).

* ``shikatCus`` «غير مدفوع» ← **شيك وارد مسودة** في «شيكات العملاء» (رد المستخدم 2026-12-24: الأكسس مابيخصمهوش من
  العميل ← الرصيد يطابق، ولما يتدفع: «ترحيل» وبعدين «تم التحصيل») · تاريخه يوم النقل عشان السنين القديمة مقفولة،
  وتاريخه في الأكسس مكتوب في البيان · بنك الساحب = البنك اللي كان متسجّل عليه في الأكسس.
* ``shikatres`` «غير مدفوع» ← **شيك صادر** في «شيكات الموردين» مترحّل = **مصدر** (مدين المورد / دائن أوراق الدفع) من
  الحساب البنكي بتاعه (زي كشف المورد في الأكسس اللي كان بيخصمه).
* التاريخ = تاريخ السند ولو فاضي ← تاريخ الصرف · الاستحقاق = تاريخ الصرف (ومش قبل تاريخ الشيك) · رقم الشيك
  من الأكسس (أول 30 حرف والباقي في البيان) ولو فاضي ``ACC-<id>`` · الشيك من غير مبلغ (سطور فاضية في الأكسس) مابيتنقلش.
* كل شيك في transaction لوحده بيتعلّم بـ ``access_ref`` (التشغيل تاني بيكمّل).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.access_cheques_repository import AccessChequesRepository
from app.services.access_import_cash import money
from app.services.access_import_docs import as_int, fix_date
from app.services.brand_service import clean_name


def read_access_cheques(path: str) -> dict[str, list[dict[str, Any]]]:
    import pyodbc  # noqa: PLC0415 - مطلوب للنقل بس

    conn = pyodbc.connect(f"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};ReadOnly=1")
    try:
        cur = conn.cursor()

        def rows(sql: str) -> list[dict[str, Any]]:
            cur.execute(sql)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        return {"shikatCus": rows("SELECT id, sanad_date, datesarf, cus_id AS party, amount1, type1, BAnk, TypeHar, "
                                  "NumberSH FROM shikatCus"),
                "shikatres": rows("SELECT id, sanad_date, datesarf, res_id AS party, amount1, type1, BAnk, TypeHar, "
                                  "NumberSH FROM shikatres")}
    finally:
        conn.close()


@dataclass
class ChequesReport:
    done: dict[str, int] = field(default_factory=dict)
    amounts: dict[str, Decimal] = field(default_factory=dict)
    skipped_done: int = 0
    not_imported: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"شيكات العملاء (مسودة): {self.done.get('in', 0)} ({self.amounts.get('in', 0):,.2f}) · "
               f"شيكات الموردين (مصدرة): {self.done.get('out', 0)} ({self.amounts.get('out', 0):,.2f})"]
        if self.skipped_done:
            out.append(f"اتعدّوا (اتنقلوا قبل كده): {self.skipped_done}")
        if self.not_imported:
            out.append(f"مااتنقلش: {len(self.not_imported)} — " + " · ".join(self.not_imported[:20]))
        return out


class AccessChequesImport:
    def __init__(self, db: Database | None = None, repository: AccessChequesRepository | None = None) -> None:
        from app.services.cheque_service import ChequeService  # noqa: PLC0415

        self.db = db or get_db()
        self.repo = repository or AccessChequesRepository()
        self.services = {"in": ChequeService("in", self.db), "out": ChequeService("out", self.db)}

    def run(self, data: dict[str, list[dict]], today: dt.date | None = None) -> ChequesReport:
        today = today or dt.date.today()
        report = ChequesReport()
        parties = {"in": self.repo.parties(self.db, "party.customers"),
                   "out": self.repo.parties(self.db, "party.suppliers")}
        banks = self.repo.bank_accounts(self.db)
        done = self.repo.done_refs(self.db)
        queue = []
        for table, direction in (("shikatCus", "in"), ("shikatres", "out")):
            for r in data.get(table, []):
                if clean_name(r.get("type1")) == "مدفوع" or money(r.get("amount1")) <= 0:
                    continue                                  # المدفوع اتنقل سند · الفاضي مالوش لازمة
                ref = f"{table}:{r['id']}"
                day = fix_date(r.get("sanad_date") or r.get("datesarf"))[0]
                due = fix_date(r.get("datesarf"))[0] or day
                if day is None:
                    report.not_imported.append(f"{ref} (من غير تاريخ)")
                    continue
                queue.append((day, ref, direction, r, max(due, day)))
        queue.sort(key=lambda q: (q[0], q[1]))
        for day, ref, direction, r, due in queue:
            if ref in done:
                report.skipped_done += 1
                continue
            party = parties[direction].get(as_int(r.get("party")))
            bank = banks.get(as_int(r.get("BAnk")))
            if party is None or bank is None:
                report.not_imported.append(f"{ref} ({'الطرف' if party is None else 'البنك'} مش موجود)")
                continue
            what = clean_name(r.get("TypeHar")) or "شيك"
            amount = money(r.get("amount1"))
            number = clean_name(str(r.get("NumberSH") or "")) or f"ACC-{r['id']}"
            desc = f"من الأكسس — {what} غير مدفوع ({ref.replace(':', ' ')})"
            if len(number) > 30:                                # الرقم في الأكسس نص طويل ← أوله والباقي في البيان
                desc, number = f"{desc} — الرقم في الأكسس: {number}"[:500], number[:30].rstrip()
            if direction == "in":
                desc = f"{desc} — تاريخه في الأكسس {day}" + (f" واستحقاقه {due}" if due != day else "")
                desc, day, due = desc[:500], today, today
            payload = {"cheque_date": day, "due_date": due, "party_id": party, "amount": str(amount),
                       "cheque_no": number, "description": desc}
            payload["drawer_bank_id" if direction == "in" else "bank_account_id"] = \
                bank["bank_id"] if direction == "in" else bank["id"]
            service = self.services[direction]
            try:
                with self.db.atomic() as tx:
                    cid = service.save_draft(None, payload)
                    self.repo.set_ref(tx, cid, ref)
                    if direction == "out":                      # الوارد يفضل مسودة لحد ما يتدفع
                        service.post(cid)
            except Exception as exc:
                raise RuntimeError(f"{ref} بتاريخ {day}: {exc}") from exc
            report.done[direction] = report.done.get(direction, 0) + 1
            report.amounts[direction] = report.amounts.get(direction, Decimal(0)) + amount
        return report
