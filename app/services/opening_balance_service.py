"""مستند «الأرصدة الافتتاحية» (المرحلة 4 — النموذج 2 «شريط الأقسام + كل الأطراف جاهزة»، اختيار المستخدم 2026-11-17).

ردود المستخدم (2026-11-17):
* **مستند واحد بس** للبرنامج كله، بالتاريخ اللي المستخدم بيكتبه ويعدّله (الافتراضي يوم ما اتعمل).
* السطر = حساب فرعي + طرف (لو رقابة) + مدين **أو** دائن · **الفرق لوحده على «34 أرصدة افتتاحية»** مع الترحيل.
* الافتراضي حسابات الميزانية — وتشيك بوكس «كل الحسابات» في الشاشة بيفتح الإيرادات والمصروفات · بالجنيه.
* «حفظ مسودة» + «ترحيل» + «إلغاء الترحيل» **بالصلاحية بس** (زي القيد اليدوي).
* **خانة «رصيد أول المدة» في شاشتي العملاء والموردين** (``set_party_balance``) بتعدّل **نفس السطر** — والطرف ليه
  سطر واحد بس على حساب رقابته (مايتكررش). الحفظ بيرحّل السطر فورًا، والترحيل العام بيقفل السطور اللي شملها بس.

**جهازين على نفس المستند (10–20 جهاز):** كل تغيير في سطر بييجي معاه **القيمة اللي الشاشة شافتها** — لو جهاز تاني
غيّر **نفس السطر** ← تعارض على السطر ده بس (مش المستند كله)، وتعديل الرأس (التاريخ / الملاحظات) بيتأكد من
``row_version``. الرأس مقفول ``FOR UPDATE`` طول الحفظ، والقاعدة (0033) بترفض أي تعديل في سطور المستند المرحّل.

الترحيل = **محرك الترحيل** (``PostingService.post_document``): سطر «line» لكل رصيد + «opening» بالمجموع ← قيد
أوتوماتيك مرقّم مصدره OB، وكل تعديل لاحق بقيد فرق مستقل وإلغاء الترحيل بقيد عكسي.

**بضاعة أول المدة (المرحلة 6 — 0045، رد المستخدم 2026-11-23):** بتترحّل **مع** المستند ده: كل سطر مش وهمي قيمته
على حساب المخزون (من نوع الصنف ← الافتراضي 1105) في نفس القيد، والسطور كلها بتدخل «دفتر المخزون» (``opening_stock``)
بتاريخ الأرصدة · إلغاء الترحيل بيطلّعها (ولو اللي اتصرف بعدها هيخلّي الرصيد بالسالب ← محتاج صلاحية «من غير رصيد»).
قسم «📦 المخزون» قراية بس هنا (بيتكتب من شاشة «بضاعة أول المدة» أو شاشة الأصناف).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.opening_balance_repository import PARTY_COLUMNS, OpeningBalanceRepository
from app.repositories.opening_stock_repository import OpeningStockRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError, ConcurrentEditError
from app.services.journal_service import parse_money
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService
from app.services.stock_ledger_service import StockLedgerService, StockLine

ENTITY, ENTITY_LABEL = "acc.opening_balances", "الأرصدة الافتتاحية"
PERM = "acc.opening_balances"
DOC_TYPE, SOURCE_ID, SOURCE_NO = "opening_balance", 1, "OB"
DESCRIPTION = "الأرصدة الافتتاحية"
# (المفتاح، الاسم، الأيقونة) — نفس ترتيب شريط الأقسام في النموذج 2
SECTIONS: dict[str, tuple[str, str]] = {
    "trs": ("الخزائن", "💵"), "bnk": ("البنوك", "🏦"), "cus": ("العملاء", "👥"), "sup": ("الموردين", "🚚"),
    "emp": ("عهد الموظفين", "🧑‍🔧"), "prt": ("الشركاء", "🤝"), "inv": ("المخزون", "📦"),
    "oth": ("حسابات تانية", "📒"),
}
STOCK_DOC = "opening_stock"
KIND_NAMES = {"invoice": "فاتورة", "statement": "بيان"}
PARTY_LABELS = {"customer": "العميل", "supplier": "المورد", "employee": "الموظف", "partner": "الشريك"}
BALANCE_SHEET = ("asset", "liability", "equity")
POSTED = "مستند الأرصدة الافتتاحية مرحّل — الغي ترحيله الأول عشان تعدّل الأرصدة."
ZERO = Decimal("0")


def money_pair(debit: Any, credit: Any, label: str) -> tuple[Decimal, Decimal]:
    d, c = parse_money(debit, f"مدين {label}"), parse_money(credit, f"دائن {label}")
    if d and c:
        raise BusinessError(f"{label}: يا مدين يا دائن — مش الاتنين.")
    return d, c


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


class OpeningBalanceService:
    def __init__(self, db: Database | None = None, repository: OpeningBalanceRepository | None = None,
                 audit: AuditService | None = None, posting: PostingService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or OpeningBalanceRepository(self.db)
        self.audit = audit or AuditService(self.db)
        self.posting = posting or PostingService(self.db)
        self.stock = OpeningStockRepository(self.db)
        self.ledger = StockLedgerService(self.db)
        self.guard = ConcurrencyGuard(self.db)

    # ---- قراية -------------------------------------------------------------
    def get_document(self) -> dict[str, Any] | None:
        """الرأس + الإجماليات + ملخص الأقسام (عدد اللي ليهم رصيد · مدين · دائن) + حساب الفرق."""
        PermissionService.require(f"{PERM}.view")
        header = self.repository.header()
        if header is None:
            return None
        summary = {k: {"lines": 0, "debit": ZERO, "credit": ZERO} for k in SECTIONS}
        for row in self.repository.summary():
            summary[row["section"]] = {"lines": int(row["lines"]), "debit": Decimal(row["debit"]),
                                       "credit": Decimal(row["credit"])}
        stock = self.stock.summary()
        summary["inv"] = {"lines": int(stock["lines"]), "debit": Decimal(stock["value"]), "credit": ZERO}
        debit = sum((s["debit"] for s in summary.values()), ZERO)
        credit = sum((s["credit"] for s in summary.values()), ZERO)
        header.update({"sections": summary, "total_debit": debit, "total_credit": credit,
                       "opening_account": self.repository.opening_account(), "entry_id": None,
                       "inventory_value": Decimal(stock["value"]), "inventory_account": self.stock.inventory_account()})
        if header["status"] == "posted":
            entry = self.repository.latest_operation(header["balance_date"])
            header["entry_no"] = entry["entry_no"] if entry else None
            header["entry_id"] = entry["id"] if entry else None
        header["direct_count"] = len(self.repository.direct_sources())
        return header

    def section_rows(self, section: str) -> list[dict[str, Any]]:
        """القسم: كل الخزائن / البنوك / العملاء … برصيدهم (الفاضي = مالوش رصيد) · «حسابات تانية» = سطورها."""
        PermissionService.require(f"{PERM}.view")
        if section not in SECTIONS:
            raise BusinessError("القسم ده مش معروف.")
        if section == "oth":
            return self.repository.lines(section="oth")
        if section == "inv":
            return self.stock_rows()
        return self.repository.section_rows(section)

    def stock_rows(self) -> list[dict[str, Any]]:
        """قسم «📦 المخزون» قراية بس: سطر لكل (صنف + مخزن + نوع) بقيمته (``account_id`` فاضي ← مايتعدّلش هنا)."""
        PermissionService.require(f"{PERM}.view")
        account = self.stock.inventory_account() or {}
        rows = []
        for l in self.stock.lines():
            rows.append({"ref_id": int(l["id"]), "code": l["item_code"],
                         "name": f"{l['item_name']} — {l['warehouse_name']} ({KIND_NAMES[l['stock_kind']]})",
                         "is_active": bool(l["item_active"]), "account_id": None,
                         "account_code": account.get("code"), "account_name": account.get("name_ar") or "المخزون",
                         "party_kind": None, "party_id": None, "line_id": None,
                         "debit": Decimal(l["value"]), "credit": ZERO, "qty": l["qty"], "unit_cost": l["unit_cost"],
                         "is_virtual": bool(l["is_virtual"])})
        return rows

    def lines(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        return self.repository.lines()

    @staticmethod
    def _supplement_source(kind: str, party_id: int) -> int:
        # Negative keys are independent of OB (1) and draft line entries (>1).
        return -2 * int(party_id) + int(kind == "supplier")

    def _party_state(self, kind: str, party_id: int, header: dict, tx: Executor | None = None
                     ) -> tuple[str, dict | None]:
        """One routing decision for display and save. Saves already hold the document lock."""
        lines = self.repository.party_lines(kind, party_id, ex=tx, for_update=tx is not None)
        extra = self.repository.supplement(kind, party_id, self._supplement_source(kind, party_id), ex=tx)
        if len(lines) > 1 or (lines and extra):
            raise BusinessError("فيه أكتر من رصيد افتتاحي لنفس الطرف. راجع السطور قبل تعديل الرصيد.")
        if lines:
            return header.get("status", "draft"), lines[0]
        if extra or header.get("status") == "posted":
            return "supplement", extra
        return "draft", None

    def party_balance(self, kind: str, party_id: int | None) -> dict[str, Any]:
        header = self.repository.header() or {}
        state, line = self._party_state(kind, party_id, header) if party_id else ("draft", None)
        if state == "supplement":
            direct, date = bool(line), (line or {}).get("entry_date")
        else:
            direct = bool(line and self.posting.repository.entry_id_for_source(DOC_TYPE, line["id"] + 1))
            date = header.get("balance_date")
        return {"direct": direct, "status": state, "balance_date": date,
                "debit": Decimal(line["debit"]) if line else ZERO,
                "credit": Decimal(line["credit"]) if line else ZERO}

    # ---- مساعدات -------------------------------------------------------------
    def _lock(self, tx: Executor, *, draft: bool = True, seed_missing: bool = False) -> dict[str, Any]:
        header = self.repository.header(ex=tx, for_update=True)
        if header is None and seed_missing:
            self.repository.seed_missing_draft(tx)
            header = self.repository.header(ex=tx, for_update=True)
            if header is None:
                raise BusinessError("فيه بيانات افتتاحية بدون مستند. راجع الأرصدة الافتتاحية قبل حفظ الرصيد.")
        if header is None:
            raise BusinessError("مستند الأرصدة الافتتاحية مش موجود.")
        if draft and header["status"] == "posted":
            raise BusinessError(POSTED)
        return header

    def lock_for_party(self, tx: Executor) -> None:
        # Same order as editing a document with party foreign keys.
        self.repository.lock_header(tx)

    def move_split_center(self, tx: Executor, old_id: int, new_id: int) -> None:
        """The DB split moved journal rows. Carry their opening dimensions in the same transaction."""
        lines = self.repository.center_lines(old_id, tx)
        if not lines:
            return
        head = self._lock(tx, draft=False)
        posted = head["status"] == "posted"
        if posted:
            self.repository.set_status("draft", SESSION.user_id, ex=tx)
        self.repository.move_center(old_id, new_id, SESSION.user_id, tx)
        moved = [self.repository.line(row["id"], tx) for row in lines]
        if posted:
            self._verify_screen(tx, head)
            self.repository.finish_adjustment(head, SESSION.user_id, tx)
        else:
            self.repository.touch(SESSION.user_id, tx)
        self._record(tx, "update", head, self.repository.header(ex=tx), lines, moved)

    def _record(self, tx: Executor, action: str, before: dict, after: dict,
                lines_before: list[dict], lines_after: list[dict]) -> None:
        keep = ("balance_date", "status", "notes", "row_version", "posted_at")
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=SOURCE_ID, entity_label=ENTITY_LABEL,
                          record_label=f"{SOURCE_NO} — {ENTITY_LABEL}",
                          before={k: before.get(k) for k in keep}, after={k: after.get(k) for k in keep},
                          lines={"acc.opening_balance_lines": {"before": lines_before, "after": lines_after}})

    @staticmethod
    def _party(change: dict[str, Any]) -> tuple[str, int] | None:
        kind, party_id = change.get("party_kind"), change.get("party_id")
        if kind and party_id:
            if kind not in PARTY_COLUMNS:
                raise BusinessError(f"نوع الطرف «{kind}» مش معروف.")
            return str(kind), int(party_id)
        return None

    @staticmethod
    def _data(account_id: int, party: tuple[str, int] | None, debit: Decimal, credit: Decimal,
              change: dict[str, Any]) -> dict[str, Any]:
        data = {"account_id": int(account_id), "debit": debit, "credit": credit,
                "cost_center_id": int(change["cost_center_id"]) if change.get("cost_center_id") else None,
                "description": (" ".join(str(change.get("description") or "").split())[:300]) or None,
                **{col: None for col in PARTY_COLUMNS.values()}}
        if party:
            data[PARTY_COLUMNS[party[0]]] = party[1]
        return data

    def _conflict(self, tx: Executor, what: str) -> ConcurrentEditError:
        base = self.guard.conflict(tx, ENTITY, SOURCE_ID)
        return ConcurrentEditError(f"{what} اتعدّل من جهاز تاني بعد ما فتحت الشاشة.\n{base}",
                                   changed_by=base.changed_by, changed_at=base.changed_at, device=base.device)

    def _apply(self, tx: Executor, change: dict[str, Any], n: int) -> tuple[dict | None, dict | None]:
        """تغيير سطر واحد ← (قبل، بعد). القيمة القديمة لازم تطابق اللي في القاعدة (وإلا تعارض على السطر ده)."""
        label = change.get("label") or f"السطر {n}"
        debit, credit = money_pair(change.get("debit"), change.get("credit"), f"«{label}»")
        old_d, old_c = money_pair(change.get("old_debit"), change.get("old_credit"), f"«{label}»")
        party = self._party(change)
        line_id = change.get("line_id")
        if line_id:
            current = self.repository.line(int(line_id), ex=tx, for_update=True)
            # xmin is only compared for equality during the edit session. Account,
            # party or cost center can change even when both amounts stay identical.
            version = change.get("line_version")
            if current is None or (version is not None and version != current["line_version"]):
                raise self._conflict(tx, f"رصيد «{label}»")
        else:
            if not change.get("account_id"):
                if debit or credit:
                    raise BusinessError(f"«{label}»: اختار الحساب.")
                return None, None
            current = self.repository.find_line(int(change["account_id"]), party, ex=tx, for_update=True)
            if current is not None and change.get("new_row"):
                who = f" ({PARTY_LABELS[party[0]]})" if party else ""
                raise BusinessError(f"«{label}»{who} ليه رصيد في المستند على نفس الحساب قبل كده — "
                                    "عدّله من مكانه (مايتكررش).")
        cur_d = Decimal(current["debit"]) if current else ZERO
        cur_c = Decimal(current["credit"]) if current else ZERO
        if (cur_d, cur_c) != (old_d, old_c):
            raise self._conflict(tx, f"رصيد «{label}»")
        account_id = change.get("account_id") or (current or {}).get("account_id")
        if current is not None and not change.get("account_id"):        # المبلغ بس ← الطرف زي ما هو
            party = next(((k, current[c]) for k, c in PARTY_COLUMNS.items() if current.get(c)), None)
        if not debit and not credit:
            if current is not None:
                self.repository.delete_line(int(current["id"]), ex=tx)
            return current, None
        if party and party[0] in ("customer", "supplier") and self.repository.is_control(party[0], account_id, tx):
            if self.repository.supplement(*party, self._supplement_source(*party), ex=tx):
                raise BusinessError("الطرف له قيد افتتاحي مستقل. عدّل الرصيد من بطاقة الطرف.")
            existing = self.repository.party_lines(*party, ex=tx)
            if any(row["id"] != (current or {}).get("id") for row in existing):
                raise BusinessError("رصيد الطرف مايتكررش على أكتر من حساب رقابة.")
        data = self._data(account_id, party, debit, credit, {**(current or {}), **change})
        if current is None:
            new_id = self.repository.insert_line(data, SESSION.user_id, ex=tx)
        else:
            new_id = int(current["id"])
            self.repository.update_line(new_id, data, SESSION.user_id, ex=tx)
        return current, self.repository.line(new_id, ex=tx)

    def _check_year(self, tx: Executor, d: dt.date) -> None:
        year = self.repository.year_for(d, ex=tx)
        if year is None:
            raise BusinessError(f"مفيش سنة مالية فيها تاريخ {d:%d/%m/%Y} — ضيفها الأول من شاشة «السنة المالية والفترات».")
        if year["status"] == "closed":
            raise BusinessError(f"السنة المالية {year['year_code']} مقفولة — اختار تاريخ في سنة مفتوحة.")

    # ---- حفظ مسودة ----------------------------------------------------------
    def save(self, header: dict[str, Any] | None, changes: list[dict[str, Any]],
             expected_version: int | None = None, post: bool = False) -> int:
        """يحفظ الرأس (لو اتغيّر) والسطور اللي اتغيّرت بس — ولو ``post`` يرحّل في نفس الـ transaction.

        كل تغيير: ``line_id`` (لو السطر موجود) · ``account_id`` · ``party_kind`` / ``party_id`` · ``debit`` / ``credit``
        · ``old_debit`` / ``old_credit`` (اللي الشاشة شافته) · ``cost_center_id`` · ``description`` · ``label``
        · ``new_row`` (سطر جديد من «حسابات تانية» — لو الطرف ليه سطر على نفس الحساب ← مايتكررش).
        """
        PermissionService.require(f"{PERM}.edit")
        PermissionService.require(f"{PERM}.save")
        if post:
            PermissionService.require(f"{PERM}.post")
        try:
            with self.db.atomic() as tx:
                # Version zero is the unsaved draft shown when the singleton is absent.
                if expected_version == 0:
                    if not self.repository.seed_missing_draft(tx):
                        if self.repository.header(ex=tx):
                            raise self._conflict(tx, "مستند الأرصدة الافتتاحية")
                        raise BusinessError("فيه بيانات افتتاحية بدون مستند. راجع الأرصدة الافتتاحية قبل حفظ الرصيد.")
                    expected_version = 1
                before = self._lock(tx)
                if post:
                    self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=SOURCE_ID)
                balance_date = before["balance_date"]
                lines_before: list[dict] = []
                lines_after: list[dict] = []
                head = dict(before)
                if header is not None:
                    d = header.get("balance_date")
                    if isinstance(d, dt.datetime):
                        d = d.date()
                    if not isinstance(d, dt.date):
                        raise BusinessError("تاريخ الأرصدة مطلوب.")
                    notes = " ".join(str(header.get("notes") or "").split()) or None
                    if notes and len(notes) > 500:
                        raise BusinessError("«الملاحظات» أطول من المسموح (500 حرف).")
                    if (d, notes) != (before["balance_date"], before["notes"]):
                        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=SOURCE_ID)
                        self._check_year(tx, d)
                        if d != balance_date:
                            balance_date = d
                            for source in self.repository.direct_sources(tx):
                                line = self.repository.line(source - 1, ex=tx, for_update=True)
                                if line is None:
                                    raise BusinessError("فيه قيد افتتاحي من غير سطر مطابق في المستند.")
                                self._sync_direct(tx, d, line, line)
                        self.repository.update_header({"balance_date": d, "notes": notes}, SESSION.user_id, ex=tx)
                if changes:
                    year = self.repository.year_for(balance_date, ex=tx)
                    if year and year["status"] == "closed":
                        raise BusinessError("سنة الافتتاح مقفولة. اختار تاريخ في سنة مفتوحة.")
                for n, change in enumerate(changes or [], start=1):
                    old, new = self._apply(tx, change, n)
                    if old is not None:
                        if self.posting.repository.entry_id_for_source(DOC_TYPE, old["id"] + 1, ex=tx):
                            self._sync_direct(tx, balance_date, old, new)
                        lines_before.append(old)
                    if new is not None:
                        lines_after.append(new)
                if lines_before or lines_after:
                    self.repository.touch(SESSION.user_id, ex=tx)
                head = self.repository.header(ex=tx)
                if head["row_version"] != before["row_version"]:
                    self._record(tx, "update", before, head, lines_before, lines_after)
                if post:
                    self._post(tx, head)
                return int(self.repository.header(ex=tx)["row_version"])
        except psycopg.errors.UniqueViolation as exc:
            raise BusinessError("الرصيد ده اتسجل من جهاز تاني في نفس اللحظة (مايتكررش) — دوس «تحديث».") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    # ---- من شاشة العميل / المورد (جوه transaction الحفظ بتاعها) ------------------------
    def _check_direct(self, tx: Executor, source: int, old: dict | None, date: dt.date | None = None) -> bool:
        """Never replace a journal on a numeric source match alone."""
        entry = self.posting.repository.entry_for_source(DOC_TYPE, source, ex=tx)
        if not entry:
            return False
        fields = ("account_id", "cost_center_id", *PARTY_COLUMNS.values(), "debit", "credit")
        valid = (old is not None and entry["source_no"] == f"OB-{old['id']}"
                 and entry["status"] == "posted" and not entry["entry_no"] and entry["lines_count"] == 2
                 and (date is None or entry["entry_date"] == date))
        if valid:
            lines = self.posting.journal.entry_lines(entry["id"], ex=tx)
            opening = self.repository.opening_account(ex=tx)
            valid = (opening and any(row["account_id"] == opening["id"] for row in lines)
                     and any(all(row[k] == old[k] for k in fields) for row in lines))
        if not valid:
            raise BusinessError("قيد الطرف مش مطابق لسطر الافتتاح. راجع اليومية قبل تعديل الرصيد.")
        return True

    def _sync_direct(self, tx: Executor, date: dt.date, old: dict | None, new: dict | None) -> None:
        """Under the singleton lock, replace only this line's journal in the caller's transaction."""
        source = (new or old)["id"] + 1
        if self._check_direct(tx, source, old):
            PermissionService.require(f"{PERM}.unpost")
        self._check_year(tx, date)
        if not new:
            self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=source)
            return
        PermissionService.require(f"{PERM}.post")
        amount = new["debit"] - new["credit"]
        party = next(((k, new[c]) for k, c in PARTY_COLUMNS.items() if new.get(c)), None)
        self.posting.post_document(
            tx, doc_type=DOC_TYPE, source_id=source, source_no=f"OB-{new['id']}",
            entry_date=date, description=DESCRIPTION,
            lines=[PostingLine("line", amount, account_id=new["account_id"], party=party,
                               cost_center_id=new["cost_center_id"], description=new["description"]),
                   PostingLine("opening", amount)])

    def _save_supplement(self, tx: Executor, kind: str, party_id: int, source: int, current: dict | None,
                         account_id: int | None, d: Decimal, c: Decimal, label: str) -> bool:
        """A later party is outside the frozen OB. Keep its original journal date on edits."""
        if current:
            PermissionService.require(f"{PERM}.unpost")
        elif self.posting.repository.entry_id_for_source(DOC_TYPE, source, ex=tx):
            raise BusinessError("قيد الافتتاح المستقل مش مطابق للطرف. راجع اليومية.")
        date = current["entry_date"] if current else self.repository.today(tx)
        self._check_year(tx, date)
        if not (d or c):
            return self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=source)
        PermissionService.require(f"{PERM}.post")
        if not account_id:
            raise BusinessError("اختار مجموعة لها حساب رقابة.")
        self.posting.post_document(
            tx, doc_type=DOC_TYPE, source_id=source, source_no=f"OB-{kind[0].upper()}-{party_id}",
            entry_date=date, description=f"رصيد أول المدة — {label}",
            lines=[PostingLine("line", d - c, account_id=account_id, party=(kind, party_id)),
                   PostingLine("opening", d - c)])
        return True

    def set_party_balance(self, tx: Executor, kind: str, party_id: int, debit: Any, credit: Any,
                          old_debit: Any = None, old_credit: Any = None, label: str = "") -> bool:
        """خانة «رصيد أول المدة»: حساب المجموعة الحالي يُستخدم عند تغيير الرصيد فقط.

        ``old_*`` = اللي الشاشة شافته (``None`` = من غير تحقق). ← ``True`` لو حاجة اتغيّرت.
        """
        if kind not in ("customer", "supplier"):
            raise BusinessError("رصيد أول المدة من الشاشة دي للعملاء والموردين بس.")
        label = label or PARTY_LABELS[kind]
        d, c = money_pair(debit, credit, f"رصيد أول المدة ({label})")
        # شاشات العملاء والموردين بتبعت الخانة حتى وهي فاضية. تصفير رصيد موجود يفضل خاضع لقفل المستند.
        source = self._supplement_source(kind, party_id)
        if (not d and not c and self.repository.party_line(kind, int(party_id), ex=tx) is None
                and not self.repository.supplement(kind, party_id, source, ex=tx)):
            return False
        try:
            header = self._lock(tx, draft=False, seed_missing=bool(d or c))
            state, current = self._party_state(kind, party_id, header, tx)
            cur_d = Decimal(current["debit"]) if current else ZERO
            cur_c = Decimal(current["credit"]) if current else ZERO
            # Party forms always send the amount, even for a notes-only edit.
            # A changed group default must not post a draft or move an existing journal.
            if (cur_d, cur_c) == (d, c):
                return False
            if state == "posted":
                raise BusinessError("مستند الأرصدة الافتتاحية مرحّل — رصيد أول المدة مايتعدّلش "
                                    "(عدّله من شاشة الأرصدة الافتتاحية بترحيل الفرق).")
            if old_debit is not None or old_credit is not None:
                old = money_pair(old_debit, old_credit, f"رصيد أول المدة ({label})")
                if old != (cur_d, cur_c):
                    raise self._conflict(tx, f"رصيد أول المدة لـ «{label}»")
            PermissionService.require(f"{PERM}.edit")
            PermissionService.require(f"{PERM}.save")
            account_id = self.repository.party_control_account(kind, int(party_id), ex=tx)
            if state == "supplement":
                return self._save_supplement(tx, kind, party_id, source, current, account_id, d, c, label)
            change = {"cost_center_id": (current or {}).get("cost_center_id"),
                      "line_id": current["id"] if current else None, "account_id": account_id,
                      "party_kind": kind, "party_id": party_id, "debit": d, "credit": c,
                      "old_debit": cur_d, "old_credit": cur_c, "label": label,
                      "description": (current or {}).get("description")}
            old_line, new_line = self._apply(tx, change, 1)
            self._sync_direct(tx, header["balance_date"], old_line, new_line)
            self.repository.touch(SESSION.user_id, ex=tx)
            after = self.repository.header(ex=tx)
            self._record(tx, "update", header, after, [old_line] if old_line else [], [new_line] if new_line else [])
        except psycopg.errors.UniqueViolation as exc:
            raise BusinessError("رصيد أول المدة ده اتسجل من جهاز تاني في نفس اللحظة — دوس «تحديث».") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return True

    # ---- الترحيل / إلغاء الترحيل -------------------------------------------------
    @staticmethod
    def _journal_line(row: dict, amount: Decimal) -> PostingLine:
        party = next(((k, row[c]) for k, c in PARTY_COLUMNS.items() if row.get(c)), None)
        return PostingLine("line", amount, account_id=row["account_id"], party=party,
                           cost_center_id=row["cost_center_id"], description=row.get("description"))

    def _operation(self, tx: Executor, head: dict, description: str, lines: list[PostingLine]) -> int:
        return self.posting.post_document(
            tx, doc_type=DOC_TYPE, source_id=self.repository.operation_source(tx), source_no=SOURCE_NO,
            entry_date=head["balance_date"], description=description, lines=lines, numbered=True)

    def _verify_screen(self, tx: Executor, head: dict) -> None:
        if not self.repository.screen_matches(head["balance_date"], tx):
            raise BusinessError("صافي قيود الافتتاح مش مطابق للمستند. راجع اليومية والأرصدة قبل الترحيل.")

    def adjust(self, changes: list[dict], expected_version: int) -> int | None:
        """Post the net change per account, party and cost center without replacing earlier journals."""
        for action in ("edit", "save", "post"):
            PermissionService.require(f"{PERM}.{action}")
        try:
            with self.db.atomic() as tx:
                head = self._lock(tx, draft=False)
                self.guard.check(tx, head, expected_version, entity=ENTITY, entity_id=SOURCE_ID)
                if head["status"] != "posted" or not expected_version:
                    raise BusinessError("تعديل الفرق محتاج مستند مرحّل. حدّث الشاشة.")
                if not changes:
                    return None
                self._check_year(tx, head["balance_date"])
                # Only this transaction sees the temporary draft. No inventory or journal is unposted.
                self.repository.set_status("draft", SESSION.user_id, ex=tx)
                before, after = [], []
                for i, change in enumerate(changes, 1):
                    old, new = self._apply(tx, change, i)
                    if old:
                        before.append(old)
                    if new:
                        after.append(new)
                totals = {}
                rows = {}
                for sign, batch in ((-1, before), (1, after)):
                    for row in batch:
                        key = (row["account_id"], row["cost_center_id"], *(row[c] for c in PARTY_COLUMNS.values()))
                        totals[key] = totals.get(key, ZERO) + sign * (row["debit"] - row["credit"])
                        rows[key] = row
                posting = [self._journal_line(rows[k], amount) for k, amount in totals.items() if amount]
                entry_id = None
                if posting:
                    posting.append(PostingLine("opening", sum(totals.values(), ZERO)))
                    entry_id = self._operation(tx, head, "تعديل الأرصدة الافتتاحية", posting)
                self._verify_screen(tx, head)
                self.repository.finish_adjustment(head, SESSION.user_id, ex=tx)
                self._record(tx, "update", head, self.repository.header(ex=tx), before, after)
                return entry_id
        except psycopg.errors.UniqueViolation as exc:
            raise BusinessError("الرصيد مكرر. حدّث الشاشة وراجع السطور.") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def _post(self, tx: Executor, head: dict[str, Any]) -> None:
        lines = self.repository.lines(ex=tx)
        stock = self.stock.lines(ex=tx)
        if not lines and not stock:
            raise BusinessError("مفيش ولا رصيد في المستند — اكتب الأرصدة الأول.")
        self._check_year(tx, head["balance_date"])
        # Check older data before replacing any direct journals. No per-party queries here.
        seen = self.repository.supplement_sources(tx)
        for line in lines:
            if line["section"] in ("cus", "sup"):
                kind = "customer" if line["section"] == "cus" else "supplier"
                key = self._supplement_source(kind, line[PARTY_COLUMNS[kind]])
                if key in seen:
                    raise BusinessError(f"رصيد افتتاحي مكرر للطرف «{line['party_name']}». راجع السطور قبل الترحيل.")
                seen.add(key)
        if not self.repository.screen_is_clear(tx):
            raise BusinessError("فيه رصيد سابق باليومية مش مطابق لحالة المسودة. راجع قيود الافتتاح قبل الترحيل.")
        direct = self.repository.direct_sources(tx)
        if direct:
            PermissionService.require(f"{PERM}.unpost")
            by_source = {line["id"] + 1: line for line in lines}
            for source in direct:
                if not self._check_direct(tx, source, by_source.get(source), head["balance_date"]):
                    raise BusinessError("فيه قيد افتتاحي من غير سطر مطابق في المستند.")
                self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=source)
        posting: list[PostingLine] = []
        total = ZERO
        for s in stock:                                          # بضاعة أول المدة ← حساب المخزون من نوع الصنف
            value = Decimal(s["value"])
            if not s["is_virtual"] and value > 0:
                total += value
                posting.append(PostingLine("inventory", value, category_id=s["category_id"]))
        for line in lines:
            amount = Decimal(line["debit"]) - Decimal(line["credit"])
            total += amount
            posting.append(self._journal_line(line, amount))
        posting.append(PostingLine("opening", total))
        if any(Decimal(p.amount) for p in posting):              # كله صفر (بضاعة وهمي / بسعر صفر بس) ← مفيش قيد
            self._operation(tx, head, DESCRIPTION, posting)
        if stock:
            self.ledger.post(tx, doc_type=STOCK_DOC, source_id=SOURCE_ID, source_no=SOURCE_NO,
                             movement_date=head["balance_date"],
                             lines=[StockLine(int(s["item_id"]), int(s["warehouse_id"]), Decimal(s["qty"]),
                                              s["stock_kind"], unit_cost=None if s["is_virtual"] else s["unit_cost"])
                                    for s in stock])
        self._verify_screen(tx, head)
        self.repository.set_status("posted", SESSION.user_id, ex=tx)
        after = self.repository.header(ex=tx)
        self._record(tx, "post", head, after, [], [])

    def post(self, expected_version: int | None = None) -> None:
        """ترحيل المستند المحفوظ ← قيد أوتوماتيك واحد OB (الفرق على 34)."""
        PermissionService.require(f"{PERM}.post")
        try:
            with self.db.atomic() as tx:
                head = self._lock(tx)
                self.guard.check(tx, head, expected_version, entity=ENTITY, entity_id=SOURCE_ID)
                self._post(tx, head)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def unpost(self, expected_version: int | None = None) -> None:
        """إلغاء الترحيل (بالصلاحية بس): قيد عكسي والمستند يرجع مسودة ويتعدّل."""
        PermissionService.require(f"{PERM}.unpost")
        try:
            with self.db.atomic() as tx:
                head = self._lock(tx, draft=False)
                self.guard.check(tx, head, expected_version, entity=ENTITY, entity_id=SOURCE_ID)
                if head["status"] != "posted":
                    raise BusinessError("مستند الأرصدة الافتتاحية مش مرحّل.")
                self._check_year(tx, head["balance_date"])
                self._verify_screen(tx, head)
                reverse = [self._journal_line(row, row["amount"])
                           for row in self.repository.reversal_lines(head["balance_date"], tx)]
                if reverse:
                    self._operation(tx, head, "عكس الأرصدة الافتتاحية", reverse)
                if not self.repository.screen_is_clear(tx):
                    raise BusinessError("صافي قيود الافتتاح ما اتصفّرش بعد العكس. تم إلغاء العملية.")
                self.ledger.remove(tx, doc_type=STOCK_DOC, source_id=SOURCE_ID,
                                   allow_negative=SESSION.can(f"{PERM}.negative"))
                self.repository.set_status("draft", SESSION.user_id, ex=tx)
                self._record(tx, "unpost", head, self.repository.header(ex=tx), [], [])
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    # ---- اختيارات «حسابات تانية» ----------------------------------------------------
    def choices(self) -> dict[str, Any]:
        PermissionService.require(f"{PERM}.view")
        from app.repositories.journal_repository import JournalRepository  # noqa: PLC0415

        journal = JournalRepository(self.db)
        opening = self.repository.opening_account() or {}
        accounts = [a for a in self.repository.account_choices()
                    if a["id"] != opening.get("id") and a.get("role_code") != "inventory"]
        return {"accounts": accounts, "cost_centers": journal.cost_center_choices()}

    def parties(self, kind: str, party_id: int | None = None) -> list[dict[str, Any]]:
        """خانة الطرف في «حسابات تانية»: كلهم (وقت البحث بس) أو واحد."""
        PermissionService.require(f"{PERM}.view")
        from app.repositories.journal_repository import JournalRepository  # noqa: PLC0415

        return JournalRepository(self.db).party_choices(kind, party_id=party_id)
