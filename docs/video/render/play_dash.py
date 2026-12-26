"""ريلز الداشبورد d1–d5 (الكلام في ../dashboard.txt): بيانات سنة كاملة فوق شركة الفصول، والخطوات على الشاشات الأربعة.

NO_LOGO=1 py -3.11 docs/video/render/play.py d2
"""
from __future__ import annotations

import datetime as dt
import re
import time

from lib import CUSTOMER, ITEMS, PROJECT, SUPPLIER, Stage, button, main_window, pick, screen, seed_cash, seed_other, seed_until, settle

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QLabel

from app.ui.common.kpi_charts import MonthColumns

CABLE, PANEL, SENSOR = ITEMS[1][0], ITEMS[0][0], ITEMS[2][0]
CAMERA, BREAKER = "كاميرا مراقبة 4 ميجا", "قاطع كهرباء ثلاثي 100 أمبير"
COST = {CABLE: "300", PANEL: "6900", SENSOR: "900", CAMERA: "1800", BREAKER: "1250"}
PRICE = {CABLE: "410", PANEL: "9800", SENSOR: "1350", CAMERA: "2600", BREAKER: "1700"}
PALM, MARWA, HOSPITAL, SCHOOL = "شركة النخيل للتجارة", "شركة المروة للصناعات", "مستشفى الشفاء التخصصي", "مدارس الفجر الخاصة"
WIRES, ALARM = "شركة الربيع للكابلات", "مؤسسة الأمان للإنذار"
KARIM, SARA, AHMED = "كريم عادل", "سارة محمود", "أحمد فؤاد"
#         المفتاح: (اسم الأمر، العميل، المهندس، القيمة)
ORDERS = {"garage": ("إنارة جراج الواحة", CUSTOMER, KARIM, "180000"), "stores": ("تجديد لوحات مخازن النخيل", PALM, SARA, "260000"),
          "factory": ("شبكة كهرباء مصنع المروة", MARWA, KARIM, "420000"), "hospital": ("إنذار حريق مستشفى الشفاء", HOSPITAL, SARA, "310000"),
          "school": ("كاميرات مدارس الفجر", SCHOOL, AHMED, "120000")}
#         (الشهر، اليوم، المورد، الأصناف، المدفوع بعدها بـ 6 أيام)
BUY = ((2, 3, WIRES, {CABLE: 300, BREAKER: 40}, 90000), (3, 9, SUPPLIER, {PANEL: 8}, 40000), (4, 6, ALARM, {SENSOR: 60, CAMERA: 25}, 60000),
       (5, 11, WIRES, {CABLE: 350, BREAKER: 30}, 80000), (6, 8, SUPPLIER, {PANEL: 7}, 70000), (7, 5, ALARM, {CAMERA: 40, SENSOR: 40}, 75000),
       (8, 10, WIRES, {CABLE: 400}, 165000), (9, 7, SUPPLIER, {PANEL: 9}, 45000), (10, 4, ALARM, {SENSOR: 70, CAMERA: 20}, 85000),
       (11, 3, WIRES, {CABLE: 380, BREAKER: 45}, 95000), (11, 17, SUPPLIER, {PANEL: 6}, 40000), (12, 2, ALARM, {CAMERA: 30, SENSOR: 30}, 60000))
#          (الشهر، اليوم، أمر التوريد، الأصناف، المحصّل بعدها بـ 9 أيام)
SELL = ((2, 12, "garage", {CABLE: 180, BREAKER: 12}, 70000), (3, 15, "stores", {PANEL: 5}, 45000), (4, 14, "hospital", {SENSOR: 40}, 50000),
        (4, 22, "factory", {CABLE: 260}, 90000), (5, 19, "factory", {PANEL: 4, BREAKER: 20}, 70000), (6, 16, "stores", {PANEL: 6}, 85000),
        (7, 13, "school", {CAMERA: 22}, 40000), (7, 21, "garage", {CABLE: 240}, 95000), (8, 18, "factory", {CABLE: 300, BREAKER: 15}, 60000),
        (9, 14, "hospital", {SENSOR: 55, CAMERA: 15}, 98000), (10, 12, "stores", {PANEL: 7}, 80000), (10, 20, "school", {CAMERA: 14}, 20000),
        (11, 8, "factory", {PANEL: 6, CABLE: 200}, 120000), (11, 12, "hospital", {SENSOR: 48}, 60000), (11, 19, "garage", {CABLE: 230}, 65000),
        (11, 25, "stores", {BREAKER: 32}, 40000), (12, 3, "factory", {CABLE: 260, BREAKER: 12}, 90000), (12, 7, "hospital", {CAMERA: 18}, 35000),
        (12, 10, "stores", {PANEL: 4}, 30000), (12, 14, "school", {CAMERA: 9}, 12000))
#          (الشهر، النوع، البيان، المبلغ، أمر التوريد)
SPEND = (*((m, "EXT-002", "إيجار المقر", 8000, None) for m in range(2, 13)), (4, "EXT-004", "نقل كواشف للمستشفى", 2400, "hospital"),
         (5, "EXT-004", "نقل لوحات للمصنع", 3600, "factory"), (7, "EXT-004", "نقل وتركيب الكاميرات", 9500, "school"),
         (10, "EXT-004", "سقالات وتركيب بالمدرسة", 12500, "school"), (11, "EXT-004", "نقل كابلات للمصنع", 4200, "factory"), (11, "EXT-004", "نقل وتركيب الكواشف", 3800, "hospital"),
         (11, "EXT-004", "إعادة تركيب الكاميرات", 9800, "school"), (12, "EXT-004", "نقل لوحات للمخازن", 2800, "stores"),
         (12, "EXT-004", "ونش وتركيب بالمدرسة", 7600, "school"))


def seed_year(db) -> None:
    """شغل من فبراير لديسمبر على 6 أوامر توريد و3 مهندسين: كل صنف بسعر تكلفة واحد، وأمر المدارس خسران من مصاريف التركيب."""
    from app.services.customer_service import CustomerService
    from app.services.expense_service import ExpenseService
    from app.services.item_service import ItemService
    from app.services.project_service import ProjectService
    from app.services.purchase_invoice_service import PurchaseInvoiceService
    from app.services.sales_engineer_service import SalesEngineerService
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.services.supplier_service import SupplierService
    from app.services.voucher_service import VoucherService

    def ids(table: str, column: str = "name_ar") -> dict:
        return {r[column]: r["id"] for r in db.fetch_all(f"SELECT id, {column} FROM {table}")}
    items, cs, ss, es, ps = ItemService(db), CustomerService(db), SupplierService(db), SalesEngineerService(db), ProjectService(db)
    category, unit = db.fetch_value("SELECT id FROM inv.item_categories WHERE seq = 5"), db.fetch_value("SELECT id FROM inv.units WHERE name_ar = 'عدد'")
    for name in (CAMERA, BREAKER):
        items.save_item(None, {**items.new_defaults(category), "name": name, "sale_price": PRICE[name], "is_service": False, "units": [],
                               "unit_id": unit, "brand_id": None})
    for name in (MARWA, HOSPITAL, SCHOOL):
        cs.save_customer(None, {**cs.new_defaults(), "name_ar": name})
    for name in (WIRES, ALARM):
        ss.save_supplier(None, {**ss.new_defaults(), "name_ar": name})
    engineers = {name: es.save_engineer(None, {**es.new_defaults(), "name_ar": name}) for name in (KARIM, SARA, AHMED)}
    customers, suppliers, stock = ids("party.customers"), ids("party.suppliers"), ids("inv.items", "name")
    center = db.fetch_value("SELECT id FROM acc.cost_centers WHERE code = '2202'")
    db.execute("UPDATE acc.projects SET engineer_id = %s WHERE name = %s", [engineers[KARIM], PROJECT])
    orders = {key: ps.save_project(None, {**ps.new_defaults(), "auto_code": True, "name": name, "customer_id": customers[party], "amount": amount,
                                          "engineer_id": engineers[engineer], "order_date": dt.date(2026, 1, 20),
                                          "start_date": dt.date(2026, 1, 20), "cost_center_id": center})
              for key, (name, party, engineer, amount) in ORDERS.items()}
    main, box = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default"), db.fetch_value("SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")
    vat, types = db.fetch_value("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'"), ids("exp.expense_types", "code")
    purchase, sale, spend = PurchaseInvoiceService(db), SalesInvoiceService(db), ExpenseService(db)
    pay = {kind: VoucherService(kind, db) for kind in ("payment", "receipt")}

    def money(kind: str, day: dt.date, party: int, amount: int, text: str, order: int | None = None) -> None:
        pay[kind].save_draft(None, {"voucher_date": day, "party_id": party, "source_kind": "treasury", "treasury_id": box, "bank_account_id": None,
                                    "amount": str(amount), "description": text, "currency_code": "EGP", "project_id": order, "allocations": []}, post=True)
    jobs = [(dt.date(2026, m, d), "buy", x, lines) for m, d, x, lines, _ in BUY] + [(dt.date(2026, m, d), "sell", x, lines) for m, d, x, lines, _ in SELL]
    jobs += [(dt.date(2026, m, d) + dt.timedelta(6), "payment", x, amount) for m, d, x, _, amount in BUY]
    jobs += [(dt.date(2026, m, d) + dt.timedelta(9), "receipt", x, amount) for m, d, x, _, amount in SELL]
    jobs += [(dt.date(2026, m, 5), "spend", (code, text, order), amount) for m, code, text, amount, order in SPEND]
    for day, kind, who, what in sorted(jobs, key=lambda j: (j[0], j[1])):
        if kind == "buy":
            purchase.save_draft(None, {
                "invoice_date": day, "supplier_id": suppliers[who], "warehouse_id": main, "currency_code": "EGP", "due_date": day + dt.timedelta(30),
                "lines": [{"item_id": stock[n], "qty": str(q), "unit_price": COST[n], "tax_code_id": vat} for n, q in what.items()]}, post=True)
        elif kind == "sell":
            sale.save_draft(None, {
                "invoice_date": day, "customer_id": customers[ORDERS[who][1]], "warehouse_id": main, "currency_code": "EGP", "project_id": orders[who],
                "due_date": day + dt.timedelta(30), "lines": [{"item_id": stock[n], "qty": str(q), "unit_price": PRICE[n], "tax_code_id": vat,
                                                               "layer_cost": COST[n]} for n, q in what.items()]}, post=True)
        elif kind == "payment":
            money(kind, day, suppliers[who], what, "دفعة من الحساب")
        elif kind == "receipt":
            money(kind, day, customers[ORDERS[who][1]], what, f"دفعة من {ORDERS[who][0]}", orders[who])
        else:
            code, text, order = who
            spend.save_draft(None, {
                "expense_date": day, "expense_type_id": types[code], "amount": str(what), "description": text, "source_kind": "treasury",
                "treasury_id": box, "bank_account_id": None, "alloc_mode": "single" if order else "none",
                **({"project_id": orders[order]} if order else {})}, post=True)


def seed(db) -> None:
    seed_until(db, seed_cash)
    seed_other(db, invoice=True)
    seed_year(db)


def counted(w, seconds: float = 30) -> None:
    """الأرقام بتيجي من خيط لوحده ← نستنى آخر كارت وآخر رسم."""
    feeds, stop = [f for f in (w.feed, getattr(w, "months", None)) if f], time.time() + seconds
    settle(.3)
    while (getattr(w, "timer", None) and w.timer.isActive()) or any(f.running for f in feeds):
        if time.time() > stop:
            raise RuntimeError("أرقام اللوحة ماكملتش")
        settle(.1)
    settle(.2)


def board(s: Stage, key: str, title: str):
    w = screen(s, key, title)
    counted(w)
    return w


# ---- مكان الجزء المهم من عنصر عريض (الريل بيقرّب على مقاس العنصر ← العنصر العريض كلامه بيبان صغير)
def words(label, width: int = 0):
    """الكلام نفسه في خانة بعرض الشاشة (من اليمين)."""
    r = label.rect()
    w = min(width or label.sizeHint().width(), r.width())
    return label, QRect(r.right() - w, r.y(), w, r.height())


def cells(table, rows, cols) -> list:
    return [(table, r, c) for r in rows for c in cols]


def months(panel, first: int, last: int):
    """أعمدة شهور من الرسم (0 = أول شهر)."""
    chart = panel.findChild(MonthColumns)
    return chart, chart.slot(first).united(chart.slot(last)).toRect().adjusted(0, 0, 0, 22)


def bottom(s: Stage, w, line: int, word: str, target, label: str = "", **k) -> None:
    """اللي تحت الكروت: الشاشة بتنزل قبل الكلمة بشوية."""
    s.finish()
    bar = w.scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    settle(.2)
    s.point(line, word, target() if callable(target) else target, label, **k)
    s.steps[-1]["early"] = .8


def hold(w, widget, do) -> None:
    """اختيار من تحت الكروت: الكروت بتطول أو تقصر بعده ← الشاشة بتتحرك نفس الفرق، عشان اللي اتضغط عليه يفضل تحت الماوس."""
    y = widget.mapTo(w, QPoint(0, 0)).y()
    do()
    counted(w)
    bar = w.scroll.verticalScrollBar()
    bar.setValue(bar.value() + widget.mapTo(w, QPoint(0, 0)).y() - y)
    settle(.1)


def column(table, col: int) -> list:
    """عنوان العمود وأول 3 سطور (أكتر من كده المؤشر بييجي فوق الأرقام)."""
    return [(table.horizontalHeader(), col), *cells(table, range(3), [col])]


def home(s: Stage, line: int, *steps) -> None:
    """الواجهة الرئيسية على قسم «لوحة المؤشرات» (من غير رقم التليفون): steps = (كلمة، ملصق، زيادة الوقت)."""
    w = s.open(main_window, "الواجهة الرئيسية")
    for label in w.findChildren(QLabel):
        if re.search(r"01\d{9}|\+?20\d{9,}", re.sub(r"[\s-]", "", label.text())):
            label.setText("")
    w.show_popup("dashboard")
    settle(.3)
    for word, text, shift in steps:
        s.point(line, word, [b for b in w._popup_buttons.values() if b.isVisible()], text, shift=shift)


def chd1(s: Stage, db) -> None:
    """الداشبورد فيه إيه: الشاشات الأربعة."""
    seed(db)
    home(s, 1, ("تجمع", "", 0), ("اربع", "4 شاشات", 0))
    w = screen(s, "daily_summary", "ملخص اليوم")
    settle(.5)
    s.point(2, "ملخص", list(w.cards.values()))
    s.point(2, "الخزاين", w.cards["treasury"])
    s.point(2, "والبنوك", w.cards["bank"])
    s.point(2, "والشيكات", cells(w.cheques.table, [0], range(1, w.cheques.table.columnCount())))
    w = board(s, "kpi_dashboard", "المؤشرات الإجمالية")
    s.point(3, "المؤشرات", list(w.cards.values()))
    for word, key in (("المبيعات", "sales"), ("والمشتريات", "purchases"), ("والارصده", "customers"), ("والارباح", "profits")):
        s.point(3, word, w.cards[key])
    bottom(s, w, 3, "الرسوم", lambda: months(w.panels["trade"], 6, 11), shift=-.2)
    w = board(s, "kpi_map", "خريطة البضاعة والنقدية")
    s.point(4, "خريطه", [*w.heads.values(), *w.cards.values()])
    s.point(4, "البضاعه", [w.marks["goods_in"], w.cards["stock"], w.marks["goods_out"]], nth=1)
    s.point(4, "والفلوس", [w.marks["cash_out"], w.cards["expenses"], w.marks["cash_in"]])
    w = board(s, "kpi_orders", "أوامر التوريد والمهندسون")
    table = w.panels["orders"].table.body
    s.point(5, "اوامر", w.panels["orders"])
    s.point(5, "كسب", cells(table, range(table.rowCount()), [5, 6]))
    s.point(5, "المهندس", w.panels["engineers"].bars)
    home(s, 6, ("تحت", "لوحة المؤشرات", 0))


def shut(w) -> None:
    w.dialog.close()
    settle(.2)


def chd2(s: Stage, db) -> None:
    """الكارت وتفاصيله: الكارت ← نافذة المستندات ← التقرير الكامل بنفس الفلاتر ← باقي الكروت."""
    from app.ui.common import kpi_report
    from app.ui.screen_registry import SCREEN_FACTORIES

    seed(db)
    w = board(s, "kpi_dashboard", "المؤشرات الإجمالية")
    sales = w.cards["sales"]
    s.point(1, "رقم", list(w.cards.values()))
    s.point(2, "رقم", sales)
    s.expecting = True                                       # نافذة التفاصيل بتفضل مفتوحة كام خطوة
    s.step(2, "الكارت", sales, lambda: (w.open_detail("sales"), counted(w.dialog)))
    d, table = w.dialog, w.dialog.table
    s.point(3, "تفتح", d, shift=-.1)
    s.point(3, "المصدر", words(d.source, 430), "المصدر والفترة")
    s.point(3, "ورسم", months(d.chart, 6, 11), "كل شهر")
    s.point(3, "فاتوره", cells(table.body, range(4), [0, 1]))
    s.point(3, "والمبلغ", (table.body, 0, len(table.columns) - 1))
    s.point(4, "والاجمالي", (table.foot, 0, len(table.columns) - 1), "الإجمالي")
    s.point(4, "نفس", words(d.number), "نفس رقم الكارت")
    s.step(5, "فتح", d.report_button, None)
    s.finish()
    filters = d.filters
    shut(w)
    s.expecting = False
    r = s.open(lambda: kpi_report.open_report("sales", filters, lambda key: SCREEN_FACTORIES[key]()), "تقرير المبيعات")
    settle(.5)
    s.point(5, "الفتره", [r.from_edit, r.to_edit], "نفس الفترة")
    s.point(5, "الفلاتر", r.kind_combo, "نفس الفلاتر")
    s.point(5, "تطبع", button(r, "طباعة"))
    s.point(5, "تصدر", button(r, "إكسل"), shift=.1)
    w = board(s, "kpi_dashboard", "المؤشرات الإجمالية")
    for word, key in (("العملا", "customers"), ("والموردين", "suppliers"), ("والمصروفات", "expenses"), ("والمخزون", "stock"), ("والارباح", "profits")):
        s.point(6, word, w.cards[key])


def chd3(s: Stage, db) -> None:
    """الفلاتر: الفترة ← العميل ← الكارت اللي ماينطبقش ← مسح الفلاتر."""
    seed(db)
    w = board(s, "kpi_dashboard", "المؤشرات الإجمالية")
    sales = w.cards["sales"]
    s.point(1, "فلتر", [w.from_edit, w.edits["project_id"]], shift=.2)
    s.point(1, "الارقام", list(w.cards.values()))
    bottom(s, w, 1, "والرسوم", lambda: months(w.panels["trade"], 6, 11), shift=-.2)
    s.finish()
    w.scroll.verticalScrollBar().setValue(0)
    settle(.2)
    s.point(2, "السنه", sales, "آخر شهرين")
    s.steps[-1]["early"] = .8
    chip = w.chips["السنة الحالية"]
    s.step(2, "السنه", chip, lambda: (chip.click(), counted(w)), nth=1)
    s.point(2, "الحاليه", sales, "السنة كلها", shift=.55)
    s.point(2, "حدد", [w.from_edit, w.to_edit], "من تاريخ … إلى تاريخ")
    s.step(3, "اكتب", w.edits["customer_id"], lambda: (pick(w.edits["customer_id"], "الواحة"), counted(w)), kind="type")
    for word, key in (("المبيعات", "sales"), ("والتحصيل", "receipts"), ("والرصيد", "customers")):
        s.point(3, word, w.cards[key])
    s.point(4, "المشتريات", w.cards["purchases"])
    s.point(4, "ينطبق", words(w.cards["purchases"].detail))
    s.point(5, "المورد", w.edits["supplier_id"])
    s.point(5, "ومهندس", w.edits["engineer"])
    s.point(5, "وامر", w.edits["project_id"])
    s.step(5, "ومسح", w.clear_button, lambda: (w.clear_button.click(), counted(w)))
    s.point(5, "كل", list(w.cards.values()), "رجعت زي الأول")


def chd4(s: Stage, db) -> None:
    """الخريطة: المورد ← عندنا ← العميل، والأسهم، ورسم النقدية."""
    seed(db)
    w = board(s, "kpi_map", "خريطة البضاعة والنقدية")
    c, m = w.cards, w.marks
    s.point(1, "تسير", [m["goods_in"], c["stock"], m["goods_out"]], "البضاعة ←")
    s.point(1, "وتعود", [m["cash_out"], c["expenses"], m["cash_in"]], "→ النقدية")
    for line, word, lane, keys in ((2, "اليمين", "supplier", (("اشترينا", "purchases"), ("ولسه", "suppliers"), ("ودفعنا", "payments"))),
                                   (3, "النص", "own", (("المخزون", "stock"), ("والارباح", "profits"), ("والمصروفات", "expenses"))),
                                   (4, "الشمال", "customer", (("بعنا", "sales"), ("ولسه", "customers"), ("وحصلنا", "receipts")))):
        s.point(line, word, w.heads[lane])
        for word, key in keys:
            s.point(line, word, c[key])
    s.point(5, "المتصل", m["goods_in"], "بضاعة")
    s.point(5, "المتقطع", m["cash_out"], "فلوس")
    bottom(s, w, 6, "رسم", lambda: months(w.panels["cash"], 5, 11), shift=-.2)
    s.point(6, "دفعنا", months(w.panels["cash"], 7, 7), "دفعنا أكتر", shift=.2)


def chd5(s: Stage, db) -> None:
    """الأوامر والمهندسين: الجدول ← مهندس ← أمر ← حلقة الإيراد."""
    seed(db)
    w = board(s, "kpi_orders", "أوامر التوريد والمهندسون")
    panel, engineers = w.panels["orders"], w.panels["engineers"]

    def row(r: int) -> list:
        return cells(panel.table.body, [r], [5, 6, 7])
    last = panel.table.body.rowCount() - 1
    s.point(1, "امر", cells(panel.table.body, range(last + 1), [0]))
    s.point(1, "ربح", row(0), "الأعلى ربحًا")
    s.point(1, "خسر", row(last), "خسران", shift=-.1)
    s.point(2, "الشاشه", panel)
    for word, col in (("الايراد", 3), ("والتكلفه", 4), ("والربح", 5), ("والهامش", 7)):
        s.point(2, word, column(panel.table.body, col))
    s.point(2, "والخساره", row(last))
    s.point(3, "مهندس", engineers.bars)
    s.step(3, "المهندس", engineers.bars.rows[1][0], lambda: hold(w, engineers.bars, lambda: w._pick_engineer(engineers.page_rows[1])), focus=engineers.bars)
    s.point(3, "الشاشه", w.cards["profits"], "شغله هو بس")
    s.point(3, "شغله", w.cards["sales"])
    s.step(4, "امر", (panel.table.body, 0, 0), lambda: hold(w, panel.table, lambda: w._pick_order(panel.page_rows[0])), focus=panel)
    for word, key in (("مبيعاته", "sales"), ("ومصروفاته", "expenses"), ("وتحصيله", "receipts")):
        s.point(4, word, w.cards[key])
    split = w.panels["profits"]
    bottom(s, w, 5, "والحلقه", lambda: [split.ring, words(split.amounts["goods"])], shift=-.1)
    for word, key in (("البضاعه", "goods"), ("المصروفات", "expenses"), ("ربح", "profit")):
        s.point(5, word, words(split.amounts[key]))
