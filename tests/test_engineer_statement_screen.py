"""شاشة «كشف حساب مهندسي المبيعات» (12ب، المرحلة 11 — النموذج 1): الكروت · صف رصيد أول المدة · الإجمالي الثابت · الملخص ·
اختيار مهندس · التفاصيل وفتح المستند · الإكسل · الصلاحيات · كل الكلام بالفصحى."""
from __future__ import annotations

import datetime as dt
import re

import pytest
from openpyxl import load_workbook
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QLabel, QPushButton

from app.security.session import SESSION
from app.services.user_prefs_service import UserPrefsService
from app.ui.screens import engineer_statement_screen as ui
from tests.test_engineer_commissions import D, JAN, env, job, qapp  # noqa: F401
from tests.test_engineer_commissions_report import moved  # noqa: F401
from tests.test_engineer_commissions_screen import shown  # noqa: F401
from tests.test_engineer_statement import books, opening, statements  # noqa: F401
from tests.test_sales_engineers import engineer

TODAY = D(2026, 3, 15)
SLANG = re.compile(r"(?<!\w)(مفيش|دوس|اللي|لحد|زي|بس|كام|اتسدد|لوحده|جوه|ده|دي|عشان|اختار|تشوف|بيتحفظ|القايمة|لسه|مش|إكسل زي)(?!\w)")


def plain(text):
    return text.replace("⁦", "").replace("⁩", "")


@pytest.fixture()
def make(books, shown):  # noqa: F811
    opened = []

    def build(**extra):
        screen = ui.EngineerStatementScreen(statements(books["db"]), today=TODAY, **extra)
        opened.append(screen)
        return screen

    yield build
    for screen in opened:
        screen.close()


def cell(screen, row, key):
    return plain(screen.table.item(row, screen.column_keys().index(key)).text())


def cards(screen):
    return {k: (screen.card_titles[k].text(), plain(v.text()), plain(screen.notes[k].text())) for k, v in screen.cards.items()}


def headings(screen):
    return screen.table.horizontalHeaderItem(screen.column_keys().index("balance")).text(), screen.table.parentWidget().title()


def totals(screen):
    return {k: plain(screen.totals.item(0, i).text()) for i, k in enumerate(screen.column_keys())
            if screen.totals.item(0, i) and screen.totals.item(0, i).text()}


def choose(screen, engineer_id):
    screen.engineer_edit._pick(engineer_id, screen.service.engineers(engineer_id)[0])


def test_opens_on_everyone_and_the_last_two_months(make):
    s = make()
    assert s.filters() == dict(date_from=D(2026, 2, 1), date_to=D(2026, 3, 31), engineer_id=None)
    assert s.engineer_edit.text() == "جميع المهندسين" and s.windowTitle().endswith("كشف حساب مهندسي المبيعات")
    assert (s.from_edit.text(), s.to_edit.text()) == ("01/02/2026", "31/03/2026")
    assert [b.text() for b in s.period_buttons.buttons() if b.isChecked()] == ["آخر شهرين"]
    assert [t for i, (_k, t) in enumerate(s.COLUMNS) if not s.table.isColumnHidden(i)] == [
        "التاريخ", "المهندس", "النوع", "رقم المستند", "البيان", "المستحق", "المسدد", "الرصيد"]
    assert headings(s) == ("الرصيد الإجمالي", "جميع المهندسين  •  بالجنيه")
    assert s.table.rowCount() == 6 and s.info.isHidden()


def test_opening_row_then_movements_then_fixed_total(make):
    s = make()
    s._set_period("month")
    assert cell(s, 0, "entry_date") == "رصيد أول المدة (قبل 01/03/2026)" and cell(s, 0, "balance") == "9,000.00"
    assert s.table.columnSpan(0, 0) == s.MONEY_START
    assert [cell(s, i, "balance") for i in range(1, 4)] == ["13,000.00", "11,500.00", "9,500.00"]
    assert totals(s) == {"entry_date": "الإجمالي (3 حركات)", "due": "2,500.00", "paid": "2,000.00", "balance": "9,500.00"}


def test_cards_and_summary(make, books):
    s = make()
    assert cards(s) == {"opening": ("رصيد أول المدة", "0.00", "قبل 01/02/2026"),
                        "due": ("المستحق خلال الفترة", "17,500.00", "بعد خصم 1,500.00"),
                        "paid": ("المسدد خلال الفترة", "8,000.00", "حركتان"),
                        "balance": ("المتبقي لهم", "9,500.00", "حتى 31/03/2026")}
    grid = [[plain(s.summary.item(r, c).text()) for c in range(3)] for r in range(s.summary.rowCount())]
    assert grid == [["نسب أوامر التوريد", "2", "19,000.00"], ["خصومات النسب", "1", "-1,500.00"], ["سداد نقدي", "1", "6,000.00"],
                    ["سداد بنكي", "1", "2,000.00"]]


def test_choosing_an_engineer(make, books):
    s = make()
    choose(s, books["eng"])
    assert s.table.isColumnHidden(s.column_keys().index("engineer")) and not s.info.isHidden()
    text = plain(re.sub("<[^>]+>", "", s.info.text()))
    assert "أحمد علي" in text and "ENG-001" in text and "عدد أوامر التوريد ذات النسب: 1" in text
    assert cards(s)["balance"][:2] == ("المتبقي له", "5,500.00") and headings(s) == ("الرصيد", "أحمد علي  •  بالجنيه")
    s.reset()
    assert headings(s) == ("الرصيد الإجمالي", "جميع المهندسين  •  بالجنيه")
    assert not s.table.isColumnHidden(s.column_keys().index("engineer")) and s.info.isHidden() and s.table.rowCount() == 6


def test_owing_engineer(make, books):
    s = make()
    choose(s, opening(books["db"], "عليه رصيد", 300, "dr"))
    assert cards(s)["balance"][:2] == ("المستحق عليه", "300.00")
    assert cell(s, 0, "balance") == "300.00 عليه" and s.table.rowCount() == 1
    s._set_period("year")                                                 # قيد الرصيد الافتتاحي جوه الفترة
    assert cards(s)["opening"][2] == "شامل الرصيد الافتتاحي" and cell(s, 0, "entry_date") == "رصيد أول المدة"
    assert "لا توجد حركات" in s.count_label.text()


def test_unknown_name_does_not_show_everyone(make):
    s = make()
    s.engineer_edit.setText("اسم غير مسجل")
    s.engineer_edit.resolve()
    assert s.result is None and s.table.rowCount() == 0 and "اختر المهندس" in s.count_label.text()
    s._set_period("year")
    assert s.result is None
    s.reset()
    assert s.table.rowCount() == 6


def test_periods(make):
    s = make()
    found = {}
    for button in s.period_buttons.buttons():
        button.click()
        found[button.text()] = (s.filters()["date_from"], s.filters()["date_to"])
        assert [b.text() for b in s.period_buttons.buttons() if b.isChecked()] == [button.text()]
    assert found == {"الشهر الحالي": (D(2026, 3, 1), D(2026, 3, 31)), "آخر شهرين": (D(2026, 2, 1), D(2026, 3, 31)),
                     "آخر ثلاثة أشهر": (D(2026, 1, 1), D(2026, 3, 31)), "السنة كاملة": (D(2026, 1, 1), D(2026, 12, 31))}
    s.from_edit.setDate(ui._qdate(D(2027, 5, 1)))
    assert s.table.rowCount() == 0 and "يجب أن يسبق" in s.count_label.text()


def test_ledger_check(make, books, monkeypatch):
    s = make()
    text = plain(s.check.text())
    assert "0.00 + 17,500.00 − 8,000.00 = 9,500.00" in text and "مطابق للرصيد في دفتر الأستاذ ✔" in text
    choose(s, books["eng"])
    assert "✔" in s.check.text() and not s.check.isHidden()
    monkeypatch.setattr(s.service.repository, "ledger", lambda *_a: 1)
    s.run()
    assert "⚠" in s.check.text() and "1.00" in s.check.text() and "✔" not in s.check.text()


def test_details_and_opening_the_document(make, books):
    opened, loaded = [], []

    class Window:
        def load(self, record_id):
            loaded.append(record_id)
            return True

    s = make(opener=lambda key: opened.append(key) or Window())
    row = s.table.rows[4]
    dialog = s.make_detail(row)
    assert [b.text() for b in dialog.findChildren(QPushButton)] == ["فتح المستند", "إغلاق"]
    assert "EC-2026-00002" in dialog.windowTitle() and "فخُصم 1,500.00" in plain(" ".join(x.text() for x in dialog.lines))
    dialog.open_button.click()
    s.open_row(s.table.rows[2])
    s.open_row({"kind": "manual", "source_type": "manual", "entry_id": 77})
    assert opened == ["engineer_commissions", "engineer_payments", "journal_entries"]
    assert loaded == [row["source_id"], s.table.rows[2]["source_id"], 77]
    s._details(0, 0)                                                      # صف رصيد أول المدة مالوش تفاصيل


def test_excel(make, books, shown, tmp_path, monkeypatch):  # noqa: F811
    s = make()
    path = tmp_path / "x.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    s._set_period("month")
    s.export_excel()
    rows = [[c.value for c in r] for r in load_workbook(path).active.iter_rows()]
    assert rows[0][:8] == ["التاريخ", "المهندس", "النوع", "رقم المستند", "البيان", "المستحق", "المسدد", "الرصيد"]
    assert rows[1][4] == "رصيد أول المدة" and rows[1][7] == 9000
    assert rows[2][0] == dt.datetime(2026, 3, 5) and rows[2][2:4] == ["نسبة أمر توريد", "EC-2026-00002"]
    assert rows[3][5:8] == [-1500, None, 11500] and rows[5][5:8] == [2500, 2000, 9500] and rows[5][0] == "الإجمالي"
    tail = " ".join(str(v) for r in rows[6:] for v in r if v is not None)
    assert "جميع المهندسين" in tail and "الحركات المرحّلة فقط" in tail
    assert shown and "تم" in shown[-1]


def test_pages_carry_the_balance(make, monkeypatch):
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    s = make()
    assert s.table.rowCount() == 3 and "صفحة 1 من 3" in s.count_label.text()
    s._page(1)
    assert cell(s, 0, "entry_date") == "رصيد منقول من الصفحة السابقة" and cell(s, 0, "balance") == "9,000.00"
    assert s.table.rowCount() == 3 and totals(s)["balance"] == "9,500.00"


def test_columns_stay_aligned_and_choice_is_kept(make, books):
    prefs = UserPrefsService(books["db"])
    s = make(prefs=prefs)
    s.show()
    for width in (1366, 1900, 1100):
        s.resize(width, 700)
        QTest.qWait(30)
        assert [s.totals.columnWidth(i) for i in range(8)] == [s.table.columnWidth(i) for i in range(8)], width
        assert sum(s.table.columnWidth(i) for i in range(8)) >= s.table.viewport().width(), width          # من غير فراغ جنب الجدول
        assert s.table.columnWidth(0) < s.table.columnWidth(4), width        # كلام رصيد أول المدة ممدود، مابيعرّضش عمود التاريخ
    s.set_column_visible("number", False)
    assert "number" not in make(prefs=prefs).visible_keys


def test_permissions(make):
    s = make()
    try:
        SESSION.start({"id": 1, "username": "x", "is_admin": False}, {"rep.engineer_statement.view"})
        s.run()
        assert s.result is None  # a replaced login cannot reuse the earlier screen
        s = make()
        assert s.table.rowCount() == 6 and not s.export_button.isEnabled()
        SESSION.start({"id": 1, "username": "x", "is_admin": False}, set())
        s.refresh_list()
        assert s.table.rowCount() == 0 and s.result is None and s.summary.rowCount() == 0 and s.info.isHidden()
    finally:
        SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())


def test_deleted_engineer_is_a_message(make, books, shown):  # noqa: F811
    s, idle = make(), engineer(books["db"], "مؤقت")
    choose(s, idle)
    books["db"].execute("DELETE FROM party.sales_engineers WHERE id = %s", [idle])
    s.run()
    assert "غير موجود" in shown[-1] and s.table.rowCount() == 0


def test_every_word_on_the_screen_is_formal(make, books):
    """طلب المستخدم 2026-12-23: كلام الشاشة بالعربية الفصحى."""
    s = make()
    choose(s, books["eng"])
    words = [w.text() for kind in (QLabel, QPushButton) for w in s.findChildren(kind)]
    words += [w.toolTip() for w in s.findChildren(QPushButton)] + [s.table.toolTip(), s.engineer_edit.placeholderText()]
    words += [a.text() for a in s.column_actions.values()] + [t for _k, t in s.COLUMNS]
    assert not [w for w in words if SLANG.search(w)]


def test_bug01_invalid_filter_never_runs(make, monkeypatch):
    s = make()
    calls = []
    original = s.service.report
    monkeypatch.setattr(s.service, "report", lambda **kw: calls.append(kw) or original(**kw))
    edit = s.from_edit
    edit.setCurrentSection(edit.Section.DaySection)
    QTest.keyClicks(edit, "29/02/2025")
    s.run()
    assert not calls and s.result is None and "29/02/2025" in s.count_label.text()
    assert not s.export_button.isEnabled() and not s.print_button.isEnabled()
    edit.setCurrentSection(edit.Section.DaySection)
    QTest.keyClicks(edit, "29/02/2024")
    assert [r["date_from"] for r in calls] == [dt.date(2024, 2, 29)]
    assert s.result["date_from"] == edit.date().toPython()
