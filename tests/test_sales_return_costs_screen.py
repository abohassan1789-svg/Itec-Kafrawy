"""شاشة «مرتجع المبيعات» بسعر التكلفة المختار (المرحلة 8 — نفس لوحة الأسعار بتاعة شاشة البيع): المربوط بفاتورة بياخد نوع
وسعر سطرها ومايتغيّرش · الحر بيختار من كل أسعار الصنف (ومنها اللي رصيده صفر) · البضاعة داخلة فمفيش منع برصيد · ومشاكل
مراجعة المرحلة 7 كل واحدة باختبار."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHeaderView

from app.services.stock_ledger_service import NO_COST
from tests.test_sales_invoice_costs_screen import leave, pick, prices
from tests.test_sales_returns import (  # noqa: F401 - env و qapp = fixtures
    D0,
    D1,
    D2,
    entry,
    env,
    free_line,
    layers,
    qapp,
    ret,
    rline,
    sell,
)

PERM = "sales.sales_returns"


@pytest.fixture()
def make(env):  # noqa: F811
    from app.ui.screens.sales_returns_screen import SalesReturnsScreen

    opened = []

    def build(new=True):
        screen = SalesReturnsScreen(service=env["service"])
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


def buy(env, it=None, qty="10", price="100", kind="invoice", wh=None, d=D0):  # noqa: F811
    return env["purchase"].save_draft(None, {
        "invoice_date": d, "supplier_id": env["sup"], "warehouse_id": wh or env["main"], "currency_code": "EGP",
        "due_date": d, "stock_kind": kind,
        "lines": [{"item_id": it or env["item"], "qty": qty, "unit_price": price}]}, post=True)


def branch(env):
    return env["db"].fetch_value("INSERT INTO inv.warehouses (seq, name_ar) VALUES "
                                 "((SELECT max(seq) + 1 FROM inv.warehouses), 'مخزن الفرع') RETURNING id")


def free(screen, item_id=None):
    """«من غير فاتورة» + الصنف."""
    from app.ui.common.return_screen import FREE

    screen._set_combo(screen.inv_combo, FREE)
    if item_id:
        screen.item_edit.set_value(item_id)


def add(screen, item_id, cost=None, qty="1", price="150"):
    free(screen, item_id)
    if cost is not None and screen.cost_panel.cost() != D(str(cost)):
        pick(screen, cost)
    screen.add_qty.setText(qty)
    screen.add_price.setText(price)
    screen.add_line()


def broken(*_args):
    raise RuntimeError("انقطع الاتصال")


# ---- المربوط بفاتورة ---------------------------------------------------------------------
def test_linked_line_takes_the_invoice_cost_and_kind(env, make):
    """بضاعة «بيان» بـ 90 على فاتورة «فاتورة»: النوع والسعر من سطرها، واللوحة سعر واحد مقفول."""
    buy(env, qty="5", price="100")
    buy(env, qty="4", price="90", kind="statement")
    iid = env["sales"].save_draft(None, {
        "invoice_date": D1, "customer_id": env["cust"], "warehouse_id": env["main"], "currency_code": "EGP", "due_date": D1,
        "lines": [{"item_id": env["item"], "qty": "3", "unit_price": "150", "tax_code_id": env["vat14"],
                   "stock_kind": "statement", "layer_cost": "90"}]}, post=True)
    screen = make()
    assert screen.inv_combo.currentData() == iid
    assert prices(screen) == [(90, 1)] and screen.cost_panel.cost() == 90
    assert screen.add_kind.currentData() == "statement" and not screen.add_kind.isEnabled()
    assert not screen.cost_panel.editable and not screen.cost_panel.cost_edit.isEnabled()
    pick(screen, 90)                                                                  # الضغط مابيعملش حاجة
    assert "INV-2026-00001" in screen.cost_panel.caption_label.full
    screen.add_qty.setText("2")
    assert "3" in screen.info_label.text()                                            # يصبح الرصيد 1 + 2
    screen.add_line()
    assert (screen._lines[0]["stock_kind"], screen._lines[0]["unit_cost"]) == ("statement", 90)
    screen.post_return()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert layers(env, kind="statement") == [(90, 3)] and layers(env) == [(100, 5)]


def test_whole_invoice_and_picker_bring_their_costs(env, make, monkeypatch):
    from app.ui.common.return_screen import C_COST, C_KIND
    from app.ui.dialogs.return_dialogs import InvoicePickerDialog

    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    iid = env["sales"].save_draft(None, {
        "invoice_date": D1, "customer_id": env["cust"], "warehouse_id": env["main"], "currency_code": "EGP", "due_date": D1,
        "lines": [{"item_id": env["item"], "qty": "2", "unit_price": "150", "layer_cost": c} for c in ("100", "200")]
        + [{"item_id": env["svc"], "qty": "1", "unit_price": "500"}]}, post=True)
    screen = make()
    screen.return_all()
    assert [ln["unit_cost"] for ln in screen._lines] == [100, 200, None]
    t = screen.lines_table
    assert [t.item(r, C_COST).text() for r in range(3)] == ["100.00", "200.00", "—"]
    assert [t.item(r, C_KIND).text() for r in range(3)] == ["فاتورة", "فاتورة", "—"]
    assert "ينقص" not in screen.review_label.text()

    def fake_exec(self):
        self.invoices.setCurrentCell(next(r for r, row in enumerate(self._rows) if row["id"] == iid), 0)
        self.pick_all()
        self.apply()
        return True

    monkeypatch.setattr(InvoicePickerDialog, "exec", fake_exec)
    screen.new_record()
    screen.customer_edit.set_value(env["cust"])
    screen.pick_from_invoices()
    assert [ln["unit_cost"] for ln in screen._lines] == [100, 200, None]
    screen.post_return()
    assert screen.current_record["status"] == "posted" and layers(env) == [(100, 5), (200, 5)], env["shown"]


def picker(env):
    from app.ui.dialogs.return_dialogs import InvoicePickerDialog
    from app.ui.screens.sales_returns_screen import CUSTOMER

    return InvoicePickerDialog(env["service"], CUSTOMER, party_id=env["cust"], lock_party=True, stock_kind="invoice",
                               currency_code="EGP", exclude_return_id=None, used={})


def test_picker_tells_the_same_item_apart_by_kind_and_cost(env):
    """نفس الصنف في سطرين من نفس الفاتورة: «نوع البضاعة» و«سعر التكلفة» هم الفرق الوحيد بينهم."""
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="90.004", kind="statement")
    buy(env, qty="5", price="90.001", kind="statement")
    env["sales"].save_draft(None, {
        "invoice_date": D1, "customer_id": env["cust"], "warehouse_id": env["main"], "currency_code": "EGP", "due_date": D1,
        "lines": [{"item_id": env["item"], "qty": "1", "unit_price": "150", "stock_kind": k, "layer_cost": c}
                  for k, c in (("invoice", "100"), ("statement", "90.004"), ("statement", "90.001"))]
        + [{"item_id": env["svc"], "qty": "1", "unit_price": "500"}]}, post=True)
    dialog = picker(env)
    t = dialog.lines
    heads = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
    kind, cost = heads.index("نوع البضاعة"), heads.index("سعر التكلفة")
    assert [(t.item(r, kind).text(), t.item(r, cost).text()) for r in range(4)] == [
        ("فاتورة", "100.00"), ("بيان", "90.004"), ("بيان", "90.001"), ("—", "—")]
    assert not t.isColumnHidden(kind) and not t.isColumnHidden(cost)
    dialog.deleteLater()


def test_picker_hides_the_cost_once_it_is_revoked(env, remote_reader):
    """اللي بيعرض بس مابيشوفش السعر، واللي صلاحيته اتسحبت والنافذة مفتوحة يستخبى عنه مع أول فاتورة يضغطها."""
    from app.ui.dialogs.return_dialogs import InvoicePickerDialog as Picker

    buy(env, qty="5", price="137")
    sell(env, [(env["item"], "2", "150")], lines_cost="137")
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.create")
    dialog = picker(env)
    assert not dialog.lines.isColumnHidden(Picker.L_COST) and dialog.lines.item(0, Picker.L_COST).text() == "137.00"
    revoke(f"{PERM}.create")
    dialog._show_invoice(0)
    assert dialog.lines.isColumnHidden(Picker.L_COST) and not dialog.lines.isColumnHidden(Picker.L_KIND)
    assert dialog.lines.item(0, Picker.L_COST).text() == "—"
    dialog.deleteLater()


def test_open_line_can_move_between_invoice_and_free(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    iid, _l = sell(env, [(env["item"], "2", "150")], lines_cost="100")
    screen = make()
    add(screen, env["item"], cost=200)
    screen._on_row(0)
    screen._set_combo(screen.inv_combo, iid)                                          # السطر الحر بقى من الفاتورة
    assert prices(screen) == [(100, 3)] and not screen.cost_panel.editable
    screen.add_line()
    assert screen._lines[0]["source_line_id"] and screen._lines[0]["unit_cost"] == 100
    screen._on_row(0)
    free(screen, env["item"])
    assert screen.cost_panel.editable and [c for c, _q in prices(screen)] == [100, 200]


def test_opening_a_line_of_another_invoice(env, make):
    """سطرين من فاتورتين: الضغط على كل واحد بيفتح فاتورته هو، قبل الحفظ وبعده."""
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    a, _l = sell(env, [(env["item"], "2", "150")], lines_cost="100")
    b, _l = sell(env, [(env["item"], "3", "150")], lines_cost="200", d=D2)
    screen = make()
    for iid in (a, b):
        screen._set_combo(screen.inv_combo, iid)
        screen.add_line()
    for _again in range(2):
        for row, iid, cost in ((0, a, 100), (1, b, 200)):
            screen._on_row(row)
            assert (screen.inv_combo.currentData(), screen.cost_panel.cost()) == (iid, cost)
            assert screen._entry_unchanged()
        screen.save()
        assert screen.mode == "view", env["shown"]
        screen.edit_record()


# ---- السطر الحر -------------------------------------------------------------------------
def test_free_line_picks_from_every_cost_even_empty_ones(env, make):
    buy(env, qty="2", price="100")
    buy(env, qty="5", price="115")
    sell(env, [(env["item"], "2", "150")], lines_cost="100")
    screen = make()
    free(screen, env["item"])
    assert prices(screen) == [(100, 0), (115, 5)] and screen.cost_panel.cost() is None
    assert "بلا رصيد" in screen.cost_panel.list.item(0).text()
    screen.add_line()
    assert screen._lines == [] and "اختر سعر التكلفة" in env["shown"][-1]
    pick(screen, 100)
    screen.add_qty.setText("40")                                                      # داخلة ← مفيش منع برصيد
    assert "✖" not in screen.info_label.text() and "40" in screen.info_label.text()
    screen.add_line()
    screen.post_return()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert layers(env) == [(100, 40), (115, 5)]
    lines = entry(env["db"], "sales_return", screen.current_id)
    assert any(ln["debit"] == D("4000.00") for ln in lines)                           # 40 × 100 رجعت المخزون


def test_single_cost_is_chosen_and_service_has_none(env, make):
    buy(env, qty="5", price="100")
    screen = make()
    free(screen, env["item"])
    assert screen.cost_panel.cost() == 100
    screen.item_edit.set_value(env["svc"])
    assert prices(screen) == [] and "خدمي" in screen.cost_panel.note_label.text() and not screen.add_kind.isEnabled()
    screen.add_line()
    assert screen._lines[0]["unit_cost"] is None and env["shown"] == []
    screen.item_edit.set_value(env["item2"])                                          # عمره ما اتحرّك
    screen.add_line()
    assert len(screen._lines) == 1 and "لا يوجد سعر تكلفة" in env["shown"][-1]


def test_enter_walks_item_kind_cost_price_quantity(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="12", price="200")
    screen = make()
    free(screen)
    screen.show()
    screen.activateWindow()
    QApplication.processEvents()
    focus = QApplication.focusWidget
    screen.item_edit.setFocus()
    screen.item_edit.setText("كابل")
    QTest.keyClick(screen.item_edit, Qt.Key_Return)
    QApplication.processEvents()
    assert focus() is screen.add_kind
    QTest.keyClick(screen.add_kind, Qt.Key_Return)
    assert focus() is screen.cost_panel.cost_edit
    QTest.keyClicks(screen.cost_panel.cost_edit, "2")
    QTest.keyClick(screen.cost_panel.cost_edit, Qt.Key_Return)
    assert focus() is screen.add_price and screen.cost_panel.cost() == 200
    QTest.keyClicks(screen.add_price, "160")
    QTest.keyClick(screen.add_price, Qt.Key_Return)
    assert focus() is screen.add_qty and screen._lines == []
    QTest.keyClicks(screen.add_qty, "3")
    QTest.keyClick(screen.add_qty, Qt.Key_Return)
    assert [(ln["unit_cost"], ln["qty"], ln["unit_price"]) for ln in screen._lines] == [(200, 3, 160)]
    assert focus() is screen.item_edit


def test_changing_kind_or_warehouse_reloads_balances(env, make):
    other = branch(env)
    buy(env, qty="5", price="100")
    buy(env, qty="7", price="90", kind="statement")
    buy(env, qty="8", price="80", wh=other)
    screen = make()
    screen.refresh_screen()
    screen.new_record()
    free(screen, env["item"])
    assert prices(screen) == [(80, 0), (90, 0), (100, 5)]
    pick(screen, 100)
    screen._set_combo(screen.add_kind, "statement")
    assert prices(screen) == [(80, 0), (90, 7), (100, 0)] and screen.cost_panel.cost() is None
    screen._set_combo(screen.add_kind, "invoice")
    screen._set_combo(screen.add_wh, other)
    assert prices(screen) == [(80, 8), (90, 0), (100, 0)]


def test_header_kind_and_warehouse_touch_new_lines_only(env, make):
    other = branch(env)
    buy(env, qty="5", price="100")
    buy(env, qty="7", price="90", kind="statement")
    screen = make()
    screen.refresh_screen()
    screen.new_record()
    screen.customer_edit.set_value(env["cust"])
    add(screen, env["item"], cost=100)
    screen._set_combo(screen.kind_combo, "statement")
    screen._set_combo(screen.wh_combo, other)
    first = screen._lines[0]
    assert (first["stock_kind"], first["unit_cost"], first["warehouse_id"]) == ("invoice", 100, env["main"])
    screen.item_edit.set_value(env["item"])
    assert (screen.add_kind.currentData(), screen.add_wh.currentData()) == ("statement", other)
    pick(screen, 90)
    screen.add_line()
    screen.save()
    rec = screen.current_record
    assert [(ln["stock_kind"], ln["unit_cost"]) for ln in rec["lines"]] == [("invoice", 100), ("statement", 90)]
    assert rec["vat_amount"] == 0


def test_same_item_with_other_cost_is_another_line(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    screen = make()
    for cost, qty in ((100, "1"), (200, "1"), (100, "2")):
        add(screen, env["item"], cost=cost, qty=qty)
    assert [(ln["unit_cost"], ln["qty"]) for ln in screen._lines] == [(100, 3), (200, 1)]


# ---- مشاكل مراجعة المرحلة 7 ------------------------------------------------------------------
def two_missing(env):
    """مسودة عليها سطرين حرين لصنف ليه سعرين، من غير سعر تكلفة."""
    buy(env, qty="10", price="100")
    buy(env, qty="50", price="200")
    return env["service"].save_draft(None, ret(env, [free_line(env), free_line(env, "2")]))


def test_draft_without_costs_walks_the_missing_lines(env, make):
    from app.ui.common.return_screen import C_COST

    buy(env, env["item2"], qty="9", price="22")
    rid = two_missing(env)
    rec = env["service"].get_return(rid)
    env["service"].save_draft(rid, ret(env, [free_line(env), {**free_line(env), "item_id": env["item2"]},
                                             free_line(env, "2")]), expected_version=rec["row_version"])
    screen = make(new=False)
    screen.load(rid)
    assert [ln["unit_cost"] for ln in screen._lines] == [None, None, None]            # العرض مابيغيّرش حاجة
    assert screen.lines_table.item(0, C_COST).text() == "اختر السعر"
    screen.edit_record()
    assert [ln["unit_cost"] for ln in screen._lines] == [None, 22, None] and screen._sel == 0
    assert "سطران" in screen.review_label.text()
    screen.post_return()
    assert screen.mode == "edit" and NO_COST in env["shown"][-1]
    pick(screen, 200)
    assert screen._lines[0]["unit_cost"] == 200 and screen._sel == 2                  # وينقل للناقص اللي بعده
    pick(screen, 100)
    assert screen._lines[2]["unit_cost"] == 100 and screen._sel == -1
    screen.post_return()
    assert screen.current_record["status"] == "posted", env["shown"]


def test_leaving_the_cost_field_stays_on_the_same_line(env, make):
    screen = make(new=False)
    screen.load(two_missing(env))
    screen.edit_record()
    leave(screen, "2")
    assert [ln["unit_cost"] for ln in screen._lines] == [200, None] and screen._sel == 0
    env["shown"].clear()
    screen.add_line()
    assert env["shown"] == [] and screen._lines[0]["unit_cost"] == 200


def test_price_shown_in_the_panel_is_never_saved_differently(env, make):
    buy(env, qty="10", price="100")
    buy(env, qty="50", price="200")
    screen = make()
    add(screen, env["item"], cost=100, qty="2")
    screen._on_row(0)
    screen.add_qty.setText("3")
    pick(screen, 200)
    assert screen._lines[0]["unit_cost"] == 100
    env["shown"].clear()
    screen.post_return()
    screen.save()
    assert screen.mode == "new" and len(env["shown"]) == 2 and all("تحديث السطر" in t for t in env["shown"])
    screen.add_line()
    screen.post_return()
    assert [(ln["unit_cost"], ln["qty"]) for ln in screen.current_record["lines"]] == [(200, 3)], env["shown"]


def test_balance_follows_every_change_in_the_lines(env, make):
    """الرصيد في اللوحة = رصيد المخزن + سطور المرتجع نفسه، ومع أي تغيير فيها."""
    buy(env, qty="10", price="100")
    buy(env, qty="5", price="200")
    _i, _l = sell(env, [(env["item"], "4", "150")], lines_cost="100")
    screen = make()
    screen.add_qty.setText("3")
    screen.add_line()                                                                 # 3 من الفاتورة بـ 100
    add(screen, env["item"], cost=200, qty="2")
    free(screen, env["item"])
    assert prices(screen) == [(100, 9), (200, 7)]                                     # 6 + 3 · 5 + 2
    pick(screen, 100)
    screen.add_qty.setText("7")
    screen.customer_edit.set_value(env["cust2"])                                      # سطور فاتورة العميل القديم اتشالت
    assert len(screen._lines) == 1
    assert screen.item_edit.currentData() == env["item"] and screen.add_qty.text() == "7"      # واللي بيتكتب زي ما هو
    assert prices(screen) == [(100, 6), (200, 7)] and screen.cost_panel.cost() == 100
    screen._on_row(0)
    assert prices(screen) == [(100, 6), (200, 5)]                                     # السطر نفسه مابيتحسبش مرتين


def test_open_line_never_points_at_another_one(env, make):
    """تغيير العميل أو النوع والسطر المربوط مفتوح تحت ← «إضافة صنف» بتفضى، والتحديث مايروحش لسطر تاني."""
    from app.ui.common.return_screen import FREE

    buy(env, qty="10", price="100")
    sell(env, [(env["item"], "4", "150")])
    screen = make()
    screen.add_line()
    add(screen, env["svc"])
    screen._on_row(0)
    screen.customer_edit.set_value(env["cust2"])
    assert screen._sel == -1 and [ln["item_id"] for ln in screen._lines] == [env["svc"]]
    screen.new_record()
    screen.customer_edit.set_value(env["cust"])
    screen.add_line()
    screen._on_row(0)
    screen._set_combo(screen.kind_combo, "statement")                                 # فاتورته مابقتش في القايمة
    assert screen._sel == -1 and screen.inv_combo.currentData() == FREE


def test_table_is_read_only_so_the_entry_is_the_only_editor(env, make):
    buy(env, qty="10", price="100")
    screen = make()
    add(screen, env["item"], qty="2")
    t = screen.lines_table
    assert t.editTriggers() == t.EditTrigger.NoEditTriggers
    assert all(t.cellWidget(0, c) is None for c in range(t.columnCount()))


def test_date_change_keeps_the_chosen_cost(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="4", price="105", d=dt.date(2026, 6, 1))
    screen = make()
    add(screen, env["item"], cost=105)
    free(screen, env["item"])
    pick(screen, 105)
    screen.date_edit.setDate(QDate(2026, 3, 1))
    assert screen.cost_panel.cost() == 105                                            # صنف جديد بيتكتب
    screen._on_row(0)
    screen.date_edit.setDate(QDate(2026, 3, 5))
    assert screen.cost_panel.cost() == 105 and screen._lines[0]["unit_cost"] == 105   # والسطر المفتوح


def test_editing_from_below_keeps_cost_and_kind(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="200", stock_kind="statement")]))
    screen = make(new=False)
    screen.load(rid)
    screen.edit_record()
    screen._on_row(0)
    assert (screen.add_kind.currentData(), screen.cost_panel.cost()) == ("statement", 200)
    screen.add_price.setText("333")
    screen.add_line()
    ln = screen._lines[0]
    assert (ln["stock_kind"], ln["unit_cost"], ln["unit_price"]) == ("statement", 200, 333)
    screen._on_row(0)
    pick(screen, 100)                                                                # من غير تعديل تاني ← على طول
    assert screen._lines[0]["unit_cost"] == 100


def test_stopped_item_and_warehouse_stay_on_their_line(env, make):
    db, other = env["db"], branch(env)
    buy(env, qty="5", price="90", wh=other)
    buy(env, qty="5", price="95", wh=other)
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="90", warehouse_id=other)]))
    db.execute("UPDATE inv.warehouses SET is_active = false WHERE id = %s", [other])
    db.execute("UPDATE inv.items SET is_active = false WHERE id = %s", [env["item"]])
    screen = make(new=False)
    screen.load(rid)
    screen.edit_record()
    screen._on_row(0)
    assert screen.item_edit.currentData() == env["item"] and screen.add_wh.currentData() == other
    assert prices(screen) == [(90, 5), (95, 5)]
    pick(screen, 95)
    ln = screen._lines[0]
    assert (ln["unit_cost"], ln["warehouse_id"], ln["item_id"]) == (95, other, env["item"])


def test_lost_connection_keeps_the_return(env, make, monkeypatch):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    screen = make()
    add(screen, env["item"], cost=100, qty="2")
    real = env["service"].cost_choices
    monkeypatch.setattr(env["service"], "cost_choices", broken)
    free(screen, env["item"])
    assert prices(screen) == [] and "تعذّر" in screen.cost_panel.note_label.text() and len(screen._lines) == 1
    screen.add_line()
    assert len(screen._lines) == 1 and "تعذّر" in env["shown"][-1]
    screen._on_row(0)
    screen.add_price.setText("170")                                                  # السعر والكمية يتعدّلوا والتكلفة تفضل
    screen.add_line()
    assert (screen._lines[0]["unit_price"], screen._lines[0]["unit_cost"]) == (170, 100)
    monkeypatch.setattr(env["service"], "cost_choices", real)
    screen._on_row(0)
    assert [c for c, _q in prices(screen)] == [100, 200] and screen.isEnabled()


def test_table_is_filled_without_measuring_every_cell(env, make, monkeypatch):
    buy(env, qty="5", price="100")
    screen = make()
    add(screen, env["item"], qty="2")
    header, modes = screen.lines_table.horizontalHeader(), set()
    real = screen.lines_table.setItem
    monkeypatch.setattr(screen.lines_table, "setItem", lambda r, c, x: (modes.add(header.sectionResizeMode(c)), real(r, c, x)))
    screen._show_lines()
    assert modes == {QHeaderView.Fixed}
    from app.ui.common.return_screen import C_NAME, C_PRICE

    assert header.sectionResizeMode(C_PRICE) == QHeaderView.ResizeToContents
    assert header.sectionResizeMode(C_NAME) == QHeaderView.Stretch


# ---- الأعمدة والصلاحيات والمقاس --------------------------------------------------------------------
def test_columns_texts_and_export(env, make, tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog, QLabel, QWidget

    from app.ui.common import return_screen as m

    buy(env, qty="5", price="100")
    screen = make()
    add(screen, env["item"])
    t = screen.lines_table
    shown = [m.HEADERS[c] for c in range(t.columnCount()) if not t.isColumnHidden(c)]
    assert shown == ["اسم الصنف", "نوع البضاعة", "سعر التكلفة", "الكمية", "السعر", "الفاتورة الأصلية", "قبل الضريبة",
                     "الضريبة", "الإجمالي"]
    free(screen, env["item"])
    texts = [w.text() for w in screen.findChildren(QLabel)] + [w.toolTip() for w in screen.findChildren(QWidget)]
    assert not [x for x in texts if "متوسط" in x or "المتاح في" in x]
    screen.save()
    path = tmp_path / "return.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    screen.export_excel()
    headers = [c.value for c in load_workbook(path).active[1]]
    assert headers[0] == "رقم الصنف" and "سعر التكلفة" in headers


@pytest.mark.parametrize("codes, price, panel", [
    ((f"{PERM}.view", f"{PERM}.create", f"{PERM}.edit", f"{PERM}.save"), True, True),
    ((f"{PERM}.view", "sales.sales_invoices.show_cost"), True, False),
    ((f"{PERM}.view",), False, False)])
def test_who_sees_the_cost(env, make, remote_reader, codes, price, panel):
    from app.ui.common.return_screen import C_COST

    buy(env, qty="5", price="137")
    _i, lines = sell(env, [(env["item"], "2", "150")])
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="137"), rline(lines[0], "1")]))
    revoke = remote_reader(*codes)
    screen = make(new=False)
    assert screen.load(rid)
    assert screen.lines_table.isColumnHidden(C_COST) is not price
    assert [screen.lines_table.item(r, C_COST).text() for r in (0, 1)] == (["137.00"] * 2 if price else ["", ""])
    assert screen.cost_panel.isVisibleTo(screen) is panel
    for row in (0, 1):                                                                # الحر والمربوط
        screen._on_row(row)
        assert bool(prices(screen)) is panel and (panel or "137" not in screen.info_label.text())
    if panel:                                                                         # اتسحبت الصلاحية والشاشة مفتوحة
        for code in codes[1:]:
            revoke(code)
        screen.load(rid)
        screen._on_row(1)
        assert screen.lines_table.isColumnHidden(C_COST) and not screen.cost_panel.isVisibleTo(screen)
        assert prices(screen) == [] and "137" not in screen.info_label.text()


def test_revoked_user_does_not_read_the_cost_in_messages(env, make, remote_reader):
    from app.ui.common.return_screen import C_NAME

    buy(env, qty="5", price="100")
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="137")]))      # سعر الصنف ماعرفوش ← تنبيه
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.edit")
    screen = make(new=False)
    screen.load(rid)
    assert "137" in screen.lines_table.item(0, C_NAME).text()
    revoke(f"{PERM}.edit")
    screen._refresh_review()
    assert "137" not in screen.lines_table.item(0, C_NAME).text() + screen.review_label.toolTip()


def test_screen_fits_1366x768(env, make):
    buy(env, qty="5", price="100")
    sell(env, [(env["item"], "2", "150")])
    screen = make()
    for box in (screen.show_wh, screen.show_unit):
        box.setChecked(True)
    for step in (lambda: None, lambda: free(screen, env["item"])):                    # من فاتورة · من غير فاتورة
        step()
        size = screen.minimumSizeHint()
        assert size.width() <= 1366 and size.height() <= 700, size


def test_nothing_is_cut_on_a_small_screen(env, make):
    """الأرقام كاملة على 1366×700: رصيد العميل قبل وبعد · المتبقي في سطر المعلومات · ونص المراجعة."""
    buy(env, qty="500", price="9000")
    sell(env, [(env["item"], "400", "9999.55")])
    screen = make()
    screen.resize(1366, 700)
    screen.show()
    screen.add_line()
    QApplication.processEvents()
    value = screen.balance_value
    assert "←" in value.text() and value.width() >= value.sizeHint().width()
    assert "المتبقي" not in screen.src_combo.currentText() and "المتبقي 0" in screen.info_label.text()
    label = screen.review_label
    assert label.heightForWidth(label.width()) <= label.height()


# ---- من مراجعة الكود (2026-12-24) ----------------------------------------------------------------------
def test_filled_price_follows_the_currency(env, make):
    """الصنف اتختار قبل العميل: سعر الجنيه مايتسجّلش دولار · واللي اتكتب باليد مايتغيّرش."""
    buy(env, qty="5", price="100")
    screen = make(new=False)
    screen.new_record()
    free(screen, env["item"])
    assert screen.add_price.text() == "150"
    screen.customer_edit.set_value(env["usd_cust"])                                   # 1 دولار = 48.5
    assert screen._currency() == "USD" and screen.add_price.text() == "3.09"
    screen.rate_edit.setText("50")
    assert screen.add_price.text() == "3"
    screen.add_price.setText("7")
    screen._set_combo(screen.currency_combo, "EUR")
    assert screen.add_price.text() == "7"
    screen.rate_edit.clear()
    screen.item_edit.set_value(None)
    screen.item_edit.set_value(env["item"])
    assert screen.add_price.text() == ""                                              # من غير سعر صرف مفيش سعر


def test_typed_invoice_line_survives_a_refused_post(env, make):
    rid = two_missing(env)
    _i, _l = sell(env, [(env["item"], "4", "150")], lines_cost="100")
    screen = make(new=False)
    screen.load(rid)
    screen.edit_record()
    screen.clear_entry()
    screen._set_combo(screen.inv_combo, _i)
    screen.add_qty.setText("2")
    screen.add_price.setText("140")
    screen.post_return()
    assert NO_COST in env["shown"][-1]
    assert (screen._sel, screen.inv_combo.currentData(), screen.add_qty.text(), screen.add_price.text()) == (-1, _i, "2", "140")


def test_viewing_a_free_line_does_not_change_the_next_return(env, make):
    buy(env, qty="50", price="100")
    iid, _l = sell(env, [(env["item"], "4", "150")], cust=env["cust2"])
    a = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="100")]))
    b = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="100")], cust=env["cust2"]))
    screen = make(new=False)
    screen.load(a)
    screen._on_row(0)
    screen.load(b)
    screen.edit_record()
    assert screen.inv_combo.currentData() == iid


def test_edit_then_add_takes_the_invoice_values(env, make):
    """«تعديل» ثم «إضافة» على طول: كمية وسعر ومخزن سطر الفاتورة، مش 1 بسعر صفر."""
    other = branch(env)
    buy(env, qty="5", price="100", wh=other)
    iid = env["sales"].save_draft(None, {
        "invoice_date": D1, "customer_id": env["cust"], "warehouse_id": other, "currency_code": "EGP", "due_date": D1,
        "lines": [{"item_id": env["item"], "qty": "4", "unit_price": "150", "layer_cost": "100"}]}, post=True)
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="100")]))
    screen = make(new=False)
    screen.refresh_screen()
    screen.load(rid)
    screen.edit_record()
    assert screen.inv_combo.currentData() == iid
    screen.add_line()
    ln = screen._lines[1]
    assert (ln["qty"], ln["unit_price"], ln["warehouse_id"], ln["unit_cost"]) == (4, 150, other, 100)


def test_stopped_tax_stays_on_its_line(env, make):
    buy(env, qty="5", price="100")
    buy(env, qty="5", price="200")
    rid = env["service"].save_draft(None, ret(env, [free_line(env)]))
    env["db"].execute("ALTER TABLE acc.tax_codes DISABLE TRIGGER USER")       # القاعدة بتمنع وقف كود مستعمل على عميل أو صنف
    env["db"].execute("UPDATE acc.tax_codes SET is_active = false WHERE id = %s", [env["vat14"]])
    screen = make(new=False)
    screen.load(rid)
    screen.edit_record()
    pick(screen, 100)
    assert (screen._lines[0]["unit_cost"], screen._lines[0]["tax_code_id"]) == (100, env["vat14"])
    screen._on_row(0)
    screen.add_line()
    assert screen._lines[0]["tax_code_id"] == env["vat14"]


def test_export_after_revocation_has_no_cost(env, make, remote_reader, tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog

    buy(env, qty="5", price="100")
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="137")]))
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.edit", f"{PERM}.export")
    screen = make(new=False)
    screen.load(rid)
    revoke(f"{PERM}.edit")
    path = tmp_path / "return.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    screen.export_excel()
    cells = [str(c.value) for row in load_workbook(path).active.iter_rows() for c in row]
    assert "كابل نحاس" in cells and not [c for c in cells if "137" in c]


def test_outage_leaves_the_header_and_reopens_the_line(env, make, monkeypatch):
    buy(env, qty="50", price="100")
    iid, lines = sell(env, [(env["item"], "4", "150")])
    rid = env["service"].save_draft(None, ret(env, [rline(lines[0], "1", unit_price="150")]))
    screen = make(new=False)
    screen.load(rid)
    s = env["service"]
    for name in ("choices", "invoice_lines", "rate_on"):
        monkeypatch.setattr(s, name, broken)
    screen.refresh_screen()                                                           # «تحديث» والسيرفر واقع
    assert screen.customer_edit.currentData() == env["cust"] and screen.wh_combo.count() and screen._items
    screen.edit_record()
    screen._on_row(0)
    screen._set_combo(screen.currency_combo, "USD")                                   # من غير استثناء
    assert screen.rate_edit.text() == "" and any("انقطع" in t for t in env["shown"])
    screen._set_combo(screen.currency_combo, "EGP")
    monkeypatch.undo()
    screen._on_row(0)
    assert screen._src() and screen.cost_panel.cost() == 100
