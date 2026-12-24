"""محرّك التقارير اللي «سطر لكل صنف في كل مستند» (تقرير المبيعات وتقرير المشتريات) — قراية بس.

* كل نوع مستند (فاتورة / مرتجع / صرف وهمي) بيوصف نفسه في ``DocumentKind``، والمحرّك بيبني منه الاستعلامين:
  - ``totals``: الإجماليات متجمّعة جوه كل نوع لوحده باليوم من غير الأسماء، وبترجع معاها **عدد سطور كل يوم**.
  - ``lines``: السطور بالأسماء. الترتيب بيبدأ بالتاريخ وعدد سطور كل يوم معروف، فبنعرف الصفحة واقعة في أنهي أيام ونقرا
    **الأيام دي بس** (كان بيجيب كل سطور الفترة بكل الأسماء مرتين عشان يعرض 1000 — على 5 سنين كان بيعدّي مهلة الـ 30 ثانية).
* **البحث**: الكلمة بتتدوّر في كل خانة لوحدها (رقم المستند · الطرف · الصنف · الفاتورة الأصلية …) والأطراف والأصناف
  المطابقة بتتجاب الأول من جداولها. لو البحث أكتر من كلمة بنرشّح بأندر كلمة فيهم، والنص كامل بيتطبّق على المرشّح بس.
كل دالة بتاخد ``ex`` اختياري (``Tx`` من ``db.atomic()``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.report_pages import page_days

AMOUNTS = ("discount", "net", "vat", "total", "cost", "costed_net")


@dataclass(frozen=True)
class DocumentKind:
    """نوع مستند في التقرير (``h`` = المستند · ``l`` = السطر · ``m`` = حركة المخزن · ``it`` = الصنف)."""

    kind: str
    header: str
    lines: str
    key: str                                   # عمود المستند في جدول السطور
    day: str
    number: str
    ref: str
    discount: str                              # بالجنيه
    where: str                                 # شروط النوع نفسه (النوع المختار · من غير رقم إلكتروني …)
    bucket: str = ""                           # SQL: بيتجمّع مع مين في الإجماليات (الافتراضي: نوعه)
    sign: str = ""                             # «-» للمرتجع
    e_invoice: str = "NULL::text"
    reason: str = "NULL::text"
    source: str = "NULL::text"                 # رقم المستند الأصلي / اللي اتحوّل له
    goods_kind: str = "h.stock_kind"           # رصيد «فاتورة» ولا «بيان» اللي بضاعة السطر منه
    movement: str = ""                         # نوع حركة المخزن اللي بتجيب التكلفة (فاضي = من غير تكلفة)

    @property
    def bucket_sql(self) -> str:
        return self.bucket or f"'{self.kind}'::text"

    @property
    def cost(self) -> str:
        return "CASE WHEN it.is_service THEN 0 ELSE -m.booked_value END" if self.movement else "NULL::numeric"


class DocumentLinesRepository:
    KINDS: tuple[DocumentKind, ...] = ()       # بترتيب العرض جوه اليوم الواحد
    PARTY = ""                                 # customer / supplier
    PARTY_TABLE = ""
    PARTY_SEARCH: tuple[str, ...] = ("name_ar",)

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    # ---- التقرير -----------------------------------------------------------------
    def with_search(self, params: dict[str, Any], ex: Executor | None = None) -> dict[str, Any]:
        """بيجهّز البحث (``q``) مرة واحدة للإجماليات والسطور: ``w`` = الكلمة اللي هنرشّح بيها ومعاها الأطراف والأصناف
        المطابقة ليها · ``whole`` = النص أكتر من كلمة فلازم يتأكد منه كامل كمان."""
        q = params["q"]
        # % و _ و \ ليهم معنى خاص في ILIKE، فالكلمات هي اللي بينهم. الأرقام والكلمات الطويلة غالباً أندر ← هي اللي بتتجرّب
        words = list(dict.fromkeys(w for w in re.split(r"[\s%_\\]+", q) if w))
        tries = sorted(words, key=lambda w: (not any(c.isdigit() for c in w), -len(w)))[:4]
        found = [{"w": f"%{w}%", "wp": self._ids(self.PARTY_TABLE, self.PARTY_SEARCH, f"%{w}%", ex),
                  "wi": self._ids("inv.items", ("name", "code"), f"%{w}%", ex)} for w in tries]
        rarest = min(found, key=lambda f: len(f["wp"]) + len(f["wi"]), default={"w": None})
        return params | rarest | {"whole": bool(q) and words != [q]}

    def _ids(self, table: str, columns: tuple[str, ...], like: str, ex: Executor | None) -> list[int]:
        where = " OR ".join(f"{c} ILIKE %(like)s" for c in columns)
        return [r["id"] for r in self._x(ex).fetch_all(f"SELECT id FROM {table} WHERE {where}", {"like": like})]

    def totals(self, params: dict[str, Any], ex: Executor | None = None,
               months: dict[tuple[str, date], Any] | None = None) -> tuple[dict[str, dict], dict[date, int]]:
        """(إجماليات كل ``bucket``: docs · lines · ``AMOUNTS``) و(عدد سطور كل يوم فيه سطور).

        ``params`` من ``with_search`` · ``months`` (اختياري) بيتملي إجمالي كل ``(bucket، أول الشهر)`` من نفس السطور."""
        buckets: dict[str, dict] = {}
        days: dict[date, int] = {}
        # استعلام لكل نوع، والمبالغ باليوم على طول، وعدد المستندات (اللي ليها سطر مطابق) لوحده — كده القاعدة بتوزّع
        # الشغل على كذا نواة (مع UNION ALL أو التجميع بالمستند الأول كانت بتشتغل على واحدة: 5 سنين 7 ثواني بدل 2).
        for k in self.KINDS:
            where = self._where(k, params)
            for row in self._x(ex).fetch_all(
                    f"SELECT {k.bucket_sql} AS bucket, h.{k.day} AS day, count(*) AS lines, "
                    f"       sum({k.discount}) AS discount, sum({k.sign}l.net_base) AS net, "
                    f"       sum({k.sign}l.vat_base) AS vat, sum({k.sign}l.total_base) AS total, "
                    f"       coalesce(sum({k.cost}), 0) AS cost, "
                    f"       coalesce(sum({k.sign}l.net_base) FILTER (WHERE ({k.cost}) IS NOT NULL), 0) AS costed_net "
                    f"  {self._from(k, party=params['whole'])} WHERE {where} GROUP BY 1, 2", params):
                total = buckets.setdefault(row["bucket"], dict.fromkeys(("docs", "lines", *AMOUNTS), 0))
                for name in ("lines", *AMOUNTS):
                    total[name] += row[name]
                days[row["day"]] = days.get(row["day"], 0) + row["lines"]
                if months is not None:
                    month = row["bucket"], row["day"].replace(day=1)
                    months[month] = months.get(month, 0) + row["total"]
            for row in self._x(ex).fetch_all(
                    f"SELECT {k.bucket_sql} AS bucket, count(*) AS docs FROM {k.header} h WHERE EXISTS ("
                    f"SELECT FROM {k.lines} l, inv.items it{f', {self.PARTY_TABLE} p' if params['whole'] else ''} "
                    f"WHERE l.{k.key} = h.id AND it.id = l.item_id "
                    f"{f'AND p.id = h.{self.PARTY}_id ' if params['whole'] else ''}AND {where}) GROUP BY 1", params):
                buckets[row["bucket"]]["docs"] += row["docs"]
        return buckets, days

    def lines(self, params: dict[str, Any], days: dict[date, int], limit: int | None = None, offset: int = 0,
              ex: Executor | None = None) -> list[dict]:
        """السطور بالترتيب (التاريخ ← النوع ← المستند ← السطر) — صفحة واحدة، أو كله من غير ``limit``.

        ``days`` = عدد سطور كل يوم من ``totals`` بنفس الفلاتر وفي نفس اللقطة.
        """
        page = ""
        if limit:
            wanted, offset = page_days(days, limit, offset)
            if not wanted:
                return []
            params = params | {"days": wanted, "lim": limit, "off": offset}
            page = " LIMIT %(lim)s OFFSET %(off)s"
        parts = [
            f"SELECT {n} AS kind_order, '{k.kind}'::text AS doc_kind, {k.bucket_sql} AS bucket, h.id AS doc_id, "
            f"       h.{k.number} AS doc_no, h.draft_no, h.status, h.{k.day} AS doc_date, "
            f"       h.{self.PARTY}_id, p.name_ar AS {self.PARTY}_name, h.{k.ref} AS ref_no, "
            f"       {k.e_invoice} AS e_invoice_no, h.stock_kind, {k.goods_kind} AS goods_kind, h.pay_kind, {k.reason} AS reason, "
            f"       {k.source} AS source_no, l.line_no, l.item_id, it.name AS item_name, it.code AS item_code, "
            f"       it.is_service, un.name_ar AS unit_name, w.name_ar AS warehouse_name, pj.code AS project_code, "
            f"       pj.name AS project_name, {k.sign}l.qty AS qty, round(l.unit_price * l.fx_rate, 6) AS price, "
            f"       {k.discount} AS discount, {k.sign}l.net_base AS net, {k.sign}l.vat_base AS vat, "
            f"       {k.sign}l.total_base AS total, {k.cost} AS line_cost, l.currency_code, l.fx_rate, "
            f"       {k.sign}l.total_amount AS total_fc "
            f"  {self._from(k, party=True)} JOIN inv.units un ON un.id = l.unit_id "
            f"  LEFT JOIN inv.warehouses w ON w.id = l.warehouse_id LEFT JOIN acc.projects pj ON pj.id = h.project_id "
            f" WHERE {self._where(k, params)}{f' AND h.{k.day} = ANY(%(days)s::date[])' if limit else ''}"
            for n, k in enumerate(self.KINDS)]
        return self._x(ex).fetch_all(
            f"SELECT * FROM ({' UNION ALL '.join(parts)}) x ORDER BY doc_date, kind_order, doc_id, line_no{page}", params)

    def monthly(self, params: dict[str, Any], bucket: str, ex: Executor | None = None) -> dict[date, Any]:
        """{أول الشهر: الإجمالي} لنوع واحد بشروط ``totals`` نفسها ومن غير باقي أرقامه (رسوم لوحة المؤشرات)."""
        months: dict[date, Any] = {}
        for k in self.KINDS:
            for row in self._x(ex).fetch_all(
                    f"SELECT date_trunc('month', h.{k.day})::date AS month, sum({k.sign}l.total_base) AS total "
                    f"  {self._from(k, party=params['whole'])} WHERE {self._where(k, params)} "
                    f"   AND {k.bucket_sql} = %(bucket)s GROUP BY 1", params | {"bucket": bucket}):
                months[row["month"]] = months.get(row["month"], 0) + row["total"]
        return months

    # ---- سطر لكل مستند (تفاصيل كارت لوحة المؤشرات) ------------------------------------
    def documents(self, params: dict[str, Any], ex: Executor | None = None) -> list[tuple[int, int]]:
        """كل المستندات اللي ليها سطر مطابق، الأحدث الأول: ``(رقم النوع في KINDS، رقم المستند)`` — نفس عدد ``totals``."""
        parts = [f"SELECT {n} AS kind, h.id, h.{k.day} AS day FROM {k.header} h WHERE EXISTS (SELECT FROM {k.lines} l, "
                 f"inv.items it WHERE l.{k.key} = h.id AND it.id = l.item_id AND {self._where(k, params)})"
                 for n, k in enumerate(self.KINDS)]
        order = "ORDER BY day DESC, kind DESC, id DESC"
        row = self._x(ex).fetch_one(f"SELECT array_agg(kind {order}) AS kinds, array_agg(id {order}) AS ids "
                                    f"FROM ({' UNION ALL '.join(parts)}) x", params)
        return list(zip(row["kinds"] or (), row["ids"] or ()))

    def document_rows(self, documents: list[tuple[int, int]], ex: Executor | None = None) -> list[dict]:
        """المستندات دي بنفس ترتيبها، ومبالغ كل واحد = مجموع سطوره بالجنيه (المرتجع بالسالب زي التقرير)."""
        found = {}
        for n, k in enumerate(self.KINDS):
            ids = [doc_id for kind, doc_id in documents if kind == n]
            if ids:
                for row in self._x(ex).fetch_all(
                        f"SELECT h.id, h.status, h.{k.day} AS doc_date, h.{k.number} AS doc_no, p.name_ar AS party, "
                        f"       pj.code AS project_code, pj.name AS project_name, sum({k.sign}l.net_base) AS net, "
                        f"       sum({k.sign}l.vat_base) AS vat, sum({k.sign}l.total_base) AS total "
                        f"  {self._from(k, party=True)} LEFT JOIN acc.projects pj ON pj.id = h.project_id "
                        f" WHERE h.id = ANY(%(ids)s::int[]) GROUP BY h.id, p.name_ar, pj.code, pj.name", {"ids": ids}):
                    found[n, row["id"]] = row
        return [found[key] for key in documents if key in found]

    # ---- بناء الاستعلام ------------------------------------------------------------
    def _from(self, k: DocumentKind, party: bool) -> str:
        sql = f"FROM {k.header} h JOIN {k.lines} l ON l.{k.key} = h.id JOIN inv.items it ON it.id = l.item_id"
        if k.movement:
            sql += (f" LEFT JOIN inv.stock_movements m ON m.source_type = '{k.movement}' AND m.source_id = h.id "
                    "AND m.line_no = l.line_no")
        if party:
            sql += f" JOIN {self.PARTY_TABLE} p ON p.id = h.{self.PARTY}_id"
        return sql

    def _where(self, k: DocumentKind, params: dict[str, Any]) -> str:
        return (f"h.{k.day} BETWEEN %(f)s AND %(t)s AND h.status = ANY(%(st)s) AND {k.where} "
                f"AND (%(party)s::int IS NULL OR h.{self.PARTY}_id = %(party)s) "
                "AND (%(item)s::int IS NULL OR l.item_id = %(item)s) "
                "AND (%(cats)s::int[] IS NULL OR it.category_id = ANY(%(cats)s)) "
                "AND (%(wh)s::int IS NULL OR l.warehouse_id = %(wh)s) "
                "AND (%(prj)s::int IS NULL OR h.project_id = %(prj)s) "
                "AND (%(sk)s::text IS NULL OR h.stock_kind = %(sk)s) "
                "AND (%(pk)s::text IS NULL OR h.pay_kind = %(pk)s)" + self._matches(k, params))

    def _matches(self, k: DocumentKind, params: dict[str, Any]) -> str:
        """شرط البحث: الكلمة موجودة في خانة من الخانات، والنص كامل (لو أكتر من كلمة) على اللي عدّى بس."""
        word = (f"(h.{k.number} ILIKE %(w)s OR ('مسودة ' || h.draft_no) ILIKE %(w)s OR h.{k.ref} ILIKE %(w)s "
                f"OR {k.e_invoice} ILIKE %(w)s OR h.{self.PARTY}_id = ANY(%(wp)s::int[]) "
                f"OR l.item_id = ANY(%(wi)s::int[]) OR {k.source} ILIKE %(w)s)") if params["w"] else "TRUE"
        if not params["whole"]:
            return f" AND {word}"
        whole = (f"concat_ws(' ', h.{k.number}, 'مسودة ' || h.draft_no, {', '.join(f'p.{c}' for c in self.PARTY_SEARCH)}, "
                 f"h.{k.ref}, it.name, it.code, {k.e_invoice}, {k.source}) ILIKE '%%' || %(q)s || '%%'")
        # CASE عشان القاعدة ماتبدأش بالنص الكامل (الأبطأ) قبل الكلمة
        return f" AND CASE WHEN {word} THEN {whole} ELSE FALSE END"
