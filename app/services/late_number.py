"""ترحيل المستند اللي رقمه الرسمي بيتصرف **آخر خطوة** (0086) — مشترك بين الفواتير والمرتجعات والتحويل والسندات والمصروفات.

عدّاد الترقيم بيفضل مقفول على كل الأجهزة من ساعة ما الرقم يتصرف لحد آخر الحفظ. عشان كده الترتيب في ``_post`` كل مستند:
الفحوصات والأقفال (الطرف ← الفاتورة الأصلية ← الأصناف / الخزنة) ← ``stock`` و``entry`` برقم مؤقت ← الحالة مرحّلة (القاعدة
بتصرف الرقم) ← ``finish`` بالرقم الرسمي — كله في نفس الـ transaction، فاللي يفشل بيرجّع الرقم معاه (من غير فجوات)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

from app.database.db import NUMBERING_IDLE_MS, Executor
from app.services.posting_service import DraftEntry, PostingService, provisional_no
from app.services.stock_ledger_service import StockLedgerService, StockLine


class LateNumber:
    """حركات وقيود مستند واحد لحد ما رقمه يتصرف. ``number`` = رقمه لو اترحّل قبل كده (بيفضل زي ما هو)."""

    def __init__(self, tx: Executor, posting: PostingService, ledger: StockLedgerService | None = None, *,
                 source_id: int, number: str | None) -> None:
        self._tx, self._posting, self._ledger, self._source_id = tx, posting, ledger, source_id
        self._no = number or provisional_no(source_id)
        self._moved: str | None = None
        self._entries: list[tuple[DraftEntry, Callable[[str], str]]] = []
        # جهاز سلكه اتشال وهو ماسك العدّاد: السيرفر يفكّه قبل ما حفظ الباقي يترفض (لآخر الـ transaction بس)
        tx.execute(f"SET LOCAL idle_in_transaction_session_timeout = {NUMBERING_IDLE_MS}")

    def stock(self, doc_type: str, day: dt.date, lines: list[StockLine], *, allow_negative: bool) -> list[dict[str, Any]]:
        """حركات المستند في دفتر المخزون (أصنافه كلها لازم تكون مقفولة قبلها)."""
        self._moved = doc_type
        return self._ledger.post(self._tx, doc_type=doc_type, source_id=self._source_id, source_no=self._no,
                                 movement_date=day, lines=lines, allow_negative=allow_negative)

    def entry(self, doc_type: str, describe: Callable[[str], str], **fields: Any) -> None:
        """قيد مسودة — ``describe(رقم المستند)`` ← بيانه · ``fields`` زي ``PostingService.draft_document``."""
        draft = self._posting.draft_document(self._tx, doc_type=doc_type, source_id=self._source_id, source_no=self._no,
                                             description=describe(self._no), **fields)
        self._entries.append((draft, describe))

    def finish(self, number: str) -> None:
        """الرقم الرسمي على الحركات والقيود، وترحيل القيود بترتيبها."""
        if self._moved and number != self._no:
            self._ledger.rename_source(self._tx, doc_type=self._moved, source_id=self._source_id, source_no=number)
        for draft, describe in self._entries:
            self._posting.finish_document(self._tx, draft, source_no=number, description=describe(number))
