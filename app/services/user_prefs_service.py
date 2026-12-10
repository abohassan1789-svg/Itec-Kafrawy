"""تفضيلات المستخدم الحالي (المرحلة 12 — «⚙ الأعمدة» في التقارير): بتتحفظ في القاعدة للمستخدم نفسه فبتظهر معاه
على أي جهاز يدخل منه. من غير صلاحية (كل مستخدم بيغيّر تفضيلاته هو بس). لو مفيش حد داخل ← الافتراضي ومفيش حفظ.
"""

from __future__ import annotations

import logging
from typing import Any

from app.database.db import Database, get_db
from app.repositories.user_prefs_repository import UserPrefsRepository
from app.security.session import SESSION

log = logging.getLogger(__name__)


class UserPrefsService:
    def __init__(self, db: Database | None = None, repository: UserPrefsRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or UserPrefsRepository(self.db)

    def get(self, key: str, default: Any = None) -> Any:
        user_id = SESSION.user_id
        if user_id is None:
            return default
        value = self.repository.get(user_id, key)
        return default if value is None else value

    def set(self, key: str, value: Any) -> None:
        user_id = SESSION.user_id
        if user_id is None:
            return
        self.repository.set(user_id, key, value)

    def get_safe(self, key: str, default: Any = None) -> Any:
        """زي ``get`` بس الغلط (القاعدة واقعة مثلاً) بيرجّع الافتراضي — الشاشة تفتح عادي."""
        try:
            return self.get(key, default)
        except Exception:  # noqa: BLE001
            log.exception("تعذّر قراية تفضيل المستخدم %s", key)
            return default

    def set_safe(self, key: str, value: Any) -> bool:
        try:
            self.set(key, value)
            return True
        except Exception:  # noqa: BLE001
            log.exception("تعذّر حفظ تفضيل المستخدم %s", key)
            return False
