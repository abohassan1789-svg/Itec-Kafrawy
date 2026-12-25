"""الفصول 8–10: الخزينة والمصروفات والعهد ← القيود والأصول وآخر السنة ← التقارير والختام."""
from __future__ import annotations

from lib import (
    Stage, button, cards, entry, fill, go, main_window, pick, screen, seed_cash, seed_other, seed_sales, seed_until, settle, tree_item,
)


def _staff(db) -> None:
    """موظف للعهدة، ومهندس على أمر التوريد، وشيك تاني في الحافظة ميعاده قرب (للتنبيهات والتظهير)."""
    from app.services.employee_service import EmployeeService
    from app.services.sales_engineer_service import SalesEngineerService
    es, en = EmployeeService(db), SalesEngineerService(db)
    es.save_employee(None, {**es.new_defaults(), "name_ar": "محمود عادل", "job_title": "مسؤول مشتريات", "takes_custody": True})
    engineer = en.save_engineer(None, {**en.new_defaults(), "name_ar": "م. كريم سامي"})
    db.execute("UPDATE acc.projects SET engineer_id = %s, commission_percent = 2", [engineer])
    seed_other(db)


def ch08(s: Stage, db) -> None:
    seed_until(db, seed_sales)
    _staff(db)
    go(s, 1, "cash", "cash_transfers", back=-.2)
    w = screen(s, "cash_transfers", "حركات الخزائن والبنوك")
    s.step(1, "جديده", w.new_button, w.new_button.click, "حركة جديدة", shift=-.2)
    s.point(1, "الخزنه", w.from_edit, "من الخزنة")
    s.point(1, "للبنك", w.to_edit, "إلى البنك")
    s.step(1, "والمبلغ", w.amount_edit, lambda: fill((w.amount_edit, "50000"), (w.description, "إيداع نقدية الخزينة")), "المبلغ", "type")
    s.step(1, "وترحيل", w.post_button, w.post_button.click, "ترحيل", shift=.1)
    s.point(1, "نسحب", w.type_tabs["withdraw"], "سحب من البنك")
    s.point(1, "نحول", w.type_tabs["t2t"], "بين خزنتين")

    go(s, 3, "cash", "customer_cheques", "العميل", back=.2)
    w = screen(s, "customer_cheques", "شيكات العملاء")
    s.step(3, "شيك", w.new_button, w.new_button.click, "شيك جديد", shift=-.1, zoom=1.25)
    s.step(3, "جديد", w.party_edit, lambda: pick(w.party_edit, "الواحة"), "العميل", "type", zoom=1.25, shift=-.1)
    s.type(3, "رقمه", w.cheque_no, "556301", "رقم الشيك", zoom=1.25)
    s.step(3, "وبنكه", w.bank_edit, lambda: w.bank_edit.set_value(_bank(db)), "بنك الساحب", "type", zoom=1.25, shift=.05)
    s.step(3, "ومبلغه", w.amount_edit, lambda: fill((w.amount_edit, "2344"), (w.description, "باقي حساب الواحة")), "المبلغ", "type", zoom=1.25, shift=.1)
    s.point(3, "استحقاقه", w.due_edit, "الاستحقاق", zoom=1.25)
    s.step(3, "استلام", w.post_button, w.post_button.click, "استلام ✔", shift=-.1)
    s.point(3, "الحافظه", w.status_label, "في الحافظة", shift=-.2)

    def run(line, word, nth, label):
        def handler(box):
            if box.needs_bank and not box.bank_edit.currentData():
                box.bank_edit.set_value(box.bank_edit.first_value())
                settle(.15)
            ok = button(box, "نفّذ")
            s.step(line, word, ok, ok.click, label, shift=.1, focus=box, zoom=1.4)
        return handler
    s.step(4, "نعلم", w.deposit_check, None, "تم الإيداع")
    s.modal(w.deposit_check.click, run(4, "الايداع", 0, "نفّذ"))
    s.step(4, "نعلم", w.done_check, None, "تم التحصيل", nth=1)
    s.modal(w.done_check.click, run(4, "التحصيل", 0, "نفّذ"))
    s.point(4, "رجع", w.step_buttons["bounce"], "رجع من البنك", nth=1, shift=-.2)
    s.point(4, "تنبيهات", w.alert_bar, "تنبيهات الاستحقاق", zoom=1.15)
    go(s, 4, "cash", "supplier_cheques", "وشيكات", back=0)
    v = screen(s, "supplier_cheques", "شيكات الموردين")
    s.point(4, "احنا", v.post_button, "إصدار")
    w = screen(s, "customer_cheques", "شيكات العملاء ")
    s.step(5, "شيك", (w.table, _row(w.table, "901455"), None), lambda: w.table.select_index(_row(w.table, "901455")), "شيك العميل", shift=.2)
    s.point(5, "تظهير", w.step_buttons["endorse"], "تظهير لمورد")
    s.point(5, "حسابه", w.step_buttons["endorse"], "من غير ما نطلع نقدية", zoom=1.8)

    go(s, 6, "acc", "expenses", "كل", back=.7)
    w = screen(s, "expenses", "المصروفات")
    s.point(6, "نوع", w.type_edit, "نوع المصروف")
    s.point(6, "يحدد", w.type_find, "كل الأنواع", zoom=1.6)
    s.step(7, "جديد", w.new_button, w.new_button.click, "مصروف جديد", shift=-.2)
    s.step(7, "نقل", w.type_edit, lambda: pick(w.type_edit, "نقل"), "النوع", "type")
    s.point(7, "الخزنه", w.source_edit, "الخزنة")
    s.type(7, "والمبلغ", w.amount_edit, "1200", "المبلغ", shift=.1)
    s.type(7, "والبيان", w.description, "نقل اللوحات لموقع العميل", "البيان")
    s.step(7, "مشروع", w.mode_combo, lambda: w.mode_combo.setCurrentIndex(1), "التحميل على")
    s.step(7, "امر", w.project_edit, lambda: w.project_edit.set_value(w.project_edit.first_value()), "أمر التوريد", "type")
    s.point(7, "نوزعه", [w.split_equal_button, w.alloc_add_button], "التوزيع على أكتر من أمر")
    s.step(7, "ونرحل", w.post_button, w.post_button.click, "ترحيل", shift=.1)
    s.point(8, "ماذا", w.status_label, "المصروف مرحّل", shift=.2)
    s.point(8, "خطا", w.amount_edit, "المبلغ غلط!", zoom=1.7)
    s.step(9, "الغاء", w.unpost_button, w.unpost_button.click, "إلغاء الترحيل")
    s.point(9, "مسوده", w.status_label, "رجع مسودة")
    s.point(9, "رقمه", w.number_edit, "نفس الرقم", shift=-.1)
    s.step(9, "تعديل", w.edit_button, w.edit_button.click, "تعديل")
    s.type(9, "نصلح", w.amount_edit, "1250", "المبلغ الصح", shift=.1)
    s.step(9, "ونرحل", w.post_button, w.post_button.click, "ترحيل", shift=.2)
    bar = w.tabs.tabBar()
    s.step(9, "القديم", (bar, 1), lambda: w.tabs.setCurrentIndex(1), "القيد")
    s.point(9, "الصح", w.tabs, "القيد الصح مكانه", zoom=1.15)
    w = screen(s, "roles", "مجموعات الصلاحيات")
    tree = w.editor.tree
    tree.setCurrentItem(tree_item(tree, "المصروفات"))
    item = next(i for i in _items(tree) if i.text(0).strip() == "المصروفات" and not i.childCount())
    tree.setCurrentItem(item)
    settle(.2)
    s.point(10, "له", next(c for c in w.editor.action_checks.values() if "إلغاء الترحيل" in c.text()), "إلغاء الترحيل")
    s.point(10, "بتحدد", w.editor.actions_box, "إنت اللي بتحدد", zoom=1.25)

    go(s, 11, "hr", "custody", "العهده", back=1.3)
    w = screen(s, "custody", "العهد")
    s.point(11, "الموظف", w.form_box, "عهدة الموظف", zoom=1.15, shift=-.2)
    s.step(12, "صرف", w.new_button, w.new_button.click, "صرف عهدة")
    s.step(12, "الموظف", w.employee_edit, lambda: pick(w.employee_edit, "محمود"), "الموظف", "type")
    s.point(12, "والخزنه", w.source_edit, "الخزنة")
    s.step(12, "والمبلغ", w.amount_edit, lambda: fill((w.amount_edit, "5000"), (w.description, "مصاريف موقع الواحة")), "المبلغ", "type")
    s.step(12, "ولما", w.post_button, w.post_button.click, "ترحيل", shift=.2)
    s.step(12, "نفتح", w.kind_tabs["settle"], w.kind_tabs["settle"].click, "تسوية عهدة")
    s.step(12, "عهده", w.new_button, w.new_button.click, "جديد", nth=1, shift=-.2)

    def picked(box):
        s.step(12, "عهدته", (box.table, 0, None), lambda: box.checks[0].setChecked(True), "نعلّم على عهدته", shift=.1, focus=box, zoom=1.35)
        ok = next(b for b in box.findChildren(type(w.new_button)) if b.isVisible() and "✔" in b.text())
        ok.click()
    s.step(12, "نعلم", w.employee_edit, None, "الموظف", shift=-.2)
    s.modal(lambda: pick(w.employee_edit, "محمود"), picked)                 # اختيار الموظف بيفتح عهده لوحده

    def line(kind):
        def handler(box):
            if kind == "expense":
                pick(box.type_edit, "مواصلات")
                fill((box.description, "مواصلات فريق التركيب"), (box.amount_edit, "4200"))
            else:
                box.source_edit.set_value(box.source_edit.currentData() or box.source_edit.first_value())
                fill((box.amount_edit, "800"))
            settle(.15)
            box.ok_button.click()
        return lambda: s.modal(lambda: w.add_line(kind), handler)
    s.step(12, "صرف", w.add_expense_button, line("expense"), "صرف إيه", nth=1)
    s.step(12, "ورجع", w.add_return_button, line("return"), "رجع كام", shift=.2)
    s.point(12, "جيبه", w.lines_table, "بنود التسوية", zoom=1.3)
    s.point(12, "يسجل", w.totals_label, "له ولا عليه")

    go(s, 13, "acc", "partner_transactions", "فلوس", back=1.3)
    w = screen(s, "partner_transactions", "حركات الشركاء")
    s.step(13, "ايداع", w.kind_tabs["deposit"], w.kind_tabs["deposit"].click, "إيداع شريك")
    s.step(13, "سحب", w.kind_tabs["withdrawal"], w.kind_tabs["withdrawal"].click, "سحب شريك", shift=.1)
    s.step(13, "ارباح", w.kind_tabs["distribution"], w.kind_tabs["distribution"].click, "توزيع أرباح", shift=-.2)
    go(s, 13, "sales", "engineer_commissions", "ومهندسين", back=.2)
    w = screen(s, "engineer_commissions", "صرف نسب مهندسين المبيعات")
    w.new_button.click()
    settle(.2)
    s.step(13, "المهندس", w.engineer, lambda: w.engineer.set_value(w.engineer.first_value()), "المهندس", "type")
    s.step(13, "والامر", w.order, lambda: w.order.set_value(w.order.first_value()), "أمر التوريد", "type")
    s.step(13, "والفتره", w.quick_buttons["year"], w.quick_buttons["year"].click, "الفترة: السنة كلها")
    s.point(13, "يحسب", [w.cards["revenue"], w.cards["total"]], "النسبة محسوبة", zoom=1.1)
    go(s, 13, "sales", "engineer_payments", "وبعدين", back=-.2)
    w = screen(s, "engineer_payments", "سداد مهندسين المبيعات")
    s.point(13, "السداد", w.new_button, "سداد جديد", shift=.1)


def _bank(db) -> int:
    return db.fetch_value("SELECT id FROM cash.banks WHERE name_ar = 'بنك مصر'")


def _row(table, text: str) -> int:
    return next(r for r in range(table.rowCount()) if any(table.item(r, c) and text in table.item(r, c).text() for c in range(table.columnCount())))


def _items(tree):
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    it = QTreeWidgetItemIterator(tree)
    while it.value():
        yield it.value()
        it += 1


def ch09(s: Stage, db) -> None:
    from PySide6.QtCore import QDate

    seed_until(db, seed_cash)
    go(s, 1, "acc", "journal_entries", back=-.2)
    w = screen(s, "journal_entries", "القيود اليومية")
    s.point(1, "قيوده", w.table, "قيود اتكتبت لوحدها", zoom=1.15)
    s.step(2, "قيد", w.new_button, w.new_button.click, "قيد جديد", shift=.4)
    t = w.lines_table

    def account(row, text):
        return lambda: pick(t.cellWidget(row, 0), text)
    s.step(2, "حساب", t.cellWidget(0, 0), account(0, "مصاريف بنكية"), "حساب مدين", "type")
    s.type(2, "مدين", t.cellWidget(0, 2), "500", "مدين")
    s.step(2, "وحساب", t.cellWidget(1, 0), account(1, "110201"), "حساب دائن", "type")
    s.type(2, "داين", t.cellWidget(1, 3), "500", "دائن")
    s.point(2, "يتساووا", w.balance_label, "مدين = دائن")
    s.point(2, "مش", w.post_button, "ترحيل")

    go(s, 3, "acc", "fixed_assets", "السياره", back=1.3)
    w = screen(s, "fixed_assets", "سجل الأصول الثابتة")
    s.point(3, "اصول", [w.name_edit, w.category_edit], "الأصل وفئته", zoom=1.2)
    s.point(3, "قيمتها", cards(w)["book"], "القيمة الدفترية")

    def new():
        w.new_button.click()
        for edit in (w.purchase_date, w.start_date):
            edit.setDate(QDate(2026, 12, 1))
    s.step(4, "جديد", w.new_button, new, "أصل جديد", shift=-.1)
    s.type(4, "اسمه", w.name_edit, "سيارة نقل", "الاسم", shift=-.2)
    s.step(4, "وفيته", w.category_edit, lambda: pick(w.category_edit, "سيار"), "الفئة", "type", shift=.1)
    s.type(4, "وتكلفته", w.cost_edit, "60000", "التكلفة", shift=.1)
    s.type(4, "وعمره", w.life_edit, "5", "العمر بالسنين")
    s.step(4, "ونرحل", w.post_button, w.post_button.click, "ترحيل", shift=.2)
    go(s, 4, "acc", "depreciation", "شهر", back=.2)
    w = screen(s, "depreciation", "الإهلاك")
    s.point(4, "الشهر", w.month_combo, "الشهر")
    s.step(4, "نحفظ", w.draft_button, w.draft_button.click, "حفظ مسودة", shift=.2)
    s.step(4, "ونرحل", w.post_button, w.post_button.click, "ترحيل", nth=1, shift=.2)
    s.point(4, "لكل", w.asset_table, "قيد واحد لكل الأصول", zoom=1.1)
    go(s, 4, "acc", "asset_disposals", "ولو", back=-.1)
    w = screen(s, "asset_disposals", "بيع / استبعاد الأصول")
    s.point(4, "بيع", w.kind_chips["cash"], "بيع")
    s.point(4, "واستبعاد", w.kind_chips["scrap"], "استبعاد")

    go(s, 5, "acc", "year_closing", "نهايه", back=1.4)
    w = screen(s, "year_closing", "إقفال السنة")
    s.point(5, "الحسابات", [w.revenue_value.parentWidget(), w.expense_value.parentWidget()], "الإيرادات والمصروفات")
    s.point(5, "الربح", w.net_value.parentWidget(), "صافي الربح")
    s.point(5, "الارباح", w.after_value.parentWidget(), "الأرباح المحتجزة")
    go(s, 6, "acc", "fx_revaluation", "عندك", back=.4)
    w = screen(s, "fx_revaluation", "إعادة تقييم العملات")
    s.point(6, "تقييم", w.month_combo, "إعادة التقييم الأول")
    w = screen(s, "year_closing", "إقفال السنة ")
    s.point(6, "بتراجع", [w.check_rows[0], w.check_rows[-1]], "بنود المراجعة", zoom=1.15)
    s.point(6, "ناقص", w.check_rows[_bad(w)], "اللي ناقص")
    s.point(6, "صلحه", w.ready_label, "جاهز ولا لأ")
    s.point(6, "اقفال", w.close_button, "إقفال السنة")
    s.point(6, "محدش", w.status_edit, "بعدها السنة مقفولة")
    s.point(6, "الاقفال", w.reopen_button, "إلغاء الإقفال", nth=1)


def _bad(w) -> int:
    from PySide6.QtWidgets import QLabel
    return next((i for i, row in enumerate(w.check_rows) if any("✖" in x.text() for x in row.findChildren(QLabel))), 0)


def ch10(s: Stage, db) -> None:
    seed_until(db, seed_cash)
    m = s.open(main_window, "الواجهة الرئيسية")
    s.step(1, None, m._rail_buttons["rep"], lambda: m.show_popup("rep"), "", shift=.3, zoom=1)
    buttons = m._popup_buttons
    s.point(1, "تعمل", [b for b in buttons.values() if b.isVisible()], "كل التقارير", zoom=1)
    s.step(2, "نفتح", buttons["customer_statement"], None, shift=.3, zoom=1)
    w = screen(s, "customer_statement", "كشف حساب عميل")
    s.point(2, "الفتره", [w.from_edit, w.to_edit], "الفترة", shift=-.1)
    s.step(2, "والعميل", w.holder_edit, lambda: pick(w.holder_edit, "الواحة"), "العميل", "type", shift=.1)
    s.step(2, "محتاجين", w.run_button, lambda: (w.run_button.click(), settle(.5)), "عرض")
    s.point(2, "ونطبع", w.print_button, "طباعة / PDF")
    s.point(2, "اكسل", button(w, "إكسل"), "تصدير إكسل", shift=-.2)
    last = w.table.rowCount() - 1
    s.point(2, "حساب", (w.table, last, None), "الرصيد صفر", zoom=1.25, shift=-.3)
    screen(s, "warehouse_balances", "أرصدة المخازن")
    s.point(2, "المخازن", s.win.table, "أرصدة المخازن", zoom=1.1, shift=.3)
    w = screen(s, "income_statement", "قائمة الدخل")
    s.point(2, "كلهم", w.table, "قائمة الدخل", zoom=1.1, shift=.2)

    s.finish()
    seed_other(db, invoice=True)                            # عشان ملخص اليوم مايبقاش فاضي
    go(s, 3, "dashboard", "daily_summary", "واول", back=.9)
    w = screen(s, "daily_summary", "ملخص اليوم")
    s.point(3, "ملخص", w.body, "ملخص اليوم", zoom=1)
    s.point(3, "الخزاين", w.cards["treasury"], "الخزائن", zoom=1.25)
    s.point(3, "والبنوك", w.cards["bank"], "البنوك", zoom=1.25)
    s.point(3, "والشيكات", w.check_total, "الشيكات", zoom=1.15)
    s.point(3, "والفواتير", w.cards["customer"], "على العملاء", zoom=1.25)
    w = screen(s, "kpi_dashboard", "المؤشرات الإجمالية")
    s.point(3, "وتبقي", [w.cards["sales"], w.cards["profits"]], "شركتك في نظرة واحدة", zoom=1.05)
