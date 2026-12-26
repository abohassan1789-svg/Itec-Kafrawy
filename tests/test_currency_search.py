"""العملة في فواتير الشراء والبيع والصرف الوهمي والمرتجعين (طلب المستخدم 2026-12-26): خانة وأيقونة بحث 🔍 زي العميل بدل القايمة المنسدلة —
والمستند مابيبقاش من غير عملة، ولا بيتحفظ بعملة غير اللي مكتوبة."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox

from app.ui.common import messages
from app.ui.common.currency_edit import MULTI, CurrencyEdit
from app.ui.screens.fake_dispatches_screen import FakeDispatchesScreen
from app.ui.screens.purchase_invoices_screen import PurchaseInvoicesScreen
from app.ui.screens.purchase_returns_screen import PurchaseReturnsScreen
from app.ui.screens.sales_invoices_screen import C_CUR, SalesInvoicesScreen
from app.ui.screens.sales_returns_screen import SalesReturnsScreen
from tests.test_purchase_returns import buy, env, qapp, ret, rline  # noqa: F401 - fixtures
from tests.test_return_invoice_search import dialogs, enter, leave, write  # noqa: F401 - fixtures
from tests.test_sales_returns import buy as sales_buy
from tests.test_sales_returns import env as sales_env  # noqa: F401 - fixtures


@pytest.fixture()
def warned(monkeypatch):
    shown = []
    monkeypatch.setattr(messages, "warn", lambda _p, title, text, *a: shown.append(title))
    return shown


SCREENS = {"invoice": (PurchaseInvoicesScreen, "env", "inv"), "return": (PurchaseReturnsScreen, "env", "service"),
           "sale": (SalesInvoicesScreen, "sales_env", "sales"), "sale_return": (SalesReturnsScreen, "sales_env", "service"),
           "fake": (FakeDispatchesScreen, "sales_env", None)}


@pytest.fixture(params=list(SCREENS))
def screen(request):
    build, env_name, key = SCREENS[request.param]
    data = request.getfixturevalue(env_name)
    request.getfixturevalue("warned")                                     # بعد القاعدة: هي كمان بتبدّل الرسايل
    if env_name == "sales_env":
        sales_buy(data)                                                   # رصيد بسعر تكلفة للبيع
    if key is None:
        from app.services.fake_dispatch_service import FakeDispatchService

        screen = build(service=FakeDispatchService(data["db"]))
    else:
        screen = build(service=data[key])
    screen.data = data
    screen.new_record()
    yield screen
    screen.mode = "view"
    screen.close()
    screen.deleteLater()


def test_search_window_replaces_the_dropdown(screen, dialogs):  # noqa: F811
    assert not hasattr(screen, "currency_combo") and not isinstance(screen.currency_edit, QComboBox)
    assert screen.currency_edit.currentData() == "EGP" and not screen.rate_edit.isEnabled()
    dialogs.pick = "USD"
    screen.currency_button.click()
    assert "العملات" in dialogs[0]["title"] and dialogs[0]["columns"] == ["الكود", "العملة"]
    codes = [row[0] for row in dialogs[0]["rows"]]                        # الأساسية الأول و«متعدد العملات» آخر صف
    assert codes[0] == "EGP" and {"USD", "EUR"} <= set(codes) and "🌐" not in codes[:-1]
    assert screen._currency() == "USD" and screen.rate_edit.text() == "48.5" and screen.rate_edit.isEnabled()
    dialogs.pick = None                                                   # اتقفلت ← المختار زي ما هو
    screen.currency_button.click()
    assert screen._currency() == "USD" and screen.currency_edit.text().startswith("USD")


def test_typing_code_or_name(screen, dialogs):  # noqa: F811
    enter(screen.currency_edit, "eur")
    assert screen._currency() == "EUR" and screen.rate_edit.isEnabled()
    enter(screen.currency_edit, "دولار")
    assert screen._currency() == "USD" and screen.rate_edit.text() == "48.5" and not dialogs


def test_never_empty_and_never_saved_with_another_currency(screen, dialogs, warned):  # noqa: F811
    screen.currency_edit.set_value("USD")
    write(screen.currency_edit, "")
    leave(screen.currency_edit)
    assert screen._currency() == "USD" and screen.currency_edit.text().startswith("USD")
    write(screen.currency_edit, "XYZ")
    screen.save()
    assert warned == ["العملة"] and screen.mode == "new"
    screen.currency_edit.set_value("USD")                                 # نفس العملة ← الكلام الغلط بيتشال
    assert screen.currency_edit.settled() and screen.currency_edit.styleSheet() == ""


def test_view_mode_locks_the_search(screen, dialogs):  # noqa: F811
    screen.cancel()
    assert not screen.currency_edit.isEnabled() and not screen.currency_button.isEnabled()


def test_stopped_currency_stays_on_its_document_only(env, dialogs):  # noqa: F811
    _iid, lines = buy(env, [(env["item"], "4", "10")], sup=env["usd_sup"], currency_code="USD", fx_rate="48.5")
    rid = env["service"].save_draft(None, ret(env, [rline(lines[0], "1")], sup=env["usd_sup"], currency_code="USD",
                                              fx_rate="48.5"))
    env["db"].execute("ALTER TABLE core.currencies DISABLE TRIGGER USER")
    env["db"].execute("UPDATE core.currencies SET is_active = false WHERE code = 'USD'")
    screen = PurchaseReturnsScreen(service=env["service"])
    screen.load(rid)
    assert screen._currency() == "USD" and "موقوف" in screen.currency_edit.text()
    screen.new_record()
    assert screen._currency() == "EGP"
    screen.currency_button.click()
    assert "USD" not in {row[0] for row in dialogs[-1]["rows"]}
    screen.mode = "view"
    screen.close()
    screen.deleteLater()


@pytest.mark.parametrize("screen", ["invoice", "sale"], indirect=True)
def test_invoice_multi_currency_and_line_currency(screen, dialogs, warned):  # noqa: F811
    dialogs.pick = MULTI
    screen.currency_button.click()
    assert screen._mode() == "multi" and "متعدد العملات" in screen.currency_edit.text()
    assert screen.add_cur_box.isVisibleTo(screen) and screen.add_cur.text() == "EGP"
    dialogs.pick = "USD"
    screen.add_cur_button.click()
    assert screen.add_cur.text() == "USD" and screen.add_rate.text() == "48.5"
    screen.item_edit.set_value(screen.data["item"])
    screen.add_price.setText("10")
    write(screen.add_cur, "XYZ")
    screen.add_line()
    assert not screen._lines                                              # مش هيتضاف بالدولار في صمت
    screen.add_cur.set_value("EUR")
    screen.add_line()
    assert [ln["currency_code"] for ln in screen._lines] == ["EUR"] and screen.add_cur.text() == "EGP"


@pytest.mark.parametrize("screen", ["sale"], indirect=True)
def test_sale_line_currency_from_the_table(screen, dialogs, warned):  # noqa: F811
    """عملة السطر جوه الجدول: 🔍 جوه الخانة، ومابتعطّلش حساب الإجماليات، والسطر المفتوح تحت بيتغيّر معاها."""
    screen.currency_edit.set_value(MULTI)
    assert screen.add_items([screen.data["item"], screen.data["item2"]]) == 2
    screen._refresh_review()
    screen._select_row(0)
    boxes = [screen.lines_table.cellWidget(r, C_CUR) for r in range(2)]
    assert all(isinstance(b, CurrencyEdit) and b.isReadOnly() and b.text() == "EGP" for b in boxes)
    dialogs.pick = "USD"
    boxes[0]._icon.trigger()
    assert [ln["currency_code"] for ln in screen._lines] == ["USD", "EGP"] and screen._lines[0]["fx_rate"] == 48.5
    assert screen.add_cur.text() == "USD" and screen.add_rate.text() == "48.5"
    screen._refresh_review()
    assert [screen.lines_table.cellWidget(r, C_CUR).text() for r in range(2)] == ["USD", "EGP"]
    write(screen.add_cur, "XYZ")
    assert screen.add_items([screen.data["item2"]]) == 0 and warned == ["العملة"]
    screen.currency_edit.set_value("EGP")
    screen._refresh_review()
    assert screen.lines_table.cellWidget(0, C_CUR) is None


def test_fits_beside_the_field(screen):
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.resize(1366, 768)
    screen.show()
    screen.pages.setCurrentIndex(1)
    QApplication.processEvents()
    edit, button, rate = (w.geometry() for w in (screen.currency_edit, screen.currency_button, screen.rate_edit))
    assert button.right() < edit.left() and rate.right() < button.left() and edit.width() >= 110
    if hasattr(screen, "add_items"):                                      # عملة السطر جوه الجدول في ارتفاع السطر
        screen.currency_edit.set_value(MULTI)
        screen.add_items([screen.data["item"]])
        screen._refresh_review()
        QApplication.processEvents()
        box = screen.lines_table.cellWidget(0, C_CUR)
        assert box is None or box.height() <= screen.lines_table.rowHeight(0) and 60 <= box.width() <= 78
    if hasattr(screen, "add_cur"):                                        # «متعدد العملات»: سطر الإضافة من غير قص
        screen.currency_edit.set_value(MULTI)
        screen.add_cur.set_value("USD")
        QApplication.processEvents()
        assert screen.add_button.width() >= screen.add_button.minimumSizeHint().width()
