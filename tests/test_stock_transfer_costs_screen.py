"""شاشة «التحويل بين المخازن» بسعر التكلفة المختار (المرحلة 8): كارت «إضافة صنف» بلوحة الأسعار · من مخزن حقيقي البضاعة
خارجة (الأسعار اللي عليها رصيد يوم التحويل، وأكتر من الرصيد بالصلاحية بس) · من وهمي لحقيقي داخلة (كل الأسعار) · بين وهميين
من غير سعر · وتغيير المخزن أو النوع أو التاريخ بيراجع أسعار السطور · والسعر مخفي عن اللي بيعرض أو بيرحّل بس."""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHeaderView, QLabel, QWidget

from app.services.errors import BusinessError, PermissionDenied
from app.services.stock_ledger_service import NO_COST
from tests.test_sales_invoice_costs_screen import leave, pick, prices
from tests.test_sales_return_costs_screen import broken
from tests.test_stock_transfers import (  # noqa: F401 - env و qapp = fixtures
    D1,
    D2,
    D3,
    buy,
    data,
    env,
    item,
    layers,
    no_negative,
    qapp,
    qty_at,
    sell,
)

PERM = "inv.stock_transfers"
SLANG = ("اللي", "مش ", "مفيش", "اختار", "ضيف", "فاضي", "هيت", "بيت", "بيق", "أكتر", "قبل كده", " دي", " ده", "ممنوع من غير",
         "مايت", "مايع", "مقفول", "دلوقتي", "الغي", "دوس", "عشان", "متوسط")


@pytest.fixture()
def make(env):  # noqa: F811
    from app.ui.screens.stock_transfers_screen import StockTransfersScreen

    opened = []

    def build(new=True, to=None, day=D2):
        screen = StockTransfersScreen(service=env["service"])
        opened.append(screen)
        if new:
            screen.new_record()
            screen.date_edit.setDate(QDate(day.year, day.month, day.day))
            place(screen, "to", to or env["branch"])
        return screen

    yield build
    for screen in opened:
        screen.mode = "view"
        screen.close()
        screen.deleteLater()


def place(screen, side, wh, kind=None):
    combo = getattr(screen, f"{side}_wh")
    combo.setCurrentIndex(combo.findData(wh))
    if kind:
        combo = getattr(screen, f"{side}_kind")
        combo.setCurrentIndex(combo.findData(kind))


def add(screen, item_id, cost=None, qty="1"):
    screen.item_edit.set_value(item_id)
    if cost is not None and screen.cost_panel.cost() != D(str(cost)):
        pick(screen, cost)
    screen.add_qty.setText(qty)
    screen.add_line()


def costs(screen):
    return [ln["layer_cost"] for ln in screen._lines]


def cells(screen, column):
    return [screen.lines_table.item(r, column).text() for r in range(screen.lines_table.rowCount())]


def all_text(screen):
    """كل كلام ظاهر أو في تلميح."""
    texts = [w.text() for w in screen.findChildren(QLabel)] + [w.toolTip() for w in screen.findChildren(QWidget)]
    for t in (screen.lines_table,):
        texts += [t.item(r, c).text() + t.item(r, c).toolTip() for r in range(t.rowCount())
                  for c in range(t.columnCount()) if t.item(r, c) and not t.isColumnHidden(c)]
    return "\n".join(texts)


# ---- الاختيار والترحيل --------------------------------------------------------------------
def test_goods_arrive_at_the_chosen_cost(env, make):
    buy(env, 1, 10, "20")
    buy(env, 2, 5, "25")
    screen = make()
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [(20, 10), (25, 5)] and screen.cost_panel.cost() is None
    assert "اختر سعر التكلفة" in screen.info_label.text()
    screen.add_line()                                                                 # من غير سعر مابيتضافش
    assert screen._lines == [] and NO_COST in env["shown"][-1]
    add(screen, env["item"], 25, "2")
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [(20, 10), (25, 3)]                                      # بعد سطر المستند نفسه
    pick(screen, 25)
    screen.add_qty.setText("1")
    assert "يبقى من هذا السعر: 2" in screen.info_label.text()
    screen.add_line()                                                                 # نفس الصنف والسعر بيتجمّع
    add(screen, env["item"], 20, "4")
    assert [(ln["layer_cost"], ln["qty"]) for ln in screen._lines] == [(25, 3), (20, 4)]
    screen.post_transfer()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert layers(env, env["branch"]) == [(20, 4), (25, 3)] and layers(env, env["main"]) == [(20, 6), (25, 2)]


def test_enter_walks_item_cost_quantity(env, make):
    buy(env, 1, 10, "20")
    buy(env, 2, 5, "25")
    screen = make()
    screen.show()
    screen.activateWindow()
    screen.item_edit.set_value(env["item"])
    screen._after_item()
    assert screen.focusWidget() is screen.cost_panel.cost_edit
    leave(screen, "25")
    QTest.keyClick(screen.cost_panel.cost_edit, Qt.Key_Return)
    assert screen.cost_panel.cost() == 25 and screen.focusWidget() is screen.add_qty
    screen.add_qty.setText("3")
    QTest.keyClick(screen.add_qty, Qt.Key_Return)
    assert costs(screen) == [25] and screen._sel == -1 and screen.focusWidget() is screen.item_edit


def test_quantity_stops_at_the_balance_of_the_cost(env, make, monkeypatch):
    """رصيد السعر التاني مابيغطّيش، وبالصلاحية بيتنبّه ويكمل."""
    buy(env, 1, 10, "20")
    buy(env, 2, 2, "25")
    screen = make()
    screen.item_edit.set_value(env["item"])
    pick(screen, 25)
    screen.add_qty.setText("3")
    assert screen.info_label.text().startswith("⚠") and "بصلاحيتك" in screen.info_label.text()
    no_negative(monkeypatch)
    screen._update_info()
    assert screen.info_label.text().startswith("✖")
    screen.add_line()
    assert screen._lines == [] and "رصيد «كابل نحاس» على سعر التكلفة 25.00 هو 2" in env["shown"][-1]
    assert "التحويل بأكثر من الرصيد" in env["shown"][-1]


def test_from_virtual_every_cost_and_no_block_by_cost(env, make):
    """وهمي ← حقيقي: كل أسعار الصنف (ومنها اللي رصيده صفر) ورصيدها في «إلى»."""
    s = env["service"]
    buy(env, 1, 4, "20")
    buy(env, 2, 5, "25")
    s.save_draft(None, data(env, [(env["item"], "4")], to=env["virtual"], cost="20"), post=True)
    screen = make(to=env["main"])
    place(screen, "from", env["virtual"])
    screen.item_edit.set_value(env["item"])
    assert screen.GOODS_IN and prices(screen) == [(20, 0), (25, 5)]
    pick(screen, 25)
    screen.add_qty.setText("3")
    assert "يصبح رصيد سعر التكلفة 25.00: 8" in screen.info_label.text()
    screen.add_line()
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [(20, 0), (25, 8)]                                       # الداخلة بتزوّد
    screen.clear_entry()
    screen._refresh_review()
    assert screen._review["ready"] and "المخزون" in screen.entry_label.text()
    screen.post_transfer()
    assert layers(env, env["main"]) == [(25, 8)], env["shown"]


def test_virtual_cannot_return_more_than_it_took(env, monkeypatch):
    """الخدمة بتمنع رجوع أكتر من كمية الصنف في الوهمي، والمراجعة بتقول نفس كلام الترحيل."""
    s = env["service"]
    buy(env, 1, 10, "20")
    s.save_draft(None, data(env, [(env["item"], "4")], to=env["virtual"]), post=True)
    no_negative(monkeypatch)
    back = data(env, [(env["item"], "5")], frm=env["virtual"], to=env["main"], cost="20")
    review = s.review(back)
    assert not review["ready"] and review["lines"][1][0] == "no" and "4" in review["lines"][1][1]
    with pytest.raises(BusinessError):
        s.save_draft(None, back, post=True)


def test_between_virtual_warehouses_has_no_cost(env, make):
    other = env["db"].fetch_value("INSERT INTO inv.warehouses (seq, name_ar, is_virtual) VALUES "
                                  "((SELECT max(seq) + 1 FROM inv.warehouses), 'وهمي آخر', true) RETURNING id")
    buy(env, 1, 10, "20")
    env["service"].save_draft(None, data(env, [(env["item"], "4")], to=env["virtual"]), post=True)
    screen = make(to=other)
    place(screen, "from", env["virtual"])
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [] and "الكميات فقط" in screen.info_label.text()
    screen.add_qty.setText("3")
    screen.add_line()
    from app.ui.screens.stock_transfers_screen import C_COST

    assert cells(screen, C_COST) == ["—"] and screen._missing_text() == ""
    screen.post_transfer()
    assert qty_at(env, other) == 3, env["shown"]


# ---- تغيير الرأس --------------------------------------------------------------------------
def test_changing_the_source_rechecks_every_line(env, make, monkeypatch):
    no_negative(monkeypatch)
    buy(env, 1, 10, "20")
    buy(env, 2, 10, "25")
    buy(env, 3, 10, "30", wh=env["branch"])
    buy(env, 4, 6, "25", wh=env["branch"])
    buy(env, 5, 6, "7", it=env["item2"])
    screen = make()
    add(screen, env["item"], 20, "2")
    add(screen, env["item"], 25, "2")
    add(screen, env["item2"], 7, "2")
    screen._on_row(0)
    screen.swap_button.click()
    assert screen.from_wh.currentData() == env["branch"]
    assert costs(screen) == [None, 25, None]                                          # 20 و7 مالهمش رصيد في الفرع
    assert "السطور: 1، 3" in env["shown"][-1]
    assert screen.cost_panel.cost() is None and [c for c, _q in prices(screen)] == [25, 30]
    screen.post_transfer()                                                            # مايترحّلش، واللوحة على الناقص
    assert screen.mode == "new" and screen._sel == 0
    pick(screen, 30)
    assert costs(screen) == [30, 25, None]


@pytest.mark.parametrize("step", ["kind", "to"])
def test_kind_and_destination_change(env, make, step):
    buy(env, 1, 10, "20")
    buy(env, 2, 10, "25", kind="statement")
    screen = make()
    add(screen, env["item"], 20, "2")
    before = len(env["shown"])
    if step == "to":                                                                  # «إلى» مالهاش علاقة بالخارج
        place(screen, "to", env["virtual"])
        assert costs(screen) == [20] and len(env["shown"]) == before
    else:
        place(screen, "from", env["main"], "statement")
        assert costs(screen) == [25] and "السطور: 1" in env["shown"][-1]              # الوحيد بيتحط وبيتقال


def test_date_change_reloads_and_marks_the_line(env, make):
    buy(env, 1, 10, "20", d=D1)
    buy(env, 2, 5, "25", d=D3)
    screen = make(day=D3)
    add(screen, env["item"], 25, "2")
    screen.item_edit.set_value(env["item"])
    assert [c for c, _q in prices(screen)] == [20, 25]
    screen.date_edit.setDate(QDate(2026, 3, 2))
    assert [c for c, _q in prices(screen)] == [20]                                    # 25 لسه مااتشراش
    screen.clear_entry()
    screen._refresh_review()
    mark = screen._review["lines"][1]
    assert costs(screen) == [25] and "25" in mark[1] and "هو 0" in mark[1]
    assert mark[1] in screen.lines_table.item(0, 1).text()


def test_costless_route_keeps_then_rechecks(env, make, monkeypatch):
    """وهمي ↔ وهمي بالغلط ورجع: السعر مايضيعش، ولو رجع لمخزن مالوش رصيد فيه بيتشال (وصاحب «من غير رصيد» بيتنبّه)."""
    other = env["db"].fetch_value("INSERT INTO inv.warehouses (seq, name_ar, is_virtual) VALUES "
                                  "((SELECT max(seq) + 1 FROM inv.warehouses), 'وهمي آخر', true) RETURNING id")
    buy(env, 1, 10, "20")
    screen = make(to=other)
    add(screen, env["item"], 20, "2")
    place(screen, "from", env["virtual"])
    assert screen._missing_text() == ""
    place(screen, "from", env["main"])
    assert costs(screen) == [20]
    place(screen, "from", env["branch"])
    assert costs(screen) == [20] and screen._review["lines"][1][0] == "warn"
    place(screen, "from", env["main"])
    no_negative(monkeypatch)
    place(screen, "from", env["branch"])
    assert costs(screen) == [None] and "السطور: 1" in env["shown"][-1]


def test_kind_change_compares_with_the_company_on_the_day(env, monkeypatch):
    """فاتورة ← بيان: المراجعة زي الترحيل — رصيد الشركة يوم التحويل، مش النهارده."""
    s = env["service"]
    buy(env, 1, 10, "20", d=D1)
    buy(env, 2, 50, "20", d=D3, wh=env["branch"])
    late = data(env, [(env["item"], "30")], to=env["main"], tk="statement", d=D2, cost="20")
    review = s.review(late)
    assert not review["ready"] and "10" in review["lines"][1][1]
    with pytest.raises(BusinessError):
        s.save_draft(None, late, post=True)
    fine = data(env, [(env["item"], "10")], to=env["main"], tk="statement", d=D2, cost="20")
    sell(env, 9, "55", env["branch"], cost="20", d=D3)                                # بعد اليوم ده: مايأثرش على رصيده
    assert s.review(fine)["ready"]
    s.save_draft(None, fine, post=True)
    assert qty_at(env, env["main"], "statement") == 10


# ---- السطر المفتوح -------------------------------------------------------------------------
def test_draft_without_costs_walks_the_missing_lines(env, make):
    buy(env, 1, 10, "20")
    buy(env, 2, 10, "25")
    buy(env, 3, 10, "7", it=env["item2"])
    tid = env["service"].save_draft(None, data(env, [(env["item"], "2"), (env["item2"], "3")], cost=None))
    screen = make(new=False)
    screen.load(tid)
    screen.edit_record()
    assert costs(screen) == [None, 7] and screen._sel == 0                            # الوحيد اتحط لوحده
    assert "سعر التكلفة ناقص في السطر 1" in screen.checks_label.text()
    pick(screen, 25)
    assert costs(screen) == [25, 7] and screen._sel == -1
    screen.save()
    assert [ln["layer_cost"] for ln in env["service"].get_transfer(tid)["lines"]] == [25, 7]


def test_price_shown_is_never_saved_differently(env, make):
    """غيّر الكمية والسعر من غير «تحديث السطر» ← الحفظ والترحيل بيقفوا."""
    buy(env, 1, 10, "20")
    buy(env, 2, 10, "25")
    screen = make()
    add(screen, env["item"], 20, "2")
    screen._on_row(0)
    screen.add_qty.setText("3")
    leave(screen, "25")
    assert costs(screen) == [20]
    screen.save()
    assert screen.mode == "new" and "لم يُعتمد بعد" in env["shown"][-1]
    screen.post_transfer()
    assert screen.mode == "new" and "لم يُعتمد بعد" in env["shown"][-1]
    screen.add_line()
    screen.save()
    assert screen.mode == "view" and [(ln["layer_cost"], ln["qty"]) for ln in screen.current_record["lines"]] == [(25, 3)]


def test_leaving_the_cost_field_sets_it_on_the_open_line(env, make):
    buy(env, 1, 10, "20")
    buy(env, 2, 10, "25")
    screen = make()
    add(screen, env["item"], 20, "2")
    screen._on_row(0)
    leave(screen, "25")
    assert costs(screen) == [25] and screen._sel == 0


def test_remove_line_and_units(env, make):
    db = env["db"]
    unit = db.fetch_value("INSERT INTO inv.units (code, name_ar) VALUES ('T1', 'شكارة') RETURNING id")
    db.execute("INSERT INTO inv.item_units (item_id, unit_id, factor) VALUES (%s, %s, 12)", [env["item"], unit])
    buy(env, 1, 24, "20")
    screen = make()
    screen.item_edit.set_value(env["item"])
    screen.add_unit.setCurrentIndex(screen.add_unit.findData(unit))
    assert "يبقى من هذا السعر: 12" in screen.info_label.text() and "شكارة = 12" in screen.info_label.text()
    screen.add_line()
    screen._on_row(0)
    assert screen.add_unit.currentData() == unit and prices(screen) == [(20, 24)]
    screen.remove_line()
    assert screen._lines == [] and screen.lines_table.rowCount() == 0


def test_stopped_item_and_warehouse_stay(env, make):
    db = env["db"]
    buy(env, 1, 5, "90")
    buy(env, 2, 5, "95")
    tid = env["service"].save_draft(None, data(env, [(env["item"], "2")], cost="90"))
    db.execute("UPDATE inv.warehouses SET is_active = false WHERE id = %s", [env["branch"]])
    db.execute("UPDATE inv.items SET is_active = false WHERE id = %s", [env["item"]])
    screen = make(new=False)
    screen.load(tid)
    screen.edit_record()
    screen._on_row(0)
    assert screen.item_edit.currentData() == env["item"] and screen.to_wh.currentData() == env["branch"]
    assert "موقوف" in screen.checks_label.text()
    pick(screen, 95)
    assert costs(screen) == [95]


def test_transfer_from_another_device_shows_everything(env, make):
    """صنف بوحدته ومخزن اتسجلوا على جهاز تاني بعد فتح الشاشة."""
    db, screen = env["db"], make(new=False)
    new = item(db, "صنف جهاز تاني")
    wh = db.fetch_value("INSERT INTO inv.warehouses (seq, name_ar) VALUES ((SELECT max(seq) + 1 FROM inv.warehouses), "
                        "'مخزن جديد') RETURNING id")
    unit = db.fetch_value("INSERT INTO inv.units (code, name_ar) VALUES ('T1', 'بكرة') RETURNING id")
    db.execute("INSERT INTO inv.item_units (item_id, unit_id, factor) VALUES (%s, %s, 100)", [new, unit])
    buy(env, 1, 500, "3", it=new)
    tid = env["service"].save_draft(None, data(env, [(new, "2", unit)], to=wh))
    screen.load(tid)
    from app.ui.screens.stock_transfers_screen import C_UNIT

    assert "صنف جهاز تاني" in screen.lines_table.item(0, 1).text() and cells(screen, C_UNIT) == ["بكرة"]
    assert screen.to_wh.currentData() == wh and "مخزن جديد" in screen.to_wh.currentText()
    screen._on_row(0)
    assert screen._factor() == 100 and prices(screen) == [(3, 500)]


# ---- السيرفر واقع --------------------------------------------------------------------------
def test_lost_connection_keeps_the_transfer(env, make, monkeypatch):
    buy(env, 1, 10, "20")
    buy(env, 2, 10, "25")
    screen = make()
    add(screen, env["item"], 20, "2")
    s = env["service"]
    real = s.cost_choices_many
    monkeypatch.setattr(s, "cost_choices_many", broken)
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [] and "تعذّر" in screen.cost_panel.note_label.text()
    screen.add_line()
    assert len(screen._lines) == 1 and "تعذّر" in env["shown"][-1]
    screen.clear_entry()
    place(screen, "from", env["main"], "statement")                                   # مااتأكدناش ← السعر مايفضلش
    assert costs(screen) == [None] and any("تعذّر" in t for t in env["shown"])
    monkeypatch.setattr(s, "cost_choices_many", real)
    place(screen, "from", env["main"], "invoice")
    screen._on_row(0)
    pick(screen, 20)
    assert costs(screen) == [20]


def test_refresh_during_an_outage_keeps_the_choices(env, make, monkeypatch):
    buy(env, 1, 10, "20")
    tid = env["service"].save_draft(None, data(env, [(env["item"], "2")]))
    screen = make(new=False)
    screen.load(tid)
    monkeypatch.setattr(env["service"], "choices", broken)
    screen.refresh_screen()
    assert screen._choices["items"] and screen.from_wh.currentData() == env["main"] and costs(screen) == [20]
    assert any("انقطع" in t for t in env["shown"])


def test_new_item_appears_after_refresh_and_in_a_new_transfer(env, make):
    screen = make(new=False)
    a = item(env["db"], "بعد الفتح")
    screen.refresh_screen()
    assert a in screen._items
    b = item(env["db"], "بعد التحديث")
    screen.new_record()
    screen.item_edit.set_value(b)
    assert screen.item_edit.currentData() == b


# ---- المرحّل -------------------------------------------------------------------------------
def test_posted_transfer_shows_its_cost_when_nothing_is_left(env, make, monkeypatch):
    from app.ui.screens.stock_transfers_screen import C_COST

    buy(env, 1, 4, "20")
    tid = env["service"].save_draft(None, data(env, [(env["item"], "4")]), post=True)
    env["db"].execute("UPDATE core.fiscal_years SET status = 'open'")
    no_negative(monkeypatch)
    screen = make(new=False)
    screen.load(tid)
    screen._refresh_review()
    assert cells(screen, C_COST) == ["20.00"] and "✖" not in all_text(screen)
    screen._on_row(0)
    assert screen.cost_panel.cost() == 20 and not screen.cost_panel.editable
    assert "✖" not in screen.info_label.text() and "مرحّل" in screen.review_title.text()


def test_effect_and_value_per_cost(env, make):
    """نفس الصنف بسعرين: كل سطر برصيد سعره «قبل ← بعد» في المخزنين، مش رصيد الصنف كله."""
    from app.ui.screens.stock_transfers_screen import C_FROM, C_TO, C_VALUE

    buy(env, 1, 10, "20")
    buy(env, 2, 5, "25")
    screen = make()
    add(screen, env["item"], 20, "2")
    add(screen, env["item"], 25, "3")
    assert cells(screen, C_FROM) == ["10 ← 8", "5 ← 2"] and cells(screen, C_TO) == ["0 ← 2", "0 ← 3"]
    assert cells(screen, C_VALUE) == ["40.00", "75.00"]
    assert screen.total_label.text() == "115.00"
    screen._lines[0]["layer_cost"] = None
    screen._refresh_review()
    assert cells(screen, C_FROM)[0] == cells(screen, C_VALUE)[0] == "—" and "سعر التكلفة ناقص" in screen.checks_label.text()


# ---- الصلاحيات -----------------------------------------------------------------------------
@pytest.mark.parametrize("codes, price, panel", [
    ((f"{PERM}.view", f"{PERM}.create", f"{PERM}.edit", f"{PERM}.save"), True, True),
    ((f"{PERM}.view", "sales.sales_invoices.show_cost"), True, False),
    ((f"{PERM}.view",), False, False)])
def test_who_sees_the_cost(env, make, remote_reader, codes, price, panel):
    from app.ui.screens.stock_transfers_screen import C_COST, C_VALUE

    buy(env, 1, 50, "137")
    draft = env["service"].save_draft(None, data(env, [(env["item"], "3")], to=env["virtual"]))
    posted = env["service"].save_draft(None, data(env, [(env["item"], "2")], to=env["virtual"]), post=True)
    revoke = remote_reader(*codes)
    screen = make(new=False)
    for tid, value in ((draft, "411"), (posted, "274")):
        assert screen.load(tid)
        screen._refresh_review()
        for column in (C_COST, C_VALUE):
            assert screen.lines_table.isColumnHidden(column) is not price
        assert ("137" in all_text(screen)) is price and (value in all_text(screen)) is price
        assert screen.cost_panel.isVisibleTo(screen) is panel
        assert "ناقص" not in all_text(screen)
    if panel:                                                                         # اتسحبت الصلاحية والشاشة مفتوحة
        for code in codes[1:]:
            revoke(code)
        screen.load(draft)
        screen._refresh_review()
        screen._on_row(0)
        assert "137" not in all_text(screen) and "411" not in all_text(screen) and prices(screen) == []


def test_revoked_user_does_not_read_the_cost_in_messages(env, make, remote_reader):
    buy(env, 1, 5, "137")
    tid = env["service"].save_draft(None, data(env, [(env["item"], "9")]))
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.edit")
    screen = make(new=False)
    screen.load(tid)
    screen._refresh_review()
    assert "137" in screen.lines_table.item(0, 1).text()
    revoke(f"{PERM}.edit")
    screen._refresh_review()
    text = all_text(screen)
    assert "✖" in text and "رصيد سعر التكلفة" in text and "137" not in text


def test_service_hides_the_cost_from_a_viewer(env, remote_reader):
    s = env["service"]
    buy(env, 1, 50, "137")
    sent = data(env, [(env["item"], "3")], to=env["virtual"])
    tid = s.save_draft(None, sent, post=True)
    ask = {k: sent[k] for k in ("from_warehouse_id", "to_warehouse_id", "from_kind", "to_kind", "transfer_date")}
    assert s.review_saved(tid)["value"] == 411 and s.review_saved(tid)["entry"]
    remote_reader(f"{PERM}.view")
    review = s.review_saved(tid)
    assert "layer_cost" not in s.get_transfer(tid)["lines"][0]
    assert not {"layer_cost", "value"} & set(review["stock"][0])
    assert review["value"] is None and review["entry"] is None
    assert not [t for t in review["checks"] if "137" in t[1] or "411" in t[1]]
    with pytest.raises(PermissionDenied):
        s.cost_choices_many([env["item"]], **ask)


def test_poster_without_cost_access_can_post(env, make, remote_reader):
    """عرض وترحيل بس: السعر مخفي، والمراجعة بأسعار التحويل المحفوظة."""
    buy(env, 1, 5, "137")
    full = env["service"].save_draft(None, data(env, [(env["item"], "2")], to=env["virtual"]))
    over = env["service"].save_draft(None, data(env, [(env["item"], "9")]))
    bare = env["service"].save_draft(None, data(env, [(env["item"], "1")], cost=None))
    remote_reader(f"{PERM}.view", f"{PERM}.post")
    screen = make(new=False)
    for tid in (over, bare):
        screen.load(tid)
        screen.post_transfer()
        assert screen.current_record["status"] == "draft" and "137" not in "".join(env["shown"])
    screen.load(full)
    screen._refresh_review()
    assert "جاهز" in screen.review_title.text()
    screen.post_transfer()
    assert screen.current_record["status"] == "posted" and qty_at(env, env["main"]) == 3, env["shown"]
    assert "137" not in "".join(env["shown"]) and "274" not in "".join(env["shown"])


@pytest.mark.parametrize("codes, price", [
    ((f"{PERM}.view", f"{PERM}.export", "sales.sales_invoices.show_cost"), True), ((f"{PERM}.view", f"{PERM}.export"), False)])
def test_export_has_the_cost_for_who_sees_it(env, make, remote_reader, tmp_path, monkeypatch, codes, price):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog

    buy(env, 1, 50, "137")
    tid = env["service"].save_draft(None, data(env, [(env["item"], "3")]))
    remote_reader(*codes)
    screen = make(new=False)
    screen.load(tid)
    path = tmp_path / "transfer.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    screen.export_excel()
    rows = [[str(c.value) for c in row] for row in load_workbook(path).active.iter_rows()]
    assert "رقم الصنف" in rows[0] and "كابل نحاس" in rows[1] and "50 ← 47" in rows[1]
    assert ("137.00" in rows[1] and "411.00" in rows[1]) is price and ("القيمة" in rows[0]) is price


def test_search_opens_on_every_transfer(env, make):
    """«🔍 بحث» = كل التحويلات في كل السنين، والمختار بيتفتح — وهو مقفول وقت التعديل."""
    s = env["service"]
    buy(env, 1, 50, "137", d=D1.replace(year=2025))
    old = s.save_draft(None, data(env, [(env["item"], "3")], d=D1.replace(year=2025)), post=True)
    s.save_draft(None, data(env, [(env["item"], "1")], to=env["main"], tk="statement"))
    screen = make(new=False)
    dialog = screen._search_dialog()
    assert len(dialog.table.rows) == 2 and "2 تحويل" in dialog.count.text()
    shown = [dialog.table.item(r, c).text() for r in range(2) for c in range(dialog.table.columnCount())]
    assert "مخزن الفرع" in shown and "بين مخزنين" in shown and "فاتورة ← بيان" in shown and "137" not in "".join(shown)
    dialog.keyword.setText("كابل")
    assert len(dialog.table.rows) == 2
    dialog.status.setCurrentIndex(dialog.status.findData("posted"))
    dialog._choose()
    assert dialog.selected_id == old
    dialog.deleteLater()
    assert screen.find_button.isEnabled() and "بحث" in screen.find_button.text()
    screen.new_record()
    assert not screen.find_button.isEnabled()


# ---- من المراجعة المستقلة (2026-12-24) -------------------------------------------------------------
def test_price_of_one_item_is_never_offered_for_another(env, make):
    """سطر الصنف الأول مفتوح، والكارت اتغيّر لصنف تاني، والمخزن اتغيّر ← لوحة التاني من غير سعر الأول."""
    buy(env, 1, 9, "20")
    buy(env, 2, 9, "7", it=env["item2"])
    buy(env, 3, 9, "8", it=env["item2"])
    env["service"].save_draft(None, data(env, [(env["item"], "3"), (env["item2"], "3")], to=env["virtual"]), post=True)
    screen = make(to=env["main"])
    place(screen, "from", env["virtual"])
    add(screen, env["item"], 20, "1")
    screen._on_row(0)
    screen.item_edit.set_value(env["item2"])
    place(screen, "to", env["branch"])
    assert [c for c, _q in prices(screen)] == [7, 8] and screen.cost_panel.cost() is None


def test_swapping_around_the_same_warehouse_rechecks(env, make, monkeypatch):
    """وهمي ← رئيسي ثم العكس: نفس المخزن بس الاتجاه اتقلب."""
    buy(env, 1, 4, "20")
    buy(env, 2, 5, "25")
    env["service"].save_draft(None, data(env, [(env["item"], "4")], to=env["virtual"], cost="20"), post=True)
    no_negative(monkeypatch)
    screen = make(to=env["main"])
    place(screen, "from", env["virtual"])
    add(screen, env["item"], 20, "1")
    screen.item_edit.set_value(env["item"])
    assert [c for c, _q in prices(screen)] == [20, 25]
    screen.swap_button.click()
    assert costs(screen) == [25] and "السطور: 1" in env["shown"][-1] and [c for c, _q in prices(screen)] == [25]
    screen.swap_button.click()
    assert [c for c, _q in prices(screen)] == [20, 25]


def test_costless_route_clears_the_open_price(env, make):
    other = env["db"].fetch_value("INSERT INTO inv.warehouses (seq, name_ar, is_virtual) VALUES "
                                  "((SELECT max(seq) + 1 FROM inv.warehouses), 'وهمي آخر', true) RETURNING id")
    buy(env, 1, 10, "137")
    screen = make(to=other)
    add(screen, env["item"], 137)
    screen._on_row(0)
    place(screen, "from", env["virtual"])
    assert screen.cost_panel.cost_edit.text() == "" and screen.cost_panel.cost() is None


@pytest.mark.parametrize("negative", [False, True])
def test_review_sees_a_later_kind_change(env, monkeypatch, negative):
    """تحويل فاتورة ← بيان مترحّل بعد تاريخنا بيتكسر لو خرّجنا أكتر من الفاضل ← المراجعة بتقول، والترحيل بيرفض."""
    s = env["service"]
    buy(env, 1, 10, "20", d=D1)
    s.save_draft(None, data(env, [(env["item"], "8")], to=env["main"], tk="statement", d=D3), post=True)
    if not negative:
        no_negative(monkeypatch)
    for to, tk in ((env["virtual"], "invoice"), (env["main"], "statement")):
        late = data(env, [(env["item"], "5")], to=to, tk=tk, d=D2, cost="20")
        assert not s.review(late)["ready"] and s.review(late)["lines"][1][0] == "no"
        with pytest.raises(BusinessError):
            s.save_draft(None, late, post=True)
        fine = data(env, [(env["item"], "1")], to=to, tk=tk, d=D2, cost="20")
        assert s.review(fine)["ready"], s.review(fine)["checks"]
        s.save_draft(None, fine, post=True)


def test_refusal_messages_hide_the_cost(env, remote_reader):
    """إلغاء ترحيل تحويل بضاعته اتباعت، وترحيل بضاعته خدها جهاز تاني."""
    s = env["service"]
    buy(env, 1, 10, "137")
    sold = s.save_draft(None, data(env, [(env["item"], "4")]), post=True)
    sell(env, 9, "4", env["branch"], cost="137")
    over = s.save_draft(None, data(env, [(env["item"], "9")], cost="137"))
    crossing = s.save_draft(None, data(env, [(env["item"], "9")], to=env["main"], tk="statement", cost="137"))
    remote_reader(f"{PERM}.view", f"{PERM}.post", f"{PERM}.unpost")
    for refused in (lambda: s.unpost(sold), lambda: s.post(over), lambda: s.post(crossing)):
        with pytest.raises(BusinessError) as error:
            refused()
        text = str(error.value)
        assert "كابل نحاس" in text and "137" not in text and not [w for w in SLANG if w in text], text


def test_stopped_item_is_refused_before_saving(env, make):
    """الموقوف: المسودة المحفوظة زي ما هي بتترحّل، والتحويل اللي هيتحفظ من جديد لأ — والمراجعة بتقول نفس الكلام."""
    s = env["service"]
    buy(env, 1, 10, "20")
    tid = s.save_draft(None, data(env, [(env["item"], "2")]))
    env["db"].execute("UPDATE inv.items SET is_active = false WHERE id = %s", [env["item"]])
    screen = make(new=False)
    screen.load(tid)
    assert screen._review["ready"]
    screen.edit_record()
    assert not screen._review["ready"] and "موقوف" in screen.checks_label.text()
    screen.cancel()
    screen.post_transfer()
    assert screen.current_record["status"] == "posted", env["shown"]


def test_saved_transfer_is_reviewed_with_its_saved_factor(env):
    """معامل الوحدة اتغيّر بعد الحفظ: الترحيل بالمحفوظ، فالمراجعة زيه."""
    db, s = env["db"], env["service"]
    unit = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    db.execute("INSERT INTO inv.item_units (item_id, unit_id, factor) VALUES (%s, %s, 12)", [env["item"], unit])
    buy(env, 1, 50, "10")
    tid = s.save_draft(None, data(env, [(env["item"], "2", unit)]))
    db.execute("UPDATE inv.item_units SET factor = 6 WHERE item_id = %s", [env["item"]])
    before = s.review_saved(tid)
    s.post(tid)
    after = s.review_saved(tid)
    assert (before["stock"][0]["qty"], before["value"]) == (after["stock"][0]["qty"], after["value"]) == (24, 240)
    assert qty_at(env, env["branch"]) == 24


def test_deleted_warehouse_is_a_clear_message(env, make):
    buy(env, 1, 10, "20")
    screen = make()
    add(screen, env["item"], 20)
    gone = env["db"].fetch_value("INSERT INTO inv.warehouses (seq, name_ar) VALUES "
                                 "((SELECT max(seq) + 1 FROM inv.warehouses), 'محذوف') RETURNING id")
    screen._reload_choices()
    env["db"].execute("DELETE FROM inv.warehouses WHERE id = %s", [gone])
    place(screen, "from", gone)
    assert "المخزن غير موجود" in env["shown"][-2] and "غير متوقع" not in "".join(env["shown"])
    assert "المخزن غير موجود" in screen.checks_label.text()


def test_costless_lines_show_no_value(env, make):
    """نفس الصنف بسعرين، وبعدها المخزنين بقوا وهميين: من غير سعر ولا قيمة في أي سطر."""
    from app.ui.screens.stock_transfers_screen import C_COST, C_VALUE

    other = env["db"].fetch_value("INSERT INTO inv.warehouses (seq, name_ar, is_virtual) VALUES "
                                  "((SELECT max(seq) + 1 FROM inv.warehouses), 'وهمي آخر', true) RETURNING id")
    buy(env, 1, 10, "20")
    buy(env, 2, 10, "25")
    screen = make(to=other)
    add(screen, env["item"], 20, "1")
    add(screen, env["item"], 25, "2")
    place(screen, "from", env["virtual"])
    assert cells(screen, C_COST) == cells(screen, C_VALUE) == ["—", "—"]


def test_enter_in_the_search_opens_the_transfer(env, make):
    buy(env, 1, 10, "20")
    tid = env["service"].save_draft(None, data(env, [(env["item"], "2")]))
    dialog = make(new=False)._search_dialog()
    dialog.show()
    QTest.keyClick(dialog.keyword, Qt.Key_Return)
    assert dialog.selected_id == tid
    dialog.deleteLater()


def test_long_name_does_not_hide_the_warning(env, make):
    long = item(env["db"], ("كابل نحاس مسلح مقاس كبير جدًا بوصف طويل " * 4).strip())
    buy(env, 1, 1, "20", it=long)
    screen = make()
    screen.resize(1130, 690)
    screen.show()
    add(screen, long, 20, "5")
    QApplication.processEvents()
    screen._refresh_review()
    table = screen.lines_table
    text = table.item(0, 1).text()
    need = table.fontMetrics().boundingRect(0, 0, table.columnWidth(1) - 6, 9999, Qt.TextWordWrap, text).height()
    assert "رصيد سعر التكلفة" in text and table.rowHeight(0) >= need
    assert screen.from_wh.toolTip() == screen.from_wh.currentText() != ""


def test_line_hint_follows_the_mode(env, make):
    buy(env, 1, 10, "20")
    tid = env["service"].save_draft(None, data(env, [(env["item"], "2")]))
    screen = make(new=False)
    screen.load(tid)
    assert "اضغط على سطر" not in screen.lines_hint.text()
    screen.edit_record()
    assert "اضغط على سطر" in screen.lines_hint.text()
    screen.cancel()
    assert "اضغط على سطر" not in screen.lines_hint.text()


def test_queries_do_not_grow_with_the_lines(env):
    """30 صنف بنفس عدد الاستعلامات بتاع صنف واحد: القوايم والمراجعة، في الاتجاهين."""
    s, db = env["service"], env["db"]
    ids = [env["item"], *(item(db, f"صنف {n}") for n in range(29))]
    for n, it in enumerate(ids[:20]):
        buy(env, n + 1, 10, "20", it=it)
    s.save_draft(None, data(env, [(it, "2") for it in ids[:20]], to=env["virtual"]), post=True)

    def count(action):
        real, seen = type(db)._run, []
        type(db)._run = lambda self, *a, **k: (seen.append(1), real(self, *a, **k))[1]
        try:
            action()
        finally:
            type(db)._run = real
        return len(seen)

    for frm, to in ((env["main"], env["branch"]), (env["virtual"], env["main"]), (env["main"], env["virtual"])):
        sent = data(env, [], frm=frm, to=to)
        route = {k: sent[k] for k in ("from_warehouse_id", "to_warehouse_id", "from_kind", "to_kind", "transfer_date")}

        def review(items):
            return lambda: s.review({**sent, "lines": [{"item_id": i, "qty": "1", "layer_cost": "20"} for i in items]})

        assert count(lambda: s.cost_choices_many(ids, **route)) <= count(lambda: s.cost_choices_many(ids[-1:], **route)) + 1
        assert count(review(ids)) <= count(review(ids[:1])) + 2


# ---- الكلام والمقاس ------------------------------------------------------------------------
def test_texts_are_formal_arabic(env, make):
    s = env["service"]
    buy(env, 1, 10, "20")
    virtual, none = env["virtual"], [(env["item"], "1")]
    texts = []
    for sent in (data(env, []), data(env, none), data(env, none, cost=None), data(env, [(env["item"], "99")]),
                 data(env, [(env["item"], "0")]), data(env, none, to=env["main"]), data(env, none, to=virtual),
                 data(env, none, to=env["main"], tk="statement"), data(env, [(env["item"], "99")], to=env["main"], tk="statement"),
                 {**data(env, none), "from_warehouse_id": None}, {**data(env, none), "to_warehouse_id": None},
                 data(env, none, d=D1.replace(year=2030), cost="20")):
        review = s.review(sent)
        texts += [t for _l, t in review["checks"]] + [t for _l, t in review["lines"].values()]
    assert len(texts) > 25 and not [t for t in texts if any(w in t for w in SLANG)]
    screen = make()
    add(screen, env["item"], 20, "2")
    assert not [t for t in all_text(screen).split("\n") if any(w in t for w in SLANG)]


def test_table_is_read_only_and_filled_without_measuring_every_cell(env, make, monkeypatch):
    buy(env, 1, 10, "20")
    screen = make()
    add(screen, env["item"], 20, "2")
    t, modes = screen.lines_table, set()
    assert t.editTriggers() == t.EditTrigger.NoEditTriggers
    header, real = t.horizontalHeader(), t.setItem
    monkeypatch.setattr(t, "setItem", lambda r, c, x: (modes.add(header.sectionResizeMode(c)), real(r, c, x)))
    screen._show_lines()
    assert modes == {QHeaderView.Fixed} and header.sectionResizeMode(1) == QHeaderView.Stretch


def test_nothing_is_cut_on_a_small_screen(env, make):
    buy(env, 1, 5000, "9999.55")
    buy(env, 2, 5000, "8888.55")
    screen = make(to=env["virtual"])
    add(screen, env["item"], 9999.55, "1500")
    screen._on_row(0)
    size = screen.minimumSizeHint()
    assert size.width() <= 1366 and size.height() <= 700, size
    screen.resize(1366, 700)
    screen.show()
    QApplication.processEvents()
    for label in (screen.info_label, screen.checks_label, screen.entry_label, screen.total_label, screen.lines_hint,
                  screen.type_label, screen.status_label, screen.review_title):
        if label.isVisible() and label.text():
            assert label.height() >= (label.heightForWidth(label.width()) if label.wordWrap() else label.sizeHint().height())
            assert label.wordWrap() or label.width() >= label.sizeHint().width()
    table = screen.lines_table
    metrics = table.fontMetrics()
    for column in range(2, table.columnCount()):
        assert table.columnWidth(column) >= metrics.horizontalAdvance(table.item(0, column).text()), column
