"""الدفعات مستقلة للطباعة لكن الملف المجمع لازم يشارك الخطوط والصور المكررة."""
from pathlib import Path
import pymupdf
from app.printing.arial import register, text, FONTS
from app.printing.batches import BatchCanvas, BatchStore
from app.printing.reports import REPORT_SIZE


def test_reuse_across_batches(tmp_path):
    register()
    store = BatchStore(lambda *_: None, lambda: False)
    store.size = 1
    store.combine_limit = 0
    pdf = BatchCanvas(store, lambda _: None, pagesize=REPORT_SIZE, initialFontName=FONTS[0], invariant=True)
    logo = Path(__file__).resolve().parents[1] / "app/assets/home/company_logo.png"
    for i, label in enumerate(["دفتر الأستاذ", "مبيعات القاهرة", "القاهرة مبيعات", "مبيعات القاهرة", "القاهرة مبيعات"]):
        if i:
            pdf.showPage()
        pdf.drawImage(str(logo), 10, 10, 60, 40, mask="auto")
        text(pdf, 600, 400, label, 12)
        text(pdf, 600, 360, str(i), 11, bold=True)
    pdf.finish()
    target = tmp_path / "all.pdf"
    store.combine(str(target))
    with pymupdf.open(stream=store.combine(), filetype="pdf") as preview:
        assert len({p.get_images()[0][0] for p in preview}) == 1
    with pymupdf.open(target) as combined:
        assert len(combined) == 5
        assert len({p.get_images()[0][0] for p in combined}) == 1
        assert len({f[0] for p in combined for f in p.get_fonts()}) <= 4
        for page, (path, count) in zip(combined, store.parts):
            with pymupdf.open(path) as single:
                assert count == 1
                assert page.get_text() == single[0].get_text()
                assert page.get_pixmap().samples == single[0].get_pixmap().samples
