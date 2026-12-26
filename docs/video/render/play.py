"""بيشغّل سيناريو فصل أو أكتر ويصوّره.  py -3.11 docs/video/render/play.py 01 05

الفصول: هنا 1 و5 · play_setup (2–4) · play_trade (6–7) · play_close (8–10) · play_dash (ريلز الداشبورد d1–d5).
"""
from __future__ import annotations

import sys

from lib import Stage, button, cards, company_db, go, item_id, main_window, pick, screen, seed_basics, settle, tick

from PySide6.QtWidgets import QApplication


def ch01(s: Stage, db) -> None:
    from app.services.auth_service import DEFAULT_ADMIN_USERNAME
    from app.ui.screens.login_screen import LoginWindow

    w = s.open(LoginWindow, "تسجيل الدخول")
    s.point(3, "اسم", w.username, "اسم المستخدم")
    s.point(3, "وكلمه", w.password, "كلمة المرور")
    s.type(4, "الاسم", w.username, DEFAULT_ADMIN_USERNAME)
    s.type(4, "كلمه", w.password, "********")
    s.step(4, "دخول", w.login_button, None, "دخول")
    m = s.open(main_window, "الواجهة الرئيسية")
    for word, sid in (("الحسابات", "acc"), ("والمبيعات", "sales"), ("والمشتريات", "purch"), ("والموظفين", "hr"), ("والمخازن", "inv"),
                      ("والخزينه", "cash"), ("والتقارير", "rep")):
        s.point(5, word, m._rail_buttons[sid], zoom=1)
    s.step(5, "نقف", m._rail_buttons["purch"], lambda: m.show_popup("purch"), zoom=1)
    s.step(5, "شاشاته", m._popup_buttons["purchase_invoices"], None, zoom=1)
    seed_basics(db)
    p = screen(s, "purchase_invoices", "فاتورة الشراء")
    p.new_button.click()
    settle(.4)
    s.point(6, "الزراير", [p.new_button, p.exit_button], "شريط الأزرار", zoom=1)
    s.point(6, "والبيانات", [p.number_edit, p.supplier_edit, p.wh_combo], "البيانات", zoom=1)
    s.point(6, "عدسه", p.supplier_button, "عدسة البحث", zoom=1.7)
    s.step(6, "تختار", p.supplier_edit, lambda: pick(p.supplier_edit, "الضياء"), "بالاسم أو بالكود", "type", zoom=1.7)


def ch05(s: Stage, db) -> None:
    from PySide6.QtWidgets import QPushButton

    seed_basics(db)
    go(s, 1, "purch", "purchase_invoices", "فاتوره", back=-.3)
    w = screen(s, "purchase_invoices", "فاتورة الشراء")
    tabs = [b for b in w.findChildren(QPushButton) if b.isVisible() and b.text() in ("الأساسية", "الدفع والعملة", "إضافية")]
    s.point(1, "المخزن", w.lines_table, "البضاعة", zoom=1)
    s.step(2, "جديد", w.new_button, w.new_button.click, "جديد")
    s.point(2, "التاريخ", w.date_edit)
    s.point(2, "والمخزن", w.wh_combo)
    s.step(2, "نكتب", w.supplier_edit, lambda: pick(w.supplier_edit, "الضياء"), "جزء من الاسم ثم Enter", "type")
    s.point(2, "العدسه", w.supplier_button, "أو من العدسة")
    s.type(3, "رقم", w.sinv_edit, "INV-2231", "رقم فاتورة المورد")
    s.point(3, "امر", w.project_edit, "أمر التوريد")
    s.step(4, "الدفع", tabs[1], tabs[1].click, "الدفع والعملة")
    s.point(4, "اجل", w.pay_combo, "آجل / نقدي")
    s.point(4, "تاريخ", w.due_edit, "تاريخ الاستحقاق")
    s.step(4, "والنقدي", w.pay_combo, lambda: w.pay_combo.setCurrentIndex(1), "نقدي")
    s.point(4, "الخزنه", w.source_combo, "الخزنة")
    s.step(4, "هنخليها", w.pay_combo, lambda: w.pay_combo.setCurrentIndex(0), "آجل")
    s.point(5, "نختار", w.currency_edit, "العملة")
    s.point(5, "الصرف", w.rate_edit, "سعر الصرف")
    s.point(6, "اضافه", [w.item_edit, w.add_button], "إضافة صنف", zoom=1)
    s.step(6, "نختار", w.item_edit, lambda: w.item_edit.set_value(item_id(db)), "الصنف", "type")
    s.type(6, "والكميه", w.add_qty, "10", "الكمية")
    s.type(6, "والسعر", w.add_price, "7100", "السعر")
    s.step(6, "وندوس", w.add_button, w.add_button.click, "إضافة")
    s.point(6, "الجدول", (w.lines_table, 0, None), zoom=1.2)
    s.point(7, "واحد", w.pre_value, "قبل الضريبة")
    s.point(7, "ضريبه", w.vat_value, "ضريبة 14%")
    s.point(7, "الاجمالي", w.net_value, "الإجمالي", nth=1)
    s.step(7, "نحفظ", w.save_button, w.save_button.click, "حفظ")

    def yes(box):
        s.step(7, "نرحل", button(box, "نعم"), button(box, "نعم").click, "نعم", shift=.9, focus=box, zoom=1.5)
    s.step(7, "نرحل", w.post_button, None, "ترحيل", shift=-.15)
    s.modal(w.post_button.click, yes)
    settle(.4)

    go(s, 9, "cash", "supplier_payments", "سند", back=-.3)
    v = screen(s, "supplier_payments", "سند صرف")
    s.point(9, "الخزانه", v.source_edit, "الخزنة أو البنك", zoom=1.2)
    s.step(10, "جديد", v.new_button, v.new_button.click, "سند جديد")
    s.step(10, "المورد", v.party_edit, lambda: pick(v.party_edit, "الضياء"), "المورد", "type")
    if not v.source_edit.currentData():
        s.step(10, "والخزنه", v.source_edit, lambda: v.source_edit.set_value(v.source_edit.first_value()), "الخزنة", "type")
    else:
        s.point(10, "والخزنه", v.source_edit, "الخزنة")
    s.type(10, "اربعين", v.amount_edit, "40000", "المبلغ")
    s.type(10, "البيان", v.description, "دفعة من فاتورة لوحات التوزيع", "البيان")

    def invoices(box):
        s.point(11, "ونعلم", (box.table, 0, None), "الفاتورة", zoom=1.28, focus=box)
        s.step(11, "الفاتوره", (box.table, 0, box.C_CHECK if hasattr(box, "C_CHECK") else 0), lambda: tick(box), zoom=1.28, focus=box)
        s.point(11, "وزع", box.auto_button, "وزّع الأقدم الأول", zoom=1.28, focus=box)
        s.step(11, "لوحده", box.ok_button, box.ok_button.click, "تمام", zoom=1.28, focus=box)
    s.step(11, "الفواتير", v.alloc_pick_button, None, "الفواتير", nth=0)
    s.modal(v.alloc_pick_button.click, invoices)
    kpi = cards(v)
    s.point(12, "المورد", kpi["party"], "رصيد المورد: قبل ← بعد")
    s.point(12, "الخزنه", kpi["source"], "رصيد الخزنة: قبل ← بعد")
    s.step(12, "نرحل", v.post_button, v.post_button.click, "ترحيل", nth=1)
    s.point(12, "نرحل", v.status_label, "مرحّل", nth=1, shift=1.5)
    settle(.4)
    r = screen(s, "purchase_returns", "مرتجع المشتريات")
    r.new_button.click()
    settle(.3)
    s.point(13, "مرتجع", r.new_button, "مرتجع جديد", zoom=1)
    s.step(13, "المورد", r.supplier_edit, lambda: pick(r.supplier_edit, "الضياء"), "المورد", "type")
    s.point(13, "والفاتوره", r.inv_edit, "الفاتورة الأصلية")
    s.point(13, "والكميه", r.add_qty, "الكمية")
    s.point(13, "ونرحل", r.post_button, "ترحيل")


def main(names: list[str]) -> None:
    import play_close
    import play_dash
    import play_setup
    import play_trade
    from app.ui.common.theme import apply_app_theme
    chapters = {**vars(play_setup), **vars(play_trade), **vars(play_close), **vars(play_dash), **globals()}
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    apply_app_theme(app)
    for no in names:
        with company_db() as db:
            s = Stage(no)
            try:
                chapters[f"ch{no}"](s, db)
            finally:
                s.save()


if __name__ == "__main__":
    main(sys.argv[1:])
