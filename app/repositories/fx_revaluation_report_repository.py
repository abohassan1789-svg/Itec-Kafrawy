"""مستند إعادة التقييم المحفوظ وقيداه من نفس لقطة القراءة."""
from app.repositories.fx_revaluation_repository import FxRevaluationRepository
from app.repositories.journal_repository import JournalRepository


class FxRevaluationReportRepository:
    def __init__(self, db):
        self.db = db
        self.fx = FxRevaluationRepository(db)
        self.journal = JournalRepository(db)

    def posted_runs(self):
        return self.db.fetch_all("""
            SELECT id, period, doc_no FROM acc.fx_revaluations
            WHERE status = 'posted' ORDER BY period DESC
        """)

    def current(self, run_id):
        return self.fx.get_run(run_id)

    def snapshot(self, run_id):
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            run = self.fx.get_run(run_id, ex=tx)
            if not run or run["status"] != "posted":
                return None
            rows = self.fx.run_lines(run_id, ex=tx)
            rates = self.fx.run_rates(run_id, ex=tx)
            entries = tx.fetch_all("""
                SELECT id, source_type, source_no, entry_date
                FROM acc.journal_entries
                WHERE source_type IN ('fx_revaluation', 'fx_revaluation_rev')
                  AND source_id = %s AND status = 'posted'
                ORDER BY entry_date, id
            """, [run_id])
            for entry in entries:
                entry["lines"] = self.journal.entry_lines(entry["id"], ex=tx)
            # الحساب التاريخي موجود على القيد، وممكن إعداد الحساب الافتراضي يتغيّر بعد الترحيل.
            accounts = {l["account_id"] for e in entries for l in e["lines"]}
            if accounts:
                types = {a["id"]: a["account_type"] for a in tx.fetch_all(
                    "SELECT id, account_type FROM acc.accounts WHERE id = ANY(%s)", [list(accounts)])}
                for entry in entries:
                    for line in entry["lines"]:
                        line["account_type"] = types[line["account_id"]]
            return run, rows, rates, entries
