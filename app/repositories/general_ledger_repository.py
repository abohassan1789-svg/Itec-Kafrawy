"""SQL تقرير «📒 دفتر الأستاذ» (المرحلة 12 — النموذج 1 «حساب ورا حساب») — قراية بس من سطور القيود.

* مفيش جداول للتقرير: كله من ``acc.journal_lines`` + ``acc.journal_entries`` (``status = ANY(st)`` — المرحّل بس
  أو + المسودات).
* **النطاق** = حسابات فرعية (``acc``) وكل واحد معاه **المجموعة** بتاعته (``grp``) — الـ Service بيحسبهم من الدليل:
  المجموعة = الحساب نفسه («كل فرعي لوحده») أو أبوه في **مستوى التجميع** (1–4) ← كشف واحد بكل اللي تحته.
* **فلاتر السطور** (بتدخل في الرصيد السابق كمان): مراكز التكلفة (``cc`` — المركز وكل اللي تحته) · أمر التوريد
  (``prj``) · الطرف (عمود الطرف + الرقم).
* ``summary``: لكل مجموعة الرصيد السابق (قبل «من») + مدين ودائن وعدد سطور الفترة. **كل الدليل من غير فلاتر وفترة قريبة**
  (فتح الشاشة) = صافي كل السطور − سطور القيود اللي من «من» وطالع (والمسودات القديمة) ← من غير ربط كل سطر من أول المدة
  بقيده عشان تاريخه (كان 1.2 ثانية من 1.5 على 3.5 مليون سطر). غير كده: SUM واحد على السطور بقيودها.
* ``lines``: حركات الفترة **بصفحات**. الترتيب (المجموعة بكودها ← التاريخ ← القيد ← السطر) وعدد سطور كل مجموعة معروفين
  من ``summary``، فبنعرف الصفحة واقعة على أنهي مجموعات من غير ما نقرا الباقي: سطور الصفحة بس هي اللي بتتقري بالبيان
  والطرف، والرصيد الجاري = مجموع اللي قبلها في مجموعتها (جمع واحد) + المتراكم جوه الصفحة. (كان بيتحسب لكل حركات الفترة
  وبعدين يتعرض 1000 — على 3.5 مليون حركة كان بيعدّي مهلة الـ 30 ثانية.)
* «البحث» فلتر عرض بس: السطور المطابقة بترتيبها، والرصيد الجاري من كل حركات مجموعات الصفحة.
* كل سطر راجع بـ ``srn`` / ``cnt`` (ترتيبه في مجموعته وعددها) و``next_date`` (التاريخ اللي بعده في المجموعة — عشان سطر
  «إجمالي الشهر» يطلع بعد آخر سطر في الشهر) · ومع ``monthly`` إجمالي الشهر (``month_debit`` / ``month_credit``) ·
  المجموعة اللي من غير حركة في الفترة بتطلع سطر «مكان» (``placeholder``) من غير مبالغ.
* الطرف في السطر = طرف السطر نفسه، ولو مالوش ← أول طرف في نفس القيد (سطر الخزنة / البنك مالوش طرف).
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.database.db import Database, Executor, get_db

PARTY_COLUMNS = {"customer": "customer_id", "supplier": "supplier_id", "employee": "employee_id",
                 "partner": "partner_id"}
PARTY_TABLES = {"customer": "party.customers", "supplier": "party.suppliers", "employee": "party.employees",
                "partner": "party.partners"}

# «كل الدليل»: لحد كام قيد من «من» وطالع طرحهم من صافي كل السطور أسرع من قراية التاريخ لكل السطور (متقاس على
# مليون قيد: 98 ألف ← 0.6 ثانية بدل 0.8 · 157 ألف ← 1.1 بدل 0.8).
LATE_ENTRIES = 100_000
# القيود اللي مش داخلة في الرصيد السابق: من «من» وطالع (``shown`` = جوه الفترة وبالحالة المطلوبة) + المسودات القديمة.
_LATE = ("SELECT id, status = ANY(%(st)s) AND entry_date <= %(t)s AS shown FROM acc.journal_entries "
         "WHERE entry_date >= %(f)s UNION ALL SELECT id, false FROM acc.journal_entries "
         "WHERE entry_date < %(f)s AND status = 'draft' AND 'draft' <> ALL(%(st)s)")


def _where(party_kind: str | None) -> str:
    """شرط سطور النطاق والفلاتر (من غير التاريخ)."""
    party_col = PARTY_COLUMNS.get(party_kind or "", "customer_id")
    return ("e.status = ANY(%(st)s) "
            "AND (%(cc)s::int[] IS NULL OR l.cost_center_id = ANY(%(cc)s)) "
            "AND (%(prj)s::int IS NULL OR l.project_id = %(prj)s) "
            f"AND (%(pid)s::int IS NULL OR l.{party_col} = %(pid)s)")


def _party(entry: str, line: str) -> str:
    """طرف السطر: بتاعه هو، ولو مالوش ← أول طرف في نفس القيد (``p``) واسمه."""
    return ("(SELECT y.customer_id, y.supplier_id, y.employee_id, y.partner_id FROM acc.journal_lines y "
            f"WHERE y.entry_id = {entry} "
            "AND num_nonnulls(y.customer_id, y.supplier_id, y.employee_id, y.partner_id) > 0 "
            f"ORDER BY (y.id = {line}) DESC, y.line_no LIMIT 1) p "
            "LEFT JOIN party.customers cu ON cu.id = p.customer_id LEFT JOIN party.suppliers s ON s.id = p.supplier_id "
            "LEFT JOIN party.employees em ON em.id = p.employee_id LEFT JOIN party.partners pa ON pa.id = p.partner_id")


# تفاصيل سطور الصفحة (``k`` = السطور بعد التقطيع) — البيان والحساب والمركز والطرف ليها هي بس.
_DETAILS = (
    "SELECT k.*, l.account_id, l.debit, l.credit, coalesce(nullif(btrim(l.description), ''), e.description) "
    "       AS description, l.currency_code, l.fx_rate, l.amount_fc, e.entry_no, e.draft_no, e.source_type, "
    "       e.source_no, e.status, cc.code AS cost_center_code, cc.name_ar AS cost_center_name, "
    "       pj.code AS project_code, pj.name AS project_name, w.party_kind, w.party_name, "
    "       ga.code AS grp_code, ga.name_ar AS grp_name, ga.is_leaf AS grp_is_leaf, "
    "       a.code AS account_code, a.name_ar AS account_name, dt.name_ar AS doc_type_name "
    "FROM k JOIN acc.journal_lines l ON l.id = k.line_id JOIN acc.journal_entries e ON e.id = k.entry_id "
    "JOIN acc.accounts ga ON ga.id = k.grp JOIN acc.accounts a ON a.id = l.account_id "
    "LEFT JOIN acc.cost_centers cc ON cc.id = l.cost_center_id LEFT JOIN acc.projects pj ON pj.id = l.project_id "
    "LEFT JOIN acc.posting_doc_types dt ON dt.code = e.source_type "
    "LEFT JOIN LATERAL (SELECT CASE WHEN p.customer_id IS NOT NULL THEN 'customer' WHEN p.supplier_id IS NOT NULL "
    "       THEN 'supplier' WHEN p.employee_id IS NOT NULL THEN 'employee' "
    "       WHEN p.partner_id IS NOT NULL THEN 'partner' END AS party_kind, "
    f"       coalesce(cu.name_ar, s.name_ar, em.name_ar, pa.name_ar) AS party_name FROM {_party('k.entry_id', 'k.line_id')}"
    ") w ON true ORDER BY k.ord, k.entry_date, k.entry_id, k.line_id")


class GeneralLedgerRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- الاختيارات --------------------------------------------------------------
    def accounts(self, ex: Executor | None = None) -> list[dict]:
        """الدليل كله بالترتيب (للشجرة واختيار الحساب ومستوى التجميع)."""
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, parent_id, level, is_leaf, is_active FROM acc.accounts ORDER BY code")

    def cost_centers(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name_ar AS name, parent_id, is_leaf, is_active FROM acc.cost_centers ORDER BY code")

    def projects(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(
            "SELECT id, code, name, status FROM acc.projects ORDER BY code")

    def parties(self, kind: str, ex: Executor | None = None, party_id: int | None = None) -> list[dict]:
        table = PARTY_TABLES[kind]
        order = "CASE WHEN code ~ '^[0-9]+$' THEN lpad(code, 10, '0') ELSE code END" if kind == "customer" else "seq"
        return self._x(ex).fetch_all(
            f"SELECT id, code, name_ar AS name, is_active FROM {table} WHERE %(id)s::int IS NULL OR id = %(id)s "
            f"ORDER BY {order}", {"id": party_id})

    def year_for(self, d: date, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            "SELECT id, year_code, start_date, end_date FROM core.fiscal_years "
            "WHERE %s BETWEEN start_date AND end_date", [d])

    # ---- الدفتر ------------------------------------------------------------------
    @staticmethod
    def _params(scope: dict[str, Any], date_from: date, date_to: date) -> dict[str, Any]:
        return {"acc": list(scope["acc"]), "grp": list(scope["grp"]), "st": list(scope["statuses"]),
                "cc": list(scope["cc"]) if scope.get("cc") is not None else None, "prj": scope.get("prj"),
                "pid": scope.get("party_id"), "f": date_from, "t": date_to}

    def summary(self, scope: dict[str, Any], date_from: date, date_to: date, ex: Executor | None = None) -> list[dict]:
        """لكل مجموعة ليها سطور: الرصيد السابق + مدين ودائن وعدد سطور الفترة.

        ``scope["whole"]`` = كل الدليل (من غير اختيار حساب). مجموعة مالهاش سطور لحد «إلى» ممكن تطلع بأصفار.
        """
        params = self._params(scope, date_from, date_to)
        if (scope.get("whole") and params["cc"] is None and not params["prj"] and not params["pid"]
                and self._few_late(params, ex)):
            return self._summary_by_difference(params, ex)
        return self._x(ex).fetch_all(
            "SELECT m.grp, "
            "coalesce(sum(l.debit - l.credit) FILTER (WHERE e.entry_date < %(f)s), 0) AS prev, "
            "coalesce(sum(l.debit) FILTER (WHERE e.entry_date >= %(f)s), 0) AS debit, "
            "coalesce(sum(l.credit) FILTER (WHERE e.entry_date >= %(f)s), 0) AS credit, "
            "count(*) FILTER (WHERE e.entry_date >= %(f)s) AS lines "
            "FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
            "JOIN unnest(%(acc)s::int[], %(grp)s::int[]) AS m(account_id, grp) ON m.account_id = l.account_id "
            f"WHERE {_where(scope.get('party_kind'))} AND e.entry_date <= %(t)s GROUP BY m.grp", params)

    def _few_late(self, params: dict[str, Any], ex: Executor | None) -> bool:
        return self._x(ex).fetch_value(f"SELECT count(*) FROM ({_LATE} LIMIT %(cap)s) x",
                                       params | {"cap": LATE_ENTRIES + 1}) <= LATE_ENTRIES

    def _summary_by_difference(self, params: dict[str, Any], ex: Executor | None) -> list[dict]:
        """نفس أرقام ``summary``: الرصيد السابق = صافي كل سطور الحساب − صافي سطور ``_LATE``."""
        return self._x(ex).fetch_all(
            "WITH every AS (SELECT account_id, sum(debit) - sum(credit) AS net FROM acc.journal_lines "
            "               WHERE account_id = ANY(%(acc)s) GROUP BY account_id), "
            "late AS (SELECT l.account_id, sum(l.debit) - sum(l.credit) AS net, "
            "                sum(l.debit) FILTER (WHERE e.shown) AS debit, "
            "                sum(l.credit) FILTER (WHERE e.shown) AS credit, count(*) FILTER (WHERE e.shown) AS lines "
            f"        FROM ({_LATE}) e JOIN acc.journal_lines l ON l.entry_id = e.id "
            "         WHERE l.account_id = ANY(%(acc)s) GROUP BY l.account_id) "
            "SELECT m.grp, sum(every.net - coalesce(late.net, 0)) AS prev, coalesce(sum(late.debit), 0) AS debit, "
            "       coalesce(sum(late.credit), 0) AS credit, coalesce(sum(late.lines), 0)::bigint AS lines "
            "FROM every JOIN unnest(%(acc)s::int[], %(grp)s::int[]) AS m(account_id, grp) USING (account_id) "
            "LEFT JOIN late USING (account_id) GROUP BY m.grp", params)

    def lines(self, scope: dict[str, Any], date_from: date, date_to: date, groups: list[dict[str, Any]],
              search: str = "", monthly: bool = False, limit: int | None = None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """سطور الصفحة. ``groups`` = المجموعات المعروضة **بترتيب كودها** ومعاها عدد سطور الفترة (من ``summary``)."""
        params = self._params(scope, date_from, date_to)
        if search and search.strip():
            params["q"] = f"%{search.strip()}%"
            page = self._search_page(scope, params, groups, limit, offset, ex)
        else:
            page = self._page(scope, params, groups, limit, offset, ex)
        if monthly:
            self._add_months(scope, params, page, ex)
        return page

    @staticmethod
    def _only(params: dict[str, Any], groups: list[int]) -> dict[str, Any]:
        """النطاق على المجموعات دي بس، و``ord`` = ترتيبها."""
        order = {g: n for n, g in enumerate(groups)}
        pairs = [(a, g, order[g]) for a, g in zip(params["acc"], params["grp"]) if g in order]
        return params | {"acc": [p[0] for p in pairs], "grp": [p[1] for p in pairs], "ord": [p[2] for p in pairs]}

    @staticmethod
    def _period(scope: dict[str, Any]) -> str:
        """سطور النطاق في الفترة (بعد ``_only``)."""
        return ("FROM unnest(%(acc)s::int[], %(grp)s::int[], %(ord)s::int[]) AS m(account_id, grp, ord) "
                "JOIN acc.journal_lines l ON l.account_id = m.account_id "
                "JOIN acc.journal_entries e ON e.id = l.entry_id "
                f"WHERE {_where(scope.get('party_kind'))} AND e.entry_date BETWEEN %(f)s AND %(t)s ")

    def _page(self, scope: dict[str, Any], params: dict[str, Any], groups: list[dict[str, Any]], limit: int | None,
              offset: int, ex: Executor | None) -> list[dict]:
        total = sum(max(1, int(g["lines"])) for g in groups)
        offset = max(0, int(offset))
        stop = total if limit is None else min(total, offset + limit)
        parts = []                                               # (المجموعة، عدد سطورها، من، لحد) جوه الصفحة
        start = 0
        for g in groups:
            size = max(1, int(g["lines"]))
            first, last = max(offset - start, 0), min(stop - start, size)
            if first < last:
                parts.append((g, size, first, last))
            start += size
        real = [p for p in parts if int(p[0]["lines"])]
        rows: list[dict] = []
        if real:
            scoped = self._only(params, [int(p[0]["grp"]) for p in real])
            rows = self._x(ex).fetch_all(
                "WITH k AS (SELECT m.ord, m.grp, l.id AS line_id, l.entry_id, e.entry_date " + self._period(scope) +
                "ORDER BY m.ord, e.entry_date, l.entry_id, l.id LIMIT %(lim)s OFFSET %(off)s) " + _DETAILS,
                # سطر زيادة عشان «التاريخ اللي بعده» لآخر سطر في الصفحة
                scoped | {"lim": sum(p[3] - p[2] for p in real) + 1, "off": real[0][2]})
            carried = self._before(scope, scoped, rows[0], ex) if rows and real[0][2] else Decimal(0)
        names = {int(a["id"]): a for a in self._x(ex).fetch_all(
            "SELECT id, code, name_ar, is_leaf FROM acc.accounts WHERE id = ANY(%s)",
            [[int(p[0]["grp"]) for p in parts]])}
        page: list[dict] = []
        at = 0
        for g, size, first, last in parts:
            account = names[int(g["grp"])]
            head = {"grp": int(g["grp"]), "grp_code": account["code"], "grp_name": account["name_ar"],
                    "grp_is_leaf": account["is_leaf"], "cnt": size, "total_rows": total}
            if not int(g["lines"]):
                page.append({**head, "placeholder": True, "srn": 1})
                continue
            run = carried if first else Decimal(0)
            for srn in range(first + 1, last + 1):
                row = rows[at]
                at += 1
                run += row["debit"] - row["credit"]
                page.append({**row, **head, "placeholder": False, "srn": srn, "run": run,
                             "next_date": rows[at]["entry_date"] if srn < size else None})
        return page

    def _before(self, scope: dict[str, Any], params: dict[str, Any], first: dict[str, Any], ex: Executor | None) -> Decimal:
        """صافي حركات الفترة في نفس المجموعة قبل أول سطر في الصفحة."""
        return self._x(ex).fetch_value(
            "SELECT coalesce(sum(l.debit - l.credit), 0) " + self._period(scope) +
            "AND (e.entry_date, l.entry_id, l.id) < (%(t)s, %(entry)s, %(line)s)",
            self._only(params, [first["grp"]])
            | {"t": first["entry_date"], "entry": first["entry_id"], "line": first["line_id"]})

    def _search_page(self, scope: dict[str, Any], params: dict[str, Any], groups: list[dict[str, Any]],
                     limit: int | None, offset: int, ex: Executor | None) -> list[dict]:
        """السطور المطابقة للبحث (البيان · رقم القيد · رقم المستند · اسم الطرف)."""
        scoped = self._only(params, [int(g["grp"]) for g in groups])
        # القيود المرشّحة الأول (كل شرط لوحده من جدوله)، وبعدين الشرط بالظبط على سطورها هي بس — مش على كل حركات الفترة.
        found = ["SELECT id FROM acc.journal_entries WHERE status = ANY(%(st)s) AND entry_date BETWEEN %(f)s AND %(t)s "
                 "AND (description ILIKE %(q)s OR entry_no ILIKE %(q)s OR source_no ILIKE %(q)s)",
                 "SELECT entry_id FROM acc.journal_lines WHERE description ILIKE %(q)s"]
        for kind, column in PARTY_COLUMNS.items():
            ids = [r["id"] for r in self._x(ex).fetch_all(
                f"SELECT id FROM {PARTY_TABLES[kind]} WHERE name_ar ILIKE %(q)s", {"q": params["q"]})]
            if ids:
                found.append(f"SELECT entry_id FROM acc.journal_lines WHERE {column} = ANY(%({column})s::int[])")
                scoped[column] = ids
        rows = self._x(ex).fetch_all(
            f"WITH found (entry_id) AS ({' UNION '.join(found)}), c AS MATERIALIZED ("
            "  SELECT m.ord, m.grp, l.id AS line_id, l.entry_id, e.entry_date, "
            "         (coalesce(nullif(btrim(l.description), ''), e.description) ILIKE %(q)s OR e.entry_no ILIKE %(q)s "
            "          OR e.source_no ILIKE %(q)s) AS by_text " + self._period(scope) +
            "  AND l.entry_id IN (SELECT entry_id FROM found)"
            "), b AS ("                                          # اسم الطرف للمرشّح اللي مااتطابقش بالكلام بس
            "  SELECT ord, grp, line_id, entry_id, entry_date FROM c WHERE by_text OR (SELECT coalesce(cu.name_ar, "
            f"         s.name_ar, em.name_ar, pa.name_ar) FROM {_party('c.entry_id', 'c.line_id')}) ILIKE %(q)s"
            "), k AS ("
            "  SELECT b.*, row_number() OVER g AS srn, count(*) OVER (PARTITION BY b.ord) AS cnt, "
            "         lead(b.entry_date) OVER g AS next_date, count(*) OVER () AS total_rows "
            "  FROM b WINDOW g AS (PARTITION BY b.ord ORDER BY b.entry_date, b.entry_id, b.line_id) "
            "  ORDER BY b.ord, b.entry_date, b.entry_id, b.line_id LIMIT %(lim)s OFFSET %(off)s) " + _DETAILS,
            scoped | {"lim": limit, "off": max(0, int(offset))})
        if not rows:
            return []
        running = {r["line_id"]: r["run"] for r in self._x(ex).fetch_all(
            "SELECT z.line_id, z.run FROM (SELECT l.id AS line_id, sum(l.debit - l.credit) OVER (PARTITION BY m.grp "
            "ORDER BY e.entry_date, l.entry_id, l.id ROWS UNBOUNDED PRECEDING) AS run " + self._period(scope) +
            ") z WHERE z.line_id = ANY(%(ids)s)",
            self._only(params, list(dict.fromkeys(r["grp"] for r in rows)))
            | {"t": max(r["entry_date"] for r in rows), "ids": [r["line_id"] for r in rows]})}
        return [{**r, "placeholder": False, "run": running[r["line_id"]]} for r in rows]

    def _add_months(self, scope: dict[str, Any], params: dict[str, Any], page: list[dict], ex: Executor | None) -> None:
        """إجمالي كل شهر ظاهر في الصفحة (على كل حركات الشهر جوه الفترة، مش سطور الصفحة بس)."""
        dated = [r for r in page if not r["placeholder"]]
        if not dated:
            return
        last = max(r["entry_date"] for r in dated)
        month_end = (last.replace(day=1) + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        months = {(r["grp"], r["month"]): r for r in self._x(ex).fetch_all(
            "SELECT m.grp, date_trunc('month', e.entry_date)::date AS month, sum(l.debit) AS debit, "
            "sum(l.credit) AS credit " + self._period(scope) + "GROUP BY 1, 2",
            self._only(params, list(dict.fromkeys(r["grp"] for r in dated)))
            | {"f": max(params["f"], min(r["entry_date"] for r in dated).replace(day=1)),
               "t": min(params["t"], month_end)})}
        for row in dated:
            month = months[row["grp"], row["entry_date"].replace(day=1)]
            row["month_debit"], row["month_credit"] = month["debit"], month["credit"]

    def print_blocks(self, scope, date_from, date_to, groups, accounts, search, monthly, size, tx):
        """قراءة مرتبة من نفس اللقطة. المؤشر يحتفظ بالمفاتيح فقط والتفاصيل للدفعة الحالية."""
        if search:
            offset = 0
            while True:
                rows = self.lines(scope, date_from, date_to, groups, search, monthly, size, offset, tx)
                if not rows:
                    return
                yield rows
                offset += len(rows)
                if offset >= rows[0]["total_rows"]:
                    return

        params = self._params(scope, date_from, date_to)
        names = {a["id"]: a for a in accounts}
        total = sum(max(1, int(g["lines"])) for g in groups)
        sql = ("SELECT m.ord, m.grp, l.id AS line_id, l.entry_id, e.entry_date " + self._period(scope)
               + "ORDER BY m.ord, e.entry_date, l.entry_id, l.id")
        # Sort one account at a time. A short first fetch gets the first page out promptly.
        tx.execute("SET LOCAL cursor_tuple_fraction = 1")

        def details(group_id):
            with tx.cursor.connection.cursor(name="ledger_print") as cur:
                cur.execute(sql, self._only(params, [group_id]))
                while keys := cur.fetchmany(size):
                    data = {key: [row[key] for row in keys] for key in keys[0]}
                    block = tx.fetch_all(
                        "WITH k AS (SELECT * FROM unnest(%(ord)s::int[], %(grp)s::int[], %(line_id)s::bigint[], "
                        "%(entry_id)s::bigint[], %(entry_date)s::date[]) AS x(ord,grp,line_id,entry_id,entry_date)) "
                        + _DETAILS, data)
                    if len(block) != len(keys):
                        raise RuntimeError("عدد سطور الدفتر غير مطابق للمفاتيح")
                    yield from block

        block = []
        limit = min(64, size)
        for group in groups:
            g, count = group["grp"], int(group["lines"])
            if not count:
                a = names[g]
                block.append(dict(grp=g, grp_code=a["code"], grp_name=a["name"], grp_is_leaf=a["is_leaf"],
                                  cnt=1, srn=1, placeholder=True, total_rows=total))
                if len(block) >= limit:
                    yield block
                    block, limit = [], size
                continue
            source = details(g)
            row = next(source)
            run = md = mc = Decimal(0)
            for srn in range(1, count + 1):
                if row["grp"] != g:
                    raise RuntimeError("ترتيب حسابات الدفتر غير مطابق")
                following = next(source) if srn < count else None
                nxt = following["entry_date"] if following else None
                run += row["debit"] - row["credit"]
                row.update(srn=srn, cnt=count, placeholder=False, run=run, next_date=nxt, total_rows=total)
                if monthly:
                    md += row["debit"]
                    mc += row["credit"]
                    if not nxt or nxt.replace(day=1) != row["entry_date"].replace(day=1):
                        row.update(month_debit=md, month_credit=mc)
                        md = mc = Decimal(0)
                block.append(row)
                row = following
                if len(block) >= limit:
                    yield block
                    block, limit = [], size
            if next(source, None) is not None or run != group["debit"] - group["credit"]:
                raise RuntimeError("حركات حساب الدفتر غير مطابقة")
        if block:
            yield block
