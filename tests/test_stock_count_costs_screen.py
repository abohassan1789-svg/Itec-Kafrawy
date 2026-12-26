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
def make(env, monkeypatch):  # noqa: F811
    from app.ui.common import messages
    from app.ui.screens.stock_counts_screen import StockCountsScreen

    monkeypatch.setattr(messages, "ask_conflict", lambda _p, exc: env["shown"].append(messages.error_text(exc)))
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


# ---- من المراجعة المستقلة ------------------------------------------------------------------------
@pytest.mark.parametrize("counted", ["183", "189", "190", "191"])
def test_blind_review_does_not_reveal_the_book(env, make, monkeypatch, counted):
    """رسالة «وزّع الفرق» كانت بتختفي لما الأعمى يكتب الرصيد بالظبط."""
    three(env)
    deny(monkeypatch, "show_book")
    review = env["service"].review(data(env, [line(env["item"], counted)]))
    assert review["ready"] and not [c for c in review["checks"] if c[0] != "ok"]


def test_blind_review_does_not_reveal_a_later_issue(env, monkeypatch):
    buy(env, 1, 10, "20")
    sell(env, 2, 6, d=D3, cost="20")
    deny(monkeypatch, "show_book", "negative")
    seen = {n: env["service"].review(data(env, [line(env["item"], str(n))]))["checks"] for n in (3, 6)}
    assert seen[3] == seen[6]
    with pytest.raises(BusinessError, match="إظهار الدفتري") as refused:
        env["service"].save_draft(None, data(env, [line(env["item"], "3")]), post=True)
    assert "ITM" not in str(refused.value) and "كابل" not in str(refused.value)


def test_blind_post_of_an_unsplit_item_names_no_item(env, monkeypatch):
    three(env)
    deny(monkeypatch, "show_book")
    with pytest.raises(BusinessError, match="إظهار الدفتري") as refused:
        env["service"].save_draft(None, data(env, [line(env["item"], "183")]), post=True)
    assert "ITM" not in str(refused.value) and "كابل" not in str(refused.value)


def test_failed_sheet_stops_the_post_and_clears_the_old_table(env, make, monkeypatch):
    """جهاز تاني خلّى الفعلي 0، والجدول ماتحمّلش وقت الترحيل: كان بيسأل بالعدّ القديم ويرحّل الجديد."""
    three(env)
    s = env["service"]
    cid = s.save_draft(None, data(env, [line(env["item"], "190")]))
    screen = make(new=False)
    screen.load(cid)
    version = saved(env, cid)[(env["item"], "invoice")]["row_version"]
    s.save_draft(cid, data(env, [line(env["item"], "0", row_version=version)]))
    with monkeypatch.context() as m:
        m.setattr(s, "sheet", broken)
        screen.post_count()
        assert screen.rows == [] and screen.current_record["status"] == "draft"
        screen.edit_record()
        assert screen.mode == "view"                                        # تعديل من غير جدول = لأ
    assert qty_at(env) == 190


def test_cancel_during_an_outage_does_not_show_the_unsaved_count(env, make, monkeypatch):
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "190")]))
    screen = make(new=False)
    screen.load(cid)
    screen.edit_record()
    count(screen, "0")
    monkeypatch.setattr(env["service"], "sheet", broken)
    screen.cancel()
    assert screen.rows == []


def test_date_change_does_not_hide_a_conflict(env, make, monkeypatch):
    three(env)
    s = env["service"]
    asked = []
    from app.ui.common import messages

    monkeypatch.setattr(messages, "ask_conflict", lambda _p, exc: asked.append(str(exc)) and False)
    cid = s.save_draft(None, data(env, [line(env["item"], "190")]))
    screen = make(new=False)
    screen.load(cid)
    screen.edit_record()
    count(screen, "0")
    version = saved(env, cid)[(env["item"], "invoice")]["row_version"]
    s.save_draft(cid, data(env, [line(env["item"], "188", row_version=version)]))
    screen.date_edit.setDate(QDate(D3.year, D3.month, D3.day))
    assert cell(screen, "C_COUNT") == "0"
    screen.save()
    assert asked and saved(env, cid)[(env["item"], "invoice")]["counted_qty"] == 188


def test_hidden_filter_does_not_stay_on(env, make):
    three(env)
    buy(env, 1, 5, "20", it=env["item2"])
    screen = make()
    chips = {c.property("value"): c for c in screen.row_buttons.buttons()}
    count(screen, "183")
    chips["diff"].click()
    assert screen.grid.isRowHidden(1)
    screen.blind_check.setChecked(True)
    assert not screen.grid.isRowHidden(1)
    screen.blind_check.setChecked(False)
    chips["un"].click()
    screen.type_combo.setCurrentIndex(screen.type_combo.findData("direct"))
    screen.add_row(env["item"], "invoice")
    screen._apply_filter()
    assert not screen.grid.isRowHidden(0)


@pytest.mark.parametrize("who", ["choice", "permission"])
def test_blind_post_still_warns_about_uncounted_items(env, make, monkeypatch, who):
    from app.ui.common import messages

    buy(env, 1, 5, "20")
    buy(env, 2, 7, "20", it=env["item2"])
    if who == "permission":
        deny(monkeypatch, "show_book")
    screen = make()
    screen.blind_check.setChecked(who == "choice")
    screen.zero_check.setChecked(True)
    screen.select_row(0)
    screen.grid.item(0, screen._input_column).setText("5")
    asked = []
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, text: asked.append(text) and False)
    screen.post_count()
    assert "لم تُعدّ: 1" in asked[-1] and "صفر" in asked[-1]


@pytest.mark.parametrize("editing", [True, False])
def test_post_refuses_lines_the_screen_did_not_show(env, make, monkeypatch, editing):
    """جهاز تاني ضاف صنف بعد ما الشاشة اتحمّلت: الترحيل يقف ويوريه الأول."""
    from app.ui.common import messages

    s = env["service"]
    buy(env, 1, 10, "20")
    buy(env, 2, 5, "20", it=env["item2"])
    cid = s.save_draft(None, data(env, [line(env["item"], "10")]))
    screen = make(new=False)
    screen.load(cid)

    def other_device():
        s.save_draft(cid, data(env, [line(env["item2"], "1")]))
        return True

    monkeypatch.setattr(messages, "ask_conflict", lambda *_a: False)
    if editing:
        screen.edit_record()
        other_device()
    else:
        monkeypatch.setattr(messages, "ask_yes_no", lambda *_a: other_device())
    screen.post_count()
    assert s.get_count(cid)["status"] == "draft" and qty_at(env, it=env["item2"]) == 5


def test_bad_count_is_marked_in_the_blind_count(env, make):
    three(env)
    screen = make()
    screen.blind_check.setChecked(True)
    screen.grid.item(0, screen._input_column).setText("12x")
    assert "ليس رقمًا" in screen.grid.item(0, screen._input_column).toolTip()
    screen._refresh_review()
    assert "تم عدّ 0 من 1" in screen.checks_label.text() and "غير صحيحة: 1" in screen.checks_label.text()


def test_single_cost_can_be_erased_and_moved(env, make):
    buy(env, 1, 10, "20")
    screen = make()
    count(screen, "15")
    panel = screen.split_panel
    assert not panel.clear_button.isEnabled()                               # التلقائي مافيهوش حاجة تتفرّغ
    panel.new_cost.setText("25")
    panel.add_cost()
    panel.tile(D(25)).take()                                                # الفرق كله ينتقل للسعر الجديد
    assert pairs(screen) == [(D(25), 5)]
    panel.clear_split()
    edit = panel.tile(D(20)).edit
    screen.show()
    screen.activateWindow()
    edit.setFocus()
    edit.setText("")
    edit.textEdited.emit("")
    if edit.hasFocus():
        assert edit.text() == ""                                            # الخانة ماتتمليش وهو بيمسح
    share(screen, 20, "3")
    share(screen, 25, "2")
    assert pairs(screen) == [(D(20), 3), (D(25), 2)] and panel.left == 0


def test_bad_share_stays_on_its_item(env, make):
    """رقم غلط واتنقل لصنف تاني أو الجدول اتحسب من جديد: يفضل ظاهر على صنفه، والحفظ يقف."""
    three(env)
    buy(env, 1, 5, "20", it=env["item2"])
    screen = make()
    count(screen, "183")
    share(screen, "149.76", "-7س")
    screen.zero_check.setChecked(True)
    screen.zero_check.setChecked(False)
    assert screen.split_panel.tile(D("149.76")).edit.text() == "-7س" and screen.split_panel.error
    screen.select_row(1)
    assert "غير صحيح" in cell(screen, "C_COST") and not screen.split_panel.error
    screen.save()
    assert screen.mode == "new" and "ليس رقمًا" in env["shown"][-1]
    screen.select_row(0)
    share(screen, "149.76", "-7")
    screen.save()
    assert screen.mode == "view"


def test_losing_view_hides_what_was_loaded(env, make, remote_reader):
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "183", unit_cost="156.81")]))
    revoke = remote_reader(f"{PERM}.view", f"{PERM}.show_book", f"{PERM}.edit", f"{PERM}.save")
    screen = make(new=False)
    screen.load(cid)
    revoke(f"{PERM}.show_book")
    revoke(f"{PERM}.view")
    screen.refresh_screen()
    screen._refresh_review()
    text = all_text(screen)
    assert "156.81" not in text and "190" not in text
    assert not any(row.get("layers") or row.get("book_qty") for row in screen.rows)


def test_refused_type_change_restores_the_whole_header(env, make, monkeypatch):
    from app.ui.common import messages

    three(env)
    screen = make()
    screen.type_combo.setCurrentIndex(screen.type_combo.findData("annual"))
    screen.zero_check.setChecked(True)
    count(screen, "183")
    with monkeypatch.context() as m:
        m.setattr(messages, "ask_yes_no", lambda *_a: False)
        screen.type_combo.setCurrentIndex(screen.type_combo.findData("direct"))
        assert screen.type_combo.currentData() == "annual"
    with monkeypatch.context() as m:
        m.setattr(env["service"], "sheet", broken)
        screen.type_combo.setCurrentIndex(screen.type_combo.findData("direct"))
    assert screen.type_combo.currentData() == "annual" and screen.zero_check.isChecked()
    assert cell(screen, "C_COUNT") == "183"


def test_import_opens_when_the_type_changes(env, make):
    three(env)
    screen = make(direct=True)
    assert not screen.import_button.isEnabled()
    screen.type_combo.setCurrentIndex(screen.type_combo.findData("periodic"))
    assert screen.import_button.isEnabled()


def test_saving_does_not_read_line_by_line(env):
    s, db = env["service"], env["db"]
    ids = [env["item"], *(item(db, f"صنف {n}") for n in range(19))]
    for n, it in enumerate(ids):
        buy(env, n + 1, 10, "20", it=it)

    def statements(items):
        from app.database import db as module

        real, seen = module.Tx.fetch_all, []
        module.Tx.fetch_all = lambda self, *a, **k: (seen.append(1), real(self, *a, **k))[1]
        try:
            s.save_draft(None, data(env, [line(i, "9") for i in items]))
        finally:
            module.Tx.fetch_all = real
        return len(seen)

    assert statements(ids) <= statements(ids[:1]) + 1


def test_table_is_computed_once_when_opened(env, make, monkeypatch):
    three(env)
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "183")]))
    screen = make(new=False)
    calls, real = [], screen._refresh_rows
    monkeypatch.setattr(screen, "_refresh_rows", lambda: (calls.append(1), real()))
    screen.load(cid)
    assert len(calls) == 1
    screen.edit_record()
    assert len(calls) == 3                                                  # النسخة الجديدة، وبعدها فتح الخانات


@pytest.mark.parametrize("change", ["warehouse", "type"])
def test_draft_moved_to_another_place_can_be_posted_at_once(env, make, change):
    """سطور المخزن (أو النوع) القديم بتتمسح مع الحفظ — مش «عدّ من جهاز تاني»."""
    buy(env, 1, 10, "20")
    buy(env, 2, 4, "30", wh=env["branch"])
    cid = env["service"].save_draft(None, data(env, [line(env["item"], "9")]))
    screen = make(new=False)
    screen.load(cid)
    screen.edit_record()
    if change == "warehouse":
        screen.warehouse.setCurrentIndex(screen.warehouse.findData(env["branch"]))
        count(screen, "3")
    else:
        screen.type_combo.setCurrentIndex(screen.type_combo.findData("direct"))
        screen.add_row(env["item"], "invoice")
        count(screen, "-2")
    screen.post_count()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert (qty_at(env), qty_at(env, wh=env["branch"])) == ((10, 3) if change == "warehouse" else (8, 4))


def test_grid_and_cards_stay_on_the_same_item(env, make):
    """الانتقال لصنف والخلية اللي قبله لسه مفتوحة للكتابة: السطر المحدد = الصنف اللي في الكارت."""
    items = [env["item"], env["item2"], env["item3"]]
    for n, it in enumerate(items):
        buy(env, n * 2 + 1, 10, "20", it=it)
        buy(env, n * 2 + 2, 10, "30", it=it)
    screen = make()
    screen.show()
    QApplication.processEvents()
    for r in (0, 2, 1):
        screen.select_row(r)
        screen.grid.item(r, screen._input_column).setText("18")
        screen.split_panel.tiles[0].take()
        chosen = [index.row() for index in screen.grid.selectionModel().selectedRows()]
        assert (screen.grid.currentRow(), chosen, screen._sel) == (r, [r], r)
        QApplication.processEvents()
        chosen = [index.row() for index in screen.grid.selectionModel().selectedRows()]
        assert (screen.grid.currentRow(), chosen, screen._sel) == (r, [r], r)


# ---- ورقة العدّ بسطر لكل سعر تكلفة ------------------------------------------------------------
HEADS = ["كود الصنف", "اسم الصنف", "النوع", "الوحدة", "سعر التكلفة", "الدفتري", "الفعلي"]


@pytest.fixture()
def sheet_file(tmp_path):
    """يصدّر من الشاشة، يكتب «الفعلي» قصاد كل سعر (ومعاه سطور زيادة)، ويرجّع مسار الملف."""
    from openpyxl import load_workbook

    def fill(screen, counted, extra=()):
        path = tmp_path / "count.xlsx"
        screen.export_excel(str(path))
        wb = load_workbook(path)
        ws = wb.worksheets[0]
        for r in range(2, ws.max_row + 1):
            ws.cell(r, 7).value = counted.get(str(ws.cell(r, 5).value))
        for values in extra:
            ws.append(values)
        wb.save(path)
        return str(path)

    return fill


def rows_of(path):
    from openpyxl import load_workbook

    return [list(r) for r in load_workbook(path).worksheets[0].iter_rows(values_only=True)]


def test_sheet_has_a_row_for_each_cost(env, make, tmp_path):
    three(env)
    screen = make()
    path = tmp_path / "count.xlsx"
    screen.export_excel(str(path))
    head, *rows = rows_of(path)
    assert head == HEADS
    assert [r[4:] for r in rows] == [[149.76, 25, None], [156.81, 61, None], [159.91, 104, None]]


def test_counts_by_cost_fill_total_and_split(env, make, sheet_file):
    three(env)
    screen = make()
    screen.import_excel(sheet_file(screen, {"149.76": 20, "156.81": 61, "159.91": 106}))
    assert cell(screen, "C_COUNT") == "187" and cell(screen, "C_DIFF") == "-3"
    assert pairs(screen) == [(D("149.76"), -5), (D("159.91"), 2)] and not screen._states[0]["need"]
    screen.post_count()
    assert screen.current_record["status"] == "posted", env["shown"]
    assert layers(env) == [(D("149.76"), 20), (D("156.81"), 61), (D("159.91"), 106)]


def test_blank_cost_keeps_its_balance(env, make, sheet_file):
    three(env)
    screen = make()
    screen.import_excel(sheet_file(screen, {"156.81": 60}))
    assert cell(screen, "C_COUNT") == "189" and pairs(screen) == [(D("156.81"), -1)]
    screen.post_count()
    assert layers(env) == [(D("149.76"), 25), (D("156.81"), 60), (D("159.91"), 104)], env["shown"]


def test_blank_cost_is_zero_when_uncounted_is_zero(env, make, sheet_file):
    three(env)
    screen = make()
    screen.zero_check.setChecked(True)
    screen.import_excel(sheet_file(screen, {"156.81": 60}))
    assert cell(screen, "C_COUNT") == "60"
    assert pairs(screen) == [(D("149.76"), -25), (D("156.81"), -1), (D("159.91"), -104)]


def test_item_with_no_counts_stays_uncounted(env, make, sheet_file):
    three(env)
    buy(env, 200, 5, "30", it=env["item2"])
    screen = make()
    screen.import_excel(sheet_file(screen, {"30": 4}))
    assert (cell(screen, "C_COUNT", 0), cell(screen, "C_COUNT", 1)) == ("", "4")


def test_equal_total_with_moved_costs_and_all_zero(env, make, sheet_file):
    """المجموع زي الدفتري والأسعار متبدّلة ← توزيع مجموعه صفر · وكل الأسعار صفر ← كلها بتتصفّر."""
    three(env)
    screen = make()
    screen.import_excel(sheet_file(screen, {"149.76": 24, "156.81": 62}))
    assert cell(screen, "C_COUNT") == "190" and pairs(screen) == [(D("149.76"), -1), (D("156.81"), 1)]
    screen.import_excel(sheet_file(screen, {"149.76": 0, "156.81": 0, "159.91": 0}))
    assert cell(screen, "C_COUNT") == "0" and not screen._states[0]["need"]
    screen.post_count()
    assert layers(env) == [], env["shown"]


def test_new_cost_row_is_added_and_reported(env, make, sheet_file):
    three(env)
    screen = make()
    code = screen.rows[0]["item_code"]
    screen.import_excel(sheet_file(screen, {"149.76": 25}, [[code, "", "", "", 170, None, 3]]))
    assert cell(screen, "C_COUNT") == "193" and pairs(screen) == [(D(170), 3)]
    assert "170" in env["shown"][-1] and code in env["shown"][-1]


def test_import_uses_the_balance_of_now(env, make, sheet_file):
    """حركة من جهاز تاني والشاشة مفتوحة: الفرق بيتحسب على الرصيد الحالي، والترحيل مايقفش."""
    three(env)
    screen = make()
    path = sheet_file(screen, {"149.76": 30})
    buy(env, 300, 5, "149.76")
    screen.import_excel(path)
    assert cell(screen, "C_COUNT") == "195" and cell(screen, "C_DIFF") == "مطابق"
    screen.post_count()
    assert screen.current_record["status"] == "posted", env["shown"]


def test_counted_costs_are_exported_again(env, make, sheet_file, tmp_path):
    three(env)
    screen = make()
    screen.import_excel(sheet_file(screen, {"149.76": 20}, [[screen.rows[0]["item_code"], "", "", "", 170, None, 3]]))
    path = tmp_path / "again.xlsx"
    screen.export_excel(str(path))
    assert [r[4:] for r in rows_of(path)[1:]] == [[149.76, 25, 20], [156.81, 61, 61], [159.91, 104, 104], [170, 0, 3]]
    before = pairs(screen)
    screen.import_excel(str(path))
    assert pairs(screen) == before


def test_old_total_sheet_still_imports(env, make, tmp_path):
    from openpyxl import Workbook

    three(env)
    screen = make()
    wb = Workbook()
    wb.active.append(["كود الصنف", "الفعلي"])
    wb.active.append([screen.rows[0]["item_code"], 183])
    wb.save(tmp_path / "old.xlsx")
    screen.import_excel(str(tmp_path / "old.xlsx"))
    assert cell(screen, "C_COUNT") == "183" and screen.split_panel.left == -7


def test_bad_cost_rows_stop_the_file(env, make, sheet_file):
    three(env)
    screen = make()
    code = screen.rows[0]["item_code"]
    for extra, word in (([code, "", "", "", 149.76, None, 3], "مكرر"), ([code, "", "", "", None, None, 3], "بدون سعر"),
                        ([code, "", "", "", "غلط", None, 3], "ليس رقمًا"), ([code, "", "", "", -4, None, 3], "بالسالب")):
        screen.import_excel(sheet_file(screen, {"149.76": 20}, [extra]))
        assert word in env["shown"][-1] and cell(screen, "C_COUNT") == ""


def test_negative_cost_balance(env, make, sheet_file):
    """السعر السالب: الفاضي يفضل زي ما هو، ولو المجموع بقى سالب الملف بيقف، والصفر بيقفله."""
    buy(env, 1, 2, "10")
    buy(env, 2, 10, "20")
    sell(env, 1, 5, d=D2, allow=True)
    screen = make()
    assert [x["qty"] for x in screen.rows[0]["layers"]] == [-3, 10]
    screen.import_excel(sheet_file(screen, {"20": 1}))
    assert "بالسالب" in env["shown"][-1] and cell(screen, "C_COUNT") == ""
    screen.import_excel(sheet_file(screen, {"10": 0, "20": 7}))
    assert cell(screen, "C_COUNT") == "7" and pairs(screen) == [(D(10), 3), (D(20), -3)]


def test_costs_stay_hidden_in_the_sheet(env, make, sheet_file, tmp_path, monkeypatch):
    three(env)
    screen = make()
    priced = sheet_file(screen, {"149.76": 20})
    screen.blind_check.setChecked(True)
    path = tmp_path / "blind.xlsx"
    screen.export_excel(str(path))
    assert rows_of(path)[0] == [h for h in HEADS if h not in ("سعر التكلفة", "الدفتري")] and len(rows_of(path)) == 2
    deny(monkeypatch, "show_book")
    blind = make()
    blind.export_excel(str(path))
    assert "سعر التكلفة" not in rows_of(path)[0] and len(rows_of(path)) == 2
    blind.import_excel(priced)
    assert "صلاحية" in env["shown"][-1] and cell(blind, "C_COUNT") == ""


def test_imported_split_survives_saving(env, make, sheet_file):
    three(env)
    screen = make()
    screen.import_excel(sheet_file(screen, {"149.76": 20, "159.91": 106}))
    screen.save()
    again = make(new=False)
    again.load(screen.current_id)
    assert cell(again, "C_COUNT") == "187" and pairs(again) == [(D("149.76"), -5), (D("159.91"), 2)]
    again.edit_record()
    again.import_excel(sheet_file(again, {"149.76": 24, "156.81": 61, "159.91": 104}))
    again.save()                                                            # الفرق بقى على سعر واحد
    rec = saved(env, again.current_id)[(env["item"], "invoice")]
    assert (rec["counted_qty"], rec["unit_cost"], rec["costs"]) == (189, D("149.76"), [])


def test_virtual_warehouse_sheet_has_no_costs(env, make, sheet_file, tmp_path):
    three(env)
    buy(env, 400, 10, "20", wh=env["virtual"])
    screen = make()
    priced = sheet_file(screen, {"149.76": 20})
    screen.warehouse.setCurrentIndex(screen.warehouse.findData(env["virtual"]))
    path = tmp_path / "virtual.xlsx"
    screen.export_excel(str(path))
    assert "سعر التكلفة" not in rows_of(path)[0] and len(rows_of(path)) == 2
    screen.import_excel(priced)
    assert "الوهمي" in env["shown"][-1] and cell(screen, "C_COUNT") == ""


def test_file_limit_counts_items_not_costs(env, monkeypatch):
    """الحد على الأصناف: صفوف الأسعار ماتتحسبش أصناف زيادة."""
    from app.services import stock_count_service as module

    s, codes = env["service"], [i["item_code"] for i in env["service"].item_states(
        [(env["item"], "invoice"), (env["item2"], "invoice")], env["main"], D2)]
    monkeypatch.setattr(module, "MAX_LINES", 1)
    rows = [{"row": n, "code": codes[0], "cost": n, "counted": 1} for n in range(2, 7)]
    good, errors = s.match_sheet(rows)
    assert not errors and len(good) == 1 and len(good[0]["counts"]) == 5
    with pytest.raises(BusinessError, match="الحد الأقصى"):
        s.match_sheet([*rows, {"row": 9, "code": codes[1], "cost": 5, "counted": 1}])


def test_big_file_reads_the_whole_warehouse(env, make, sheet_file, monkeypatch):
    """ملف بأصناف كتير: أرصدة المخزن كله مرة واحدة بنفس النتيجة، ومن غير ما أصناف زيادة تدخل الجدول."""
    from app.services import stock_count_service as module

    monkeypatch.setattr(module, "WHOLE_WAREHOUSE", 0)
    three(env)
    buy(env, 200, 5, "30", it=env["item2"])
    screen = make()
    screen.import_excel(sheet_file(screen, {"149.76": 20}))
    assert pairs(screen) == [(D("149.76"), -5)] and [cell(screen, "C_COUNT", r) for r in (0, 1)] == ["185", ""]
    assert len(screen.service.item_states([(env["item"], "invoice")], env["main"], D2)) == 1
