import pymupdf
from PySide6.QtGui import QPdfWriter
from PySide6.QtWidgets import QFileDialog

from tests.test_statement_preview import wait_for


def check_batches(screen, dto, tmp_path, monkeypatch, totals):
    count = 240
    dto["lines"] = [dict(dto["lines"][0], line_no=i+1, item_name="كابل نحاس " * 6 + f"END{i:04}")
                    for i in range(count)]
    for k in totals:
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
        saved = tmp_path / "document.pdf"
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
