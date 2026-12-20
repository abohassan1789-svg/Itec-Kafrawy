import pytest
from PySide6.QtCore import Qt

from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import PermissionDenied
from app.ui.screens import stagnant_items_screen as ui
from tests.helpers import check_print_guards, preview_pages, render_pages
from tests.test_stagnant_items import D0, D2, env, later, qapp, sample, service
from tests.test_top_issued_items import ranked_sample


@pytest.fixture
def screen(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    sample(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    s = ui.StagnantItemsScreen(service(env), today=later(D2, 90))
    s.setAttribute(Qt.WA_DontShowOnScreen)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_full_and_filtered(screen, env, tmp_path):
    assert screen.print_button.isEnabled()
    screen.next_button.click()
    page, = preview_pages(screen._make_preview())
    for label in ("الأصناف الراكدة", "أيام الركود", "آخر صرف", "لم يصرف", "الكمية الراكدة",
                  "إجمالي المعروض", "1,550.00", "1,400.00", "150.00", "90", "91", "أعلى ١٠"):
        assert label in page, (label, page)
    assert "بداية الركود" not in page
    screen.set_column_visible("since", True)
    screen.source_combo.setCurrentIndex(screen.source_combo.findData("never"))
    dlg = screen._make_preview()
    screen.reset()
    filtered, = preview_pages(dlg)
    assert "بداية الركود" in filtered and "150.00" in filtered and "1,400.00" not in filtered
    empty = screen.service.report(D0)
    page, = render_pages(screen, env["db"], tmp_path / "empty.pdf", empty)
    assert "مفيش أصناف راكدة" in page


def test_no_cost_and_revocation(screen):
    perms = {screen.service.PERM + "." + action for action in ("view", "export")}
    SESSION.start({"id": SESSION.user_id}, perms | {screen.service.SHOW_COST})
    request = screen._make_print_request()
    request.authorize()
    SESSION.reload_permissions(perms)
    with pytest.raises(PermissionDenied):
        request.authorize()
    screen.run()
    page, = preview_pages(screen._make_preview())
    assert "جنيه" not in page and "1,550.00" not in page and "1,400.00" not in page
    assert "الكمية الراكدة" in page


def test_ranked_units_and_denominators(env, qapp):
    CompanyService(env["db"]).seed_logo()
    ranked_sample(env)
    s = ui.StagnantItemsScreen(service(env), today=later(D2, 180))
    try:
        s.limit_combo.setCurrentIndex(0)
        pages = preview_pages(s._make_preview())
        assert len(pages) == len(s.result["groups"]) == 2
        for i, (g, page) in enumerate(zip(s.result["groups"], pages), 1):
            assert g["unit"] in page and f"صفحة {i}" in page
            assert f"{g['shown']['value']:,.2f}" in page and f"{g['value']:,.2f}" in page
            assert f"{g['shown']['share']:.1%}" in page
    finally:
        s.close()
        s.deleteLater()


def test_guards(screen, env, monkeypatch, tmp_path):
    check_print_guards(screen, env["shown"], monkeypatch, tmp_path)


def test_batch_printer_and_saved_output(screen, env, tmp_path, monkeypatch):
    from PySide6.QtGui import QPdfWriter
    from PySide6.QtPdf import QPdfDocument
    from tests.test_statement_preview import wait_for

    dlg = screen._make_preview()
    target = tmp_path / "printed.pdf"
    saved = tmp_path / "saved.pdf"

    def device(index):
        assert index == 0
        writer = QPdfWriter(str(target))
        writer.setResolution(96)
        return writer

    try:
        dlg.start_print(device)
        wait_for(lambda: not dlg.factory and not dlg.is_building)
        assert dlg.sent == 1 and dlg.progress.value() == 100
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        dlg.save_pdf()
        assert saved.read_bytes() == dlg.data
        doc = QPdfDocument(None)
        doc.load(str(target))
        assert doc.pageCount() == 1 and 841 < doc.pagePointSize(0).width() < 843
        assert not doc.render(0, doc.pagePointSize(0).toSize()).isNull()
    finally:
        dlg.reject()
        dlg.deleteLater()
