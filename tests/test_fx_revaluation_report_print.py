import pytest
from PySide6.QtGui import QPdfWriter
from PySide6.QtWidgets import QFileDialog
import pymupdf

from app.services.company_service import CompanyService
from app.services.errors import BusinessError
from app.services.fx_revaluation_report_service import FxRevaluationReportService, _totals
from app.ui.screens import fx_revaluation_report_screen as screen
from tests.helpers import check_print_guards, preview_pages, render_pages
from tests.test_fx_revaluation_report import env, ui, post, ver
from tests.test_statement_preview import wait_for


@pytest.fixture
def opened(ui, monkeypatch):
    CompanyService(ui["db"]).seed_logo()
    monkeypatch.setattr(screen, "PAGE_SIZE", 1)
    s = screen.FxRevaluationReportScreen(FxRevaluationReportService(ui["db"]))
    assert not s.print_button.isEnabled()
    post(ui)
    s.refresh_screen()
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        ui["app"].processEvents()


def test_snapshot_and_filters(opened):
    s = opened
    s.next_button.click()
    assert s.page == 2 and s.print_button.isEnabled()
    dlg = s._make_preview()
    s.set_column_visible("source", True)
    s.set_column_visible("rate_date", True)
    s.currency_combo.setCurrentIndex(s.currency_combo.findData("EUR"))
    full, = preview_pages(dlg)
    for label in ("كشف إعادة تقييم العملات", "USD", "EUR", "170.00", "270.00", "متطابق", "01/12/2026"):
        assert label in full, full
    assert "مصدر السعر" not in full
    filtered, = preview_pages(s._make_preview())
    assert "28/11/2026" in filtered and "54.0000" in filtered and "مصدر السعر" in filtered
    assert "USD" not in filtered and "270.00" not in filtered and "مدين العكسي" not in filtered
    s.item_edit.setText("NO-MATCH")
    assert not s.print_button.isEnabled()
    s.run()
    empty, = preview_pages(s._make_preview())
    assert "لا توجد أرصدة" in empty


def test_access(opened, ui, monkeypatch, tmp_path):
    check_print_guards(opened, ui["shown"], monkeypatch, tmp_path)


def test_match_states_and_optional_columns(opened, ui, tmp_path):
    s = opened
    for key, _ in s.COLUMNS:
        s.set_column_visible(key, key in s.LOCKED_COLUMNS)
    for changes, label in ((dict(matched=False), "يوجد فرق"),
                           (dict(expected=0, closing=0, reverse=0), "بدون فروق أو قيود")):
        page, = render_pages(s, ui["db"], tmp_path/"match.pdf", dict(s.result, **changes))
        assert label in page and "سعر الإقفال" not in page


def test_stale(opened, ui):
    req = opened._make_print_request()
    service = ui["svc"]
    rid = req.filters["run_id"]
    service.unpost(rid, ver(service, rid))
    with pytest.raises(BusinessError):
        req.build(None, lambda: False)
    service.post(rid, ver(service, rid))
    with pytest.raises(BusinessError, match="اتغيّر"):
        req.build(None, lambda: False)


def test_long_and_batches(opened, ui, monkeypatch, tmp_path):
    s = opened
    result = s.result
    row = result["rows"][0]
    rows = [dict(row, item=f"FX{i:04} " + "شركة صناعية " * (230 if not i else 4)) for i in range(60)]
    totals = _totals(rows)
    big = dict(result, rows=rows, filtered=True, summary=[dict(currency=row["currency"], **totals)], **totals)
    pages = render_pages(s, ui["db"], tmp_path/"long.pdf", big)
    assert len(pages) > 3
    with pymupdf.open(tmp_path/"long.pdf") as pdf:
        content = "".join(p.get_text() for p in pdf)
        assert all(content.count(f"FX{i:04}") == 1 for i in range(len(rows)))
    assert "تكملة" in pages[1] and "منقول" in pages[1]
    assert "".join(pages).count(f"{row['rate']:.4f}") == len(rows)
    monkeypatch.setattr(type(s.service), "print_report", lambda *a, **k: big)
    dlg = s._make_preview()
    paths = []

    def device(n):
        paths.append(tmp_path / f"batch{n}.pdf")
        writer = QPdfWriter(str(paths[-1]))
        writer.setResolution(96)
        return writer

    try:
        dlg.start_print(device)
        wait_for(lambda: not dlg.factory and not dlg.is_building)
        assert dlg.sent == dlg.pages == len(pages) and len(paths) >= 2
        for path, (_, count, _) in zip(paths, dlg.parts, strict=True):
            with pymupdf.open(path) as printed:
                assert len(printed) == count and 841 < printed[0].rect.width < 843
        saved = tmp_path / "full.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        dlg.save_pdf()
        with pymupdf.open(saved) as pdf, pymupdf.open(tmp_path/"long.pdf") as direct:
            assert len(pdf) == len(pages)
            assert all(p.get_pixmap().samples == direct[i].get_pixmap().samples for i, p in enumerate(pdf))
            assert all(p.get_images() and 841 < p.rect.width < 843 for p in pdf)
        paths.clear()
        dlg.start_print(device)
        dlg.send_page()
        assert dlg.sent == 1
        dlg.stop.click()
        ui["app"].processEvents()
        assert dlg.cancelled.is_set() and not dlg.pump.isActive() and len(paths) == 1
    finally:
        dlg.reject()
        dlg.deleteLater()
