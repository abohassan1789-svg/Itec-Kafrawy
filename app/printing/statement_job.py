"""طلب طباعة مستقل عن عناصر الواجهة. اتصال القراءة ملك الطلب وحده."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from concurrent.futures import CancelledError
from dataclasses import dataclass, field

from app.config.settings import Settings
from app.database.db import Database
from app.security.session import SESSION
from app.printing.batches import active
from app.services.company_service import CompanyService
from app.services.errors import PermissionDenied
from app.services.permission_service import PermissionService


def _session():
    return SESSION.user_id, SESSION.login_log_id


def _all_statement_rows(service, **filters):
    return service.statement(page=1, page_size=None, **filters)


@dataclass(frozen=True)
class StatementRequest:
    settings: Settings = field(repr=False)
    service_type: type
    filters: dict = field(repr=False)
    columns: tuple
    render: Callable
    options: dict = field(repr=False)
    load: Callable = _all_statement_rows
    scope_permissions: tuple[tuple[str, bool], ...] = ()
    owner: tuple = field(default_factory=_session, init=False)

    def authorize(self):
        if self.owner != _session():
            raise PermissionDenied()
        for action in ("view", "export"):
            PermissionService.require(f"{self.service_type.PERM}.{action}")
        # الصلاحيات التي تغيّر نطاق "الكل" يجب أن تظل كما كانت عند الضغط.
        for code, granted in self.scope_permissions:
            if SESSION.can(code) != granted:
                raise PermissionDenied()

    def build(self, first_page, cancelled) -> bytes:
        self.authorize()
        if cancelled():
            raise CancelledError
        db = Database(self.settings)
        try:
            service = self.service_type(db)
            snapshot = getattr(service, "print_snapshot", nullcontext)
            with (snapshot() if active.get() else nullcontext()):
                result = self.load(service, **self.filters)
                if cancelled():
                    raise CancelledError
                self.authorize()
                return self.render(result, CompanyService(db), self.columns, **self.options,
                                   first_page=first_page, cancelled=cancelled)
        finally:
            db.close()
