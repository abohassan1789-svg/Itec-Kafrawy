"""«الإهلاك» — القيد الشهري للأصول الثابتة (المرحلة 10ب — البند التاني، النموذج 1، اختيار المستخدم 2026-12-07).

* **شهر واحد كل مرة وبالترتيب** — أول مستند خالص أي شهر، وبعده الشهر اللي بعد آخر شهر بس (القاعدة بتتأكد).
* «💾 حفظ مسودة» = البرنامج **بيحسب** إهلاك الشهر ويحفظه مسودة برقم ``DEP-2026-00001`` · «✔ ترحيل» = **قيد واحد
  للشهر**: مدين مصروف إهلاك كل فئة / دائن مجمع كل فئة (مجمّع بالحساب — التفاصيل في سطور المستند) · لو حاجة اتغيّرت
  بعد حفظ المسودة (أصل جديد اترحّل · أصل اتوقف من جهاز تاني …) الترحيل **بيرفض** («الأرقام اتغيّرت — دوس إعادة
  حساب») · «↩ إلغاء الترحيل» لآخر شهر بس والشهر بيرجع مسودة · المسودة بتتمسح.
* **مين بيدخل** (كله من غير ☑): الأصول المرحّلة المستحقة. اللي مابيدخلش (ويتعرض في الجدول بسببه): المسودة ·
  الموقوف مؤقتاً · اللي اتهلك بالكامل · اللي بداية إهلاكه لسه ماجتش.
* **الأصل بياخد الصف الجاي في جدوله** (``depreciation_schedule``) لكل شهر **لسه مااتغطّاش** من أول شهر في جدوله لحد
  شهر المستند: المتأخر (اتسجّل في نوفمبر وبداية إهلاكه أغسطس) ← أغسطس … نوفمبر كلهم مع أول شهر يترحّل (سطر لكل
  شهر) · **الموقوف** ← الشهور دي بتتعلّم «موقوف» بصفر، ولما يرجع **يكمّل جدوله من مكانه** (العمر بيطول ومفيش شهر
  بيضيع).
* الحساب **جوه قفل الأصول ``FOR UPDATE``** في نفس الـ transaction (بعد advisory lock المستندات) · row_version على
  كل حاجة · كل حاجة في ``sec.audit_log``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.depreciation_repository import LINE_FIELDS, DepreciationRepository
from app.repositories.voucher_repository import VoucherRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.fixed_asset_service import add_months, depreciation_schedule
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService

ZERO = Decimal("0")
DOC_TYPE = "depreciation"
ENTITY, ENTITY_LABEL = "acc.depreciation_runs", "إهلاك الأصول الثابتة"
MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر",
          "ديسمبر")
STALE = "الأرقام اتغيّرت بعد حفظ المسودة ({why}) — دوس «🔄 إعادة حساب» قبل الترحيل."


def fmt(amount: Decimal) -> str:
    return f"{amount:,.2f}"


def month_name(day: dt.date) -> str:
    return f"{MONTHS[day.month - 1]} {day.year}"


def month_start(day: dt.date) -> dt.date:
    return dt.date(day.year, day.month, 1)


def month_end(day: dt.date) -> dt.date:
    return add_months(month_start(day), 1) - dt.timedelta(days=1)


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


def method_label(asset: dict[str, Any]) -> str:
    if asset["method"] == "declining":
        return f"متناقص {Decimal(asset['declining_rate']).normalize():f}%"
    return "قسط ثابت"


def asset_rows(asset: dict[str, Any], first_year_start: dt.date | None) -> list[dict[str, Any]]:
    """صفوف جدول إهلاك الأصل اللي بتتهلك في البرنامج (من غير صف «مجمع أول المدة» بتاع القديم) — ``row_no`` = الترتيب."""
    opening_until = None
    if asset["acquisition_kind"] == "opening" and first_year_start is not None:
        opening_until = add_months(month_start(first_year_start), -1)
    rows = depreciation_schedule(asset["cost"], asset["salvage_value"], asset["life_years"], asset["method"],
                                 asset["declining_rate"], asset["depreciation_start"], opening_until=opening_until,
                                 opening_accum=asset["opening_accum"] if opening_until else None)
    return [r for r in rows if not r["opening"]]


def _months(first: dt.date, last: dt.date) -> list[dt.date]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = add_months(m, 1)
    return out


def _key(line: dict[str, Any]) -> tuple:
    return tuple(int(line[k]) if k.endswith("_id") else
                 (Decimal(line[k]) if k == "amount" else line[k]) for k in LINE_FIELDS)


class DepreciationService:
    PERM = "acc.depreciation"

    def __init__(self, db: Database | None = None, repository: DepreciationRepository | None = None,
                 audit: AuditService | None = None, posting: PostingService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or DepreciationRepository(self.db)
        self.cash = VoucherRepository(self.db)                 # أسماء الحسابات لمعاينة القيد
        self.audit = audit or AuditService(self.db)
        self.posting = posting or PostingService(self.db)
        self.guard = ConcurrencyGuard(self.db)

    # ---- الحساب -------------------------------------------------------------------
    def compute(self, period: dt.date, *, ex: Executor | None = None, exclude_run_id: int | None = None,
                lock: bool = False) -> dict[str, Any]:
        """إهلاك الشهر: ``lines`` (سطور المستند) + ``skipped`` (الأصول اللي مش داخلة وسببها).

        ``lock`` = الأصول المرحّلة بتتقفل ``FOR UPDATE`` (لازم ``ex`` = Tx) — الحساب والكتابة في نفس الـ transaction.
        """
        period = month_start(period)
        first_year = self.repository.first_year_start(ex=ex)
        covered = self.repository.covered(exclude_run_id, ex=ex)
        lines: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for a in self.repository.depreciable_assets(ex=ex, lock=lock):
            rows = asset_rows(a, first_year)
            done = covered.get(int(a["id"])) or {}
            next_row = int(done["last_row"]) + 1 if done.get("last_row") is not None else 0
            if next_row >= len(rows):
                skipped.append({"asset": a, "reason": "اتهلك بالكامل — القيمة الدفترية = الخردة "
                                                      f"{fmt(Decimal(a['salvage_value']))}"})
                continue
            first = rows[0]["period"]
            if first > period:
                skipped.append({"asset": a, "reason": f"بداية الإهلاك {month_name(first)}"})
                continue
            seen = set(done.get("periods") or [])
            todo = [m for m in _months(first, period) if m not in seen]
            if not todo:
                continue
            base = {"asset_id": int(a["id"]), "category_id": int(a["category_id"]),
                    "expense_account_id": int(a["expense_account_id"]), "accum_account_id": int(a["accum_account_id"])}
            if a["depreciation_frozen"]:
                lines += [{**base, "period": m, "kind": "frozen", "row_no": None, "amount": ZERO} for m in todo]
                skipped.append({"asset": a, "reason": "⏸ الإهلاك موقوف مؤقتاً (من «سجل الأصول الثابتة») — "
                                                      "هيكمّل جدوله من مكانه لما يرجع", "frozen": True})
                continue
            for m, row in zip(todo, rows[next_row:]):
                lines.append({**base, "period": m, "kind": "depr", "row_no": next_row, "amount": row["amount"]})
                next_row += 1
        for a in self.repository.draft_assets(ex=ex):
            skipped.append({"asset": a, "reason": "مسودة — مش مرحّل (بيدخل الإهلاك بعد الترحيل)"})
        depr = [ln for ln in lines if ln["kind"] == "depr"]
        return {"period": period, "lines": lines, "skipped": skipped,
                "asset_count": len({ln["asset_id"] for ln in depr}),
                "total": sum((Decimal(ln["amount"]) for ln in depr), ZERO)}

    def _rows(self, lines: list[dict[str, Any]], prior: dict[int, Decimal] | None = None,
              ex: Executor | None = None) -> list[dict[str, Any]]:
        """صف لكل أصل في الجدول: الشهور · القسط · المجمع قبل · إهلاك الشهر · المجمع بعد · القيمة الدفترية بعد."""
        depr = [ln for ln in lines if ln["kind"] == "depr"]
        ids = sorted({int(ln["asset_id"]) for ln in depr})
        assets = self.repository.assets(ids, ex=ex) if ids else {}
        if prior is None:
            covered = self.repository.covered(None, ex=ex) if ids else {}
            prior = {i: Decimal((covered.get(i) or {}).get("used") or 0) for i in ids}
        out: list[dict[str, Any]] = []
        for aid in ids:
            a = assets[aid]
            mine = sorted((ln for ln in depr if int(ln["asset_id"]) == aid), key=lambda ln: ln["period"])
            amount = sum((Decimal(ln["amount"]) for ln in mine), ZERO)
            before = Decimal(a["opening_accum"]) + Decimal(prior.get(aid, ZERO))
            out.append({"asset_id": aid, "code": a["code"], "name_ar": a["name_ar"],
                        "category_name": a["category_name"], "method": method_label(a),
                        "months": [ln["period"] for ln in mine], "monthly": Decimal(mine[0]["amount"]),
                        "accum_before": before, "amount": amount, "accum_after": before + amount,
                        "book_after": Decimal(a["cost"]) - before - amount, "cost": Decimal(a["cost"]),
                        "seq": a["seq"]})
        out.sort(key=lambda r: r["seq"])
        return out

    def _entry_lines(self, lines: list[dict[str, Any]]) -> list[PostingLine]:
        """قيد واحد: مدين مصروف كل فئة / دائن مجمع كل فئة (المحرك بيجمّع بالحساب)."""
        exp: dict[int, Decimal] = {}
        acc: dict[int, Decimal] = {}
        for ln in lines:
            if ln["kind"] != "depr":
                continue
            exp[int(ln["expense_account_id"])] = exp.get(int(ln["expense_account_id"]), ZERO) + Decimal(ln["amount"])
            acc[int(ln["accum_account_id"])] = acc.get(int(ln["accum_account_id"]), ZERO) + Decimal(ln["amount"])
        return ([PostingLine("expense", v, account_id=k) for k, v in exp.items()]
                + [PostingLine("accum", v, account_id=k) for k, v in acc.items()])

    def _preview_entry(self, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        posting = self._entry_lines(lines)
        if not posting:
            return []
        built = self.posting.build(DOC_TYPE, posting)
        names = self.cash.accounts([ln["account_id"] for ln in built])
        return [{"account_code": names[ln["account_id"]]["code"], "account_name": names[ln["account_id"]]["name_ar"],
                 "debit": ln["debit"], "credit": ln["credit"]} for ln in built]

    # ---- قراية للشاشة --------------------------------------------------------------
    def runs(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.runs()

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.get_run(int(run_id))

    def last_run(self) -> dict[str, Any] | None:
        return self.repository.last_run()

    def next_period(self) -> dt.date:
        """الشهر الجاي: بعد آخر مستند · ولو مفيش: أول شهر فيه أصل مستحق (وإلا الشهر الحالي)."""
        last = self.repository.last_run()
        if last is not None:
            return last["period"] if last["status"] == "draft" else add_months(last["period"], 1)
        first_year = self.repository.first_year_start()
        firsts = []
        for a in self.repository.depreciable_assets():
            if a["depreciation_frozen"]:
                continue
            rows = asset_rows(a, first_year)
            if rows:
                firsts.append(rows[0]["period"])
        return min(firsts) if firsts else month_start(dt.date.today())

    def months(self) -> list[dt.date]:
        """شهور السنين المالية كلها (للاختيار) + أي شهر عليه مستند."""
        PermissionService.require(f"{self.PERM}.view")
        out: set[dt.date] = set()
        for y in self.repository.open_years():
            out.update(_months(month_start(y["start_date"]), month_start(y["end_date"])))
        out.update(r["period"] for r in self.repository.runs())
        return sorted(out)

    def month_state(self, period: dt.date) -> dict[str, Any]:
        """كل اللي الشاشة محتاجاه لشهر: المستند (لو موجود) · صفوف الأصول · اللي مش داخلين · القيد · المسموح."""
        PermissionService.require(f"{self.PERM}.view")
        period = month_start(period)
        run = next((r for r in self.repository.runs() if r["period"] == period), None)
        last = self.repository.last_run()
        allowed_new = run is None and (last is None or (last["status"] == "posted"
                                                        and period == add_months(last["period"], 1)))
        state: dict[str, Any] = {"period": period, "entry_date": month_end(period), "run": run, "last": last,
                                 "allowed_new": allowed_new, "rows": [], "skipped": [], "entry": [],
                                 "total": ZERO, "asset_count": 0, "message": ""}
        if run is not None:
            stored = self.repository.run_lines(int(run["id"]))
            prior = {int(ln["asset_id"]): Decimal(ln["prior"]) for ln in stored}
            state["rows"] = self._rows(stored, prior)
            if run["status"] == "draft":
                live = self.compute(period, exclude_run_id=int(run["id"]))
                state["skipped"] = live["skipped"]
                if run.get("stale_note"):                     # أصل في المسودة اتباع / اتستبعد (0064)
                    state["message"] = STALE.format(why=run["stale_note"])
                elif sorted(map(_key, live["lines"])) != sorted(map(_key, stored)):
                    state["message"] = STALE.format(why="فيه أصل اتضاف أو اتوقف أو اتغيّر من ساعة الحفظ")
            else:
                frozen = sorted({int(ln["asset_id"]) for ln in stored if ln["kind"] == "frozen"})
                assets = self.repository.assets(frozen) if frozen else {}
                state["skipped"] = [{"asset": assets[i], "reason": "⏸ الإهلاك كان موقوف مؤقتاً", "frozen": True}
                                    for i in frozen]
            state["total"], state["asset_count"] = Decimal(run["total_amount"]), int(run["asset_count"])
            if run["status"] == "posted":
                entry = self.posting.entry_for(DOC_TYPE, int(run["id"]))
                state["entry"] = [{"account_code": ln["account_code"], "account_name": ln["account_name"],
                                   "debit": ln["debit"], "credit": ln["credit"]}
                                  for ln in (entry or {}).get("lines") or []]
            else:
                state["entry"] = self._preview_entry(stored)
        elif allowed_new:
            live = self.compute(period)
            state.update(rows=self._rows(live["lines"]), skipped=live["skipped"], total=live["total"],
                         asset_count=live["asset_count"], entry=self._preview_entry(live["lines"]))
        else:
            nxt = self.next_period()
            state["message"] = (f"فيه مسودة إهلاك {month_name(last['period'])} ({last['doc_no']}) — رحّلها أو امسحها "
                                "الأول." if last and last["status"] == "draft"
                                else f"الإهلاك بالترتيب — الشهر الجاي {month_name(nxt)}.")
        state["skipped"].sort(key=lambda s: s["asset"]["seq"])
        return state

    def entry_for(self, run_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        return self.posting.entry_for(DOC_TYPE, int(run_id))

    # ---- مساعدات الكتابة ---------------------------------------------------------------
    def _lock(self, tx: Executor, run_id: int, expected_version: int | None, *, draft_only: bool = False,
              posted_only: bool = False) -> dict[str, Any]:
        before = self.repository.get_run(int(run_id), ex=tx, for_update=True)
        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=run_id)
        if before is None:
            raise BusinessError("مستند الإهلاك ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        label = f"إهلاك {month_name(before['period'])} ({before['doc_no']})"
        if before["year_status"] == "closed":
            raise BusinessError(f"السنة المالية {before['year_code']} مقفولة — {label} مايتغيّرش.")
        if draft_only and before["status"] != "draft":
            raise BusinessError(f"{label} مرحّل.")
        if posted_only and before["status"] != "posted":
            raise BusinessError(f"{label} مش مرحّل.")
        return before

    def _record(self, tx: Executor, action: str, run_id: int, before: dict | None, after: dict | None,
                lines: dict | None = None) -> None:
        row = after or before or {}
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=run_id, entity_label=ENTITY_LABEL,
                          record_label=f"{row.get('doc_no') or ''} — "
                                       f"{month_name(row['period']) if row.get('period') else ''} — "
                                       f"{fmt(Decimal(row.get('total_amount') or 0))}",
                          before=before, after=after, lines=lines)

    def _fill(self, tx: Executor, run_id: int, period: dt.date, expected_version: int | None) -> dict[str, Any]:
        """يحسب الشهر جوه قفل الأصول ويكتب السطور والإجماليات."""
        result = self.compute(period, ex=tx, exclude_run_id=run_id, lock=True)
        self.repository.delete_lines(run_id, ex=tx)
        self.repository.insert_lines(run_id, result["lines"], ex=tx)
        updated = self.repository.update_totals(run_id, result["asset_count"], result["total"], ex=tx,
                                                expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=run_id)
        return result

    # ---- حفظ مسودة / إعادة حساب / ترحيل / إلغاء ترحيل / مسح -------------------------------
    def save_draft(self, period: dt.date) -> int:
        """يحسب إهلاك الشهر ويحفظه مسودة برقم (الترتيب والرقم من القاعدة) ← id المستند."""
        PermissionService.require(f"{self.PERM}.create")
        PermissionService.require(f"{self.PERM}.save")
        if not isinstance(period, dt.date):
            raise BusinessError("اختار الشهر.")
        period = month_start(period)
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                had_runs = self.repository.last_run(ex=tx) is not None
                run_id = self.repository.insert_run(period, SESSION.user_id, ex=tx)
                result = self._fill(tx, run_id, period, None)
                if not had_runs and not result["lines"]:
                    raise BusinessError(f"مفيش أصول مستحقة إهلاك لحد {month_name(period)}.")
                after = self.repository.get_run(run_id, ex=tx)
                self._record(tx, "create", run_id, None, after,
                             {"acc.depreciation_lines": {"before": [], "after": result["lines"]}})
        except psycopg.errors.UniqueViolation as exc:
            raise BusinessError(f"إهلاك {month_name(period)} اتحفظ من جهاز تاني في نفس اللحظة — دوس «تحديث».") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return run_id

    def recalculate(self, run_id: int, expected_version: int | None = None) -> None:
        """إعادة حساب المسودة (الأصول اتغيّرت من ساعة الحفظ)."""
        PermissionService.require(f"{self.PERM}.save")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                before = self._lock(tx, int(run_id), expected_version, draft_only=True)
                old = self.repository.run_lines(int(run_id), ex=tx)
                result = self._fill(tx, int(run_id), before["period"], expected_version)
                after = self.repository.get_run(int(run_id), ex=tx)
                self._record(tx, "update", int(run_id), before, after,
                             {"acc.depreciation_lines": {"before": old, "after": result["lines"]}})
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def post(self, run_id: int, expected_version: int | None = None) -> str:
        """ترحيل المسودة بقيد واحد ← رقم المستند. الأرقام اتغيّرت من ساعة الحفظ ← بيرفض («إعادة حساب»)."""
        PermissionService.require(f"{self.PERM}.post")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                # أصل في المسودة اتباع (0064) — قبل فحص الإصدار عشان الرسالة تبقى «الأرقام اتغيّرت» مش «اتعدّل».
                peek = self.repository.get_run(int(run_id), ex=tx, for_update=True)
                if peek is not None and peek["status"] == "draft" and peek.get("stale_note"):
                    raise BusinessError(STALE.format(why=peek["stale_note"]))
                before = self._lock(tx, int(run_id), expected_version, draft_only=True)
                stored = self.repository.run_lines(int(run_id), ex=tx)
                live = self.compute(before["period"], ex=tx, exclude_run_id=int(run_id), lock=True)
                if sorted(map(_key, live["lines"])) != sorted(map(_key, stored)):
                    raise BusinessError(STALE.format(why="أصل اتضاف أو اتوقف أو اتغيّر من جهاز تاني"))
                # شهر من غير إهلاك (كل الأصول موقوفة مثلاً) بيترحّل من غير قيد عشان الترتيب يكمّل.
                updated = self.repository.set_status(int(run_id), "posted", SESSION.user_id, ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=run_id)
                after = self.repository.get_run(int(run_id), ex=tx)
                if Decimal(after["total_amount"]) > 0:
                    self.posting.post_document(
                        tx, doc_type=DOC_TYPE, source_id=int(run_id), source_no=after["doc_no"],
                        entry_date=after["entry_date"],
                        description=f"إهلاك الأصول الثابتة عن {month_name(after['period'])} — "
                                    f"{after['asset_count']} أصل",
                        lines=self._entry_lines(stored))
                self._record(tx, "post", int(run_id), before, after)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return after["doc_no"]

    def unpost(self, run_id: int, expected_version: int | None = None) -> None:
        """إلغاء ترحيل **آخر شهر بس** (بالصلاحية): القيد بيتمسح والشهر بيرجع مسودة برقمه."""
        PermissionService.require(f"{self.PERM}.unpost")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                before = self._lock(tx, int(run_id), expected_version, posted_only=True)
                later = self.repository.later_run(before["period"], ex=tx)
                if later is not None:
                    raise BusinessError(f"إلغاء الترحيل لآخر شهر بس — بعد {month_name(before['period'])} فيه إهلاك "
                                        f"{month_name(later['period'])} ({later['doc_no']}): الغيه / امسحه الأول.")
                self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=int(run_id))
                updated = self.repository.set_status(int(run_id), "draft", None, ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=run_id)
                after = self.repository.get_run(int(run_id), ex=tx)
                self._record(tx, "unpost", int(run_id), before, after)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    def delete_draft(self, run_id: int, expected_version: int | None = None) -> None:
        """مسح المسودة (رقمها بيرجع للمسودة الجاية — القاعدة)."""
        PermissionService.require(f"{self.PERM}.delete")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                before = self._lock(tx, int(run_id), expected_version, draft_only=True)
                old = self.repository.run_lines(int(run_id), ex=tx)
                deleted = self.repository.delete_run(int(run_id), ex=tx, expected_version=expected_version)
                self.guard.ensure(tx, deleted, expected_version, entity=ENTITY, entity_id=run_id)
                self._record(tx, "delete", int(run_id), before, None,
                             {"acc.depreciation_lines": {"before": old, "after": []}})
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    # ---- «سجل الأصول الثابتة» --------------------------------------------------------
    def asset_history(self, asset_id: int) -> dict[dt.date, dict[str, Any]]:
        """الشهور اللي اتغطّت للأصل ← ``{period: {doc_no, status, entry_no, amount, kind, row_no}}``."""
        return {r["period"]: r for r in self.repository.asset_history(int(asset_id))}

    def posted_total(self, asset_id: int) -> Decimal:
        return Decimal(self.repository.posted_summary(int(asset_id))["total"])
