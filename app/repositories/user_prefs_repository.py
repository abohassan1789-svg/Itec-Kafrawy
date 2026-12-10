"""SQL تفضيلات المستخدم (``sec.user_prefs`` — سكريبت ``0072``): قراية ··· حفظ upsert.

التفضيل شخصي (المستخدم نفسه بس) ← آخر حفظ هو اللي بيفضل، من غير ``row_version``.
"""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from app.database.db import Database, Executor, get_db


class UserPrefsRepository:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def _x(self, ex: Executor | None) -> Executor:
        return ex if ex is not None else self.db

    def get(self, user_id: int, key: str, ex: Executor | None = None) -> Any:
        row = self._x(ex).fetch_one(
            "SELECT value FROM sec.user_prefs WHERE user_id = %s AND pref_key = %s", [user_id, key])
        return None if row is None else row["value"]

    def set(self, user_id: int, key: str, value: Any, ex: Executor | None = None) -> None:
        self._x(ex).execute(
            "INSERT INTO sec.user_prefs (user_id, pref_key, value) VALUES (%s, %s, %s) "
            "ON CONFLICT (user_id, pref_key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
            [user_id, key, Jsonb(value)])
