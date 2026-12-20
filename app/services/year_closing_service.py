"""«إقفال السنة» (المرحلة 10 · سكريبت 0058 · النموذج 10 من mockups/phase10/01_year_closing.html — اختيار المستخدم
وردوده 2026-12-02: «تنبيه في الواجهة الرئيسية + شاشة مختصرة»).

* **قيد الإقفال** (``YC-2026-00001`` — أوتوماتيك قراية بس): **سطر لكل حساب فرعي إيرادات / مصروفات** بيصفّر رصيده في
  السنة (من غير مراكز تكلفة ولا مشروعات) + سطر **«الأرباح المحتجزة»** (الحساب الافتراضي ``retained`` = 33) بصافي الربح
  دائن (أو الخسارة مدين) — بتاريخ **آخر يوم في السنة**.
* **من غير قيد افتتاحي**: الدفتر واحد ومتصل، فأرصدة الميزانية بتكمّل لوحدها في السنة الجديدة — ومع الإقفال بتتحفظ
  **لقطة** بأرصدة حسابات الميزانية آخر السنة (بعد الإقفال) للعرض.
* **بيمنع الإقفال (✖):** مالوش صلاحية · السنة ماخلصتش · اللي قبلها مفتوحة (بالترتيب) · اللي بعدها مش متعرّفة · قيود أو
  مستندات مسودة بتاريخ السنة · فروق تكلفة مستنية القيد · الميزان مش متوازن · «الأرباح المحتجزة» مش متحددة.
  **تنبيه بس (⚠ / ℹ):** أرصدة بعملة أجنبية · شيكات مفتوحة. (والقاعدة بتحمي نفس الشروط — 0031 / 0056 / 0058.)
* **«↩ إلغاء الإقفال»**: صلاحية لوحدها + كلمة سر الإجراء + **سبب إجباري** (في سجل العمليات وعلى الإقفال) — القيد
  بيتمسح والسنة بتتفتح · ممنوع لو السنة اللي بعدها مقفولة.
* **جهازين:** الإقفال كله في transaction واحدة: قفل صفوف السنين (اللي قبل · السنة · اللي بعد) ``FOR UPDATE`` بالترتيب ←
  المراجعة والأرقام **من جديد جوه القفل** ← مقارنة بالأرقام اللي الشاشة عرضتها (لو جهاز تاني رحّل حاجة ← رسالة
  «⟳ تحديث» ومفيش حاجة بتتقفل) ← الإقفال + قيده ← السنة «مقفولة». أي ترحيل بتاريخ السنة من جهاز تاني بيستنى القفل وبعده
  بيترفض (السنة مقفولة).
* الصلاحيات: ``acc.year_closing``: عرض · إقفال السنة (``close``) · إلغاء الإقفال (``reopen``) · طباعة (التقرير اتأجّل).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import psycopg

from app.database.db import Database, Executor, get_db
from app.repositories.year_closing_repository import CHEQUE_OPEN, YearClosingRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.concurrency import ConcurrencyGuard
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.posting_service import PostingLine, PostingService

PERM = "acc.year_closing"
DOC_TYPE = "year_closing"
ENTITY, ENTITY_LABEL = "acc.year_end_closings", "إقفال السنة"
ACTION_NAMES = {"close": "إقفال السنة", "reopen": "إلغاء الإقفال"}
MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر",
          "ديسمبر")
ZERO = Decimal("0")
CENT = Decimal("0.01")
REASON_MAX = 500
# الأرقام اللي الشاشة بتعرضها — لو اتغيّرت جوه القفل يبقى جهاز تاني رحّل حاجة.
FINGERPRINT_KEYS = ("total_revenue", "total_expense", "net_profit", "retained_before", "lines_count")


def _db_message(exc: psycopg.Error) -> BusinessError:
    diag = getattr(exc, "diag", None)
    return BusinessError((diag.message_primary if diag else None) or str(exc))


def _dec(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT)


def fmt(value: Any) -> str:
    return f"{_dec(value):,.2f}"


def fd(value: dt.date | None) -> str:
    return value.strftime("%d/%m/%Y") if value else ""


def check(kind: str, text: str, fix: str | None = None) -> dict[str, Any]:
    """بند مراجعة: ``kind`` = ok ✔ · no ✖ (بيمنع) · wr ⚠ · in ℹ — و``fix`` = الشاشة اللي تصلّحه (target_code)."""
    return {"kind": kind, "text": text, "fix": fix}


class YearClosingService:
    def __init__(self, db: Database | None = None, repository: YearClosingRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or YearClosingRepository(self.db)
        self.posting = PostingService(self.db)
        self.audit = AuditService(self.db)
        self.guard = ConcurrencyGuard(self.db)
        self.permissions = PermissionService(self.db)

    # ---- السنين ---------------------------------------------------------------------
    def years(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        rows = self.repository.years()
        for r in rows:
            r["is_closed"] = r["status"] == "closed"
            r["label"] = f"{r['year_code']} — {'مقفولة 🔒' if r['is_closed'] else 'مفتوحة'}"
        return rows

    def default_year_id(self, rows: list[dict[str, Any]] | None = None) -> int | None:
        """أقدم سنة مفتوحة (هي اللي عليها الدور بالترتيب) — ولو كله مقفول ← آخر سنة."""
        rows = rows if rows is not None else self.repository.years()
        open_rows = [r for r in rows if r["status"] != "closed"]
        pick = open_rows[0] if open_rows else (rows[-1] if rows else None)
        return int(pick["id"]) if pick else None

    @staticmethod
    def _neighbours(rows: list[dict], year_id: int) -> tuple[dict | None, dict | None, dict | None]:
        for i, r in enumerate(rows):
            if int(r["id"]) == int(year_id):
                prev = rows[i - 1] if i > 0 and rows[i - 1]["end_date"] + dt.timedelta(days=1) == r["start_date"] else None
                nxt = rows[i + 1] if i + 1 < len(rows) else None
                if nxt is not None and nxt["start_date"] != r["end_date"] + dt.timedelta(days=1):
                    nxt = None
                return prev, r, nxt
        return None, None, None

    # ---- المراجعة والأرقام ------------------------------------------------------------
    def review(self, year_id: int) -> dict[str, Any]:
        """كل اللي الشاشة محتاجاه للسنة: الإجماليات · سطور القيد (معاينة أو المرحّل) · بنود «قبل الإقفال»."""
        PermissionService.require(f"{PERM}.view")
        with self.db.atomic() as tx:
            # لقطة واحدة من القاعدة حتى لو جهاز تاني بيرحّل دلوقتي — من غير أي قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return self._review(tx, int(year_id))

    def _review(self, tx: Executor, year_id: int) -> dict[str, Any]:
        rows = self.repository.years(tx)
        prev, year, nxt = self._neighbours(rows, year_id)
        if year is None:
            raise BusinessError("السنة المالية دي مش موجودة (ممكن تكون اتمسحت) — دوس «⟳ تحديث».")
        today = self.repository.today(tx)
        closing = self.repository.active_closing(year_id, tx)
        income = self.repository.income_balances(year, tx)
        revenue = -sum((_dec(r["balance"]) for r in income if r["account_type"] == "revenue"), ZERO)
        expense = sum((_dec(r["balance"]) for r in income if r["account_type"] != "revenue"), ZERO)
        net = revenue - expense
        retained = self.repository.retained_account(tx)
        retained_ok = bool(retained and retained["id"] and retained["is_leaf"] and retained["is_active"])
        retained_before = (-self.repository.account_balance(int(retained["id"]), year, tx)
                           if retained and retained["id"] else ZERO)
        lines = self._lines(income, net, retained)
        out: dict[str, Any] = {
            "year": year, "prev": prev, "next": nxt, "today": today, "closing": closing,
            "is_closed": year["status"] == "closed", "income": income, "lines": lines,
            "total_revenue": _dec(revenue), "total_expense": _dec(expense), "net_profit": _dec(net),
            "retained": retained if retained_ok else None, "retained_before": _dec(retained_before),
            "retained_after": _dec(retained_before + net), "lines_count": len(lines) if income else 0,
            "entry_date": year["end_date"], "closing_no": closing["closing_no"] if closing else None,
        }
        out["checks"] = self._checks(tx, out, retained, retained_ok)
        out["blockers"] = [c for c in out["checks"] if c["kind"] == "no"]
        out["ready"] = not out["is_closed"] and not out["blockers"]
        out["can_reopen"], out["reopen_note"] = self._reopen_state(out)
        out["fingerprint"] = {k: out[k] for k in FINGERPRINT_KEYS}
        return out

    @staticmethod
    def _lines(income: list[dict], net: Decimal, retained: dict | None) -> list[dict[str, Any]]:
        """معاينة سطور قيد الإقفال: كل حساب بعكس رصيده + المحتجزة بالصافي."""
        lines: list[dict[str, Any]] = []
        for r in income:
            bal = _dec(r["balance"])
            lines.append({"code": r["code"], "name": r["name"], "account_type": r["account_type"], "balance": bal,
                          "debit": -bal if bal < 0 else ZERO, "credit": bal if bal > 0 else ZERO,
                          "description": "إقفال إيراد" if r["account_type"] == "revenue" else "إقفال مصروف"})
        if income:
            lines.append({"code": retained["code"] if retained else "33",
                          "name": retained["name"] if retained else "الأرباح المحتجزة", "account_type": "equity",
                          "balance": None, "debit": -net if net < 0 else ZERO, "credit": net if net > 0 else ZERO,
                          "description": "صافي ربح السنة" if net >= 0 else "صافي خسارة السنة"})
        return [l for l in lines if l["debit"] or l["credit"]]

    def _checks(self, tx: Executor, r: dict[str, Any], retained: dict | None, retained_ok: bool) -> list[dict]:
        year, prev, nxt, today = r["year"], r["prev"], r["next"], r["today"]
        code = year["year_code"]
        out: list[dict] = []
        if r["is_closed"]:
            c = r["closing"]
            if c:
                out.append(check("ok", f"السنة {code} مقفولة — قيد الإقفال {c['closing_no']} بتاريخ {fd(c['entry_date'])} "
                                       f"(بواسطة ⁦{c.get('created_by_name') or '—'}⁩ · "
                                       f"{c['created_at'].astimezone():%d/%m/%Y %H:%M})."))
            else:
                out.append(check("wr", f"السنة {code} مقفولة من غير قيد إقفال (قبل شاشة «إقفال السنة»)."))
            if nxt is not None and nxt["status"] == "closed":
                out.append(check("in", f"السنة {nxt['year_code']} اللي بعدها مقفولة — إلغاء إقفال {code} مش مسموح "
                                       f"غير بعد إلغاء إقفال {nxt['year_code']}."))
            return out
        if not SESSION.can(f"{PERM}.close"):
            out.append(check("no", "مالكش صلاحية «إقفال السنة»."))
        if today > year["end_date"]:
            out.append(check("ok", f"السنة {code} خلصت (آخر يوم {fd(year['end_date'])})."))
        else:
            out.append(check("no", f"السنة {code} لسه ماخلصتش — آخر يوم {fd(year['end_date'])} والنهارده {fd(today)}."))
        if prev is not None:
            out.append(check("ok", f"السنة {prev['year_code']} اللي قبلها مقفولة.") if prev["status"] == "closed" else
                       check("no", f"السنة {prev['year_code']} اللي قبلها لسه مفتوحة — الإقفال بالترتيب: اقفلها الأول."))
        if nxt is not None:
            out.append(check("ok", f"السنة الجديدة {nxt['year_code']} متعرّفة ({fd(nxt['start_date'])} – "
                                   f"{fd(nxt['end_date'])}) — الأرصدة هتكمّل فيها."))
        else:
            out.append(check("no", f"السنة اللي بعد {code} مش متعرّفة — لازم تبقى موجودة عشان الأرصدة تكمّل فيها.",
                             "fiscal_years"))
        n = self.repository.draft_entries(int(year["id"]), tx)
        out.append(check("no", f"{n} قيد يومية مسودة بتاريخ {code} — رحّلهم أو امسحهم.", "journal_entries") if n else
                   check("ok", f"مفيش قيود يومية مسودة في {code}."))
        if self.repository.pending_opening(int(year["id"]), tx):
            out.append(check("no", "مستند الأرصدة الافتتاحية فيه أرصدة أو بضاعة ولسه مسودة. "
                             "راجع المستند ورحّله قبل إقفال السنة.", "opening_balances"))
        docs = self.repository.draft_documents(int(year["id"]), tx)
        if docs:
            total = sum(d["n"] for d in docs)
            what = " · ".join(f"{d['name']} {d['n']}" for d in docs)
            out.append(check("no", f"{total} مستند مسودة بتاريخ {code} ({what}) — رحّلهم أو امسحهم."))
        else:
            out.append(check("ok", f"مفيش مستندات مسودة بتاريخ {code} (فواتير · مرتجعات · سندات · مصروفات · "
                                   "تحويلات …)."))
        cost = self.repository.cost_pending(year, tx)
        if int(cost["n"]):
            out.append(check("no", f"{cost['n']} مستند فروق تكلفة مش متقيّد في {code} (صافي {fmt(cost['net'])}) — "
                                   "قيّدهم الأول.", "cost_differences"))
        else:
            out.append(check("ok", "فروق التكلفة كلها متقيّدة."))
        totals = self.repository.year_totals(year, tx)
        if _dec(totals["debit"]) == _dec(totals["credit"]):
            out.append(check("ok", f"ميزان المراجعة {code} متوازن (المدين = الدائن = {fmt(totals['debit'])})."))
        else:
            out.append(check("no", f"ميزان المراجعة {code} مش متوازن (المدين {fmt(totals['debit'])} ≠ الدائن "
                                   f"{fmt(totals['credit'])})."))
        if retained_ok:
            out.append(check("ok", f"صافي الربح هيتقفل على «{retained['code']} {retained['name']}» "
                                   "(الحساب الافتراضي «الأرباح المحتجزة»)."))
        else:
            out.append(check("no", "الحساب الافتراضي «الأرباح المحتجزة» مش متحدد (أو رئيسي / موقوف) — حدده من "
                                   "«الحسابات الافتراضية».", "default_accounts"))
        fc = self.repository.foreign_balances(year, tx)
        if fc:
            # «💱 إعادة تقييم العملات» (0065 — قرار المستخدم 2026-12-10): تنبيه (مش منع) لو آخر شهر مااتقيّمش.
            what = " · ".join(f"{f['code']} {f['name']} {fmt(f['amount_fc'])} {f['currency_code']}" for f in fc[:4])
            more = f" و{len(fc) - 4} كمان" if len(fc) > 4 else ""
            last_month = dt.date(year["end_date"].year, year["end_date"].month, 1)
            run = self.repository.fx_revaluation_for(last_month, tx)
            label = f"{MONTHS[last_month.month - 1]} {last_month.year}"
            if run is not None and run["status"] == "posted":
                out.append(check("ok", f"{label} اتقيّم ({run['doc_no']}) — الأرصدة بالعملة الأجنبية بسعر الإقفال في "
                                       "الميزانية."))
            else:
                out.append(check("wr", f"{label} مااتقيّمش وفيه أرصدة بعملة أجنبية: {what}{more} — بسعر الدفاتر؛ "
                                       "اعمل «💱 إعادة تقييم العملات» للشهر ده قبل الإقفال (تنبيه بس — مش إجباري).",
                                 "fx_revaluation"))
        cheques = self.repository.open_cheques(tx)
        if cheques:
            what = " · ".join(f"{CHEQUE_OPEN.get(c['status'], c['status'])} {c['n']}" for c in cheques)
            out.append(check("in", f"شيكات لسه مفتوحة ({what}) — بتكمّل زي ما هي في السنة الجديدة."))
        return out

    @staticmethod
    def _reopen_state(r: dict[str, Any]) -> tuple[bool, str]:
        if not r["is_closed"]:
            return False, "السنة مفتوحة."
        if not r["closing"]:
            return False, "السنة مقفولة من غير إقفال من الشاشة دي."
        if r["next"] is not None and r["next"]["status"] == "closed":
            return False, f"السنة {r['next']['year_code']} اللي بعدها مقفولة — الغي إقفالها الأول."
        if not SESSION.can(f"{PERM}.reopen"):
            return False, "مالكش صلاحية «إلغاء الإقفال»."
        return True, ""

    def closing_entry(self, year_id: int) -> dict[str, Any] | None:
        """قيد الإقفال المرحّل بسطوره (للسنة المقفولة)."""
        PermissionService.require(f"{PERM}.view")
        closing = self.repository.active_closing(int(year_id))
        return self.posting.entry_for(DOC_TYPE, int(closing["id"])) if closing else None

    def history(self) -> list[dict[str, Any]]:
        PermissionService.require(f"{PERM}.view")
        rows = self.repository.closings()
        for r in rows:
            r["status_label"] = "🔒 شغّال" if r["status"] == "closed" else f"↩ اتلغى — {r['cancel_reason']}"
        return rows

    # ---- كلمة سر الإجراء -----------------------------------------------------------------
    def needs_password(self, action: str) -> bool:
        """المستخدم الحالي محتاج كلمة سر للإجراء ده (``close`` / ``reopen``)؟ (المدير لأ)."""
        if SESSION.user is None or SESSION.is_admin:
            return False
        return self.permissions.verify_action_password(SESSION.user, f"{PERM}.{action}", "") is not None

    def _check_password(self, action: str, password: str | None) -> None:
        if SESSION.user is not None and not SESSION.is_admin:
            ok = self.permissions.verify_action_password(SESSION.user, f"{PERM}.{action}", password or "")
            if ok is False:
                raise BusinessError(f"كلمة سر «{ACTION_NAMES[action]}» غلط.")

    # ---- الإقفال ---------------------------------------------------------------------
    def close_year(self, year_id: int, expected: dict[str, Any] | None = None,
                   action_password: str | None = None) -> dict[str, Any]:
        """يقفل السنة: قيد الإقفال + اللقطة + السنة «مقفولة» — كله أو ولا حاجة.

        ``expected`` = ``fingerprint`` من ``review`` (الأرقام اللي الشاشة عرضتها) — لو اتغيّرت جوه القفل ← رسالة «تحديث».
        """
        PermissionService.require(f"{PERM}.close")
        self._check_password("close", action_password)
        try:
            with self.db.atomic() as tx:
                rows = self.repository.years(tx)
                prev, year, nxt = self._neighbours(rows, int(year_id))
                if year is None:
                    raise BusinessError("السنة المالية دي مش موجودة (ممكن تكون اتمسحت) — دوس «⟳ تحديث».")
                self.repository.lock_years([int(y["id"]) for y in (prev, year, nxt) if y], tx)
                r = self._review(tx, int(year_id))                    # من جديد جوه القفل
                code = r["year"]["year_code"]
                if r["is_closed"]:
                    raise BusinessError(f"السنة {code} اتقفلت قبل كده (ممكن من جهاز تاني) — دوس «⟳ تحديث».")
                if r["blockers"]:
                    raise BusinessError(f"السنة {code} مينفعش تتقفل:\n• "
                                        + "\n• ".join(c["text"] for c in r["blockers"]))
                if expected is not None and any(_dec(expected.get(k)) != _dec(r[k]) for k in FINGERPRINT_KEYS):
                    raise BusinessError(
                        f"السنة {code} مااتقفلتش: أرقامها اتغيّرت من ساعة ما فتحت الشاشة (صافي الربح "
                        f"{fmt(expected.get('net_profit'))} ← {fmt(r['net_profit'])}) — جهاز تاني رحّل أو لغى مستند "
                        "بتاريخها. دوس «⟳ تحديث» وراجع الأرقام تاني.")
                made = self._close(tx, r)
        except psycopg.errors.LockNotAvailable as exc:
            raise BusinessError("فيه جهاز تاني بيرحّل أو بيعدّل في السنة دي دلوقتي — استنى ثواني ودوس «⟳ تحديث» "
                                "وجرّب تاني.") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return made

    def _close(self, tx: Executor, r: dict[str, Any]) -> dict[str, Any]:
        year, retained = r["year"], r["retained"]
        net = r["net_profit"]
        balances = []
        for b in self.repository.balance_sheet(year, tx):
            bal = _dec(b["balance"]) - (net if int(b["account_id"]) == int(retained["id"]) else ZERO)
            if bal:
                balances.append({"account_id": int(b["account_id"]), "code": b["code"], "name": b["name"],
                                 "account_type": b["account_type"], "balance": str(bal)})
        if not any(int(b["account_id"]) == int(retained["id"]) for b in balances) and net:
            balances.append({"account_id": int(retained["id"]), "code": retained["code"], "name": retained["name"],
                             "account_type": "equity", "balance": str(-net)})
            balances.sort(key=lambda b: b["code"])
        head = self.repository.insert_closing({
            "fiscal_year_id": int(year["id"]), "entry_date": year["end_date"], "retained_account_id": int(retained["id"]),
            "total_revenue": r["total_revenue"], "total_expense": r["total_expense"], "net_profit": net,
            "retained_before": r["retained_before"], "retained_after": r["retained_after"],
            "lines_count": r["lines_count"], "balances": balances, "created_by": SESSION.user_id}, tx)
        closing_id, closing_no = int(head["id"]), head["closing_no"]
        if r["income"]:
            lines = [PostingLine("balance", -_dec(i["balance"]), account_id=int(i["account_id"]),
                                 description="إقفال إيراد" if i["account_type"] == "revenue" else "إقفال مصروف")
                     for i in r["income"]]
            lines.append(PostingLine("retained", net,
                                     description=f"صافي {'ربح' if net >= 0 else 'خسارة'} السنة {year['year_code']}"))
            self.posting.post_document(tx, doc_type=DOC_TYPE, source_id=closing_id, source_no=closing_no,
                                       entry_date=year["end_date"],
                                       description=f"قيد إقفال السنة المالية {year['year_code']}", lines=lines,
                                       reference=year["year_code"])
        if self.repository.set_year_status(int(year["id"]), True, SESSION.user_id, tx) != 1:
            raise BusinessError(f"السنة {year['year_code']} اتقفلت من جهاز تاني — دوس «⟳ تحديث».")
        after = self.repository.get_closing(closing_id, tx)
        self.audit.record(tx, action="lock", entity=ENTITY, entity_id=closing_id, entity_label=ENTITY_LABEL,
                          record_label=f"{closing_no} — السنة {year['year_code']} (صافي {fmt(net)})",
                          before=None, after={k: v for k, v in after.items() if k != "balances"},
                          extra={"fiscal_year_id": int(year["id"]), "year_code": year["year_code"]})
        return {"closing_no": closing_no, "id": closing_id, "year_code": year["year_code"], "net_profit": net,
                "lines_count": r["lines_count"], "entry_date": year["end_date"], "retained_after": r["retained_after"]}

    # ---- إلغاء الإقفال ---------------------------------------------------------------
    def reopen_year(self, year_id: int, reason: str, action_password: str | None = None,
                    expected_version: int | None = None) -> str:
        """يلغي إقفال السنة: الإقفال «ملغي» بالسبب ← السنة «مفتوحة» ← قيد الإقفال بيتمسح. بيرجّع رقم الإقفال."""
        PermissionService.require(f"{PERM}.reopen")
        reason = " ".join(str(reason or "").split())
        if not reason:
            raise BusinessError("اكتب سبب إلغاء الإقفال (بيتسجل في سجل العمليات).")
        if len(reason) > REASON_MAX:
            raise BusinessError(f"السبب أطول من المسموح ({REASON_MAX} حرف).")
        self._check_password("reopen", action_password)
        try:
            with self.db.atomic() as tx:
                rows = self.repository.years(tx)
                prev, year, nxt = self._neighbours(rows, int(year_id))
                if year is None:
                    raise BusinessError("السنة المالية دي مش موجودة (ممكن تكون اتمسحت) — دوس «⟳ تحديث».")
                self.repository.lock_years([int(y["id"]) for y in (prev, year, nxt) if y], tx)
                rows = self.repository.years(tx)                      # من جديد جوه القفل
                _prev, year, nxt = self._neighbours(rows, int(year_id))
                code = year["year_code"]
                before = self.repository.active_closing(int(year_id), tx, lock=True)
                if before is None:
                    raise BusinessError(f"السنة {code} مالهاش إقفال شغّال (ممكن اتلغى من جهاز تاني) — دوس «⟳ تحديث».")
                self.guard.check(tx, before, expected_version, entity=ENTITY, entity_id=before["id"])
                if nxt is not None and nxt["status"] == "closed":
                    raise BusinessError(f"السنة {nxt['year_code']} اللي بعد {code} مقفولة — الغي إقفالها الأول.")
                updated = self.repository.cancel_closing(int(before["id"]), reason, SESSION.user_id, tx, expected_version)
                self.guard.ensure(tx, updated, expected_version, entity=ENTITY, entity_id=before["id"])
                if self.repository.set_year_status(int(year_id), False, None, tx) != 1:
                    raise BusinessError(f"السنة {code} مش مقفولة — دوس «⟳ تحديث».")
                self.posting.unpost_document(tx, doc_type=DOC_TYPE, source_id=int(before["id"]))
                after = self.repository.get_closing(int(before["id"]), tx)
                self.audit.record(tx, action="unlock", entity=ENTITY, entity_id=int(before["id"]),
                                  entity_label=ENTITY_LABEL,
                                  record_label=f"{before['closing_no']} — السنة {code} (السبب: {reason})",
                                  before={k: v for k, v in before.items() if k != "balances"},
                                  after={k: v for k, v in after.items() if k != "balances"},
                                  extra={"reason": reason, "fiscal_year_id": int(year_id), "year_code": code})
        except psycopg.errors.LockNotAvailable as exc:
            raise BusinessError("فيه جهاز تاني بيعدّل في السنة دي دلوقتي — استنى ثواني ودوس «⟳ تحديث» وجرّب تاني.") from exc
        except psycopg.errors.RaiseException as exc:
            raise _db_message(exc) from exc
        return before["closing_no"]

    # ---- تنبيه الواجهة الرئيسية -----------------------------------------------------------
    def home_alert(self) -> dict[str, Any] | None:
        """السنة اللي خلصت ولسه ماتقفلتش (أقدم واحدة) — للي عنده صلاحية «عرض» إقفال السنة بس."""
        if not SESSION.can(f"{PERM}.view"):
            return None
        rows = self.repository.years()
        today = self.repository.today()
        due = [r for r in rows if r["status"] != "closed" and r["end_date"] < today]
        if not due:
            return None
        r = self.review(int(due[0]["id"]))
        return {"year_id": int(due[0]["id"]), "year_code": due[0]["year_code"],
                "days": (today - due[0]["end_date"]).days, "net_profit": r["net_profit"],
                "blockers": len(r["blockers"]), "ready": r["ready"]}
