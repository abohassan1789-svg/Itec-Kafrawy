"""اختبارات الواجهة الرئيسية (النموذج 4) وشجرة القائمة حسب الصلاحيات."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget

from app.security.session import SESSION
from app.services.navigation_service import menu_tree

ADMIN = {"id": 1, "username": "user", "full_name": "مدير النظام", "job_title": "مدير النظام",
         "is_admin": True, "full_access": False}
CLERK = {"id": 2, "username": "clerk", "full_name": "", "job_title": "", "is_admin": False, "full_access": False}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _session():
    SESSION.clear()
    yield
    SESSION.clear()


class FakeAuth:
    def __init__(self):
        self.logged_out = 0

    def logout(self):
        self.logged_out += 1
        SESSION.clear()


class Screen(QWidget):
    def __init__(self, title="المستخدمين", mode="view"):
        super().__init__()
        self.setWindowTitle(title)
        self.mode = mode


def make_window(qapp, monkeypatch, factories=None):
    from app.ui import main_window as mw

    infos: list[str] = []
    monkeypatch.setattr(mw, "_info", lambda _p, _t, text, *_a: infos.append(text))
    window = mw.MainWindow(FakeAuth(), factories=factories or {}, photo_provider=lambda: None)
    window.infos = infos
    return window


# ---- شجرة القائمة (من غير Qt) ----------------------------------------------

def test_menu_tree_admin_sees_everything():
    SESSION.start(ADMIN, set())
    tree = menu_tree(SESSION.can)
    ids = [s["id"] for s in tree]
    assert ids == ["acc", "sales", "purch", "hr", "inv", "cash", "rep", "dashboard", "sys"]
    sys_sec = tree[-1]
    assert sys_sec["bottom"] and not sys_sec["coming_soon"] and sys_sec["count"] == 9
    acc = tree[0]
    assert not acc["coming_soon"] and acc["count"] == 16                # «الحسابات» ← سجل الأصول الثابتة + الإهلاك + بيع / استبعاد الأصول + شجرة الحسابات + الحسابات الافتراضية + مراكز التكلفة + القيود اليومية + الأرصدة الافتتاحية + كشف الحساب + ميزان المراجعة + الشركاء + حركات الشركاء + المصروفات + أنواع المصروفات + إعادة تقييم العملات + إقفال السنة
    sales = tree[1]
    assert not sales["coming_soon"] and sales["count"] == 9             # «المبيعات» ← مجموعات العملاء + العملاء + فاتورة البيع + مرتجع المبيعات + الصرف الوهمي + أوامر التوريد + مهندسين المبيعات + صرف نسبهم + سدادهم
    purch = tree[2]
    assert not purch["coming_soon"] and purch["count"] == 4             # «المشتريات» ← مجموعات الموردين + الموردين + فاتورة الشراء + مرتجع المشتريات
    hr = tree[3]
    assert not hr["coming_soon"] and hr["count"] == 2                   # «الموظفين» ← الموظفين + العهد
    cash = tree[5]
    assert not cash["coming_soon"] and cash["count"] == 7               # «الخزينة» ← الخزائن + البنوك + حركات الخزائن والبنوك + سند قبض + سند صرف + شيكات العملاء + شيكات الموردين
    inv = tree[4]
    assert not inv["coming_soon"] and inv["count"] == 8                 # «المخازن» ← المخازن + الوحدات والماركات + أنواع الأصناف + الأصناف + بضاعة أول المدة + التحويل بين المخازن + الجرد والتسويات + فروق التكلفة
    rep = tree[6]
    assert not rep["coming_soon"] and rep["count"] == 32                # «التقارير» ← خزينة · بنك · عميل إجمالي / تفصيلي · مورد إجمالي / تفصيلي · كشف حساب مهندسي المبيعات · مطابقة حسابات الرقابة · دفتر الأستاذ · تقرير المشتريات · تقرير المبيعات · إقرار ضريبة القيمة المضافة · تكلفة وربحية أمر التوريد · تقرير صرف نسب المهندسين · تقرير سندات الصرف · تقرير سندات القبض · تقرير المصروفات · قائمة الدخل · الميزانية العمومية · التدفقات النقدية · حقوق الملكية · ميزان المراجعة · تقرير المخزن · حركة الصنف · أرصدة الأصناف في كل المخازن · أرصدة مخزن · حركة التحويلات · تقييم المخزون · أعلى الأصناف صرفاً · الأصناف الراكدة · تقرير الإهلاك · كشف إعادة تقييم العملات (المرحلة 12)


def test_menu_tree_hides_what_user_cannot_view():
    SESSION.start(CLERK, {"sys.users.view", "sys.roles.edit"})      # edit من غير view = مايظهرش
    sys_sec = next(s for s in menu_tree(SESSION.can) if s["id"] == "sys")
    assert [i["key"] for g in sys_sec["groups"] for i in g["items"]] == ["users"]
    SESSION.start(CLERK, set())
    assert "sys" not in [s["id"] for s in menu_tree(SESSION.can)]   # قسم كله ممنوع = مستخبي


# ---- الواجهة -----------------------------------------------------------------

def test_layout_rail_on_right_with_logo_and_header(qapp, monkeypatch):
    from app.ui.main_window import RAIL_WIDTH

    SESSION.start(ADMIN, set())
    w = make_window(qapp, monkeypatch)
    w.resize(1300, 800)
    w.show()
    qapp.processEvents()
    assert w._rail.width() == RAIL_WIDTH
    assert w._rail.geometry().x() > w.width() // 2                     # الشريط يمين
    assert w.home_page.logo_view is not None                           # لوجو ITEC موجود
    assert w.user_header.name.text() == "مدير النظام"
    assert w.active_rail() == "home"
    assert list(w._rail_buttons) == ["home", "acc", "sales", "purch", "hr", "inv", "cash", "rep", "dashboard", "sys"]
    w._quitting = True
    w.close()


def test_popup_lists_screens_and_opens_them(qapp, monkeypatch):
    SESSION.start(ADMIN, set())
    w = make_window(qapp, monkeypatch, factories={"users": lambda: Screen()})
    w.resize(1300, 800)
    w.show()
    w.show_popup("sys")
    assert w.popup_open()
    assert list(w._popup_buttons) == ["backup", "company", "fiscal_years", "currencies", "tax_codes", "users", "roles", "user_permissions", "login_logs"]
    assert w._popup.geometry().right() < w._rail.geometry().x() + 2     # القائمة شمال الشريط

    w._popup_buttons["users"].click()
    assert not w.popup_open()
    screen = w.open_windows["users"]
    assert screen.isVisible() and w.active_rail() == "sys"
    assert w.open_screen("users") is screen                             # مفتوحة ← يرجع لها
    w.open_screen("roles")                                              # لسه مالهاش شاشة
    assert "لسه بتتبني" in w.infos[-1]
    screen.close()
    w._quitting = True
    w.close()


def test_back_to_the_main_window_highlights_home(qapp, monkeypatch):
    """ملاحظة المستخدم 2026-12-23: القسم كان بيفضل منوّر بعد ما الشاشة تتقفل."""
    SESSION.start(ADMIN, set())
    w = make_window(qapp, monkeypatch, factories={"users": lambda: Screen()})
    w.show()
    qapp.processEvents()
    for leave in ("showMinimized", "lower"):                            # اتصغّرت · لسه مفتوحة وراها
        screen = w.open_screen("users")
        qapp.processEvents()
        assert w.active_rail() == "sys", leave
        getattr(screen, leave)()
        w.activateWindow()
        qapp.processEvents()
        assert w.active_rail() == "home" and not w.popup_open(), leave
        w.show_popup("sys")
        assert not w._popup_buttons["users"].property("active"), leave
        w.close_popup()
    w._quitting = True
    w.close()


def close_screen(qapp, w, key):
    """يقفل الشاشة زي المستخدم: بتتمسح والواجهة الرئيسية بترجع قدام."""
    qapp.processEvents()                                                # الشاشة اتفتحت وبقت قدام الأول
    w.open_windows[key].close()
    w.activateWindow()
    for _ in range(3):
        qapp.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()


@pytest.fixture()
def opened(qapp, monkeypatch):
    SESSION.start(ADMIN, set())
    w = make_window(qapp, monkeypatch, factories={k: lambda: Screen() for k in ("purchase_returns", "suppliers", "sales_invoices")})
    w.show()
    qapp.processEvents()
    yield w
    w.quit_after_logout()


def test_closing_a_screen_opens_its_section_again(opened, qapp):
    """طلب المستخدم 2026-12-23: يختار حاجة تانية من نفس القسم على طول."""
    w = opened
    w.open_screen("purchase_returns")
    qapp.processEvents()
    close_screen(qapp, w, "purchase_returns")
    assert w.active_rail() == "purch"
    assert w.popup_open() and w._popup_section == "purch"
    assert not any(b.property("active") for b in w._popup_buttons.values())   # المقفولة ماتبانش كأنها مفتوحة
    w._popup_buttons["suppliers"].click()
    qapp.processEvents()
    assert w.open_windows["suppliers"].isVisible() and w.active_rail() == "purch" and not w.popup_open()


def test_the_reopened_section_gives_way_to_another_one(opened, qapp):
    w = opened
    w.open_screen("purchase_returns")
    close_screen(qapp, w, "purchase_returns")
    w._rail_hover("sales", True)                                        # الماوس راح لقسم تاني
    assert w._popup_section == "sales" and w.active_rail() == "home"
    w.open_screen("purchase_returns")
    close_screen(qapp, w, "purchase_returns")
    w.close_popup()                                                     # ✕ / Esc / كليك برّه
    assert not w.popup_open() and w.active_rail() == "home"


def test_closing_one_of_two_screens_waits_for_the_last(opened, qapp):
    """لسه فيه شاشة قدام المستخدم ← القايمة ماتفتحش من وراها."""
    w = opened
    w.open_screen("purchase_returns")
    sales = w.open_screen("sales_invoices")
    qapp.processEvents()
    w.open_windows["purchase_returns"].close()
    sales.activateWindow()
    for _ in range(3):
        qapp.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()
    assert not w.popup_open()
    close_screen(qapp, w, "sales_invoices")
    assert w._popup_section == "sales" and w.active_rail() == "sales"


def test_logout_does_not_open_a_section(opened, qapp):
    w = opened
    w.open_screen("purchase_returns")
    w.quit_after_logout()
    for _ in range(3):
        qapp.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()
    assert not w.popup_open()


def columns(w):
    """أسماء الشاشات في كل عمود في القايمة، من اليمين."""
    by_x = {}
    for key, button in w._popup_buttons.items():
        by_x.setdefault(button.mapTo(w._popup, button.rect().topLeft()).x(), []).append(key)
    return [by_x[x] for x in sorted(by_x, reverse=True)]


def test_long_sections_open_in_two_columns(qapp, monkeypatch):
    from app.ui.main_window import POPUP_WIDE, POPUP_WIDTH

    SESSION.start(ADMIN, set())
    w = make_window(qapp, monkeypatch)
    w.resize(1707, 890)
    w.show()
    for sid, sec in w._by_id.items():
        w.show_popup(sid)
        qapp.processEvents()
        groups = [[item["key"] for item in g["items"]] for g in sec["groups"]]
        got, wide = columns(w), sid in ("acc", "rep")
        assert w._popup.width() == (POPUP_WIDE if wide else POPUP_WIDTH), sid
        assert w._popup.geometry().right() < w._rail.geometry().x() + 2, sid
        assert len(got) == (2 if wide else 1), sid
        assert sum(got, []) == sum(groups, []), sid                     # نفس الترتيب
        assert all(any(set(g) <= set(col) for col in got) for g in groups), sid     # المجموعة ماتتقسمش
        if wide:
            assert w._popup_scroll.verticalScrollBar().maximum() == 0, sid          # من غير سكرول
            assert all(b.width() >= b.sizeHint().width() for b in w._popup_buttons.values()), sid   # الأسماء كاملة
    w._quitting = True
    w.close()


def test_few_allowed_reports_stay_in_one_column(qapp, monkeypatch):
    from app.ui.main_window import POPUP_WIDTH

    SESSION.start(CLERK, {"rep.control_reconciliation.view", "rep.cash_flow.view"})
    w = make_window(qapp, monkeypatch)
    w.show()
    w.show_popup("rep")
    qapp.processEvents()
    assert columns(w) == [["control_reconciliation", "cash_flow"]]
    assert w._popup.width() == POPUP_WIDTH
    w._quitting = True
    w.close()


def test_open_screen_without_permission_is_refused(qapp, monkeypatch):
    SESSION.start(CLERK, {"sys.users.view"})
    w = make_window(qapp, monkeypatch, factories={"roles": lambda: Screen("المجموعات")})
    assert w.open_screen("roles") is None
    assert w.infos[-1] == "ليس لديك صلاحية لفتح هذه الشاشة"
    assert "roles" not in w.open_windows
    w._quitting = True
    w.close()


def test_open_screen_with_server_down_shows_the_connection_error(qapp, monkeypatch):
    """السيرفر واقع: الشاشة مابتتفتحش، والرسالة بتقول الاتصال مش «ليس لديك صلاحية»."""
    import psycopg

    from app.services.permission_service import PermissionService
    from app.ui.common import messages

    def down(*_a, **_k):
        raise psycopg.OperationalError("connection is lost")

    SESSION.start(CLERK, {"sys.roles.view"})
    errors = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: errors.append(exc))
    w = make_window(qapp, monkeypatch, factories={"roles": lambda: Screen("المجموعات")})
    monkeypatch.setattr(PermissionService, "require", down)
    before = list(w.infos)
    assert w.open_screen("roles") is None and "roles" not in w.open_windows
    assert w.infos == before and [type(e) for e in errors] == [psycopg.OperationalError]
    w._quitting = True
    w.close()


def test_pending_close_message_is_cancelled_when_window_is_deleted(qapp, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent

    SESSION.start(ADMIN, set())
    window = make_window(qapp, monkeypatch)
    infos = window.infos
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    assert not infos


def test_close_button_is_blocked_and_logout_checks_editing(qapp, monkeypatch):
    SESSION.start(ADMIN, set())
    quit_calls = []
    monkeypatch.setattr(QApplication, "quit", lambda *a: quit_calls.append(1))
    w = make_window(qapp, monkeypatch, factories={"users": lambda: Screen(mode="edit")})
    w.show()
    w.close()                                      # ✕ / Alt+F4 ← ممنوع
    qapp.processEvents()
    assert w.isVisible()
    assert "تسجيل الخروج" in w.infos[-1]

    w.open_screen("users")
    assert w.request_logout() is False             # فيه شاشة في «تعديل»
    assert "المستخدمين" in w.infos[-1] and w.auth_service.logged_out == 0

    w.open_windows["users"].mode = "view"
    monkeypatch.setattr(w, "confirm_logout", lambda: False)
    assert w.request_logout() is False             # قال «لا»
    monkeypatch.setattr(w, "confirm_logout", lambda: True)
    assert w.request_logout() is True
    assert w.auth_service.logged_out == 1 and w.infos[-1] == "تم تسجيل الخروج بنجاح"
    assert not w.isVisible() and quit_calls == [1]


def test_remote_revocation_before_open(qapp, monkeypatch):
    from unittest.mock import Mock

    SESSION.start(ADMIN, set(), 42, load_authorization=Mock(return_value=None))
    window = make_window(qapp, monkeypatch)
    assert window.open_screen("users") is None
    assert window.infos and not SESSION.is_authenticated
    window.deleteLater()
