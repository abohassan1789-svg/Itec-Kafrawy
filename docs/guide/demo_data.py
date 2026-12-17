"""بيانات وهمية لصور دليل الاستخدام: نفس طريقة الاختبارات (الخدمات نفسها والترحيل الحقيقي).

كل الأسماء والأرقام متألفة للتوضيح بس — شركة توريدات كهربائية ومقاولات صغيرة على سنة 2026
(النهارده في البرنامج 17/12/2026 ← مستندات كتير في ديسمبر عشان التقارير اللي بتفتح على الشهر الحالي).

الترتيب: البيانات الأساسية ← أرصدة أول المدة والمخزون ← المشتريات والمبيعات والمخزن (بالتاريخ) ← الخزينة والبنوك
← المصروفات والقيود ← العهد والشركاء ← الأصول والإهلاك وبيع أصل ← فروق العملة ← مستندات النهارده ← المستخدمين
والصلاحيات. كله مرحّل ومتوازن إلا المسودات المقصودة (فاتورة بيع وقيد يومية في 17/12).
المطابقة (حسابات الرقابة ↔ الدفاتر) وإقرار ضريبة ديسمبر طالعين من غير فروق — أسعار الشراء متظبطة لده.
"""
from __future__ import annotations

import datetime as dt

from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService

D = dt.date


def one(db, sql, *params):
    row = db.fetch_one(sql, list(params) or None)
    return next(iter(row.values())) if row else None


def seed(db):
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2025', '2025-01-01', '2025-12-31'), ('2026', '2026-01-01', '2026-12-31')")
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    ref = Ref(db)
    company(db)
    rates(db)
    masters(db, ref)
    opening(db, ref)
    trade(db, ref)
    cash(db, ref)
    expenses(db, ref)
    journals(db, ref)
    custody_and_partners(db, ref)
    assets(db, ref)
    fx(db, ref)
    today(db, ref)
    security(db, ref)


class Ref:
    """الأرقام (ids) اللي المستندات بتحتاجها — بالاسم المختصر."""

    def __init__(self, db):
        self.db = db
        self.main = one(db, "SELECT id FROM inv.warehouses WHERE is_default")
        self.virtual = one(db, "SELECT id FROM inv.warehouses WHERE is_virtual ORDER BY seq LIMIT 1")
        self.box = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")
        self.petty = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-002'")
        self.ahly = one(db, "SELECT id FROM cash.bank_accounts WHERE code = 'BNK-001-01'")
        self.misr = one(db, "SELECT id FROM cash.bank_accounts WHERE code = 'BNK-002-01'")
        self.ahly_bank = one(db, "SELECT id FROM cash.banks WHERE code = 'BNK-001'")
        self.misr_bank = one(db, "SELECT id FROM cash.banks WHERE code = 'BNK-002'")
        self.vat14 = one(db, "SELECT id FROM acc.tax_codes WHERE code = 'VAT14'")
        self.cust: dict[str, int] = {}
        self.sup: dict[str, int] = {}
        self.emp: dict[str, int] = {}
        self.prt: dict[str, int] = {}
        self.item: dict[str, int] = {}
        self.prj: dict[str, int] = {}
        self.si: dict[str, int] = {}
        self.pi: dict[str, int] = {}

    def acc(self, code):
        return one(self.db, "SELECT id FROM acc.accounts WHERE code = %s", code)

    def cc(self, code):
        return one(self.db, "SELECT id FROM acc.cost_centers WHERE code = %s", code)

    def unit(self, name):
        return one(self.db, "SELECT id FROM inv.units WHERE name_ar = %s", name)

    def etype(self, code):
        return one(self.db, "SELECT id FROM exp.expense_types WHERE code = %s", code)


# ---- الشركة والعملات ----------------------------------------------------------
def company(db):
    from app.services.company_service import CompanyService

    service = CompanyService(db)
    service.seed_logo()
    data = {**service.get_company_or_default(),
            "name_ar": "آي تيك للأنظمة الكهربائية (نسخة تجريبية)", "name_en": "ITEC Demo Company",
            "activity": "توريد وتركيب لوحات كهربائية وأنظمة BMS وإنذار حريق",
            "address": "شارع التسعين الجنوبي — التجمع الخامس", "city": "القاهرة الجديدة",
            "phone": "0220000000", "mobile": "01000000000", "email": "info@example.com",
            "website": "www.example.com", "commercial_register": "000000",
            "tax_registration_no": "000-000-000", "tax_office": "مأمورية ضرايب الشركات المساهمة",
            "invoice_footer": "بيانات تجريبية لدليل الاستخدام — مش بيانات حقيقية"}
    service.save_company(data)


def rates(db):
    """سعر الدولار واليورو أول كل شهر (وآخر 2025)."""
    from app.services.currency_service import CurrencyService

    service = CurrencyService(db)
    usd = one(db, "SELECT id FROM core.currencies WHERE code = 'USD'")
    eur = one(db, "SELECT id FROM core.currencies WHERE code = 'EUR'")
    usd_rates = ["48.20", "48.35", "48.60", "48.75", "48.90", "49.05", "49.10", "48.95", "49.20", "49.35",
                 "49.50", "49.80"]
    eur_rates = ["52.10", "52.40", "52.80", "53.00", "53.30", "53.60", "53.75", "53.50", "53.90", "54.10",
                 "54.30", "54.70"]
    service.save_rate(usd, D(2025, 12, 31), "48.10")
    service.save_rate(eur, D(2025, 12, 31), "52.00")
    for month, (u, e) in enumerate(zip(usd_rates, eur_rates), start=1):
        service.save_rate(usd, D(2026, month, 1), u)
        service.save_rate(eur, D(2026, month, 1), e)
    service.save_rate(usd, D(2026, 10, 31), "49.45")             # آخر الشهر لإعادة تقييم أكتوبر
    service.save_rate(usd, D(2026, 11, 30), "49.65")
    service.save_rate(eur, D(2026, 11, 30), "54.55")
    service.save_rate(usd, D(2026, 12, 15), "49.90")


# ---- البيانات الأساسية --------------------------------------------------------
CUSTOMERS = [
    # (المفتاح، الاسم، العملة، المجموعة، الموبايل، الحد الائتماني)
    ("amal", "شركة الأمل للمقاولات", "EGP", "contract", "01001110001", "500000"),
    ("fagr", "مؤسسة الفجر التجارية", "EGP", None, "01001110002", "0"),
    ("nile", "شركة النيل للإنشاءات", "EGP", "contract", "01001110003", "400000"),
    ("delta", "مجموعة الدلتا الهندسية", "EGP", "contract", "01001110004", "300000"),
    ("safwa", "شركة الصفوة للتطوير العقاري", "EGP", None, "01001110005", "250000"),
    ("sameh", "مكتب م/ سامح رشدي للاستشارات", "EGP", None, "01001110006", "50000"),
    ("riyada", "شركة الريادة للمباني الذكية", "EGP", "contract", "01001110007", "350000"),
    ("gulf", "شركة النجم الخليجي للتجارة", "USD", None, "01001110008", "0"),
]
SUPPLIERS = [
    ("nour", "شركة النور للتوريدات الكهربائية", "EGP", None, "01221110001"),
    ("cables", "المصرية لتجارة الكابلات", "EGP", None, "01221110002"),
    ("sharq", "الشرق لأجهزة التحكم", "EGP", None, "01221110003"),
    ("huda", "مصنع الهدى للوحات", "EGP", None, "01221110004"),
    ("team", "فريق الصفوة للتركيبات", "EGP", "sub", "01221110005"),
    ("euro", "شركة أوروتك للتجارة", "EUR", None, "01221110006"),
]
# (المفتاح، الاسم، النوع، الوحدة، سعر البيع، تكلفة الافتتاح، كمية الرئيسي، خدمي؟)
ITEMS = [
    ("sensor", "حساس حرارة ورطوبة للغرف", "bms", "عدد", 1450, 950, 40),
    ("ddc", "وحدة تحكم DDC ـ 16 نقطة", "bms", "عدد", 18500, 12800, 8),
    ("touch", "شاشة تحكم لمس 7 بوصة", "bms", "عدد", 6200, 4100, 12),
    ("contactor", "كونتاكتور 32 أمبير", "mcc", "عدد", 1250, 820, 120),
    ("breaker", "قاطع آلي 3 فاز 63 أمبير", "mcc", "عدد", 2350, 1600, 60),
    ("overload", "أوفرلود حراري 10–16 أمبير", "mcc", "عدد", 780, 510, 80),
    ("inverter", "إنفرتر سرعات 7.5 ك.وات", "mcc", "عدد", 21000, 15500, 6),
    ("panel", "لوحة توزيع 24 خط معدن", "panel", "عدد", 9800, 6900, 10),
    ("box", "صندوق لوحة 60×80 سم", "panel", "عدد", 3400, 2300, 20),
    ("cable16", "كابل نحاس 4×16 مم", "cable", "متر", 410, 300, 1500),
    ("cable25", "كابل نحاس 3×2.5 مم (لفة 100 م)", "cable", "لفة", 2900, 2150, 40),
    ("wire", "سلك تحكم 1.5 مم (لفة)", "cable", "لفة", 1150, 800, 50),
    ("smoke", "كاشف دخان عنواني", "fire", "عدد", 1350, 900, 150),
    ("fire_panel", "لوحة إنذار حريق 4 زون", "fire", "عدد", 11500, 8200, 5),
    ("bell", "جرس إنذار 24 فولت", "fire", "عدد", 620, 380, 60),
    ("led", "لمبة LED بانل 60×60", "light", "عدد", 520, 330, 200),
    ("ats", "مفتاح تحويل يدوي 100 أمبير", "mcc", "عدد", 5200, 3600, 6),         # راكد (مااتباعش السنة دي)
    ("emergency", "كشاف طوارئ LED", "light", "عدد", 450, 290, 25),              # راكد
    ("install", "خدمة تركيب وتشغيل لوحة", "service", "عدد", 4500, None, None),
    ("visit", "زيارة صيانة دورية BMS", "service", "عدد", 3000, None, None),
]


def masters(db, ref):
    groups(db, ref)
    parties(db, ref)
    people(db, ref)
    stores(db, ref)
    items(db, ref)
    projects(db, ref)


def groups(db, ref):
    from app.services.customer_group_service import CustomerGroupService
    from app.services.supplier_group_service import SupplierGroupService

    cg = CustomerGroupService(db)
    ref.cgroup = {"contract": cg.save_group(None, {**cg.new_defaults(), "name_ar": "شركات مقاولات"})}
    sg = SupplierGroupService(db)
    ref.sgroup = {"sub": sg.save_group(None, {**sg.new_defaults(), "name_ar": "مقاولين باطن وتركيبات"})}


def parties(db, ref):
    from app.services.customer_service import CustomerService
    from app.services.supplier_service import SupplierService

    cs = CustomerService(db)
    for n, (key, name, currency, group, mobile, limit) in enumerate(CUSTOMERS, start=1):
        data = {**cs.new_defaults(), "name_ar": name, "currency_code": currency, "mobile": mobile,
                "credit_limit": limit, "contact_person": "م/ مسؤول المشتريات",
                "address": "القاهرة", "tax_reg_no": f"500-{n:03d}-{n * 7:03d}"}
        if group:
            data.update(cs.group_defaults(next(g for g in cs.group_choices() if g["id"] == ref.cgroup[group])))
            data["currency_code"] = currency
        ref.cust[key] = cs.save_customer(None, data)
    ss = SupplierService(db)
    for n, (key, name, currency, group, mobile) in enumerate(SUPPLIERS, start=1):
        data = {**ss.new_defaults(), "name_ar": name, "currency_code": currency, "mobile": mobile,
                "address": "القاهرة", "tax_reg_no": f"600-{n:03d}-{n * 9:03d}"}
        if group:
            data.update(ss.group_defaults(next(g for g in ss.group_choices() if g["id"] == ref.sgroup[group])))
            data["currency_code"] = currency
        ref.sup[key] = ss.save_supplier(None, data)


def people(db, ref):
    from app.services.employee_service import EmployeeService
    from app.services.partner_service import PartnerService

    es = EmployeeService(db)
    blank = {"name_en": None, "job_title": None, "department": None, "mobile": None, "phone": None, "email": None,
             "address": None, "national_id": None, "hire_date": None, "is_sales_rep": False, "is_treasurer": False,
             "is_storekeeper": False, "takes_custody": False, "notes": None, "is_active": True}
    for key, name, job, dept, roles, hired in (
            ("karim", "م/ كريم عادل", "مهندس مبيعات", "المبيعات", ("is_sales_rep",), D(2019, 3, 1)),
            ("ahmed", "أحمد سامي", "أمين مخزن", "المخازن", ("is_storekeeper", "takes_custody"), D(2020, 6, 15)),
            ("mahmoud", "محمود عادل", "أمين خزينة", "الحسابات", ("is_treasurer", "takes_custody"), D(2018, 1, 10)),
            ("heba", "هبة فؤاد", "محاسبة", "الحسابات", (), D(2021, 9, 1))):
        ref.emp[key] = es.save_employee(None, {**blank, **es.new_defaults(), "name_ar": name, "job_title": job,
                                               "department": dept, "hire_date": hired,
                                               "mobile": "0100000" + str(len(ref.emp) + 1).zfill(4),
                                               **{r: True for r in roles}})
    ps = PartnerService(db)
    pblank = {"name_en": None, "partner_type": "general", "mobile": None, "phone": None, "email": None,
              "address": None, "national_id": None, "join_date": None, "notes": None, "is_active": True}
    for key, name, pct, capital in (("mostafa", "مصطفى إبراهيم", 60, 600000), ("tarek", "طارق سليمان", 40, 400000)):
        ref.prt[key] = ps.save_partner(None, {**pblank, **ps.new_defaults(), "name_ar": name, "profit_percent": pct,
                                              "loss_percent": pct, "subscribed_capital": capital,
                                              "join_date": D(2015, 1, 1)})


def stores(db, ref):
    from app.services.brand_service import BrandService
    from app.services.item_category_service import ItemCategoryService
    from app.services.warehouse_service import WarehouseService

    ws = WarehouseService(db)
    ref.site = ws.save_warehouse(None, {**ws.new_defaults(), "name_ar": "مخزن موقع التجمع",
                                        "keeper_id": ref.emp["ahmed"], "location": "موقع مشروع التجمع الخامس"})
    cat = ItemCategoryService(db)
    ref.cat = {"bms": one(db, "SELECT id FROM inv.item_categories WHERE seq = 1"),
               "service": one(db, "SELECT id FROM inv.item_categories WHERE seq = 2"),
               "mcc": one(db, "SELECT id FROM inv.item_categories WHERE seq = 3"),
               "panel": one(db, "SELECT id FROM inv.item_categories WHERE seq = 5"),
               "fire": one(db, "SELECT id FROM inv.item_categories WHERE seq = 13")}
    ref.cat["cable"] = cat.save_category(None, {**cat.new_defaults(), "name": "Cables", "name_ar": "كابلات وأسلاك"})
    ref.cat["light"] = cat.save_category(None, {**cat.new_defaults(), "name": "Lighting", "name_ar": "إنارة"})
    bs = BrandService(db)
    ref.brand = {key: bs.save_brand(None, {**bs.new_defaults(), "name": name})
                 for key, name in (("volta", "فولتا"), ("star", "إلكتروستار"), ("power", "باور لاين"))}


def items(db, ref):
    from app.services.item_service import ItemService

    service = ItemService(db)
    brands = {"bms": "star", "mcc": "volta", "panel": "power", "cable": "power", "fire": "star", "light": "volta"}
    for key, name, cat, unit, price, _cost, _qty in ITEMS:
        service_item = cat == "service"
        data = {**service.new_defaults(ref.cat[cat]), "name": name, "unit_id": ref.unit(unit),
                "brand_id": None if service_item else ref.brand[brands[cat]], "is_service": service_item,
                "sale_price": str(price), "reorder_level": None if service_item else "5", "units": []}
        if key == "smoke":
            data["units"] = [{"unit_id": ref.unit("كرتونة"), "factor": "10"}]
        ref.item[key] = service.save_item(None, data)


def projects(db, ref):
    from app.services.project_service import ProjectService

    service = ProjectService(db)
    for key, name, center, customer, amount, start in (
            ("tower", "توريدات برج الأمل الإداري", "2202", "amal", "1250000", D(2026, 1, 10)),
            ("factory", "لوحات مصنع النيل للأغذية", "2201", "nile", "850000", D(2026, 2, 1)),
            ("mall", "صيانة BMS مول الصفوة", "2102", "safwa", "180000", D(2026, 5, 1))):
        ref.prj[key] = service.save_project(None, {
            **service.new_defaults(), "auto_code": True, "name": name, "cost_center_id": ref.cc(center),
            "customer_id": ref.cust[customer], "amount": amount, "order_date": start, "start_date": start})


# ---- أرصدة أول المدة والمخزون الافتتاحي ------------------------------------------
def opening(db, ref):
    from app.services.opening_balance_service import OpeningBalanceService
    from app.services.opening_stock_service import OpeningStockService

    ob = OpeningBalanceService(db)
    ob.save({"balance_date": D(2026, 1, 1), "notes": "أرصدة أول 2026 (بيانات تجريبية)"}, [])
    stock = OpeningStockService(db)

    def put(wh, key, qty, cost):
        row = next(r for r in stock.grid(wh, "invoice") if r["item_id"] == ref.item[key])
        stock.save([{"item_id": row["item_id"], "warehouse_id": row["warehouse_id"], "stock_kind": row["stock_kind"],
                     "line_id": row["line_id"], "row_version": row["row_version"] or 0, "qty": str(qty),
                     "unit_cost": str(cost), "label": row["name"]}])

    for key, _name, _cat, _unit, _price, cost, qty in ITEMS:
        if qty:
            put(ref.main, key, qty, cost)
    put(ref.site, "cable16", 300, 300)
    put(ref.site, "smoke", 30, 900)

    def change(row, debit="", credit=""):
        return {"line_id": row.get("line_id"), "account_id": row["account_id"], "party_kind": row.get("party_kind"),
                "party_id": row.get("party_id"), "debit": debit, "credit": credit, "old_debit": row["debit"],
                "old_credit": row["credit"], "label": row.get("name")}

    def by_party(section, party_id):
        return next(r for r in ob.section_rows(section) if r.get("party_id") == party_id)

    def by_account(section, account_id):
        return next(r for r in ob.section_rows(section) if r["account_id"] == account_id)

    box_acc = one(db, "SELECT account_id FROM cash.treasuries WHERE id = %s", ref.box)
    petty_acc = one(db, "SELECT account_id FROM cash.treasuries WHERE id = %s", ref.petty)
    ahly_acc = one(db, "SELECT account_id FROM cash.bank_accounts WHERE id = %s", ref.ahly)
    misr_acc = one(db, "SELECT account_id FROM cash.bank_accounts WHERE id = %s", ref.misr)
    changes = [change(by_account("trs", box_acc), "250000"), change(by_account("trs", petty_acc), "20000"),
               change(by_account("bnk", ahly_acc), "600000"), change(by_account("bnk", misr_acc), "300000"),
               change(by_party("cus", ref.cust["amal"]), "85000"), change(by_party("cus", ref.cust["nile"]), "40000"),
               change(by_party("cus", ref.cust["delta"]), "18500"),
               change(by_party("sup", ref.sup["nour"]), credit="60000"),
               change(by_party("sup", ref.sup["cables"]), credit="35000")]
    version = one(db, "SELECT row_version FROM acc.opening_balances WHERE id = 1")
    ob.save(None, changes, version, post=True)


# ---- المشتريات والمبيعات والمخزن (بالتاريخ) -----------------------------------------
def trade(db, ref):
    from app.services.fake_dispatch_service import FakeDispatchService
    from app.services.purchase_invoice_service import PurchaseInvoiceService
    from app.services.purchase_return_service import PurchaseReturnService
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.services.sales_return_service import SalesReturnService
    from app.services.stock_count_service import StockCountService
    from app.services.stock_transfer_service import StockTransferService

    purch, sales = PurchaseInvoiceService(db), SalesInvoiceService(db)
    it = ref.item

    def lines(rows, **extra):
        return [{"item_id": it[k], "qty": str(q), "unit_price": str(p), "tax_code_id": ref.vat14, **extra}
                for k, q, p in rows]

    def buy(key, day, supplier, rows, post=True, **kw):
        data = {"invoice_date": day, "supplier_id": ref.sup[supplier], "warehouse_id": ref.main,
                "currency_code": "EGP", "due_date": day + dt.timedelta(days=45), "lines": lines(rows),
                "supplier_invoice_no": f"INV-{day:%m%d}-{len(ref.pi) + 101}"}
        data.update(kw)
        ref.pi[key] = purch.save_draft(None, data, post=post)

    def sell(key, day, customer, rows, post=True, **kw):
        data = {"invoice_date": day, "customer_id": ref.cust[customer], "warehouse_id": ref.main,
                "currency_code": "EGP", "due_date": day + dt.timedelta(days=30), "lines": lines(rows)}
        data.update(kw)
        ref.si[key] = sales.save_draft(None, data, post=post)

    cash_box = {"pay_kind": "cash", "source_kind": "treasury", "treasury_id": ref.box, "due_date": None}
    transfer = StockTransferService(db)

    def move(day, frm, to, rows, note):
        tid = transfer.save_draft(None, {"transfer_date": day, "from_warehouse_id": frm, "to_warehouse_id": to,
                                         "from_kind": "invoice", "to_kind": "invoice", "description": note,
                                         "lines": [{"item_id": it[k], "qty": str(q)} for k, q in rows]})
        transfer.post(tid)

    sell("S1", D(2026, 1, 20), "amal", [("cable16", 300, 410), ("breaker", 10, 2350)], project_id=ref.prj["tower"],
         customer_ref="PO-AM-101")
    # أسعار الشراء متظبطة عشان متوسط الصنف اللي في أكتر من مخزن يطلع رقم صحيح (من غير فروق تقريب في المطابقة)
    buy("P1", D(2026, 2, 8), "nour", [("contactor", 100, 820), ("breaker", 40, 1600)])
    sell("S2", D(2026, 2, 25), "nile", [("panel", 3, 9800), ("contactor", 30, 1250)], project_id=ref.prj["factory"])
    buy("P2", D(2026, 3, 15), "cables", [("cable16", 1000, 300), ("cable25", 30, 2100)])
    sell("S3", D(2026, 3, 28), "fagr", [("led", 40, 520), ("bell", 10, 620)], **cash_box)
    sell("S4", D(2026, 4, 22), "delta", [("ddc", 2, 18500), ("touch", 2, 6200), ("sensor", 10, 1450)])
    sell("S4b", D(2026, 5, 14), "amal", [("install", 6, 4500), ("panel", 4, 9800)], project_id=ref.prj["tower"])
    buy("P3", D(2026, 5, 20), "huda", [("panel", 6, 6800), ("box", 10, 2250)])
    move(D(2026, 6, 1), ref.main, ref.virtual, [("contactor", 10), ("bell", 10)], "تحويل للمخزن الوهمي")
    sell("S5", D(2026, 6, 10), "safwa", [("visit", 4, 3000), ("smoke", 40, 1350)], project_id=ref.prj["mall"])
    buy("P4", D(2026, 7, 12), "sharq", [("ddc", 5, 12600), ("touch", 8, 4000)])
    sell("S5b", D(2026, 7, 25), "nile", [("install", 5, 4500), ("breaker", 20, 2350)],
         project_id=ref.prj["factory"])
    sell("S6", D(2026, 8, 5), "gulf", [("inverter", 1, 450), ("fire_panel", 1, 240)], currency_code="USD",
         fx_rate="48.95")
    buy("P5", D(2026, 9, 3), "nour", [("smoke", 80, 900), ("bell", 40, 380)], **cash_box)
    sell("S7", D(2026, 9, 21), "riyada", [("fire_panel", 2, 11500), ("smoke", 30, 1350), ("bell", 20, 620)])
    sell("S8", D(2026, 10, 15), "amal", [("cable16", 900, 415), ("cable25", 10, 2900), ("wire", 15, 1150)],
         project_id=ref.prj["tower"], customer_ref="PO-AM-145")
    sell("S9", D(2026, 11, 9), "nile", [("inverter", 2, 21000), ("overload", 40, 780), ("contactor", 40, 1250)],
         project_id=ref.prj["factory"])
    buy("P6", D(2026, 11, 18), "euro", [("inverter", 4, 287)], currency_code="EUR", fx_rate="54.30")
    sell("S10", D(2026, 11, 25), "safwa", [("cable16", 200, 410), ("smoke", 20, 1350)], warehouse_id=ref.site,
         project_id=ref.prj["mall"])
    sell("S11", D(2026, 12, 2), "amal", [("panel", 2, 9800), ("box", 5, 3400), ("breaker", 12, 2350)],
         project_id=ref.prj["tower"], customer_ref="PO-AM-160", e_invoice_no="EG-26120201")
    fake = FakeDispatchService(db)
    fid = fake.save_draft(None, {"invoice_date": D(2026, 12, 3), "customer_id": ref.cust["riyada"],
                                 "warehouse_id": ref.virtual, "currency_code": "EGP", "affects_accounts": True,
                                 "lines": lines([("contactor", 5, 1250), ("bell", 4, 620)])})
    fake.post(fid)
    move(D(2026, 12, 4), ref.main, ref.site, [("smoke", 20), ("cable16", 100)], "تجهيز موقع التجمع")
    buy("P7", D(2026, 12, 6), "cables", [("wire", 40, 790), ("led", 150, 320)], pay_kind="cash",
        source_kind="bank", bank_account_id=ref.misr, due_date=None)
    sell("S12", D(2026, 12, 8), "fagr", [("led", 60, 520), ("wire", 10, 1150)], **cash_box)
    # مرتجع شراء من فاتورة الهدى ومرتجع بيع من فاتورة الأمل
    p3 = purch.get_invoice(ref.pi["P3"])["lines"]
    box_line = next(ln for ln in p3 if ln["item_id"] == it["box"])
    PurchaseReturnService(db).save_draft(None, {
        "return_date": D(2026, 12, 10), "supplier_id": ref.sup["huda"], "warehouse_id": ref.main,
        "currency_code": "EGP", "supplier_note_no": "CN-0045",
        "reason_id": one(db, "SELECT id FROM purch.return_reasons WHERE name_ar = 'تالف / مكسور'"),
        "description": "صندوقين وصلوا مخبوطين", "lines": [{"source_line_id": box_line["id"], "qty": "2"}]}, post=True)
    s11 = sales.get_invoice(ref.si["S11"])["lines"]
    SalesReturnService(db).save_draft(None, {
        "return_date": D(2026, 12, 11), "customer_id": ref.cust["amal"], "warehouse_id": ref.main,
        "currency_code": "EGP", "project_id": ref.prj["tower"],
        "reason_id": one(db, "SELECT id FROM sales.return_reasons WHERE name_ar = 'مش مطابق للمواصفات'"),
        "description": "صندوق مقاس مختلف",
        "lines": [{"source_line_id": next(ln for ln in s11 if ln["item_id"] == it["box"])["id"], "qty": "1"}]},
        post=True)
    sell("S13", D(2026, 12, 13), "sameh", [("install", 2, 4500), ("touch", 1, 6200)])
    buy("P8", D(2026, 12, 14), "sharq", [("sensor", 30, 940), ("overload", 50, 500)])
    # جرد دوري للمخزن الرئيسي: عجز جرس وزيادة لمبة
    counts = StockCountService(db)

    def system_qty(key):
        return one(db, "SELECT coalesce(sum(qty), 0) FROM inv.stock_balances WHERE item_id = %s "
                       "AND warehouse_id = %s AND stock_kind = 'invoice'", it[key], ref.main)

    counts.save_draft(None, {"count_date": D(2026, 12, 15), "warehouse_id": ref.main, "count_type": "periodic",
                             "zero_uncounted": False, "description": "جرد آخر السنة — رف الإنذار والإنارة",
                             "lines": [{"item_id": it["bell"], "stock_kind": "invoice",
                                        "counted_qty": str(system_qty("bell") - 2)},
                                       {"item_id": it["led"], "stock_kind": "invoice",
                                        "counted_qty": str(system_qty("led") + 1)},
                                       {"item_id": it["overload"], "stock_kind": "invoice",
                                        "counted_qty": str(system_qty("overload"))}]}, post=True)
    sell("S14", D(2026, 12, 16), "delta", [("sensor", 8, 1450), ("ddc", 1, 18500)], customer_ref="DL-77")
    sell("S15", D(2026, 12, 17), "riyada", [("smoke", 10, 1350)], post=False)          # مسودة مقصودة


# ---- الخزينة والبنوك: سندات · شيكات · تحويلات ----------------------------------------
def cash(db, ref):
    from app.services.cash_transfer_service import CashTransferService
    from app.services.cheque_service import ChequeService
    from app.services.voucher_service import VoucherService

    rv, pv = VoucherService("receipt", db), VoucherService("payment", db)

    def src(kind):
        return {"source_kind": "bank" if kind in ("ahly", "misr") else "treasury",
                "treasury_id": {"box": ref.box, "petty": ref.petty}.get(kind),
                "bank_account_id": {"ahly": ref.ahly, "misr": ref.misr}.get(kind)}

    def receipt(day, customer, amount, where, allocs=(), note="تحصيل من الحساب"):
        rv.save_draft(None, {"voucher_date": day, "party_id": ref.cust[customer], **src(where), "amount": amount,
                             "description": note, "currency_code": "EGP",
                             "allocations": [{"sales_invoice_id": ref.si[k], "amount": a} for k, a in allocs]},
                      post=True)

    def payment(day, supplier, amount, where, allocs=(), note="سداد من الحساب"):
        pv.save_draft(None, {"voucher_date": day, "party_id": ref.sup[supplier], **src(where), "amount": amount,
                             "description": note, "currency_code": "EGP",
                             "allocations": [{"purchase_invoice_id": ref.pi[k], "amount": a} for k, a in allocs]},
                      post=True)

    ct = CashTransferService(db)

    def transfer(day, frm, to, amount, note):
        data = {"transfer_date": day, "amount": amount, "description": note}
        for side, kind in (("from", frm), ("to", to)):
            s = src(kind)
            data.update({f"{side}_kind": s["source_kind"], f"{side}_treasury_id": s["treasury_id"],
                         f"{side}_bank_account_id": s["bank_account_id"]})
        ct.save_draft(None, data, post=True)

    receipt(D(2026, 2, 15), "amal", "50000", "box", note="دفعة من الرصيد القديم")
    payment(D(2026, 3, 1), "nour", "60000", "ahly", note="سداد الرصيد القديم")
    transfer(D(2026, 3, 5), "box", "ahly", "100000", "إيداع نقدية الخزينة")
    receipt(D(2026, 3, 20), "nile", "40000", "misr", [("S2", "35000")], "تحصيل جزء من فاتورة اللوحات")
    payment(D(2026, 4, 10), "cables", "250000", "ahly", [("P2", "250000")], "دفعة من فاتورة الكابلات")
    receipt(D(2026, 5, 10), "delta", "65000", "ahly", [("S4", "65000")], "تحصيل فاتورة أبريل")
    payment(D(2026, 8, 15), "huda", "60000", "misr", [("P3", "60000")], "سداد فاتورة اللوحات")
    receipt(D(2026, 11, 20), "amal", "150000", "ahly", [("S8", "150000")], "تحصيل فاتورة الكابلات")
    receipt(D(2026, 12, 9), "nile", "60000", "box", [("S9", "60000")], "دفعة تحت الحساب")
    payment(D(2026, 12, 7), "nour", "50000", "box", [("P1", "50000")], "سداد جزء من فاتورة فبراير")
    payment(D(2026, 12, 12), "sharq", "30000", "box", [("P4", "30000")], "دفعة من فاتورة يوليو")
    receipt(D(2026, 12, 15), "riyada", "40000", "ahly", [("S7", "40000")], "تحصيل فاتورة الإنذار")
    receipt(D(2026, 12, 16), "sameh", "5000", "box", note="عربون أعمال التركيب")
    transfer(D(2026, 12, 3), "ahly", "petty", "15000", "تغذية خزينة النثريات")
    transfer(D(2026, 12, 14), "box", "misr", "60000", "إيداع في بنك مصر")
    # الشيكات: شيك عميل اتحصّل · شيك تحت التحصيل · شيك في الحافظة · شيك لمورد لسه ماستحقش
    cin, cout = ChequeService("in", db), ChequeService("out", db)

    def cheque_in(no, day, due, customer, amount, bank, note):
        return cin.save_draft(None, {"cheque_date": day, "due_date": due, "party_id": ref.cust[customer],
                                     "cheque_no": no, "drawer_bank_id": bank, "amount": amount,
                                     "description": note}, post=True)

    a = cheque_in("556301", D(2026, 10, 1), D(2026, 11, 1), "amal", "100000", ref.misr_bank, "شيك دفعة برج الأمل")
    cin.do_step(a, "deposit", D(2026, 11, 1), bank_account_id=ref.ahly)
    cin.do_step(a, "collect", D(2026, 11, 3), fees="25")
    b = cheque_in("774120", D(2026, 12, 1), D(2026, 12, 14), "nile", "30000", ref.ahly_bank, "شيك فاتورة نوفمبر")
    cin.do_step(b, "deposit", D(2026, 12, 14), bank_account_id=ref.misr)
    cheque_in("901455", D(2026, 12, 10), D(2027, 1, 15), "safwa", "45000", ref.ahly_bank, "شيك مؤجل — صيانة المول")
    cout.save_draft(None, {"cheque_date": D(2026, 11, 25), "due_date": D(2026, 12, 25),
                           "party_id": ref.sup["cables"], "cheque_no": "0012001", "bank_account_id": ref.misr,
                           "amount": "80000", "description": "باقي فاتورة الكابلات"}, post=True)


# ---- المصروفات ----------------------------------------------------------------
def expenses(db, ref):
    from app.services.expense_service import ExpenseService

    service = ExpenseService(db)

    def spend(day, code, amount, where, note, project=None):
        data = {"expense_date": day, "expense_type_id": ref.etype(code), "amount": amount, "description": note,
                "source_kind": "bank" if where == "ahly" else "treasury",
                "treasury_id": {"box": ref.box, "petty": ref.petty}.get(where),
                "bank_account_id": ref.ahly if where == "ahly" else None,
                "alloc_mode": "single" if project else "none"}
        if project:
            data["project_id"] = ref.prj[project]
        service.save_draft(None, data, post=True)

    months = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر",
              "نوفمبر", "ديسمبر")
    for m, name in enumerate(months, start=1):
        spend(D(2026, m, 5), "EXT-002", "8000", "ahly", f"إيجار المقر — {name}")
        if m % 2 == 0:
            spend(D(2026, m, 10), "EXT-001", str(2400 + m * 40), "box", f"كهرباء المقر — {name}")
    spend(D(2026, 6, 12), "EXT-004", "1800", "box", "نقل لوحات للموقع", "factory")
    spend(D(2026, 12, 11), "EXT-004", "1200", "petty", "نقل كابلات لبرج الأمل", "tower")
    spend(D(2026, 12, 13), "EXT-005", "950", "petty", "فاتورة تليفونات وإنترنت نوفمبر")
    spend(D(2026, 12, 15), "EXT-007", "380", "petty", "مياه المقر")
    spend(D(2026, 12, 16), "EXT-008", "1500", "petty", "سولار عربية النقل")


# ---- القيود اليدوية -------------------------------------------------------------
def journals(db, ref):
    from app.services.journal_service import JournalService

    service = JournalService(db)
    admin_cc = ref.cc("11")
    for m in range(1, 12):
        day = D(2026, m, 28)
        service.save_draft(None, {
            "entry_date": day, "description": f"صرف مرتبات شهر {m}/2026", "reference": f"كشف مرتبات {m}",
            "lines": [{"account_id": ref.acc("5201"), "description": "مرتبات الإدارة", "debit": "9000",
                       "credit": "", "cost_center_id": admin_cc},
                      {"account_id": ref.acc("5201"), "description": "مرتبات الفنيين", "debit": "8000",
                       "credit": "", "cost_center_id": ref.cc("23")},
                      {"account_id": ref.acc("110201"), "description": "تحويل بنكي", "debit": "",
                       "credit": "17000"}]}, post=True)
    service.save_draft(None, {
        "entry_date": D(2026, 12, 15), "description": "مصاريف بنكية — كشف البنك الأهلي نوفمبر",
        "reference": "كشف 11/2026",
        "lines": [{"account_id": ref.acc("5402"), "description": "عمولات وتحويلات", "debit": "350", "credit": "",
                   "cost_center_id": ref.cc("12")},
                  {"account_id": ref.acc("110201"), "debit": "", "credit": "350"}]}, post=True)
    service.save_draft(None, {
        "entry_date": D(2026, 12, 16), "description": "مصروفات نثرية مدفوعة بتحويل بنكي — ديسمبر",
        "reference": "مذكرة 12/7",
        "lines": [{"account_id": ref.acc("5204"), "description": "مستلزمات مكتبية وأحبار", "debit": "3200", "credit": "",
                   "cost_center_id": ref.cc("14")},
                  {"account_id": ref.acc("5204"), "description": "صيانة تكييفات المقر", "debit": "1800", "credit": "",
                   "cost_center_id": ref.cc("11")},
                  {"account_id": ref.acc("5402"), "description": "مصاريف التحويل", "debit": "25", "credit": "",
                   "cost_center_id": ref.cc("12")},
                  {"account_id": ref.acc("110201"), "description": "تحويل بنكي", "debit": "",
                   "credit": "5025"}]}, post=True)
    service.save_draft(None, {                                                   # مسودة مقصودة
        "entry_date": D(2026, 12, 17), "description": "صرف مرتبات ديسمبر (مسودة لحد مراجعة الكشف)",
        "reference": "كشف مرتبات 12",
        "lines": [{"account_id": ref.acc("5201"), "description": "مرتبات الإدارة", "debit": "9000", "credit": "",
                   "cost_center_id": admin_cc},
                  {"account_id": ref.acc("5201"), "description": "مرتبات الفنيين", "debit": "8500", "credit": "",
                   "cost_center_id": ref.cc("23")},
                  {"account_id": ref.acc("110201"), "description": "تحويل بنكي", "debit": "", "credit": "17500"}]})


# ---- العهد والشركاء -------------------------------------------------------------
def custody_and_partners(db, ref):
    from app.services.custody_service import CustodyService
    from app.services.partner_transaction_service import PartnerTransactionService

    cs = CustodyService(db)
    a = cs.save_disbursement(None, {"disb_date": D(2026, 11, 28), "employee_id": ref.emp["ahmed"],
                                    "purpose": "custody", "source_kind": "treasury", "treasury_id": ref.box,
                                    "amount": "8000", "description": "عهدة مصاريف موقع التجمع"}, post=True)
    s = cs.save_settlement(None, {
        "settle_date": D(2026, 12, 12), "employee_id": ref.emp["ahmed"], "description": "تسوية عهدة موقع التجمع",
        "custody_ids": [a], "lines": [
            {"line_kind": "expense", "expense_type_id": ref.etype("EXT-010"), "amount": "1850"},
            {"line_kind": "expense", "expense_type_id": ref.etype("EXT-008"), "amount": "2400"},
            {"line_kind": "expense", "expense_type_id": ref.etype("EXT-006"), "amount": "300"},
            {"line_kind": "return", "return_kind": "treasury", "treasury_id": ref.box, "amount": "3450"}]})
    cs.post_settlement(s)
    cs.save_disbursement(None, {"disb_date": D(2026, 12, 14), "employee_id": ref.emp["mahmoud"],
                                "purpose": "custody", "source_kind": "treasury", "treasury_id": ref.box,
                                "amount": "5000", "description": "عهدة مشتريات نثرية"}, post=True)
    ps = PartnerTransactionService(db)
    ps.save_txn(None, {"txn_kind": "deposit", "txn_date": D(2026, 3, 1), "partner_id": ref.prt["mostafa"],
                       "source_kind": "bank", "treasury_id": None, "bank_account_id": ref.ahly, "amount": "200000",
                       "description": "إيداع تمويل توسعات"}, post=True)
    ps.save_txn(None, {"txn_kind": "withdrawal", "txn_date": D(2026, 12, 10), "partner_id": ref.prt["tarek"],
                       "source_kind": "treasury", "treasury_id": ref.box, "amount": "25000",
                       "description": "مسحوبات شخصية"}, post=True)


# ---- الأصول الثابتة والإهلاك -----------------------------------------------------
def assets(db, ref):
    from app.services.asset_disposal_service import AssetDisposalService
    from app.services.depreciation_service import DepreciationService
    from app.services.fixed_asset_service import FixedAssetService

    fa = FixedAssetService(db)

    def cat(seq):
        return one(db, "SELECT id FROM acc.asset_categories WHERE seq = %s", seq)

    base = {"method": "straight", "custodian_employee_id": ref.emp["heba"], "location": "المقر"}
    fa.save_draft(None, {**base, "name_ar": "أثاث مكاتب الإدارة", "category_id": cat(3), "acquisition_kind": "opening",
                         "purchase_date": D(2024, 1, 10), "depreciation_start": D(2024, 1, 10), "cost": "120000",
                         "salvage_value": "0", "life_years": "5", "serial_no": "FUR-01"}, post=True)
    fa.save_draft(None, {**base, "name_ar": "سيارة نقل ربع نقل", "category_id": cat(2), "acquisition_kind": "cash",
                         "purchase_date": D(2026, 3, 10), "depreciation_start": D(2026, 3, 10), "cost": "320000",
                         "salvage_value": "20000", "life_years": "5", "source_kind": "bank",
                         "bank_account_id": ref.ahly, "treasury_id": None, "serial_no": "س ن ق 1234",
                         "custodian_employee_id": ref.emp["ahmed"], "location": "جراج الشركة"}, post=True)
    fa.save_draft(None, {**base, "name_ar": "لابتوب الحسابات", "category_id": cat(1), "acquisition_kind": "credit",
                         "purchase_date": D(2026, 4, 15), "depreciation_start": D(2026, 4, 15), "cost": "38000",
                         "salvage_value": "2000", "life_years": "3", "supplier_id": ref.sup["sharq"],
                         "has_vat": True, "serial_no": "LN-7781"}, post=True)
    fa.save_draft(None, {**base, "name_ar": "طابعة ليزر قديمة", "category_id": cat(1), "acquisition_kind": "opening",
                         "purchase_date": D(2024, 2, 1), "depreciation_start": D(2024, 2, 1), "cost": "9000",
                         "salvage_value": "0", "life_years": "3", "serial_no": "PR-220"}, post=True)
    dep = DepreciationService(db)
    while dep.next_period() <= D(2026, 11, 1):
        dep.post(dep.save_draft(dep.next_period()))
    # بيع الطابعة القديمة نقدي (الإهلاك لحد شهر البيع بيتحسب مع المستند)
    printer = one(db, "SELECT id FROM acc.fixed_assets WHERE serial_no = 'PR-220'")
    disposals = AssetDisposalService(db)
    doc = disposals.save_draft(None, {"kind": "cash", "disposal_date": D(2026, 12, 10), "source_kind": "treasury",
                                      "treasury_id": ref.box, "customer_id": ref.cust["fagr"],
                                      "reason": "استبدال بطابعة جديدة", "has_vat": False, "catch_up": True,
                                      "lines": [{"asset_id": printer, "price": "600"}]})
    disposals.post(doc)


# ---- إعادة تقييم العملة ----------------------------------------------------------
def fx(db, ref):
    """إعادة تقييم أكتوبر (مش نوفمبر: عكسه أول الشهر اللي بعده بيلمس حسابات الضريبة، وإقرار ديسمبر يفضل نضيف)."""
    from app.services.fx_revaluation_service import FxRevaluationService

    service = FxRevaluationService(db)
    run = service.save_draft(D(2026, 10, 1))
    service.post(run)


# ---- مستندات النهارده (لوحة المؤشرات وملخص اليوم) ----------------------------------------
def today(db, ref):
    from app.services.expense_service import ExpenseService
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.services.voucher_service import VoucherService

    day = D(2026, 12, 17)
    SalesInvoiceService(db).save_draft(None, {
        "invoice_date": day, "customer_id": ref.cust["fagr"], "warehouse_id": ref.main, "currency_code": "EGP",
        "pay_kind": "cash", "source_kind": "treasury", "treasury_id": ref.box, "due_date": None,
        "lines": [{"item_id": ref.item["led"], "qty": "12", "unit_price": "520", "tax_code_id": ref.vat14},
                  {"item_id": ref.item["bell"], "qty": "4", "unit_price": "620", "tax_code_id": ref.vat14}]},
        post=True)
    VoucherService("receipt", db).save_draft(None, {
        "voucher_date": day, "party_id": ref.cust["delta"], "source_kind": "treasury", "treasury_id": ref.box,
        "bank_account_id": None, "amount": "20000", "description": "دفعة من فاتورة 16/12", "currency_code": "EGP",
        "allocations": [{"sales_invoice_id": ref.si["S14"], "amount": "20000"}]}, post=True)
    ExpenseService(db).save_draft(None, {
        "expense_date": day, "expense_type_id": ref.etype("EXT-006"), "amount": "250", "description": "ضيافة عملاء",
        "source_kind": "treasury", "treasury_id": ref.petty, "bank_account_id": None, "alloc_mode": "none"},
        post=True)


# ---- المستخدمين والصلاحيات ----------------------------------------------------------
def security(db, ref):
    """3 مجموعات صلاحيات و3 مستخدمين — كلمات السر عشوائية ومش متسجلة في أي حتة (القاعدة مؤقتة بتتمسح)."""
    import secrets

    from app.services.permission_service import DENY, PermissionService
    from app.services.user_service import UserService

    ps = PermissionService(db)
    skip = {"show_book", "edit_posted", "negative", "unpost", "reopen", "close", "over_credit"}
    perms = db.fetch_all("SELECT id, module_code, action_code, permission_code FROM sec.permissions")

    def grant(modules, view_only=()):
        return {p["id"]: True for p in perms if p["action_code"] not in skip and (
            p["module_code"] in modules or (p["module_code"] in view_only and p["action_code"] == "view"))}

    roles = {}
    for code, name, modules, view_only in (
            ("ACC", "المحاسبين", ("acc", "cash", "rep", "dashboard", "purch"), ("sales", "inv", "hr")),
            ("SALES", "المبيعات", ("sales",), ("inv", "dashboard")),
            ("STORE", "أمناء المخازن", ("inv",), ("purch", "sales"))):
        roles[code] = ps.save_role(None, {"role_code": code, "role_name_ar": name, "is_active": True},
                                   grant(modules, view_only))
    us = UserService(db)
    users = {}
    for username, full_name, job, role in (("heba", "هبة فؤاد", "محاسبة", "ACC"),
                                           ("karim", "م/ كريم عادل", "مهندس مبيعات", "SALES"),
                                           ("ahmed", "أحمد سامي", "أمين مخزن", "STORE")):
        users[username] = us.create_user({"username": username, "full_name": full_name, "job_title": job,
                                          "role_id": roles[role], "is_active": True}, secrets.token_urlsafe(18))
    # تخصيص للمستخدم: المحاسبة ماتمسحش قيود يومية (منع خاص فوق صلاحيات المجموعة)
    deny = one(db, "SELECT id FROM sec.permissions WHERE permission_code = 'acc.journal_entries.delete'")
    if deny:
        ps.set_user_overrides(users["heba"], {deny: DENY})
