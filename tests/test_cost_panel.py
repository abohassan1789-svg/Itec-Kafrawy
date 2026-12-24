"""«لوحة أسعار التكلفة» (app/ui/common/cost_panel.py): الأسعار وأرصدتها · السعر الوحيد بيتختار لوحده · الاختيار
بالضغط أو بكتابة أول أرقام السعر — المكوّن المشترك بين شاشة البيع وشاشات المرحلة 8."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decimal import Decimal as D

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget

from app.ui.common.cost_panel import CostPanel, cost_text


def rows(*pairs):
    return [{"cost": D(str(c)), "qty": D(str(q))} for c, q in pairs]


@pytest.fixture()
def panel():
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    layout = QHBoxLayout(host)
    widget = CostPanel()
    layout.addWidget(widget.cost_edit)
    layout.addWidget(widget.balance_edit)
    layout.addWidget(widget)
    host.resize(700, 200)
    host.show()
    app.processEvents()
    widget.chosen = []
    widget.picked.connect(widget.chosen.append)
    yield widget
    host.close()
    host.deleteLater()


def shown(panel):
    return [panel.list.item(i).text() for i in range(panel.list.count()) if not panel.list.item(i).isHidden()]


def test_prices_with_their_balance_wait_for_a_choice(panel):
    panel.load(rows((100, 5), (200, 12), (1300, 8)), "قطعة", caption="حديد")
    assert shown(panel) == ["100.00 — الرصيد 5 قطعة", "200.00 — الرصيد 12 قطعة", "1,300.00 — الرصيد 8 قطعة"]
    assert panel.cost() is None and panel.available() == 0 and panel.cost_edit.text() == ""
    assert panel.count_label.text() == "3 أسعار" and panel.needs_choice()


def test_single_price_is_chosen_alone(panel):
    panel.load(rows((22, 360)), "عدد")
    assert panel.cost() == 22 and panel.available() == 360 and not panel.needs_choice()
    assert panel.cost_edit.text() == "22.00" and panel.balance_edit.text() == "360 عدد"
    assert panel.chosen == []                                  # الاختيار التلقائي ليس ضغطة من المستخدم
    panel.load(rows((22, 360), (23, 1)), "عدد")
    assert panel.cost() is None                                # التحميل الجديد يبدأ من غير اختيار قديم


def test_prices_equal_in_two_decimals_show_all_digits(panel):
    panel.load(rows((118, 12), ("121.331", 9), ("121.334", 4)), "عدد")
    assert [t.split(" — ")[0] for t in shown(panel)] == ["118.00", "121.331", "121.334"]
    assert cost_text(D("33.333333"), [D("33.333333")]) == "33.33"


def test_click_picks_the_price(panel):
    panel.load(rows((100, 5), (200, 12)), "قطعة")
    QTest.mouseClick(panel.list.viewport(), Qt.LeftButton,
                     pos=panel.list.visualItemRect(panel.list.item(1)).center())
    assert panel.chosen == [200] and panel.cost() == 200 and panel.available() == 12
    assert panel.cost_edit.text() == "200.00" and panel.balance_edit.text() == "12 قطعة"


def test_typing_filters_many_prices_and_enter_picks(panel):
    panel.load(rows(*[(D("17.75") + D(i) / 4, 40 + i) for i in range(60)]), "متر")
    assert panel.count_label.text() == "60 سعرًا"
    panel.cost_edit.setFocus()
    QTest.keyClicks(panel.cost_edit, "19.")
    assert [t.split(" — ")[0] for t in shown(panel)] == ["19.00", "19.25", "19.50", "19.75"]
    QTest.keyClick(panel.cost_edit, Qt.Key_Down)
    QTest.keyClick(panel.cost_edit, Qt.Key_Return)
    assert panel.chosen == [D("19.25")] and len(shown(panel)) == 60       # القائمة ترجع كاملة بعد الاختيار
    panel.cost_edit.setText("٢٠.٥")                                       # الأرقام العربية (QTest لا يكتبها)
    panel.cost_edit.textEdited.emit("٢٠.٥")
    assert [t.split(" — ")[0] for t in shown(panel)] == ["20.50"]
    QTest.keyClick(panel.cost_edit, Qt.Key_Escape)
    assert panel.cost_edit.text() == "19.25" and len(shown(panel)) == 60


def test_leaving_the_field_keeps_only_a_known_price(panel):
    panel.load(rows((100, 5), (105, 4), (200, 12)), "قطعة")
    panel.cost_edit.setFocus()
    QTest.keyClicks(panel.cost_edit, "10")                                # سعران يبدآن بـ 10
    panel.cost_edit.editingFinished.emit()
    assert panel.cost() is None and panel.cost_edit.text() == "" and panel.chosen == []
    QTest.keyClicks(panel.cost_edit, "100")
    panel.cost_edit.editingFinished.emit()
    assert panel.chosen == [100]
    panel.cost_edit.selectAll()
    QTest.keyClicks(panel.cost_edit, "999")
    assert shown(panel) == [] and "999" in panel.note_label.text()
    panel.cost_edit.editingFinished.emit()
    assert panel.cost() == 100 and panel.cost_edit.text() == "100.00"     # المكتوب غير المعروف لا يغيّر الاختيار


def test_chosen_price_without_balance_and_empty_list(panel):
    panel.load(rows((100, 0), (200, 12)), "قطعة", cost=D("100"))
    assert panel.cost() == 100 and panel.available() == 0
    assert shown(panel)[0] == "100.00 — بلا رصيد"
    panel.load([], note="لا يوجد رصيد")
    assert panel.cost() is None and panel.note_label.text() == "لا يوجد رصيد" and not panel.needs_choice()
    assert not panel.cost_edit.isEnabled() and panel.count_label.text() == ""


def test_read_only_panel_ignores_clicks(panel):
    panel.load(rows((100, 5), (200, 12)), "قطعة")
    panel.set_editable(False)
    QTest.mouseClick(panel.list.viewport(), Qt.LeftButton,
                     pos=panel.list.visualItemRect(panel.list.item(0)).center())
    assert panel.cost() is None and panel.chosen == [] and not panel.cost_edit.isEnabled()


def test_enter_prefers_the_exact_price(panel):
    panel.load(rows(("99.999", 5), (100, 5)), "قطعة")
    panel.cost_edit.setFocus()
    QTest.keyClicks(panel.cost_edit, "100")
    QTest.keyClick(panel.cost_edit, Qt.Key_Return)
    assert panel.chosen == [100]
