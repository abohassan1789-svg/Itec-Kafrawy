"""تجهيز الشاشة قبل الصورة: لما الوضع اللي بتفتح عليه مش أحسن مثال للدليل.

``PREPARE[key](screen)`` بيتنادى بعد ما الشاشة تظهر — يختار سجل معبّر (عميل بحركة · فاتورة مرحّلة فيها كذا سطر …)
أو يشغّل التقرير على اختيار فيه بيانات. الأرقام (ids) بالـ SQL على قاعدة الدليل المؤقتة (``get_db``).
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable

from PySide6.QtWidgets import QWidget

from app.database.db import get_db


def _id(sql: str, *params: Any) -> Any:
    value = get_db().fetch_value(sql, list(params) or None)
    if value is None:
        raise LookupError(f"مفيش سجل: {sql} {params}")
    return value


def show(screen: QWidget, record_id: Any) -> None:
    """يعلّم السجل في قايمة الشاشة (لو ليها قايمة) ويفتحه في الفورم."""
    table = getattr(screen, "table", None)
    if table is not None and hasattr(table, "select_id"):
        table.select_id(record_id)
    if getattr(screen, "current_id", None) != record_id:
        screen.load(record_id)


def by_sql(sql: str, *params: Any) -> Callable[[QWidget], None]:
    return lambda screen: show(screen, _id(sql, *params))


def _account_statement(screen: QWidget) -> None:
    # النوع الافتراضي «عميل» ← شركة الأمل من أول السنة
    screen.target_edit.set_value(_id("SELECT id FROM party.customers WHERE name_ar = %s", "شركة الأمل للمقاولات"))


def _fx_revaluation(screen: QWidget) -> None:
    screen.select_month(dt.date(2026, 10, 1))                  # إعادة تقييم أكتوبر المرحّلة


PREPARE: dict[str, Callable[[QWidget], None]] = {
    # البيانات الأساسية: سجل معبّر بدل أول سطر (العميل / المورد النقدي)
    "customers": by_sql("SELECT id FROM party.customers WHERE name_ar = %s", "شركة الأمل للمقاولات"),
    "suppliers": by_sql("SELECT id FROM party.suppliers WHERE name_ar = %s", "شركة النور للتوريدات الكهربائية"),
    "items": by_sql("SELECT id FROM inv.items WHERE name = %s", "كاشف دخان عنواني"),
    "users": by_sql("SELECT id FROM sec.app_users WHERE username = 'karim'"),
    "user_permissions": by_sql("SELECT id FROM sec.app_users WHERE username = 'heba'"),
    "roles": by_sql("SELECT id FROM sec.roles WHERE role_code = 'ACC'"),
    # المستندات: مستند مرحّل فيه كذا سطر بدل آخر واحد (مسودة / سطر واحد)
    "sales_invoices": by_sql("SELECT id FROM sales.sales_invoices WHERE customer_ref = 'PO-AM-160'"),
    "journal_entries": by_sql("SELECT id FROM acc.journal_entries WHERE reference = 'مذكرة 12/7'"),
    "expenses": by_sql("SELECT id FROM exp.expenses WHERE description = 'نقل كابلات لبرج الأمل'"),
    "customer_receipts": by_sql("SELECT id FROM cash.customer_receipts WHERE description = 'تحصيل فاتورة الإنذار'"),
    "fixed_assets": by_sql("SELECT id FROM acc.fixed_assets WHERE name_ar = 'سيارة نقل ربع نقل'"),   # مش المباع
    "asset_disposals": by_sql("SELECT id FROM acc.asset_disposals ORDER BY id DESC LIMIT 1"),
    "fx_revaluation": _fx_revaluation,
    # التقارير
    "account_statement": _account_statement,
}
