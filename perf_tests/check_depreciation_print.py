"""Exercise the real screen and renderer on erp_perf_test. Fixtures exist only on each test connection."""
import common

from datetime import date
from pathlib import Path
from time import perf_counter as clock
from unittest.mock import patch

import pymupdf
from PySide6.QtCore import QDate, QSize, QTimer
from PySide6.QtWidgets import QApplication

from app.database.db import Database
from app.printing import statement_job
from app.services.company_service import CompanyService
from app.services.depreciation_report_service import AMOUNTS, DepreciationReportService, disposal_summary
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens.depreciation_report_screen import DepreciationReportScreen

OUT = Path("tmp/depreciation-bench")
TABLES = ("fixed_assets", "asset_disposals", "asset_disposal_lines", "depreciation_runs", "depreciation_lines")


class FixtureDB(Database):
    """Only the five empty asset tables are replaced. No persistent schema or journal changes."""
    def fixture(self):
        assert self.fetch_value("select current_database()") == common.TEST_DB
        self.execute_script("""
        CREATE TEMP TABLE fixed_assets AS
        WITH cats AS (SELECT array_agg(id ORDER BY seq) AS ids FROM acc.asset_categories)
        SELECT i AS id, i AS seq, 'FA-' || lpad(i::text,5,'0') AS code,
          'أصل اختبار ' || i AS name_ar, ids[1+(i-1)%array_length(ids,1)] AS category_id,
          (120000+120*(i%20))::numeric AS cost, 0::numeric AS salvage_value,
          date '2025-01-01' AS entry_date, (12000+12*(i%20))::numeric AS opening_accum,
          'opening'::text AS acquisition_kind, 'straight'::text AS method,
          NULL::numeric AS declining_rate, 'posted'::text AS status
        FROM generate_series(1,10000) i CROSS JOIN cats;
        CREATE TEMP TABLE asset_disposals AS
        SELECT i AS id, date '2026-10-31' AS disposal_date, 'DSP-'||lpad(i::text,5,'0') AS doc_no,
               CASE WHEN i%2=0 THEN 'scrap' ELSE 'cash' END AS kind, 'posted'::text AS status
        FROM generate_series(1,1000) i;
        CREATE TEMP TABLE asset_disposal_lines AS
          SELECT id AS asset_id, id AS disposal_id FROM pg_temp.asset_disposals;
        CREATE TEMP TABLE depreciation_runs AS
          SELECT i AS id, make_date(2026,i,1) AS period, (make_date(2026,i,1)+interval '1 month - 1 day')::date AS entry_date,
                 'DEP-'||i AS doc_no, 'posted'::text AS status FROM generate_series(1,12) i;
        CREATE TEMP TABLE depreciation_lines AS
          SELECT f.id AS asset_id, r.period, 'monthly'::text AS kind, (1000+f.id%20)::numeric AS amount,
                 CASE WHEN f.id<=1000 AND r.id=10 THEN f.id END AS disposal_id,
                 CASE WHEN f.id>1000 OR r.id<10 THEN r.id END AS run_id
          FROM pg_temp.fixed_assets f CROSS JOIN pg_temp.depreciation_runs r WHERE f.id>1000 OR r.id<=10;
        ANALYZE pg_temp.fixed_assets;
        ANALYZE pg_temp.depreciation_lines;
        ANALYZE pg_temp.asset_disposal_lines;
        ANALYZE pg_temp.asset_disposals;
        ANALYZE pg_temp.depreciation_runs;
        """)
        assert self.fetch_value("SELECT count(*) FROM pg_temp.depreciation_lines") == 118000
        return self

    @staticmethod
    def redirect(sql):
        for name in TABLES:
            sql = sql.replace("acc." + name, "pg_temp." + name)
        return sql

    def fetch_all(self, query, params=None):
        return super().fetch_all(self.redirect(query), params)

    def fetch_one(self, query, params=None):
        return super().fetch_one(self.redirect(query), params)


def measure(screen, fixture, name, run):
    # The worker owns its connection. Prepare temporary data before starting the clock.
    db = FixtureDB(common.TEST_SETTINGS).fixture() if fixture else Database(common.TEST_SETTINGS)
    errors, parts, times = [], [], {}
    accept = StatementPreview.accept_pdf
    report = DepreciationReportService.report

    def load(service, **filters):
        t = clock()
        result = report(service, **filters)
        times["fetch"] = clock() - t
        return result

    def display(dlg, data, complete):
        accept(dlg, data, complete)
        if "first" not in times:
            assert not dlg.document.render(0, QSize(1122, 794)).isNull()
            times["first"] = clock() - start
        if complete:
            times["complete"] = clock() - start
            assert dlg.output_allowed() and dlg.done_rows == dlg.total_rows
            times.update(pages=dlg.pages, batches=len(dlg.parts))
            parts.extend(path.read_bytes() for path, _ in dlg.store.parts)
            if run == 1:
                t = clock()
                dlg.store.combine(str(OUT / (name+".pdf")))
                times["merge"] = clock() - t
            QTimer.singleShot(0, dlg.accept)

    with (patch.object(statement_job, "Database", lambda settings: db),
          patch.object(DepreciationReportService, "report", load),
          patch.object(StatementPreview, "accept_pdf", display),
          patch.object(messages, "show_error", lambda p, title, exc: errors.append(exc))):
        start = clock()
        screen.print_button.click()
    assert not errors and parts, errors
    print(name, run, {k: round(v,3) for k,v in times.items()}, flush=True)
    return parts


def verify(result):
    audit = disposal_summary(result)
    assert len(result["rows"]) == 10000 and len(audit["exits"]) == 1000 and audit["kept"]["count"] == 9000
    t = result["totals"]
    assert t["before"] + t["charge"] - t["removed"] == t["accum"]
    assert t["book"] == t["end_cost"] - t["accum"]
    assert t["charge"] == 118000*1009.5 and t["removed"] == 22000*1009.5
    assert t["book"] == 9000*96*1009.5
    ids, docs = [], []
    expected = result["rows"] + audit["exits"]
    with pymupdf.open(OUT / "year.pdf") as pdf:
        for page in pdf:
            assert page.get_images() and 841 < page.rect.width < 843
            strings = ["".join(chr(c[0]) for c in span["chars"]).strip() for span in page.get_texttrace()]
            for idx, label in enumerate(strings):
                if label.startswith("FA-"):
                    row = expected[len(ids)]
                    keys = AMOUNTS if len(ids) < 10000 else ("cost", "before", "charge", "removed")
                    start = idx + (3 if len(ids) < 10000 else 5)
                    assert strings[start:start+len(keys)] == [f"{row[k]:,.2f}" for k in keys], label
                    ids.append(label.split()[0])
                if label.startswith("DSP-"):
                    docs.append(label)
        codes = [x["description"].split()[0] for x in expected]
        assert ids == codes, (len(ids), len(codes), ids[:4], codes[:4])
        assert docs == [r["doc"] for r in audit["exits"]]
        assert f"{t['charge']:,.2f}" in pdf[-1].get_text()
    print("Verified",len(ids),"asset references and",len(docs),"exit documents",t,flush=True)


def main():
    app = QApplication([])
    OUT.mkdir(exist_ok=True, parents=True)
    real = common.open_db()
    common.login_admin(real)
    CompanyService(real).seed_logo()
    count = real.fetch_value("SELECT count(*) FROM acc.fixed_assets")
    print(common.TEST_DB,"persistent assets",count,flush=True)
    for fixture in (False, True):
        db = FixtureDB(common.TEST_SETTINGS).fixture() if fixture else real
        start = clock()
        s = DepreciationReportScreen(DepreciationReportService(db), today=date(2026,12,31))
        s.show()
        app.processEvents()
        print("open", round(clock()-start,3),flush=True)
        if fixture:
            s.from_edit.setDate(QDate(2026,1,1))
        name = "year" if fixture else "existing"
        print(name,s.result["first"],s.result["last"],len(s.result["rows"]),flush=True)
        first = measure(s, fixture, name, 1)
        second = measure(s, fixture, name, 2)
        assert first == second
        if fixture:
            verify(s.result)
            db.close()
        s.close()
        s.deleteLater()
        app.processEvents()
    assert real.fetch_value("SELECT count(*) FROM acc.fixed_assets") == count
    real.close()


if __name__ == "__main__":
    main()
