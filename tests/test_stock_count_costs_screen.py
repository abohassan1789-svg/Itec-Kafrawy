"""شاشة «الجرد» بسعر التكلفة المختار (المرحلة 8، النموذج 1 من mockups/phase6/05_count_cost_split.html): كارت الصنف المحدد وكارت
«توزيع الفرق على أسعار التكلفة» تحت الجدول · المتبقي لازم يبقى صفر · السعر الوحيد والصنف اللي خلص لوحدهم · قفل سعر بالسالب
والصنف مطابق · سعر جديد للزيادة · والدفتري والأسعار مخفيين عن اللي مالوش «إظهار الدفتري»."""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from app.services.errors import BusinessError, PermissionDenied
from tests.test_sales_return_costs_screen import broken
from tests.test_stock_counts import (  # noqa: F401 - env و qapp = fixtures
    D1,
    D2,
    D3,
    buy,
    costs,
    data,
    deny,
    env,
    item,
    layers,
    line,
    qapp,
    qty_at,
    saved,
    sell,
)
from tests.test_stock_transfer_costs_screen import SLANG

PERM = "inv.stock_counts"
COST = "sales.sales_invoices.show_cost"


@pytest.fixture()
def make(env):  # noqa: F811
    from app.ui.screens.stock_counts_screen import StockCountsScreen

    opened = []

    def build(new=True, day=D2, direct=False):
        screen = StockCountsScreen(service=env["service"])
        opened.append(screen)
        if new:
            screen.new_record()
            screen.date_edit.setDate(QDate(day.year, day.month, day.day))
            if direct:
                screen.type_combo.setCurrentIndex(screen.type_combo.findData("direct"))
        return screen

    yield build
    for screen in opened:
        screen.mode = "view"
        screen.close()
        screen.deleteLater()


def three(env):
    """25 بـ 149.76 · 61 بـ 156.81 · 104 بـ 159.91 = 190."""
    for n, (qty, cost) in enumerate(((25, "149.76"), (61, "156.81"), (104, "159.91"))):
        buy(env, 100 + n, qty, cost)


def count(screen, text, r=0):
    """«الفعلي» من كارت الصنف المحدد."""
    screen.select_row(r)
    screen.qty_edit.setText(text)
    screen.qty_edit.textEdited.emit(text)


def share(screen, cost, text):
    """نصيب سعر من الفرق."""
    edit = screen.split_panel.tile(D(str(cost))).edit
    edit.setText(text)
    edit.textEdited.emit(text)


def pairs(screen, r=0):
    return [(c["cost"], c["qty"]) for c in screen._states[r]["costs"]]


def tiles(screen):
    return [(t.cost, t.book) for t in screen.split_panel.tiles]


def cell(screen, column, r=0):
    from app.ui.screens import stock_counts_screen as module

    return screen.grid.item(r, getattr(module, column)).text()


def all_text(screen):
    labels = [w.text() for w in screen.findChildren(QLabel)]
    return "\n".join(labels + [screen.grid.item(r, c).text() for r in range(screen.grid.rowCount())
                               for c in range(screen.grid.columnCount())])


# ---- التوزيع ------------------------------------------------------------------------------
def test_shortage_split_from_the_card(env, make):
    three(env)
    screen = make()
    count(screen, "183")
    assert tiles(screen) == [(D("149.76"), 25), (D("156.81"), 61), (D("159.91"), 104)]
    assert "وزّع" in cell(screen, "C_COST") and screen.split_panel.left == -7
    assert "1" in screen.need_chip.text()
    share(screen, "156.81", "-5")
    assert screen.split_panel.left == -2 and "-2" in cell(screen, "C_COST")
    screen._refresh_review()
    assert not screen._review["ready"]
    screen.split_panel.tile(D("159.91")).take()                             # الضغط على السعر = الباقي كله عليه
    assert screen.split_panel.left == 0 and pairs(screen) == [(D("156.81"), -5), (D("159.91"), -2)]
    assert cell(screen, "C_COST") == "سعران" and cell(screen, "C_VALUE") == "-1,103.87"
    assert not screen.need_chip.isVisibleTo(screen)
    screen.post_count()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert layers(env) == [(D("149.76"), 25), (D("156.81"), 56), (D("159.91"), 102)]
    screen.select_row(0)                                                    # المرحّل: التوزيع زي ما اتسجّل، للعرض
    assert [(t.cost, t.share) for t in screen.split_panel.tiles] == [(D("156.81"), -5), (D("159.91"), -2)]
    assert not any(t.edit.isEnabled() for t in screen.split_panel.tiles)


def test_shares_may_have_different_signs(env, make):
    three(env)
    screen = make()
    count(screen, "183")
    share(screen, "149.76", "-9")
    share(screen, "159.91", "2")
    assert screen.split_panel.left == 0 and pairs(screen) == [(D("149.76"), -9), (D("159.91"), 2)]


def test_single_cost_needs_no_split(env, make):
    buy(env, 1, 25, "310")
    screen = make()
    count(screen, "24")
    assert cell(screen, "C_COST") == "310.00" and screen.split_panel.left == 0
    assert "لا يحتاج إلى توزيع" in screen.split_panel.note_label.text()
    screen.save()
    rec = saved(env, screen.current_id)[(env["item"], "invoice")]
    assert (rec["unit_cost"], rec["costs"]) == (None, [])                    # التلقائي مايتسجّلش كأنه اختيار


def test_zero_count_empties_every_cost(env, make):
    three(env)
    screen = make()
    count(screen, "0")
    assert [t.share for t in screen.split_panel.tiles] == [-25, -61, -104]
    assert not any(t.edit.isEnabled() for t in screen.split_panel.tiles) and screen.split_panel.left == 0


def test_matching_item_closes_a_negative_cost(env, make):
    buy(env, 1, 30, "52")
    sell(env, 2, 4, d=D2, cost="45", allow=True)
    screen = make()
    count(screen, "26")
    assert tiles(screen) == [(D(45), -4), (D(52), 30)] and screen.split_panel.left == 0
    share(screen, 45, "4")
    assert screen.split_panel.left == -4
    screen.split_panel.tile(D(52)).take()
    screen.post_count()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert layers(env) == [(D(52), 26)]


def test_surplus_on_a_new_cost(env, make):
    buy(env, 1, 40, "87.78")
    buy(env, 2, 12, "92.50")
    screen = make()
    count(screen, "55")
    panel = screen.split_panel
    panel.new_cost.setText("95")
    panel.add_cost()
    assert tiles(screen)[-1] == (D(95), 0)
    panel.new_cost.setText("95")                                            # نفس السعر مرتين = نفس الخانة
    panel.add_cost()
    assert len(panel.tiles) == 3
    share(screen, "92.5", "1")
    panel.tile(D(95)).take()
    screen.post_count()
    assert layers(env) == [(D("87.78"), 40), (D("92.5"), 13), (D(95), 2)], env["shown"]


def test_item_without_any_cost_takes_a_typed_one(env, make):
    screen = make()
    assert screen.add_row(env["item3"], "invoice")
    count(screen, "3")
    assert screen.split_panel.tiles == [] and screen.split_panel.new_cost.isEnabled()
    screen.split_panel.new_cost.setText("7")
    screen.split_panel.add_cost()
    screen.split_panel.tile(D(7)).take()
    assert cell(screen, "C_VALUE") == "+21.00"
    screen.save()
    assert saved(env, screen.current_id)[(env["item3"], "invoice")]["unit_cost"] == 7


def test_whole_difference_on_one_cost_follows_the_count(env, make):
    """سعر واحد للفرق كله = ``unit_cost``: «الفعلي» اتغيّر بعدها ← الفرق الجديد كله عليه. والموزّع على سعرين بيتلغي."""
    three(env)
    screen = make()
    count(screen, "183")
    screen.split_panel.tile(D("156.81")).take()
    count(screen, "180")
    assert pairs(screen) == [(D("156.81"), -10)] and screen.split_panel.left == 0
    share(screen, "156.81", "-4")
    screen.split_panel.tile(D("149.76")).take()
    assert len(pairs(screen)) == 2
    count(screen, "181")
    assert pairs(screen) == [] and screen.split_panel.left == -9


def test_other_costs_of_the_item_are_offered(env, make):
    """سعر رصيده خلص في المخزن بيظهر بصفر (البضاعة اللي زادت ممكن تكون منه)."""
    buy(env, 1, 10, "20")
    buy(env, 2, 5, "30")
    sell(env, 3, 5, d=D2, cost="30")
    buy(env, 4, 5, "40", wh=env["branch"])
    screen = make()
    count(screen, "12")
    assert tiles(screen) == [(D(20), 10), (D(30), 0), (D(40), 0)]


def test_bad_share_is_not_saved_silently(env, make):
    three(env)
    screen = make()
    count(screen, "183")
    share(screen, "149.76", "7س")
    assert screen.split_panel.error and "ليس رقمًا" in screen.split_panel.note_label.text()
    screen.save()
    assert screen.mode == "new" and "ليس رقمًا" in env["shown"][-1]
    screen.post_count()
    assert screen.mode == "new"


def test_clear_split_returns_the_saved_line_to_unsplit(env, make):
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "183", costs=costs(("149.76", "-7")))]))
    screen = make(new=False)
    screen.load(cid)
    screen.edit_record()
    screen.select_row(0)
    screen.split_panel.clear_split()
    assert screen.split_panel.left == -7
    screen.save()
    assert saved(env, cid)[(env["item"], "invoice")]["costs"] == []


def test_split_typed_back_is_not_a_change(env, make):
    three(env)
    cid = env["service"].save_draft(None, data(env, [
        line(env["item"], "183", costs=costs(("149.76", "-5"), ("156.81", "-2")))]))
    screen = make(new=False)
    screen.load(cid)
    screen.edit_record()
    screen.select_row(0)
    share(screen, "149.76", "-4")
    assert screen.collect()["lines"]
    share(screen, "149.76", "-5")
    assert screen.collect()["lines"] == []
    count(screen, "182")
    count(screen, "183")                                                    # رجع لنفس العدد: التوزيع اتلغى ← تغيير
    assert screen.collect()["lines"][0]["costs"] == []


# ---- التنقّل -----------------------------------------------------------------------------
def test_enter_goes_from_the_count_to_the_shares_and_the_next_item(env, make):
    three(env)
    buy(env, 1, 5, "20", it=env["item2"])
    screen = make()
    screen.show()
    screen.select_row(0)
    screen.qty_edit.setFocus()
    screen.qty_edit.setText("183")
    screen.qty_edit.textEdited.emit("183")
    QTest.keyClick(screen.qty_edit, Qt.Key_Return)
    first = screen.split_panel.tiles[0].edit
    assert screen.focusWidget() is first
    first.setText("-7")
    first.textEdited.emit("-7")
    QTest.keyClick(first, Qt.Key_Return)                                    # اكتمل ← الصنف اللي بعده
    assert screen._sel == 1 and screen.focusWidget() is screen.qty_edit


def test_need_chip_shows_only_the_items_to_split(env, make):
    three(env)
    buy(env, 1, 5, "20", it=env["item2"])
    screen = make()
    count(screen, "183")
    count(screen, "4", r=1)
    screen.need_chip.click()
    assert [screen.grid.isRowHidden(r) for r in range(2)] == [False, True]


def test_selected_item_is_the_one_in_the_cards(env, make):
    three(env)
    buy(env, 1, 5, "20", it=env["item2"])
    screen = make()
    count(screen, "183")
    count(screen, "4", r=1)
    assert "مفتاح" in screen.item_title.full and tiles(screen) == [(D(20), 5)]
    screen.grid.setCurrentCell(0, 0)
    assert "كابل" in screen.item_title.full and screen.qty_edit.text() == "183" and len(tiles(screen)) == 3
    screen.warehouse.setCurrentIndex(screen.warehouse.findData(env["branch"]))
    assert screen.rows == [] and tiles(screen) == [] and screen.qty_edit.text() == ""


def test_date_change_keeps_the_typed_and_reloads_the_prices(env, make):
    buy(env, 1, 10, "20", d=D1)
    buy(env, 2, 10, "30", d=D3)
    screen = make()
    count(screen, "9")
    assert tiles(screen)[0] == (D(20), 10) and pairs(screen) == [(D(20), -1)]
    screen.date_edit.setDate(QDate(D3.year, D3.month, D3.day))
    screen.select_row(0)
    assert tiles(screen) == [(D(20), 10), (D(30), 10)] and screen.split_panel.left == -11


# ---- الأعطال والأجهزة التانية ------------------------------------------------------------------
def test_lost_connection_while_loading_the_prices(env, make, monkeypatch):
    three(env)
    screen = make()
    with monkeypatch.context() as m:
        m.setattr(env["service"], "cost_choices", broken)
        count(screen, "183")
        assert "انقطع الاتصال" in env["shown"][-1] and len(env["shown"]) == 1
        assert len(tiles(screen)) == 3                                      # أسعار المخزن محمّلة مع الجدول
        share(screen, "149.76", "-7")
        assert screen.split_panel.left == 0
    screen.save()
    assert screen.mode == "view"


def test_refresh_during_an_outage_keeps_the_count(env, make, monkeypatch):
    three(env)
    screen = make()
    warehouses = screen.warehouse.count()
    with monkeypatch.context() as m:
        m.setattr(env["service"], "choices", broken)
        screen.refresh_screen()
    assert screen.warehouse.count() == warehouses and env["shown"]


def test_failed_reload_does_not_lose_the_typed_count(env, make, monkeypatch):
    """السيرفر وقع وقت تغيير التاريخ: العدّ اللي اتكتب لازم يفضل."""
    three(env)
    screen = make()
    count(screen, "183")
    with monkeypatch.context() as m:
        m.setattr(env["service"], "sheet", broken)
        screen.date_edit.setDate(QDate(D3.year, D3.month, D3.day))
    assert len(screen.rows) == 1 and cell(screen, "C_COUNT") == "183"
    assert screen.date_edit.date() == QDate(D2.year, D2.month, D2.day)      # رجع للتاريخ اللي الجدول محسوب عليه


def test_stopped_item_and_warehouse_stay(env, make):
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "183", costs=costs(("149.76", "-7")))]))
    env["db"].execute("UPDATE inv.items SET is_active = false WHERE id = %s", [env["item"]])
    screen = make(new=False)
    screen.load(cid)
    assert "موقوف" in cell(screen, "C_NAME")
    screen.edit_record()
    screen.post_count()
    assert screen.current_record["status"] == "posted", env["shown"]


# ---- الصلاحيات -----------------------------------------------------------------------------
def test_without_show_book_no_book_and_no_prices(env, make, monkeypatch):
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "183", unit_cost="156.81")]))
    deny(monkeypatch, "show_book")
    row = env["service"].sheet(env["main"], D2, cid)[0]
    assert row["unit_cost"] is None and row["layers"] is None
    screen = make(new=False)
    screen.load(cid)
    screen.edit_record()
    assert not screen.cards.isVisibleTo(screen)
    text = all_text(screen)
    assert not [t for t in ("156.81", "149.76", "190", "-7") if t in text], text
    screen.description.setText("راجعته")
    count(screen, "182")
    screen.save()
    rec = saved(env, cid)[(env["item"], "invoice")]
    assert (rec["counted_qty"], rec["unit_cost"]) == (182, D("156.81"))       # السعر اللي مايشوفوش بيفضل
    with pytest.raises(PermissionDenied):
        env["service"].cost_choices(env["item"], "invoice", env["main"], D2)


@pytest.mark.parametrize("codes, price", [(("show_book",), False), (("show_book", COST), True),
                                          (("show_book", "edit"), True)])
def test_who_sees_the_cost(env, make, remote_reader, codes, price):
    """زي باقي الشاشات: السعر للي بيسجّل أو معاه «إظهار التكلفة والربح»، ومعاهم «إظهار الدفتري»."""
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "183", unit_cost="156.81")]), post=True)
    remote_reader(f"{PERM}.view", *(c if "." in c else f"{PERM}.{c}" for c in codes))
    screen = make(new=False)
    screen.load(cid)
    screen._refresh_review()
    text = all_text(screen)
    assert ("156.81" in text) is price and ("1,097.67" in text) is price and "190" in text
    rows = env["service"].list_counts(D1, D3)
    assert (rows[0]["net_value"] is not None) is price
    assert (env["service"].review(data(env, []), cid)["entry"] is not None) is price


def test_poster_without_the_cost_posts_what_the_counter_split(env, make, remote_reader):
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "183", costs=costs(("149.76", "-7")))]))
    remote_reader(f"{PERM}.view", f"{PERM}.show_book", f"{PERM}.post")
    screen = make(new=False)
    screen.load(cid)
    screen._refresh_review()
    assert "149.76" not in all_text(screen) and screen._review["ready"]
    assert "وزّع" not in cell(screen, "C_COST")
    screen.post_count()
    assert screen.current_record["status"] == "posted", env["shown"]


def test_revoked_user_does_not_keep_the_prices(env, make, remote_reader):
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "183", unit_cost="156.81")]))
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.show_book", f"{PERM}.edit", f"{PERM}.save")
    screen = make(new=False)
    screen.load(cid)
    assert "156.81" in all_text(screen)
    revoke(f"{PERM}.show_book")
    screen.refresh_screen()
    screen._refresh_review()
    text = all_text(screen)
    assert "156.81" not in text and "190" not in text and not screen.cards.isVisibleTo(screen)


def test_refusal_messages_hide_the_cost(env, remote_reader):
    """العجز بتاريخ قديم واتصرف بعده: رفض الدفتر فيه سعر التكلفة، واللي بيرحّل بس مايشوفوش."""
    s = env["service"]
    buy(env, 1, 10, "156.81")
    cid = s.save_draft(None, data(env, [line(env["item"], "2")]))
    sell(env, 2, 9, d=D3, cost="156.81")
    remote_reader(f"{PERM}.view", f"{PERM}.show_book", f"{PERM}.post")
    with pytest.raises(BusinessError) as refused:
        s.post(cid)
    assert "156.81" not in str(refused.value)


# ---- المراجعة ---------------------------------------------------------------------------------
def test_queries_do_not_grow_with_the_lines(env):
    s, db = env["service"], env["db"]
    ids = [env["item"], *(item(db, f"صنف {n}") for n in range(29))]
    for n, it in enumerate(ids):
        buy(env, n + 1, 10, "20", it=it)

    def queries(action):
        real, seen = type(db)._run, []
        type(db)._run = lambda self, *a, **k: (seen.append(1), real(self, *a, **k))[1]
        try:
            action()
        finally:
            type(db)._run = real
        return len(seen)

    def review(items):
        return lambda: s.review(data(env, [line(i, "9") for i in items]))

    assert queries(review(ids)) <= queries(review(ids[:1])) + 1


def test_backdated_shortage_is_checked_for_every_line(env, monkeypatch):
    """أكتر من 60 صنف فيهم عجز: المراجعة كانت بتسكت عن «بالسالب»."""
    s, db = env["service"], env["db"]
    ids = [item(db, f"صنف {n}") for n in range(65)]
    for n, it in enumerate(ids):
        buy(env, n + 1, 10, "20", it=it)
    sell(env, 900, 10, it=ids[-1], d=D3, cost="20")
    deny(monkeypatch, "negative")
    review = s.review(data(env, [line(i, "9") for i in ids]))
    assert not review["ready"] and any("بالسالب" in t for state, t in review["checks"] if state == "no")


def test_review_card_and_posted_entry(env, make):
    three(env)
    screen = make()
    count(screen, "183")
    screen.split_panel.tile(D("156.81")).take()
    screen._refresh_review()
    assert "جاهز للترحيل" in screen.review_title.text() and "1,097.67" in screen.entry_label.text()
    assert "1,097.67" in screen.total_label.text()
    screen.post_count()
    screen._refresh_review()
    assert "مرحّل" in screen.review_title.text() and "1,097.67" in screen.entry_label.text()
    screen.unpost_count()
    assert screen.current_record["status"] == "draft" and qty_at(env) == 190


def test_search_opens_on_every_count(env, make):
    three(env)
    s = env["service"]
    old = s.save_draft(None, data(env, [line(env["item"], "190")]), post=True)
    draft = s.save_draft(None, data(env, [line(env["item"], "189", unit_cost="156.81")]))
    screen = make(new=False)
    assert not screen.table.isVisibleTo(screen) and screen.find_button.isEnabled()
    dialog = screen._search_dialog()
    assert {r["id"] for r in dialog.table.rows} == {old, draft}
    dialog.table.select_id(old)
    dialog._choose()
    assert dialog.selected_id == old
    dialog.deleteLater()
    screen.load(old)
    screen.new_record()
    assert not screen.find_button.isEnabled()


# ---- الكلام والمقاس ------------------------------------------------------------------------------
def test_texts_are_formal_arabic(env, make):
    s = env["service"]
    three(env)
    sell(env, 9, 185, d=D3, cost="159.91", allow=True)
    it = env["item"]
    texts = []
    for sent in (data(env, []), data(env, [line(it, "183")]), data(env, [line(it, "x")]), data(env, [line(it, "-1")]),
                 data(env, [line(it, "183", costs=costs(("149.76", "-1")))]), data(env, [], zero=True),
                 data(env, [line(env["item3"], "4")]), data(env, [line(it, "9", unit_cost="159.91")]),
                 data(env, [line(it, "4")], wh=env["virtual"]), {**data(env, []), "warehouse_id": None},
                 data(env, [line(it, "190")], d=D1.replace(year=2030)), data(env, [], ctype="direct"),
                 data(env, [line(it, adjust_qty="-2", reason="")], ctype="direct")):
        review = s.review(sent)
        texts += [t for _s, t in review["checks"]]
        texts += [t for state in review["lines"].values() for t in (state["error"], state["warning"])]
    assert len(texts) > 30 and not [t for t in texts if any(w in t for w in SLANG)]
    screen = make()
    count(screen, "183")
    tips = [w.toolTip() for w in screen.findChildren(QLabel)] + [b.toolTip() for b in (
        screen.zero_check, screen.blind_check, screen.fill_button, screen.post_button, screen.unpost_button,
        screen.import_button, screen.export_button, screen.number_edit, screen.date_edit)]
    assert not [t for t in all_text(screen).split("\n") + tips if any(w in t for w in SLANG)]


def test_nothing_is_cut_on_a_small_screen(env, make):
    for n in range(7):                                                        # 7 أسعار: الخانات بتتسحب مش بتتقص
        buy(env, 200 + n, 5000, f"{9000 + n}.55")
    screen = make()
    count(screen, "34000")
    size = screen.minimumSizeHint()
    assert size.width() <= 1366 and size.height() <= 700, size
    screen.resize(1366, 700)
    screen.show()
    QApplication.processEvents()
    screen._refresh_review()
    QApplication.processEvents()
    for label in screen.findChildren(QLabel):
        if label.isVisible() and label.text() and not label.wordWrap():
            assert label.width() >= label.sizeHint().width() - 1, (label.text(), label.width(), label.sizeHint().width())
    for tile in screen.split_panel.tiles:
        assert tile.edit.width() >= 60
    assert screen.grid.viewport().height() >= 7 * screen.grid.rowHeight(0)
