import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.services.company_service import CompanyService
from app.services.depreciation_report_service import DepreciationReportService
from app.ui.screens import depreciation_report_screen as screen
from tests.helpers import preview_pages, render_pages, check_print_guards
from tests.test_depreciation_report import MAR, APR, MAY, M, doc, add_asset, depreciate, ui, env, ver
from tests.test_statement_preview import wait_for


@pytest.fixture
def opened(ui, monkeypatch):
    CompanyService(ui["db"]).seed_logo()
    service = DepreciationReportService(ui["db"])
    cat = service.choices()[0][1]["id"]
    sold = add_asset(ui, "سيارة")
    scrap = add_asset(ui, "طابعة")
    add_asset(ui, "ماكينة", category_id=cat)
    depreciate(ui, MAR)
    for aid, kind, price, catch_up in [(sold, "cash", "32000", True), (scrap, "scrap", "0", False)]:
        svc = ui["svc"]
        sid = svc.save_draft(None, doc(ui, (aid, price), kind=kind, day=M(2026, 5, 9), catch_up=catch_up))
        svc.post(sid, ver(svc, sid))
    monkeypatch.setattr(screen, "PAGE_SIZE", 1)
    s = screen.DepreciationReportScreen(service)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        ui["app"].processEvents()


def test_folded_full_and_exits(opened, ui):
    s = opened
    s.fold_button.click()
    assert s.folded and s.print_button.isEnabled()
    req = s._make_preview()
    s.search.setText("ماكينة")
    assert not s.print_button.isEnabled()
    main, audit = preview_pages(req)
    for label in ("تقرير الإهلاك", "سيارة", "طابعة", "ماكينة", "إجمالي كل الفئات", "37,000.00",
                  "مباع", "مستبعد", "5,000.00", "4,000.00", "صفحة 1"):
        assert label in main, (label, main)
    for label in ("ملخص الاستبعادات", "09/05/2026", "76,000.00", "إجمالي الأصول الخارجة",
                  "3,000.00", "1,000.00", "4,000.00", "37,000.00", "صفحة 2"):
        assert label in audit, (label, audit)
    assert audit.count("DSP") == 2
    s.reset()
    s.set_column_visible("removed", False)
    main, audit = preview_pages(s._make_preview())
    assert "مجمّع المستبعد" not in main and audit.count("DSP") == 2
    s.search.setText("ماكينة")
    s.run()
    s.set_column_visible("method", True)
    s.set_column_visible("removed", False)
    one, = preview_pages(s._make_preview())
    assert "قسط ثابت" in one and "مستبعد" not in one and "ماكينة" in one
    assert "لا توجد استبعادات" in one


def test_empty_and_long(opened, ui, tmp_path):
    db = ui["db"]
    empty = opened.service.report(MAR, MAY, keyword="لا يوجد أصل مطابق")
    page, = render_pages(opened, db, tmp_path/"empty.pdf", empty)
    assert "لا توجد أصول" in page
    r = opened.service.report(MAR, APR)
    rows = [dict(r["rows"][0], description=f"ASSET{i:04} " + "معدة صناعية " * 12) for i in range(100)]
    group = dict(r["groups"][0], rows=rows)
    pages = render_pages(opened, db, tmp_path/"long.pdf", dict(r, rows=rows, groups=[group]))
    assert len(pages) > 4 and all("تقرير الإهلاك" in p for p in pages)
    assert "".join(pages).count("ASSET") == 100
    assert "تكملة" in pages[1] and "إجمالي كل الفئات" in pages[-1]


def test_save_and_print(opened, tmp_path, monkeypatch):
    dlg = opened._make_preview()
    paths = []
    def device(n):
        paths.append(tmp_path / f"{n}.pdf")
        writer = QPdfWriter(str(paths[-1]))
        writer.setResolution(96)
        return writer
    try:
        dlg.start_print(device)
        wait_for(lambda: not dlg.factory and not dlg.is_building)
        assert dlg.sent == dlg.pages == 2 and len(paths) == 2
        saved = tmp_path / "full.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        dlg.save_pdf()
        for path in [*paths, saved]:
            pdf = QPdfDocument(None)
            pdf.load(str(path))
            assert pdf.pageCount() == (2 if path == saved else 1)
            assert 841 < pdf.pagePointSize(0).width() < 843
            del pdf
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_access(opened, ui, monkeypatch, tmp_path):
    check_print_guards(opened, ui["shown"], monkeypatch, tmp_path)
