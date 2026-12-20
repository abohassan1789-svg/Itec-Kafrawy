"""Read-only synthetic snapshot on erp_perf_test. Run from the project root."""
import common

from datetime import date
from decimal import Decimal
from pathlib import Path
from time import perf_counter as clock
from unittest.mock import patch

import pymupdf
from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QApplication

from app.repositories.fx_revaluation_report_repository import FxRevaluationReportRepository
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.fx_revaluation_report_service import FxRevaluationReportService
from app.services.fx_revaluation_service import DOC_TYPE, REV_TYPE
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens.fx_revaluation_report_screen import FxRevaluationReportScreen
from app.printing.fx_revaluation_report import fx_revaluation_pdf

RUN = dict(id=1, doc_no="REV-2026-00001", entry_date=date(2026, 11, 30), reverse_date=date(2026, 12, 1),
           period=date(2026, 11, 1), status="posted", row_version=1)


def snapshot(repo, run_id):
    assert run_id == 1
    rows = repo.db.fetch_all("""
        WITH sample AS (
            SELECT i, currency_code, rate, fc, book, round(fc*rate,2) AS amount
            FROM generate_series(1,%s) i JOIN (VALUES
            (1,'USD',50.2500,12000,594000),(2,'USD',50.2500,4500,227250),(3,'USD',50.2500,-8000,-400000),
            (4,'EUR',52.812345,5000,261000),(5,'EUR',52.812345,2400,128400),(6,'EUR',52.812345,-3200,-171200),
            (7,'SAR',13.4000,15000,201000),(8,'SAR',13.4000,8500,112200),(9,'SAR',13.4000,-6000,-81000)
            ) v(n,currency_code,rate,fc,book) ON n=1+mod(i-1,9))
        SELECT i AS account_id, currency_code, rate, fc AS balance_fc, book AS book_amount,
               amount AS new_amount, amount-book AS diff FROM sample ORDER BY i
    """, [repo.size])
    rates = {}
    totals = dict(total_gain=0, total_loss=0, line_count=len(rows))
    lines = []

    def add(account, amount, kind):
        lines.append(dict(account_id=account, account_code=str(account), account_name=kind, account_type=kind,
                          debit=max(amount, 0), credit=max(-amount, 0), currency_code=None, amount_fc=None))

    for i, row in enumerate(rows):
        code, diff = row["currency_code"], row["diff"]
        rates[code] = dict(currency_code=code, is_manual=code=="EUR", auto_rate_date=RUN["entry_date"])
        name = ("بنك الوادي", "النيل للتجارة", "المدار للتوريدات", "بنك الشرق", "الصفوة للمقاولات",
                "أفق للصناعات الهندسية", "بنك النيل", "الرواد للتوزيع", "الواحة للتجارة")[i%9]
        row.update(ref_name=name, ref_code=f"FX{i+1:05}", account_name=name, account_code=str(110001+i),
                   kind=("bank", "customer", "supplier")[i%3])
        if diff:
            totals["total_gain" if diff > 0 else "total_loss"] += abs(diff)
            add(i+1, diff, "asset")
    add(-1, -totals["total_gain"], "revenue")
    add(-2, totals["total_loss"], "expense")
    entries = [dict(source_type=DOC_TYPE, entry_date=RUN["entry_date"], source_no=RUN["doc_no"], lines=lines),
               dict(source_type=REV_TYPE, entry_date=RUN["reverse_date"], source_no=RUN["doc_no"],
                    lines=[dict(x, debit=x["credit"], credit=x["debit"]) for x in lines])]
    return dict(RUN, **totals), rows, list(rates.values()), entries


def verify(doc, result):
    rows = sorted(result["rows"], key=lambda x: x["currency"])
    checked = 0
    for page in doc:
        assert page.get_images() and 841 < page.rect.width < 843
        spans = ["".join(chr(c[0]) for c in s["chars"]).strip() for s in page.get_texttrace()]
        for i, span in enumerate(spans):
            if span.startswith("FX"):
                row = rows[checked]
                assert span.split()[0] == row["ref_code"]
                rate = row["rate"]
                assert spans[i+3:i+9] == [
                    row["currency"], f"{row['balance_fc']:,.2f}", f"{row['book_amount']:,.2f}",
                    f"{rate:.4f}" if rate == round(rate, 4) else f"{rate:.6f}",
                    f"{row['new_amount']:,.2f}", f"{row['diff']:,.2f}"]
                checked += 1
    assert checked == result["count"]
    assert f"{result['value']:,.2f}" in doc[-1].get_text()


def measure(screen):
    times = {}
    accept = StatementPreview.accept_pdf
    load = FxRevaluationReportService.print_report

    def fetch(*args, **kwargs):
        start = clock()
        result = load(*args, **kwargs)
        times["fetch"] = clock()-start
        return result

    def display(dlg, data, complete):
        accept(dlg, data, complete)
        if "first" not in times:
            assert not dlg.document.render(0, QSize(1122, 794)).isNull()
            times["first"] = clock()-start
        if complete:
            QTimer.singleShot(0, dlg.accept)
            times.update(complete=clock()-start, pages=dlg.pages, batches=len(dlg.parts))
            assert dlg.output_allowed() and dlg.done_rows == dlg.total_rows == screen.result["count"]
            t = clock()
            path = Path("tmp/fx-perf.pdf")
            dlg.store.combine(str(path))
            times["merge"] = clock()-t
            with pymupdf.open(path) as doc, pymupdf.open(dlg.store.parts[0][0]) as first:
                assert doc[0].get_pixmap().samples == first[0].get_pixmap().samples
                verify(doc, screen.result)
                times["verified"] = True

    with patch.object(StatementPreview, "accept_pdf", display), patch.object(FxRevaluationReportService, "print_report", fetch):
        start = clock()
        screen.print_button.click()
    assert times.pop("verified")
    print({k: round(v, 3) for k,v in times.items()}, flush=True)


def main():
    Path("tmp").mkdir(exist_ok=True)
    Path("output/pdf").mkdir(exist_ok=True, parents=True)
    app = QApplication([])
    db = common.open_db()
    SESSION.start({"id": 1}, {"rep.fx_revaluation_report.view", "rep.fx_revaluation_report.export"})
    with (patch.object(FxRevaluationReportRepository, "snapshot", snapshot),
          patch.object(FxRevaluationReportRepository, "posted_runs", lambda repo: [RUN]),
          patch.object(FxRevaluationReportRepository, "size", 9, create=True)):
        s = FxRevaluationReportScreen(FxRevaluationReportService(db))
        assert s.result["matched"] and s.result["value"] == Decimal("11786.86")
        path = Path("output/pdf/fx-revaluation-report.pdf")
        path.write_bytes(fx_revaluation_pdf(s.result, CompanyService(db), s.COLUMNS, scope="كل العملات  •  كل الأنواع", demo=True))
        FxRevaluationReportRepository.size = 9000
        s.visible_keys = list(s.DEFAULT_COLUMNS)
        s.run()
        s.show()
        app.processEvents()
        assert s.result["matched"] and s.result["count"] == 9000
        for _ in range(2):
            measure(s)
        s.close()
    db.close()


if __name__ == "__main__":
    main()
