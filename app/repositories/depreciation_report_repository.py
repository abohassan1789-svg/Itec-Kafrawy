"""كشف الأصول من المستندات المرحلة بتاريخ القيد، بما فيها الإهلاك عند الاستبعاد."""
from app.database.db import Database


class DepreciationReportRepository:
    def __init__(self, db: Database):
        self.db = db

    def categories(self):
        return self.db.fetch_all("SELECT id, name_ar FROM acc.asset_categories ORDER BY seq")

    def latest_month(self):
        return self.db.fetch_value("""
            SELECT greatest((SELECT max(period) FROM acc.depreciation_runs WHERE status = 'posted'),
                            (SELECT max(disposal_date) FROM acc.asset_disposals WHERE status = 'posted'))
        """)

    def rows(self, first, last, category_id, keyword):
        # نفس اللقطة للأرصدة والتفاصيل. سطور الشهور السابقة تتجمع قبل ربط تفاصيل الفترة.
        conditions = ["f.status = 'posted'", "f.entry_date <= %(last)s",
                      "(x.disposal_date IS NULL OR x.disposal_date >= %(first)s)"]
        if category_id is not None:
            conditions.append("f.category_id = %(category)s")
        if keyword:
            conditions.append("strpos(lower(f.code || ' ' || f.name_ar), lower(%(keyword)s)) > 0")
        return self.db.fetch_all(f"""
            WITH exits AS (
                SELECT dl.asset_id, d.disposal_date, d.doc_no, d.kind
                FROM acc.asset_disposal_lines dl JOIN acc.asset_disposals d ON d.id = dl.disposal_id
                WHERE d.status = 'posted' AND d.disposal_date <= %(last)s
            ), assets AS (
                SELECT f.id, f.seq, f.code, f.name_ar, f.category_id, c.name_ar AS category, c.seq AS cat_seq,
                       f.cost, f.salvage_value, f.entry_date, f.opening_accum, f.acquisition_kind,
                       f.method, f.declining_rate, x.disposal_date, x.doc_no AS exit_doc, x.kind AS exit_kind
                FROM acc.fixed_assets f JOIN acc.asset_categories c ON c.id = f.category_id
                LEFT JOIN exits x ON x.asset_id = f.id
                WHERE {" AND ".join(conditions)}
            ), history AS (
                SELECT l.asset_id, l.period, l.kind, l.amount, l.disposal_id IS NOT NULL AS on_exit,
                       coalesce(r.entry_date, d.disposal_date) AS booked, coalesce(r.doc_no, d.doc_no) AS doc_no
                FROM acc.depreciation_lines l JOIN assets a ON a.id = l.asset_id
                LEFT JOIN acc.depreciation_runs r ON r.id = l.run_id AND r.status = 'posted'
                LEFT JOIN acc.asset_disposals d ON d.id = l.disposal_id AND d.status = 'posted'
                WHERE coalesce(r.entry_date, d.disposal_date) <= %(last)s
            ), prior AS (
                SELECT asset_id, sum(amount) AS amount FROM history
                WHERE booked < %(first)s GROUP BY asset_id
            )
            SELECT a.*, a.opening_accum + coalesce(p.amount, 0) AS before,
                   h.booked, h.doc_no, h.period, h.kind, h.amount, h.on_exit
            FROM assets a LEFT JOIN prior p ON p.asset_id = a.id
            LEFT JOIN history h ON h.asset_id = a.id AND h.booked >= %(first)s
            ORDER BY a.cat_seq, a.seq, h.booked, h.period
        """, dict(first=first, last=last, category=category_id, keyword=keyword))
