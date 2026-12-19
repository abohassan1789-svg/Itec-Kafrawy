"""قفل أصناف المستند قبل كتابة سطوره وقبل الترحيل — نفس قفل دفتر المخزون (``FOR NO KEY UPDATE``) وبنفس الترتيب.

triggers السطور بتاخد ``FOR SHARE`` على الصنف، والترحيل بعدها بيطلب قفل أقوى على نفس الصف: لو جهازين وصلوا للنص مع بعض
كل واحد بيستنى التاني (deadlock) والقاعدة بترفض مستند. عشان كده كل مستندات المخزون بتقفل بترتيب واحد من أول الحفظ:
**الطرف ← الفاتورة الأصلية (للمرتجع) ← الأصناف بالـ id ← عدّاد الترقيم**.
"""

from __future__ import annotations

from typing import Any

from app.database.db import Executor


def lock_items(lines: list[dict[str, Any]], ex: Executor) -> None:
    """أصناف السطور اللي هتتكتب — قبل أول INSERT."""
    if lines:
        ex.fetch_all("SELECT id FROM inv.items WHERE id = ANY(%s) ORDER BY id FOR NO KEY UPDATE",
                     [sorted({int(line["item_id"]) for line in lines})])


def lock_saved_items(lines_table: str, key: str, doc_id: int, ex: Executor) -> None:
    """أصناف مستند محفوظ — قبل الترحيل (الترحيل بياخد عدّاد الترقيم)."""
    ex.fetch_all(f"SELECT id FROM inv.items WHERE id IN (SELECT item_id FROM {lines_table} WHERE {key} = %s) "
                 "ORDER BY id FOR NO KEY UPDATE", [doc_id])
