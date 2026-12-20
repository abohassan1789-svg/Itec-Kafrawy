"""Read one version of a return and its optional source invoices in one snapshot."""


class ReturnPrintRepository:
    def __init__(self, db):
        self.db = db

    def print_data(self, return_id, version):
        # SQL identifiers are fixed by the two repository classes below.
        name, party = self.name, self.party
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            row = tx.fetch_one(f"""
                SELECT v.return_no, v.draft_no, v.return_date, v.status, v.stock_kind, v.pay_kind,
                       v.{self.reference}, v.currency_code, cur.name_ar AS currency_name, cur.is_base,
                       v.net_amount, v.vat_amount, v.total_amount, rr.name_ar AS reason_name,
                       c.code AS {party}_code, c.name_ar AS {party}_name, c.tax_reg_no AS {party}_tax_no,
                       p.code AS project_code, p.name AS project_name
                  FROM {name}_returns v
                  JOIN party.{party}s c ON c.id = v.{party}_id
                  JOIN core.currencies cur ON cur.code = v.currency_code
                  LEFT JOIN {self.schema}.return_reasons rr ON rr.id = v.reason_id
                  LEFT JOIN acc.projects p ON p.id = v.project_id
                 WHERE v.id = %s AND v.row_version = %s
            """, [return_id, version])
            if not row:
                return None
            row["lines"] = tx.fetch_all(f"""
                SELECT l.line_no, i.code AS item_code, i.name AS item_name, u.name_ar AS unit_name,
                       l.qty, l.unit_price, l.tax_rate, l.net_amount, l.vat_amount, l.total_amount,
                       l.currency_code, l.fx_rate, v.invoice_no AS source_invoice_no
                  FROM {name}_return_lines l
                  JOIN inv.items i ON i.id = l.item_id
                  JOIN inv.units u ON u.id = l.unit_id
                  LEFT JOIN {name}_invoice_lines src ON src.id = l.source_line_id
                  LEFT JOIN {name}_invoices v ON v.id = src.invoice_id
                 WHERE l.return_id = %s ORDER BY l.line_no
            """, [return_id])
            return row


class SalesReturnPrintRepository(ReturnPrintRepository):
    schema, name, party, reference = "sales", "sales.sales", "customer", "customer_ref"


class PurchaseReturnPrintRepository(ReturnPrintRepository):
    schema, name, party, reference = "purch", "purch.purchase", "supplier", "supplier_note_no"
