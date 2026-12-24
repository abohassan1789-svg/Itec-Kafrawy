"""جلسة المستخدم الحالي (SESSION) — منقولة من Hr GAD.

بعد الدخول بتتحمّل كل أكواد الصلاحيات المسموحة للمستخدم، وأي شاشة بتسأل
``SESSION.can("module.target.action")``.

فرق واحد عن Hr GAD: لو مفيش حد داخل، **كل حاجة ممنوعة** (Hr GAD كان بيسمح بكل حاجة
عشان التشغيل القديم من غير دخول). البرنامج ده مفيهوش طريق يفتح من غير دخول.
"""

from __future__ import annotations

from threading import RLock
from typing import Any, Protocol


def is_effective_admin(user: dict[str, Any] | None) -> bool:
    """Administrator flags on a user record. Authentication is checked separately."""
    return bool(user and (user.get("is_admin") or user.get("full_access")))


class AuthorizationLoader(Protocol):
    settings: Any

    def __call__(self, user_id: int, action: str | None) -> dict | None: ...
    def close(self) -> None: ...


class SessionContext:
    def __init__(self) -> None:
        self._lock = RLock()
        self._reader: AuthorizationLoader | None = None
        self.clear()

    def start(self, user: dict[str, Any], allowed_codes: set[str], login_log_id: int | None = None,
              *, load_authorization: AuthorizationLoader | None = None, protected=()) -> None:
        with self._lock:
            self.clear()
            self._generation = object()
            self._reader = load_authorization
            self._verified = True
            self._login_role = user.get("role_id")
            self._protected = frozenset() if is_effective_admin(user) else frozenset(protected)
            self.user = self._public(user)
            self._allowed = frozenset(allowed_codes)
            self.login_log_id = login_log_id

    @staticmethod
    def _public(user: dict) -> dict:
        return {k: v for k, v in user.items() if k not in ("password_hash", "photo")}

    def refresh_user(self, user: dict[str, Any]) -> None:
        with self._lock:
            if self.user_id == int(user["id"]):
                self.user = self._public(user)

    def reload_permissions(self, allowed_codes: set[str]) -> None:
        with self._lock:
            if self.user:
                self._allowed = frozenset(allowed_codes)

    def authorize(self, *codes: str, action: str | None = None, owner: tuple | None = None,
                  scope: tuple = (), settings: Any = None) -> tuple[bool, str | None]:
        """تحقق واحد لكل أكواد نفس الإجراء. الهاش المطلوب مايتخزنش في الجلسة."""
        with self._lock:
            if not self.user or (owner is not None and owner != self.identity):
                return False, None
            challenge = None
            if self._reader is not None:
                if settings is not None and self._reader.settings != settings:
                    return False, None
                try:
                    current = self._reader(self.user_id, action)
                except Exception:
                    # ماينفعش شاشة تانية تستخدم السماح القديم بعد تعذّر التحقق.
                    self._verified = False
                    self._allowed = frozenset()
                    raise
                self._verified = True
                if not current or current["role_id"] != self._login_role:
                    self._expire()
                    return False, None
                self._allowed = frozenset(current["codes"] or ())
                self.user = {**self.user, **{k: current[k] for k in ("is_active", "is_admin", "full_access")}}
                if not self.is_admin:
                    self._protected = self._protected.union(current["protected"] or ())
                    challenge = current["challenge"]
                # منح فردي ممكن يفضل بعد نقل المستخدم لمجموعة مالهاش كلمة سر.
                # الإجراء المحمي لازم له مصدر صالح حتى في أول تحقق بعد الدخول.
                if action is not None and not self.is_admin and not challenge:
                    if action in self._protected:
                        self._expire()
                    return False, None
            elif self.login_log_id is not None or action is not None:
                return False, None
            ok = self.is_authenticated and all(self.can(code) for code in codes)
            return ok and all(self.can(code) == granted for code, granted in scope), challenge

    def _expire(self) -> None:
        # رقم الدخول بيفضل لحد logout عشان يقفل سجل الجلسة.
        if self._reader is not None:
            self._reader.close()
        self._reader = None
        self._verified = False
        self._generation = None
        self.user = None
        self._allowed = frozenset()
        self._protected = frozenset()

    def clear(self) -> None:
        with self._lock:
            self._expire()
            self.login_log_id = None

    def end(self) -> tuple[int | None, str]:
        with self._lock:
            log_id, name = self.login_log_id, self.username
            self.clear()
            return log_id, name

    @property
    def identity(self) -> tuple[int | None, int | None, object | None]:
        with self._lock:
            return self.user_id, self.login_log_id, self._generation

    @property
    def is_authenticated(self) -> bool:
        with self._lock:
            return bool(self._verified and self.user and self.user.get("is_active", True))

    @property
    def user_id(self) -> int | None:
        with self._lock:
            return int(self.user["id"]) if self.user else None

    @property
    def username(self) -> str:
        with self._lock:
            return str(self.user.get("username") or "") if self.user else ""

    @property
    def is_admin(self) -> bool:
        with self._lock:
            return self.is_authenticated and is_effective_admin(self.user)

    def can(self, permission_code: str) -> bool:
        with self._lock:
            return self.is_authenticated and (self.is_admin or permission_code in self._allowed)

    def can_any(self, permission_codes: list[str]) -> bool:
        return any(self.can(code) for code in permission_codes)

    @property
    def allowed_codes(self) -> frozenset[str]:
        with self._lock:
            return self._allowed


SESSION = SessionContext()
