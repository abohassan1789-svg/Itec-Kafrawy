"""خانات التاريخ في البرنامج كله: اليوم الأول (dd/MM/yyyy) والبرنامج RTL، واللي بيتكتب هو اللي بيتسجّل."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDateEdit, QLineEdit, QTableView, QVBoxLayout, QWidget

from app.database import db as db_module
from app.database import migrator
from app.security.session import SESSION
from app.ui.common.date_edit import DateEdit
from app.ui.screen_registry import SCREEN_FACTORIES

APP = Path(__file__).resolve().parents[1] / "app"
RAW = {"QDateEdit", "QDateTimeEdit"}
FORMATS = {"dd/MM/yyyy", "MM/yyyy", "MMMM yyyy"}


@pytest.fixture()
def rtl():
    """زي البرنامج الحقيقي (RTL) — وبيرجع زي ما كان بعد الاختبار."""
    app = QApplication.instance() or QApplication([])
    before = app.layoutDirection()
    app.setLayoutDirection(Qt.RightToLeft)
    yield app
    app.setLayoutDirection(before)


@pytest.fixture()
def field(rtl):
    """خانة تاريخ وبعدها خانة تانية (عشان Tab ينقل)."""
    opened = []

    def build(start=QDate(2026, 12, 23), fmt="dd/MM/yyyy", tracking=True, cls=DateEdit):
        window = QWidget()
        layout = QVBoxLayout(window)
        edit = cls(start)
        edit.setLayoutDirection(Qt.LeftToRight)
        edit.setDisplayFormat(fmt)
        edit.setCalendarPopup(True)
        edit.setKeyboardTracking(tracking)
        layout.addWidget(edit)
        layout.addWidget(QLineEdit())
        window.show()
        window.activateWindow()
        edit.setFocus(Qt.TabFocusReason)
        rtl.processEvents()
        opened.append(window)
        return edit

    yield build
    for window in opened:
        window.close()


def typed(edit, keys, leave=True):
    for key in keys:
        QTest.keyClick(edit, key)
    if leave:
        QTest.keyClick(edit, Qt.Key_Tab)
    return edit.date().toString("yyyy-MM-dd")


def test_day_comes_first_whatever_the_order_of_the_calls(rtl):
    edit = DateEdit(QDate(2026, 11, 5))
    edit.setDisplayFormat("dd/MM/yyyy")
    edit.setLayoutDirection(Qt.LeftToRight)
    assert (edit.displayFormat(), edit.text()) == ("dd/MM/yyyy", "05/11/2026")


@pytest.mark.parametrize("tracking", [True, False])
@pytest.mark.parametrize("keys, expected", [
    ("05112026", "2026-11-05"), ("05/11/2026", "2026-11-05"), ("5/11/2026", "2026-11-05"),
    ("5/1/2026", "2026-01-05"), ("4/3/2026", "2026-03-04"), ("25/11/2026", "2026-11-25"),
    ("05/11", "2026-11-05"), ("5/11", "2026-11-05"), ("05", "2026-12-05"),
])
def test_what_you_type_is_what_is_saved(field, keys, expected, tracking):
    assert typed(field(tracking=tracking), keys) == expected


@pytest.mark.parametrize("tracking", [True, False])
@pytest.mark.parametrize("keys, expected", [
    ("31012026", "2026-01-31"), ("31/01/2026", "2026-01-31"), ("31/1/2026", "2026-01-31"),
    ("30/11/2025", "2025-11-30"), ("29/02/2024", "2024-02-29"),
])
def test_the_month_already_shown_does_not_limit_the_day(field, keys, expected, tracking):
    """الخانة واقفة على فبراير: Qt كان بيرفض 31 من غير رسالة ويسجّل تاريخ تاني."""
    assert typed(field(start=QDate(2026, 2, 15), tracking=tracking), keys) == expected


def test_a_date_outside_the_allowed_range_is_not_forced(field):
    edit = field()
    edit.setMaximumDate(QDate(2026, 12, 31))
    typed(edit, "05/11/2027")
    assert edit.date() <= QDate(2026, 12, 31)


@pytest.mark.parametrize("tracking", [True, False])
@pytest.mark.parametrize("keys", ["31/02/2026", "29022025", "29/2/2026", "31/04/2026", "00/12/2026", "15/13/2026"])
def test_an_impossible_date_is_not_saved_as_another_month(field, keys, tracking):
    from app.services.errors import BusinessError
    edit = field(start=QDate(2026, 1, 15), tracking=tracking)
    seen, errors = [], []
    edit.dateChanged.connect(seen.append)
    edit.rejectedDate.connect(errors.append)
    assert typed(edit, keys) == "2026-01-15"
    assert not seen and len(errors) == 1 and keys in edit.toolTip()
    with pytest.raises(BusinessError):
        edit.require_valid()
    edit.setFocus()
    edit.setCurrentSection(QDateEdit.DaySection)
    assert typed(edit, "29/02/2024") == "2024-02-29"
    edit.require_valid()
    assert seen == [QDate(2024, 2, 29)]


@pytest.mark.parametrize("keys", ["112025", "11/2025"])
def test_month_and_year_field(field, keys):
    edit = field(fmt="MM/yyyy")
    typed(edit, keys)
    assert edit.text() == "11/2025"


@pytest.mark.parametrize("keys", [
    (Qt.Key_Up,), (Qt.Key_Right, Qt.Key_Right, Qt.Key_Down), (Qt.Key_Right, Qt.Key_Right, Qt.Key_Left, Qt.Key_Up),
    (Qt.Key_Slash, Qt.Key_Up), (Qt.Key_Slash, Qt.Key_Slash, Qt.Key_Down), (Qt.Key_End, Qt.Key_Down),
    (Qt.Key_0, Qt.Key_5, Qt.Key_Up), (Qt.Key_0, Qt.Key_5, Qt.Key_Backspace), (Qt.Key_PageUp,),
])
def test_other_keys_behave_like_the_original_field(field, keys):
    """الأسهم والتنقّل بين الأجزاء والمسح: نفس خانة Qt بالظبط."""
    states = []
    for cls in (QDateEdit, DateEdit):
        edit = field(cls=cls)
        for key in keys:
            QTest.keyClick(edit, key)
        states.append((edit.text(), edit.date(), edit.currentSection()))
    assert states[0] == states[1]


def test_retyping_after_a_full_date(field):
    edit = field()
    typed(edit, "05/11/2026", leave=False)
    edit.setCurrentSection(QDateEdit.DaySection)
    assert typed(edit, "07/08/2025") == "2025-08-07"


def test_one_signal_with_the_final_date_when_tracking_is_off(field):
    edit = field(tracking=False)
    seen = []
    edit.dateChanged.connect(lambda d: seen.append(d.toString("yyyy-MM-dd")))
    typed(edit, "05/11/2026")
    assert seen == ["2026-11-05"]


def test_every_date_field_uses_the_shared_one():
    """الشاشات والنوافذ المنبثقة: ``QDateEdit`` العادية بتتقلب في البرنامج الـ RTL — استعمل ``DateEdit``."""
    wrong = [str(path.relative_to(APP)) for path in sorted(APP.rglob("*.py")) if path.name != "date_edit.py"
             for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if getattr(node, "attr", None) in RAW
             or isinstance(node, ast.ImportFrom) and any(name.name in RAW for name in node.names)]
    assert wrong == []


def test_every_screen_shows_the_day_first(temp_db, rtl, monkeypatch):
    """كل شاشات البرنامج مفتوحة RTL — أي شاشة جديدة بتدخل هنا لوحدها."""
    from app.services.auth_service import AuthService
    migrator.migrate(temp_db)
    AuthService(temp_db).seed_admin()
    monkeypatch.setattr(db_module, "_default", temp_db)
    admin = temp_db.fetch_value("SELECT id FROM sec.app_users ORDER BY id LIMIT 1")
    SESSION.start({"id": admin, "username": "admin", "is_admin": True, "full_access": True}, set())
    wrong, fields = [], 0
    try:
        for key, factory in SCREEN_FACTORIES.items():
            screen = factory()
            for edit in screen.findChildren(QDateEdit):
                fields += 1
                if edit.displayFormat() not in FORMATS:
                    wrong.append((key, edit.displayFormat()))
            screen.close()
            screen.deleteLater()
    finally:
        SESSION.clear()
    assert wrong == []
    assert fields > 80                                                    # الشاشات اتفتحت فعلاً بخاناتها


def test_bug01_paste_nullable(field, rtl):
    edit = field()
    empty = QDate(1900, 1, 1)
    edit.setMinimumDate(empty)
    edit.setSpecialValueText("بدون تاريخ")
    edit.setDate(empty)
    events = []
    edit.dateChanged.connect(events.append)
    rtl.clipboard().setText("29/02/2025")
    QTest.keyClick(edit, Qt.Key_V, Qt.ControlModifier)
    assert edit.date_error and edit.date() == empty and events == []
    rtl.clipboard().setText("29/02/2024")
    QTest.keyClick(edit, Qt.Key_V, Qt.ControlModifier)
    assert not edit.date_error and events == [QDate(2024, 2, 29)]
    edit.setDate(empty)
    assert edit.text() == "بدون تاريخ"


def open_calendar(edit):
    """دوسة حقيقية على سهم الخانة (يمين أو شمال حسب الشكل) ← جدول أيام النتيجة."""
    for x in (edit.width() - 8, 8):
        QTest.mouseClick(edit, Qt.LeftButton, Qt.NoModifier, QPoint(x, edit.height() // 2))
        if edit.calendarWidget().isVisible():
            return edit.calendarWidget().findChild(QTableView, "qt_calendar_calendarview")
    raise AssertionError("النتيجة مافتحتش")


def click_day(view, day):
    model = view.model()
    cells = [model.index(r, c) for r in range(1, model.rowCount()) for c in range(model.columnCount())]
    first = next(n for n, i in enumerate(cells) if str(i.data()) == "1")                  # أيام الشهر اللي قبله بتتساب
    index = next(i for i in cells[first:] if str(i.data()) == str(day))
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, view.visualRect(index).center())


@pytest.mark.parametrize("pick, error, signals", [
    (lambda view: click_day(view, 15), False, ["2026-01-15"]),                              # نفس التاريخ الظاهر
    (lambda view: QTest.keyClick(view, Qt.Key_Return), False, ["2026-01-15"]),
    (lambda view: click_day(view, 20), False, ["2026-01-20"]),
    (lambda view: QTest.keyClick(view, Qt.Key_Escape), True, []),                           # قفلها من غير اختيار
])
def test_picking_from_the_calendar_clears_a_rejected_date(field, pick, error, signals):
    edit = field(start=QDate(2026, 1, 15))
    seen = []
    edit.dateChanged.connect(lambda d: seen.append(d.toString("yyyy-MM-dd")))
    for _ in range(2):                                                                      # وتاني مرة كمان
        edit.setDate(QDate(2026, 1, 15))
        edit.setCurrentSection(QDateEdit.DaySection)
        typed(edit, "31/02/2026", leave=False)
        assert edit.date_error
        seen.clear()
        pick(open_calendar(edit))
        assert not edit.calendarWidget().isVisible()
        assert (bool(edit.date_error), "#fee2e2" in edit.lineEdit().styleSheet(), seen) == (error, error, signals)
