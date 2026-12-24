"""«من فاتورة» في المرتجعين (طلب المستخدم 2026-12-24): خانة وأيقونة بحث 🔍 زي «أمر التوريد» بدل القايمة المنسدلة —
العميل ممكن يكون عليه فواتير كتير. «بدون فاتورة» أول اختيار في نافذة البحث، ومسح الخانة بيرجّعها."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox

from app.ui.common.return_screen import FREE
from tests.test_sales_returns import D1, D2, buy, env, free_line, qapp, ret, rline, sell  # noqa: F401 - fixtures


def leave(edit):
    """Tab من الخانة (الشاشة مش ظاهرة في الاختبار ← الإشارة نفسها)."""
    edit.editingFinished.emit()


def write(edit, text):
    """كتابة باليد مكان اللي في الخانة."""
    edit.setText(text)
    edit.textEdited.emit(text)


def enter(edit, text):
    write(edit, text)
    QTest.keyClick(edit, Qt.Key_Return)


@pytest.fixture()
def dialogs(monkeypatch):
    """نافذة البحث من غير ما تفتح: ``dialogs.pick`` = اللي هيتختار (None = اتقفلت)."""
    import app.ui.dialogs.lookup_dialog as mod

    class Log(list):
        pick = None

    log = Log()

    def run(self):
        titles = [t for _k, t in self.table.columns]
        cells = [[self.table.item(r, c).text() for c in range(len(titles))] for r in range(self.table.rowCount())]
        log.append({"title": self.windowTitle(), "columns": titles, "rows": cells})
        self.selected_id = log.pick
        return int(log.pick is not None)

    monkeypatch.setattr(mod.LookupDialog, "exec", run)
    return log


@pytest.fixture()
def screen(env):  # noqa: F811
    """مرتجع بيع جديد لعميل عليه فاتورتين (``env["a"]`` القديمة و``env["b"]`` الأحدث)."""
    from app.ui.screens.sales_returns_screen import SalesReturnsScreen

    buy(env, qty="20", price="100")
    buy(env, env["item2"], qty="10", price="20")
    env["a"], env["la"] = sell(env, [(env["item"], "10", "150"), (env["item2"], "4", "40")], customer_ref="PO-9")
    env["b"], env["lb"] = sell(env, [(env["item"], "5", "160")], d=D2)
    made = SalesReturnsScreen(service=env["service"])
    made.new_record()
    made.customer_edit.set_value(env["cust"])
    yield made
    made.mode = "view"
    made.close()
    made.deleteLater()


def test_invoice_is_a_field_with_a_search_button(screen, env, dialogs):
    assert not hasattr(screen, "inv_combo") and not isinstance(screen.inv_edit, QComboBox)
    assert screen.inv_edit.currentData() == env["b"]                                   # أحدث فاتورة زي الأول
    assert screen.inv_edit.text() == "INV-2026-00002 · " + f"{D2:%d-%m-%Y}"
    assert screen.inv_button.text() == screen.project_button.text() == "🔍"
    dialogs.pick = env["a"]
    screen.inv_button.click()
    found = dialogs[0]
    assert found["title"].endswith("فواتير المبيعات")
    assert found["columns"] == ["رقم الفاتورة", "التاريخ", "رقم أمر العميل", "الإجمالي"]
    assert "بدون فاتورة" in " ".join(found["rows"][0])
    assert found["rows"][1:] == [["INV-2026-00002", f"{D2:%d-%m-%Y}", "—", "912.00"],
                                 ["INV-2026-00001", f"{D1:%d-%m-%Y}", "PO-9", "1,892.40"]]
    assert screen.inv_edit.currentData() == env["a"] and screen.src_combo.count() == 2
    assert (screen.add_qty.text(), screen.add_price.text()) == ("10", "150")


def test_searching_runs_no_invoice_query(screen, env, dialogs, monkeypatch):
    def never(*_a, **_k):
        raise AssertionError("استعلام زيادة")

    monkeypatch.setattr(env["service"], "customer_invoices", never)
    screen.inv_button.click()
    enter(screen.inv_edit, "00001")
    assert len(dialogs) == 1 and screen.inv_edit.currentData() == env["a"]


def test_typing_part_of_the_number(screen, env, dialogs):
    enter(screen.inv_edit, "00001")                                                    # مطابق واحد ← من غير نافذة
    assert dialogs == [] and screen.inv_edit.currentData() == env["a"]
    enter(screen.inv_edit, "INV-2026")                                                 # أكتر من واحد ← النافذة متفلترة
    assert [r[0] for r in dialogs[0]["rows"]] == ["INV-2026-00002", "INV-2026-00001"]


def test_free_return_and_back(screen, env, dialogs):
    dialogs.pick = FREE
    screen.inv_button.click()
    assert screen.inv_edit.currentData() == FREE and "بدون فاتورة" in screen.inv_edit.text()
    assert screen.item_box.isVisibleTo(screen) and not screen.src_box.isVisibleTo(screen)
    assert not screen.all_button.isVisibleTo(screen)
    dialogs.pick = env["a"]
    screen.inv_button.click()
    assert screen.src_box.isVisibleTo(screen) and not screen.item_box.isVisibleTo(screen)
    assert screen.add_qty.text() == "10"


def test_clearing_the_field_means_no_invoice(screen):
    write(screen.inv_edit, "")
    leave(screen.inv_edit)
    assert screen.inv_edit.currentData() == FREE and "بدون فاتورة" in screen.inv_edit.text()
    assert screen.item_box.isVisibleTo(screen) and screen.add_qty.text() == "1"


def test_unknown_number_is_never_added(screen, env):
    """رقم مكتوب غلط: لا السطر يتضاف من الفاتورة القديمة ولا يبقى حر في صمت."""
    write(screen.inv_edit, "99999")
    leave(screen.inv_edit)
    assert screen.inv_edit.currentData() is None and "#DC2626" in screen.inv_edit.styleSheet()
    assert not screen.all_button.isEnabled()
    screen.add_line()
    screen.return_all()
    assert screen._lines == [] and "الفاتورة" in env["shown"][-1]
    enter(screen.inv_edit, "00001")
    assert screen.all_button.isEnabled()
    screen.add_line()
    assert screen._lines[0]["source_line_id"] == env["la"][0]["id"]


def test_retyping_the_same_invoice_keeps_the_entry(screen, env):
    screen.inv_edit.set_value(env["a"])
    screen.src_combo.setCurrentIndex(1)
    screen.add_qty.setText("3")
    write(screen.inv_edit, "")
    enter(screen.inv_edit, "00001")
    assert screen.src_combo.currentIndex() == 1 and screen.add_qty.text() == "3"


def test_open_line_shows_its_finished_invoice_and_view_is_locked(screen, env):
    """سطر فاتورته رجعت كلها بمرتجع تاني: لسه بيعرض فاتورته · ووضع العرض مقفول."""
    s = env["service"]
    rid = s.save_draft(None, ret(env, [rline(env["la"][0], "10"), free_line(env, unit_cost="100")], d=D2))
    s.save_draft(None, ret(env, [rline(env["la"][0], "10"), rline(env["la"][1], "4")], d=D2), post=True)
    screen.cancel()
    screen.load(rid)
    assert not screen.inv_edit.isEnabled() and not screen.inv_button.isEnabled()
    assert screen.inv_edit.currentData() == env["b"]
    screen._on_row(0)
    assert screen.inv_edit.currentData() == env["a"] and screen.inv_edit.text().startswith("INV-2026-00001")
    assert screen.src_combo.currentData() == env["la"][0]["id"]
    screen._on_row(1)
    assert screen.inv_edit.currentData() == FREE
    screen.edit_record()
    assert screen.inv_edit.isEnabled() and screen.inv_button.isEnabled()


def test_list_follows_party_kind_and_currency(screen, env):
    screen.customer_edit.set_value(env["cust2"])
    assert screen._invoices == [] and screen.inv_edit.currentData() == FREE
    screen.customer_edit.set_value(env["cust"])
    assert [r["id"] for r in screen._invoices] == [env["b"], env["a"]] and screen.inv_edit.currentData() == env["b"]
    screen._set_combo(screen.kind_combo, "statement")
    assert screen._invoices == [] and screen.inv_edit.currentData() == FREE
    screen._set_combo(screen.kind_combo, "invoice")
    screen._set_combo(screen.currency_combo, "USD")
    assert screen._invoices == []


def test_button_sits_beside_a_smaller_field(screen):
    """على 1366×768: الأيقونة على شمال الخانة من غير ما تغطيها، والاتنين في عرض الخانة القديمة (240)."""
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.resize(1366, 768)
    screen.show()
    QApplication.processEvents()
    edit, button = screen.inv_edit.geometry(), screen.inv_button.geometry()
    assert screen.inv_button.isVisible() and button.right() < edit.left()
    assert 200 <= edit.width() < 240 and edit.united(button).width() == 240
