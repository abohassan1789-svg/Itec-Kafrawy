"""«فتح التقرير الكامل» من تفاصيل كارت لوحة المؤشرات: شاشة التقرير بنفس التاريخ والفلاتر.

* التقرير ممكن يكون مفتوح من قبل بفلاتر المستخدم ← كل خاناته بترجع للافتراضي الأول، وبعدها فلاتر الكارت بس.
* قبل العرض ``filters()`` بتاعة الشاشة نفسها بتتقارن خانة خانة بالمطلوب: أي خانة زيادة (حتى لو اتضافت للتقرير بعدين)
  أو اختيار مالقاش مكانه بيطلّع خطأ، بدل تقرير برقم مختلف عن الكارت.
"""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QWidget

from app.security.session import SESSION
from app.services import permission_registry as registry
from app.services.errors import BusinessError, PermissionDenied
from app.services.kpi_dashboard_service import CARDS, TRADE, KpiDashboardService, KpiFilters
from app.ui.common.base_screen import BaseScreen
from app.ui.common.lookup_edit import LookupEdit
from app.ui.screens.account_statement_screen import _qdate

NO_ENGINEER = 0


def report_title(key: str) -> str:
    return registry.find_target("rep", KpiDashboardService.report_target(key)).name_ar


def open_report(key: str, filters: KpiFilters, opener) -> QWidget:  # noqa: ANN001
    """``opener`` = فتح شاشة بمفتاحها (الواجهة الرئيسية: بترجّع المفتوحة لو موجودة)."""
    if KpiDashboardService.report_gaps(key, filters):
        raise BusinessError("لا يتضمن التقرير أحد الفلاتر المختارة.")
    if not SESSION.can(CARDS[key].service.PERM + ".view"):
        raise PermissionDenied()
    BaseScreen.SKIP_FIRST_LOAD = True
    try:
        screen = opener(KpiDashboardService.report_target(key))
    finally:
        BaseScreen.SKIP_FIRST_LOAD = False
    if screen is None:
        raise PermissionDenied()
    matched = _fill(screen, key, filters)
    if not matched:
        # شاشة مفتوحة من قبل ← قوايمها ممكن تكون أقدم من الاختيار (أمر توريد اتضاف بعدها)
        reload = getattr(screen, "_load_choices", None)
        if reload is not None:
            reload()
        matched = _fill(screen, key, filters)
    if not matched:
        screen.close()                                       # بدل ما يفضل قدام المستخدم برقم مش رقم الكارت
        raise BusinessError("تعذّر تطبيق الفلاتر المختارة على التقرير. قد يكون أحد الاختيارات قد حُذف.")
    screen.run()
    return screen


def _fill(screen: QWidget, key: str, f: KpiFilters) -> bool:
    ready, screen._ready = screen._ready, False              # الخانات بتتغيّر كلها من غير ما التقرير يتحسب مع كل واحدة
    try:
        _clear(screen)
        if hasattr(screen, "from_edit"):
            screen.from_edit.setDate(_qdate(f.date_from))
        screen.to_edit.setDate(_qdate(f.date_to))
        if key in TRADE:
            screen.kind_combo.setCurrentIndex(screen.kind_combo.findData(TRADE[key][1]))
        for name in ("customer_id", "supplier_id"):
            if getattr(f, name) is not None:
                getattr(screen, name.removesuffix("_id") + "_edit").set_value(getattr(f, name))
        if f.engineer is not None:
            screen.engineer_edit.set_value(_engineer_id(screen, f.engineer))
        if f.project_id is not None:
            if hasattr(screen, "project_edit"):
                screen.project_edit.set_value(f.project_id)
            else:                                            # كشوف الأطراف: قايمة بأوامر الطرف المختار
                screen.project_combo.setCurrentIndex(screen.project_combo.findData(f.project_id))
        return _matches(screen.filters(), key, f)
    finally:
        screen._ready = ready


def _clear(screen: QWidget) -> None:
    for edit in screen.findChildren(QLineEdit):
        if isinstance(edit, LookupEdit):
            edit.set_value(edit.first_value())
        elif edit.objectName() != "qt_spinbox_lineedit":     # خانة التاريخ نفسها
            edit.clear()
    for combo in screen.findChildren(QComboBox):
        combo.setCurrentIndex(0)
    for check in screen.findChildren(QCheckBox):
        check.setChecked(False)


def _engineer_id(screen: QWidget, name: str) -> int | None:
    if not name:
        return NO_ENGINEER
    return next((r["id"] for r in screen.service.engineers() if _spelling(r["name"]) == _spelling(name)), None)


def _spelling(name: str | None) -> str | None:
    """الاسم بيتكتب بالإيد ← «أحمد» و«احمد» نفس المهندس (زي شرط التقرير)."""
    return name and name.casefold().translate(str.maketrans("أإآ", "ااا"))


def _matches(got: dict[str, Any], key: str, f: KpiFilters) -> bool:
    wanted = {name: getattr(f, name) for name in ("date_from", "date_to", *f.active)}
    if f.engineer is not None:
        got, wanted["engineer"] = got | {"engineer": _spelling(got.get("engineer"))}, _spelling(f.engineer)
    if "date_from" not in got:                               # تقييم المخزون: الرصيد في يوم
        del wanted["date_from"]
    if key in TRADE:
        wanted["doc_kind"] = TRADE[key][1]
    rest = {name: value for name, value in got.items() if name not in wanted and name != "sort"}
    return all(name in got and got[name] == value for name, value in wanted.items()) and not any(
        value not in (None, "", False) for value in rest.values())
