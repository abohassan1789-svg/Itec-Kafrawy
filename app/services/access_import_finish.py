"""آخر خطوتين في نقل الأكسس (بعد المستندات والسندات والجرد): قيد «فروق التكلفة» وإقفال السنين القديمة — من خلال خدمات
الشاشتين نفسها.

* الفروق = قرش التقريب اللي بيتنقل بين المستندات لما حركة بتاريخ قديم تتسجّل بعدها (التحويلات والجرد بيتنقلوا بعد البيع) —
  قيد لكل مستند **بتاريخه**، وإلا السنة مابتتقفلش.
* الإقفال بالترتيب لكل سنة خلصت قبل سنة الشغل (``LAST_YEAR``).
"""

from __future__ import annotations

from typing import Any

from app.database.db import Database, get_db
from app.services.access_import_docs import LAST_YEAR
from app.services.cost_difference_service import CostDifferenceService
from app.services.year_closing_service import YearClosingService


class AccessImportFinish:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.differences = CostDifferenceService(self.db)
        self.closing = YearClosingService(self.db)

    def book_cost_differences(self) -> list[dict[str, Any]]:
        made: list[dict[str, Any]] = []
        with self.db.atomic():                                  # كلهم أو ولا واحد
            while rows := self.differences.pending():           # القايمة بترجع 500 مستند في المرة
                by_day: dict[Any, list[dict]] = {}
                for row in rows:
                    by_day.setdefault(row["doc_date"], []).append(row)
                for day, documents in by_day.items():
                    made += self.differences.book(documents, day)
        return made

    def close_years(self) -> list[dict[str, Any]]:
        years = [y for y in self.closing.years() if not y["is_closed"] and y["end_date"].year < LAST_YEAR]
        return [self.closing.close_year(int(y["id"])) for y in years]
