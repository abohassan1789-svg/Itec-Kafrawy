"""الفصول 6–7: البيع والتحصيل ← المخازن (بعد شراء الفصل 5)."""
from __future__ import annotations

from lib import (
    PANEL, Stage, button, cards, entry, fill, go, item_id, pick, row_of, screen, seed_purchase, seed_sales, seed_until, settle, tick,
)


def ch06(s: Stage, db) -> None:
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QPushButton

    seed_until(db, seed_purchase)
    go(s, 1, "sales", "sales_invoices", back=-.2)
    w = screen(s, "sales_invoices", "فاتورة البيع")
    s.point(1, "فاتوره", w.status_badge, "فاتورة البيع", zoom=1.6)
    s.point(1, "الايراد", w.net_value.parentWidget(), "إيراد")
    s.point(1, "واذن", w.lines_table, "إذن صرف", zoom=1.1)
    s.point(1, "ودين", w.customer_edit, "دين على العميل")
    s.step(2, "جديد", w.new_button, w.new_button.click, "جديد", shift=-.2)
    s.step(2, "الواحه", w.customer_edit, lambda: pick(w.customer_edit, "الواحة"), "العميل ثم Enter", "type", shift=-.2)
    s.step(2, "امر", w.project_edit, lambda: pick(w.project_edit, "تجهيز"), "أمر التوريد", "type")
    s.type(2, "نكتب", w.ref_edit, "PO-118", "رقم أمر العميل")
    pay = next(b for b in w.findChildren(QPushButton) if b.isVisible() and b.text() == "الدفع والعملة")
    s.step(3, "الدفع", pay, pay.click, "الدفع والعملة")
    s.point(3, "رصيد", w.credit_edit, "رصيد العميل / حد الائتمان")
    s.point(3, "عارف", w.credit_edit, "عليه كام قبل ما نبيع", zoom=1.8)

    s.step(4, "الصنف", w.item_edit, lambda: w.item_edit.set_value(item_id(db)), "الصنف", "type")
    s.point(4, "لوحه", w.cost_panel, "أسعار التكلفة", nth=1, zoom=1.5)
    prices = w.cost_panel.list
    s.point(5, "خمس", entry(prices, 0), "5 لوحات بـ 6,900", zoom=1.8)
    s.point(5, "وعشر", entry(prices, 1), "10 لوحات بـ 7,100", zoom=1.8)
    s.point(6, "بنختار", w.cost_panel, "نختار السعر", zoom=1.5)
    s.step(6, "سته", entry(prices, 0), lambda: w.cost_panel._on_clicked(prices.item(0)), "نبيع من 6,900", zoom=1.8)
    s.point(6, "تكلفه", w._cost_boxes[0], "سعر التكلفة")
    s.point(7, "سعر", w.add_price, "سعر البيع")
    s.type(7, "تلاته", w.add_qty, "3", "الكمية", shift=-.2)
    s.step(7, "واضافه", w.add_button, w.add_button.click, "إضافة", shift=.5)
    s.point(7, "عايز", w.profit_value.parentWidget(), "التكلفة والربح")
    s.step(7, "دوس", (w.lines_table, 0, None), lambda: w._on_row(0), "السطر", zoom=1.2)
    s.point(7, "تحت", [w.item_edit, w.add_tax], "نزل تحت")
    s.step(7, "وحدثه", w.add_button, w.add_button.click, "تحديث السطر")
    s.point(8, "الصنف", w.add_disc, "خصم على الصنف")
    s.point(8, "الفاتوره", [w.disc_pct_edit, w.disc_amount_edit], "خصم على الفاتورة")
    s.point(8, "بالنسبه", w.disc_pct_edit, "نسبة", zoom=1.7)
    s.point(8, "بالمبلغ", w.disc_amount_edit, "مبلغ", zoom=1.7)
    s.step(9, "ولو", (w.lines_table, 0, None), lambda: w._on_row(0), "", zoom=1.2, shift=.1)
    s.type(9, "اكبر", w.add_qty, "20", "كمية أكبر من الرصيد")
    s.step(9, "البرنامج", w.add_button, w.add_button.click, "تحديث السطر", shift=-.2)
    s.point(9, "ينبهك", (w.lines_table, 0, None), "تنبيه الرصيد", zoom=1.3)

    def three():
        w._on_row(0)
        w.add_qty.setText("3")
        w.add_button.click()
    s.step(9, "حد", w.add_button, three, "نرجّعها 3", shift=.7)

    s.point(10, "الاجمالي", [w.pre_value.parentWidget(), w.net_value.parentWidget()], "الإجماليات")
    s.point(10, "تسعه", w.pre_value.parentWidget(), "قبل الضريبة")
    s.point(10, "تلاته", w.net_value.parentWidget(), "بالضريبة")
    s.step(10, "نحفظ", w.save_button, w.save_button.click, "حفظ")
    s.point(10, "ونراجع", w.review_label, "المراجعة", shift=-.1)
    s.step(10, "ونرحل", w.post_button, None, "ترحيل", shift=-.1)

    def yes(box):
        s.step(10, "ولو", button(box, "نعم"), button(box, "نعم").click, "نعم", shift=.1, focus=box, zoom=1.5)
    s.modal(w.post_button.click, yes)
    settle(.4)
    s.point(10, "ناقصه", w.review_label, "أي ناقص بيتكتب هنا")

    s.step(12, "طباعه", w.print_button, None, "طباعة / PDF")

    def preview(box):
        settle(2.5)
        s.point(12, "جاهزه", box, "", focus=box, zoom=1)
        s.finish()
        box.reject()
    s.modal(w.print_button.click, preview)
    s.point(12, "قديمه", w.find_button, "افتح القديمة")
    s.point(12, "تكرار", w.dup_button, "تكرار", shift=-.1)
    s.point(12, "محتاجه", w.lines_table, "غيّر اللي محتاجه بس", zoom=1.1)

    s.point(13, "وبيسال", w.find_button, "البحث", zoom=1.7)
    s.step(13, "اف", w.find_button, None, "F1", zoom=1.7)

    def search(box):
        s.step(13, "الفتره", box.date_from, lambda: box.date_from.setDate(QDate(2026, 10, 1)), "الفترة", "type", focus=box, zoom=1.15)
        s.type(13, "اسمه", box.keyword, "الواحة", "الاسم أو الرقم", focus=box, zoom=1.15)
        settle(.8)

        def open_it():
            box.table.select_index(0)
            box._choose()
        s.step(13, "ونفتحها", (box.table, 0, None), open_it, "نفتح الفاتورة", focus=box, zoom=1.15)
    s.modal(w.find_button.click, search)
    s.point(13, "نطبعها", w.print_button, "طباعة تاني")
    s.point(13, "رقمها", w.einv_button, "الرقم الإلكتروني")

    go(s, 14, "cash", "customer_receipts", "سند", back=1.3)
    v = screen(s, "customer_receipts", "سند قبض")
    s.point(14, "نستلمه", v.amount_edit, "اللي استلمناه")
    s.point(14, "ويخفض", cards(v)["party"], "رصيد العميل")
    s.step(15, "جديد", v.new_button, v.new_button.click, "سند جديد", shift=-.2)
    s.step(15, "شركه", v.party_edit, lambda: pick(v.party_edit, "الواحة"), "العميل", "type")

    s.step(15, "عشرين", v.amount_edit, lambda: fill((v.amount_edit, "20000"), (v.description, "دفعة من فاتورة لوحات التوزيع")), "المبلغ", "type", shift=.2)
    s.point(15, "الخزنه", v.source_edit, "الخزنة")

    def invoices(box):
        s.step(15, "نعلم", (box.table, 0, 0), lambda: tick(box), zoom=1.28, focus=box)
        s.step(15, "الفاتوره", box.ok_button, box.ok_button.click, "تمام", zoom=1.28, focus=box)
    s.step(15, "الفواتير", v.alloc_pick_button, None, "الفواتير", shift=-.3)
    s.modal(v.alloc_pick_button.click, invoices)
    s.step(15, "ونرحل", v.post_button, v.post_button.click, "ترحيل", shift=.2)
    s.step(16, "ولو", v.new_button, v.new_button.click, "سند تاني", shift=.1)

    def more():
        pick(v.party_edit, "الواحة")
        fill((v.amount_edit, "5000"))
    s.step(16, "دفع", v.amount_edit, more, "دفع زيادة", "type", shift=.2)
    s.point(16, "الباقي", v.alloc_summary, "الباقي دفعة مقدمة")

    go(s, 17, "sales", "sales_returns", "اذا", back=1.3)
    r = screen(s, "sales_returns", "مرتجع المبيعات")
    s.point(17, "بضاعه", r.lines_table, "البضاعة الراجعة", zoom=1.1)
    s.point(17, "مرتجعا", r.new_button, "مرتجع جديد", shift=-.4)
    s.step(18, "جديد", r.new_button, r.new_button.click, "جديد", shift=.3)
    s.step(18, "العميل", r.party_edit, lambda: pick(r.party_edit, "الواحة"), "العميل", "type")
    s.step(18, "خانه", r.inv_edit, lambda: pick(r.inv_edit, "INV"), "من فاتورة", "type")
    s.point(18, "فالصنف", r.src_combo, "الصنف نزل لوحده")
    s.point(18, "بيعه", [r.add_price, r._cost_boxes[0]], "سعر البيع والتكلفة", shift=-.2)
    s.type(18, "واحد", r.add_qty, "1", "الكمية", shift=-.4)
    s.step(18, "واضافه", r.add_button, r.add_button.click, "إضافة", shift=.2)
    s.step(18, "وترحيل", r.post_button, r.post_button.click, "ترحيل", shift=.2)
    s.point(18, "زرار", r.all_button, "إرجاع كل الفاتورة")

    go(s, 20, "sales", "fake_dispatches", "شاشه", back=1.7)
    f = screen(s, "fake_dispatches", "الصرف الوهمي")
    f.new_button.click()
    settle(.3)
    s.point(20, "الفاتوره", f.lines_table, "شبه الفاتورة", zoom=1.05)
    s.point(20, "المخزن", f.wh_combo, "المخزن الوهمي")
    s.point(20, "للمتابعه", f.affect_check, "التأثير على الحسابات")
    s.point(20, "حول", f.convert_button, "حوّل لفاتورة بيع")


def ch07(s: Stage, db) -> None:
    from app.ui.screens.stock_counts_screen import C_BOOK, C_COUNT, C_DIFF
    from app.ui.screens.stock_transfers_screen import C_FROM, C_TO

    seed_until(db, seed_sales)
    go(s, 1, "inv", "stock_transfers", back=-.2)
    w = screen(s, "stock_transfers", "التحويل بين المخازن")
    s.point(1, "اخر", [w.from_wh, w.to_wh], "من مخزن إلى مخزن", shift=.1)
    s.point(1, "تتغير", w.value_box, "نفس القيمة")
    s.step(2, "جديد", w.new_button, w.new_button.click, "تحويل جديد", shift=-.3)
    s.choose(2, "المخزن", w.from_wh, "الرئيسي", "من مخزن")
    s.choose(2, "الموقع", w.to_wh, "الموقع", "إلى مخزن", shift=-.2)
    s.step(2, "اللوحه", w.item_edit, lambda: w.item_edit.set_value(item_id(db)), "الصنف", "type", shift=-.2)
    prices = w.cost_panel.list
    s.step(2, "تكلفتها", entry(prices, 1), lambda: w.cost_panel._on_clicked(prices.item(1)), "سعر التكلفة 7,100", zoom=1.7)
    s.type(2, "اتنين", w.add_qty, "2", "الكمية", shift=-.2)
    s.step(2, "الشاشه", w.add_button, w.add_button.click, "إضافة", shift=.2)
    from PySide6.QtCore import QRect

    def cells(row, a, b):
        ra, rb = (w.lines_table.visualRect(w.lines_table.model().index(row, c)) for c in (a, b))
        return w.lines_table.viewport(), QRect(ra).united(rb)
    s.point(2, "المخزنين", cells(0, C_FROM, C_TO), "رصيد المخزنين: قبل ← بعد", zoom=1.5)
    s.step(2, "فترحل", w.post_button, w.post_button.click, "ترحيل", shift=.2)

    go(s, 3, "inv", "stock_counts", "الجرد", back=1.3)
    w = screen(s, "stock_counts", "الجرد والتسويات")
    s.point(3, "الدفاتر", w.grid, "الدفتر قصاد الرف", zoom=1.05)
    s.step(4, "جديد", w.new_button, w.new_button.click, "جرد جديد", shift=-.2)
    s.point(4, "المخزن", w.warehouse, "المخزن")
    s.point(4, "ورقه", w.export_button, "ورقة العدّ")
    s.point(4, "يعد", (w.grid, 0, C_COUNT), "عمود الفعلي")
    r = row_of(w.grid, PANEL)
    s.point(4, "الدفتر", (w.grid, r, C_BOOK), "الدفتري 11", zoom=1.6)
    s.step(4, "عشره", (w.grid, r, C_COUNT), lambda: w.grid.item(r, C_COUNT).setText("10"), "الفعلي 10", "type", nth=1, zoom=1.6)
    s.point(4, "عجز", (w.grid, r, C_DIFF), "عجز 1", zoom=1.6)
    w.grid.setCurrentCell(r, C_COUNT)
    tile = next(t for t in w.split_panel.findChildren(type(w.split_panel.tile(_cost("6900")))) if t.cost == _cost("6900"))
    s.point(5, "سعرين", w.split_panel, "توزيع الفرق على الأسعار", zoom=1.3)
    s.step(5, "انهي", tile, tile.take, "من سعر 6,900", zoom=1.6)
    s.step(5, "الباقي", w.fill_button, w.fill_button.click, "الباقي مطابق")
    s.step(5, "ونرحل", w.post_button, w.post_button.click, "ترحيل")
    s.point(5, "وقيد", [w.review_title, w.entry_label], "قيد التسوية", zoom=1.4)
    s.step(6, "عايز", w.new_button, w.new_button.click, "جرد جديد")
    s.step(6, "علم", w.blind_check, w.blind_check.click, "إخفاء الدفتري")
    s.point(6, "فيكتب", w.grid, "الفعلي بس", zoom=1.1)

    # شراء اتسجّل متأخر خلّى تكلفة البيعة 7,100 بدل 6,900 (زي بيانات المتوسط القديمة في tests/test_cost_differences.py)
    db.execute("UPDATE inv.stock_movements SET value = value - 600, unit_cost = 7100 WHERE source_type = 'sales_invoice'")
    db.execute("UPDATE inv.item_costs SET value = value - 600 WHERE item_id = %s", [item_id(db)])
    go(s, 7, "inv", "cost_differences", "احيانا", back=1.2)
    w = screen(s, "cost_differences", "فروق التكلفة")
    s.point(7, "بضاعه", w.grid, "مستندات تكلفتها اتغيّرت", zoom=1.1)
    s.point(7, "شراء", (w.grid, 0, None), "التكلفة قبل وبعد", zoom=1.3)
    s.point(8, "المستندات", w.count_value.parentWidget(), "الملخص")

    def check():
        from PySide6.QtCore import Qt
        w.grid.item(0, 0).setCheckState(Qt.Checked)
    s.step(8, "نعلم", (w.grid, 0, 0), check, "نعلّم عليها")
    s.step(8, "قيد", w.book_button, w.book_button.click, "قيّد الفروق")
    s.point(8, "مطابق", w.ready_label, "المخزون مطابق للدفاتر")
    s.point(8, "اخر", w.grid, "نفتحها آخر كل شهر", zoom=1.05)


def _cost(text: str):
    from decimal import Decimal
    return Decimal(text)
