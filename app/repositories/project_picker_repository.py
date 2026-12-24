"""أوامر التوريد لخانة البحث في شاشات الفواتير والمرتجعات — تُستعلم وقت الطلب لا مع فتح الشاشة."""

from __future__ import annotations

from app.database.db import Executor


def order_picks(ex: Executor, project_id: int | None = None, customer_id: int | None = None) -> list[dict]:
    """``project_id`` = هذا الأمر وحده (ولو مقفولاً، لعرض المستند المحفوظ) · من غيره = الأوامر الجارية،
    و``customer_id`` يقصرها على أوامر هذا العميل والأوامر التي بلا عميل."""
    return ex.fetch_all(
        "SELECT p.id, p.code, p.name, p.status, p.status = 'open' AS is_active, p.customer_id, "
        "c.name_ar AS customer_name FROM acc.projects p LEFT JOIN party.customers c ON c.id = p.customer_id "
        "WHERE CASE WHEN %(id)s::int IS NOT NULL THEN p.id = %(id)s::int ELSE p.status = 'open' "
        "AND (%(customer)s::int IS NULL OR p.customer_id IS NULL OR p.customer_id = %(customer)s::int) END "
        "ORDER BY p.order_date DESC NULLS LAST, p.id DESC", {"id": project_id, "customer": customer_id})
