from decimal import Decimal

import pytest
from PySide6.QtCore import Qt

from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import PermissionDenied
from app.ui.screens import stock_valuation_screen as ui
from tests.helpers import preview_pages, render_pages
from tests.test_stock_valuation import D2, env, qapp, sample, service


@pytest.fixture
def screen(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    sample(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    s = ui.StockValuationScreen(service(env), today=D2)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_full_and_filtered(screen, env):
    assert screen.print_button.isEnabled()
    screen.next_button.click()
    text = preview_pages(screen._make_preview())[0]
    for label in ("تقييم المخزون", "عدد الأصناف", "785.00", "200.00", "985.00", "متطابق",
                  "مطابقة دفتر الأستاذ", "سعر التكلفة", "21.25", "إجمالي التقييم"):
        assert label in text, text
    screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["branch"]))
    screen.set_column_visible("cost", False)
    dlg = screen._make_preview()
    screen.set_column_visible("cost", True)
    screen._all()
    text = preview_pages(dlg)[0]
    assert "400.00" in text and "100.00" not in text and "مطابقة دفتر الأستاذ" not in text


def test_pages_gap_empty(screen, env, tmp_path):
    r = screen.result
    rows = [dict(r["rows"][0], code=f"X{i:04}", name="كابل نحاس " * 16) for i in range(70)]
    pages = render_pages(screen, env["db"], tmp_path / "many.pdf",
                         dict(r, rows=rows, accounts=980, gap=5))
    assert len(pages) > 2 and all("تقييم المخزون" in p for p in pages)
    assert "فيه فرق" in pages[-1] and "5.00" in pages[-1]
    assert sum(p.count("مطابقة دفتر الأستاذ") for p in pages) == 1
    text = "".join(pages)
    # Qt extracts the numeric run before the Latin prefix in an RTL row.
    assert all(text.count(f"{i:04}X") + text.count(f"X{i:04}") == 1 for i in range(len(rows)))
    empty = dict(r, rows=[], count=0, value=0, invoice=0, statement=0, accounts=0, gap=0)
    assert "مفيش أرصدة" in render_pages(screen, env["db"], tmp_path / "empty.pdf", empty)[0]


def test_cost_revocation(screen):
    SESSION.start({"id": SESSION.user_id}, {screen.service.PERM + ".view", screen.service.PERM + ".export",
                                            screen.service.SHOW_COST})
    request = screen._make_print_request()
    request.authorize()
    SESSION.reload_permissions({screen.service.PERM + "." + action for action in ("view", "export")})
    with pytest.raises(PermissionDenied):
        request.authorize()
    screen.update_extra_buttons()
    assert not screen.print_button.isEnabled()


def test_save_print_cancel_and_missing_logo(screen, env, tmp_path, monkeypatch):
    from PySide6.QtGui import QPdfWriter
    from PySide6.QtPdf import QPdfDocument
    from app.ui.common.report_preview import print_document
    from tests.helpers import intercept_statement_preview
    from tests.test_statement_preview import wait_for

    dlg = screen._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = screen._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert not failed.output_allowed() and "شعار" in env["shown"].pop()
        failed.deleteLater()

    saved = tmp_path / "saved.pdf"
    printed = tmp_path / "printed.pdf"
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))

    def check(dlg):
        dlg.save_pdf()
        assert saved.read_bytes() == dlg.data
        writer = QPdfWriter(str(printed))
        writer.setResolution(96)
        print_document(dlg.document, writer)
        del writer

    intercept_statement_preview(monkeypatch, check)
    screen.print_button.click()
    doc = QPdfDocument(screen)
    doc.load(str(printed))
    assert doc.pageCount() == 1 and 841 < doc.pagePointSize(0).width() < 843
    assert not doc.render(0, doc.pagePointSize(0).toSize()).isNull()


def test_repeated_rows_reuse_static_content_only(screen, env, tmp_path, monkeypatch):
    from app.printing.stock_valuation import _Valuation
    from app.printing.reports import _ReportCanvas
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtCore import QSize

    rows = [dict(screen.result["rows"][i % 4], value=1000 + i, qty=i+1,
                 warehouse=("القاهرة", "طنطا", "أسوان")[i % 3]) for i in range(520)]
    result = dict(screen.result, rows=rows)
    calls = []
    original = _ReportCanvas.doForm

    def record(self, name):
        calls.append(name)
        original(self, name)

    monkeypatch.setattr(_ReportCanvas, "doForm", record)
    cached, plain = tmp_path / "cached.pdf", tmp_path / "plain.pdf"
    pages = render_pages(screen, env["db"], cached, result)
    assert len(calls) > 400 and len(set(calls)) < len(calls)
    monkeypatch.setattr(_Valuation, "FORM_LIMIT", 0)
    other = render_pages(screen, env["db"], plain, result)
    assert len(other) == len(pages)
    docs = [QPdfDocument(screen) for _ in range(2)]
    for doc, path in zip(docs, (cached, plain)):
        doc.load(str(path))
    for i in range(len(pages)):
        a, b = (doc.render(i, QSize(1122, 794)) for doc in docs)
        assert not a.isNull() and a == b, i


def test_rounding_gap_is_printed_as_rounding(screen, env, tmp_path):
    r = screen.result
    page = render_pages(screen, env["db"], tmp_path / "round.pdf", dict(r, accounts=r["value"], gap=Decimal("0.04")))[-1]
    assert "فرق تقريب" in page and "0.04" in page and "فيه فرق" not in page
