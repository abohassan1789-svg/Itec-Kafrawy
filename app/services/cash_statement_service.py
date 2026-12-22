"""الكود المشترك لتقارير «💵 كشف حساب خزينة» و«🏦 كشف حساب بنك» — المرحلة 12 «التقارير» (النموذج 2
«كروت ملخص فوق + جدول + ملخص بالنوع» من غير الرسم البياني — اختيار المستخدم وردوده 2026-12-10، والبنك
«زي تصميم كشف حساب خزينة»).

* **الحساب** واحد (خزنة / حساب بنكي) أو **«الكل»** (``holder_id=None``) · فلتر **العملة** (وفي البنوك كمان
  فلتر **البنك** ``group_id``) — الفلترين بيشتغلوا في «الكل» بس.
* **الفترة الافتراضية** = السنة المالية الحالية كلها (من أولها لآخرها) — ولو مفيش سنة ← يناير لديسمبر.
* **المرحّل بس** — و«إظهار المسودات» (``include_drafts``) بيضيف القيود اللي لسه مسودة (معلّمة «مسودة»).
* الأرقام **بالجنيه** زي دفتر الأستاذ (حساب بعملة تانية: المبلغ بالعملة وسعره للعلم في البيان).
* **رصيد سابق** (كل اللي قبل «من») ← الحركات بالرصيد بعد كل حركة ← إجمالي الفترة ← **رصيد آخر المدة**.
* أكتر من حساب: التحويل بين حسابين في الكشف **مابيظهرش** (صافيه صفر).
* «نوع المستند» و«البحث» فلاتر عرض بس — الإجماليات والرصيد الجاري على **كل** حركة الفترة.
* **الشبكة:** قراية بس من غير قفل · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY) · الحركات بصفحات.
* كل تقرير ليه صلاحياته لوحده (``PERM``) ومش مربوط بشاشة «كشف الحساب» في «الحسابات».

الكلاسات اللي بتورث بتحدد: ``PERM`` · ``HOLDER`` / ``HOLDERS`` (أسماء المفاتيح في النتيجة: ``treasury_id``
و``treasuries`` و``treasury_code``…) · الرسايل · و``GROUP`` (لو فيه فلتر مجموعة زي «البنك»).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.cash_statement_repository import CashStatementRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.statement_service import doc_label, fc_note

PAGE_SIZE = 200                 # رسم الصفحة سريع — الإجماليات والطباعة والتصدير على كل السطور (2026-12-22)
ZERO = Decimal("0")
ALL = None                      # «الكل»
PARTY_NAMES = {"customer": "عميل", "supplier": "مورد", "employee": "موظف", "partner": "شريك"}


class CashStatementService:
    PERM = ""
    HOLDER = ""                 # treasury · bank_account
    HOLDERS = ""                # treasuries · bank_accounts
    GROUP = None                # bank (فلتر «البنك» في الحسابات البنكية)
    # إشارة الرصيد في العرض: +1 = المدين − الدائن (خزينة · بنك · عميل) · −1 = الدائن − المدين (المورد: الرصيد
    # المستحق ليه بيطلع موجب). المبالغ نفسها (مدين / دائن) زي دفتر الأستاذ.
    SIGN = 1
    NOT_FOUND = ""
    NO_HOLDERS = ""
    NO_CURRENCY = ""
    NO_GROUP = ""

    def __init__(self, db: Database | None = None, repository: CashStatementRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or self.make_repository(self.db)

    @staticmethod
    def make_repository(db: Database) -> CashStatementRepository:
        raise NotImplementedError

    # ---- الاختيارات --------------------------------------------------------------
    def holders(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.holders()

    def currencies(self) -> list[str]:
        """عملات الحسابات المتسجّلة (بالترتيب، من غير تكرار)."""
        return list(dict.fromkeys(h["currency_code"] for h in self.holders()))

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
    def _scope(self, holder_id: int | None, currency: str | None, group_id: int | None, tx) -> list[dict]:
        rows = self.repository.holders(tx)
        if not rows:
            raise BusinessError(self.NO_HOLDERS)
        if holder_id is not ALL:
            row = next((r for r in rows if int(r["id"]) == int(holder_id)), None)
            if row is None:
                raise BusinessError(self.NOT_FOUND)
            return [row]
        if self.GROUP and group_id is not None:
            rows = [r for r in rows if int(r[f"{self.GROUP}_id"]) == int(group_id)]
            if not rows:
                raise BusinessError(self.NO_GROUP)
        if currency:
            rows = [r for r in rows if r["currency_code"] == currency]
            if not rows:
                raise BusinessError(self.NO_CURRENCY.format(code=currency))
        return rows

    def _resolve(self, holder_id: int | None, currency: str | None, group_id: int | None,
                 tx) -> tuple[list[dict], Any, bool]:
        """(الحسابات اللي في الكشف، نطاق الـ Repository، إلغاء التحويلات بينهم؟) — كشف العميل بيغيّرها."""
        scope = self._scope(holder_id, currency, group_id, tx)
        accounts = [int(r["account_id"]) for r in scope]
        return scope, accounts, len(accounts) > 1

    def _extra(self, scope: Any, date_from: dt.date, date_to: dt.date, statuses: list[str], lines: list[dict],
               tx) -> dict[str, Any]:
        """بيانات زيادة من نفس اللقطة (كشف العميل: الشيكات · أعمدة التفصيلي · الأصناف) — بتتضاف للنتيجة."""
        return {}

    def _statement(self, holder_id: int | None, date_from: dt.date, date_to: dt.date, currency: str | None = None,
                   group_id: int | None = None, include_drafts: bool = False, source_type: str | None = None,
                   search: str = "", page: int = 1, page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """الكشف (صفحة واحدة من الحركات) في لقطة واحدة من القاعدة.

        بيرجّع: ``prev`` · ``debit`` (داخل) · ``credit`` (خارج) · ``end`` · عدد الحركات · ``by_type``
        (ملخص بنوع الحركة) · الحسابات اللي في الكشف (``holders``) · الصفحات و``rows`` = صفوف العرض بالترتيب،
        كل صف ``kind`` واحد من: prev · carry · line · total · end. ``page_size=None`` = كل الحركات (للتصدير).
        """
        PermissionService.require(f"{self.PERM}.view")
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        statuses = ["posted", "draft"] if include_drafts else ["posted"]
        source_type = source_type or None
        search = (search or "").strip()
        with self.db.atomic() as tx:
            # لقطة واحدة: الرصيد السابق والملخص والحركات من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            # التكرار في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة أبطأ.
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            scope, accounts, net = self._resolve(holder_id, currency, group_id, tx)
            # (``or ZERO``: من غير «-0» لما الإشارة سالبة والرصيد صفر)
            prev = self.SIGN * Decimal(self.repository.previous_balance(accounts, date_from, statuses, tx)) or ZERO
            by_type = self.repository.by_type(accounts, date_from, date_to, statuses, net, tx)
            offset = (max(1, int(page)) - 1) * page_size if page_size else 0
            lines = self.repository.lines(accounts, date_from, date_to, statuses, net, source_type, search,
                                          limit=page_size, offset=offset, ex=tx)
            if not lines and page_size and page > 1:          # الصفحة اتشالت (الفلتر قلّل السطور) ← أول صفحة
                page, offset = 1, 0
                lines = self.repository.lines(accounts, date_from, date_to, statuses, net, source_type, search,
                                              limit=page_size, offset=0, ex=tx)
            extra = self._extra(accounts, date_from, date_to, statuses, lines, tx)
        shown = int(lines[0]["total_rows"]) if lines else 0
        pages = max(1, -(-shown // page_size)) if page_size else 1
        page = max(1, min(int(page), pages))
        debit = sum((Decimal(t["debit"]) for t in by_type), ZERO)
        credit = sum((Decimal(t["credit"]) for t in by_type), ZERO)
        is_all = holder_id is ALL
        result = {
            "holder_id": holder_id, f"{self.HOLDER}_id": holder_id,
            "currency": currency if is_all else None,
            "group_id": group_id if is_all and self.GROUP else None,
            "holders": scope, self.HOLDERS: scope, "is_all": is_all, "date_from": date_from, "date_to": date_to,
            "include_drafts": include_drafts, "source_type": source_type, "search": search,
            "prev": prev, "debit": debit, "credit": credit, "end": prev + self.SIGN * (debit - credit),
            "lines": sum(int(t["lines"]) for t in by_type),
            "in_count": sum(int(t["in_count"]) for t in by_type),
            "out_count": sum(int(t["out_count"]) for t in by_type),
            "by_type": [{"source_type": t["source_type"], "type_name": t["type_name"], "lines": int(t["lines"]),
                         "debit": Decimal(t["debit"]), "credit": Decimal(t["credit"])} for t in by_type],
            "shown": shown, "filtered": bool(source_type or search), "page": page, "pages": pages,
        }
        if self.GROUP:
            result[f"{self.GROUP}_id"] = result["group_id"]
        result.update(extra)
        result["rows"] = self._rows(result, lines, first_page=page == 1, last_page=page == pages)
        return result

    # ---- صفوف العرض ---------------------------------------------------------------
    def _rows(self, result: dict, lines: list[dict], first_page: bool, last_page: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []

        def add(kind: str, **data: Any) -> None:
            rows.append({"id": len(rows) + 1, "kind": kind, **data})

        prev = result["prev"]
        from_text = result["date_from"].strftime("%d-%m-%Y")
        if first_page:
            add("prev", label=f"⏮ رصيد سابق (قبل {from_text})", balance=prev)
        elif lines:
            first = lines[0]
            add("carry", label="⏮ رصيد منقول من الصفحة اللي قبلها", balance=self._before(first, prev))
        for ln in lines:
            add("line", **self._line(ln, prev))
        if last_page:
            label = f"إجمالي حركة الفترة ({result['lines']:,} حركة)"
            if result["filtered"]:
                label += " — كل الحركات من غير الفلتر"
            add("total", label=label, debit=result["debit"], credit=result["credit"])
            add("end", label=f"⏭ رصيد آخر المدة ({result['date_to'].strftime('%d-%m-%Y')})", balance=result["end"])
        return rows

    def _after(self, ln: dict[str, Any], prev: Decimal) -> Decimal:
        """الرصيد بعد السطر (``run`` = المدين − الدائن من أول الفترة لحد السطر ده)."""
        return prev + self.SIGN * Decimal(ln["run"])

    def _before(self, ln: dict[str, Any], prev: Decimal) -> Decimal:
        """الرصيد قبل السطر (المنقول من الصفحة اللي قبلها / أول سطر في المستند)."""
        return prev + self.SIGN * (Decimal(ln["run"]) - Decimal(ln["debit"]) + Decimal(ln["credit"]))

    def _line(self, ln: dict[str, Any], prev: Decimal) -> dict[str, Any]:
        note = fc_note(ln)
        description = ln["description"] or ""
        draft = ln["status"] == "draft"
        party = ln.get("party_name") or ""
        return {"entry_date": ln["entry_date"], "doc_no": doc_label(ln),
                "doc_type_name": ("مسودة — " if draft else "") + (ln.get("doc_type_name") or ""),
                "description": f"{description}  ({note})" if note else description,
                "party": party, "party_kind": ln.get("party_kind"),
                "party_kind_name": PARTY_NAMES.get(ln.get("party_kind") or "", ""),
                "holder_code": ln.get("holder_code"), "holder_name": ln.get("holder_name"),
                f"{self.HOLDER}_code": ln.get("holder_code"), f"{self.HOLDER}_name": ln.get("holder_name"),
                "debit": Decimal(ln["debit"]), "credit": Decimal(ln["credit"]),
                "balance": self._after(ln, prev), "entry_id": int(ln["entry_id"]),
                "source_type": ln["source_type"], "is_draft": draft}
