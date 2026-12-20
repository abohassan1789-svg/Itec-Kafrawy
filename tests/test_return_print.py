from concurrent.futures import CancelledError

import pymupdf
import pytest
from PySide6.QtGui import QPdfWriter
from PySide6.QtWidgets import QFileDialog

from tests.test_statement_preview import wait_for

from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.ui.screens.purchase_returns_screen import PurchaseReturnsScreen
from app.ui.screens.sales_returns_screen import SalesReturnsScreen
from tests import test_purchase_returns as purchase, test_sales_returns as sales
from tests.helpers import preview_pages
from tests.test_purchase_returns import env as purchase_env
from tests.test_sales_returns import env as sales_env, qapp


@pytest.fixture(params=["sales", "purchase"])
def case(request, qapp):
    env = request.getfixturevalue(request.param + "_env")
    CompanyService(env["db"]).seed_logo()
    if request.param == "sales":
        sales.buy(env, qty="30")
        screen = SalesReturnsScreen(env["service"])
        args = sales, sales.sell, "cust", "مرتجع مبيعات", "customer_ref"
    else:
        screen = PurchaseReturnsScreen(env["service"])
        args = purchase, purchase.buy, "sup", "مرتجع مشتريات", "supplier_note_no"
    try:
        yield screen, env, *args
    finally:
        screen.close()
        screen.deleteLater()
        qapp.processEvents()


def test_print_saved_prices_and_version(case):
    screen, env, api, issue, _, title, ref = case
    assert not screen.print_button.isEnabled()
    _, lines = issue(env, [(env["item"], "10", "150")], discount_amount="100")
    payload = api.ret(env, [api.rline(lines[0], "2")], **{ref: "RMA987"})
    rid = screen.service.save_draft(None, payload)
    assert screen.load(rid) and screen.print_button.isEnabled()
    page, = preview_pages(screen._make_preview())
    assert screen.PRINT_SERVICE(env["db"]).invoice(rid, screen.current_version)[ref] == "RMA987"
    with pymupdf.open(stream=screen._make_print_request().build(None, lambda: False)) as pdf:
        assert "RMA987" in pdf[0].get_text()
    for term in (title, "مسودة", "140.00", "280.00", "39.20", "319.20", "المبلغ بالحروف"):
        assert term in page
    assert all(term not in page for term in ("المخزن", "التكلفة", "خصم الفاتورة", "الاستحقاق"))
    req = screen._make_print_request()
    payload["lines"][0]["unit_price"] = "120"
    screen.service.save_draft(rid, payload, expected_version=screen.current_version, post=True)
    with pytest.raises(BusinessError, match="اتغيّرت"):
        req.build(None, lambda: False)
    assert screen.load(rid)
    page, = preview_pages(screen._make_preview())
    assert "273.60" in page and "319.20" not in page and "مسودة" not in page


def test_two_sources_and_foreign_rates(case):
    screen, env, api, issue, party, *_ = case
    kw = {party: env["usd_"+party], "currency_code": "USD"}
    rows = []
    for rate in ("48.3", "49.7"):
        _, lines = issue(env, [(env["item"], "4", "100")], fx_rate=rate, **kw)
        rows.append(api.rline(lines[0], "1"))
    rid = screen.service.save_draft(None, api.ret(env, rows, fx_rate="50", **kw), post=True)
    assert screen.load(rid)
    dto = screen.PRINT_SERVICE(env["db"]).invoice(rid, screen.current_version)
    assert len({r["source_invoice_no"] for r in dto["lines"]}) == 2
    assert not any("cost" in k or "warehouse" in k for k in dto["lines"][0])
    page, = preview_pages(screen._make_preview())
    assert all(term in page for term in ("USD", "48.3", "49.7", "228.00", "سعر الصرف"))
    assert "EGP" not in page and "جنيه" not in page


def test_free_line_guards_and_wrap(case, monkeypatch):
    screen, env, api, issue, *_ = case
    issue(env, [(env["item"], "4", "150")])
    payload = api.ret(env, [{"item_id": env["item"], "qty": "1", "unit_price": "123.456789"}])
    rid = screen.service.save_draft(None, payload)
    assert screen.load(rid)
    assert "بدون فاتورة" in preview_pages(screen._make_preview())[0]
    req = screen._make_print_request()
    dto = screen.PRINT_SERVICE(env["db"]).invoice(rid, screen.current_version)
    dto["lines"][0]["item_name"] = "كابل نحاس " * 600 + "ENDITEM"
    with pymupdf.open(stream=screen.PRINT_RENDER(dto, CompanyService(env["db"]))) as pdf:
        content = "".join(p.get_text() for p in pdf)
        assert len(pdf) > 1 and "ENDITEM" in content and content.count("123.456789") == 1
        assert all(p.get_images() and 841 < p.rect.width < 843 for p in pdf)
    with pytest.raises(CancelledError):
        req.build(None, lambda: True)
    monkeypatch.setattr(CompanyService, "get_logo", lambda *_: (None, None))
    with pytest.raises(BusinessError, match="شعار"):
        req.build(None, lambda: False)
    for right in ("view", "export"):
        SESSION.start({"id": SESSION.user_id}, {screen.PRINT_SERVICE.PERM+"."+right})
        screen.update_extra_buttons()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            screen.PRINT_SERVICE(env["db"]).invoice(rid, screen.current_version)


def test_batch_print_save_and_stop(case, tmp_path, monkeypatch):
    screen, env, api, issue, *_ = case
    _, lines = issue(env, [(env["item"], "4", "150")])
    rid = screen.service.save_draft(None, api.ret(env, [api.rline(lines[0])]), post=True)
    assert screen.load(rid)
    dto = screen.PRINT_SERVICE(env["db"]).invoice(rid, screen.current_version)
    count = 240
    dto["lines"] = [dict(dto["lines"][0], line_no=i+1, item_name="كابل نحاس " * 6 + f"END{i:04}")
                    for i in range(count)]
    for k in ("net_amount", "vat_amount", "total_amount"):
        dto[k] *= count
    monkeypatch.setattr(screen.PRINT_SERVICE, "invoice", lambda self, **kwargs: dto)
    dlg = screen._make_preview()
    paths = []

    def device(n):
        paths.append(tmp_path / f"part{n}.pdf")
        writer = QPdfWriter(str(paths[-1]))
        writer.setResolution(96)
        return writer

    try:
        dlg.start_print(device)
        wait_for(lambda: not dlg.factory and not dlg.is_building)
        assert dlg.done_rows == dlg.total_rows == count
        assert dlg.pages == dlg.sent and len(paths) > 1
        for path, (_, pages, _) in zip(paths, dlg.parts, strict=True):
            with pymupdf.open(path) as printed:
                assert len(printed) == pages
        saved = tmp_path / "return.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        dlg.save_pdf()
        with pymupdf.open(saved) as pdf:
            assert len(pdf) == dlg.pages
            content = "".join(p.get_text() for p in pdf)
            assert all(content.count(f"END{i:04}") == 1 for i in range(count))
            assert f"{dto['total_amount']:,.2f}" in pdf[-1].get_text()
        dlg.start_print(device)
        dlg.send_page()
        dlg.stop.click()
        assert not dlg.factory and dlg.sent < dlg.pages
    finally:
        dlg.reject()
        dlg.deleteLater()
