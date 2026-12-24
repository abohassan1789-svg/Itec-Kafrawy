"""شاشة «مرتجع المشتريات» بسعر التكلفة المختار (المرحلة 8 — نفس شاشة مرتجع البيع): المربوط بفاتورة بسعر تكلفة سطر الشراء
ومايتغيّرش · الحر بيختار من الأسعار اللي عليها رصيد بتاريخ المرتجع · البضاعة خارجة، فأكتر من رصيد السعر ممنوع إلا بصلاحية
«من غير رصيد» (وللمربوط كمان لو البضاعة اتباعت) · ومشاكل مرتجع البيع والمرحلة 7 كل واحدة باختبار."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHeaderView

from app.services.errors import PermissionDenied
from app.services.stock_ledger_service import NO_COST, StockLine
from tests.test_purchase_returns import (  # noqa: F401 - env و qapp = fixtures
    D1,
    D2,
    D3,
    buy,
    by_role,
    entry,
    env,
    free_line,
    no_negative,
    qapp,
    ret,
    rline,
    stock,
)
from tests.test_sales_invoice_costs_screen import leave, pick, prices
from tests.test_sales_return_costs_screen import broken, free

PERM = "purch.purchase_returns"


@pytest.fixture()
def make(env):  # noqa: F811
    from app.ui.screens.purchase_returns_screen import PurchaseReturnsScreen

    opened = []

    def build(new=True):
        screen = PurchaseReturnsScreen(service=env["service"])
        opened.append(screen)
        if new:
            screen.new_record()
            screen.supplier_edit.set_value(env["sup"])
        return screen

    yield build
    for screen in opened:
        screen.mode = "view"
        screen.close()
        screen.deleteLater()


def stocked(env, *rows, it=None, **kw):  # noqa: F811
    """فاتورة شراء لكل (كمية، سعر) من مورد تاني — عشان فواتير المورد المفتوح ماتظهرش."""
    for qty, price in rows:
        buy(env, [(it or env["item"], qty, price)], sup=env["sup2"], **kw)


def sold(env, qty, cost, d=D2):  # noqa: F811
    with env["db"].atomic() as tx:
        env["ledger"].post(tx, doc_type="sales_invoice", source_id=1, source_no="INV-1", movement_date=d,
                           lines=[StockLine(env["item"], env["main"], -D(qty), unit_cost=cost)])


def layers(env, kind="invoice"):  # noqa: F811
    return [(r["cost"], r["qty"]) for r in env["ledger"].layers(env["item"], env["main"], kind)]


def add(screen, item_id, cost=None, qty="1", price="150"):
    free(screen, item_id)
    if cost is not None and screen.cost_panel.cost() != D(str(cost)):
        pick(screen, cost)
    screen.add_qty.setText(qty)
    screen.add_price.setText(price)
    screen.add_line()


# ---- المربوط بفاتورة ---------------------------------------------------------------------
def test_linked_line_leaves_at_the_purchase_cost(env, make):
    stocked(env, ("10", "200"))
    iid, _l = buy(env, [(env["item"], "5", "100")])
    screen = make()
    assert screen.inv_edit.currentData() == iid
    assert prices(screen) == [(100, 5)] and screen.cost_panel.cost() == 100
    assert not screen.cost_panel.editable and not screen.cost_panel.cost_edit.isEnabled()
    assert "PUR-2026-00002" in screen.cost_panel.caption_label.full and "لا يتغيّر" in screen.cost_panel.caption_label.full
    screen.add_qty.setText("2")
    screen.add_price.setText("90")                                                    # السعر بيتغيّر والتكلفة لأ
    assert "يبقى من هذا السعر: 3" in screen.info_label.text()
    screen.add_line()
    assert (screen._lines[0]["unit_cost"], screen._lines[0]["unit_price"]) == (100, 90)
    screen.post_return()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert layers(env) == [(100, 3), (200, 10)]
    assert by_role(entry(env["db"], "purchase_return", screen.current_id))["5206"] == 20


def test_linked_line_stops_at_what_is_left_of_its_cost(env, make, monkeypatch):
    """البضاعة اتباعت: المتبقي للإرجاع 10 بس رصيد السعر 2، ورصيد السعر التاني مابيغطّيش."""
    buy(env, [(env["item"], "10", "100")])
    stocked(env, ("10", "200"))
    sold(env, "8", "100")
    screen = make()
    allowed = screen.info_label.text()
    assert prices(screen) == [(100, 2)] and allowed.startswith("⚠") and "بصلاحيتك" in allowed
    no_negative(monkeypatch)
    screen._update_info()
    assert screen.info_label.text().startswith("✖")
    screen.add_line()
    assert screen._lines == [] and "رصيد «كابل نحاس» على سعر التكلفة 100.00 هو 2" in env["shown"][-1]
    assert "اختر سعر تكلفة آخر" not in env["shown"][-1] and "الإرجاع" in env["shown"][-1]
    screen.return_all()                                                               # الكل بينزل ومتعلّم
    screen.post_return()
    assert screen.mode == "new" and "100" in env["shown"][-1] and "✖" in screen.lines_table.item(0, 1).text()
    screen._on_row(0)
    screen.add_qty.setText("2")
    screen.add_line()
    screen.post_return()
    assert screen.current_record["status"] == "posted" and layers(env) == [(200, 10)], env["shown"]


def test_whole_invoice_and_picker_bring_their_costs(env, make, monkeypatch):
    from app.ui.common.return_screen import C_COST
    from app.ui.dialogs.return_dialogs import InvoicePickerDialog

    iid, _l = buy(env, [(env["item"], "2", "100"), (env["item"], "2", "200"), (env["svc"], "1", "500")])
    screen = make()
    screen.return_all()
    assert [ln["unit_cost"] for ln in screen._lines] == [100, 200, None]
    assert [screen.lines_table.item(r, C_COST).text() for r in range(3)] == ["100.00", "200.00", "—"]
    assert "ينقص" not in screen.review_label.text()

    def fake_exec(self):
        self.invoices.setCurrentCell(next(r for r, row in enumerate(self._rows) if row["id"] == iid), 0)
        self.pick_all()
        self.apply()
        return True

    monkeypatch.setattr(InvoicePickerDialog, "exec", fake_exec)
    screen.new_record()
    screen.pick_from_invoices()
    assert screen.supplier_edit.currentData() == env["sup"]
    assert [ln["unit_cost"] for ln in screen._lines] == [100, 200, None]
    screen.post_return()
    assert screen.current_record["status"] == "posted" and layers(env) == [], env["shown"]


def test_open_line_can_move_between_invoice_and_free(env, make):
    iid, _l = buy(env, [(env["item"], "5", "100")])
    stocked(env, ("5", "200"))
    screen = make()
    add(screen, env["item"], cost=200)
    screen._on_row(0)
    screen.inv_edit.set_value(iid)
    assert prices(screen) == [(100, 5)] and not screen.cost_panel.editable
    screen.add_line()
    assert screen._lines[0]["source_line_id"] and screen._lines[0]["unit_cost"] == 100
    screen._on_row(0)
    free(screen, env["item"])
    assert screen.cost_panel.editable and [c for c, _q in prices(screen)] == [100, 200]


def test_opening_a_line_of_another_invoice(env, make):
    """سطرين من فاتورتين: الضغط على كل واحد بيفتح فاتورته هو، قبل الحفظ وبعده."""
    a, _l = buy(env, [(env["item"], "5", "100")])
    b, _l = buy(env, [(env["item"], "3", "200")], d=D2)
    screen = make()
    for iid in (a, b):
        screen.inv_edit.set_value(iid)
        screen.add_line()
    for _again in range(2):
        for row, iid, cost in ((0, a, 100), (1, b, 200)):
            screen._on_row(row)
            assert (screen.inv_edit.currentData(), screen.cost_panel.cost()) == (iid, cost)
            assert screen._entry_unchanged()
        screen.save()
        assert screen.mode == "view", env["shown"]
        screen.edit_record()


# ---- السطر الحر -------------------------------------------------------------------------
def test_free_line_picks_from_stocked_costs_only(env, make, monkeypatch):
    stocked(env, ("2", "100"), ("5", "115"), ("3", "130"))
    sold(env, "3", "130")
    no_negative(monkeypatch)
    screen = make()
    free(screen, env["item"])
    assert prices(screen) == [(100, 2), (115, 5)] and screen.cost_panel.cost() is None
    screen.add_line()
    assert screen._lines == [] and "اختر سعر التكلفة" in env["shown"][-1]
    pick(screen, 100)
    screen.add_qty.setText("3")
    assert screen.info_label.text().startswith("✖")
    screen.add_line()
    assert screen._lines == [] and "هو 2" in env["shown"][-1]
    screen.add_qty.setText("2")
    screen.add_line()
    screen.post_return()
    assert screen.current_record["status"] == "posted" and layers(env) == [(115, 5)], env["shown"]


def test_negative_permission_lets_the_quantity_exceed(env, make):
    stocked(env, ("2", "100"))
    screen = make()
    add(screen, env["item"], cost=100, qty="3")
    assert screen._lines[0]["qty"] == 3
    screen.post_return()
    assert screen.current_record["status"] == "posted" and stock(env) == -1, env["shown"]


def test_single_cost_is_chosen_and_service_has_none(env, make):
    stocked(env, ("5", "100"))
    screen = make()
    free(screen, env["item"])
    assert screen.cost_panel.cost() == 100
    screen.item_edit.set_value(env["svc"])
    assert prices(screen) == [] and "خدمي" in screen.cost_panel.note_label.text()
    screen.add_line()
    assert screen._lines[0]["unit_cost"] is None and env["shown"] == []
    screen.item_edit.set_value(env["item2"])                                          # عمره ما اتحرّك
    screen.add_line()
    assert len(screen._lines) == 1 and "لا يوجد رصيد" in env["shown"][-1] and "البيع" not in env["shown"][-1]


def test_enter_walks_item_cost_price_quantity(env, make):
    """نوع البضاعة على المستند كله ← مفيش خانة ليه في السطر."""
    stocked(env, ("5", "100"), ("12", "200"))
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


def test_document_kind_moves_every_line(env, make):
    """النوع على المستند: السعر اللي مالوش رصيد في النوع الجديد بيتفضّى، والوحيد بيتحط، والموجود في الاتنين بيفضل."""
    stocked(env, ("5", "100"), ("5", "200"))
    stocked(env, ("4", "90"), ("6", "200"), stock_kind="statement")
    stocked(env, ("5", "30"), it=env["item2"])
    stocked(env, ("5", "33"), it=env["item2"], stock_kind="statement")
    screen = make()
    add(screen, env["item"], cost=100)
    add(screen, env["item"], cost=200)
    add(screen, env["item2"], cost=30)
    screen._on_row(1)
    screen._set_combo(screen.kind_combo, "statement")
    assert [ln["unit_cost"] for ln in screen._lines] == [None, 200, 33]
    assert screen._sel == 1 and screen.cost_panel.cost() == 200 and prices(screen) == [(90, 4), (200, 6)]
    assert "سطر واحد ينقصه" in screen._missing_text()
    screen._on_row(0)
    pick(screen, 90)
    screen.post_return()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert layers(env, "statement") == [(90, 3), (200, 5)] and layers(env) == [(100, 5), (200, 5)]


def test_changing_the_warehouse_reloads_and_header_touches_new_lines_only(env, make):
    stocked(env, ("5", "100"))
    stocked(env, ("8", "80"), warehouse_id=env["branch"])
    screen = make()
    add(screen, env["item"], cost=100)
    screen._set_combo(screen.wh_combo, env["branch"])
    assert screen._lines[0]["warehouse_id"] == env["main"] and screen._lines[0]["unit_cost"] == 100
    screen.item_edit.set_value(env["item"])
    assert screen.add_wh.currentData() == env["branch"] and prices(screen) == [(80, 8)]
    screen._set_combo(screen.add_wh, env["main"])
    assert prices(screen) == [(100, 4)]


def test_same_item_with_other_cost_is_another_line(env, make):
    stocked(env, ("5", "100"), ("5", "200"))
    screen = make()
    for cost, qty in ((100, "1"), (200, "1"), (100, "2")):
        add(screen, env["item"], cost=cost, qty=qty)
    assert [(ln["unit_cost"], ln["qty"]) for ln in screen._lines] == [(100, 3), (200, 1)]


# ---- مشاكل مراجعة المرحلة 7 ------------------------------------------------------------------
def two_missing(env):  # noqa: F811
    """مسودة عليها سطرين حرين لصنف ليه سعرين، من غير سعر تكلفة."""
    stocked(env, ("10", "100"), ("50", "200"))
    return env["service"].save_draft(None, ret(env, [free_line(env), free_line(env, "2")]))


def test_draft_without_costs_walks_the_missing_lines(env, make):
    from app.ui.common.return_screen import C_COST

    rid = two_missing(env)
    stocked(env, ("9", "22"), it=env["item2"])
    env["service"].save_draft(rid, ret(env, [free_line(env), {**free_line(env), "item_id": env["item2"]},
                                             free_line(env, "2")]),
                              expected_version=env["service"].get_return(rid)["row_version"])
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
    stocked(env, ("10", "100"), ("50", "200"))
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
    """الرصيد في اللوحة = رصيد المخزن ناقص سطور المرتجع نفسه، ومع أي تغيير فيها."""
    buy(env, [(env["item"], "10", "100")])
    stocked(env, ("5", "200"))
    screen = make()
    screen.add_qty.setText("3")
    screen.add_line()                                                                 # 3 من الفاتورة بـ 100
    add(screen, env["item"], cost=200, qty="2")
    free(screen, env["item"])
    assert prices(screen) == [(100, 7), (200, 3)]
    pick(screen, 100)
    screen.add_qty.setText("6")
    screen.supplier_edit.set_value(env["usd_sup"])                                    # سطور فاتورة المورد القديم اتشالت
    assert len(screen._lines) == 1
    assert screen.item_edit.currentData() == env["item"] and screen.add_qty.text() == "6"      # واللي بيتكتب زي ما هو
    assert prices(screen) == [(100, 10), (200, 3)] and screen.cost_panel.cost() == 100
    screen._on_row(0)
    assert prices(screen) == [(100, 10), (200, 5)]                                    # السطر نفسه مابيتحسبش مرتين


def test_open_line_never_points_at_another_one(env, make):
    """تغيير المورد أو النوع والسطر المربوط مفتوح تحت ← «إضافة صنف» بتفضى، والتحديث مايروحش لسطر تاني."""
    from app.ui.common.return_screen import FREE

    buy(env, [(env["item"], "10", "100")])
    screen = make()
    screen.add_line()
    add(screen, env["svc"])
    screen._on_row(0)
    screen.supplier_edit.set_value(env["sup2"])
    assert screen._sel == -1 and [ln["item_id"] for ln in screen._lines] == [env["svc"]]
    screen.new_record()
    screen.supplier_edit.set_value(env["sup"])
    screen.add_line()
    screen._on_row(0)
    screen._set_combo(screen.kind_combo, "statement")                                 # فاتورته مابقتش في القايمة
    assert screen._sel == -1 and screen.inv_edit.currentData() == FREE


def test_date_change_reloads_the_balances_and_keeps_the_chosen_cost(env, make, monkeypatch):
    stocked(env, ("5", "100"), ("6", "102"))
    stocked(env, ("4", "105"), d=dt.date(2026, 6, 1))
    no_negative(monkeypatch)
    screen = make()
    screen.date_edit.setDate(QDate(2026, 6, 2))
    add(screen, env["item"], cost=105)
    free(screen, env["item"])
    assert [c for c, _q in prices(screen)] == [100, 102, 105]
    pick(screen, 102)
    screen.date_edit.setDate(QDate(2026, 3, 5))                                       # الـ 105 لسه مااتشترتش
    assert [c for c, _q in prices(screen)] == [100, 102] and screen.cost_panel.cost() == 102
    screen._on_row(0)
    assert screen.cost_panel.cost() == 105
    screen.date_edit.setDate(QDate(2026, 3, 6))
    assert screen.cost_panel.cost() == 105 and screen._lines[0]["unit_cost"] == 105   # السطر المفتوح مايتبدّلش
    screen.post_return()
    assert screen.mode == "new" and "✖" in env["shown"][-1]


def test_editing_from_below_keeps_the_cost(env, make):
    stocked(env, ("5", "100"), ("5", "200"))
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="200")]))
    screen = make(new=False)
    screen.load(rid)
    screen.edit_record()
    screen._on_row(0)
    assert screen.cost_panel.cost() == 200
    screen.add_price.setText("333")
    screen.add_line()
    assert (screen._lines[0]["unit_cost"], screen._lines[0]["unit_price"]) == (200, 333)
    screen._on_row(0)
    pick(screen, 100)                                                                # من غير تعديل تاني ← على طول
    assert screen._lines[0]["unit_cost"] == 100


def test_stopped_item_and_warehouse_stay_on_their_line(env, make):
    db, other = env["db"], env["branch"]
    stocked(env, ("5", "90"), ("5", "95"), warehouse_id=other)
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
    stocked(env, ("5", "100"), ("5", "200"))
    screen = make()
    add(screen, env["item"], cost=100, qty="2")
    real = env["service"].cost_layers
    monkeypatch.setattr(env["service"], "cost_layers", broken)
    free(screen, env["item"])
    assert prices(screen) == [] and "تعذّر" in screen.cost_panel.note_label.text() and len(screen._lines) == 1
    screen.add_line()
    assert len(screen._lines) == 1 and "تعذّر" in env["shown"][-1]
    screen._on_row(0)
    screen.add_price.setText("170")                                                  # السعر يتعدّل والتكلفة تفضل
    screen.add_line()
    assert (screen._lines[0]["unit_price"], screen._lines[0]["unit_cost"]) == (170, 100)
    monkeypatch.setattr(env["service"], "cost_layers", real)
    screen._on_row(0)
    assert [c for c, _q in prices(screen)] == [100, 200] and screen.isEnabled()


def test_table_is_read_only_and_filled_without_measuring_every_cell(env, make, monkeypatch):
    from app.ui.common.return_screen import C_NAME, C_PRICE

    stocked(env, ("5", "100"))
    screen = make()
    add(screen, env["item"], qty="2")
    t, modes = screen.lines_table, set()
    assert t.editTriggers() == t.EditTrigger.NoEditTriggers
    header, real = t.horizontalHeader(), t.setItem
    monkeypatch.setattr(t, "setItem", lambda r, c, x: (modes.add(header.sectionResizeMode(c)), real(r, c, x)))
    screen._show_lines()
    assert modes == {QHeaderView.Fixed}
    assert header.sectionResizeMode(C_PRICE) == QHeaderView.ResizeToContents
    assert header.sectionResizeMode(C_NAME) == QHeaderView.Stretch


# ---- الأعمدة والصلاحيات والمقاس --------------------------------------------------------------------
def test_columns_texts_and_export(env, make, tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog, QLabel, QWidget

    from app.ui.common import return_screen as m

    stocked(env, ("5", "100"))
    screen = make()
    add(screen, env["item"])
    t = screen.lines_table
    shown = [m.HEADERS[c] for c in range(t.columnCount()) if not t.isColumnHidden(c)]
    assert shown == ["اسم الصنف", "سعر التكلفة", "الكمية", "السعر", "الفاتورة الأصلية", "قبل الضريبة", "الضريبة", "الإجمالي"]
    free(screen, env["item"])
    texts = [w.text() for w in screen.findChildren(QLabel)] + [
        w.toolTip() for w in screen.findChildren(QWidget)]
    old = ("متوسط", "المتاح في", "بتطلع", "اللي", "العميل", "من غير فاتورة")
    assert not [x for x in texts if any(word in x for word in old)]
    screen.save()
    path = tmp_path / "return.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    screen.export_excel()
    headers = [c.value for c in load_workbook(path).active[1]]
    assert headers[0] == "رقم الصنف" and "سعر التكلفة" in headers and "نوع البضاعة" not in headers


@pytest.mark.parametrize("codes, price, panel", [
    ((f"{PERM}.view", f"{PERM}.create", f"{PERM}.edit", f"{PERM}.save"), True, True),
    ((f"{PERM}.view", "sales.sales_invoices.show_cost"), True, False),
    ((f"{PERM}.view",), False, False)])
def test_who_sees_the_cost(env, make, remote_reader, codes, price, panel):
    from app.ui.common.return_screen import C_COST

    _i, lines = buy(env, [(env["item"], "5", "137")])
    rid = env["service"].save_draft(None, ret(env, [free_line(env, price="99", unit_cost="137"),
                                                    rline(lines[0], "1", unit_price="98")]))
    revoke = remote_reader(*codes)
    screen = make(new=False)
    assert screen.load(rid)
    assert screen.lines_table.isColumnHidden(C_COST) is not price
    assert [screen.lines_table.item(r, C_COST).text() for r in (0, 1)] == (["137.00"] * 2 if price else ["", ""])
    assert screen.cost_panel.isVisibleTo(screen) is panel
    for row in (0, 1):                                                                # الحر والمربوط
        screen._on_row(row)
        assert bool(prices(screen)) is panel
    if panel:                                                                         # اتسحبت الصلاحية والشاشة مفتوحة
        for code in codes[1:]:
            revoke(code)
        screen.load(rid)
        screen._on_row(1)
        assert screen.lines_table.isColumnHidden(C_COST) and not screen.cost_panel.isVisibleTo(screen)
        assert prices(screen) == []


def test_revoked_user_does_not_read_the_cost_in_messages(env, make, remote_reader):
    from app.ui.common.return_screen import C_NAME

    stocked(env, ("5", "137"))
    rid = env["service"].save_draft(None, ret(env, [free_line(env, "9", unit_cost="137")]))      # أكتر من الرصيد
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.edit")
    screen = make(new=False)
    screen.load(rid)
    assert "137" in screen.lines_table.item(0, C_NAME).text()
    revoke(f"{PERM}.edit")
    screen._refresh_review()
    text = screen.lines_table.item(0, C_NAME).text()
    assert "✖" in text and "137" not in text + screen.review_label.toolTip()


def test_service_hides_the_cost_from_a_viewer(env, remote_reader):
    s = env["service"]
    iid, lines = buy(env, [(env["item"], "5", "137")])
    data = ret(env, [rline(lines[0], "1", unit_price="98"), free_line(env, price="99", unit_cost="137")])
    rid = s.save_draft(None, data, post=True)
    place = (env["item"], env["main"], "invoice")
    assert s.cost_layers_many([place], D2) == {place: s.cost_layers(*place, D2)} == {place: [{"cost": 137, "qty": 3}]}
    assert s.review(data, rid)["calc"]["lines"][0]["unit_cost"] == 137
    remote_reader(f"{PERM}.view")
    review = s.review(data, rid)
    assert not {"unit_cost", "source"} & set(review["calc"]["lines"][0])
    assert not {"cost", "value"} & set(review["stock"][0])
    assert not [e for e in review["entry"] if "المخزون" in e["role_name"]]
    assert not {"unit_cost", "source"} & set(s.totals(data, rid)["lines"][0])
    assert "unit_cost" not in s.get_return(rid)["lines"][0] and "source_cost" not in s.invoice_lines(iid)[0]
    assert not {"unit_cost", "value", "booked_value"} & set(s.movements(rid)[0])
    with pytest.raises(PermissionDenied):
        s.entry_for(rid)


def test_posted_review_shows_the_booked_value(env, monkeypatch):
    """القيمة اللي اتقيّدت، مش قيمة الحركة بعد ما اتعاد حسابها (قرش تقريب)."""
    s = env["service"]
    _i, lines = buy(env, [(env["item"], "5", "100")])
    data = ret(env, [rline(lines[0], "2")])
    rid = s.save_draft(None, data, post=True)
    rows = s.repository.movements(rid)
    monkeypatch.setattr(s.repository, "movements", lambda _id: [{**r, "value": D("-200.01")} for r in rows])
    posted = {r["account_code"]: r["debit"] - r["credit"] for r in s.review(data, rid)["entry"]}
    assert posted == by_role(entry(env["db"], "purchase_return", rid))


def test_screen_fits_1366x768(env, make):
    buy(env, [(env["item"], "5", "100")])
    screen = make()
    for box in (screen.show_wh, screen.show_unit):
        box.setChecked(True)
    for step in (lambda: None, lambda: free(screen, env["item"])):                    # من فاتورة · من غير فاتورة
        step()
        size = screen.minimumSizeHint()
        assert size.width() <= 1366 and size.height() <= 700, size


def test_nothing_is_cut_on_a_small_screen(env, make):
    """الأرقام كاملة على 1366×700: رصيد المورد قبل وبعد · المتبقي في سطر المعلومات · ونص المراجعة."""
    buy(env, [(env["item"], "500", "9999.55")], supplier_invoice_no="SUP-2026-778")
    screen = make()
    screen.resize(1366, 700)
    screen.show()
    screen.add_line()
    QApplication.processEvents()
    value = screen.balance_value
    assert "←" in value.text() and value.width() >= value.sizeHint().width()
    assert "المتبقي" not in screen.src_combo.currentText() and "المتبقي 0" in screen.info_label.text()
    for label in (screen.review_label, screen.info_label):
        assert label.heightForWidth(label.width()) <= label.height()


# ---- من مراجعة مرتجع البيع (2026-12-24) ------------------------------------------------------------------
def test_filled_price_follows_the_currency(env, make):
    """الصنف اتختار قبل المورد: سعر الجنيه مايتسجّلش دولار · واللي اتكتب باليد مايتغيّرش."""
    stocked(env, ("5", "97"))
    screen = make(new=False)
    screen.new_record()
    free(screen, env["item"])
    assert screen.add_price.text() == "97" and "آخر سعر شراء" in screen.info_label.text()
    screen.supplier_edit.set_value(env["usd_sup"])                                    # 1 دولار = 48.5
    assert screen._currency() == "USD" and screen.add_price.text() == "2"
    screen.rate_edit.setText("50")
    assert screen.add_price.text() == "1.94"
    screen.add_price.setText("7")
    screen._set_combo(screen.currency_combo, "EUR")
    assert screen.add_price.text() == "7"
    screen.rate_edit.clear()
    screen.item_edit.set_value(None)
    screen.item_edit.set_value(env["item"])
    assert screen.add_price.text() == ""                                              # من غير سعر صرف مفيش سعر


def test_typed_invoice_line_survives_a_refused_post(env, make):
    rid = two_missing(env)
    iid, _l = buy(env, [(env["item"], "4", "150")])
    screen = make(new=False)
    screen.load(rid)
    screen.edit_record()
    screen.clear_entry()
    screen.inv_edit.set_value(iid)
    screen.add_qty.setText("2")
    screen.add_price.setText("140")
    screen.post_return()
    assert NO_COST in env["shown"][-1]
    assert (screen._sel, screen.inv_edit.currentData(), screen.add_qty.text(), screen.add_price.text()) == (
        -1, iid, "2", "140")


def test_viewing_a_free_line_does_not_change_the_next_return(env, make):
    stocked(env, ("50", "100"), d=D1)
    iid, _l = buy(env, [(env["item"], "4", "150")], sup=env["sup2"], d=D3)
    a = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="100")]))
    b = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="100")], sup=env["sup2"]))
    screen = make(new=False)
    screen.load(a)
    screen._on_row(0)
    screen.load(b)
    screen.edit_record()
    assert screen.inv_edit.currentData() == iid


def test_edit_then_add_takes_the_invoice_values(env, make):
    """«تعديل» ثم «إضافة» على طول: كمية وسعر ومخزن سطر الفاتورة، مش 1 بسعر صفر."""
    stocked(env, ("5", "100"))
    iid, _l = buy(env, [(env["item"], "4", "150")], warehouse_id=env["branch"])
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="100")]))
    screen = make(new=False)
    screen.load(rid)
    screen.edit_record()
    assert screen.inv_edit.currentData() == iid
    screen.add_line()
    ln = screen._lines[1]
    assert (ln["qty"], ln["unit_price"], ln["warehouse_id"], ln["unit_cost"]) == (4, 150, env["branch"], 150)


def test_stopped_tax_stays_on_its_line(env, make):
    stocked(env, ("5", "100"), ("5", "200"))
    rid = env["service"].save_draft(None, ret(env, [free_line(env)]))
    env["db"].execute("ALTER TABLE acc.tax_codes DISABLE TRIGGER USER")       # القاعدة بتمنع وقف كود مستعمل على صنف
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

    stocked(env, ("5", "137"))
    rid = env["service"].save_draft(None, ret(env, [free_line(env, "9", unit_cost="137")]))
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
    _i, lines = buy(env, [(env["item"], "50", "100")])
    s = env["service"]
    rid = s.save_draft(None, ret(env, [rline(lines[0], "1", unit_price="150")]))
    screen = make(new=False)
    screen.load(rid)
    for name in ("choices", "invoice_lines", "rate_on"):
        monkeypatch.setattr(s, name, broken)
    screen.refresh_screen()                                                           # «تحديث» والسيرفر واقع
    assert screen.supplier_edit.currentData() == env["sup"] and screen.wh_combo.count() and screen._items
    screen.edit_record()
    screen._on_row(0)
    screen._set_combo(screen.currency_combo, "USD")                                   # من غير استثناء
    assert screen.rate_edit.text() == "" and any("انقطع" in t for t in env["shown"])
    screen._set_combo(screen.currency_combo, "EGP")
    monkeypatch.undo()
    screen._on_row(0)
    assert screen._src() and screen.cost_panel.cost() == 100


# ---- من تجربة القاعدة المنقولة (2026-12-24) -----------------------------------------------------------------
def test_invoice_number_is_never_cut_by_the_supplier_reference(env, make):
    """«PUR-2026-00348 · التاريخ · مرجع المورد» كان أولها بيتقص ← المرجع في نافذة البحث بس."""
    buy(env, [(env["item"], "5", "100")], supplier_invoice_no="SUP-778")
    assert make().inv_edit.text() == "PUR-2026-00001 · 01-03-2026"


def test_picker_keeps_the_invoice_open_after_picking(env):
    from app.ui.dialogs.return_dialogs import InvoicePickerDialog
    from app.ui.screens.purchase_returns_screen import SUPPLIER

    buy(env, [(env["item"], "5", "100"), (env["item2"], "2", "50")])
    dialog = InvoicePickerDialog(env["service"], SUPPLIER, party_id=env["sup"], lock_party=True, stock_kind="invoice",
                                 currency_code="EGP", exclude_return_id=None, used={})
    dialog.pick_all()                                                                 # من غير الضغط على الفاتورة الأول
    assert dialog.lines.rowCount() == 2 and "PUR-2026-00001" in dialog.detail_title.text()
    assert [(dialog.lines.item(r, dialog.L_KIND).text(), dialog.lines.item(r, dialog.L_COST).text())
            for r in range(2)] == [("فاتورة", "100.00"), ("فاتورة", "50.00")]
    dialog.deleteLater()


def test_posted_line_shows_its_cost_when_nothing_is_left(env, make, monkeypatch):
    stocked(env, ("5", "100"))
    rid = env["service"].save_draft(None, ret(env, [free_line(env, "5", unit_cost="100")]), post=True)
    no_negative(monkeypatch)
    screen = make(new=False)
    screen.load(rid)
    screen._on_row(0)
    assert prices(screen) == [(100, 0)] and "✖" not in screen.info_label.text()


# ---- من المراجعة المستقلة (2026-12-24) ---------------------------------------------------------------------
def test_poster_without_cost_access_can_post(env, make, remote_reader):
    """عرض وترحيل بس: السعر مخفي عنه، والمرتجع الكامل يترحّل من غير «اختر سعر التكلفة»."""
    stocked(env, ("5", "137"))
    rid = env["service"].save_draft(None, ret(env, [free_line(env, unit_cost="137")]))
    remote_reader(f"{PERM}.view", f"{PERM}.post")
    screen = make(new=False)
    screen.load(rid)
    assert "✔ جاهز" in screen.review_label.text() and NO_COST not in screen.review_label.toolTip()
    screen.post_return()
    assert screen.current_record["status"] == "posted" and stock(env) == 4, env["shown"]


def test_invoice_item_made_on_another_device_can_be_returned(env, make):
    from tests.test_purchase_returns import item

    screen = make(new=False)
    fresh = item(env["db"], "صنف من جهاز آخر")
    box = env["db"].fetch_value("SELECT id FROM inv.units WHERE name_ar = 'كرتونة'")
    env["db"].execute("INSERT INTO inv.item_units (item_id, unit_id, factor) VALUES (%s, %s, 12)", [fresh, box])
    env["inv"].save_draft(None, {
        "invoice_date": D1, "supplier_id": env["sup"], "warehouse_id": env["main"], "currency_code": "EGP", "due_date": D1,
        "lines": [{"item_id": fresh, "unit_id": box, "qty": "2", "unit_price": "120"}]}, post=True)
    screen.new_record()
    screen.supplier_edit.set_value(env["sup"])
    assert prices(screen) == [(10, 24)] and screen.add_unit.count() == 2
    screen.add_line()
    assert [(ln["qty"], ln["unit_cost"]) for ln in screen._lines] == [(2, 10)], env["shown"]
    screen.post_return()
    assert screen.current_record["status"] == "posted" and stock(env, fresh) == 0, env["shown"]


def test_party_search_shows_the_currency(env, make):
    assert [key for key, _title in make(new=False).supplier_edit._columns] == ["code", "name_ar", "currency_code"]


def test_kind_change_during_an_outage_drops_the_unchecked_costs(env, make, monkeypatch):
    stocked(env, ("5", "100"))
    stocked(env, ("4", "90"), ("4", "95"), stock_kind="statement")
    screen = make()
    add(screen, env["item"], cost=100)
    monkeypatch.setattr(env["service"], "cost_layers_many", broken)
    screen._set_combo(screen.kind_combo, "statement")
    assert any("انقطع" in t for t in env["shown"]) and screen._lines[0]["unit_cost"] is None
    screen.post_return()
    assert screen.mode == "new" and NO_COST in env["shown"][-1]


def test_kind_change_tells_which_costs_changed(env, make):
    stocked(env, ("5", "100"), ("5", "200"))
    stocked(env, ("5", "200"), stock_kind="statement")
    screen = make()
    for cost in (200, 100):
        add(screen, env["item"], cost=cost)
    env["shown"].clear()
    screen._set_combo(screen.kind_combo, "statement")
    assert [ln["unit_cost"] for ln in screen._lines] == [200, 200]
    assert len(env["shown"]) == 1 and "2" in env["shown"][0] and "سعر التكلفة" in env["shown"][0]


def test_viewer_cannot_read_costs_from_the_service(env, remote_reader):
    s = env["service"]
    stocked(env, ("5", "137"))
    remote_reader(f"{PERM}.view")
    for read in (lambda: s.last_cost(env["item"]), lambda: s.cost_layers(env["item"], env["main"], "invoice", D2),
                 lambda: s.cost_layers_many([(env["item"], env["main"], "invoice")], D2)):
        with pytest.raises(PermissionDenied):
            read()


def test_item_without_a_price_does_not_keep_the_previous_one(env, make):
    stocked(env, ("5", "97"))
    screen = make()
    free(screen, env["item"])
    assert screen.add_price.text() == "97"
    screen.item_edit.set_value(env["item2"])                                          # عمره ما اتشرى
    assert screen.add_price.text() == ""
    screen.add_price.setText("12")
    screen.item_edit.set_value(env["svc"])
    assert screen.add_price.text() == "12"                                            # المكتوب باليد يفضل


def test_review_speaks_formal_arabic(env):
    s = env["service"]
    _i, lines = buy(env, [(env["item"], "5", "100"), (env["svc"], "1", "50")])
    texts = []
    for data in (ret(env, []), ret(env, [rline(lines[0], "9")]), ret(env, [rline(lines[1])], stock_kind="statement"),
                 ret(env, [rline(lines[0]), rline(lines[1]), free_line(env)]), ret(env, [free_line(env)], sup=env["usd_sup"],
                                                                                  currency_code="USD", fx_rate="50"),
                 ret(env, [free_line(env, "0")]), {**ret(env, [free_line(env)]), "supplier_id": None}):
        texts += [text for _level, text in s.review(data)["checks"]]
    slang = ("اللي", "مش ", "مفيش", "اختار", "ضيف", "فاضي", "فاضل", "من غير ض", "من غير فا", "بت", "بيق", "أكتر", "قبل كده", "دي")
    assert len(texts) > 20 and not [t for t in texts if any(word in t for word in slang)]


def test_purchase_invoice_search_window(env, make, monkeypatch):
    """«من فاتورة» بأيقونة بحث زي مرتجع البيع، ومعاها رقم فاتورة المورد."""
    import app.ui.dialogs.lookup_dialog as mod

    a, _l = buy(env, [(env["item"], "5", "100")], supplier_invoice_no="SUP-778")
    b, _l = buy(env, [(env["item"], "2", "90")], d=D2)
    seen = []

    def choose(self):
        seen.append(([t for _k, t in self.table.columns], [r["id"] for r in self.table.rows], self.table.item(2, 2).text()))
        self.selected_id = a
        return 1

    monkeypatch.setattr(mod.LookupDialog, "exec", choose)
    screen = make()
    assert screen.inv_edit.currentData() == b
    screen.inv_button.click()
    assert seen == [(["رقم الفاتورة", "التاريخ", "رقم فاتورة المورد", "الإجمالي"], ["__free__", b, a], "SUP-778")]
    assert screen.inv_edit.currentData() == a and screen.add_qty.text() == "5"
    from app.ui.dialogs.return_dialogs import InvoicePickerDialog

    shown = []
    monkeypatch.setattr(InvoicePickerDialog, "exec", lambda self: shown.append([r["id"] for r in self._rows]) or 0)
    screen.pick_button.click()                                                        # «فواتير المشتريات» على المختارة بس
    assert shown == [[a]]
