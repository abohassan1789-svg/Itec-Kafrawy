"""ترتيب القفل في مستندات المخزون لما جهازين يشتغلوا على نفس الصنف في نفس اللحظة (فاتورة الشراء · مرتجع المشتريات ·
مرتجع المبيعات · التحويل بين المخازن) — مفيش deadlock والاتنين يتسجلوا.

الترتيب الثابت: الطرف ← الفاتورة الأصلية (للمرتجع) ← الأصناف بالـ id ← عدّاد الترقيم. (فاتورة البيع في
``test_sales_invoices.py``.)"""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.database.db import Database
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.purchase_return_service import PurchaseReturnService
from app.services.sales_invoice_service import SalesInvoiceService
from app.services.sales_return_service import SalesReturnService
from app.services.stock_transfer_service import StockTransferService
from tests.helpers import run_two_devices
from tests.test_sales_invoices import D1, buy, data, env, line, qapp, stock  # noqa: F401

SERVICES = {"purchase": PurchaseInvoiceService, "purchase_return": PurchaseReturnService,
            "sale_return": SalesReturnService, "transfer": StockTransferService}
KINDS = list(SERVICES)
EFFECT = {"purchase": 1, "purchase_return": -1, "sale_return": 1, "transfer": -1}      # على المخزن الرئيسي


@pytest.fixture()
def other(env, base_settings):  # noqa: F811
    db = Database(replace(base_settings, db_name=env["db"].settings.db_name))
    yield db
    db.close()


def document(env, kind):  # noqa: F811
    """مستند بصنف واحد وكمية 1 — المرتجع كل مرة من فاتورة أصلية جديدة (عشان الجهازين يتقابلوا على الصنف بس)."""
    db, wh = env["db"], env["main"]
    if kind == "purchase":
        return {"invoice_date": D1, "supplier_id": env["sup"], "warehouse_id": wh, "currency_code": "EGP",
                "due_date": D1, "stock_kind": "invoice",
                "lines": [{"item_id": env["item"], "qty": "1", "unit_price": "100"}]}
    if kind == "transfer":
        return {"transfer_date": D1, "from_warehouse_id": wh, "to_warehouse_id": env["branch"], "from_kind": "invoice",
                "to_kind": "invoice", "description": "", "lines": [
                    {"item_id": env["item"], "qty": "1", "unit_id": None, "layer_cost": "100"}]}
    buying = kind == "purchase_return"
    source = buy(env, qty="5") if buying else env["service"].save_draft(None, data(env, [line(env)]), post=True)
    table = "purch.purchase_invoice_lines" if buying else "sales.sales_invoice_lines"
    reasons = "purch.return_reasons" if buying else "sales.return_reasons"
    return {"return_date": D1, "warehouse_id": wh, "currency_code": "EGP",
            "supplier_id" if buying else "customer_id": env["sup"] if buying else env["cust"],
            "reason_id": db.fetch_value(f"SELECT id FROM {reasons} ORDER BY id LIMIT 1"),
            "lines": [{"source_line_id": db.fetch_value(f"SELECT id FROM {table} WHERE invoice_id = %s", [source]),
                       "qty": "1"}]}


def version_of(db, kind, doc_id):
    table = {"purchase": "purch.purchase_invoices", "purchase_return": "purch.purchase_returns",
             "sale_return": "sales.sales_returns", "transfer": "inv.stock_transfers"}[kind]
    return db.fetch_value(f"SELECT row_version FROM {table} WHERE id = %s", [doc_id])


@pytest.mark.parametrize("kind", KINDS)
def test_two_new_documents(env, other, kind):  # noqa: F811
    buy(env, qty="10")
    docs = [document(env, kind), document(env, kind)]
    before = stock(env)
    a, b = SERVICES[kind](env["db"]), SERVICES[kind](other)
    assert run_two_devices((lambda: a.save_draft(None, docs[0], post=True), a.repository, "replace_lines"),
                           (lambda: b.save_draft(None, docs[1], post=True), b.repository, "replace_lines")) == ["ok", "ok"]
    assert stock(env) == before + 2 * EFFECT[kind]


@pytest.mark.parametrize("kind", KINDS)
def test_saved_draft_and_new_document(env, other, kind):  # noqa: F811
    """ترحيل مسودة محفوظة (كان بياخد عدّاد الترقيم قبل الصنف) مع مستند جديد (الصنف قبل العدّاد)."""
    buy(env, qty="10")
    docs = [document(env, kind), document(env, kind)]
    before = stock(env)
    a, b = SERVICES[kind](env["db"]), SERVICES[kind](other)
    draft = a.save_draft(None, docs[0])
    version = version_of(env["db"], kind, draft)
    assert run_two_devices((lambda: a.post(draft, expected_version=version), a.repository, "set_status"),
                           (lambda: b.save_draft(None, docs[1], post=True), b.repository, "replace_lines")) == ["ok", "ok"]
    assert stock(env) == before + 2 * EFFECT[kind]


@pytest.mark.parametrize("how", ["post", "edit"])
def test_sales_return_draft_and_new_sale_same_customer(env, other, how):  # noqa: F811
    """الفاتورة بتقفل العميل وبعده الصنف — المرتجع المحفوظ كان بياخد الصنف الأول وبعده العميل."""
    buy(env, qty="10")
    doc = document(env, "sale_return")
    before = stock(env)
    returns, sales = SalesReturnService(env["db"]), SalesInvoiceService(other)
    draft = returns.save_draft(None, doc)
    version = version_of(env["db"], "sale_return", draft)

    def saved():
        if how == "post":
            return returns.post(draft, expected_version=version)
        return returns.save_draft(draft, doc, expected_version=version, post=True)

    assert run_two_devices((saved, returns.ledger.repository, "lock_items"), (lambda: sales.save_draft(None, data(env, [line(env)]), post=True), sales.repository,
                                                          "insert_invoice")) == ["ok", "ok"]
    assert stock(env) == before


@pytest.mark.parametrize("kind", ["purchase_return", "sale_return"])
def test_new_return_and_unpost_of_its_invoice(env, other, kind):  # noqa: F811
    """إلغاء ترحيل الفاتورة الأصلية بياخد الفاتورة وبعدها الصنف — والمرتجع كان بياخدهم بالعكس. واحد بس يعدّي، والتاني
    بيترفض برسالة مفهومة (مش deadlock)."""
    buy(env, qty="10")
    doc = document(env, kind)
    table = "purch.purchase_invoice_lines" if kind == "purchase_return" else "sales.sales_invoice_lines"
    source = env["db"].fetch_value(f"SELECT invoice_id FROM {table} WHERE id = %s", [doc["lines"][0]["source_line_id"]])
    returns = SERVICES[kind](env["db"])
    invoices = (PurchaseInvoiceService if kind == "purchase_return" else SalesInvoiceService)(other)
    results = run_two_devices((lambda: returns.save_draft(None, doc, post=True), returns.repository, "replace_lines"),
                              (lambda: invoices.unpost(source), invoices, "_lock"))
    assert "Deadlock" not in "".join(results) and results.count("ok") == 1, results
    assert next(r for r in results if r != "ok").startswith("BusinessError"), results
