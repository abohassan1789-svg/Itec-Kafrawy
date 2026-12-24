"""شاشة تقرير «صرف نسب مهندسين المبيعات» (12ب، المرحلة 10 — النموذج 1 بتعديل المستخدم): الكروت الأربعة · الأعمدة ·
الفلاتر · الإجمالي الثابت · التوضيح · فتح الحركة · الإكسل · الصلاحيات."""
from __future__ import annotations

import datetime as dt

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog

from app.security.session import SESSION
from app.services.user_prefs_service import UserPrefsService
from app.ui.screens import engineer_commissions_report_screen as ui
from tests.test_commission_in_profit import manual
from tests.test_engineer_commission_posting import paid
from tests.test_engineer_commissions import (  # noqa: F401
    D, FEB, JAN, cost, env, job, order, qapp, sale,
)
from tests.test_engineer_commissions_report import moved, reports, run  # noqa: F401
from tests.test_engineer_commissions_screen import shown  # noqa: F401
from tests.test_engineer_payments import pay
from tests.test_sales_engineers import engineer

TODAY = D(2026, 3, 15)


def plain(text):
    return text.replace("⁦", "").replace("⁩", "")


@pytest.fixture()
def make(moved, shown):  # noqa: F811
    opened = []

    def build(**extra):
        screen = ui.EngineerCommissionsReportScreen(reports(moved["db"]), today=TODAY, **extra)
        opened.append(screen)
        return screen

    yield build
    for screen in opened:
        screen.close()


def cell(screen, row, key):
    return plain(screen.table.item(row, screen.column_keys().index(key)).text())


def totals(screen):
    return {k: plain(screen.totals.item(0, i).text()) for i, k in enumerate(screen.column_keys())
            if screen.totals.item(0, i) and screen.totals.item(0, i).text()}


def test_opens_on_everyone_and_the_last_two_months(make, moved):
    s = make()
    assert s.filters() == dict(date_from=D(2026, 2, 1), date_to=D(2026, 3, 31), engineer_id=None, project_id=None)
    assert (s.engineer_edit.text(), s.order_edit.text()) == ("كل المهندسين", "كل أوامر التوريد")
    assert s.table.rowCount() == 3
    assert not any(b.isHidden() for b in (s.engineer_find, s.order_find))


def test_cards_are_the_four_he_asked_for(make):
    s = make()
    assert [(k, s.card_titles[k].text(), s.cards[k].text()) for k in s.cards] == [
        ("revenue", "إجمالي الإيرادات", "700,000.00"), ("cost", "إجمالي التكاليف", "530,000.00"),
        ("profit", "إجمالي الربح", "170,000.00"), ("value", "إجمالي قيمة النسب", "17,500.00")]
    assert (s.notes["profit"].text(), plain(s.notes["value"].text())) == ("قبل قيمة النسب", "بعد خصم 1,500.00")


def test_columns_and_cells(make, moved):
    pay(moved["db"], moved["eng"], 20000)
    s = make()
    shown_titles = [t for i, (_k, t) in enumerate(s.COLUMNS) if not s.table.isColumnHidden(i)]
    assert shown_titles == ["الحركة", "المهندس", "أمر التوريد", "عن فترة", "إيراد المبيعات", "التكلفة", "ربح الفترة", "النسبة",
                            "القيمة", "المسدد"]
    assert not any("الباقي" in t for _k, t in s.COLUMNS)
    assert [cell(s, 0, k) for k in ("number", "engineer", "order", "period", "revenue", "cost", "profit", "rate", "value", "settled")] == [
        "EC-2026-00001\n05/02/2026", "أحمد علي", "A-1 — أمر وهمي\nبدون عميل", "01/01/2026\nلـ 31/01/2026", "500,000.00", "380,000.00",
        "120,000.00", "3%\nمن الإيراد", "15,000.00", "15,000.00\nبالكامل"]
    assert cell(s, 1, "settled") == "—"
    assert [cell(s, 2, k) for k in ("revenue", "cost", "profit", "rate", "value", "settled")] == [
        "—", "—", "—", "—", "-1,500.00\nفرق EC-2026-00001", "اتخصم"]


def test_total_row_stays_under_the_table(make):
    s = make()
    assert totals(s) == {"number": "الإجمالي (3 سطر)", "revenue": "700,000.00", "cost": "530,000.00", "profit": "170,000.00",
                         "value": "17,500.00", "settled": "1,500.00"}
    s.show()
    for width in (1366, 1900, 1200):
        s.resize(width, 700)
        QTest.qWait(30)
        assert [s.totals.columnWidth(i) for i in range(12)] == [s.table.columnWidth(i) for i in range(12)], width
    s.set_column_visible("cost", False)
    assert s.totals.isColumnHidden(s.column_keys().index("cost"))


def test_filters_by_engineer_order_and_payment_date(make, moved):
    s = make()
    s.engineer_edit._pick(moved["new"], s.service.engineers(moved["new"])[0])
    assert s.table.rowCount() == 1 and cell(s, 0, "engineer") == "محمد سعيد" and s.check.isHidden()
    s.reset()
    assert s.table.rowCount() == 3 and not s.check.isHidden()
    other = order(moved, "B-7", moved["eng"])
    s.order_edit._pick(other, s.service.orders(other)[0])
    assert s.table.rowCount() == 0 and "مفيش" in s.count_label.text() and s.totals.isHidden()
    s.reset()
    s._set_period("month")
    assert [r["number"] for r in s.table.rows] == ["EC-2026-00002"] * 2
    s._set_period("year")
    assert s.filters()["date_from"] == D(2026, 1, 1) and s.filters()["date_to"] == D(2026, 3, 31)
    s._set_period("quarter")
    assert s.filters()["date_from"] == D(2026, 1, 1)
    s.from_edit.setDate(ui._qdate(D(2026, 5, 1)))
    assert s.table.rowCount() == 0 and "تاريخ البداية" in s.count_label.text()


def active(screen):
    return [b.text() for b in screen.period_buttons.buttons() if b.isChecked()]


def test_chosen_period_button_is_highlighted(make):
    """طلب المستخدم 2026-12-23: الزرار اللي اتداس ينوّر أخضر زي تقرير المشتريات والمبيعات."""
    s = make()
    assert active(s) == ["آخر شهرين"]                                      # الفترة اللي الشاشة بتفتح عليها
    for button in s.period_buttons.buttons():
        button.click()
        assert active(s) == [button.text()]
        button.click()                                                    # ضغطة تانية ماتطفيهوش
        assert active(s) == [button.text()]
    assert s.filters()["date_from"] == D(2026, 1, 1)
    s.from_edit.setDate(ui._qdate(D(2026, 1, 15)))                        # تاريخ باليد مش زي أي زرار
    assert active(s) == []
    s.from_edit.setDate(ui._qdate(D(2026, 3, 1)))
    assert active(s) == ["الشهر الحالي"]
    s.reset()
    assert active(s) == ["آخر شهرين"]


def test_pressed_button_wins_when_periods_are_the_same(make):
    s = make()
    s.today = D(2026, 1, 20)                                              # يناير: الشهر = الربع = من أول السنة
    for button in s.period_buttons.buttons():
        button.click()
        assert active(s) == [button.text()]


def test_dates_are_day_first_in_the_right_to_left_app(make, qapp):  # noqa: F811
    before = qapp.layoutDirection()
    qapp.setLayoutDirection(Qt.RightToLeft)
    try:
        s = make()
        assert (s.from_edit.text(), s.to_edit.text()) == ("01/02/2026", "31/03/2026")
    finally:
        qapp.setLayoutDirection(before)


def test_check_bar_compares_with_the_profitability_report(make, moved):
    s = make()
    assert "17,500.00" in plain(s.check.text()) and "✔" in s.check.text() and "يدوي" not in s.check.text()
    manual(moved, moved["pid"], 700)
    s.run()
    text = plain(s.check.text())
    assert "700.00" in text and "18,200.00" in text and "يدوي" in text


def test_row_opens_its_explanation_and_the_commission(make, moved, monkeypatch):
    opened, loaded = [], []

    class Window:
        def load(self, record_id):
            loaded.append(record_id)
            return True

    s = make(opener=lambda key: opened.append(key) or Window())
    row = s.table.rows[2]
    dialog = s.make_detail(row)
    text = plain(" ".join(label.text() for label in dialog.lines))
    assert "EC-2026-00002" in dialog.windowTitle() and "خصم 1,500.00" in text
    dialog.open_button.click()
    assert (opened, loaded) == (["engineer_commissions"], [row["commission_id"]])


def test_excel_has_numbers_dates_and_the_scope(make, moved, tmp_path, monkeypatch):
    s = make()
    path = tmp_path / "x.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    s.set_column_visible("cost", False)
    s.export_excel()
    sheet = load_workbook(path).active
    rows = [[c.value for c in r] for r in sheet.iter_rows()]
    assert rows[0] == ["الحركة", "تاريخ الصرف", "المهندس", "أمر التوريد", "العميل", "من", "لـ", "إيراد المبيعات", "ربح الفترة", "النسبة %",
                       "أساس النسبة", "القيمة", "المسدد", "ملاحظات"]
    assert rows[1][0] == "EC-2026-00001" and rows[1][1] == dt.datetime(2026, 2, 5) and rows[1][7:13] == [
        500000, 120000, 3, "إجمالي الإيرادات", 15000, 1500]
    assert sheet.cell(2, 2).number_format == "dd/mm/yyyy"
    assert rows[3][7] is None and rows[3][11] == -1500 and "EC-2026-00001" in rows[3][13]
    assert rows[4][0] == "الإجمالي" and rows[4][11] == 17500
    tail = " ".join(str(v) for r in rows[5:] for v in r if v is not None)
    assert "كل المهندسين" in tail and "كل أوامر التوريد" in tail


def test_columns_choice_is_kept(make, moved):
    prefs = UserPrefsService(moved["db"])
    make(prefs=prefs).set_column_visible("period", False)
    assert "period" not in make(prefs=prefs).visible_keys


def test_permissions(make, moved):
    s = make()
    try:
        SESSION.start({"id": 1, "username": "x", "is_admin": False}, {"rep.engineer_commissions_report.view"})
        s.run()
        assert s.result is None and s.table.rowCount() == 0  # previous login's screen
        s = make()
        assert s.table.rowCount() == 3 and not s.export_button.isEnabled()
        SESSION.reload_permissions(set())
        s.refresh_list()
        assert s.table.rowCount() == 0 and s.result is None
    finally:
        SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())


def test_deleted_engineer_is_a_message(make, moved, shown):  # noqa: F811
    s, idle = make(), engineer(moved["db"], "مؤقت")
    s.engineer_edit._pick(idle, s.service.engineers(idle)[0])
    moved["db"].execute("DELETE FROM party.sales_engineers WHERE id = %s", [idle])
    s.run()
    assert "مش موجود" in shown[-1] and s.table.rowCount() == 0


def test_pages(make, moved, monkeypatch):
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    s = make()
    assert s.table.rowCount() == 2 and totals(s)["value"] == "17,500.00"
    s._page(1)
    assert s.table.rowCount() == 1 and totals(s)["value"] == "17,500.00" and "2 من 2" in s.count_label.text()
