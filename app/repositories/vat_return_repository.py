"""إقرار الشهر من لقطة واحدة. نجمع سطور المستند والقيد كلٌّ على حدة قبل الربط."""

# أسماء الجداول ثابتة هنا. الفلاتر وحدها بتيجي من المستخدم كمعاملات للاستعلام.
_TRADE = (
    ("sales_invoice", "sales.sales_invoices", "sales.sales_invoice_lines", "invoice_id"),
    ("sales_return", "sales.sales_returns", "sales.sales_return_lines", "return_id"),
    ("purchase_invoice", "purch.purchase_invoices", "purch.purchase_invoice_lines", "invoice_id"),
    ("purchase_return", "purch.purchase_returns", "purch.purchase_return_lines", "return_id"),
    ("fake_dispatch", "sales.fake_dispatches", "sales.fake_dispatch_lines", "dispatch_id"),
)
_LINES = " UNION ALL ".join(f"""
    SELECT e.id, l.tax_code_id, l.tax_rate, l.net_base, l.vat_base
      FROM entries e JOIN {header} h ON h.id = e.source_id
      JOIN {lines} l ON l.{fk} = h.id
     WHERE e.source_type = '{kind}' AND h.status = 'posted' AND h.stock_kind = 'invoice'
           {"AND h.affects_accounts" if kind == "fake_dispatch" else ""}
""" for kind, header, lines, fk in _TRADE)

_SQL = f"""
WITH entries AS (
    SELECT id, entry_date, source_type, source_id, coalesce(source_no, entry_no) AS ref, description
      FROM acc.journal_entries
     WHERE status = 'posted' AND entry_date BETWEEN %s AND %s
), bases (id, tax_code_id, rate, base, vat) AS (
    {_LINES}
    UNION ALL
    SELECT e.id, h.tax_code_id, h.vat_rate, h.total_base - round(h.vat_amount*h.fx_rate, 2),
           round(h.vat_amount*h.fx_rate, 2)
      FROM entries e JOIN exp.expenses h ON h.id = e.source_id
     WHERE e.source_type = 'expense' AND h.status = 'posted' AND h.tax_code_id IS NOT NULL
    UNION ALL
    SELECT e.id, h.tax_code_id, h.vat_rate, h.cost, h.vat_amount
      FROM entries e JOIN acc.fixed_assets h ON h.id = e.source_id
     WHERE e.source_type = 'fixed_asset' AND h.status = 'posted' AND h.acquisition_kind <> 'opening'
       AND h.tax_code_id IS NOT NULL
    UNION ALL
    SELECT e.id, h.tax_code_id, h.vat_rate, h.total_price, h.vat_amount
      FROM entries e JOIN acc.asset_disposals h ON h.id = e.source_id
     WHERE e.source_type = 'asset_disposal' AND h.status = 'posted' AND h.tax_code_id IS NOT NULL
), docs AS (
    SELECT b.id, string_agg(DISTINCT t.code, ' · ' ORDER BY t.code) AS codes,
           sum(CASE WHEN t.id IS NOT NULL AND b.rate > 0 THEN b.base ELSE 0 END) AS taxable,
           sum(CASE WHEN b.rate = 0 AND NOT t.is_exempt THEN b.base ELSE 0 END) AS zero,
           sum(CASE WHEN b.rate = 0 AND t.is_exempt THEN b.base ELSE 0 END) AS exempt,
           sum(CASE WHEN t.id IS NULL THEN b.base ELSE 0 END) AS uncoded,
           sum(b.vat) AS expected, array_agg(DISTINCT b.rate) FILTER (WHERE b.rate > 0) AS rates
      FROM bases b LEFT JOIN acc.tax_codes t ON t.id = b.tax_code_id AND t.kind = 'add'
     GROUP BY b.id
), vat_accounts AS (
    SELECT id FROM acc.accounts WHERE role_code IN ('vat_out','vat_in') AND is_leaf
    UNION SELECT account_id FROM acc.default_accounts WHERE key IN ('vat_out','vat_in')
    UNION SELECT sales_account_id FROM acc.tax_codes WHERE kind = 'add' AND rate > 0
    UNION SELECT purchase_account_id FROM acc.tax_codes WHERE kind = 'add' AND rate > 0
), movements AS (
    SELECT l.entry_id AS id, sum(l.debit) AS debit, sum(l.credit) AS credit,
           string_agg(DISTINCT a.code, ' · ' ORDER BY a.code) AS accounts
      FROM entries e JOIN acc.journal_lines l ON l.entry_id = e.id
      JOIN vat_accounts v ON v.id = l.account_id
      JOIN acc.accounts a ON a.id = v.id
     GROUP BY l.entry_id
)
SELECT e.*, d.codes, d.taxable, d.zero, d.exempt, d.uncoded, d.expected, d.rates,
       m.accounts, coalesce(m.debit, 0) AS debit, coalesce(m.credit, 0) AS credit
  FROM entries e LEFT JOIN docs d USING (id) LEFT JOIN movements m USING (id)
 WHERE d.id IS NOT NULL OR m.id IS NOT NULL
 ORDER BY e.entry_date, e.id
"""


class VatReturnRepository:
    def __init__(self, db):
        self.db = db

    def month(self, first, last):
        return self.db.fetch_all(_SQL, [first, last])
