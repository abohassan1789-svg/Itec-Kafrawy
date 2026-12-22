"""خانة الطرف من غير قايمة منسدلة: التحميل وقت البحث بس · Enter · نافذة البحث · الموقوف · الأخطاء."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.ui.common.party_edit import PartyEdit

ROWS = [
    {"id": 10, "code": "0", "name_ar": "عميل نقدي", "is_active": True},
    {"id": 11, "code": "214", "name_ar": "احمد الوهمي", "is_active": True, "tax_reg_no": "1"},
    {"id": 12, "code": "245", "name_ar": "احمد  تجريبي", "is_active": True},
    {"id": 13, "code": "300", "name_ar": "احمد القديم", "is_active": False},
]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class Source:
    def __init__(self):
        self.calls, self.rows, self.error = [], list(ROWS), None

    def __call__(self, party_id):
        self.calls.append(party_id)
        if self.error:
            raise self.error
        return [r for r in self.rows if party_id in (None, r["id"])]


@pytest.fixture()
def source():
    return Source()


@pytest.fixture()
def dialogs(monkeypatch):
    """نافذة البحث من غير ما تفتح: ``dialogs.pick`` = اللي هيتختار (None = اتقفلت)."""
    import app.ui.dialogs.lookup_dialog as mod

    class Log(list):
        pick = None

    log = Log()

    def run(self):
        log.append((self.search.text(), [r["id"] for r in self.table.rows]))
        self.selected_id = log.pick
        return int(log.pick is not None)

    monkeypatch.setattr(mod.LookupDialog, "exec", run)
    return log


def enter(edit, text):
    edit.setText(text)
    QTest.keyClick(edit, Qt.Key_Return)


def test_no_loading_until_search(qapp, source):
    edit = PartyEdit("العميل", source)
    changes = []
    edit.value_changed.connect(changes.append)
    assert source.calls == [] and edit.completer() is None and edit.currentData() is None
    edit.set_value(11)
    assert source.calls == [11] and edit.text() == "214 — احمد الوهمي" and edit.row()["tax_reg_no"] == "1"
    edit.editingFinished.emit()
    assert source.calls == [11] and changes == [11]


def test_enter_code_name_and_window(qapp, source, dialogs):
    edit = PartyEdit("العميل", source)
    enter(edit, "214")
    assert edit.currentData() == 11 and not dialogs
    enter(edit, "احمد تجريبي")                                   # مطابق واحد (والمسافة الزيادة في الاسم مابتفرقش)
    assert edit.currentData() == 12 and not dialogs
    dialogs.pick = 11
    enter(edit, "احمد")                                        # أكتر من واحد ← النافذة متفلترة من غير الموقوف
    assert dialogs == [("احمد", [11, 12])] and edit.currentData() == 11
    enter(edit, "214 — احمد الوهمي")                           # على المختار ← مفيش بحث
    assert len(dialogs) == 1


def test_cancelled_window_keeps_nothing(qapp, source, dialogs):
    edit = PartyEdit("العميل", source)
    edit.set_value(11)
    changes = []
    edit.value_changed.connect(changes.append)
    enter(edit, "احمد")
    assert dialogs and edit.currentData() is None and changes == [None] and "#DC2626" in edit.styleSheet()
    edit.set_value(12)
    edit.open_search()                                         # 🔍 على مختار واتقفلت ← المختار بيفضل
    assert dialogs[-1] == ("", [10, 11, 12]) and edit.currentData() == 12


def test_leaving_field_never_opens_window(qapp, source, dialogs):
    edit = PartyEdit("العميل", source)
    for text, expected in (("احمد", None), ("الوهمي", 11), ("مش موجود", None), ("", None)):
        edit.setText(text)
        edit.editingFinished.emit()
        assert edit.currentData() == expected, text
    assert not dialogs


def test_inactive_shown_on_document_only(qapp, source, dialogs):
    edit = PartyEdit("العميل", source)
    edit.set_party(13)
    assert edit.currentData() == 13 and edit.text().endswith("(موقوف)")
    edit.set_value(None)
    edit.set_value(13)
    assert edit.currentData() is None
    enter(edit, "300")
    assert edit.currentData() is None
    report = PartyEdit("العميل", source, extras=[(0, "👥 كل العملاء")], include_inactive=True)
    report.set_value(13)
    assert report.currentData() == 13


def test_row_given_costs_no_query(qapp, source):
    edit = PartyEdit("العميل", source)
    edit.set_party(11, {"code": "214", "name_ar": "احمد الوهمي", "is_active": True})
    assert edit.currentData() == 11 and source.calls == []


def test_new_party_found_without_refresh(qapp, source, dialogs):
    edit = PartyEdit("العميل", source)
    enter(edit, "999")
    assert edit.currentData() is None
    source.rows.append({"id": 20, "code": "999", "name_ar": "جديد", "is_active": True})
    enter(edit, "999")
    assert edit.currentData() == 20


def test_all_option_and_cash_code(qapp, source, dialogs):
    edit = PartyEdit("العميل", source, extras=[(0, "👥 كل العملاء")])
    assert edit.currentData() == 0 and edit.text() == "👥 كل العملاء" and edit.row() is None
    enter(edit, "0")
    assert edit.currentData() == 10                            # كود «عميل نقدي» مش «الكل»
    dialogs.pick = 0
    edit.open_search()
    assert dialogs[-1][1] == [0, 10, 11, 12] and edit.currentData() == 0 and edit.text() == "👥 كل العملاء"


def test_reload(qapp, source):
    """«تحديث» في التقارير: بيانات المختار من جديد، ولو اتمسح يرجع لـ «الكل»."""
    edit = PartyEdit("العميل", source, extras=[(0, "👥 كل العملاء")], include_inactive=True)
    changes = []
    edit.value_changed.connect(changes.append)
    edit.reload()
    assert edit.currentData() == 0 and source.calls == []
    edit.set_party(11)
    source.rows[1] = {**source.rows[1], "name_ar": "اسم جديد", "is_active": False}
    edit.reload()
    assert edit.currentData() == 11 and edit.text() == "214 — اسم جديد (موقوف)"
    del source.rows[1]
    edit.reload()
    assert edit.currentData() == 0 and changes == []


def test_database_error(qapp, source, dialogs, monkeypatch):
    from app.ui.common import messages

    shown = []
    monkeypatch.setattr(messages, "show_error", lambda _p, title, exc: shown.append(title))
    edit = PartyEdit("العميل", source)
    source.error = RuntimeError("down")
    enter(edit, "214")
    edit.open_search()
    assert shown == ["تعذّر تحميل العملاء"] * 2 and not dialogs and edit.currentData() is None


def test_fixed_items_and_back(qapp, source, dialogs):
    edit = PartyEdit("الطرف", source)
    edit.set_items([(5, "P1", "P1 — شريك")], 5)
    assert edit.currentData() == 5 and edit.completer() is not None
    edit.open_search()
    assert not dialogs and source.calls == []
    edit.set_source(source, "العملاء")
    assert edit.currentData() is None and edit.completer() is None


def test_disabled_and_buttons(qapp, source, dialogs):
    edit = PartyEdit("العميل", source)
    edit.add_search_icon()
    button = edit.search_button()
    edit.setEnabled(False)
    button.click()
    assert not dialogs
    edit.setEnabled(True)
    button.click()
    edit.actions()[-1].trigger()
    assert len(dialogs) == 2


def test_enter_elsewhere_in_dialog_does_not_search(qapp, source, dialogs):
    from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit

    dialog = QDialog()
    row = QHBoxLayout(dialog)
    edit, other = PartyEdit("العميل", source), QLineEdit()
    for w in (edit, edit.search_button(), other):
        row.addWidget(w)
    dialog.show()
    QTest.keyClick(other, Qt.Key_Return)
    assert not dialogs and source.calls == []
    dialog.close()


def test_account_party_cell(qapp, source, dialogs):
    """خلية الطرف في سطر قيد: حساب رقابة ← بحث · حساب شريك ← الشريك لوحده · غيره ← فاضية ومن غير 🔍."""
    from app.ui.common.party_edit import account_party

    kinds = []

    def parties(kind, party_id=None):
        kinds.append(kind)
        return source(party_id)

    edit = PartyEdit("")
    edit.add_search_icon()
    icon = edit.actions()[-1]
    assert not account_party(edit, None, parties, "مالوش طرف")
    assert edit.placeholderText() == "مالوش طرف" and not icon.isVisible()
    assert account_party(edit, {"party_kind": "supplier"}, parties, "")
    assert edit.placeholderText().startswith("المورد *") and icon.isVisible() and kinds == []
    enter(edit, "214")
    assert edit.currentData() == 11 and kinds == ["supplier"]
    owner = {"party_kind": "partner", "owner_partner_id": 5, "owner_partner_code": "P1", "owner_partner_name": "شريك"}
    assert account_party(edit, owner, parties, "")
    assert edit.currentData() == 5 and edit.text() == "P1 — شريك" and not icon.isVisible() and kinds == ["supplier"]
    line = {"customer_id": 13, "party_code": "300", "party_name": "احمد القديم", "party_active": False}
    account_party(edit, {"party_kind": "customer"}, parties, "", line)      # سطر محفوظ ← من غير استعلام
    assert edit.currentData() == 13 and edit.text() == "300 — احمد القديم (موقوف)" and kinds == ["supplier"]
