"""المشترك بين فصول play_*.py: الشركة الوهمية (قاعدة مؤقتة بتتمسح في الآخر، وDBITEC مابيتلمسش) وبياناتها، وفتح الشاشات."""
from __future__ import annotations

import datetime as dt
import uuid
from contextlib import contextmanager
from dataclasses import replace

from stage import NO_LOGO, Stage, button, pick, settle  # noqa: F401, I001  (بيظبط Qt والمسارات)

import psycopg
from PySide6.QtCore import Qt

from app.config.settings import get_settings
from app.database import db as db_module
from app.database import migrator
from app.database.db import Database

COMPANY = "شركة المثال للأنظمة الكهربائية"
PANEL, CUSTOMER, SUPPLIER = "لوحة توزيع 36 خط", "شركة الواحة للمقاولات", "مؤسسة الضياء للتوريدات"


def blank_png() -> bytes:
    from io import BytesIO

    from PIL import Image
    out = BytesIO()
    Image.new("RGBA", (400, 400), (255, 255, 255, 0)).save(out, "PNG")
    return out.getvalue()


@contextmanager
def company_db():
    """شركة لسه مفتوحة النهارده: القاعدة بالسكريبتات بس، والاسم وهمي."""
    from guide_env import _admin

    from app.security.session import SESSION
    from app.services import audit_service, auth_service
    from app.services.company_service import CompanyService
    from app.services.permissions_sync_service import PermissionsSyncService

    audit_service.device_name = auth_service.device_name = lambda: "PC-ACCOUNTS-01"
    settings = get_settings()
    name = f"itec_video_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(**_admin(settings)) as conn:
        conn.execute(f"CREATE DATABASE \"{name}\" ENCODING 'UTF8' TEMPLATE template0")
    db = Database(replace(settings, db_name=name))
    try:
        migrator.migrate(db)
        db_module._default = db
        db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES ('2026', '2026-01-01', '2026-12-31')")
        auth_service.AuthService(db).seed_admin()
        PermissionsSyncService(db).sync()
        SESSION.clear()
        assert auth_service.AuthService(db).login(auth_service.DEFAULT_ADMIN_USERNAME, auth_service.DEFAULT_ADMIN_PASSWORD).ok
        company = CompanyService(db)
        if NO_LOGO:                                        # صورة شفافة (الطباعة لازم لها شعار متسجّل) · ورقم أمر التوريد 001 بدل Itec-001
            company.repository.seed_logo(db, COMPANY, blank_png())
            db.execute("UPDATE acc.project_numbering SET pattern = '{SEQ}' WHERE id = 1")
        else:
            company.seed_logo()
        company.save_company({**company.get_company_or_default(), "name_ar": COMPANY})
        db.execute("UPDATE inv.item_categories SET name = name_ar WHERE name_ar IS NOT NULL")
        yield db
    finally:
        db_module._default = None
        db.close()
        with psycopg.connect(**_admin(settings)) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


ITEMS = ((PANEL, "9800", "6900", "5"), ("كابل نحاس 4×16 مم", "410", "300", "400"), ("كاشف دخان عنواني", "1350", "900", "30"))
PROJECT, BRANCH = "تجهيز مبنى الواحة الإداري", "مخزن الموقع"


def seed_items(db) -> None:
    from app.services.item_service import ItemService
    items = ItemService(db)
    category, unit = db.fetch_value("SELECT id FROM inv.item_categories WHERE seq = 5"), db.fetch_value("SELECT id FROM inv.units WHERE name_ar = 'عدد'")
    for name, price, _cost, _qty in ITEMS:
        items.save_item(None, {**items.new_defaults(category), "name": name, "sale_price": price, "is_service": False, "units": [],
                               "unit_id": unit, "brand_id": None, "reorder_level": "3"})


def seed_parties(db) -> None:
    from app.services.customer_service import CustomerService
    from app.services.project_service import ProjectService
    from app.services.supplier_service import SupplierService
    cs, ss, ps = CustomerService(db), SupplierService(db), ProjectService(db)
    customer = cs.save_customer(None, {**cs.new_defaults(), "name_ar": CUSTOMER, "credit_limit": "100000"})
    ss.save_supplier(None, {**ss.new_defaults(), "name_ar": SUPPLIER})
    ps.save_project(None, {**ps.new_defaults(), "auto_code": True, "name": PROJECT, "customer_id": customer, "amount": "250000",
                           "order_date": dt.date(2026, 1, 10), "start_date": dt.date(2026, 1, 10),
                           "cost_center_id": db.fetch_value("SELECT id FROM acc.cost_centers WHERE code = '2202'")})


def seed_stock(db, names: tuple[str, ...] = tuple(i[0] for i in ITEMS)) -> None:
    from app.services.opening_balance_service import OpeningBalanceService
    from app.services.opening_stock_service import OpeningStockService
    stock = OpeningStockService(db)
    OpeningBalanceService(db).save({"balance_date": dt.date(2026, 1, 1), "notes": ""}, [])
    main = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
    for name, _price, cost, qty in ITEMS:
        if name in names:
            row = next(r for r in stock.grid(main, "invoice") if r["name"] == name)
            stock.save([{"item_id": row["item_id"], "warehouse_id": row["warehouse_id"], "stock_kind": row["stock_kind"],
                         "line_id": row["line_id"], "row_version": row["row_version"] or 0, "qty": qty, "unit_cost": cost, "label": name}])


def seed_opening(db) -> None:
    from app.services.opening_balance_service import OpeningBalanceService
    ob = OpeningBalanceService(db)
    box = db.fetch_value("SELECT account_id FROM cash.treasuries WHERE code = 'TRS-001'")
    row = next(r for r in ob.section_rows("trs") if r["account_id"] == box)
    ob.save(None, [{"line_id": row.get("line_id"), "account_id": box, "party_kind": row.get("party_kind"), "party_id": row.get("party_id"),
                    "debit": "200000", "credit": "", "old_debit": row["debit"], "old_credit": row["credit"], "label": row.get("name")}],
            db.fetch_value("SELECT row_version FROM acc.opening_balances WHERE id = 1"), post=True)


def seed_basics(db) -> None:
    """اللي الفصول 2–4 بتعمله على الشاشة، بالخدمات (عشان أي فصل يتصوّر لوحده)."""
    for part in (seed_items, seed_parties, seed_stock, seed_opening):
        part(db)


TODAY = dt.date.today()


def _ids(db) -> dict:
    def one(sql, *args):
        return db.fetch_value(sql, list(args) or None)
    return {"item": one("SELECT id FROM inv.items WHERE name = %s", PANEL), "main": one("SELECT id FROM inv.warehouses WHERE is_default"),
            "vat": one("SELECT id FROM acc.tax_codes WHERE code = 'VAT14'"), "box": one("SELECT id FROM cash.treasuries WHERE code = 'TRS-001'"),
            "customer": one("SELECT id FROM party.customers WHERE name_ar = %s", CUSTOMER),
            "supplier": one("SELECT id FROM party.suppliers WHERE name_ar = %s", SUPPLIER)}


def seed_purchase(db) -> None:
    """الفصل 5: شراء 10 لوحات × 7,100 وسداد 40,000."""
    from app.services.purchase_invoice_service import PurchaseInvoiceService
    from app.services.voucher_service import VoucherService
    i = _ids(db)
    invoice = PurchaseInvoiceService(db).save_draft(None, {
        "invoice_date": TODAY, "supplier_id": i["supplier"], "warehouse_id": i["main"], "currency_code": "EGP", "supplier_invoice_no": "INV-2231",
        "due_date": TODAY + dt.timedelta(days=30), "lines": [{"item_id": i["item"], "qty": "10", "unit_price": "7100", "tax_code_id": i["vat"]}]}, post=True)
    VoucherService("payment", db).save_draft(None, {
        "voucher_date": TODAY, "party_id": i["supplier"], "source_kind": "treasury", "treasury_id": i["box"], "bank_account_id": None, "amount": "40000",
        "description": "دفعة من فاتورة لوحات التوزيع", "currency_code": "EGP",
        "allocations": [{"purchase_invoice_id": invoice, "amount": "40000"}]}, post=True)


def seed_branch(db) -> None:
    from app.services.warehouse_service import WarehouseService
    ws = WarehouseService(db)
    ws.save_warehouse(None, {**ws.new_defaults(), "name_ar": BRANCH})


def seed_sales(db) -> None:
    """الفصل 6: بيع 3 × 9,800 من سعر 6,900 · تحصيل 20,000 · مرتجع واحدة."""
    from app.services.sales_invoice_service import SalesInvoiceService
    from app.services.sales_return_service import SalesReturnService
    from app.services.voucher_service import VoucherService
    i, sales = _ids(db), SalesInvoiceService(db)
    project = db.fetch_value("SELECT id FROM acc.projects WHERE name = %s", [PROJECT])
    invoice = sales.save_draft(None, {
        "invoice_date": TODAY, "customer_id": i["customer"], "warehouse_id": i["main"], "currency_code": "EGP", "project_id": project,
        "customer_ref": "PO-118", "due_date": TODAY + dt.timedelta(days=30),
        "lines": [{"item_id": i["item"], "qty": "3", "unit_price": "9800", "tax_code_id": i["vat"], "layer_cost": "6900"}]}, post=True)
    VoucherService("receipt", db).save_draft(None, {
        "voucher_date": TODAY, "party_id": i["customer"], "source_kind": "treasury", "treasury_id": i["box"], "bank_account_id": None, "amount": "20000",
        "description": "دفعة من فاتورة لوحات التوزيع", "currency_code": "EGP",
        "allocations": [{"sales_invoice_id": invoice, "amount": "20000"}]}, post=True)
    line = sales.get_invoice(invoice)["lines"][0]["id"]
    SalesReturnService(db).save_draft(None, {
        "return_date": TODAY, "customer_id": i["customer"], "warehouse_id": i["main"], "currency_code": "EGP", "project_id": project,
        "lines": [{"source_line_id": line, "qty": "1"}]}, post=True)


def seed_cash(db) -> None:
    """الفصل 8: إيداع 50,000 · شيك العميل 2,344 اتحصّل (حسابه بقى صفر) · مصروف نقل 1,250 على أمر التوريد."""
    from app.services.cash_transfer_service import CashTransferService
    from app.services.cheque_service import ChequeService
    from app.services.expense_service import ExpenseService
    i, cheques = _ids(db), ChequeService("in", db)
    account = db.fetch_value("SELECT id FROM cash.bank_accounts ORDER BY id LIMIT 1")
    CashTransferService(db).save_draft(None, {
        "transfer_date": TODAY, "amount": "50000", "description": "إيداع نقدية الخزينة", "from_kind": "treasury", "from_treasury_id": i["box"],
        "from_bank_account_id": None, "to_kind": "bank", "to_treasury_id": None, "to_bank_account_id": account}, post=True)
    cheque = cheques.save_draft(None, {
        "cheque_date": TODAY, "due_date": TODAY, "party_id": i["customer"], "cheque_no": "556301", "amount": "2344",
        "drawer_bank_id": db.fetch_value("SELECT id FROM cash.banks WHERE name_ar = 'بنك مصر'"), "description": "باقي حساب الواحة"}, post=True)
    cheques.do_step(cheque, "deposit", TODAY, bank_account_id=account)
    cheques.do_step(cheque, "collect", TODAY)
    ExpenseService(db).save_draft(None, {
        "expense_date": TODAY, "expense_type_id": db.fetch_value("SELECT id FROM exp.expense_types WHERE code = 'EXT-004'"), "amount": "1250",
        "description": "نقل اللوحات لموقع العميل", "source_kind": "treasury", "treasury_id": i["box"], "bank_account_id": None, "alloc_mode": "single",
        "project_id": db.fetch_value("SELECT id FROM acc.projects WHERE name = %s", [PROJECT])}, post=True)


def seed_other(db, invoice: bool = False) -> None:
    """عميل تاني: شيك في الحافظة ميعاده قرب (للتنبيهات والتظهير) · invoice = وفاتورة لسه عليه."""
    from app.services.cheque_service import ChequeService
    from app.services.customer_service import CustomerService
    from app.services.sales_invoice_service import SalesInvoiceService
    cs, i = CustomerService(db), _ids(db)
    other = cs.save_customer(None, {**cs.new_defaults(), "name_ar": "شركة النخيل للتجارة"})
    ChequeService("in", db).save_draft(None, {
        "cheque_date": TODAY, "due_date": TODAY + dt.timedelta(days=2), "party_id": other, "cheque_no": "901455", "amount": "18500",
        "drawer_bank_id": db.fetch_value("SELECT id FROM cash.banks WHERE name_ar = 'البنك الأهلي المصري'"), "description": "دفعة تحت الحساب"}, post=True)
    if invoice:
        SalesInvoiceService(db).save_draft(None, {
            "invoice_date": TODAY - dt.timedelta(days=20), "customer_id": other, "warehouse_id": i["main"], "currency_code": "EGP",
            "due_date": TODAY - dt.timedelta(days=5), "lines": [{"item_id": db.fetch_value("SELECT id FROM inv.items WHERE name LIKE 'كاشف%%'"),
                                                                "qty": "20", "unit_price": "1350", "tax_code_id": i["vat"], "layer_cost": "900"}]}, post=True)


SEEDS = (seed_basics, seed_branch, seed_purchase, seed_sales, seed_cash)


def seed_until(db, last) -> None:
    """كل اللي حصل في الفصول لحد خطوة معينة (وهي معاهم)."""
    for part in SEEDS[:SEEDS.index(last) + 1]:
        part(db)


def fill(*pairs) -> None:
    """كتابة في كام خانة مرة واحدة: (خانة، نص)."""
    for edit, text in pairs:
        edit.setText(text)
        edit.textEdited.emit(text)


def main_window():
    from app.ui.common.home_page import LogoView
    if NO_LOGO:
        LogoView.paintEvent = lambda *_a: None             # المكان فاضي والتوزيع زي ما هو
    from app.ui.main_window import MainWindow
    from app.ui.screen_registry import SCREEN_FACTORIES
    window = MainWindow(factories=SCREEN_FACTORIES, photo_provider=lambda: None)
    window._close_timer.timeout.disconnect()               # القايمة بتتقفل لوحدها لو ماوس الجهاز الحقيقي بعيد أو النافذة فقدت التركيز
    window._open_timer.timeout.disconnect()
    window.close_popup = window._rail_hover = lambda *_a: None
    return window


def go(s: Stage, line: int, section: str, key: str, word: str | None = None, nth: int = 0, back: float = 1.6) -> None:
    """من الواجهة الرئيسية: القسم ثم الشاشة، قبل الكلمة بشوية."""
    w = s.open(main_window, "الواجهة الرئيسية")
    s.step(line, word, w._rail_buttons[section], lambda: w.show_popup(section), nth=nth, shift=-back, zoom=1)
    s.step(line, word, w._popup_buttons[key], None, nth=nth, shift=-back + .85, zoom=1)


def screen(s: Stage, key: str, title: str):
    from app.ui.screen_registry import SCREEN_FACTORIES
    return s.open(SCREEN_FACTORIES[key], title)


def item_id(db) -> int:
    return db.fetch_value("SELECT id FROM inv.items WHERE name = %s", [PANEL])


def tick(box) -> None:
    for col in range(box.table.columnCount()):
        cell = box.table.item(0, col)
        if cell and cell.flags() & Qt.ItemIsUserCheckable:
            cell.setCheckState(Qt.Checked)
            return
    raise RuntimeError("مفيش علامة في جدول الفواتير")


def cards(v) -> dict:
    return {key: value.parentWidget() for key, value in v.kpi_values.items()}


def confirm(s: Stage, line: int, word: str, do, nth: int = 0, shift: float = 0) -> None:
    """do بيفتح سؤال التأكيد ← ضغطة على «نعم» عند الكلمة."""
    s.modal(do, lambda box: s.step(line, word, button(box, "نعم"), button(box, "نعم").click, "نعم", nth=nth, shift=shift, focus=box, zoom=1.5))


def entry(view, row: int):
    """مكان سطر في قايمة (QListWidget) أو شجرة (QTreeWidget: العنصر نفسه بدل رقمه)."""
    item = view.item(row) if isinstance(row, int) else row
    return view.viewport(), view.visualItemRect(item)


def tree_item(tree, text: str):
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    it = QTreeWidgetItemIterator(tree)
    while it.value():
        if text in " ".join(it.value().text(c) for c in range(tree.columnCount())):
            tree.scrollToItem(it.value())
            settle(.1)
            return it.value()
        it += 1
    raise RuntimeError(f"«{text}» مش في الشجرة")


def row_of(table, text: str) -> int:
    for r in range(table.rowCount()):
        if any(table.item(r, c) and text in table.item(r, c).text() for c in range(table.columnCount())):
            return r
    raise RuntimeError(f"«{text}» مش في الجدول")


def select_row(table, text: str) -> None:
    r = row_of(table, text)
    table.setCurrentCell(r, 0)
    table.selectRow(r)
    settle(.15)


def click_cell(table, row: int, col: int) -> None:
    from PySide6.QtTest import QTest
    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualRect(table.model().index(row, col)).center())
    settle(.15)
