"""SQL مهندسين المبيعات (``party.sales_engineers`` — سكريبت 0075) — المرحلة 12ب.

الكود ``ENG-001`` محسوب في القاعدة من المسلسل ``seq`` (البرنامج بيكتب المسلسل بس). الاسم بيتقارن من غير فرق بين
«أ / إ / آ / ا» — نفس الـ index في القاعدة. قيد رصيد أول المدة بتاع محرك الترحيل مش هنا.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.database.db import Database, Executor, get_db
from app.repositories.versioning import version_clause

# الأعمدة اللي البرنامج بيكتبها في «حفظ» (المسلسل مع الإضافة بس · ``is_active`` من «إيقاف / تفعيل» بس).
ENGINEER_FIELDS = ("name_ar", "phone", "address", "opening_balance", "opening_date")
OPENING_DOC = "engineer_opening"

_SELECT = """
    SELECT e.id, e.seq, e.code, e.name_ar, e.phone, e.address, e.opening_balance, e.opening_date, e.is_active,
           e.created_at, e.updated_at, e.row_version
    FROM party.sales_engineers e
"""
_NAME_KEY = "lower(btrim(translate({}, 'أإآ', 'ااا')))"

# قفل ترقيم الكود (جهازين بيضيفوا مهندس في نفس اللحظة مياخدوش نفس الرقم).
_CODE_LOCK = "SELECT pg_advisory_xact_lock(hashtext('party.sales_engineers.code'))"
_NEXT_SEQ = "SELECT coalesce(max(seq), 0) + 1 FROM party.sales_engineers"


def format_code(seq: int) -> str:
    """نفس معادلة العمود المحسوب في القاعدة: ENG-001 … ENG-999 ← ENG-1000."""
    return f"ENG-{int(seq):03d}"


class SalesEngineerRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    def list_engineers(self, ex: Executor | None = None) -> list[dict]:
        return self._x(ex).fetch_all(_SELECT + " ORDER BY e.seq")

    def get_engineer(self, engineer_id: int, ex: Executor | None = None, for_update: bool = False) -> dict | None:
        return self._x(ex).fetch_one(_SELECT + " WHERE e.id = %s" + (" FOR UPDATE OF e" if for_update else ""),
                                     [engineer_id])

    def name_taken(self, name: str, exclude_id: int | None = None, ex: Executor | None = None) -> dict | None:
        return self._x(ex).fetch_one(
            f"SELECT id, code, name_ar FROM party.sales_engineers WHERE {_NAME_KEY.format('name_ar')} = "
            f"{_NAME_KEY.format('%s::text')} AND id IS DISTINCT FROM %s", [name, exclude_id])

    def next_seq(self, ex: Executor) -> int:
        """المسلسل الجاي (جوه قفل الترقيم — لازم ``ex`` يبقى الـ Tx اللي هيعمل الإضافة)."""
        ex.execute(_CODE_LOCK)
        return int(ex.fetch_value(_NEXT_SEQ))

    def suggested_code(self, ex: Executor | None = None) -> str:
        """للعرض بس في وضع «جديد» (الرقم الفعلي بيتحسب وقت الحفظ جوه القفل)."""
        return format_code(int(self._x(ex).fetch_value(_NEXT_SEQ)))

    def first_open_day(self, ex: Executor | None = None) -> date | None:
        """أول يوم في أقدم سنة مفتوحة = التاريخ الجاهز لرصيد أول المدة."""
        return self._x(ex).fetch_value(
            "SELECT start_date FROM core.fiscal_years WHERE status = 'open' ORDER BY start_date LIMIT 1")

    def insert_engineer(self, seq: int, data: dict[str, Any], ex: Executor) -> int:
        cols = ("seq", *ENGINEER_FIELDS)
        return int(ex.fetch_value(
            f"INSERT INTO party.sales_engineers ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
            [seq, *(data[f] for f in ENGINEER_FIELDS)]))

    def update_engineer(self, engineer_id: int, data: dict[str, Any], ex: Executor,
                        expected_version: int | None = None) -> int:
        """بيرجّع عدد الصفوف (0 = الإصدار اتغيّر من جهاز تاني)."""
        cond, extra = version_clause(expected_version)
        return ex.execute(
            f"UPDATE party.sales_engineers SET {', '.join(f'{f} = %s' for f in ENGINEER_FIELDS)} WHERE id = %s{cond}",
            [*(data[f] for f in ENGINEER_FIELDS), engineer_id, *extra])

    def set_active(self, engineer_id: int, active: bool, ex: Executor, expected_version: int | None = None) -> int:
        cond, extra = version_clause(expected_version)
        return ex.execute("UPDATE party.sales_engineers SET is_active = %s WHERE id = %s" + cond,
                          [active, engineer_id, *extra])

    def entries_count(self, engineer_id: int, ex: Executor) -> int:
        """عدد القيود اللي عليه غير قيد رصيد أول المدة بتاعه."""
        return int(ex.fetch_value(
            "SELECT count(DISTINCT l.entry_id) FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id "
            "WHERE l.engineer_id = %s AND (j.source_type, j.source_id) IS DISTINCT FROM (%s, %s)",
            [engineer_id, OPENING_DOC, engineer_id]))

    def orders_count(self, engineer_id: int, ex: Executor) -> int:
        return int(ex.fetch_value("SELECT count(*) FROM acc.projects WHERE engineer_id = %s", [engineer_id]))

    def delete_engineer(self, engineer_id: int, ex: Executor, expected_version: int | None = None) -> int:
        cond, extra = version_clause(expected_version)
        return ex.execute("DELETE FROM party.sales_engineers WHERE id = %s" + cond, [engineer_id, *extra])
