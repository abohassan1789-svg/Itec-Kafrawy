"""تقرير «💵 كشف حساب خزينة» — المرحلة 12 «التقارير» (النموذج 2 «كروت ملخص فوق + جدول + ملخص بالنوع» من
غير الرسم البياني — اختيار المستخدم وردوده 2026-12-10).

* **الخزنة** واحدة أو **«كل الخزائن»** (``treasury_id=None``) · فلتر **العملة** (خزائن عملة معيّنة أو الكل).
* **الفترة الافتراضية** = السنة المالية الحالية كلها (من أولها لآخرها) — ولو مفيش سنة ← يناير لديسمبر.
* **المرحّل بس** — و«إظهار المسودات» (``include_drafts``) بيضيف القيود اللي لسه مسودة (معلّمة «مسودة»).
* الأرقام **بالجنيه** زي دفتر الأستاذ (خزنة بعملة تانية: المبلغ بالعملة وسعره للعلم في البيان).
* **رصيد سابق** (كل اللي قبل «من») ← الحركات بالرصيد بعد كل حركة ← إجمالي الفترة ← **رصيد آخر المدة**.
* أكتر من خزنة: التحويل بين خزنتين **مابيظهرش** (صافيه صفر).
* «نوع المستند» و«البحث» فلاتر عرض بس — الإجماليات والرصيد الجاري على **كل** حركة الفترة.
* **الشبكة:** قراية بس من غير قفل · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY) · الحركات بصفحات.
* الصلاحيات: ``rep.treasury_statement.view`` (عرض) · ``rep.treasury_statement.export`` (تصدير إكسل) — لوحدها
  ومش مربوطة بشاشة «كشف الحساب» في «الحسابات».
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.treasury_statement_repository import TreasuryStatementRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.statement_service import doc_label, fc_note

PERM = "rep.treasury_statement"
PAGE_SIZE = 1000
ZERO = Decimal("0")
ALL = None                      # «🧮 كل الخزائن»
PARTY_NAMES = {"customer": "عميل", "supplier": "مورد", "employee": "موظف", "partner": "شريك"}
NOT_FOUND = "الخزنة دي مش موجودة (ممكن تكون اتمسحت) — دوس «تحديث»."
NO_TREASURY = "مفيش خزائن متسجّلة — ضيف خزنة من «الخزائن» الأول."
NO_CURRENCY = "مفيش خزائن بعملة {code}."


class TreasuryStatementService:
    def __init__(self, db: Database | None = None, repository: TreasuryStatementRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or TreasuryStatementRepository(self.db)

    # ---- الاختيارات --------------------------------------------------------------
    def treasuries(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        return self.repository.treasuries()

    def currencies(self) -> list[str]:
        """عملات الخزائن المتسجّلة (بالترتيب، من غير تكرار)."""
        seen: list[str] = []
        for t in self.treasuries():
            if t["currency_code"] not in seen:
                seen.append(t["currency_code"])
        return seen

    def default_period(self, today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        """السنة المالية الحالية كلها (رد المستخدم 3)."""
        today = today or dt.date.today()
        year = self.repository.year_for(today)
        if year:
            return year["start_date"], year["end_date"]
        return today.replace(month=1, day=1), today.replace(month=12, day=31)

    def year_start(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["start_date"] if year else d.replace(month=1, day=1)

    def year_end(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["end_date"] if year else d.replace(month=12, day=31)

    # ---- الكشف -------------------------------------------------------------------
    def _scope(self, treasury_id: int | None, currency: str | None, tx) -> list[dict]:
        rows = self.repository.treasuries(tx)
        if not rows:
            raise BusinessError(NO_TREASURY)
        if treasury_id is not ALL:
            row = next((r for r in rows if int(r["id"]) == int(treasury_id)), None)
            if row is None:
                raise BusinessError(NOT_FOUND)
            return [row]
        if currency:
            rows = [r for r in rows if r["currency_code"] == currency]
            if not rows:
                raise BusinessError(NO_CURRENCY.format(code=currency))
        return rows

    def statement(self, treasury_id: int | None, date_from: dt.date, date_to: dt.date, currency: str | None = None,
                  include_drafts: bool = False, source_type: str | None = None, search: str = "",
                  page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """الكشف (صفحة واحدة من الحركات) في لقطة واحدة من القاعدة.

        بيرجّع: ``prev`` · ``debit`` (مقبوضات) · ``credit`` (مدفوعات) · ``end`` · عدد الحركات · ``by_type``
        (ملخص بنوع الحركة) · الخزائن اللي في الكشف · الصفحات و``rows`` = صفوف العرض بالترتيب، كل صف ``kind``
        واحد من: prev · carry · line · total · end. ``page_size=None`` = كل الحركات (للتصدير).
        """
        PermissionService.require(f"{PERM}.view")
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        statuses = ["posted", "draft"] if include_drafts else ["posted"]
        source_type = source_type or None
        search = (search or "").strip()
        with self.db.atomic() as tx:
            # لقطة واحدة: الرصيد السابق والملخص والحركات من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            scope = self._scope(treasury_id, currency, tx)
            accounts = [int(r["account_id"]) for r in scope]
            net = len(accounts) > 1
            prev = Decimal(self.repository.previous_balance(accounts, date_from, statuses, tx))
            by_type = self.repository.by_type(accounts, date_from, date_to, statuses, net, tx)
            offset = (max(1, int(page)) - 1) * page_size if page_size else 0
            lines = self.repository.lines(accounts, date_from, date_to, statuses, net, source_type, search,
                                          limit=page_size, offset=offset, ex=tx)
            if not lines and page_size and page > 1:          # الصفحة اتشالت (الفلتر قلّل السطور) ← أول صفحة
                page, offset = 1, 0
                lines = self.repository.lines(accounts, date_from, date_to, statuses, net, source_type, search,
                                              limit=page_size, offset=0, ex=tx)
        shown = int(lines[0]["total_rows"]) if lines else 0
        pages = max(1, -(-shown // page_size)) if page_size else 1
        page = max(1, min(int(page), pages))
        debit = sum((Decimal(t["debit"]) for t in by_type), ZERO)
        credit = sum((Decimal(t["credit"]) for t in by_type), ZERO)
        result = {
            "treasury_id": treasury_id, "currency": currency if treasury_id is ALL else None,
            "treasuries": scope, "is_all": treasury_id is ALL, "date_from": date_from, "date_to": date_to,
            "include_drafts": include_drafts, "source_type": source_type, "search": search,
            "prev": prev, "debit": debit, "credit": credit, "end": prev + debit - credit,
            "lines": sum(int(t["lines"]) for t in by_type),
            "in_count": sum(int(t["in_count"]) for t in by_type),
            "out_count": sum(int(t["out_count"]) for t in by_type),
            "by_type": [{"source_type": t["source_type"], "type_name": t["type_name"], "lines": int(t["lines"]),
                         "debit": Decimal(t["debit"]), "credit": Decimal(t["credit"])} for t in by_type],
            "shown": shown, "filtered": bool(source_type or search), "page": page, "pages": pages,
        }
        result["rows"] = self._rows(result, lines, first_page=page == 1, last_page=page == pages)
        return result

    # ---- صفوف العرض ---------------------------------------------------------------
    @staticmethod
    def _rows(result: dict, lines: list[dict], first_page: bool, last_page: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []

        def add(kind: str, **data: Any) -> None:
            rows.append({"id": len(rows) + 1, "kind": kind, **data})

        prev = result["prev"]
        from_text = result["date_from"].strftime("%d-%m-%Y")
        if first_page:
            add("prev", label=f"⏮ رصيد سابق (قبل {from_text})", balance=prev)
        elif lines:
            first = lines[0]
            carry = prev + Decimal(first["run"]) - Decimal(first["debit"]) + Decimal(first["credit"])
            add("carry", label="⏮ رصيد منقول من الصفحة اللي قبلها", balance=carry)
        for ln in lines:
            add("line", **_line(ln, prev))
        if last_page:
            label = f"إجمالي حركة الفترة ({result['lines']:,} حركة)"
            if result["filtered"]:
                label += " — كل الحركات من غير الفلتر"
            add("total", label=label, debit=result["debit"], credit=result["credit"])
            add("end", label=f"⏭ رصيد آخر المدة ({result['date_to'].strftime('%d-%m-%Y')})", balance=result["end"])
        return rows


def _line(ln: dict[str, Any], prev: Decimal) -> dict[str, Any]:
    note = fc_note(ln)
    description = ln["description"] or ""
    draft = ln["status"] == "draft"
    party = ln.get("party_name") or ""
    return {"entry_date": ln["entry_date"], "doc_no": doc_label(ln),
            "doc_type_name": ("مسودة — " if draft else "") + (ln.get("doc_type_name") or ""),
            "description": f"{description}  ({note})" if note else description,
            "party": party, "party_kind": ln.get("party_kind"),
            "party_kind_name": PARTY_NAMES.get(ln.get("party_kind") or "", ""),
            "treasury_code": ln.get("treasury_code"), "treasury_name": ln.get("treasury_name"),
            "debit": Decimal(ln["debit"]), "credit": Decimal(ln["credit"]),
            "balance": prev + Decimal(ln["run"]), "entry_id": int(ln["entry_id"]),
            "source_type": ln["source_type"], "is_draft": draft}
