"""تقرير «📒 دفتر الأستاذ» — المرحلة 12 «التقارير» (النموذج 1 «حساب ورا حساب» — اختيار المستخدم وردوده 2026-12-10).

* **بيفتح على «📚 كل الدليل» وآخر شهرين** (من أول الشهر اللي فات لحد آخر الشهر ده) من غير ما تختار حاجة.
* **الحساب:** كل الدليل (``account_ids=None``) أو حساب واحد أو **كذا حساب** (فرعي أو رئيسي بكل اللي تحته).
* **مستوى التجميع** (``level``): ``None`` = **كل حساب فرعي لوحده** (الافتراضي) · 1–4 = كل حساب في المستوى ده كشف
  واحد بكل حركات اللي تحته (والحساب اللي اختاره المستخدم مابيتجمّعش فوق نفسه).
* كل مجموعة: رصيد سابق (كل اللي قبل «من») ← الحركات بالرصيد بعد كل حركة ← (إجمالي كل شهر لو اتعلّم) ← إجمالي حركة
  الفترة ← رصيد آخر المدة — وفي الآخر **إجمالي الدفتر** (كل الدليل من غير فلاتر: المدين = الدائن).
* المجموعة اللي مالهاش حركة في الفترة بس ليها رصيد بتظهر برصيدها (رد المستخدم) · واللي مالهاش رصيد ولا حركة مابتظهرش
  إلا بـ ``show_empty``.
* **الأرصدة بالجنيه** وبنفس طريقة «📑 كشف الحساب ودفتر الأستاذ» (موجب = مدين) — **رصيد أي حساب هنا = رصيده هناك**.
* **المرحّل بس** — و``include_drafts`` بيضيف المسودات · فلاتر **مركز التكلفة** (المركز وكل اللي تحته) · **أمر
  التوريد** · **الطرف** بتدخل في الرصيد السابق كمان · «البحث» فلتر عرض بس (الإجماليات والرصيد الجاري على كل الحركات).
* **الشبكة:** قراية بس من غير قفل · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY) · الحركات بصفحات.
* صلاحيات لوحدها: ``rep.general_ledger.view`` · ``.export`` (مش مربوطة بشاشة «كشف الحساب» في «الحسابات»).
"""

from __future__ import annotations

import datetime as dt
from contextlib import contextmanager, nullcontext
from decimal import Decimal
from itertools import chain
from typing import Any

from app.database.db import Database, get_db
from app.repositories.general_ledger_repository import PARTY_COLUMNS, GeneralLedgerRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.statement_service import doc_label, fc_note

PERM = "rep.general_ledger"
PAGE_SIZE = 200                 # رسم الصفحة سريع — الإجماليات والطباعة والتصدير على كل السطور (2026-12-22)
ZERO = Decimal("0")
LEVELS = (1, 2, 3, 4)
PARTY_NAMES = {"customer": "عميل", "supplier": "مورد", "employee": "موظف", "partner": "شريك"}
MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر",
          "ديسمبر")
NOT_FOUND = "الحساب ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث»."
NO_LEAVES = "الحساب ده مالوش حسابات فرعية لسه."
BAD_PARTY = "نوع الطرف مش معروف."


def last_two_months(today: dt.date | None = None) -> tuple[dt.date, dt.date]:
    """من أول الشهر اللي فات لحد آخر الشهر ده (قرار المستخدم 2026-12-10 — زي كشف العميل)."""
    today = today or dt.date.today()
    first = today.replace(day=1)
    start = first.replace(year=first.year - 1, month=12) if first.month == 1 else first.replace(month=first.month - 1)
    nxt = first.replace(year=first.year + 1, month=1) if first.month == 12 else first.replace(month=first.month + 1)
    return start, nxt - dt.timedelta(days=1)


class GeneralLedgerService:
    PERM = PERM
    PRINT_FETCH = 1024
    _print_tx = None

    @contextmanager
    def print_snapshot(self):
        with self.db.atomic() as tx:
            self._print_tx = tx
            try:
                yield
            finally:
                self._print_tx = None

    def _print_rows(self, result, info, first, blocks):
        seen = serial = 0
        for lines in chain((first,), blocks):
            if not lines:
                break
            seen += len(lines)
            last = seen == lines[0]["total_rows"]
            rows = self._rows(result, info, lines, first_page=not serial, last_page=last)
            if lines[0]["srn"] > 1:
                rows = rows[2:]  # لا تطبع رصيداً منقولاً لمجرد تغيير دفعة القراءة
            for row in rows:
                serial += 1
                row["id"] = serial
                yield row
        if not seen:
            yield from self._rows(result, info, [], True, True)


    def __init__(self, db: Database | None = None, repository: GeneralLedgerRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or GeneralLedgerRepository(self.db)

    # ---- الاختيارات --------------------------------------------------------------
    def accounts(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        return self.repository.accounts()

    def cost_centers(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        return self.repository.cost_centers()

    def projects(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        return self.repository.projects()

    def parties(self, kind: str, party_id: int | None = None) -> list[dict[str, Any]]:
        """أطراف النوع ده: كلهم (وقت البحث بس) أو واحد."""
        PermissionService.require(f"{PERM}.view")
        if kind not in PARTY_COLUMNS:
            raise BusinessError(BAD_PARTY)
        return self.repository.parties(kind, party_id=party_id)

    def max_level(self) -> int:
        """أعمق مستوى فيه حسابات رئيسية (عشان قايمة «مستوى التجميع» تبقى على قد الدليل)."""
        levels = [int(a["level"]) for a in self.accounts() if not a["is_leaf"]]
        return min(max(levels, default=1), max(LEVELS))

    def default_period(self, today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        return last_two_months(today)

    def year_start(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["start_date"] if year else d.replace(month=1, day=1)

    def year_end(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["end_date"] if year else d.replace(month=12, day=31)

    # ---- النطاق ------------------------------------------------------------------
    @staticmethod
    def _mapping(accounts: list[dict], account_ids: list[int] | None, level: int | None) -> tuple[list[dict],
                                                                                                    list[int],
                                                                                                    list[int]]:
        """(الحسابات المختارة، الحسابات الفرعية، المجموعة لكل فرعي) — من الدليل في نفس اللقطة."""
        by_id = {int(a["id"]): a for a in accounts}
        kids: dict[int, list[int]] = {}
        for a in accounts:
            if a["parent_id"] is not None:
                kids.setdefault(int(a["parent_id"]), []).append(int(a["id"]))
        if account_ids:
            roots = []
            for aid in dict.fromkeys(int(x) for x in account_ids):
                if aid not in by_id:
                    raise BusinessError(NOT_FOUND)
                roots.append(by_id[aid])
            roots.sort(key=lambda a: (int(a["level"]), a["code"]))       # الأب قبل ابنه لو الاتنين مختارين
        else:
            roots = [a for a in accounts if a["parent_id"] is None]

        def leaves(aid: int) -> list[int]:
            out, stack = [], [aid]
            while stack:
                cur = stack.pop()
                if by_id[cur]["is_leaf"]:
                    out.append(cur)
                stack.extend(reversed(kids.get(cur, [])))
            return out

        acc: list[int] = []
        grp: list[int] = []
        seen: set[int] = set()
        for root in roots:
            rid = int(root["id"])
            for leaf in leaves(rid):
                if leaf in seen:
                    continue
                seen.add(leaf)
                cur = leaf
                if level is not None:
                    while int(by_id[cur]["level"]) > level and cur != rid and by_id[cur]["parent_id"] is not None:
                        cur = int(by_id[cur]["parent_id"])
                acc.append(leaf)
                grp.append(cur)
        if not acc:
            raise BusinessError(NO_LEAVES)
        selected = [] if not account_ids else [{k: r[k] for k in ("id", "code", "name", "is_leaf")} for r in roots]
        return selected, acc, grp

    @staticmethod
    def _subtree(rows: list[dict], root: int) -> list[int]:
        kids: dict[int, list[int]] = {}
        for r in rows:
            if r["parent_id"] is not None:
                kids.setdefault(int(r["parent_id"]), []).append(int(r["id"]))
        out, stack = [], [int(root)]
        while stack:
            cur = stack.pop()
            out.append(cur)
            stack.extend(kids.get(cur, []))
        return out

    # ---- الدفتر ------------------------------------------------------------------
    def statement(self, account_ids: list[int] | None = None, level: int | None = None,
                  date_from: dt.date | None = None, date_to: dt.date | None = None,
                  cost_center_id: int | None = None, project_id: int | None = None, party_kind: str | None = None,
                  party_id: int | None = None, include_drafts: bool = False, show_empty: bool = False,
                  monthly: bool = False, search: str = "", page: int = 1,
                  page_size: int | None = PAGE_SIZE) -> dict[str, Any]:
        """الدفتر (صفحة واحدة من الحركات) في لقطة واحدة من القاعدة.

        بيرجّع: ``prev`` · ``debit`` · ``credit`` · ``end`` (كل المجموعات) · ``lines`` · ``groups`` (عدد الحسابات
        اللي في الدفتر) · ``balanced`` · الصفحات و``rows`` = صفوف العرض بالترتيب، كل صف ``kind`` واحد من:
        group · prev · carry · line · month · total · end · grand_total · grand_end. ``page_size=None`` = كله.
        """
        PermissionService.require(f"{PERM}.view")
        default_from, default_to = self.default_period()
        date_from, date_to = date_from or default_from, date_to or default_to
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        level = int(level) if level not in (None, 0, "") else None
        if level is not None and level not in LEVELS:
            raise BusinessError("مستوى التجميع لازم يبقى من 1 لـ 4.")
        if party_kind and party_kind not in PARTY_COLUMNS:
            raise BusinessError(BAD_PARTY)
        party_kind = party_kind or None
        party_id = int(party_id) if party_kind and party_id else None
        search = (search or "").strip()
        statuses = ["posted", "draft"] if include_drafts else ["posted"]
        with (nullcontext(self._print_tx) if self._print_tx else self.db.atomic()) as tx:
            # لقطة واحدة: الرصيد السابق والحركات من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            # خطة تنفيذ على قد الفترة المطلوبة كل مرة: بعد كذا استخدام في نفس الجلسة القاعدة بتتحول لخطة عامة محفوظة،
            # وعلى البيانات الكبيرة الشهر الواحد بيبقى 75 ثانية بدل ثانية.
            tx.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            # ربط السطور بالقيود يفضل في الذاكرة: بالـ 4 ميجا الافتراضية بيكتب 160 ميجا ملفات مؤقتة (1.2 ثانية بدل 0.8).
            tx.execute("SET LOCAL work_mem = '64MB'")
            accounts = self.repository.accounts(tx)                     # مترتبة بالكود
            selected, acc, grp = self._mapping(accounts, account_ids, level)
            cc = None
            if cost_center_id:
                cc = self._subtree(self.repository.cost_centers(tx), int(cost_center_id))
            scope = {"acc": acc, "grp": grp, "whole": not account_ids, "statuses": statuses, "cc": cc,
                     "prj": int(project_id) if project_id else None, "party_kind": party_kind, "party_id": party_id}
            info = {int(g["grp"]): g for g in self.repository.summary(scope, date_from, date_to, tx)}
            shown = [g for g in dict.fromkeys(grp)
                     if show_empty or (g in info and (int(info[g]["lines"]) or Decimal(info[g]["prev"]) != 0))]
            for g in shown:
                info.setdefault(g, {"grp": g, "prev": ZERO, "debit": ZERO, "credit": ZERO, "lines": 0})
            empty = [] if search else [g for g in shown if not int(info[g]["lines"])]
            visible = set(shown)
            groups = [info[a["id"]] for a in accounts if a["id"] in visible]       # مجموعات الدفتر بترتيبها
            offset = (max(1, int(page)) - 1) * page_size if page_size else 0
            blocks = None
            if self._print_tx and shown and not page_size:
                blocks = self.repository.print_blocks(scope, date_from, date_to, groups, accounts, search,
                                                      monthly, self.PRINT_FETCH, tx)
                lines = next(blocks, [])
            else:
                lines = self.repository.lines(scope, date_from, date_to, groups, search, monthly, limit=page_size,
                                              offset=offset, ex=tx) if shown else []
            if not lines and page_size and page > 1 and shown:      # الصفحة اتشالت (الفلتر قلّل السطور) ← أول صفحة
                page, offset = 1, 0
                lines = self.repository.lines(scope, date_from, date_to, groups, search, monthly, limit=page_size,
                                              offset=0, ex=tx)
        total_rows = int(lines[0]["total_rows"]) if lines else 0
        pages = max(1, -(-total_rows // page_size)) if page_size else 1
        page = max(1, min(int(page), pages))
        prev = sum((Decimal(g["prev"]) for g in groups), ZERO)
        debit = sum((Decimal(g["debit"]) for g in groups), ZERO)
        credit = sum((Decimal(g["credit"]) for g in groups), ZERO)
        count = sum(int(g["lines"]) for g in groups)
        dim_filtered = bool(cc or project_id or party_id)
        result = {
            "accounts": selected, "is_all": not selected, "level": level, "date_from": date_from, "date_to": date_to,
            "cost_center_id": cost_center_id or None, "project_id": project_id or None, "party_kind": party_kind,
            "party_id": party_id, "include_drafts": include_drafts, "show_empty": show_empty, "monthly": monthly,
            "search": search, "filtered": bool(search), "dim_filtered": dim_filtered,
            "groups": len(groups), "prev": prev, "debit": debit, "credit": credit, "end": prev + debit - credit,
            "lines": count, "shown": max(0, total_rows - len(empty)),     # (سطور «المكان» مش حركات)
            "balanced": abs(debit - credit) < Decimal("0.005"),
            "page": page, "pages": pages,
        }
        if blocks is not None:
            result["rows"] = self._print_rows(result, info, lines, blocks)
        else:
            result["rows"] = self._rows(result, info, lines, first_page=page == 1, last_page=page == pages)
        return result

    # ---- صفوف العرض ---------------------------------------------------------------
    @staticmethod
    def _rows(result: dict, info: dict[int, dict], lines: list[dict], first_page: bool,
              last_page: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []

        def add(kind: str, **data: Any) -> None:
            rows.append({"id": len(rows) + 1, "kind": kind, **data})

        from_text = result["date_from"].strftime("%d-%m-%Y")
        to_text = result["date_to"].strftime("%d-%m-%Y")
        current: int | None = None
        for ln in lines:
            g = int(ln["grp"])
            gi = info[g]
            prev = Decimal(gi["prev"])
            if g != current:
                current = g
                title = f"📒 {ln['grp_code']}  {ln['grp_name']}"
                if not ln["grp_is_leaf"]:
                    title += "  (بكل اللي تحته)"
                if int(ln["srn"]) == 1:
                    add("group", label=title, account_id=g, account_code=ln["grp_code"], lines=int(gi["lines"]))
                    add("prev", label=f"⏮ رصيد سابق (قبل {from_text})", balance=prev, account_id=g)
                else:
                    add("group", label=f"{title}  (تكملة)", account_id=g, account_code=ln["grp_code"])
                    carry = prev + Decimal(ln["run"]) - Decimal(ln["debit"]) + Decimal(ln["credit"])
                    add("carry", label="⏮ رصيد منقول من الصفحة اللي قبلها", balance=carry, account_id=g)
            if not ln["placeholder"]:
                add("line", **_line(ln, prev))
                nxt = ln["next_date"]
                d = ln["entry_date"]
                if result["monthly"] and (nxt is None or (nxt.year, nxt.month) != (d.year, d.month)):
                    add("month", label=f"إجمالي {MONTHS[d.month - 1]} {d.year}", debit=Decimal(ln["month_debit"]),
                        credit=Decimal(ln["month_credit"]), account_id=g)
            if int(ln["srn"]) == int(ln["cnt"]):
                lines_count = int(gi["lines"])
                label = f"إجمالي حركة الفترة ({lines_count:,} حركة)"
                if result["filtered"]:
                    label += " — كل الحركات من غير البحث"
                add("total", label=label, debit=Decimal(gi["debit"]), credit=Decimal(gi["credit"]), account_id=g)
                add("end", label=f"⏭ رصيد آخر المدة ({to_text})",
                    balance=prev + Decimal(gi["debit"]) - Decimal(gi["credit"]), account_id=g)
        if last_page and result["groups"] > 1:
            add("grand_total", label=f"إجمالي الدفتر — {result['groups']:,} حساب ({result['lines']:,} حركة)",
                debit=result["debit"], credit=result["credit"])
            add("grand_end", label=f"⏭ الرصيد آخر المدة — كل الحسابات ({to_text})", balance=result["end"])
        return rows


def _line(ln: dict[str, Any], prev: Decimal) -> dict[str, Any]:
    note = fc_note(ln)
    description = ln["description"] or ""
    draft = ln["status"] == "draft"
    cc = " ".join(x for x in (ln.get("cost_center_code"), ln.get("cost_center_name")) if x)
    return {"entry_date": ln["entry_date"], "doc_no": doc_label(ln),
            "doc_type_name": ("مسودة — " if draft else "") + (ln.get("doc_type_name") or ""),
            "description": f"{description}  ({note})" if note else description,
            "account": f"{ln['account_code']}  {ln['account_name']}", "account_id": int(ln["account_id"]),
            "account_code": ln["account_code"], "account_name": ln["account_name"],
            "cost_center": cc, "project": ln.get("project_code") or "", "project_name": ln.get("project_name") or "",
            "party": ln.get("party_name") or "", "party_kind": ln.get("party_kind"),
            "party_kind_name": PARTY_NAMES.get(ln.get("party_kind") or "", ""),
            "debit": Decimal(ln["debit"]), "credit": Decimal(ln["credit"]),
            "balance": prev + Decimal(ln["run"]), "entry_id": int(ln["entry_id"]),
            "source_type": ln["source_type"], "is_draft": draft, "group_id": int(ln["grp"])}
