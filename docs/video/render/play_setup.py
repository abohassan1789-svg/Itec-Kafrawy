"""الفصول 2–4: شركة فاضية بتتجهّز على الشاشات نفسها (بيانات الشركة ← الأصناف والأطراف ← أول المدة)."""
from __future__ import annotations

from lib import (
    BRANCH, COMPANY, CUSTOMER, PANEL, PROJECT, SUPPLIER, Stage, button, cards, click_cell, confirm, entry, go, pick, row_of, screen, seed_items,
    seed_parties, seed_stock, select_row, settle, tree_item,
)


def ch02(s: Stage, db) -> None:
    db.execute("DELETE FROM core.fiscal_years")
    db.execute("UPDATE core.company_settings SET name_ar = 'شركتي'")
    w = screen(s, "company", "بيانات الشركة")
    s.point(1, "الاسم", w.name_ar, "الاسم")
    s.point(1, "والعنوان", w.address, "العنوان")
    s.point(1, "والسجل", w.commercial_register, "السجل التجاري")
    s.point(1, "التسجيل", w.tax_registration_no, "التسجيل الضريبي")
    s.step(2, "تعديل", w.edit_button, w.edit_button.click, "تعديل", shift=-.2)
    s.type(2, "نكتب", w.name_ar, COMPANY, "الاسم")
    s.type(2, "البيانات", w.address, "مدينة نصر — القاهرة", "العنوان", shift=.1)
    s.step(2, "حفظ", w.save_button, None, "حفظ")

    def ask(box):
        s.point(2, "هل", box, "هل تريد الحفظ؟", focus=box, zoom=1.6, shift=-.3)
        s.point(2, "الجاهز", button(box, "لا"), "الاختيار الجاهز", focus=box, zoom=1.9)
        s.step(2, "بالغلط", button(box, "نعم"), button(box, "نعم").click, "نعم", focus=box, zoom=1.9)
    s.modal(w.save_button.click, ask)

    go(s, 3, "sys", "fiscal_years", "لا", back=1.5)
    w = screen(s, "fiscal_years", "السنة المالية والفترات")
    s.point(3, "داخل", w.table, "السنين المالية", zoom=1)
    s.step(4, "سنه", w.new_button, w.new_button.click, "سنة جديدة")
    s.point(4, "اولها", w.start_date, "من")
    s.point(4, "واخرها", w.end_date, "إلى")
    s.step(4, "ونحفظ", w.save_button, w.save_button.click, "حفظ")
    s.point(4, "والشهور", w.periods_table, "الشهور", zoom=1, shift=.2)

    go(s, 5, "sys", "currencies", "عمله", back=1.6)
    w = screen(s, "currencies", "العملات وأسعار الصرف")
    s.step(5, "الحسابات", (w.table, row_of(w.table, "EGP"), None), lambda: select_row(w.table, "EGP"), "الجنيه المصري")
    s.point(5, "المصري", w.is_base, "عملة أساسية")
    s.point(5, "كل", (w.table, row_of(w.table, "EGP"), None), "كل الأرصدة بالجنيه", zoom=1.15)
    s.point(6, "بالدولار", (w.table, row_of(w.table, "USD"), None), "دولار")
    s.point(6, "اليورو", (w.table, row_of(w.table, "EUR"), None), "يورو")
    s.step(6, "العمله", (w.table, row_of(w.table, "USD"), None), lambda: select_row(w.table, "USD"), "نقف على العملة")
    s.step(6, "تسجيل", w.rate_button, None, "تسجيل سعر")

    def rate(box):
        s.type(6, "ونكتب", box.rate, "50.25", "سعر اليوم", focus=box, zoom=1.6)
        ok = button(box, "حفظ")
        s.step(6, "اليوم", ok, ok.click, "حفظ", focus=box, zoom=1.6)
    s.modal(w.rate_button.click, rate)
    s.point(6, "تاخده", (w.rates_table, 0, None), "آخر سعر")
    go(s, 6, "sys", "tax_codes", "اما", back=-.1)
    w = screen(s, "tax_codes", "أكواد الضريبة")
    s.point(6, "اكواد", w.table, "نسب الضريبة", zoom=1)

    go(s, 7, "sys", "roles", back=1.4)
    w = screen(s, "roles", "مجموعات الصلاحيات")
    tree, w.editor.ask_password = w.editor.tree, lambda *_a: "Delete@2026"     # كلمة سر «حذف» وهمية بدل نافذة السؤال
    tree.setCurrentItem(tree_item(tree, "فاتورة الشراء"))
    s.point(7, "يري", _check(w, "عرض"), "من يرى", shift=-.2)
    s.point(7, "يكتب", _check(w, "إضافة"), "من يكتب")
    s.point(7, "يرحل", _check(w, "ترحيل"), "من يرحّل")

    def new():
        w.new_button.click()
        w.role_code.setText("ACC")
    s.step(8, "مجموعه", w.new_button, new, "مجموعة جديدة")
    s.type(8, "المحاسبين", w.role_name_ar, "المحاسبين", "اسم المجموعة", shift=-.4)

    def allow(text):
        from PySide6.QtCore import Qt
        tree_item(tree, text).setCheckState(0, Qt.Checked)
    s.finish()                                                              # قبل ما الشجرة تتزحلق للقسم
    s.step(8, "ونعلم", entry(tree, tree_item(tree, "الحسابات")), lambda: allow("الحسابات"), "نعلّم على المسموح", shift=.1)
    s.finish()
    s.step(8, "مسموح", entry(tree, tree_item(tree, "المشتريات")), lambda: allow("المشتريات"), shift=-.3)
    s.step(8, "وبعدين", w.save_button, w.save_button.click, "حفظ", shift=.15)
    go(s, 8, "sys", "users", "شاشه", back=.2)
    w = screen(s, "users", "المستخدمين")
    s.step(8, "مستخدم", w.new_button, w.new_button.click, "مستخدم جديد")

    def user():
        w.username.setText("sara")
        w.full_name.setText("سارة محمود")
    s.step(8, "باسمه", w.username, user, "اسم المستخدم", "type")
    s.type(8, "مروره", w.password, "Sara@2026", "كلمة المرور")
    s.choose(8, "مجموعته", w.role_combo, "المحاسبين", "المجموعة", shift=-.3)
    s.step(9, "ولو", w.save_button, w.save_button.click, "حفظ", shift=.1)
    go(s, 9, "sys", "user_permissions", "محتاج", back=.2)
    w = screen(s, "user_permissions", "صلاحيات المستخدم")
    s.step(9, "نسمح", (w.table, row_of(w.table, "sara"), None), lambda: select_row(w.table, "sara"), "المستخدم", shift=.4)
    s.step(9, "صلاحيات", w.edit_button, w.edit_button.click, "تعديل")
    grid = w.editor.table
    r = next(r for r in range(grid.rowCount()) if grid.item(r, 2) and _pid(grid, r, 2) and r > 2)
    s.step(9, "غير", (grid, r, 2), lambda: click_cell(grid, r, 2), "سماح لوحده")
    s.step(9, "كلها", w.save_button, w.save_button.click, "حفظ")

    go(s, 10, "sys", "backup", "وقبل", back=1.1)
    w = screen(s, "backup", "النسخ الاحتياطي")
    # شكل بس: الزراير الحقيقية بتفتح مجلدات الجهاز وبتحفظ إعداداته
    s.step(10, "مجلد", w.change_folder_button, lambda: w.folder_label.setText("مجلّد النسخ: ⁦D:\\Backups⁩"), "تغيير مجلّد النسخ")
    s.point(10, "الاحتياطيه", w.folder_label, "المجلد", shift=.2, zoom=1.1)
    s.step(10, "اهم", w.shutdown_checkbox, lambda: w.shutdown_checkbox.setChecked(True), "نسخة عند الإغلاق")
    s.point(10, "لانها", w.save_settings_button, "حفظ الإعدادات")


def _check(w, text: str):
    return next(c for c in w.editor.action_checks.values() if c.text() == text)


def _pid(grid, r: int, c: int):
    from app.ui.common.override_matrix import PID_ROLE
    return grid.item(r, c).data(PID_ROLE)


def ch03(s: Stage, db) -> None:
    from app.services.employee_service import EmployeeService
    from app.services.item_category_service import ItemCategoryService
    from app.services.sales_engineer_service import SalesEngineerService
    db.execute("UPDATE inv.warehouses SET name_ar = %s WHERE is_default", [BRANCH])
    es, cs, en = EmployeeService(db), ItemCategoryService(db), SalesEngineerService(db)
    es.save_employee(None, {**es.new_defaults(), "name_ar": "حسام فتحي", "job_title": "أمين مخزن", "is_storekeeper": True})
    cs.save_category(None, {**cs.new_defaults(), "name": "كابلات"})
    en.save_engineer(None, {**en.new_defaults(), "name_ar": "م. كريم سامي"})

    w = screen(s, "chart_of_accounts", "شجرة الحسابات")
    s.point(1, "الحسابات", w.tree, "شجرة الحسابات", zoom=1, shift=.4)
    for word, key in (("للبرنامج", "asset"), ("وفيها", "liability"), ("يستقر", "equity"), ("كل", "revenue"), ("نسجله", "expense")):
        s.step(1, word, w.type_tabs[key], w.type_tabs[key].click)
    s.step(2, "ندوس", w.new_button, w.new_button.click, "حساب جديد", shift=.2)
    s.type(2, "جديد", w.name_ar, "مصروفات المعرض", "الاسم")
    s.point(2, "تحت", w.parent_combo, "الحساب الأب")
    go(s, 2, "acc", "default_accounts", "الحسابات", back=.3)
    w = screen(s, "default_accounts", "الحسابات الافتراضية")
    s.point(2, "المبيعات", (w.table, 0, None), "المبيعات تنزل فين")
    tax = next(i for i in range(w.groups_list.count()) if "ضر" in w.groups_list.item(i).text())
    s.step(2, "والضريبه", entry(w.groups_list, tax), lambda: w.groups_list.setCurrentRow(tax), "الضريبة")
    go(s, 2, "acc", "cost_centers", "ومراكز", back=-.1)
    w = screen(s, "cost_centers", "مراكز التكلفة")
    s.point(2, "علي", w.tree, "مراكز التكلفة", zoom=1)
    s.step(2, "الفروع", w.root_tabs[15], w.root_tabs[15].click, shift=.4)

    go(s, 3, "inv", "warehouses", "البيانات", back=1.5)
    w = screen(s, "warehouses", "المخازن")
    s.point(3, "نكتبها", w.name_ar, "نكتبها مرة واحدة")
    s.point(3, "نختارها", w.table, "ونختارها في أي مستند", zoom=1.15)
    s.step(4, "مخزن", w.new_button, w.new_button.click, "مخزن جديد")
    s.type(4, "الاسم", w.name_ar, "المخزن الرئيسي", "الاسم")
    s.choose(4, "الامين", w.keeper, "حسام", "أمين المخزن")
    s.step(4, "المخزن", w.is_default, w.is_default.click, "المخزن الافتراضي")
    s.step(4, "فينزل", w.save_button, w.save_button.click, "حفظ")
    go(s, 5, "inv", "units_brands", "ومن", back=.4)
    w = screen(s, "units_brands", "الوحدات والماركات")
    units = w.units.table
    for word, name in (("المتر", "متر"), ("والعدد", "عدد"), ("والكرتونه", "كرتونة")):
        s.point(5, word, (units, row_of(units, name), None), name)
    go(s, 5, "inv", "item_categories", "انواع", back=.55)
    w = screen(s, "item_categories", "أنواع الأصناف")
    for word, name in (("كابلات", "كابلات"), ("ولوحات", "لوحات"), ("وانذار", "إنذار")):
        s.point(5, word, entry(w.tree, tree_item(w.tree, name)), name)

    go(s, 6, "inv", "items", "بطاقه", back=1.5)
    w = screen(s, "items", "الأصناف")
    s.point(6, "نشتريه", w.unit, "الوحدة")
    s.point(6, "نبيعه", w.sale_price, "سعر البيع")
    s.point(6, "حساب", w.account_views["sales"], "الحسابات")
    s.step(7, "صنف", w.new_button, w.new_button.click, "صنف جديد")
    s.point(7, "بيطلع", w.code_edit, "الكود لوحده")
    s.type(7, "لوحه", w.name, PANEL, "الاسم")
    s.choose(8, "النوع", w.category, "لوحات", "النوع", shift=.1)
    s.point(8, "حسابات", [w.account_views["inventory"], w.account_views["sales_ret"]], "الحسابات من النوع", zoom=1.2)
    s.point(8, "الوحده", w.unit, "الوحدة الأساسية")
    s.step(8, "نضيف", w.add_unit_button, w.add_unit_button.click, "+ وحدة تانية")
    combo, factor = w.units_table.cellWidget(0, 0), w.units_table.cellWidget(0, 1)
    s.choose(8, "وحده", combo, "كرتونة", "كرتونة")
    s.type(8, "كام", factor, "12", "فيها كام قطعة")
    s.type(9, "تسعه", w.sale_price, "9800", "سعر البيع")
    s.type(9, "الطلب", w.reorder_level, "3", "حد الطلب")
    s.point(9, "الصنف", w.is_service, "صنف خدمي — للخدمات بس")
    s.step(9, "ونحفظ", w.save_button, w.save_button.click, "حفظ")

    go(s, 10, "sales", "customer_groups", "قبل", back=1.5)
    w = screen(s, "customer_groups", "مجموعات العملاء")
    s.step(10, "نعمل", w.new_button, w.new_button.click, "مجموعة جديدة")
    s.type(10, "مقاولين", w.name_ar, "مقاولين", "اسم المجموعة")
    s.type(10, "مده", w.terms, "45", "مدة السداد")
    s.type(10, "الايتمان", w.credit_limit, "100000", "حد الائتمان")
    s.step(10, "واحده", w.save_button, w.save_button.click, "حفظ")
    s.point(10, "ياخدهم", [w.terms, w.vat_tax], "بينزلوا لأي عميل جديد", zoom=1.2)
    go(s, 10, "purch", "supplier_groups", "والموردين", back=-.1)
    w = screen(s, "supplier_groups", "مجموعات الموردين")
    s.point(10, "بنفس", w.table, "مجموعات الموردين", zoom=1.15)

    go(s, 11, "sales", "customers", "عميل", back=1.6)
    w = screen(s, "customers", "العملاء")
    s.point(11, "بطاقه", [w.code_edit, w.control_account], "بطاقة العميل", zoom=1.15)
    s.point(11, "فواتيره", w.table, "العملاء", zoom=1.15)
    s.step(12, "عميل", w.new_button, w.new_button.click, "عميل جديد")
    s.type(12, "شركه", w.name_ar, CUSTOMER, "الاسم")
    s.choose(12, "المجموعه", w.group, "مقاولين", "المجموعة")
    s.point(12, "مده", [w.terms, w.currency], "نزلوا لوحدهم", zoom=1.2)
    s.point(12, "والضريبه", w.vat_tax, "الضريبة")
    s.point(13, "مده", w.terms, "مدة السداد")
    s.point(13, "الايتمان", w.credit_limit, "حد الائتمان")
    s.step(13, "ونحفظ", w.save_button, w.save_button.click, "حفظ")

    go(s, 14, "purch", "suppliers", "والمورد", back=1.5)
    w = screen(s, "suppliers", "الموردين")
    s.step(14, "مورد", w.new_button, w.new_button.click, "مورد جديد")
    s.type(14, "موسسه", w.name_ar, SUPPLIER, "الاسم")
    s.point(14, "المجموعه", w.group, "المجموعة")
    s.step(14, "ونحفظ", w.save_button, w.save_button.click, "حفظ")
    go(s, 14, "hr", "employees", "ومن", back=0)
    w = screen(s, "employees", "الموظفين")
    s.step(14, "نضيف", w.new_button, w.new_button.click, "موظف جديد")
    s.type(14, "هيستلم", w.name_ar, "محمود عادل", "الاسم", shift=-.2)
    for word, key, name in (("عهده", "custody", "عهدة"), ("خزنه", "treasurer", "أمين خزينة"), ("مخزن", "storekeeper", "أمين مخزن")):
        s.step(14, word, w.role_checks[key], w.role_checks[key].click, name)
    s.step(14, "شفت", w.save_button, w.save_button.click, "حفظ")

    go(s, 15, "cash", "treasuries", "لكل", back=1.5)
    w = screen(s, "treasuries", "الخزائن")
    s.point(15, "حساب", w.table, "كل خزنة وحسابها", zoom=1.15)
    s.point(15, "شجره", w.account_view, "الحساب")
    s.step(16, "خزنه", w.new_button, w.new_button.click, "خزنة جديدة")
    s.type(16, "اسمها", w.name_ar, "خزينة المعرض", "الاسم")
    s.point(16, "وعملتها", w.currency, "العملة")
    s.step(16, "ونحفظ", w.save_button, w.save_button.click, "حفظ")
    s.point(16, "بيتفتح", w.account_view, "حسابها اتفتح لوحده")
    go(s, 16, "cash", "banks", "البنكي", back=.7)
    w = screen(s, "banks", "البنوك")
    s.point(16, "البنوك", w.new_button, "حساب بنكي جديد", shift=.1)

    go(s, 17, "sales", "projects", "التوريد", back=1.4)
    w = screen(s, "projects", "أوامر التوريد")
    s.point(17, "ايرادات", [w.name_edit, w.center], "المشروع ومركز تكلفته", zoom=1.2)
    s.point(17, "ربحه", w.table, "أوامر التوريد", zoom=1.15)
    s.step(18, "جديد", w.new_button, w.new_button.click, "أمر جديد")
    s.type(18, "اسم", w.name_edit, PROJECT, "اسم المشروع")
    s.step(18, "العميل", w.customer, lambda: pick(w.customer, "الواحة"), "العميل", "type")
    s.step(18, "ومركز", w.center, lambda: pick(w.center, "توريد"), "مركز التكلفة", "type")
    s.type(18, "قيمه", w.amount, "250000", "قيمة الأمر")
    s.step(18, "مهندس", w.engineer, lambda: pick(w.engineer, "كريم"), "مهندس المبيعات", "type")
    s.type(18, "نسبته", w.percent, "2", "النسبة")
    s.step(18, "هنا", w.save_button, w.save_button.click, "حفظ")
    s.point(18, "الفواتير", (w.table, 0, None), "بنختاره في أي مستند", zoom=1.2)


def ch04(s: Stage, db) -> None:
    seed_items(db)
    seed_parties(db)
    seed_stock(db, ("كابل نحاس 4×16 مم", "كاشف دخان عنواني"))
    go(s, 2, "inv", "opening_stock", "من", back=.9)
    w = screen(s, "opening_stock", "بضاعة أول المدة")
    s.point(2, "جدول", w.grid, "زي الإكسل", zoom=1)
    s.step(2, "تعديل", w.edit_button, w.edit_button.click, "تعديل")
    s.point(2, "المخزن", w.warehouse, "المخزن")
    r = row_of(w.grid, PANEL)
    s.step(2, "خمسه", (w.grid, r, 4), lambda: w.grid.item(r, 4).setText("5"), "الرصيد", "type")
    s.step(2, "سته", (w.grid, r, 5), lambda: w.grid.item(r, 5).setText("6900"), "السعر", "type")
    s.step(3, "ولو", w.save_button, w.save_button.click, "حفظ", shift=.3)
    s.point(3, "نموذج", w.template_button, "نموذج فاضي")
    s.point(3, "استيراد", w.import_button, "استيراد من إكسل")

    go(s, 4, "acc", "opening_balances", "باقي", back=1.3)
    w = screen(s, "opening_balances", "الأرصدة الافتتاحية")
    s.point(4, "الارصده", w.sections_list, "كل حاجة ليها قسم", nth=1, zoom=1.15)
    for word, name in (("الخزاين", "الخزائن"), ("والبنوك", "البنوك"), ("والعملا", "العملاء"), ("والموردين", "الموردين")):
        i = next(i for i in range(w.sections_list.count()) if name in w.sections_list.item(i).text())
        s.step(4, word, entry(w.sections_list, i), lambda i=i: w.sections_list.setCurrentRow(i))
    s.step(4, "نكتب", w.edit_button, w.edit_button.click, "تعديل", shift=-.2)
    s.step(4, "الخزنه", entry(w.sections_list, 0), lambda: w.sections_list.setCurrentRow(0), "الخزائن", shift=-.3)
    t = w.section_table
    r = row_of(t, "الرئيسية")
    s.step(4, "متين", (t, r, 3), lambda: t.item(r, 3).setText("200000"), "مدين", "type", shift=.2)
    s.step(6, "ندوس", w.post_button, None, "ترحيل")
    confirm(s, 6, "واحد", w.post_button.click, shift=-.3)
    s.point(6, "كل", w.balance_label, "مدين = دائن", zoom=1.2)
    stock = w.sections_list.count() - 1
    s.point(6, "قيمه", w.balance_label, "ومعاه قيمة البضاعة", zoom=1.2, shift=.1)
    s.point(6, "حساب", w.status_note, "الفرق في الأرصدة الافتتاحية", zoom=1.2)
