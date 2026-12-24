import pymupdf
import pytest

from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.invoice_print_service import TOTALS
from app.ui.screens.fake_dispatches_screen import FakeDispatchesScreen
from tests.helpers import preview_pages
from tests.print_batches import check_batches
from tests.test_fake_dispatches import data, env, line, qapp, to_virtual, treasury


@pytest.fixture
def screen(env, qapp):
    CompanyService(env["db"]).seed_logo()
    s = FakeDispatchesScreen(env["service"])
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_tracking_and_conversion(screen, env):
    assert not screen.print_button.isEnabled()
    to_virtual(env)
    payload = data(env, [line(env, qty="4", discount_pct="10")], discount_amount="40", customer_ref="PO123")
    fid = screen.service.save_draft(None, payload)
    assert screen.load(fid) and screen.print_button.isEnabled()
    req = screen._make_print_request()
    assert "مسودة" in preview_pages(screen._make_preview())[0]
    screen.service.post(fid)
    with pytest.raises(BusinessError, match="اتغيّرت"):
        req.build(None, lambda: False)
    assert screen.load(fid)
    page, = preview_pages(screen._make_preview())
    for term in ("إذن صرف وهمي", "FD-2026-", "للمتابعة فقط", "بدون قيد محاسبي", "خصم الإذن",
                 "60.00", "40.00", "500.00", "70.00", "570.00", "المبلغ بالحروف"):
        assert term in page, page
    for term in ("نقدي", "آجل", "الاستحقاق", "الإلكتروني", "المخزن", "الربح", "التكلفة", "فاتورة مبيعات"):
        assert term not in page
    screen.service.convert_to_invoice(fid)
    assert screen.load(fid)
    assert "تم التحويل" in preview_pages(screen._make_preview())[0]


@pytest.mark.parametrize("cash", [True, False])
def test_accounts(screen, env, cash):
    to_virtual(env)
    kw = dict(pay_kind="cash", source_kind="treasury", treasury_id=treasury(env)) if cash else {}
    fid = screen.service.save_draft(None, data(env, [line(env, price="114")], affects_accounts=True,
                                               prices_include_vat=True, **kw), post=True)
    assert screen.load(fid)
    page, = preview_pages(screen._make_preview())
    assert "يؤثر على الحسابات" in page and "للمتابعة" not in page
    assert ("نقدي" in page) == cash and ("الاستحقاق" in page) != cash
    assert all(term in page for term in ("100.00", "14.00", "114.00", "شاملة الضريبة"))


def test_currency_and_rates(screen, env):
    for multi in (False, True):
        rows = [line(env, price="100", currency_code="USD", fx_rate=str(rate)) for rate in (48, 50)]
        kw = dict(currency_mode="multi") if multi else dict(currency_code="USD", fx_rate="50")
        fid = screen.service.save_draft(None, data(env, rows, **kw))
        assert screen.load(fid)
        page, = preview_pages(screen._make_preview())
        assert "USD" in page and "228.00" in page
        if multi:
            assert "EGP" in page and "11,172.00" in page and "سعر الصرف" in page
        else:
            assert "EGP" not in page and "جنيه" not in page


def test_permissions_and_logo(screen, env, monkeypatch, request):
    fid = screen.service.save_draft(None, data(env, [line(env)]))
    assert screen.load(fid)
    SESSION.start({"id": SESSION.user_id}, {"sales.fake_dispatches.view", "sales.fake_dispatches.export"})
    screen = FakeDispatchesScreen(env["service"])
    request.addfinalizer(screen.deleteLater)
    assert screen.load(fid)
    req = screen._make_print_request()
    assert req.build(None, lambda: False)
    monkeypatch.setattr(CompanyService, "get_logo", lambda *_: (None, None))
    with pytest.raises(BusinessError, match="شعار"):
        req.build(None, lambda: False)
    for right in ("view", "export"):
        SESSION.reload_permissions({"sales.sales_invoices.view", "sales.sales_invoices.export",
                                    "sales.fake_dispatches."+right})
        screen.update_extra_buttons()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            req.build(None, lambda: False)


def test_batch_and_wrap(screen, env, tmp_path, monkeypatch):
    fid = screen.service.save_draft(None, data(env, [line(env, price="123.456789")]))
    assert screen.load(fid)
    dto = screen.PRINT_SERVICE(env["db"]).invoice(fid, screen.current_version)
    dto["lines"][0]["item_name"] = "كابل نحاس " * 600 + "ENDITEM"
    with pymupdf.open(stream=screen.PRINT_RENDER(dto, CompanyService(env["db"]))) as pdf:
        text = "".join(p.get_text() for p in pdf)
        assert len(pdf) > 1 and text.count("123.456789") == 1 and "ENDITEM" in text
    check_batches(screen, dto, tmp_path, monkeypatch, TOTALS)


def test_close_with_pending_review(env, qapp):
    from PySide6.QtCore import QEvent
    from shiboken6 import isValid

    screen = FakeDispatchesScreen(env["service"])
    timer = screen._timer
    timer.start()
    screen.deleteLater()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(timer)
