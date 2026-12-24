"""طباعة «صرف نسب مهندسين المبيعات» (12ب، المرحلة 10 — النموذج 1 «زي طباعة الربحية»): نفس أرقام الشاشة وأعمدتها ·
الشعار في كل صفحة · المنقول بين الصفحات · الفلاتر على الورقة · الاختيار الغلط · الصلاحيات."""
from __future__ import annotations

import re
from decimal import Decimal as M

import pytest
from PySide6.QtPdf import QPdfDocument

from app.printing import trade_report
from app.printing.header import CompanyLogo
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from tests.helpers import intercept_statement_preview
from tests.test_engineer_commissions import (  # noqa: F401
    D, FEB, cost, env, job, order, qapp, sale,
)
from tests.test_engineer_commission_posting import paid
from tests.test_engineer_commissions_report import moved  # noqa: F401
from tests.test_engineer_commissions_report_screen import make  # noqa: F401
from tests.test_engineer_commissions_screen import shown  # noqa: F401
from tests.test_engineer_payments import pay

TITLE, OUT, IN = "صرف نسب مهندسين المبيعات", "ينقل للصفحة التالية", "منقول من الصفحة السابقة"


@pytest.fixture()
def screen(make, moved):  # noqa: F811
    CompanyService(moved["db"]).seed_logo()
    return make()


@pytest.fixture()
def pages(qapp, tmp_path):  # noqa: F811
    """نص كل صفحة في الملف الحقيقي اللي الزرار بيطلّعه."""
    def read(screen, data=None):
        path = tmp_path / "report.pdf"
        path.write_bytes(data or screen._make_print_request().build(None, lambda: False))
        doc = QPdfDocument(None)
        doc.load(str(path))
        try:
            return [doc.getAllText(i).text() for i in range(doc.pageCount())]
        finally:
            doc.close()

    return read


def line(i, **extra):
    """سطر وهمي من نتيجة التقرير (إيراد 1,000 وتكلفة 600 ونسبة 5%)."""
    return dict(dict(
        commission_id=i, number=f"EC-2026-{i:05d}", commission_date=D(2026, 3, 1), engineer_id=1, engineer="مهندس وهمي", project_id=1,
        order_code="Itec-1", order_name="أمر وهمي", customer="عميل وهمي", date_from=D(2026, 1, 1), date_to=D(2026, 1, 31),
        revenue=M(1000), cost=M(600), profit=M(400), percent=M(5), basis="revenue", value=M(50), adjustment=M(0), sources=None, old=False,
        settled=M(20), full=False), **extra)


def old(i):
    return line(i, revenue=None, cost=None, profit=None, percent=None, basis=None, value=M(-30), adjustment=M(-30), sources="EC-2026-00001",
                old=True, settled=None)


def render(screen, rows):
    request = screen._make_print_request()
    total = lambda key: sum((r[key] for r in rows if r[key] is not None), M(0))  # noqa: E731
    result = dict(screen.result, rows=rows, **{k: total(k) for k in ("revenue", "cost", "profit", "value", "settled")})
    return request.render(result, CompanyService(screen.service.db), request.columns, **request.options), result


# ---- نفس الشاشة -----------------------------------------------------------------------------------
def test_button_prints_the_report_like_the_screen(screen, moved, monkeypatch, shown):  # noqa: F811
    pay(moved["db"], moved["eng"], 20000)
    screen.run()
    seen = []

    def inspect(dialog):
        doc = dialog.document
        assert doc.pageCount() == 1
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        seen.append(doc.getAllText(0).text())

    intercept_statement_preview(monkeypatch, inspect)
    assert screen.print_button.isEnabled()
    screen.print_button.click()
    text, = seen
    for part in (TITLE, "كل المهندسين", "كل أوامر التوريد", "01/02/2026", "31/03/2026", "2 حركة", "EC-2026-00001", "05/02/2026", "أحمد علي",
                 "محمد سعيد", "أمر وهمي", "بدون عميل", "01/01/2026", "3%", "من الإيراد", "بالكامل", "اتخصم", "قبل قيمة النسب",
                 "بعد خصم 1,500.00", "الإجمالي (3 سطر)", "-1,500.00"):
        assert part in text, part
    # الكارت والإجمالي
    assert [text.count(v) for v in ("700,000.00", "530,000.00", "170,000.00", "17,500.00")] == [2, 2, 2, 2]
    assert "الباقي" not in text and IN not in text and OUT not in text


def test_old_period_row_has_no_figures_of_its_own(screen, monkeypatch):
    rows = []
    report = trade_report.DetailReport
    draw = report._fragment

    def spy(self, y, cells, *args):
        rows.append({k: (c[0], c[2], c[4]) for k, c in zip(self.widths, cells, strict=True)})
        return draw(self, y, cells, *args)

    monkeypatch.setattr(report, "_fragment", spy)
    render(screen, [line(1), old(2), line(3, revenue=M(500), cost=M(600), profit=M(-100), value=M(0), settled=None),
                    line(4, settled=M(50), full=True)])
    normal, difference, loss, full = rows
    assert all(len(row["period"][2]) == 1 for row in rows) and len(difference["value"][2]) == 1      # من غير كسر في السطر
    assert [difference[k][0] for k in ("revenue", "cost", "profit", "rate")] == [["—"]] * 4
    assert difference["value"][:2] == (["-30.00"], trade_report.RED) and "EC-2026-00001" in " ".join(difference["value"][2])
    assert loss["value"][0] == ["0.00"] and loss["value"][2] and loss["settled"][0] == ["—"]
    assert loss["profit"][:2] == (["-100.00"], trade_report.RED)
    assert (normal["value"][0], normal["value"][2], normal["settled"][0]) == (["50.00"], [], ["20.00"])
    assert full["settled"][0] == ["50.00"] and full["settled"][2]


def test_only_shown_columns_are_printed(screen, pages):
    for key in ("cost", "customer", "commission_date", "rate", "settled"):
        screen.set_column_visible(key, False)
    text, = pages(screen)
    for part in ("بدون عميل", "05/02/2026", "من الإيراد", "المسدد", "اتخصم"):
        assert part not in text, part
    assert text.count("530,000.00") == 1                            # الكارت بس
    assert text.count("17,500.00") == 2


# ---- الفلاتر --------------------------------------------------------------------------------------
def test_chosen_engineer_and_order_are_on_the_paper(screen, moved, pages):
    screen.engineer_edit._pick(moved["new"], screen.service.engineers(moved["new"])[0])
    screen.order_edit._pick(moved["pid"], screen.service.orders(moved["pid"])[0])
    text, = pages(screen)
    assert text.count("محمد سعيد") == 2 and "أحمد علي" not in text and "كل المهندسين" not in text      # العنوان والسطر
    assert text.count("أمر وهمي") == 2 and "كل أوامر التوريد" not in text                 # سطر الفلاتر والسطر


@pytest.mark.parametrize("field, name", [("engineer_edit", "المهندس"), ("order_edit", "أمر التوريد")])
def test_unchosen_text_stops_printing_with_a_message(screen, shown, field, name):  # noqa: F811
    getattr(screen, field).setText("كلام مالوش مطابق")                # من غير ما الخانة تتساب
    with pytest.raises(BusinessError, match=name):
        screen._make_print_request()
    screen.print_button.click()
    assert name in shown[-1]
    screen.reset()
    assert screen._make_print_request().filters["engineer_id"] is None


def test_empty_report_prints_a_clear_page(screen, moved, pages):
    empty = order(moved, "B-7", moved["eng"])
    screen.order_edit._pick(empty, screen.service.orders(empty)[0])
    assert screen.print_button.isEnabled()
    text, = pages(screen)
    assert "مفيش نسب اتصرفت" in text and "أمر وهمي" in text and "الإجمالي (" not in text


def test_wrong_period_disables_the_button(screen):
    screen.from_edit.setDate(screen.to_edit.date().addDays(1))
    assert not screen.print_button.isEnabled()


# ---- الصفحات --------------------------------------------------------------------------------------
def test_pages_carry_the_running_totals(screen, pages, monkeypatch):
    logos, stamp = [], CompanyLogo.draw
    monkeypatch.setattr(CompanyLogo, "draw", lambda self, pdf, *a: logos.append(pdf.getPageNumber()) or stamp(self, pdf, *a))
    data, result = render(screen, [old(i) if i % 7 == 0 else line(i) for i in range(1, 46)])
    found = pages(screen, data)
    assert len(found) > 2 and logos == list(range(1, len(found) + 1))
    done = []
    for i, text in enumerate(found):
        first, last = not i, i == len(found) - 1
        assert TITLE in text and "كل المهندسين" in text and "01/02/2026" in text and f"صفحة {i + 1}" in text
        assert ("إجمالي الإيرادات" in text) == first                  # الكروت في أول صفحة بس زي النموذج
        assert (IN in text, OUT in text, "الإجمالي (45 سطر)" in text, "على الأقدم الأول" in text) == (not first, not last, last, last)
        carried = lambda: [f"{sum(r[k] or 0 for r in result['rows'][:len(done)]):,.2f}"  # noqa: E731
                           for k in ("revenue", "cost", "profit", "value", "settled")]
        assert first or all(v in text for v in carried())
        done += [n for n in re.findall(r"EC-2026-(\d{5})", text) if n != "00001" or not done]
        assert all(v in text for v in carried())
    assert done == [f"{i:05d}" for i in range(1, 46)]


def test_long_names_wrap_and_stay_inside_the_page(screen, monkeypatch):
    drawn, draw = [], trade_report.text

    def capture(pdf, x, y, value, *args, **kw):
        assert 10 < y < trade_report.H - 9
        drawn.append(value)
        draw(pdf, x, y, value, *args, **kw)

    monkeypatch.setattr(trade_report, "text", capture)
    render(screen, [line(1), line(2, order_name="تمديدات المصنع " * 200 + " END", engineer="اسم طويل جدا " * 12), line(3)])
    assert any("END" in v for v in drawn)
    assert any("تابع" in v and "EC-2026-00002" in v for v in drawn)
    assert drawn.count("3,000.00") == 2                              # الكارت والإجمالي: السطر المقسوم اتحسب مرة


# ---- الصلاحيات -------------------------------------------------------------------------------------
def test_printing_needs_the_export_permission(screen, make):
    view = "rep.engineer_commissions_report.view"
    request = screen._make_print_request()
    try:
        SESSION.start({"id": SESSION.user_id, "username": "x", "is_admin": False}, {view})
        screen.run()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            request.build(None, lambda: False)
        SESSION.start({"id": SESSION.user_id, "username": "x", "is_admin": False}, {view, "rep.engineer_commissions_report.export"})
        screen = make()
        screen.run()
        assert screen.print_button.isEnabled()
    finally:
        SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())
