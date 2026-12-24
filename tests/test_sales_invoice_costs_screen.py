"""شاشة «فاتورة البيع» بسعر التكلفة المختار (المرحلة 7 — النموذج 2 «لوحة الأسعار ظاهرة دائمًا»):
الصنف ← نوع البضاعة ← سعر التكلفة ← سعر البيع ← الكمية · الأسعار اللي عليها رصيد بس · الرصيد بينقص باللي اتضاف في نفس
الفاتورة · تخطي الرصيد بالصلاحية · التكرار والتعديل من تحت والاختيار المتعدد · السعر مخفي عن اللي بيعرض بس · الصرف الوهمي
من غير لوحة."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.services.stock_ledger_service import NO_COST
from tests.test_sales_invoices import (  # noqa: F401 - env و qapp = fixtures
    D1,
    PERM,
    box_unit,
    buy,
    by_role,
    data,
    deny,
    entry,
    env,
    item,
    layers,
    line,
    qapp,
)


@pytest.fixture()
def make(env):  # noqa: F811
    """شاشة جديدة (وبتتقفل لوحدها في الآخر)."""
    from app.ui.screens.sales_invoices_screen import SalesInvoicesScreen

    opened = []

    def build(new=True, cls=SalesInvoicesScreen, service=None):
        screen = cls(service=service or env["service"])
        opened.append(screen)
        if new:
            screen.new_record()
            screen.customer_edit.set_value(env["cust"])
        return screen

    yield build
    for screen in opened:
        screen.mode = "view"
        screen.close()
        screen.deleteLater()


def prices(screen):
    """اللي ظاهر في اللوحة: (السعر، الرصيد المتبقي)."""
    panel = screen.cost_panel
    return [(r["cost"], r["qty"]) for r in panel._shown] if panel.list.isVisibleTo(panel) else []


def pick(screen, cost):
    """ضغطة على السعر في اللوحة."""
    panel = screen.cost_panel
    at = next(i for i in range(panel.list.count()) if panel.list.item(i).data(Qt.UserRole) == D(str(cost)))
    panel.list.itemClicked.emit(panel.list.item(at))


def add(screen, item_id, cost=None, qty="1", price=None):
    screen.item_edit.set_value(item_id)
    if cost is not None and screen.cost_panel.cost() != D(str(cost)):
        pick(screen, cost)
    screen.add_qty.setText(qty)
    if price is not None:
        screen.add_price.setText(price)
    screen.add_line()


# ---- اللوحة والاختيار ------------------------------------------------------------------
def test_panel_lists_only_stocked_costs(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="4", price="105")
    buy(env, qty="12", price="200")
    env["service"].save_draft(None, data(env, [line(env, qty="4", cost="105")]), post=True)      # 105 خلص
    screen = make()
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [(100, 5), (200, 12)] and screen.cost_panel.cost() is None
    assert "كابل نحاس" in screen.cost_panel.caption_label.full and "17" in screen.info_label.text()
    screen.item_edit.set_value(env["svc"])                                                      # الخدمي مالوش تكلفة
    assert prices(screen) == [] and "خدمي" in screen.cost_panel.note_label.text()


def test_user_example_cost_100_times_10_books_1000(env, make):
    """مثال المستخدم: اخترت 100 وبعت 10 ← تكلفة البضاعة المباعة 1,000 في القيد."""
    buy(env, qty="10", price="100")
    buy(env, qty="5", price="115")
    screen = make()
    add(screen, env["item"], cost=100, qty="10", price="200")
    assert screen._lines[0]["layer_cost"] == 100
    screen.post_invoice()
    assert screen.current_record["status"] == "posted", env["shown"]
    roles = by_role(entry(env["db"], "sales_invoice", screen.current_id))
    assert roles["cogs"] == [(D("1000.00"), 0)] and roles["inventory"] == [(0, D("1000.00"))]
    screen.new_record()
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [(115, 5)]                                    # السعر اللي خلص اختفى
    assert screen.cost_panel.cost() == 115                                 # والسعر الوحيد بيتختار لوحده


def test_panel_follows_purchase_sale_and_return(env, make, monkeypatch):
    from app.services.sales_return_service import SalesReturnService

    def now():
        screen.item_edit.set_value(None)
        screen.item_edit.set_value(env["item"])
        return prices(screen)

    deny(monkeypatch, "negative")
    buy(env, qty="5", price="100")
    screen = make()
    assert now() == [(100, 5)]
    buy(env, qty="3", price="100")                                                     # شراء بنفس السعر
    assert now() == [(100, 8)]
    sale = env["service"].save_draft(None, data(env, [line(env, qty="8")]), post=True)
    assert now() == [] and "لا يوجد رصيد" in screen.info_label.text()
    SalesReturnService(env["db"]).save_draft(None, {
        "return_date": D1, "customer_id": env["cust"], "warehouse_id": env["main"], "currency_code": "EGP",
        "lines": [{"source_line_id": env["service"].get_invoice(sale)["lines"][0]["id"], "qty": "2"}]}, post=True)
    assert now() == [(100, 2)]                                                         # رجع لنفس السعر


def test_enter_walks_item_kind_cost_price_quantity(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="12", price="200")
    screen = make()
    screen.show()
    screen.activateWindow()
    QApplication.processEvents()
    focus = QApplication.focusWidget
    screen.item_edit.setFocus()
    screen.item_edit.setText("كابل")                                      # QTest.keyClicks بتقفل بايثون مع الحروف العربي
    QTest.keyClick(screen.item_edit, Qt.Key_Return)
    QApplication.processEvents()
    assert screen.item_edit.currentData() == env["item"] and focus() is screen.add_kind
    QTest.keyClick(screen.add_kind, Qt.Key_Return)
    assert focus() is screen.cost_panel.cost_edit
    QTest.keyClick(screen.cost_panel.cost_edit, Qt.Key_Return)            # لسه مااختارش ← مايتنقلش
    assert focus() is screen.cost_panel.cost_edit and screen.cost_panel.cost() is None
    QTest.keyClicks(screen.cost_panel.cost_edit, "2")
    QTest.keyClick(screen.cost_panel.cost_edit, Qt.Key_Return)
    assert focus() is screen.add_price and screen.cost_panel.cost() == 200
    QTest.keyClick(screen.add_price, Qt.Key_Return)
    assert focus() is screen.add_qty and screen._lines == []
    QTest.keyClicks(screen.add_qty, "3")                                  # النص متحدد ← الكتابة بتمسحه
    QTest.keyClick(screen.add_qty, Qt.Key_Return)
    assert [(ln["layer_cost"], ln["qty"]) for ln in screen._lines] == [(200, 3)] and focus() is screen.item_edit


def test_balance_drops_by_lines_of_the_same_invoice(env, make):
    box = box_unit(env, 12)
    buy(env, qty="30", price="100")
    buy(env, qty="5", price="200")
    screen = make()
    screen.refresh_screen()
    screen.new_record()
    screen.item_edit.set_value(env["item"])
    screen._set_combo(screen.add_unit, box)
    pick(screen, 100)
    screen.add_qty.setText("2")                                                       # كرتونتين = 24 قطعة
    screen.add_line()
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [(100, 6), (200, 5)]
    pick(screen, 100)
    assert screen.cost_panel.available() == 6
    screen.add_qty.setText("6")
    screen.add_line()
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [(200, 5)] and screen.cost_panel.cost() == 200           # 100 اتحجز كله في الفاتورة
    screen._on_row(0, 0)                                                             # السطر نفسه مابينقصش من رصيده
    assert prices(screen) == [(100, 24), (200, 5)] and screen.cost_panel.cost() == 100


# ---- النوع والمخزن -------------------------------------------------------------------------
def test_changing_kind_or_warehouse_reloads_costs(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="6", price="110")
    buy(env, qty="7", price="90", kind="statement")
    buy(env, qty="8", price="80", wh=env["branch"])
    screen = make()
    screen.item_edit.set_value(env["item"])
    pick(screen, 110)
    screen._set_combo(screen.add_kind, "statement")
    assert prices(screen) == [(90, 7)] and screen.cost_panel.cost() == 90
    screen._set_combo(screen.add_kind, "invoice")
    assert prices(screen) == [(100, 5), (110, 6)] and screen.cost_panel.cost() is None
    screen._set_combo(screen.add_wh, env["branch"])
    assert prices(screen) == [(80, 8)] and screen.cost_panel.cost() == 80


def test_header_kind_and_warehouse_touch_new_lines_only(env, make, monkeypatch):
    deny(monkeypatch, "negative")
    buy(env, qty="5", price="100")
    buy(env, qty="7", price="90", kind="statement")
    buy(env, qty="8", price="80", wh=env["branch"])
    screen = make()
    add(screen, env["item"], qty="2")
    screen._set_combo(screen.kind_combo, "statement")
    screen._set_combo(screen.wh_combo, env["branch"])
    first = screen._lines[0]
    assert (first["stock_kind"], first["layer_cost"], first["warehouse_id"]) == ("invoice", 100, env["main"])
    screen.item_edit.set_value(env["item"])
    assert (screen.add_kind.currentData(), screen.add_wh.currentData()) == ("statement", env["branch"])
    assert prices(screen) == []                                                       # «بيان» مالوش رصيد في الفرع
    screen._set_combo(screen.wh_combo, env["main"])
    assert screen.cost_panel.cost() == 90
    screen.add_line()
    assert [(ln["stock_kind"], ln["layer_cost"]) for ln in screen._lines] == [("invoice", 100), ("statement", 90)]
    screen.save()
    rec = screen.current_record
    assert [ln["stock_kind"] for ln in rec["lines"]] == ["invoice", "statement"] and rec["vat_amount"] == 0


def test_kind_changes_inside_the_table(env, make):
    from app.ui.screens.sales_invoices_screen import C_COST, C_KIND

    buy(env, qty="5", price="100")
    buy(env, qty="7", price="90", kind="statement")
    screen = make()
    add(screen, env["item"], qty="2")
    combo = screen.lines_table.cellWidget(0, C_KIND)
    combo.setCurrentIndex(combo.findData("statement"))
    assert (screen._lines[0]["stock_kind"], screen._lines[0]["layer_cost"]) == ("statement", 90)
    screen._refresh_review()
    assert screen.lines_table.item(0, C_COST).text() == "90.00"
    buy(env, qty="1", price="101")
    combo = screen.lines_table.cellWidget(0, C_KIND)
    combo.setCurrentIndex(combo.findData("invoice"))
    screen._refresh_review()
    assert screen._lines[0]["layer_cost"] is None                                     # سعرين ← المستخدم يختار
    assert screen.lines_table.item(0, C_COST).text() == "اختر السعر"


def test_invoice_date_reloads_costs(env, make):
    from PySide6.QtCore import QDate

    buy(env, qty="5", price="100")
    buy(env, qty="4", price="105", d=dt.date(2026, 6, 1))
    screen = make()
    screen.item_edit.set_value(env["item"])
    assert len(prices(screen)) == 2
    screen.date_edit.setDate(QDate(2026, 3, 1))
    assert prices(screen) == [(100, 5)]                                               # 105 لسه ماكانتش دخلت


# ---- تخطي الرصيد ------------------------------------------------------------------------------
def test_quantity_over_layer_shows_message(env, make, monkeypatch):
    from app.ui.screens.sales_invoices_screen import C_QTY, C_UNIT

    box = box_unit(env, 12)
    buy(env, qty="5", price="100")
    buy(env, qty="50", price="200")
    deny(monkeypatch, "negative")
    screen = make()
    screen.refresh_screen()
    screen.new_record()
    add(screen, env["item"], cost=100, qty="7")
    assert screen._lines == [] and "100" in env["shown"][-1] and "من غير رصيد" in env["shown"][-1]
    assert screen.add_qty.text() == "7" and screen.cost_panel.cost() == 100           # اللي اتكتب زي ما هو
    assert "✖" in screen.info_label.text()
    screen.add_qty.setText("3")
    assert "✖" not in screen.info_label.text() and "2" in screen.info_label.text()    # يبقى 2
    screen.add_line()
    add(screen, env["item"], cost=100, qty="3", price="160")                          # 3 + 3 أكبر من 5
    assert len(screen._lines) == 1
    screen.clear_entry()
    env["shown"].clear()
    screen.lines_table.item(0, C_QTY).setText("6")                                    # ومن الجدول نفسه
    assert screen._lines[0]["qty"] == 3 and len(env["shown"]) == 1
    screen._refresh_review()
    assert screen.lines_table.item(0, C_QTY).text() == "3"
    combo = screen.lines_table.cellWidget(0, C_UNIT)
    combo.setCurrentIndex(combo.findData(box))                                        # 3 كراتين = 36
    assert screen._lines[0]["unit_id"] != box and len(env["shown"]) == 2


def test_permission_allows_over_balance_with_a_warning(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="50", price="200")
    screen = make()                                                                   # المدير معاه «من غير رصيد»
    screen.item_edit.set_value(env["item"])
    pick(screen, 100)
    screen.add_qty.setText("7")
    assert "⚠" in screen.info_label.text() and "بصلاحيتك" in screen.info_label.text()
    screen.add_line()
    screen._refresh_review()
    assert screen._lines[0]["qty"] == 7 and screen._review["lines"][1][0] == "warn"
    screen.post_invoice()
    assert screen.current_record["status"] == "posted" and layers(env) == [(200, 50)]


def test_item_without_stock(env, make, monkeypatch):
    buy(env, qty="5", price="100")
    env["service"].save_draft(None, data(env, [line(env, qty="5")]), post=True)
    screen = make()
    screen.item_edit.set_value(env["item"])
    assert screen.cost_panel.cost() == 100 and "آخر سعر شراء" in screen.info_label.text()   # صاحب الصلاحية بس
    deny(monkeypatch, "negative")
    screen.item_edit.set_value(None)
    add(screen, env["item"])
    assert prices(screen) == [] and screen._lines == [] and "لا يوجد رصيد" in env["shown"][-1]
    screen.add_items([env["item"]])                                                   # المسودة تتحفظ من غيره
    screen._refresh_review()
    assert screen._review["lines"][1][0] == "no" and "لا يوجد رصيد" in screen._review["lines"][1][1]


def test_choice_is_required_before_adding(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    screen = make()
    add(screen, env["item"])
    assert screen._lines == [] and "اختر سعر التكلفة" in env["shown"][-1]


# ---- أكتر من صنف · تعديل السطر · التكرار ----------------------------------------------------------
def test_multi_pick_leaves_cost_empty_when_many(env, make):
    from app.ui.screens.sales_invoices_screen import C_COST

    third = item(env["db"], "مفتاح", price="30")
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    buy(env, env["item2"], qty="9", price="22")
    buy(env, third, qty="5", price="10")
    buy(env, third, qty="5", price="11")
    screen = make()
    screen.refresh_screen()
    screen.new_record()
    screen.customer_edit.set_value(env["cust"])
    assert screen.add_items([env["item"], env["item2"], env["svc"], third]) == 4
    assert [ln["layer_cost"] for ln in screen._lines] == [None, 22, None, None]
    assert screen.lines_table.item(0, C_COST).text() == "اختر السعر"
    assert screen.lines_table.item(1, C_COST).text() == "22.00" and screen.lines_table.item(2, C_COST).text() == "—"
    assert screen._sel == 0 and prices(screen) == [(100, 5), (200, 5)]                # اللوحة على أول سطر ناقص
    assert {i.row() for i in screen.lines_table.selectedItems()} == {0}
    screen.post_invoice()
    assert screen.mode == "new" and NO_COST in env["shown"][-1]                       # الترحيل يقف
    pick(screen, 200)                                                                # الضغطة بتتحط على السطر على طول
    assert screen._lines[0]["layer_cost"] == 200 and screen._sel == 3                 # وتنقل للناقص اللي بعده
    pick(screen, 11)
    assert screen._lines[3]["layer_cost"] == 11 and screen._sel == -1
    screen.post_invoice()
    assert screen.current_record["status"] == "posted", env["shown"]


def test_multi_pick_reads_costs_once(env, make, monkeypatch):
    ids = [item(env["db"], f"صنف {i}", price="10") for i in range(20)]
    for it in ids[:3]:
        buy(env, it, qty="5", price="7")
    screen = make()
    screen.refresh_screen()
    screen.new_record()
    screen.customer_edit.set_value(env["cust"])
    repo = env["service"].ledger.layer_repository
    calls = []
    real = repo.layers_many
    monkeypatch.setattr(repo, "layers_many", lambda *a, **k: calls.append(1) or real(*a, **k))
    alone, one = [], repo.layers
    monkeypatch.setattr(repo, "layers", lambda *a, **k: alone.append(1) or one(*a, **k))
    screen.add_items(ids)
    assert len(alone) == 1                                                            # اللوحة على أول سطر ناقص بس
    assert len(calls) == 2 and [ln["layer_cost"] for ln in screen._lines[:4]] == [7, 7, 7, None]   # الأسعار + المراجعة


def test_editing_a_line_from_below_keeps_its_cost(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    buy(env, qty="5", price="90", kind="statement")
    screen = make()
    screen.item_edit.set_value(env["item"])
    screen._set_combo(screen.add_kind, "statement")
    screen.add_line()
    add(screen, env["item"], cost=200, qty="2")
    screen._on_row(0, 0)
    assert (screen.add_kind.currentData(), screen.cost_panel.cost()) == ("statement", 90)
    screen._on_row(1, 0)
    assert screen.cost_panel.cost() == 200 and prices(screen) == [(100, 5), (200, 5)]
    screen.add_price.setText("333")
    screen.add_line()                                                                # «تحديث السطر»
    second = screen._lines[1]
    assert (second["stock_kind"], second["layer_cost"], second["unit_price"], second["qty"]) == ("invoice", 200, 333, 2)
    screen._on_row(1, 0)
    screen.add_qty.setText("4")
    pick(screen, 100)                          # فيه تعديل تاني لسه مااتأكدش ← السعر يستنى «تحديث السطر» معاه
    assert second["layer_cost"] == 200 and screen._sel == 1
    screen.add_line()
    assert (screen._lines[1]["layer_cost"], screen._lines[1]["qty"]) == (100, 4)
    screen._on_row(1, 0)
    pick(screen, 200)                                                                # من غير تعديل تاني ← على طول
    assert screen._lines[1]["layer_cost"] == 200


def test_same_item_with_other_cost_or_kind_is_another_line(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    screen = make()
    for cost, qty in ((100, "1"), (200, "1"), (100, "2")):
        add(screen, env["item"], cost=cost, qty=qty)
    assert [(ln["layer_cost"], ln["qty"]) for ln in screen._lines] == [(100, 3), (200, 1)]


def test_duplicate_drops_a_cost_that_ran_out(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="50", price="200")
    buy(env, env["item2"], qty="4", price="22")
    iid = env["service"].save_draft(None, data(env, [
        line(env, qty="5", cost="100"), line(env, qty="2", cost="200"), line(env, env["item2"], "1", "40", cost="22")]),
        post=True)
    buy(env, qty="9", price="300")
    screen = make(new=False)
    assert screen.load(iid)
    screen.duplicate_invoice()
    assert [ln["layer_cost"] for ln in screen._lines] == [None, 200, 22]              # 100 خلص، وفيه سعرين غيره
    assert screen._sel == 0 and prices(screen) == [(200, 46), (300, 9)]               # 48 ناقص سطر الـ 2 في نفس الفاتورة
    assert screen._review["lines"][1][0] == "no"


def test_editing_a_converted_dispatch_fills_single_prices(env, make):
    from app.services.fake_dispatch_service import FakeDispatchService

    buy(env, qty="5", price="100")
    buy(env, env["item2"], qty="5", price="20")
    buy(env, env["item2"], qty="5", price="21")
    fake = FakeDispatchService(env["db"])
    did = fake.save_draft(None, data(env, [line(env, qty="2", cost=None), line(env, env["item2"], "1", "40", cost=None)],
                                     warehouse_id=env["virtual"]), post=True)
    screen = make(new=False)
    screen.load(fake.convert_to_invoice(did)["invoice_id"])
    assert [ln["layer_cost"] for ln in screen._lines] == [None, None]                 # العرض مابيغيّرش حاجة
    screen.edit_record()
    assert [ln["layer_cost"] for ln in screen._lines] == [100, None] and screen._sel == 1
    pick(screen, 21)
    screen.post_invoice()
    assert screen.current_record["status"] == "posted", env["shown"]


# ---- الأعمدة والصلاحيات والمقاس ----------------------------------------------------------------------
def test_table_columns_the_user_asked_for(env, make, tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog

    from app.ui.screens import sales_invoices_screen as m

    buy(env, qty="5", price="100")
    screen = make()
    add(screen, env["item"], qty="1")
    t = screen.lines_table
    assert "الربح" not in m.HEADERS
    shown = [m.HEADERS[c] for c in range(t.columnCount()) if not t.isColumnHidden(c)]
    assert shown == ["اسم الصنف", "نوع البضاعة", "سعر التكلفة", "الكمية", "السعر", "خصم %", "قبل الضريبة", "الضريبة",
                     "الإجمالي"]
    for box, column, field in ((screen.show_wh, m.C_WH, screen.add_wh), (screen.show_unit, m.C_UNIT, screen.add_unit)):
        assert not box.isChecked() and field.isVisibleTo(screen)                      # خانات «إضافة صنف» ظاهرة دائمًا
        box.setChecked(True)
        assert not t.isColumnHidden(column) and field.isVisibleTo(screen)
        box.setChecked(False)
        assert t.isColumnHidden(column) and field.isVisibleTo(screen)
    screen.save()
    path = tmp_path / "sale.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    screen.export_excel()
    headers = [c.value for c in load_workbook(path).active[1]]
    assert headers[0] == "رقم الصنف" and "سعر التكلفة" in headers                     # الكود يفضل في ملف الإكسل


@pytest.mark.parametrize("codes, price, profit, panel", [
    (("view", "create", "edit", "save"), True, False, True),
    (("view", "show_cost"), True, True, False),
    (("view",), False, False, False)])
def test_who_sees_cost_and_profit(env, make, remote_reader, codes, price, profit, panel):
    from app.ui.screens.sales_invoices_screen import C_COST

    buy(env, qty="5", price="100")
    iid = env["service"].save_draft(None, data(env, [line(env, qty="2")]), post=True)
    revoke = remote_reader(*(f"{PERM}.{c}" for c in codes))
    screen = make(new=False)
    assert screen.load(iid)
    assert screen.lines_table.isColumnHidden(C_COST) is not price
    assert screen.lines_table.item(0, C_COST).text() == ("100.00" if price else "")
    assert screen.profit_row.isVisibleTo(screen) is profit
    assert screen.cost_panel.isVisibleTo(screen) is panel
    screen._on_row(0, 0)
    assert prices(screen) == ([(100, 3)] if panel else [])
    if panel:                                                                         # اتسحبت الصلاحية والشاشة مفتوحة
        for code in codes[1:]:
            revoke(f"{PERM}.{code}")
        screen.load(iid)
        assert screen.lines_table.isColumnHidden(C_COST) and not screen.cost_panel.isVisibleTo(screen)
        assert prices(screen) == [] and screen.lines_table.item(0, C_COST).text() == ""


def test_lost_connection_keeps_the_invoice(env, make, monkeypatch):
    """السيرفر وقع وقت تحميل الأسعار: الفاتورة المفتوحة زي ما هي، واللوحة ترجع لما يرجع."""
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    screen = make()
    add(screen, env["item"], cost=100, qty="1")
    real = env["service"].cost_layers
    monkeypatch.setattr(env["service"], "cost_layers", lambda *a: (_ for _ in ()).throw(RuntimeError("انقطع الاتصال")))
    screen.item_edit.set_value(env["item"])
    assert prices(screen) == [] and "تعذّر" in screen.cost_panel.note_label.text() and len(screen._lines) == 1
    screen.add_line()
    assert len(screen._lines) == 1
    monkeypatch.setattr(env["service"], "cost_layers", real)
    screen._set_combo(screen.add_kind, "statement")
    screen._set_combo(screen.add_kind, "invoice")
    assert prices(screen) == [(100, 4), (200, 5)] and screen.isEnabled()


def test_screen_fits_1366x768(env, make):
    buy(env, qty="5", price="100")
    screen = make()
    for box in (screen.show_wh, screen.show_unit):
        box.setChecked(True)
    size = screen.minimumSizeHint()
    assert size.width() <= 1366 and size.height() <= 700, size


def test_fake_dispatch_has_quantities_only(env, make):
    from app.services.fake_dispatch_service import FakeDispatchService
    from app.ui.screens.fake_dispatches_screen import FakeDispatchesScreen
    from app.ui.screens.sales_invoices_screen import C_CODE, C_COST, C_KIND

    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    screen = make(cls=FakeDispatchesScreen, service=FakeDispatchService(env["db"]))
    assert not screen.cost_panel.isVisibleTo(screen) and not screen.add_kind.isVisibleTo(screen)
    assert not screen.cost_panel.cost_edit.isVisibleTo(screen) and not screen.cost_panel.balance_edit.isVisibleTo(screen)
    t = screen.lines_table
    assert t.isColumnHidden(C_COST) and t.isColumnHidden(C_KIND) and not t.isColumnHidden(C_CODE)
    screen.item_edit.set_value(env["item"])
    assert "المتاح" in screen.info_label.text() and "التكلفة" not in screen.info_label.text()
    screen.add_qty.setText("3")
    screen.add_line()
    assert len(screen._lines) == 1 and screen._lines[0]["layer_cost"] is None
    screen.kind_combo.setCurrentIndex(screen.kind_combo.findData("statement"))
    screen.post_invoice()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert screen.current_record["stock_kind"] == "statement"                          # من رصيد نوع الإذن


# ---- من مراجعة الكود (2026-12-24) -------------------------------------------------------------------
def two_lines(env, make, **kw):
    """فاتورة عليها سطرين لصنف ليه سعرين (100 و200)."""
    buy(env, qty="10", price="100")
    buy(env, qty="50", price="200")
    screen = make(**kw)
    add(screen, env["item"], cost=100, qty="2")
    add(screen, env["item"], cost=200, qty="1")
    return screen


def leave(screen, text):
    """كتب أول أرقام السعر وساب الخانة من غير Enter."""
    edit = screen.cost_panel.cost_edit
    edit.setText(text)
    edit.textEdited.emit(text)
    edit.editingFinished.emit()


def test_table_edit_reaches_the_open_entry(env, make):
    """السطر مفتوح تحت واتعدّل من الجدول: السعر اللي يتختار بعدها بيتحط عليه، والكمية مابترجعش."""
    from app.ui.screens.sales_invoices_screen import C_PRICE, C_QTY

    screen = two_lines(env, make)
    screen._on_row(0, 1)
    screen.lines_table.item(0, C_QTY).setText("4")
    screen.lines_table.item(0, C_PRICE).setText("170")
    assert (screen.add_qty.text(), screen.add_price.text()) == ("4", "170")
    pick(screen, 200)
    assert (screen._lines[0]["layer_cost"], screen._lines[0]["qty"]) == (200, 4)
    screen.post_invoice()
    cogs = by_role(entry(env["db"], "sales_invoice", screen.current_id))["cogs"]
    assert sum(debit for debit, _c in cogs) == D("1000.00"), env["shown"]             # 5 × 200


def test_price_shown_in_the_panel_is_never_posted_differently(env, make):
    """كمية تحت لسه مااتأكدتش ومعاها سعر جديد: الحفظ والترحيل يقفوا لحد «تحديث السطر»."""
    screen = two_lines(env, make)
    screen._on_row(0, 1)
    screen.add_qty.setText("3")
    pick(screen, 200)
    env["shown"].clear()
    screen.post_invoice()
    screen.save()
    assert screen.mode == "new" and len(env["shown"]) == 2 and all("تحديث السطر" in t for t in env["shown"])
    screen.add_line()
    screen.post_invoice()
    assert screen.current_record["status"] == "posted"
    assert [ln["layer_cost"] for ln in screen.current_record["lines"]] == [200, 200]


def test_leaving_the_cost_field_stays_on_the_same_line(env, make):
    buy(env, qty="10", price="100")
    buy(env, qty="50", price="200")
    screen = make()
    screen.add_items([env["item"]])
    screen.add_items([env["item"]])
    screen._select_row(0)
    leave(screen, "2")                                   # ساب الخانة ← السعر على السطر الأول، واللي مفتوح هو هو
    assert [ln["layer_cost"] for ln in screen._lines] == [200, None] and screen._sel == 0
    screen.remove_line()                                 # والحذف يحذف اللي المستخدم شايفه
    assert [ln["layer_cost"] for ln in screen._lines] == [None]
    screen._select_row(0)
    leave(screen, "2")
    env["shown"].clear()
    screen.add_line()                                    # «تحديث السطر» من غير رسالة غلط
    assert env["shown"] == [] and screen._lines[0]["layer_cost"] == 200


def test_panel_balance_follows_the_table(env, make, monkeypatch):
    from app.ui.screens.sales_invoices_screen import C_QTY

    buy(env, qty="10", price="100")
    buy(env, qty="5", price="200")
    deny(monkeypatch, "negative")
    screen = make()
    add(screen, env["item"], cost=100, qty="2")
    screen.item_edit.set_value(env["item"])
    pick(screen, 100)
    screen.add_qty.setText("8")
    assert screen.cost_panel.available() == 8
    screen.lines_table.item(0, C_QTY).setText("8")       # السطر الأول خد 8 من الـ 10
    assert screen.cost_panel.available() == 2 and "✖" in screen.info_label.text()
    screen.add_price.setText("155")
    screen.add_line()
    assert len(screen._lines) == 1 and "من غير رصيد" in env["shown"][-1]


def test_date_change_keeps_the_open_line_cost(env, make):
    from PySide6.QtCore import QDate

    buy(env, qty="5", price="100")
    buy(env, qty="4", price="105", d=dt.date(2026, 6, 1))
    screen = make()
    add(screen, env["item"], cost=105, qty="1")
    screen._on_row(0, 1)
    screen.date_edit.setDate(QDate(2026, 3, 1))                                       # قبل شراء 105
    assert screen.cost_panel.cost() == 105 and screen.cost_panel.available() == 0
    assert screen._lines[0]["layer_cost"] == 105


def test_stopped_item_and_warehouse_stay_on_their_line(env, make):
    db = env["db"]
    buy(env, qty="5", price="90", wh=env["branch"])
    buy(env, qty="5", price="95", wh=env["branch"])
    buy(env, qty="5", price="100")
    buy(env, env["item2"], qty="5", price="20")
    buy(env, env["item2"], qty="5", price="21")
    iid = env["service"].save_draft(None, data(env, [
        line(env, cost="90", warehouse_id=env["branch"]), line(env, env["item2"], "1", "40", cost=None)]))
    db.execute("UPDATE inv.warehouses SET is_active = false WHERE id = %s", [env["branch"]])
    db.execute("UPDATE inv.items SET is_active = false WHERE id = %s", [env["item2"]])
    screen = make(new=False)
    screen.load(iid)
    screen.edit_record()
    assert screen._sel == 1 and prices(screen) == [(20, 5), (21, 5)]                  # الصنف الموقوف ليه أسعار
    pick(screen, 21)
    assert screen._lines[1]["layer_cost"] == 21
    screen._on_row(0, 1)
    assert screen.add_wh.currentData() == env["branch"] and prices(screen) == [(90, 5), (95, 5)]
    pick(screen, 95)
    assert (screen._lines[0]["layer_cost"], screen._lines[0]["warehouse_id"]) == (95, env["branch"])


def test_price_edit_works_while_costs_cannot_load(env, make, monkeypatch):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    deny(monkeypatch, "negative")
    screen = make()
    add(screen, env["item"], cost=100, qty="2")
    monkeypatch.setattr(env["service"], "cost_layers", lambda *a: (_ for _ in ()).throw(RuntimeError("انقطع الاتصال")))
    screen._on_row(0, 1)
    screen.add_price.setText("170")
    screen.add_line()
    assert (screen._lines[0]["unit_price"], screen._lines[0]["layer_cost"]) == (170, 100)
    screen._on_row(0, 1)
    screen.add_qty.setText("4")                                                       # زيادة: لازم الرصيد
    screen.add_line()
    assert screen._lines[0]["qty"] == 2 and "تعذّر" in env["shown"][-1]


def test_last_price_left_goes_on_the_line(env, make):
    buy(env, qty="1", price="100")
    buy(env, qty="50", price="200")
    screen = make()
    screen.add_items([env["item"]])
    screen.add_items([env["item"]])
    screen._select_row(0)
    pick(screen, 100)                                    # 100 خلص ← السطر التاني مالوش غير 200
    assert [ln["layer_cost"] for ln in screen._lines] == [100, 200] and screen._sel == -1


def test_typed_new_item_survives_a_table_change(env, make):
    from app.ui.screens.sales_invoices_screen import C_KIND

    screen = two_lines(env, make)
    screen.item_edit.set_value(env["svc"])
    screen.add_qty.setText("7")
    combo = screen.lines_table.cellWidget(0, C_KIND)
    combo.setCurrentIndex(combo.findData("statement"))
    assert screen._lines[0]["stock_kind"] == "statement"
    assert screen.item_edit.currentData() == env["svc"] and screen.add_qty.text() == "7" and screen._sel == -1


def test_revoked_user_does_not_read_the_cost_in_messages(env, make, remote_reader):
    from app.ui.screens.sales_invoices_screen import C_NAME

    buy(env, qty="5", price="137")
    iid = env["service"].save_draft(None, data(env, [line(env, qty="9", cost="137")]))
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.edit")
    screen = make(new=False)
    screen.load(iid)
    assert "137" in screen.lines_table.item(0, C_NAME).text()
    revoke(f"{PERM}.edit")
    screen._refresh_review()
    assert "137" not in screen.lines_table.item(0, C_NAME).text() + screen.review_label.toolTip()


def test_stopped_tax_stays_on_its_line(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    iid = env["service"].save_draft(None, data(env, [line(env, cost=None)]))
    tax = env["service"].get_invoice(iid)["lines"][0]["tax_code_id"]
    assert tax
    env["db"].execute("ALTER TABLE acc.tax_codes DISABLE TRIGGER USER")       # القاعدة بتمنع وقف كود مستعمل على عميل أو صنف
    env["db"].execute("UPDATE acc.tax_codes SET is_active = false WHERE id = %s", [tax])
    screen = make(new=False)
    screen.load(iid)
    screen.edit_record()
    pick(screen, 100)
    assert (screen._lines[0]["layer_cost"], screen._lines[0]["tax_code_id"]) == (100, tax)


def test_outage_leaves_the_invoice_header(env, make, monkeypatch):
    buy(env, qty="5", price="100")
    iid = env["service"].save_draft(None, data(env, [line(env, qty="1")]))
    screen = make(new=False)
    screen.load(iid)

    def broken(*_args):
        raise RuntimeError("انقطع الاتصال")

    monkeypatch.setattr(env["service"], "choices", broken)
    monkeypatch.setattr(env["service"], "rate_on", broken)
    screen.refresh_screen()
    assert screen.customer_edit.currentData() == env["cust"] and screen.wh_combo.count() and screen._items
    screen.edit_record()
    screen._set_combo(screen.currency_combo, "USD")
    assert screen.rate_edit.text() == "" and any("انقطع" in t for t in env["shown"])


def test_export_after_revocation_has_no_cost(env, make, remote_reader, tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog

    buy(env, qty="5", price="137")
    iid = env["service"].save_draft(None, data(env, [line(env, qty="9", cost="137")]))
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.edit", f"{PERM}.export")
    screen = make(new=False)
    screen.load(iid)
    revoke(f"{PERM}.edit")
    path = tmp_path / "sale.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    screen.export_excel()
    cells = [str(c.value) for row in load_workbook(path).active.iter_rows() for c in row]
    assert "كابل نحاس" in cells and not [c for c in cells if "137" in c]
