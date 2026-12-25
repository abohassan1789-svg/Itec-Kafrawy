"""سيناريو كل فصل على شركة وهمية في قاعدة مؤقتة (بتتمسح في الآخر، وDBITEC مابيتلمسش).

py -3.11 docs/video/render/play.py 01 05
"""
from __future__ import annotations

import sys
import uuid
from contextlib import contextmanager
from dataclasses import replace

from stage import SIZE, Stage, button, pick, settle  # noqa: I001  (بيظبط Qt والمسارات)

import psycopg
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication

from app.config.settings import get_settings
from app.database import db as db_module
from app.database import migrator
from app.database.db import Database

COMPANY = "شركة المثال للأنظمة الكهربائية"
PANEL, CUSTOMER, SUPPLIER = "لوحة توزيع 36 خط", "شركة الواحة للمقاولات", "مؤسسة الضياء للتوريدات"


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
        company.seed_logo()
        company.save_company({**company.get_company_or_default(), "name_ar": COMPANY})
        yield db
    finally:
        db_module._default = None
        db.close()
        with psycopg.connect(**_admin(settings)) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def seed_basics(db) -> None:
    """اللي الفصول 2–4 بتعمله على الشاشة، بالخدمات (عشان أي فصل يتصوّر لوحده)."""
    import datetime as dt

    from app.services.customer_service import CustomerService
    from app.services.item_service import ItemService
    from app.services.opening_balance_service import OpeningBalanceService
    from app.services.opening_stock_service import OpeningStockService
    from app.services.project_service import ProjectService
    from app.services.supplier_service import SupplierService

    def one(sql, *args):
        return db.fetch_value(sql, list(args) or None)

    items = ItemService(db)
    category = one("SELECT id FROM inv.item_categories WHERE seq = 5")
    for name, price, cost, qty in ((PANEL, "9800", "6900", "5"), ("كابل نحاس 4×16 مم", "410", "300", "400"),
                                   ("كاشف دخان عنواني", "1350", "900", "30")):
        items.save_item(None, {**items.new_defaults(category), "name": name, "sale_price": price, "is_service": False, "units": [],
                               "unit_id": one("SELECT id FROM inv.units WHERE name_ar = 'عدد'"), "brand_id": None, "reorder_level": "3"})
    cs, ss, ps = CustomerService(db), SupplierService(db), ProjectService(db)
    customer = cs.save_customer(None, {**cs.new_defaults(), "name_ar": CUSTOMER, "credit_limit": "100000"})
    ss.save_supplier(None, {**ss.new_defaults(), "name_ar": SUPPLIER})
    ps.save_project(None, {**ps.new_defaults(), "auto_code": True, "name": "تجهيز مبنى الواحة الإداري", "customer_id": customer,
                           "amount": "250000", "order_date": dt.date(2026, 1, 10), "start_date": dt.date(2026, 1, 10),
                           "cost_center_id": one("SELECT id FROM acc.cost_centers WHERE code = '2202'")})
    ob, stock = OpeningBalanceService(db), OpeningStockService(db)
    ob.save({"balance_date": dt.date(2026, 1, 1), "notes": ""}, [])
    main = one("SELECT id FROM inv.warehouses WHERE is_default")
    for name, cost, qty in ((PANEL, "6900", "5"), ("كابل نحاس 4×16 مم", "300", "400"), ("كاشف دخان عنواني", "900", "30")):
        row = next(r for r in stock.grid(main, "invoice") if r["name"] == name)
        stock.save([{"item_id": row["item_id"], "warehouse_id": row["warehouse_id"], "stock_kind": row["stock_kind"],
                     "line_id": row["line_id"], "row_version": row["row_version"] or 0, "qty": qty, "unit_cost": cost, "label": name}])
    box = one("SELECT account_id FROM cash.treasuries WHERE code = 'TRS-001'")
    row = next(r for r in ob.section_rows("trs") if r["account_id"] == box)
    ob.save(None, [{"line_id": row.get("line_id"), "account_id": box, "party_kind": row.get("party_kind"), "party_id": row.get("party_id"),
                    "debit": "200000", "credit": "", "old_debit": row["debit"], "old_credit": row["credit"], "label": row.get("name")}],
            one("SELECT row_version FROM acc.opening_balances WHERE id = 1"), post=True)


def main_window():
    from app.ui.main_window import MainWindow
    from app.ui.screen_registry import SCREEN_FACTORIES
    window = MainWindow(factories=SCREEN_FACTORIES, photo_provider=lambda: None)
    return window


def go(s: Stage, line: int, section: str, key: str, word: str | None = None, nth: int = 0, back: float = 1.6) -> None:
    """من الواجهة الرئيسية: القسم ثم الشاشة، قبل الكلمة بشوية."""
    w = s.open(main_window, "الواجهة الرئيسية")
    s.step(line, word, w._rail_buttons[section], lambda: w.show_popup(section), nth=nth, shift=-back, zoom=1)
    s.step(line, word, w._popup_buttons[key], None, nth=nth, shift=-back + .85, zoom=1)


def screen(s: Stage, key: str, title: str):
    from app.ui.screen_registry import SCREEN_FACTORIES
    return s.open(SCREEN_FACTORIES[key], title)


# ---- الفصول -----------------------------------------------------------------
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
    s.point(5, "نختار", w.currency_combo, "العملة")
    s.point(5, "الصرف", w.rate_edit, "سعر الصرف")
    s.point(6, "اضافه", [w.item_edit, w.add_button], "إضافة صنف", zoom=1)
    s.step(6, "نختار", w.item_edit, lambda: w.item_edit.set_value(_item(db)), "الصنف", "type")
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
        s.step(11, "الفاتوره", (box.table, 0, box.C_CHECK if hasattr(box, "C_CHECK") else 0), lambda: _tick(box), zoom=1.28, focus=box)
        s.point(11, "وزع", box.auto_button, "وزّع الأقدم الأول", zoom=1.28, focus=box)
        s.step(11, "لوحده", box.ok_button, box.ok_button.click, "تمام", zoom=1.28, focus=box)
    s.step(11, "الفواتير", v.alloc_pick_button, None, "الفواتير", nth=0)
    s.modal(v.alloc_pick_button.click, invoices)
    cards = _cards(v)
    s.point(12, "المورد", cards["party"], "رصيد المورد: قبل ← بعد")
    s.point(12, "الخزنه", cards["source"], "رصيد الخزنة: قبل ← بعد")
    s.step(12, "نرحل", v.post_button, v.post_button.click, "ترحيل", nth=1)
    settle(.4)
    r = screen(s, "purchase_returns", "مرتجع المشتريات")
    r.new_button.click()
    settle(.3)
    s.point(13, "مرتجع", r.new_button, "مرتجع جديد", zoom=1)
    s.step(13, "المورد", r.supplier_edit, lambda: pick(r.supplier_edit, "الضياء"), "المورد", "type")
    s.point(13, "والفاتوره", r.inv_edit, "الفاتورة الأصلية")
    s.point(13, "والكميه", r.add_qty, "الكمية")
    s.point(13, "ونرحل", r.post_button, "ترحيل")


def _item(db) -> int:
    return db.fetch_value("SELECT id FROM inv.items WHERE name = %s", [PANEL])


def _tick(box) -> None:
    for col in range(box.table.columnCount()):
        cell = box.table.item(0, col)
        if cell and cell.flags() & Qt.ItemIsUserCheckable:
            cell.setCheckState(Qt.Checked)
            return
    raise RuntimeError("مفيش علامة في جدول الفواتير")


def _cards(v) -> dict:
    return {key: value.parentWidget() for key, value in v.kpi_values.items()}


def main(names: list[str]) -> None:
    from app.ui.common.theme import apply_app_theme
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    apply_app_theme(app)
    for no in names:
        with company_db() as db:
            s = Stage(no)
            try:
                globals()[f"ch{no}"](s, db)
            finally:
                s.save()


if __name__ == "__main__":
    main(sys.argv[1:])
