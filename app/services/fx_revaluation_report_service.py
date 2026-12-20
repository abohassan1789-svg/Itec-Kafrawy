"""كشف تقييم شهر مرحّل. الأرصدة والأسعار من المستند نفسه حتى لو السعر الحالي اتغيّر."""
from collections import Counter
from decimal import Decimal

from app.database.db import get_db
from app.repositories.fx_revaluation_report_repository import FxRevaluationReportRepository
from app.services.errors import BusinessError
from app.services.fx_revaluation_service import DOC_TYPE, KIND_LABELS, REV_TYPE, party_of
from app.services.permission_service import PermissionService

ZERO = Decimal("0.00")


def _totals(rows):
    gain = sum((r["diff"] for r in rows if r["diff"] > 0), ZERO)
    loss = sum((-r["diff"] for r in rows if r["diff"] < 0), ZERO)
    return dict(count=len(rows), gain=gain, loss=loss, value=gain-loss,
                book_amount=sum((r["book_amount"] for r in rows), ZERO),
                new_amount=sum((r["new_amount"] for r in rows), ZERO))


def _reconcile(run, rows, entries):
    # مجموع كل جانب = الأرباح + الخسائر. الصافي وحده ممكن يبقى صفر مع وجود قيدين.
    totals = _totals(rows)
    expected = totals["gain"] + totals["loss"]
    valid = (run["line_count"], run["total_gain"], run["total_loss"]) == (
        totals["count"], totals["gain"], totals["loss"])
    by_type = {e["source_type"]: e for e in entries}
    valid &= len(entries) == len(by_type)
    for e in entries:
        for key in ("debit", "credit"):
            e[key] = sum((line[key] for line in e["lines"]), ZERO)
        valid &= e["source_no"] == run["doc_no"] and e["debit"] == e["credit"] == expected
        for line in e["lines"]:
            valid &= line["currency_code"] is None and line["amount_fc"] is None
            line["account"] = f"{line['account_code']} — {line['account_name']}"
    closing, reverse = by_type.get(DOC_TYPE), by_type.get(REV_TYPE)
    if not expected:
        valid &= not entries
    elif not closing or not reverse:
        valid = False
    else:
        valid &= closing["entry_date"] == run["entry_date"] and reverse["entry_date"] == run["reverse_date"]
        # نفس الحساب والطرف والقيمة مع عكس الجانب، حتى لو أكتر من عملة لنفس الطرف.
        actual = Counter((l["account_id"], party_of(l), l["debit"]-l["credit"]) for l in closing["lines"])
        mirror = Counter((l["account_id"], party_of(l), l["credit"]-l["debit"]) for l in reverse["lines"])
        balances = Counter((r["account_id"], party_of(r), r["diff"]) for r in rows if r["diff"])
        types = {l["account_id"]: l["account_type"] for l in closing["lines"]}
        offsets = Counter((types[account], party, amount)
                          for account, party, amount in (actual - balances).elements())
        expected_offsets = Counter((kind, None, amount) for kind, amount in
                                   (("revenue", -totals["gain"]), ("expense", totals["loss"])) if amount)
        valid &= actual == mirror and balances <= actual and offsets == expected_offsets
        valid &= len(entries) == 2
    return dict(expected=expected, closing=closing["debit"] if closing else ZERO,
                reverse=reverse["debit"] if reverse else ZERO, matched=valid)


class FxRevaluationReportService:
    PERM = "rep.fx_revaluation_report"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = FxRevaluationReportRepository(self.db)

    @classmethod
    def require_access(cls, *, export=False):
        PermissionService.require(cls.PERM + ".view")
        if export:
            PermissionService.require(cls.PERM + ".export")

    def choices(self):
        self.require_access()
        return self.repository.posted_runs()

    def check_current(self, result, *, export=False):
        self.require_access(export=export)
        original = result["run"]
        current = self.repository.current(original["id"])
        if not current or current["status"] != "posted" or current["row_version"] != original["row_version"]:
            raise BusinessError("تقييم الشهر اتغيّر أو اتلغى ترحيله. حدّث الكشف قبل المتابعة.")

    def print_report(self, run_id, *, version, **filters):
        self.require_access(export=True)
        result = self.report(run_id, **filters)
        if result["run"]["row_version"] != version:
            raise BusinessError("تقييم الشهر اتغيّر. حدّث الكشف قبل الطباعة.")
        return result

    def report(self, run_id, *, currency=None, kind=None, keyword=""):
        self.require_access()
        data = self.repository.snapshot(run_id)
        if data is None:
            raise BusinessError("التقييم مش موجود أو اتلغى ترحيله. حدّث قائمة الشهور.")
        run, lines, rates, entries = data
        by_code = {r["currency_code"].strip(): r for r in rates}
        if currency is not None and currency not in by_code:
            raise BusinessError("العملة مش موجودة في التقييم ده.")
        if kind is not None and kind not in KIND_LABELS:
            raise BusinessError("اختار نوع حساب صحيح.")
        keyword = keyword.strip().casefold()
        rows, groups = [], {}
        for line in lines:
            code = line["currency_code"].strip()
            rate = by_code[code]
            item = f"{line['ref_code']} — {line['ref_name']}"
            lookup = f"{line['account_code']} · {item}"
            line.update(item=item, lookup=lookup, currency=code, kind_label=KIND_LABELS[line["kind"]], value=line["diff"],
                        source="يدوي" if rate["is_manual"] else "أسعار الصرف",
                        rate_date=None if rate["is_manual"] else rate["auto_rate_date"])
            text = f"{lookup} {line['account_name']}".casefold()
            if (currency and code != currency) or (kind and line["kind"] != kind) or keyword not in text:
                continue
            rows.append(line)
            groups.setdefault(code, []).append(line)
        summary = [dict(currency=c, **_totals(items)) for c, items in sorted(groups.items())]
        return dict(run=run, rows=rows, choices=lines, currencies=sorted(by_code), entries=entries,
                    summary=summary, filtered=bool(currency or kind or keyword), **_totals(rows),
                    **_reconcile(run, lines, entries))
