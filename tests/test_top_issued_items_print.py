import pytest
from PySide6.QtCore import Qt

from app.services.company_service import CompanyService
from app.ui.screens import top_issued_items_screen as ui
from tests.helpers import check_print_guards, preview_pages, render_pages
from tests.test_top_issued_items import D0, D3, env, qapp, ranked_sample, service


@pytest.fixture
def screen(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    ranked_sample(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 3)
    s = ui.TopIssuedItemsScreen(service(env), today=D3)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_print_units_and_scope(screen, env):
    screen.limit_combo.setCurrentIndex(0)
    screen.next_button.click()
    assert screen.print_button.isEnabled()
    parts = screen.result["groups"]
    dlg = screen._make_preview()
    screen.limit_combo.setCurrentIndex(2)
    pages = preview_pages(dlg)
    assert len(pages) == len(parts) == 2
    for n, (page, group) in enumerate(zip(pages, parts), 1):
        for label in ("أعلى الأصناف", "إجمالي المعروض", "كمية البيع", "الصرف الوهمي", "نسبة الصرف",
                      "إجمالي المنصرف", group["unit"], "أعلى ٥", f"صفحة {n}",
                      f"{group['shown']['share']:.1%}", f"{group['rows'][0]['share']:.1%}"):
            assert label in page, (label, page)
    screen.unit_combo.setCurrentIndex(screen.unit_combo.findData(parts[0]["unit_id"]))
    screen.set_column_visible("share", False)
    screen.set_column_visible("issue", False)
    only, = preview_pages(screen._make_preview())
    assert "نسبة الصرف" not in only and ("100.0%" in only or "%100.0" in only)


def test_empty_and_many_pages(screen, env, tmp_path):
    empty = screen.service.report(D0, D0)
    page, = render_pages(screen, env["db"], tmp_path / "empty.pdf", empty)
    assert "مفيش صرف مطابق" in page
    g = screen.result["groups"][0]
    rows = [dict(g["rows"][0], rank=i+1, code=f"X{i:04d}", name="صنف طويل " * 18) for i in range(85)]
    r = dict(screen.result, groups=[dict(g, rows=rows, count=len(rows))], rows=rows)
    pages = render_pages(screen, env["db"], tmp_path / "many.pdf", r)
    assert len(pages) > 3 and all("كود الصنف" in p and g["unit"] in p for p in pages)
    assert "إجمالي المعروض" in pages[-1] and all("إجمالي المعروض" not in p for p in pages[:-1])
    assert all("عدد الأصناف" not in p for p in pages[1:])
    assert "".join(pages).count("صنف طويل") == 18 * len(rows)


def test_access_and_cancel(screen, env, monkeypatch, tmp_path):
    check_print_guards(screen, env["shown"], monkeypatch, tmp_path)
