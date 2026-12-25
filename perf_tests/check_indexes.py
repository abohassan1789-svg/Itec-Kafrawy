"""فحص الفهارس (قراية بس): FK من غير فهرس · فهارس مكررة · فهارس تالفة · الأكبر والأقل استعمالًا.

    ITEC_PERF_DB=erp_perf_copy PYTHONUTF8=1 py -3.11 perf_tests/check_indexes.py

الهيكل بييجي من السكريبتات، فالنتيجة على النسخة = النتيجة على أي قاعدة على نفس السكريبت."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

SCHEMAS = "('sec','core','acc','party','inv','sales','purch','cash','exp')"
# أول أعمدة الفهرس (بأي ترتيب) = أعمدة الـ FK. الجزئي بيتحسب بس لو شرطه «العمود مش فاضي».
MISSING = f"""
SELECT c.conrelid::regclass::text AS tbl, c.confrelid::regclass::text AS parent, c.confdeltype AS on_delete,
       (SELECT string_agg(a.attname, ',' ORDER BY k.n) FROM unnest(c.conkey) WITH ORDINALITY k(att, n)
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.att) AS cols,
       t.reltuples::bigint AS rows,
       (SELECT string_agg(pg_get_expr(i.indpred, i.indrelid), ' / ') FROM pg_index i WHERE i.indrelid = c.conrelid
          AND i.indpred IS NOT NULL AND (i.indkey::int2[])[0:cardinality(c.conkey) - 1] @> c.conkey) AS partial_only
  FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace
 WHERE c.contype = 'f' AND n.nspname IN {SCHEMAS}
   AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.conrelid AND i.indisvalid
        AND (i.indkey::int2[])[0:cardinality(c.conkey) - 1] @> c.conkey
        AND (i.indpred IS NULL OR pg_get_expr(i.indpred, i.indrelid) ~ '^\\([a-z_]+ IS NOT NULL\\)$'))
 ORDER BY t.reltuples DESC, 1, 4"""
DUPLICATE = f"""
SELECT i.indrelid::regclass::text AS tbl, i.indexrelid::regclass::text AS idx, j.indexrelid::regclass::text AS covered_by,
       pg_relation_size(i.indexrelid) / 1048576 AS mb
  FROM pg_index i JOIN pg_index j ON j.indrelid = i.indrelid AND j.indexrelid <> i.indexrelid
  JOIN pg_class t ON t.oid = i.indrelid JOIN pg_namespace n ON n.oid = t.relnamespace
 WHERE n.nspname IN {SCHEMAS} AND NOT i.indisunique AND i.indexprs IS NULL AND j.indexprs IS NULL
   AND i.indpred IS NULL AND j.indpred IS NULL AND i.indnkeyatts = i.indnatts
   AND i.indkey::text || ' ' = left(j.indkey::text || ' ', length(i.indkey::text) + 1)
   AND i.indclass::text = left(j.indclass::text, length(i.indclass::text))
   AND (i.indkey::text <> j.indkey::text OR j.indisunique OR i.indexrelid > j.indexrelid)
 ORDER BY 4 DESC, 1, 2"""


def main() -> None:
    common.banner()
    db = common.open_db()
    print("السكريبت", db.fetch_value("SELECT max(version) FROM core.schema_migrations"), "·", db.fetch_one(
        f"SELECT count(DISTINCT t.oid) AS tables, count(i.indexrelid) AS indexes FROM pg_class t JOIN pg_namespace n ON "
        f"n.oid = t.relnamespace LEFT JOIN pg_index i ON i.indrelid = t.oid WHERE n.nspname IN {SCHEMAS} AND t.relkind = 'r'"),
        "· FK", db.fetch_value("SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
                               f"WHERE contype = 'f' AND n.nspname IN {SCHEMAS}"))
    missing = db.fetch_all(MISSING)
    print(f"\n== FK من غير فهرس: {len(missing)}")
    for r in missing:
        part = f" · فهرس جزئي بس: {r['partial_only'][:80]}" if r["partial_only"] else ""
        print(f"  {r['rows']:>10,}  {r['tbl']}.{r['cols']} ← {r['parent']} (مسح: {r['on_delete']}){part}")
    dup = db.fetch_all(DUPLICATE)
    print(f"\n== فهارس مغطّاة بفهرس تاني: {len(dup)}")
    for r in dup:
        print(f"  {r['mb']:>6} م.ب  {r['idx']} ⊂ {r['covered_by']}")
    bad = db.fetch_all("SELECT indexrelid::regclass::text AS idx FROM pg_index WHERE NOT indisvalid OR NOT indisready")
    print(f"\n== فهارس تالفة: {len(bad)} {[r['idx'] for r in bad]}")
    db.close()


if __name__ == "__main__":
    main()
