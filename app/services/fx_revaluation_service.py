"""«💱 إعادة تقييم العملات الأجنبية» (المرحلة 10ب — آخر بند، النموذج 9 «لوحة مختصرة»، قرارات المستخدم 2026-12-10).

* **قيد تقييم آخر الشهر + قيد عكسي أوتوماتيك أول يوم في الشهر اللي بعده** (اتأكد مع المستخدم بمثال): عميل عليه
  100$ بسعر 48 (4,800) وسعر آخر الشهر 50 ← التقييم: مدين العميل 200 / دائن 4304 · أول الشهر الجاي العكسي بيرجّعه
  4,800 · ولما يدفع بسعر 51 سند القبض بيقفل الفاتورة بـ 4,800 والفرق 300 محقق على 4301 زي ما هو. **الرصيد بالعملة
  والسندات وفروق السداد المحققة مابيتغيّرش فيهم حاجة** — سطور القيدين من غير عملة (الجنيه بس).
* **إيه اللي بيتقيّم**: كل رصيد بالعملة على خزنة أو بنك أو طرف (عميل · مورد · موظف · شريك) من القيود المرحّلة لحد آخر
  الشهر. الإيراد والمخزون والضريبة والمصروف بسعر يوم المستند ومابيتقيّموش (قرار المستخدم 2026-12-25) · من غير ☑ · الرصيد اللي بقى صفر بالعملة اتقفل خلاص (مابيتقيّمش).
* **السعر**: من «أسعار الصرف» (``core.rate_on`` آخر يوم في الشهر) **ويتعدّل في المستند بس** · لو آخر سعر أقدم من
  اليوم ده ← تنبيه · ولو مفيش سعر خالص ← لازم يتكتب.
* **أي آخر شهر** · الشهر مرة واحدة · مش قبل آخر شهر مترحّل · مسودة واحدة في المرة · ديسمبر محتاج السنة الجاية.
* «💾 حفظ مسودة» = البرنامج **بيحسب** ويحفظ برقم ``REV-2026-00001`` (ولو المسودة موجودة: بيحفظ الأسعار اللي اتعدّلت
  ويحسب من جديد) · «✔ ترحيل» = **القيدين مع بعض** · حاجة اتغيّرت بعد الحفظ (سند جديد بعملة · سعر اتغيّر في «أسعار
  الصرف») ← الترحيل **بيرفض** («الأرقام اتغيّرت — 🔄 إعادة حساب») · «↩ إلغاء الترحيل» لآخر شهر بس وبيلغي القيدين.
* الحساب **جوه advisory lock المستندات** في نفس الـ transaction · row_version على المستند · كل حاجة في
  ``sec.audit_log``.
"""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.fx_revaluation_repository import LINE_FIELDS, FxRevaluationRepository
from app.repositories.voucher_repository import VoucherRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.depreciation_service import month_end, month_name, month_start
from app.services.errors import BusinessError
from app.services.fixed_asset_service import add_months
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService

ZERO = Decimal("0")
CENT = Decimal("0.01")
RATE_Q = Decimal("0.000001")
DOC_TYPE, REV_TYPE = "fx_revaluation", "fx_revaluation_rev"
ENTITY, ENTITY_LABEL = "acc.fx_revaluations", "إعادة تقييم العملات الأجنبية"
STALE = "الأرقام اتغيّرت بعد حفظ المسودة ({why}) — دوس «🔄 إعادة حساب» قبل الترحيل."
KIND_LABELS = {"treasury": "خزنة", "bank": "بنك", "customer": "عميل", "supplier": "مورد", "employee": "موظف",
               "partner": "شريك", "other": "حساب تاني"}
PARTY_KINDS = ("customer", "supplier", "employee", "partner")


def fmt(amount: Any) -> str:
    return f"{Decimal(amount):,.2f}"


def fd(day: dt.date | None) -> str:
    return f"{day:%d/%m/%Y}" if day else ""


def rate_text(value: Any) -> str:
    return f"{Decimal(value):,.4f}"


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


def parse_rate(value: Any, code: str) -> Decimal:
    try:
        rate = Decimal(str(value).strip().replace(",", "")) if value not in (None, "") else ZERO
    except InvalidOperation:
        raise BusinessError(f"سعر {code} «{value}» مش رقم.") from None
    if not rate.is_finite() or rate <= 0:
        raise BusinessError(f"سعر إقفال {code} لازم يبقى أكبر من صفر.")
    if rate >= Decimal("1000000000000"):
        raise BusinessError(f"سعر إقفال {code} أكبر من المسموح.")
    return rate.quantize(RATE_Q, rounding=ROUND_HALF_UP)


def _key(line: dict[str, Any]) -> tuple:
    """مفتاح السطر للمقارنة (الطرف + الحساب + العملة + الرصيد بالعملة + الدفتري)."""
    return (int(line["account_id"]), *[int(line[f"{k}_id"]) if line.get(f"{k}_id") else 0 for k in PARTY_KINDS],
            str(line["currency_code"]).strip(), Decimal(line["balance_fc"]), Decimal(line["book_amount"]))


def party_of(line: dict[str, Any]) -> tuple[str, int] | None:
    for kind in PARTY_KINDS:
        if line.get(f"{kind}_id"):
            return kind, int(line[f"{kind}_id"])
    return None


class FxRevaluationService:
    PERM = "acc.fx_revaluation"

    def __init__(self, db: Database | None = None, repository: FxRevaluationRepository | None = None,
                 audit: AuditService | None = None, posting: PostingService | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or FxRevaluationRepository(self.db)
        self.cash = VoucherRepository(self.db)                 # أسماء الحسابات لمعاينة القيد
        self.audit = audit or AuditService(self.db)
        self.posting = posting or PostingService(self.db)
        self.guard = ConcurrencyGuard(self.db)

    # ---- الأسعار -----------------------------------------------------------------
    def _rates(self, period: dt.date, codes: list[str], given: dict[str, Any] | None, *,
               stored: dict[str, dict] | None = None, ex: Executor | None = None) -> dict[str, dict[str, Any]]:
        """سعر كل عملة: اللي اتكتب (``given``) · وإلا المحفوظ يدوي (``stored`` + ``is_manual``) · وإلا «أسعار الصرف».

        ← {code: {currency_code, currency_name, rate (أو None), auto_rate, auto_rate_date, is_manual, old}}.
        """
        eom = month_end(period)
        auto = self.repository.closing_rates(codes, eom, ex=ex) if codes else {}
        out: dict[str, dict[str, Any]] = {}
        for code in sorted(codes):
            a = auto.get(code) or {}
            auto_rate = Decimal(a["rate"]).quantize(RATE_Q) if a.get("rate") is not None else None
            auto_date = a.get("rate_date")
            rate: Decimal | None = auto_rate
            if given and given.get(code) not in (None, ""):
                rate = parse_rate(given[code], code)
            elif stored and code in stored and stored[code]["is_manual"]:
                rate = Decimal(stored[code]["rate"]).quantize(RATE_Q)
            manual = rate is not None and rate != auto_rate
            out[code] = {"currency_code": code, "currency_name": a.get("name_ar") or code, "rate": rate,
                         "auto_rate": auto_rate, "auto_rate_date": auto_date, "is_manual": manual,
                         "old": auto_date is not None and auto_date < eom}
        return out

    def prev_rates(self, period: dt.date, ex: Executor | None = None) -> tuple[dict | None, dict[str, Decimal]]:
        """آخر تقييم مترحّل قبل الشهر وأسعاره (لعمود «سعر آخر تقييم قبله»)."""
        prev = self.repository.last_posted(before=month_start(period), ex=ex)
        if prev is None:
            return None, {}
        return prev, {r["currency_code"].strip(): Decimal(r["rate"])
                      for r in self.repository.run_rates(int(prev["id"]), ex=ex)}

    # ---- الحساب -------------------------------------------------------------------
    def compute(self, period: dt.date, rates: dict[str, Any] | None = None, *, ex: Executor | None = None,
                stored_rates: dict[str, dict] | None = None) -> dict[str, Any]:
        """تقييم الشهر: ``lines`` (سطر لكل رصيد أجنبي) + ``rates`` (سعر كل عملة) + الإجماليات + ``missing``."""
        period = month_start(period)
        balances = self.repository.foreign_balances(month_end(period), ex=ex)
        codes = sorted({str(b["currency_code"]).strip() for b in balances})
        rate_info = self._rates(period, codes, rates, stored=stored_rates, ex=ex)
        lines: list[dict[str, Any]] = []
        for b in balances:
            code = str(b["currency_code"]).strip()
            r = rate_info[code]["rate"]
            fc, book = Decimal(b["balance_fc"]), Decimal(b["book_amount"])
            line = {**b, "currency_code": code, "balance_fc": fc, "book_amount": book, "rate": r,
                    "new_amount": None, "diff": None}
            if r is not None:
                new = (fc * r).quantize(CENT, rounding=ROUND_HALF_UP)
                line.update(new_amount=new, diff=new - book)
            lines.append(line)
        return self._totals({"period": period, "lines": lines, "rates": rate_info,
                             "missing": [c for c, v in rate_info.items() if v["rate"] is None]})

    @staticmethod
    def _totals(result: dict[str, Any]) -> dict[str, Any]:
        diffs = [Decimal(ln["diff"]) for ln in result["lines"] if ln.get("diff") is not None]
        gain = sum((d for d in diffs if d > 0), ZERO)
        loss = sum((-d for d in diffs if d < 0), ZERO)
        result.update(gain=gain, loss=loss, net=gain - loss, count=len(result["lines"]))
        return result

    def _entry_lines(self, lines: list[dict[str, Any]], reverse: bool = False) -> list[PostingLine]:
        """سطر لكل رصيد بالفرق (بإشارته) + سطر أرباح بمجموعها + سطر خسائر بمجموعها — نفس السطور للعكسي (القواعد
        بتقلب الجنب). العملة على البيان للعلم بس (السطر من غير عملة — الرصيد بالعملة مابيتغيّرش)."""
        out: list[PostingLine] = []
        gain = loss = ZERO
        for ln in lines:
            diff = Decimal(ln["diff"])
            if not diff:
                continue
            gain += diff if diff > 0 else ZERO
            loss += -diff if diff < 0 else ZERO
            text = (f"{'عكس ' if reverse else ''}تقييم {fmt(abs(Decimal(ln['balance_fc'])))} {ln['currency_code']} "
                    f"بسعر {rate_text(ln['rate'])}")
            out.append(PostingLine("balance", diff, account_id=int(ln["account_id"]), party=party_of(ln),
                                   description=text))
        if gain:
            out.append(PostingLine("gain", gain))
        if loss:
            out.append(PostingLine("loss", loss))
        return out

    def _preview(self, lines: list[dict[str, Any]], reverse: bool = False) -> list[dict[str, Any]]:
        if any(ln.get("diff") is None for ln in lines):
            return []
        posting = self._entry_lines(lines, reverse)
        if not posting:
            return []
        built = self.posting.build(REV_TYPE if reverse else DOC_TYPE, posting)
        return self._named(built, lines)

    def _named(self, built: list[dict[str, Any]], lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        names = self.cash.accounts([ln["account_id"] for ln in built])
        parties = {(party_of(ln) or ("", 0)): ln.get("ref_name") for ln in lines if party_of(ln)}
        out = []
        for ln in built:
            party = party_of(ln)
            out.append({"account_code": names[ln["account_id"]]["code"],
                        "account_name": names[ln["account_id"]]["name_ar"],
                        "party_name": parties.get(party, "") if party else "",
                        "description": ln.get("description") or "", "debit": ln["debit"], "credit": ln["credit"]})
        return out

    def _posted_entry(self, doc_type: str, run_id: int) -> list[dict[str, Any]]:
        entry = self.posting.entry_for(doc_type, int(run_id))
        return [{"account_code": ln["account_code"], "account_name": ln["account_name"],
                 "party_name": ln.get("party_name") or "", "description": ln.get("description") or "",
                 "debit": ln["debit"], "credit": ln["credit"]} for ln in (entry or {}).get("lines") or []]

    # ---- قراية للشاشة --------------------------------------------------------------
    def runs(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.runs()

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        return self.repository.get_run(int(run_id))

    def next_period(self, today: dt.date | None = None) -> dt.date:
        """الشهر المقترح: المسودة لو فيه · وإلا آخر شهر خلص ولسه مااتقيّمش (ولو اتقيّم: اللي بعد آخر مترحّل)."""
        draft = self.repository.draft_run()
        if draft is not None:
            return draft["period"]
        candidate = add_months(month_start(today or dt.date.today()), -1)
        last = self.repository.last_posted()
        if last is not None and last["period"] >= candidate:
            return add_months(last["period"], 1)
        return candidate

    def months(self) -> list[dt.date]:
        """شهور السنين المالية كلها (للاختيار) + أي شهر عليه مستند."""
        PermissionService.require(f"{self.PERM}.view")
        out: set[dt.date] = set()
        for y in self.repository.years():
            m = month_start(y["start_date"])
            while m <= y["end_date"]:
                out.add(m)
                m = add_months(m, 1)
        out.update(r["period"] for r in self.repository.runs())
        return sorted(out)

    def _rate_rows(self, period: dt.date, rates: dict[str, dict]) -> list[dict[str, Any]]:
        prev, prev_rates = self.prev_rates(period)
        out = []
        for code, r in sorted(rates.items()):
            p = prev_rates.get(code)
            rate = r.get("rate")
            change = ((Decimal(rate) - p) / p * 100) if (p and rate is not None) else None
            out.append({**r, "prev_rate": p, "prev_period": prev["period"] if prev else None, "change": change})
        return out

    def _blocked(self, period: dt.date) -> str:
        """ليه شهر جديد مايتعملش (أو "")."""
        draft = self.repository.draft_run()
        if draft is not None and draft["period"] != period:
            return (f"فيه مسودة تقييم {month_name(draft['period'])} ({draft['doc_no']}) — رحّلها أو امسحها الأول.")
        last = self.repository.last_posted()
        if last is not None and period <= last["period"]:
            return (f"مينفعش تقيّم {month_name(period)} — آخر تقييم مترحّل {month_name(last['period'])} "
                    f"({last['doc_no']}) (مش قبله).")
        year = self.repository.year_of(month_end(period))
        if year is None:
            return f"مفيش سنة مالية فيها تاريخ {fd(month_end(period))} — ضيفها من «السنة المالية والفترات»."
        if year["status"] == "closed":
            return f"السنة المالية {year['year_code']} مقفولة — مينفعش قيد فيها."
        return ""

    def _post_block(self, period: dt.date) -> str:
        """ليه الترحيل ممنوع حتى لو المسودة جاهزة (السنة اللي فيها القيد العكسي) — أو ""."""
        rev = add_months(month_start(period), 1)
        year = self.repository.year_of(rev)
        if year is None:
            return (f"القيد العكسي بتاريخ {fd(rev)} — سنة {rev.year} لسه مااتعملتش. اعملها من «السنة المالية "
                    "والفترات» الأول.")
        if year["status"] == "closed":
            return f"القيد العكسي بتاريخ {fd(rev)} — السنة المالية {year['year_code']} مقفولة."
        return ""

    def _stale_reason(self, stored_lines: list[dict], stored_rates: dict[str, dict],
                      live: dict[str, Any]) -> str:
        if sorted(map(_key, stored_lines)) != sorted(map(_key, live["lines"])):
            return "سند أو حركة جديدة بعملة أجنبية اتسجّلت أو اتلغت بتاريخ قبل آخر الشهر"
        for code, r in live["rates"].items():
            s = stored_rates.get(code)
            if s is None:
                return f"عملة جديدة {code}"
            if not s["is_manual"] and r["rate"] is not None and Decimal(s["rate"]) != r["rate"]:
                return f"سعر {code} اتغيّر في «أسعار الصرف»"
        return ""

    def month_state(self, period: dt.date, rates: dict[str, Any] | None = None) -> dict[str, Any]:
        """كل اللي الشاشة محتاجاه لشهر: المستند · الأسعار · الأرصدة · الإجماليات · القيدين · المسموح · الرسالة.

        ``rates`` = أسعار اتعدّلت في الشاشة ولسه مااتحفظتش (معاينة) — ``dirty`` لو مختلفة عن المسودة المحفوظة.
        """
        PermissionService.require(f"{self.PERM}.view")
        period = month_start(period)
        run = self.repository.run_for(period)
        state: dict[str, Any] = {"period": period, "entry_date": month_end(period),
                                 "reverse_date": add_months(period, 1), "run": run, "rows": [], "rates": [],
                                 "entry": [], "reverse": [], "gain": ZERO, "loss": ZERO, "net": ZERO, "count": 0,
                                 "missing": [], "message": "", "stale": False, "dirty": False, "allowed_new": False,
                                 "blocked": "", "post_block": self._post_block(period),
                                 "last": self.repository.last_posted(), "later": self.repository.later_run(period)}
        if run is not None and run["status"] == "posted":
            stored = self.repository.run_lines(int(run["id"]))
            srates = {r["currency_code"].strip(): r for r in self.repository.run_rates(int(run["id"]))}
            state.update(rows=stored, rates=self._rate_rows(period, {
                c: {"currency_code": c, "currency_name": r["currency_name"], "rate": Decimal(r["rate"]),
                    "auto_rate": r["auto_rate"], "auto_rate_date": r["auto_rate_date"], "is_manual": r["is_manual"],
                    "old": bool(r["auto_rate_date"] and r["auto_rate_date"] < month_end(period))}
                for c, r in srates.items()}))
            state["lines"] = stored
            self._totals(state)
            state["entry"] = self._posted_entry(DOC_TYPE, int(run["id"]))
            state["reverse"] = self._posted_entry(REV_TYPE, int(run["id"]))
            live = self.compute(period, stored_rates=srates)
            if self._stale_reason(stored, srates, live).startswith("سند"):
                state["message"] = ("فيه حركات بعملة اتسجّلت بعد الترحيل بتاريخ قبل آخر الشهر — التقييم المترحّل "
                                    "مايشملهاش (لو عايز تشملها: الغي الترحيل و«🔄 إعادة حساب»).")
            state.pop("lines", None)
            return state
        if run is not None:                                          # مسودة
            stored = self.repository.run_lines(int(run["id"]))
            srates = {r["currency_code"].strip(): r for r in self.repository.run_rates(int(run["id"]))}
            live = self.compute(period, stored_rates=srates)
            why = self._stale_reason(stored, srates, live)
            if rates:
                preview = self.compute(period, rates, stored_rates=srates)
                dirty = any(preview["rates"][c]["rate"] != Decimal(srates[c]["rate"])
                            for c in preview["rates"] if c in srates and preview["rates"][c]["rate"] is not None)
            else:
                preview, dirty = None, False
            if dirty:
                shown = preview
                state["message"] = "سعر الإقفال اتعدّل ولسه مااتحفظش — «💾 حفظ مسودة» يحفظه ويحسب من جديد."
            elif why:
                shown = live
                state.update(message=STALE.format(why=why), stale=True)
            else:
                shown = {"lines": stored, "rates": {c: {
                    "currency_code": c, "currency_name": r["currency_name"], "rate": Decimal(r["rate"]),
                    "auto_rate": r["auto_rate"], "auto_rate_date": r["auto_rate_date"], "is_manual": r["is_manual"],
                    "old": bool(r["auto_rate_date"] and r["auto_rate_date"] < month_end(period))}
                    for c, r in srates.items()}, "missing": []}
                self._totals(shown)
            state["dirty"] = dirty
        else:
            state["blocked"] = self._blocked(period)
            state["allowed_new"] = not state["blocked"]
            shown = self.compute(period, rates)
            if state["blocked"]:
                state["message"] = state["blocked"]
        state.update(rows=shown["lines"], rates=self._rate_rows(period, shown["rates"]), missing=shown["missing"],
                     gain=shown["gain"], loss=shown["loss"], net=shown["net"], count=shown["count"])
        if not shown["missing"]:
            try:
                state["entry"] = self._preview(shown["lines"])
                state["reverse"] = self._preview(shown["lines"], reverse=True)
            except BusinessError as exc:                              # حساب افتراضي ناقص مثلاً
                state["entry_error"] = str(exc)
        return state

    def entry_for(self, run_id: int, reverse: bool = False) -> dict[str, Any] | None:
        PermissionService.require(f"{self.PERM}.view")
        return self.posting.entry_for(REV_TYPE if reverse else DOC_TYPE, int(run_id))

    # ---- مساعدات الكتابة ---------------------------------------------------------------
    def _lock(self, tx: Executor, run_id: int, expected_version: int | None, *, draft_only: bool = False,
              posted_only: bool = False) -> dict[str, Any]:
        before = self.repository.get_run(int(run_id), ex=tx, for_update=True)
        self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=run_id)
        if before is None:
            raise BusinessError("مستند إعادة التقييم ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
        label = f"تقييم {month_name(before['period'])} ({before['doc_no']})"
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
        net = Decimal(row.get("total_gain") or 0) - Decimal(row.get("total_loss") or 0)
        self.audit.record(tx, action=action, entity=ENTITY, entity_id=run_id, entity_label=ENTITY_LABEL,
                          record_label=f"{row.get('doc_no') or ''} — "
                                       f"{month_name(row['period']) if row.get('period') else ''} — صافي {fmt(net)}",
                          before=before, after=after, lines=lines)

    def _fill(self, tx: Executor, run_id: int, period: dt.date, rates: dict[str, Any] | None,
              stored_rates: dict[str, dict] | None, expected_version: int | None) -> dict[str, Any]:
        """يحسب الشهر جوه الـ transaction ويكتب الأسعار والسطور والإجماليات."""
        result = self.compute(period, rates, ex=tx, stored_rates=stored_rates)
        if result["missing"]:
            codes = "، ".join(result["missing"])
            raise BusinessError(f"مفيش سعر لـ {codes} يوم {fd(month_end(period))} ولا قبله في «أسعار الصرف» — "
                                "اكتبه في «سعر الإقفال» أو سجّله في «العملات وأسعار الصرف».")
        rate_rows = [{k: r[k] for k in ("currency_code", "rate", "auto_rate", "auto_rate_date", "is_manual")}
                     for r in result["rates"].values()]
        self.repository.replace_children(run_id, rate_rows, result["lines"], ex=tx)
        updated = self.repository.update_totals(run_id, result["count"], result["gain"], result["loss"], ex=tx,
                                                expected_version=expected_version)
        self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=run_id)
        return result

    @staticmethod
    def _plain(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{k: ln.get(k) for k in LINE_FIELDS} for ln in lines]

    # ---- حفظ مسودة / إعادة حساب / ترحيل / إلغاء ترحيل / مسح -------------------------------
    def save_draft(self, period: dt.date, rates: dict[str, Any] | None = None, *, run_id: int | None = None,
                   expected_version: int | None = None) -> int:
        """جديد: يحسب الشهر ويحفظه مسودة برقم · موجود (``run_id``): يحفظ أسعار الإقفال اللي اتعدّلت ويحسب من جديد."""
        if not isinstance(period, dt.date):
            raise BusinessError("اختار الشهر.")
        period = month_start(period)
        if run_id is not None:
            return self._update_draft(int(run_id), rates, expected_version)
        PermissionService.require(f"{self.PERM}.create")
        PermissionService.require(f"{self.PERM}.save")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                new_id = self.repository.insert_run(period, SESSION.user_id, ex=tx)   # الترتيب والرقم من القاعدة
                if not self.repository.foreign_balances(month_end(period), ex=tx):
                    raise BusinessError(f"مفيش أرصدة بعملة أجنبية لحد {fd(month_end(period))} — مفيش حاجة تتقيّم.")
                result = self._fill(tx, new_id, period, rates, None, None)
                after = self.repository.get_run(new_id, ex=tx)
                self._record(tx, "create", new_id, None, after,
                             {"acc.fx_revaluation_lines": {"before": [], "after": self._plain(result["lines"])}})
        except psycopg.errors.UniqueViolation as exc:
            raise BusinessError(f"تقييم {month_name(period)} اتحفظ من جهاز تاني في نفس اللحظة — دوس «تحديث».") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return new_id

    def _update_draft(self, run_id: int, rates: dict[str, Any] | None, expected_version: int | None,
                      action: str = "update") -> int:
        PermissionService.require(f"{self.PERM}.save")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                before = self._lock(tx, run_id, expected_version, draft_only=True)
                old = self.repository.run_lines(run_id, ex=tx)
                stored = {r["currency_code"].strip(): r for r in self.repository.run_rates(run_id, ex=tx)}
                result = self._fill(tx, run_id, before["period"], rates, stored, expected_version)
                after = self.repository.get_run(run_id, ex=tx)
                self._record(tx, action, run_id, before, after,
                             {"acc.fx_revaluation_lines": {"before": self._plain(old),
                                                           "after": self._plain(result["lines"])}})
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return run_id

    def recalculate(self, run_id: int, expected_version: int | None = None) -> None:
        """إعادة حساب المسودة: الأرصدة من جديد · السعر اليدوي زي ما هو · السعر الأوتوماتيك من «أسعار الصرف» تاني."""
        self._update_draft(int(run_id), None, expected_version)

    def post(self, run_id: int, expected_version: int | None = None) -> str:
        """ترحيل المسودة: قيد التقييم (آخر الشهر) + القيد العكسي (أول اللي بعده) ← رقم المستند."""
        PermissionService.require(f"{self.PERM}.post")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                before = self._lock(tx, int(run_id), expected_version, draft_only=True)
                block = self._post_block(before["period"])
                if block:
                    raise BusinessError(block)
                stored = self.repository.run_lines(int(run_id), ex=tx)
                srates = {r["currency_code"].strip(): r for r in self.repository.run_rates(int(run_id), ex=tx)}
                live = self.compute(before["period"], ex=tx, stored_rates=srates)
                why = self._stale_reason(stored, srates, live)
                if why:
                    raise BusinessError(STALE.format(why=why))
                updated = self.repository.set_status(int(run_id), "posted", SESSION.user_id, ex=tx,
                                                     expected_version=expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=run_id)
                after = self.repository.get_run(int(run_id), ex=tx)
                if Decimal(after["total_gain"]) + Decimal(after["total_loss"]) > 0:
                    month = month_name(after["period"])
                    self.posting.post_document(
                        tx, doc_type=DOC_TYPE, source_id=int(run_id), source_no=after["doc_no"],
                        entry_date=after["entry_date"],
                        description=f"إعادة تقييم الأرصدة بالعملات الأجنبية عن {month} — {after['line_count']} رصيد",
                        lines=self._entry_lines(stored))
                    self.posting.post_document(
                        tx, doc_type=REV_TYPE, source_id=int(run_id), source_no=after["doc_no"],
                        entry_date=after["reverse_date"],
                        description=f"عكس إعادة تقييم العملات الأجنبية عن {month} (قيد أوتوماتيك)",
                        lines=self._entry_lines(stored, reverse=True))
                after = self.repository.get_run(int(run_id), ex=tx)
                self._record(tx, "post", int(run_id), before, after)
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return after["doc_no"]

    def unpost(self, run_id: int, expected_version: int | None = None) -> None:
        """إلغاء ترحيل **آخر شهر بس** (بالصلاحية): القيدين بيتمسحوا والشهر بيرجع مسودة برقمه."""
        PermissionService.require(f"{self.PERM}.unpost")
        try:
            with self.db.atomic() as tx:
                self.repository.lock_runs(tx)
                before = self._lock(tx, int(run_id), expected_version, posted_only=True)
                later = self.repository.later_run(before["period"], ex=tx)
                if later is not None:
                    raise BusinessError(f"إلغاء الترحيل لآخر شهر بس — بعد {month_name(before['period'])} فيه تقييم "
                                        f"{month_name(later['period'])} ({later['doc_no']}): الغيه / امسحه الأول.")
                self.posting.unpost_document(tx, doc_type=REV_TYPE, source_id=int(run_id))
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
                             {"acc.fx_revaluation_lines": {"before": self._plain(old), "after": []}})
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc

    # ---- «إقفال السنة» --------------------------------------------------------------
    def year_end_status(self, year: dict[str, Any], ex: Executor | None = None) -> dict[str, Any]:
        """آخر شهر في السنة: اتقيّم ومترحّل؟ ← {period, run, balances (عدد الأرصدة الأجنبية آخر السنة)}."""
        period = month_start(year["end_date"])
        return {"period": period, "run": self.repository.run_for(period, ex=ex),
                "balances": len(self.repository.foreign_balances(year["end_date"], ex=ex))}
