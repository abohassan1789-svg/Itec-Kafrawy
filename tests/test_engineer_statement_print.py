"""طباعة «كشف حساب مهندسي المبيعات» (12ب، المرحلة 11 — النموذج 1): نفس أرقام الشاشة وأعمدتها وكلامها الفصيح · رصيد أول المدة ·
الرصيد المنقول بين الصفحات · الملخص حسب النوع · المطابقة · الاختيار الغلط · الصلاحيات."""
from __future__ import annotations

import re
from decimal import Decimal as M

import pymupdf
import pytest

from app.printing import trade_report
from app.printing.header import CompanyLogo
from app.printing.reports import visual
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.engineer_statement_service import EngineerStatementService
from app.services.errors import BusinessError, PermissionDenied
from tests.helpers import intercept_statement_preview
from tests.test_engineer_commissions import D, env, job, one, qapp  # noqa: F401
from tests.test_engineer_commissions_report import moved  # noqa: F401
from tests.test_engineer_commissions_report_print import pages  # noqa: F401
from tests.test_engineer_commissions_screen import shown  # noqa: F401
from tests.test_engineer_statement import books, entry, opening, payable  # noqa: F401
from tests.test_engineer_statement_screen import SLANG, choose, make  # noqa: F401

# قارئ الـ PDF بيستخرج «EC-2026-00001» وسط العربي «-2026-00001EC» (الرسم نفسه سليم).
TITLE, OUT, IN = "كشف حساب مهندسي المبيعات", "رصيد منقول إلى الصفحة التالية", "رصيد منقول من الصفحة السابقة"


@pytest.fixture()
def screen(make, books):  # noqa: F811
    CompanyService(books["db"]).seed_logo()
    return make()


def line(i, **extra):
    """حركة وهمية: نسبة بـ 50، وكل رابع حركة دفعة بـ 20."""
    pay = i % 4 == 0
    return dict(dict(
        entry_id=i, entry_date=D(2026, 3, 1), engineer_id=1, engineer="مهندس وهمي", kind="cash" if pay else "commission",
        number=f"{'EP' if pay else 'EC'}-2026-{i:05d}", order_code="Itec-1", order_name="أمر وهمي", percent=M(5), basis="revenue",
        date_from=D(2026, 1, 1), date_to=D(2026, 1, 31), adjustment=M(0), sources=None, own=True, source_name="الخزينة الوهمية",
        reference_no=None, payment_note=None, note=None, due=M(0) if pay else M(50), paid=M(20) if pay else M(0)), **extra)


def render(screen, rows, start=M(100), **extra):
    balance = start
    for row in rows:
        balance += row["due"] - row["paid"]
        row["balance"] = balance
    total = lambda key: sum((r[key] for r in rows), M(0))  # noqa: E731
    result = dict(screen.result, rows=rows, opening=start, due=total("due"), paid=total("paid"), balance=balance, ledger=balance,
                  deducted=M(0), summary=EngineerStatementService._summary(rows), payments=sum(bool(r["paid"]) for r in rows))
    request = screen._make_print_request()
    return request.render(dict(result, **extra), CompanyService(screen.service.db), request.columns, **request.options)


@pytest.fixture()
def printed(monkeypatch):
    """خانات كل سطر مرسوم: {العمود: (السطور، اللون، التوضيح)}."""
    rows, draw = [], trade_report.DetailReport._fragment

    def spy(self, y, cells, *args):
        rows.append({k: (c[0], c[2], c[4]) for k, c in zip(self.widths, cells, strict=True)})
        return draw(self, y, cells, *args)

    monkeypatch.setattr(trade_report.DetailReport, "_fragment", spy)
    return rows


# ---- نفس الشاشة -----------------------------------------------------------------------------------
def test_button_prints_the_statement_like_the_screen(screen, monkeypatch):
    seen = []

    def inspect(dialog):
        doc = dialog.document
        assert doc.pageCount() == 1
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        seen.append(doc.getAllText(0).text())

    intercept_statement_preview(monkeypatch, inspect)
    bar = screen.print_button.parentWidget().layout()
    assert [bar.itemAt(i).widget() for i in range(3)] == [screen.run_button, screen.print_button, screen.export_button]
    assert screen.print_button.isEnabled()
    screen.print_button.click()
    text, = seen
    for part in (TITLE, "جميع المهندسين", "01/02/2026", "31/03/2026", "مهندسان", "5 حركات خلال الفترة", "الحركات المرحلة فقط",
                 "رصيد أول المدة (قبل 01/02/2026)", "المستحق خلال الفترة", "بعد خصم 1,500.00", "المسدد خلال الفترة", "المتبقي لهم",
                 "الرصيد الإجمالي", "أحمد علي", "محمد سعيد", "نسبة أمر توريد", "خصم", "سداد نقدي", "سداد بنكي", "تحويل 44", "دفعة أولى",
                 "-2026-00001EC", "-2026-00002EP", "أمر وهمي", "-1,500.00", "15,000.00", "الإجمالي (5 حركات)", "ملخص حسب النوع",
                 "نسب أوامر التوريد (2)", "19,000.00", "خصومات النسب (1)", "مطابق للرصيد في دفتر الأستاذ"):
        assert part in text, part
    # الكارت والإجمالي وسطر المطابقة، والرصيد كمان في آخر حركة
    assert [text.count(v) for v in ("17,500.00", "8,000.00", "9,500.00")] == [3, 3, 4]
    assert IN not in text and OUT not in text and not SLANG.search(text)


def test_one_engineer(screen, books, pages):  # noqa: F811
    choose(screen, books["eng"])
    text, = pages(screen)
    for part in ("أحمد علي", "-001ENG", "عدد أوامر التوريد ذات النسب: 1", "المتبقي له", "4 حركات خلال الفترة"):
        assert part in text, part
    assert text.count("أحمد علي") == 1                                  # العنوان بس: عمود المهندس مش مكرر
    for part in ("محمد سعيد", "جميع المهندسين", "الرصيد الإجمالي", "المتبقي لهم"):
        assert part not in text, part


def test_cells_read_like_the_screen(screen, printed):
    render(screen, [line(1), line(2, due=M(-30), kind="deduction", own=False, sources="EC-2026-00001", adjustment=M(-30)),
                    line(4, paid=M(500), payment_note="ملاحظة"), line(5, kind="manual", number="JV-7", note="تسوية")])
    normal, cut, pay, manual = printed
    assert [r["kind"][0] for r in printed] == [[visual(v)] for v in ("نسبة أمر توريد", "خصم", "سداد نقدي", "قيد يدوي")]
    assert (normal["due"][0], normal["paid"][0], normal["balance"][0]) == (["50.00"], ["—"], ["150.00"])
    assert cut["due"][:2] == (["-30.00"], trade_report.RED) and "EC-2026-00001" in " ".join(cut["description"][2])
    assert (pay["due"][0], pay["paid"][0]) == (["—"], ["500.00"]) and pay["description"][2]
    assert "380.00" in " ".join(pay["balance"][0]) and "-" not in " ".join(pay["balance"][0]) and pay["balance"][1] == trade_report.RED
    assert manual["description"][2] == []


def test_only_shown_columns_are_printed(screen, pages):  # noqa: F811
    for key in ("engineer", "kind", "number", "due"):
        screen.set_column_visible(key, False)
    text, = pages(screen)
    for part in ("أحمد علي", "-2026-00002EP", "نسبة أمر توريد"):
        assert part not in text, part
    assert text.count("17,500.00") == 2 and text.count("8,000.00") == 3       # المستحق: الكارت والمطابقة بس


def test_manual_entries_are_in_the_summary(screen, books, pages):  # noqa: F811
    db = books["db"]
    cash = one(db, "SELECT a.code FROM cash.treasuries t JOIN acc.accounts a ON a.id = t.account_id ORDER BY t.id LIMIT 1")
    entry(db, D(2026, 3, 12), "تسوية وهمية", [(payable(db), 700, 0, {"engineer_id": books["eng"]}), (cash, 0, 700)])
    screen.run()
    text, = pages(screen)
    assert "تسوية وهمية" in text and "قيود يدوية (المسدد) (1)" in text and "700.00" in text


def test_check_line_reads_from_the_right(screen):
    data = render(screen, [line(1, due=M(700)), line(4, paid=M(30))], start=M(-200))
    with pymupdf.open(stream=data) as doc:
        words = doc[0].get_text("words")
    band = max(w[3] for w in words if w[4] == "=")
    x = {w[4]: w[0] for w in words if abs(w[3] - band) < 2}
    assert x["-200.00"] > x["+"] > x["700.00"] > x["−"] > x["30.00"] > x["="] > x["•"]


# ---- الأرصدة --------------------------------------------------------------------------------------
def test_owing_engineer_without_movements(screen, books, pages):  # noqa: F811
    choose(screen, opening(books["db"], "عليه رصيد", 300, "dr"))
    assert screen.print_button.isEnabled()
    text, = pages(screen)
    for part in ("المستحق عليه", "300.00 عليه", "لا توجد حركات خلال الفترة", "الإجمالي", "مطابق للرصيد في دفتر الأستاذ"):
        assert part in text, part
    assert "الإجمالي (" not in text
    screen._set_period("year")                                           # الرصيد الافتتاحي جوه الفترة
    text, = pages(screen)
    assert "رصيد أول المدة (شامل الرصيد الافتتاحي)" in text and "قبل 01/01/2026" not in text


def test_difference_from_the_ledger_is_clear(screen, pages):  # noqa: F811
    text, = pages(screen, render(screen, [line(1)], ledger=M(149)))
    assert "الرصيد في دفتر الأستاذ 149.00" in text and "مطابق" not in text


def test_pages_carry_the_balance(screen, pages, monkeypatch):  # noqa: F811
    logos, stamp = [], CompanyLogo.draw
    monkeypatch.setattr(CompanyLogo, "draw", lambda self, pdf, *a: logos.append(pdf.getPageNumber()) or stamp(self, pdf, *a))
    rows = [line(i) for i in range(1, 61)]
    found = pages(screen, render(screen, rows))
    assert len(found) > 2 and logos == list(range(1, len(found) + 1))
    done = 0
    for i, text in enumerate(found):
        first, last = not i, i == len(found) - 1
        assert TITLE in text and "جميع المهندسين" in text and "01/02/2026" in text and f"صفحة {i + 1}" in text
        assert ("المستحق خلال الفترة" in text, "(قبل 01/02/2026)" in text) == (first, first)             # الكروت ورصيد أول المدة
        assert (IN in text, OUT in text, "الإجمالي (60 حركة)" in text, "ملخص حسب النوع" in text) == (not first, not last, last, last)
        carried = lambda: [f"{v:,.2f}" for v in (sum(r["due"] for r in rows[:done]), sum(r["paid"] for r in rows[:done]),  # noqa: E731
                                                 rows[done - 1]["balance"])]
        assert first or all(v in text for v in carried())
        numbers = re.findall(r"-2026-(\d{5})E[CP]", text)
        assert numbers == [f"{n:05d}" for n in range(done + 1, done + len(numbers) + 1)]
        done += len(numbers)
        assert all(v in text for v in carried())
    assert done == 60


def test_long_text_wraps_and_stays_inside_the_page(screen, monkeypatch):
    drawn, draw = [], trade_report.text

    def capture(pdf, x, y, value, *args, **kw):
        assert 10 < y < trade_report.H - 9
        drawn.append(value)
        draw(pdf, x, y, value, *args, **kw)

    monkeypatch.setattr(trade_report, "text", capture)
    render(screen, [line(1), line(2, order_name="تمديدات المصنع " * 200 + " END", engineer="اسم طويل جدا " * 12),
                    line(4, payment_note="bank transfer reference " * 30 + "LAST"), line(5)])
    assert any("END" in v for v in drawn) and any("تابع" in v and "EC-2026-00002" in v for v in drawn)
    assert max(len(v) for v in drawn if "bank transfer" in v) < 120 and any("LAST" in v for v in drawn)       # بيتلف، مابيصغرش


# ---- الفلاتر والرسايل ------------------------------------------------------------------------------
def test_unchosen_text_stops_printing_with_a_message(screen, shown):  # noqa: F811
    screen.engineer_edit.setText("كلام بلا مطابق")                       # من غير ما الخانة تتساب
    with pytest.raises(BusinessError, match="اختر المهندس من البحث"):
        screen._make_print_request()
    screen.engineer_edit.set_party(-1)
    screen.run()
    screen.engineer_edit.setText("كلام بلا مطابق")
    screen.print_button.click()
    assert "اختر المهندس من البحث" in shown[-1] and not SLANG.search(shown[-1])
    assert not screen.print_button.isEnabled()                           # الكشف اتمسح لحد ما يختار
    screen.reset()
    assert screen._make_print_request().filters["engineer_id"] is None and screen.print_button.isEnabled()


def test_wrong_period_disables_the_button(screen):
    screen.from_edit.setDate(screen.to_edit.date().addDays(1))
    assert not screen.print_button.isEnabled()


def test_printing_needs_the_export_permission(screen, make):
    view = "rep.engineer_statement.view"
    request = screen._make_print_request()
    try:
        SESSION.start({"id": SESSION.user_id, "username": "x", "is_admin": False}, {view})
        screen.run()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            request.build(None, lambda: False)
        SESSION.start({"id": SESSION.user_id, "username": "x", "is_admin": False}, {view, "rep.engineer_statement.export"})
        screen = make()
        screen.run()
        assert screen.print_button.isEnabled()
    finally:
        SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())


def test_bug02_second_connection_keeps_screen_excel_pdf_together(make, books, pages, tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog
    from app.database.db import Database

    db = books["db"]
    remote = Database(db.settings)
    user = {"id": SESSION.user_id, "username": "limited"}
    try:
        CompanyService(db).seed_logo()
        SESSION.start(user, {"rep.engineer_statement.view", "rep.engineer_statement.export"})
        s = make()
        assert s.result["balance"] == 9500
        entry(remote, "2026-03-12", "تسوية", [(payable(remote), 125, 0, {"engineer_id": books["eng"]}),
                                            ("110101", 0, 125)])
        assert s.service.report(**s.filters())["balance"] == 9375
        path = tmp_path / "frozen.xlsx"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_excel()
        totals = next(r for r in load_workbook(path).active.values if r[0] == "الإجمالي")
        assert totals[7] == s.result["balance"] == 9500
        text = " ".join(pages(s))
        assert "9,500.00" in text and "9,375.00" not in text
        s.run()
        assert s.result["balance"] == s.result["ledger"] == 9375
        assert "9,375.00" in " ".join(pages(s))
        s.export_excel()
        assert next(r for r in load_workbook(path).active.values if r[0] == "الإجمالي")[7] == 9375
    finally:
        remote.close()
        SESSION.start({"id": user["id"], "username": "admin", "is_admin": True}, set())
