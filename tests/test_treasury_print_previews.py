"""كل معاينة من قاعدة الشركة، من غير ملف بديل أو إخراج ناقص."""

from io import BytesIO

import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from app.services.company_service import CompanyService
from app.services.errors import BusinessError
from mockups.phase12.printing.treasury import H, OPENING, ROWS, render, totals


@pytest.mark.parametrize("data", [None, b"", b"not an image"])
def test_no_output_without_decodable_database_logo(temp_db, tmp_path, data):
    temp_db.execute("INSERT INTO core.company_settings(name_ar, logo) VALUES ('شركة', %s)", [data])
    output = tmp_path / "preview.pdf"
    with pytest.raises(BusinessError, match="شعار الشركة"):
        render(CompanyService(temp_db), output)
    assert not output.exists()


def test_all_five_pages_use_current_database_image(temp_db, monkeypatch, tmp_path):
    image = Image.new("RGB", (12, 8), "#007c60")
    buffer = BytesIO()
    image.save(buffer, "PNG")
    temp_db.execute("INSERT INTO core.company_settings(name_ar, logo) VALUES ('شركة', %s)", [buffer.getvalue()])
    pages = []
    original = Canvas.drawImage

    def capture(pdf, source, x, y, width, height, **kwargs):
        assert source.getRGBData() == image.tobytes()
        assert H - 110 < y < y + height < H
        pages.append(pdf.getPageNumber())
        return original(pdf, source, x, y, width, height, **kwargs)

    monkeypatch.setattr(Canvas, "drawImage", capture)
    output = tmp_path / "preview.pdf"
    render(CompanyService(temp_db), output)
    assert pages == [1, 2, 3, 4, 5]
    assert output.read_bytes().startswith(b"%PDF-")
    income, expenses = totals(ROWS)
    assert (income, expenses, OPENING + income - expenses) == (28750, 18250, 29000)


def test_wrap_keeps_paragraph_direction_and_unbroken_codes():
    from app.printing.reports import NORMAL, register_fonts, visual, wrap
    from reportlab.pdfbase import pdfmetrics
    from mockups.phase12.printing.treasury import demo_statement

    register_fonts()
    sample = demo_statement()["rows"][0]["description"]
    lines = wrap(sample, 165)
    assert any(line.endswith("PO-2026-0141") and visual("والاتفاق") in line for line in lines), lines
    assert wrap("TRS-001", 160) == ["TRS-001"]
    assert wrap("-12,345.67", 160) == ["-12,345.67"]
    for word in ("ABCDEFG-0123456789" * 18, "مستحقات" * 38):
        parts = wrap(word, 120)
        assert len(parts) > 5
        assert all(pdfmetrics.stringWidth(s, NORMAL, 10) <= 120 for s in parts)
        if word.isascii():
            assert "".join(parts) == word


def test_multipage_wrapped_rows_header_counts_balances_and_qt_print(temp_db, tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QPdfWriter
    from PySide6.QtPdf import QPdfDocument
    from app.printing import cash_statement, treasury
    from app.ui.common.report_preview import ReportPreview, print_document
    from mockups.phase12.printing.treasury import DEMO_COLUMNS, demo_statement

    app = QApplication.instance() or QApplication([])
    company = CompanyService(temp_db)
    company.seed_logo()
    result = demo_statement()
    result["rows"][1]["description"] = " ".join(f"دفعة توريد A{i:04d}" for i in range(95)) + " " + "XYZ" * 120
    calls = []
    original = cash_statement.text

    def capture(pdf, x, y, value, *args, **kwargs):
        calls.append((pdf.getPageNumber(), x, y, value))
        return original(pdf, x, y, value, *args, **kwargs)

    monkeypatch.setattr(cash_statement, "text", capture)
    data = treasury.treasury_pdf(result, company, DEMO_COLUMNS)
    preview = ReportPreview(None, "كشف حساب خزينة", data)
    doc = preview.document
    assert doc.pageCount() >= 3
    texts = [value for _, _, _, value in calls]
    assert not any("توقيع" in s or "المراجع" in s or "أمين الخزينة" in s for s in texts)
    assert texts.count("إجمالي الفترة ورصيد آخر المدة") == 1
    assert all(texts.count(row[2]) == 1 for row in ROWS)
    assert all(" ".join(texts).count(f"A{i:04d}") == 1 for i in range(95))
    assert "".join(texts).count("XYZ") == 120
    assert all(y > 32 for _, _, y, s in calls if s.startswith("XYZ"))
    for i in range(doc.pageCount()):
        assert doc.pagePointSize(i).width() > doc.pagePointSize(i).height()
        items = [(x, y, s) for page, x, y, s in calls if page == i + 1]
        balance_x = next(x for x, y, s in items if s == "الرصيد")
        label = "رصيد أول المدة" if not i else "رصيد منقول من الصفحة السابقة"
        row_y = min(y for x, y, s in items if s == label)
        assert any(abs(x - balance_x) < .01 and y == row_y for x, y, s in items)
        assert all(any(s == label for _, _, s in items) for label in ("كشف حساب خزينة", "البيان", "29,000.00"))
    target = tmp_path / "printed.pdf"
    printer = QPdfWriter(str(target))
    printer.setResolution(144)
    print_document(doc, printer)
    del printer
    printed = QPdfDocument(app)
    printed.load(str(target))
    assert printed.pageCount() == doc.pageCount()
    for i in range(printed.pageCount()):
        assert printed.pagePointSize(i).width() > printed.pagePointSize(i).height()
    printed.close()
    preview.close()
    preview.deleteLater()


def test_grid_keeps_headers_multiline_rows_and_merged_balances(temp_db, monkeypatch):
    from app.printing import treasury
    from app.printing.reports import LEFT, RIGHT, WIDTH
    from mockups.phase12.printing.treasury import DEMO_COLUMNS, demo_statement

    service = CompanyService(temp_db)
    service.seed_logo()
    captured = []
    original = Canvas.line

    def trace(pdf, x1, y1, x2, y2):
        captured.append(tuple(round(v, 3) for v in (x1, y1, x2, y2)))
        return original(pdf, x1, y1, x2, y2)

    monkeypatch.setattr(Canvas, "line", trace)
    treasury.treasury_pdf(demo_statement(), service, DEMO_COLUMNS)
    borders = {}
    for x1, y1, x2, y2 in captured:
        if x1 == x2:
            borders.setdefault((y1, y2), set()).add(x1)
    assert len(borders) == 15
    for i, ((bottom, top), edges) in enumerate(borders.items()):
        expected = {1: 3, 14: 5}.get(i, 9)  # الرصيد والملخص مدمجين
        assert len(edges) == expected
        assert min(edges) == LEFT and max(edges) == round(RIGHT, 3)
        assert (LEFT, top, round(LEFT + WIDTH, 3), top) in captured
        assert (LEFT, bottom, round(RIGHT, 3), bottom) in captured
        if i == 2:
            assert top - bottom > 50
