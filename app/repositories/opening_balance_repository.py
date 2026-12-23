"""SQL الأرصدة الافتتاحية (``acc.opening_balances`` + ``acc.opening_balance_lines`` — سكريبت 0033) — المرحلة 4.

* **القسم** بتاع كل سطر بيتحسب هنا (الخزائن · البنوك · العملاء · الموردين · عهد الموظفين · الشركاء · حسابات تانية):
  - الخزنة / الحساب البنكي ← سطر من غير طرف على حسابه.
  - العميل / المورد ← سطر بالطرف على حساب بدور عملاء / موردين، حتى بعد تغيير حساب المجموعة.
  - الموظف ← سطر بالطرف على حساب «عهد الموظفين» الافتراضي · الشريك ← على «رأس المال» الافتراضي.
  - غير كده ← «حسابات تانية».
* قوائم الأقسام = **كل** الخزائن / البنوك / العملاء … ومع كل واحد سطره (لو ليه رصيد).
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from typing import Any

from app.database.db import Database, Executor, get_db

PARTY_COLUMNS = {"customer": "customer_id", "supplier": "supplier_id", "employee": "employee_id",
                 "partner": "partner_id"}

# A group's current account is a default for new lines, never the identity of a historical balance.
_CONTROL_ROLES = {"customer": "customers", "supplier": "suppliers"}
_CONTROL_ACCOUNTS = {
    kind: f"SELECT id FROM acc.accounts WHERE role_code = '{role}'"
    for kind, role in _CONTROL_ROLES.items()
}

# القسم بتاع السطر (l = السطر)
_SECTION = f"""
    CASE
      WHEN num_nonnulls(l.customer_id, l.supplier_id, l.employee_id, l.partner_id) = 0
           AND l.account_id IN (SELECT account_id FROM cash.treasuries) THEN 'trs'
      WHEN num_nonnulls(l.customer_id, l.supplier_id, l.employee_id, l.partner_id) = 0
           AND l.account_id IN (SELECT account_id FROM cash.bank_accounts) THEN 'bnk'
      WHEN l.customer_id IS NOT NULL
           AND l.account_id IN ({_CONTROL_ACCOUNTS['customer']}) THEN 'cus'
      WHEN l.supplier_id IS NOT NULL
           AND l.account_id IN ({_CONTROL_ACCOUNTS['supplier']}) THEN 'sup'
      WHEN l.employee_id IS NOT NULL
           AND l.account_id = (SELECT account_id FROM acc.default_accounts WHERE key = 'custody') THEN 'emp'
      WHEN l.partner_id IS NOT NULL
           AND l.account_id = (SELECT account_id FROM acc.default_accounts WHERE key = 'capital') THEN 'prt'
      ELSE 'oth'
    END"""

_LINES = f"""
    SELECT l.id, l.xmin::text AS line_version, l.account_id, l.customer_id, l.supplier_id, l.employee_id, l.partner_id, l.debit, l.credit,
           l.cost_center_id, l.description, {_SECTION} AS section,
           a.code AS account_code, a.name_ar AS account_name, a.account_type, a.party_kind,
           a.requires_cost_center, a.is_active AS account_active,
           cc.code AS cost_center_code, cc.name_ar AS cost_center_name,
           coalesce(c.code, s.code, em.code, pr.code) AS party_code,
           coalesce(c.name_ar, s.name_ar, em.name_ar, pr.name_ar) AS party_name,
           coalesce(c.is_active, s.is_active, em.is_active, pr.is_active) AS party_active
    FROM acc.opening_balance_lines l
    JOIN acc.accounts a ON a.id = l.account_id
    LEFT JOIN acc.cost_centers cc ON cc.id = l.cost_center_id
    LEFT JOIN party.customers c ON c.id = l.customer_id
    LEFT JOIN party.suppliers s ON s.id = l.supplier_id
    LEFT JOIN party.employees em ON em.id = l.employee_id
    LEFT JOIN party.partners pr ON pr.id = l.partner_id
"""

_CUSTOMER_ORDER = "CASE WHEN p.code ~ '^[0-9]+$' THEN lpad(p.code, 10, '0') ELSE p.code END"

# صفوف الأقسام: كل طرف / خزنة / بنك + سطره (لو موجود)
_SECTION_ROWS = {
    "trs": f"""
        SELECT t.id AS ref_id, t.code, t.name_ar AS name, t.is_active, t.account_id,
               a.code AS account_code, a.name_ar AS account_name, NULL::text AS party_kind, NULL::integer AS party_id,
               l.id AS line_id, l.xmin::text AS line_version, coalesce(l.debit, 0) AS debit, coalesce(l.credit, 0) AS credit
        FROM cash.treasuries t JOIN acc.accounts a ON a.id = t.account_id
        LEFT JOIN acc.opening_balance_lines l ON l.account_id = t.account_id
             AND num_nonnulls(l.customer_id, l.supplier_id, l.employee_id, l.partner_id) = 0
        ORDER BY t.seq""",
    "bnk": f"""
        SELECT b.id AS ref_id, b.code, a.name_ar AS name, b.is_active, b.account_id,
               a.code AS account_code, a.name_ar AS account_name, NULL::text AS party_kind, NULL::integer AS party_id,
               l.id AS line_id, l.xmin::text AS line_version, coalesce(l.debit, 0) AS debit, coalesce(l.credit, 0) AS credit
        FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id
        LEFT JOIN acc.opening_balance_lines l ON l.account_id = b.account_id
             AND num_nonnulls(l.customer_id, l.supplier_id, l.employee_id, l.partner_id) = 0
        ORDER BY b.code""",
    "cus": f"""
        SELECT p.id AS ref_id, p.code, p.name_ar AS name, p.is_active, a.id AS account_id,
               a.code AS account_code, a.name_ar AS account_name, 'customer' AS party_kind, p.id AS party_id,
               l.id AS line_id, l.xmin::text AS line_version, coalesce(l.debit, 0) AS debit, coalesce(l.credit, 0) AS credit
        FROM party.customers p JOIN party.customer_groups g ON g.id = p.group_id
        LEFT JOIN acc.opening_balance_lines l ON l.customer_id = p.id
             AND l.account_id IN ({_CONTROL_ACCOUNTS['customer']})
        JOIN acc.accounts a ON a.id = coalesce(l.account_id, g.control_account_id)
        ORDER BY {_CUSTOMER_ORDER}""",
    "sup": f"""
        SELECT p.id AS ref_id, p.code, p.name_ar AS name, p.is_active, a.id AS account_id,
               a.code AS account_code, a.name_ar AS account_name, 'supplier' AS party_kind, p.id AS party_id,
               l.id AS line_id, l.xmin::text AS line_version, coalesce(l.debit, 0) AS debit, coalesce(l.credit, 0) AS credit
        FROM party.suppliers p JOIN party.supplier_groups g ON g.id = p.group_id
        LEFT JOIN acc.opening_balance_lines l ON l.supplier_id = p.id
             AND l.account_id IN ({_CONTROL_ACCOUNTS['supplier']})
        JOIN acc.accounts a ON a.id = coalesce(l.account_id, g.control_account_id)
        ORDER BY p.seq""",
    "emp": """
        SELECT p.id AS ref_id, p.code, p.name_ar AS name, p.is_active, d.account_id,
               a.code AS account_code, a.name_ar AS account_name, 'employee' AS party_kind, p.id AS party_id,
               l.id AS line_id, l.xmin::text AS line_version, coalesce(l.debit, 0) AS debit, coalesce(l.credit, 0) AS credit
        FROM party.employees p
        CROSS JOIN (SELECT account_id FROM acc.default_accounts WHERE key = 'custody') d
        LEFT JOIN acc.accounts a ON a.id = d.account_id
        LEFT JOIN acc.opening_balance_lines l ON l.employee_id = p.id AND l.account_id = d.account_id
        ORDER BY p.seq""",
    "prt": """
        SELECT p.id AS ref_id, p.code, p.name_ar AS name, p.is_active, d.account_id,
               a.code AS account_code, a.name_ar AS account_name, 'partner' AS party_kind, p.id AS party_id,
               l.id AS line_id, l.xmin::text AS line_version, coalesce(l.debit, 0) AS debit, coalesce(l.credit, 0) AS credit
        FROM party.partners p
        CROSS JOIN (SELECT account_id FROM acc.default_accounts WHERE key = 'capital') d
        LEFT JOIN acc.accounts a ON a.id = d.account_id
        LEFT JOIN acc.opening_balance_lines l ON l.partner_id = p.id AND l.account_id = d.account_id
        ORDER BY p.seq""",
}

_HEADER = """
    SELECT h.id, h.balance_date, h.status, h.notes, h.updated_at, h.posted_at, h.posted_by, h.row_version,
           uu.username AS updated_by_name, pu.username AS posted_by_name,
           y.year_code, y.status AS year_status
    FROM acc.opening_balances h
    LEFT JOIN sec.app_users uu ON uu.id = h.updated_by
    LEFT JOIN sec.app_users pu ON pu.id = h.posted_by
    LEFT JOIN core.fiscal_years y ON h.balance_date BETWEEN y.start_date AND y.end_date
    WHERE h.id = 1
"""


# The original singleton is identified by its source key even when imported with
# a different label. Later screen operations carry official journal numbers.
_SCREEN_ENTRY = """
    e.source_type='opening_balance' AND e.status='posted'
    AND (e.source_id=1 OR (e.source_id>1 AND e.entry_no IS NOT NULL))
"""

# Keep dates and analytical dimensions separate. Two equal totals on different
# parties, accounts or dates must never cancel out during reconciliation.
_SCREEN_NET = f"""
    SELECT e.entry_date, l.account_id, l.cost_center_id, l.customer_id, l.supplier_id,
           l.employee_id, l.partner_id, l.project_id, l.currency_code, sum(l.debit-l.credit) AS net
      FROM acc.journal_entries e JOIN acc.journal_lines l ON l.entry_id=e.id
     WHERE {_SCREEN_ENTRY}
     GROUP BY e.entry_date, l.account_id, l.cost_center_id, l.customer_id, l.supplier_id,
              l.employee_id, l.partner_id, l.project_id, l.currency_code
    HAVING sum(l.debit-l.credit) <> 0
"""


class OpeningBalanceRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الرأس ------------------------------------------------------------------
    def header(self, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_HEADER + (" FOR UPDATE OF h" if for_update else ""))

    def lock_header(self, ex: Executor, *, shared: bool = False) -> None:
        # Take the lock before reading joined year data or locking a party/center.
        ex.fetch_one("SELECT id FROM acc.opening_balances WHERE id=1 " +
                     ("FOR SHARE" if shared else "FOR UPDATE"))

    def center_lines(self, center_id: int, ex: Executor) -> list[dict]:
        return ex.fetch_all("SELECT * FROM acc.opening_balance_lines WHERE cost_center_id=%s ORDER BY id FOR UPDATE",
                            [center_id])

    def move_center(self, old_id: int, new_id: int, user_id: int | None, ex: Executor) -> None:
        ex.execute("UPDATE acc.opening_balance_lines SET cost_center_id=%s, updated_by=%s WHERE cost_center_id=%s",
                   [new_id, user_id, old_id])

    def seed_missing_draft(self, ex: Executor) -> bool:
        """Only recreate the initial singleton when no opening data could be orphaned."""
        return ex.execute("""
            INSERT INTO acc.opening_balances (id)
            SELECT 1
             WHERE NOT EXISTS (SELECT 1 FROM acc.opening_balance_lines)
               AND NOT EXISTS (SELECT 1 FROM inv.opening_stock_lines)
               AND NOT EXISTS (SELECT 1 FROM acc.journal_entries
                                WHERE source_type = 'opening_balance')
               AND NOT EXISTS (SELECT 1 FROM inv.stock_movements
                                WHERE source_type = 'opening_stock' AND source_id = 1)
            ON CONFLICT (id) DO NOTHING
        """) == 1

    def direct_sources(self, ex: Executor | None = None) -> list[int]:
        # Source 1 belongs to the consolidated document. Each direct entry uses line id + 1.
        return [row["source_id"] for row in self._x(ex).fetch_all(
            "SELECT source_id FROM acc.journal_entries WHERE source_type = 'opening_balance' "
            "AND source_id > 1 AND entry_no IS NULL ORDER BY source_id")]

    def operation_source(self, ex: Executor) -> int:
        # Caller holds the OB lock. Reserve from the same sequence as direct line keys
        # so a future opening line can never take a historical journal's source key.
        return int(ex.fetch_value("""
            SELECT CASE WHEN EXISTS (SELECT 1 FROM acc.journal_entries
                                     WHERE source_type='opening_balance' AND source_id=1)
                   THEN nextval(pg_get_serial_sequence('acc.opening_balance_lines','id')) + 1
                   ELSE 1 END"""))

    def latest_operation(self, date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(f"""
            SELECT e.id, e.entry_no FROM acc.journal_entries e
             WHERE {_SCREEN_ENTRY} AND e.entry_date=%s
             ORDER BY e.id DESC LIMIT 1""", [date])

    def screen_matches(self, date, ex: Executor) -> bool:
        """Compare the posted net to the complete document, including stock and the balancing account."""
        return bool(ex.fetch_value(f"""
            WITH actual AS ({_SCREEN_NET}),
            stock AS (
                SELECT i.category_id, sum(round(s.qty*s.unit_cost, 2)) AS amount
                  FROM inv.opening_stock_lines s
                  JOIN inv.items i ON i.id=s.item_id
                  JOIN inv.warehouses w ON w.id=s.warehouse_id
                 WHERE NOT w.is_virtual GROUP BY i.category_id
            ), balances AS (
                SELECT account_id, cost_center_id, customer_id, supplier_id, employee_id, partner_id,
                       debit-credit AS amount FROM acc.opening_balance_lines
                UNION ALL
                SELECT inv.item_category_account(category_id, 'inventory'), NULL,NULL,NULL,NULL,NULL,amount
                  FROM stock WHERE amount <> 0
            ), differences AS (
                SELECT entry_date,account_id,cost_center_id,customer_id,supplier_id,employee_id,partner_id,
                       project_id,currency_code,net FROM actual
                UNION ALL
                SELECT %s::date,account_id,cost_center_id,customer_id,supplier_id,employee_id,partner_id,
                       NULL,NULL,-amount FROM balances
                UNION ALL
                SELECT %s::date,(SELECT account_id FROM acc.default_accounts WHERE key='opening'),
                       NULL,NULL,NULL,NULL,NULL,NULL,NULL,sum(amount) FROM balances
            )
            SELECT NOT EXISTS (
                SELECT 1 FROM differences
                GROUP BY entry_date,account_id,cost_center_id,customer_id,supplier_id,employee_id,partner_id,
                         project_id,currency_code HAVING sum(net) <> 0
            )""", [date, date]))

    def reversal_lines(self, date, ex: Executor) -> list[dict]:
        return ex.fetch_all(f"""
            SELECT n.*, -n.net AS amount FROM ({_SCREEN_NET}) n
             WHERE n.entry_date=%s ORDER BY n.account_id""", [date])

    def screen_is_clear(self, ex: Executor) -> bool:
        return bool(ex.fetch_value(f"SELECT NOT EXISTS ({_SCREEN_NET})"))

    def supplement_sources(self, ex: Executor) -> set[int]:
        return {row["source_id"] for row in ex.fetch_all(
            "SELECT source_id FROM acc.journal_entries WHERE source_type='opening_balance' AND source_id < 0")}

    def update_header(self, data: dict[str, Any], user_id: int | None, ex: Executor) -> int:
        return ex.execute("UPDATE acc.opening_balances SET balance_date = %s, notes = %s, updated_by = %s WHERE id = 1",
                          [data["balance_date"], data["notes"], user_id])

    def touch(self, user_id: int | None, ex: Executor) -> None:
        """أي تغيير في السطور بيزوّد إصدار الرأس (عشان الشاشات التانية تعرف)."""
        ex.execute("UPDATE acc.opening_balances SET updated_by = %s, row_version = row_version + 1 WHERE id = 1",
                   [user_id])

    def finish_adjustment(self, head: dict, user_id: int | None, ex: Executor) -> None:
        """Preserve original posting metadata while recording the adjustment author."""
        ex.execute("UPDATE acc.opening_balances SET status='posted', posted_at=%s, posted_by=%s, "
                   "updated_by=%s WHERE id=1", [head["posted_at"], head["posted_by"], user_id])

    def set_status(self, status: str, user_id: int | None, ex: Executor) -> int:
        return ex.execute(
            "UPDATE acc.opening_balances SET status = %s, posted_at = CASE WHEN %s = 'posted' THEN now() END, "
            "posted_by = %s, updated_by = %s WHERE id = 1", [status, status, user_id if status == "posted" else None,
                                                              user_id])

    def year_for(self, d, ex: Executor | None = None) -> dict | None:  # noqa: ANN001 - date
        return self._x(ex).fetch_one(
            "SELECT id, year_code, status FROM core.fiscal_years WHERE %s BETWEEN start_date AND end_date FOR SHARE", [d])

    # ---- السطور -----------------------------------------------------------------
    def lines(self, ex: Executor | None = None, section: str | None = None) -> list[dict]:
        sql = f"SELECT * FROM ({_LINES}) x"
        params: list[Any] = []
        if section:
            sql += " WHERE x.section = %s"
            params.append(section)
        return self._x(ex).fetch_all(sql + " ORDER BY x.account_code, x.party_code NULLS FIRST, x.id", params)

    def line(self, line_id: int, ex: Executor, for_update: bool = False) -> dict | None:
        return ex.fetch_one(
            "SELECT *, xmin::text AS line_version FROM acc.opening_balance_lines WHERE id = %s"
            + (" FOR UPDATE" if for_update else ""), [line_id])

    def find_line(self, account_id: int, party: tuple[str, int] | None, ex: Executor,
                  for_update: bool = False) -> dict | None:
        conds = ["account_id = %s"]
        params: list[Any] = [account_id]
        for kind, column in PARTY_COLUMNS.items():
            if party and party[0] == kind:
                conds.append(f"{column} = %s")
                params.append(party[1])
            else:
                conds.append(f"{column} IS NULL")
        return ex.fetch_one("SELECT * FROM acc.opening_balance_lines WHERE " + " AND ".join(conds)
                            + (" FOR UPDATE" if for_update else ""), params)

    def party_lines(self, kind: str, party_id: int, ex: Executor | None = None,
                    for_update: bool = False) -> list[dict]:
        """Read up to two rows so legacy duplicates cannot be mistaken for one balance."""
        column = PARTY_COLUMNS[kind]
        return self._x(ex).fetch_all(
            f"SELECT * FROM acc.opening_balance_lines WHERE {column} = %s "
            f"AND account_id IN ({_CONTROL_ACCOUNTS[kind]}) ORDER BY id LIMIT 2"
            + (" FOR UPDATE" if for_update else ""), [party_id])

    def party_line(self, kind: str, party_id: int, ex: Executor | None = None,
                   for_update: bool = False) -> dict | None:
        rows = self.party_lines(kind, party_id, ex, for_update)
        return rows[0] if rows else None

    def is_control(self, kind: str, account_id: int, ex: Executor) -> bool:
        return bool(ex.fetch_value("SELECT role_code = %s FROM acc.accounts WHERE id = %s",
                                   [_CONTROL_ROLES[kind], account_id]))

    def supplement(self, kind: str, party_id: int, source: int, ex: Executor | None = None) -> dict | None:
        column = PARTY_COLUMNS[kind]
        return self._x(ex).fetch_one(
            f"SELECT e.entry_date, l.account_id, l.debit, l.credit FROM acc.journal_entries e "
            f"JOIN acc.journal_lines l ON l.entry_id=e.id AND l.{column}=%s "
            "WHERE e.source_type='opening_balance' AND e.source_id=%s AND e.status='posted'",
            [party_id, source])

    def today(self, ex: Executor):
        return ex.fetch_value("SELECT CURRENT_DATE")

    def party_control_account(self, kind: str, party_id: int, ex: Executor | None = None) -> int | None:
        table, groups = (("party.customers", "party.customer_groups") if kind == "customer"
                         else ("party.suppliers", "party.supplier_groups"))
        return self._x(ex).fetch_value(
            f"SELECT g.control_account_id FROM {table} p JOIN {groups} g ON g.id = p.group_id WHERE p.id = %s",
            [party_id])

    def insert_line(self, data: dict[str, Any], user_id: int | None, ex: Executor) -> int:
        return int(ex.fetch_value(
            "INSERT INTO acc.opening_balance_lines (account_id, customer_id, supplier_id, employee_id, partner_id, "
            "debit, credit, cost_center_id, description, updated_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "RETURNING id",
            [data["account_id"], *[data.get(c) for c in PARTY_COLUMNS.values()], data["debit"], data["credit"],
             data.get("cost_center_id"), data.get("description"), user_id]))

    def update_line(self, line_id: int, data: dict[str, Any], user_id: int | None, ex: Executor) -> int:
        return ex.execute(
            "UPDATE acc.opening_balance_lines SET account_id = %s, customer_id = %s, supplier_id = %s, "
            "employee_id = %s, partner_id = %s, debit = %s, credit = %s, cost_center_id = %s, description = %s, "
            "updated_by = %s WHERE id = %s",
            [data["account_id"], *[data.get(c) for c in PARTY_COLUMNS.values()], data["debit"], data["credit"],
             data.get("cost_center_id"), data.get("description"), user_id, line_id])

    def delete_line(self, line_id: int, ex: Executor) -> int:
        return ex.execute("DELETE FROM acc.opening_balance_lines WHERE id = %s", [line_id])

    # ---- الأقسام -----------------------------------------------------------------
    def section_rows(self, section: str, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(_SECTION_ROWS[section])

    def summary(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            f"SELECT x.section, count(*) AS lines, coalesce(sum(x.debit), 0) AS debit, "
            f"coalesce(sum(x.credit), 0) AS credit FROM ({_LINES}) x GROUP BY x.section")

    def account_choices(self, ex: Executor | None = None) -> list[dict]:
        """الحسابات الفرعية (والموقوفة عشان السطر القديم يتعرض) بنوعها — الشاشة بتفلتر الميزانية / الكل.
        ``owner_partner_*`` = حساب شريك تحت 32 (0042) ← الشريك بيتملى لوحده.
        من غير حساب مهندسين المبيعات: رصيدهم من شاشتهم (0075)."""
        return self._x(ex).fetch_all(
            "SELECT a.id, a.code, a.name_ar, a.account_type, a.party_kind, a.requires_cost_center, a.is_active, "
            "a.role_code, pr.id AS owner_partner_id, pr.code AS owner_partner_code, pr.name_ar AS owner_partner_name "
            "FROM acc.accounts a LEFT JOIN party.partners pr ON pr.account_id = a.id "
            "WHERE a.is_leaf AND a.party_kind IS DISTINCT FROM 'engineer' ORDER BY a.code")

    def opening_account(self, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT a.id, a.code, a.name_ar FROM acc.default_accounts d JOIN acc.accounts a ON a.id = d.account_id "
            "WHERE d.key = 'opening'")
