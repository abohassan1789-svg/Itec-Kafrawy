"""نقل سندات وشيكات الأكسس المدفوعة (المرحلة 11 — نفس منطق كشوف الأكسس «HissapCUSTOMER / HissaSUPPP / HissapBank»):

* ``sanadQapd`` نوع 2 (قبض كاش من عميل) ← **سند قبض** في «الخزينة الرئيسية».
* ``sanadQapd`` نوع 1 (صرف كاش لعميل) ← **قيد يومية**: مدين العملاء (بالعميل) / دائن الخزينة (مالوش شاشة سند).
* ``sanadpaid`` نوع 1 (صرف كاش لمورد) ← **سند صرف** من «الخزينة الرئيسية».
* ``sanadpaid`` نوع 2 (قبض كاش من مورد) ← **قيد يومية**: مدين الخزينة / دائن الموردين (بالمورد).
* ``shikatCus`` «مدفوع» (شيك / تحويل عميل اتحصّل) ← **سند قبض** في البنك بتاعه · ``shikatres`` «مدفوع» ← **سند صرف** من البنك.
  التاريخ = تاريخ السند ولو فاضي ← تاريخ الصرف · الفاضي (من غير مبلغ) مابيتنقلش.
* (الشيكات «غير المدفوعة» ← شاشة الشيكات «في الحافظة» — مرحلة لوحدها.)
* السند **بيتوزّع على فواتير الطرف الأقدم الأول** (اللي تاريخها لحد تاريخ السند بس) والباقي دفعة مقدمة على حسابه —
  الرصيد واحد في الحالتين، والتوزيع للأعمار.
* كله بالجنيه وبالترتيب الزمني، وكل سند / قيد في transaction لوحده بيتعلّم بـ ``access_ref`` (التشغيل تاني بيكمّل).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

from app.database.db import Database, get_db
from app.repositories.access_cash_repository import AccessCashRepository
from app.services.access_import_docs import as_int, fix_date
from app.services.brand_service import clean_name

CENT = Decimal("0.01")
LABEL = {"receipt": "سند قبض", "payment": "سند صرف", "je_customer": "صرف لعميل (قيد)",
         "je_supplier": "قبض من مورد (قيد)", "close_supplier": "تقفيل حساب مورد (قيد)",
         "close_customer": "بيع من غير نوع دفع (قيد)"}


def read_access_cash(path: str) -> dict[str, list[dict[str, Any]]]:
    import pyodbc  # noqa: PLC0415 - مطلوب للنقل بس

    conn = pyodbc.connect(f"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};ReadOnly=1")
    try:
        cur = conn.cursor()

        def rows(sql: str) -> list[dict[str, Any]]:
            cur.execute(sql)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        return {
            "sanadQapd": rows("SELECT id, san_id, sanad_date, cus_id, amount, data, notes, type_of_paument "
                              "FROM sanadQapd"),
            "sanadpaid": rows("SELECT id, san_id, sanad_date, res_id, amount, data, notes, type_of_paument "
                              "FROM sanadpaid"),
            "shikatCus": rows("SELECT id, sanad_date, datesarf, cus_id, amount1, type1, BAnk, TypeHar, NumberSH "
                              "FROM shikatCus"),
            "shikatres": rows("SELECT id, sanad_date, datesarf, res_id, amount1, type1, BAnk, TypeHar, NumberSH "
                              "FROM shikatres"),
        }
    finally:
        conn.close()


def money(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class CashReport:
    done: dict[str, int] = field(default_factory=dict)
    amounts: dict[str, Decimal] = field(default_factory=dict)
    skipped_done: int = 0
    allocated: Decimal = Decimal(0)
    not_imported: list[str] = field(default_factory=list)

    def add(self, kind: str, amount: Decimal) -> None:
        self.done[kind] = self.done.get(kind, 0) + 1
        self.amounts[kind] = self.amounts.get(kind, Decimal(0)) + amount

    def lines(self) -> list[str]:
        out = ["اتنقل: " + " · ".join(f"{LABEL[k]} {self.done.get(k, 0)} ({self.amounts.get(k, 0):,.2f})"
                                      for k in LABEL)]
        out.append(f"اتوزّع على الفواتير: {self.allocated:,.2f}")
        if self.skipped_done:
            out.append(f"اتعدّوا (اتنقلوا قبل كده): {self.skipped_done}")
        if self.not_imported:
            out.append(f"مااتنقلش: {len(self.not_imported)} — " + " · ".join(self.not_imported[:20]))
        return out


class AccessCashImport:
    def __init__(self, db: Database | None = None, repository: AccessCashRepository | None = None,
                 progress: Callable[[str], None] | None = None) -> None:
        from app.services.journal_service import JournalService  # noqa: PLC0415
        from app.services.voucher_service import VoucherService  # noqa: PLC0415

        self.db = db or get_db()
        self.repo = repository or AccessCashRepository()
        self.progress = progress or (lambda _m: None)
        self.vouchers = {"receipt": VoucherService("receipt", self.db), "payment": VoucherService("payment", self.db)}
        self.journal = JournalService(self.db)

    def _queue(self, data: dict[str, list[dict]], report: CashReport) -> list[tuple]:
        q = []
        for table, party_key, kinds in (("sanadQapd", "cus_id", {2: "receipt", 1: "je_customer"}),
                                        ("sanadpaid", "res_id", {1: "payment", 2: "je_supplier"})):
            for r in data.get(table, []):
                kind = kinds.get(as_int(r.get("type_of_paument")))
                day, _ = fix_date(r.get("sanad_date"))
                ref = f"{table}:{r['id']}"
                if kind is None or day is None or money(r.get("amount")) <= 0:
                    report.not_imported.append(f"{ref} (نوع / تاريخ / مبلغ)")
                    continue
                text = " — ".join(x for x in (clean_name(r.get("data")), clean_name(r.get("notes"))) if x)
                q.append((day, ref, kind, as_int(r.get(party_key)), money(r.get("amount")), None,
                          f"من الأكسس — {table} {r['id']}" + (f" — {text}" if text else ""),
                          clean_name(str(r.get("san_id") or "")) or None))
        for table, party_key, kind in (("shikatCus", "cus_id", "receipt"), ("shikatres", "res_id", "payment")):
            for r in data.get(table, []):
                if clean_name(r.get("type1")) != "مدفوع":
                    continue
                ref = f"{table}:{r['id']}"
                day, _ = fix_date(r.get("sanad_date") or r.get("datesarf"))
                if day is None or money(r.get("amount1")) <= 0:
                    report.not_imported.append(f"{ref} (تاريخ / مبلغ)")
                    continue
                what = clean_name(r.get("TypeHar")) or "شيك"
                no = clean_name(str(r.get("NumberSH") or ""))
                q.append((day, ref, kind, as_int(r.get(party_key)), money(r.get("amount1")), as_int(r.get("BAnk")),
                          f"من الأكسس — {what}" + (f" رقم {no}" if no else "") + f" ({table} {r['id']})", None))
        q.sort(key=lambda x: (x[0], x[1]))
        return q

    def _allocations(self, kind: str, party: int, amount: Decimal, day: dt.date) -> list[dict[str, Any]]:
        service = self.vouchers[kind]
        try:
            proposal = service.auto_allocate(party, "EGP", str(amount), order="date")
        except Exception:  # noqa: BLE001 - التوزيع اختياري (الباقي دفعة مقدمة)
            return []
        key = service.ik
        dates = self.repo.invoice_dates(self.db, kind, [int(a[key]) for a in proposal])
        return [a for a in proposal if dates.get(int(a[key])) and dates[int(a[key])] <= day]

    def run(self, data: dict[str, list[dict]]) -> CashReport:
        report = CashReport()
        with self.db.atomic() as tx:
            ctx = {"customers": self.repo.access_map(tx, "party.customers"),
                   "suppliers": self.repo.access_map(tx, "party.suppliers"),
                   "banks": self.repo.bank_map(tx), "treasury": self.repo.main_treasury(tx),
                   "treasury_account": self.repo.main_treasury_account(tx),
                   "customer_account": self.repo.control_account(tx, "party.customer_groups"),
                   "supplier_account": self.repo.control_account(tx, "party.supplier_groups"),
                   "done": self.repo.done_refs(tx)}
        queue = self._queue(data, report)
        for n, (day, ref, kind, pid, amount, bank, desc, paper) in enumerate(queue, start=1):
            if ref in ctx["done"]:
                report.skipped_done += 1
                continue
            customer_side = kind in ("receipt", "je_customer")
            party = (ctx["customers"] if customer_side else ctx["suppliers"]).get(pid)
            if party is None:
                report.not_imported.append(f"{ref} (الطرف {pid} مش موجود)")
                continue
            bank_account = None
            if bank is not None:
                bank_account = ctx["banks"].get(bank)
                if bank_account is None:
                    report.not_imported.append(f"{ref} (البنك {bank} مش موجود)")
                    continue
            try:
                with self.db.atomic() as tx:
                    if kind in ("receipt", "payment"):
                        allocations = self._allocations(kind, party, amount, day)
                        payload = {"voucher_date": day, "party_id": party, "amount": str(amount),
                                   "currency_code": "EGP", "description": desc[:500], "paper_no": paper,
                                   "source_kind": "bank" if bank_account else "treasury",
                                   "treasury_id": None if bank_account else ctx["treasury"],
                                   "bank_account_id": bank_account, "allocations": allocations}
                        service = self.vouchers[kind]
                        vid = service.save_draft(None, payload)
                        self.repo.set_voucher_ref(tx, kind, vid, ref)
                        service.post(vid)
                        report.allocated += sum((Decimal(str(a["amount"])) for a in allocations), Decimal(0))
                    else:
                        cust = kind == "je_customer"
                        party_line = {"account_id": ctx["customer_account" if cust else "supplier_account"],
                                      "party_id": party, "description": desc[:300],
                                      "debit": str(amount) if cust else "0", "credit": "0" if cust else str(amount)}
                        cash_line = {"account_id": ctx["treasury_account"], "description": desc[:300],
                                     "debit": "0" if cust else str(amount), "credit": str(amount) if cust else "0"}
                        eid = self.journal.save_draft(None, {"entry_date": day, "description": desc[:500],
                                                             "reference": ref, "lines": [party_line, cash_line]})
                        self.repo.set_entry_ref(tx, eid, ref)
                        self.journal.post(eid)
            except Exception as exc:
                raise RuntimeError(f"{ref} ({LABEL[kind]}) بتاريخ {day}: {exc}") from exc
            report.add(kind, amount)
            if n % 100 == 0:
                self.progress(f"{n:,} / {len(queue):,}")
        return report


def read_access_cash_heads(path: str) -> dict[str, dict[int, Decimal]]:
    """إجمالي رأس الفواتير النقدي في الأكسس (اللي الخزينة دفعته / استلمته فعلاً في «q-khazina»)."""
    import pyodbc  # noqa: PLC0415 - مطلوب للنقل بس

    conn = pyodbc.connect(f"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};ReadOnly=1")
    try:
        cur = conn.cursor()
        out = {}
        for kind, table in (("purchase", "purchaseHead"), ("sales", "sallesHead")):
            cur.execute(f"SELECT id, total FROM {table} WHERE op_type1 = 'نقدى'")
            out[kind] = {int(r[0]): money(r[1]) for r in cur.fetchall()}
        return out
    finally:
        conn.close()


class AccessCashFix:
    """الفواتير النقدي اللي إجمالي رأسها في الأكسس ≠ مجموع أصنافها (رد المستخدم 2026-12-10: «زي الأكسس»):
    الخزينة في الأكسس اتحركت بإجمالي الرأس والفرق فضل على الطرف ← **قيد تصحيح** لكل فاتورة بتاريخها:
    شراء: الفرق (الأصناف − الرأس) مدين الخزينة / دائن المورد · بيع: مدين العميل / دائن الخزينة (والسالب بالعكس)."""

    def __init__(self, db: Database | None = None, repository: AccessCashRepository | None = None) -> None:
        from app.services.journal_service import JournalService  # noqa: PLC0415

        self.db = db or get_db()
        self.repo = repository or AccessCashRepository()
        self.journal = JournalService(self.db)

    def run(self, heads: dict[str, dict[int, Decimal]]) -> CashReport:
        report = CashReport()
        done = self.repo.done_refs(self.db)
        cash_account = self.repo.main_treasury_account(self.db)
        accounts = {"purchase": self.repo.control_account(self.db, "party.supplier_groups"),
                    "sales": self.repo.control_account(self.db, "party.customer_groups")}
        for kind, table in (("purchase", "purchaseHead"), ("sales", "sallesHead")):
            for aid, doc in sorted(self.repo.cash_doc_totals(self.db, kind).items()):
                head = heads.get(kind, {}).get(aid)
                diff = Decimal(doc["total"]) - head if head is not None else Decimal(0)
                ref = f"cashfix:{table}:{aid}"
                if abs(diff) < CENT:
                    continue
                if ref in done:
                    report.skipped_done += 1
                    continue
                desc = (f"من الأكسس — {table} {aid} نقدي: الخزينة اتحركت بإجمالي الرأس {head:,.2f} "
                        f"والفرق {diff:,.2f} فضل على الطرف (زي كشف الأكسس)")
                # الشراء: الطرف دائن بالفرق والخزينة مدينة · البيع: الطرف مدين والخزينة دائنة
                sign = 1 if kind == "sales" else -1
                party_amt, cash_amt = diff * sign, -diff * sign
                lines = [{"account_id": accounts[kind], "party_id": int(doc["party"]), "description": desc[:300],
                          "debit": str(max(party_amt, Decimal(0))), "credit": str(max(-party_amt, Decimal(0)))},
                         {"account_id": cash_account, "description": desc[:300],
                          "debit": str(max(cash_amt, Decimal(0))), "credit": str(max(-cash_amt, Decimal(0)))}]
                with self.db.atomic() as tx:
                    eid = self.journal.save_draft(None, {"entry_date": doc["day"], "description": desc[:500],
                                                         "reference": ref[:100], "lines": lines})
                    self.repo.set_entry_ref(tx, eid, ref)
                    self.journal.post(eid)
                report.add("je_supplier" if kind == "purchase" else "je_customer", abs(diff))
        return report


class AccessAccountClose:
    """تسويات أرصدة الأطراف عشان تطابق الأكسس (ردود المستخدم 2026-12-24) — قيد بتاريخ الفاتورة قصاد «أرصدة افتتاحية»،
    فالأرباح والخزينة وتكلفة الأصناف مابتتأثرش:
    * سطر «تقفيل حساب» السالب في فاتورة شراء (مالوش بضاعة ولا فلوس): مدين المورد.
    * فاتورة البيع اللي نوع دفعها فاضي (الأكسس مابيحسبهاش على العميل): دائن العميل بإجماليها."""

    def __init__(self, db: Database | None = None, repository: AccessCashRepository | None = None) -> None:
        from app.services.journal_service import JournalService  # noqa: PLC0415

        self.db = db or get_db()
        self.repo = repository or AccessCashRepository()
        self.journal = JournalService(self.db)

    def _queue(self, docs: dict[str, list[dict]], report: CashReport) -> list[tuple]:
        """[(النوع، المرجع، التاريخ، الطرف، المبلغ، البيان)]"""
        suppliers, out = self.repo.access_map(self.db, "party.suppliers"), []
        for d in docs["purchase"]:
            for ln in d["lines"]:
                if not ln.get("account_close"):
                    continue
                ref = f"close:purchaseData:{ln['id']}"
                day, party = fix_date(d["inv_date"])[0], suppliers.get(as_int(d["party_id"]))
                amount = money(-Decimal(str(ln["unit_price"])) * Decimal(str(ln["qty"] or 0)))
                if day is None or party is None or amount <= 0:
                    report.not_imported.append(f"{ref} (تاريخ / طرف / مبلغ)")
                    continue
                out.append(("close_supplier", ref, day, party, amount,
                            f"من الأكسس — «تقفيل حساب» مورد في فاتورة شراء {d['id']}"))
        no_pay = [int(d["id"]) for d in docs["sales"] if not clean_name(d.get("op_type1"))]
        out += [("close_customer", f"close:sallesHead:{r['access_id']}", r["day"], int(r["party"]), Decimal(r["total"]),
                 f"من الأكسس — إذن صرف {r['access_id']} من غير نوع دفع (مش محسوب على العميل)")
                for r in self.repo.sales_docs(self.db, no_pay) if r["total"]]
        return out

    def run(self, docs: dict[str, list[dict]]) -> CashReport:
        report = CashReport()
        done, other = self.repo.done_refs(self.db), self.repo.opening_account(self.db)
        control = {"close_supplier": self.repo.control_account(self.db, "party.supplier_groups"),
                   "close_customer": self.repo.control_account(self.db, "party.customer_groups")}
        for kind, ref, day, party, amount, desc in self._queue(docs, report):
            if ref in done:
                report.skipped_done += 1
                continue
            side, back = ("debit", "credit") if kind == "close_supplier" else ("credit", "debit")
            lines = [{"account_id": control[kind], "party_id": party, "description": desc, side: str(amount), back: "0"},
                     {"account_id": other, "description": desc, side: "0", back: str(amount)}]
            with self.db.atomic() as tx:
                eid = self.journal.save_draft(None, {"entry_date": day, "description": desc, "reference": ref,
                                                     "lines": lines})
                self.repo.set_entry_ref(tx, eid, ref)
                self.journal.post(eid)
            report.add(kind, amount)
        return report
