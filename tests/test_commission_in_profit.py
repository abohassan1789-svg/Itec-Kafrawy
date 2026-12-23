"""بند «نسبة مهندس المبيعات» في ربحية أمر التوريد والداشبورد (12ب، المرحلة 8): النسبة بتتنقل من «مصروف مباشر» لبند
لوحدها، والتكلفة والربح والهامش زي ما هم. التعريف واحد: مستند صرف النسبة أو أي قيد على حساب «عمولات بيع» الافتراضي."""
from __future__ import annotations

from decimal import Decimal as M

import pytest
from openpyxl import load_workbook
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.printing import trade_report
from app.printing.reports import visual
from app.repositories.project_profitability_repository import ProjectProfitabilityRepository
from app.services.company_service import CompanyService
from app.services.kpi_dashboard_service import KpiDashboardService, KpiFilters, KpiOrdersService
from app.services.project_profitability_service import BUCKETS, ProjectProfitabilityService, details
from app.services.user_prefs_service import UserPrefsService
from app.ui.screens import project_profitability_screen as ui
from tests.test_engineer_commission_posting import paid
from tests.test_engineer_commissions import D, FEB, JAN, cost, env, job, one, order, qapp, sale, service  # noqa: F401
from tests.test_income_statement import entry
from tests.test_project_profitability import check_profit
from tests.test_sales_engineers import engineer

YEAR = D(2026, 1, 1), D(2026, 12, 31)
TITLE = "نسبة مهندس المبيعات"


def row(db, pid, **filters):
    return next((r for r in ProjectProfitabilityService(db).report(*YEAR, **filters)["rows"] if r["id"] == pid), None)


def manual(env, pid, amount, day="2026-03-01"):
    """قيد يدوي على 5302 (``pid`` فاضي = من غير أمر توريد)."""
    dim = {"cc": env["cc_b"], **({"prj": pid} if pid else {})}
    return entry(env["db"], day, "عمولة يدوي", [("5302", amount, 0, dim), ("110101", 0, amount)])


def check(db, pid, *, commission, direct, spent, profit):
    """الأمر في التقرير وقايمة الدخل والداشبورد والتعريف المشترك مع حساب النسبة — كلهم نفس الأرقام."""
    report = ProjectProfitabilityService(db).report(*YEAR)
    r = next(r for r in report["rows"] if r["id"] == pid)
    assert (r["commission"], r["direct"], r["cost"], r["profit"]) == (commission, direct, spent, profit)
    assert sum(l["debit"] - l["credit"] for l in details(r, "commission")) == commission
    check_profit(db, report)
    # التعريف: سطور البند = اللي ``before_commission`` بيشيله بالظبط
    before = ProjectProfitabilityRepository(db).lines(*YEAR, None, None, before_commission=True)
    assert {l["id"] for l in report["lines"]} - {l["id"] for l in before} == {l["id"] for l in details(report, "commission")}
    assert not any(l["is_commission"] for l in before)
    # الداشبورد
    card = {c["key"]: c for c in KpiOrdersService(db).overview(KpiFilters(*YEAR))}["profits"]
    assert card["parts"] == dict(goods=report["cogs"] + report["buy"], profit=report["profit"],
                                 expenses=report["direct"] + report["shared"] + report["commission"])
    assert sum(card["parts"].values()) == card["net"] == report["revenue"]
    assert (card["value"], card["margin"]) == (report["profit"], report["margin"])
    assert [(o["project_id"], o["cost"], o["profit"]) for o in card["orders"]["rows"]] == [
        (o["id"], o["cost"], o["profit"]) for o in report["rows"]]
    assert sum(e["profit"] for e in card["engineers"]) == report["profit"]
    assert KpiDashboardService(db).detail("profits", KpiFilters(*YEAR))["totals"]["cost"] == report["cost"]


@pytest.fixture()
def work(job):
    """أمر «أحمد»: إيراد 500,000 وتكلفة بضاعة 380,000 ومصروف مباشر 1,000 ← ربح 119,000 قبل النسبة."""
    entry(job["db"], "2026-01-12", "مصروف", [("5301", 1000, 0, {"prj": job["pid"], "cc": job["cc_b"]}), ("110101", 0, 1000)])
    return job


# ---- الأرقام ---------------------------------------------------------------------------------
def test_commission_moves_out_of_direct_expense(work):
    db, pid = work["db"], work["pid"]
    check(db, pid, commission=0, direct=1000, spent=381000, profit=119000)
    paid(db, pid, JAN)
    assert BUCKETS["commission"] == TITLE
    check(db, pid, commission=15000, direct=1000, spent=396000, profit=104000)


def test_unposting_takes_it_back(work):
    db, pid = work["db"], work["pid"]
    cid = paid(db, pid, JAN)
    service(db).unpost(cid)
    check(db, pid, commission=0, direct=1000, spent=381000, profit=119000)
    assert details(row(db, pid), "commission") == []


def test_negative_commission_reduces_the_item(work):
    db, pid = work["db"], work["pid"]
    paid(db, pid, JAN)
    sale(work, pid, "2026-01-25", -50000)
    paid(db, pid, FEB)                                                  # فترة من غير حركات ← −1,500 بس
    check(db, pid, commission=13500, direct=1000, spent=394500, profit=55500)
    feb = ProjectProfitabilityService(db).report(D(2026, 6, 30), D(2026, 6, 30))["rows"][0]
    assert feb["commission"] == 13500


def test_negative_item_alone_in_the_period(work):
    """فترة فيها فرق بالسالب بس: البند والتكلفة بالسالب والربح موجب، والحلقة بتقول الأرقام من غير رسم."""
    db, pid = work["db"], work["pid"]
    paid(db, pid, JAN)
    sale(work, pid, "2026-01-25", -50000)
    paid(db, pid, FEB, commission_date=D(2026, 8, 1))
    august = D(2026, 8, 1), D(2026, 8, 31)
    r = ProjectProfitabilityService(db).report(*august)
    assert (r["commission"], r["direct"], r["cost"], r["profit"], r["margin"]) == (-1500, 0, -1500, 1500, None)
    card = next(c for c in KpiDashboardService(db).cards(KpiFilters(*august)) if c["key"] == "profits")
    assert card["parts"] == dict(goods=0, expenses=-1500, profit=1500)


def test_two_engineers_in_one_entry_and_the_moved_order(work):
    """الأمر اتنقل: قيد واحد فيه سطرين «عمولات بيع» (واحد دائن)، والبند كله بيفضل على الأمر تحت مهندسه الحالي."""
    db, pid, old = work["db"], work["pid"], work["eng"]
    paid(db, pid, JAN)
    new = engineer(db, "محمد سعيد")
    db.execute("UPDATE acc.projects SET engineer_id = %s, commission_percent = 2 WHERE id = %s", [new, pid])
    sale(work, pid, "2026-01-25", -50000)
    sale(work, pid, "2026-02-10", 200000)
    paid(db, pid, FEB)                                                  # 4,000 للجديد و−1,500 على القديم
    check(db, pid, commission=17500, direct=1000, spent=398500, profit=251500)
    assert len(details(row(db, pid), "commission")) == 3
    assert row(db, pid, engineer=new)["commission"] == 17500 and row(db, pid, engineer=old) is None
    board = lambda who: next(iter(KpiOrdersService(db).overview(KpiFilters(*YEAR, engineer=who))))  # noqa: E731
    assert board(new)["parts"]["expenses"] == 18500 and board(old)["parts"]["expenses"] == 0


def test_manual_entry_on_the_account(work):
    db, pid = work["db"], work["pid"]
    paid(db, pid, JAN)
    manual(work, pid, 700)
    manual(work, None, 900)                                             # من غير أمر ← قايمة الدخل بس
    check(db, pid, commission=15700, direct=1000, spent=396700, profit=103300)
    assert one(db, "SELECT sum(debit) FROM acc.journal_lines l JOIN acc.accounts a ON a.id = l.account_id "
                   "WHERE a.code = '5302'") == 16600


def test_document_stays_the_item_after_the_default_account_changes(work):
    db, pid = work["db"], work["pid"]
    paid(db, pid, JAN)
    manual(work, pid, 700)
    db.execute("UPDATE acc.default_accounts SET account_id = (SELECT id FROM acc.accounts WHERE code = '5301') "
               "WHERE key = 'eng_commission'")
    check(db, pid, commission=16000, direct=700, spent=396700, profit=103300)
    db.execute("UPDATE acc.default_accounts SET account_id = NULL WHERE key = 'eng_commission'")
    check(db, pid, commission=15000, direct=1700, spent=396700, profit=103300)


def test_calculation_is_still_before_the_commission(work):
    """10% من صافي الربح: قبل الصرف وبعده وبعد القيد اليدوي نفس الأساس."""
    db, pid = work["db"], work["pid"]
    db.execute("UPDATE acc.projects SET commission_percent = 10, commission_basis = 'profit' WHERE id = %s", [pid])
    figures = lambda cid=None: tuple(service(db).calculate(pid, *JAN, commission_id=cid)[k]  # noqa: E731
                                     for k in ("revenue", "cost", "profit", "period_amount"))
    assert figures() == (500000, 381000, 119000, 11900)
    cid = paid(db, pid, JAN, commission_date=JAN[1])
    manual(work, pid, 700, "2026-01-15")
    assert figures(cid) == (500000, 381000, 119000, 11900)
    assert row(db, pid)["profit"] == 119000 - 11900 - 700


# ---- الشاشة والإكسل والطباعة ---------------------------------------------------------------------
@pytest.fixture()
def screen(work, qapp):
    db = work["db"]
    CompanyService(db).seed_logo()
    paid(db, work["pid"], JAN)
    order(work, "A-2")
    cost(work, one(db, "SELECT id FROM acc.projects WHERE code = 'A-2'"), "2026-02-01", 400)
    s = ui.ProjectProfitabilityScreen(ProjectProfitabilityService(db), today=YEAR[1])
    yield s
    s.close()
    s.deleteLater()
    qapp.processEvents()


def test_screen_and_excel_show_the_item_before_the_total(screen, monkeypatch, tmp_path):
    keys = screen.column_keys()
    assert keys.index("commission") == keys.index("shared") + 1 == keys.index("cost") - 1
    col = keys.index("commission")
    shown = {r.get("code"): screen.table.item(i, col).text() for i, r in enumerate(screen.table.rows)}
    assert "15,000.00" in shown["A-1"] and shown["A-2"] == "—" and "15,000.00" in shown[None]
    assert screen.table.horizontalHeaderItem(col).toolTip()
    seen = []
    monkeypatch.setattr(ui.QDialog, "exec", lambda d: seen.append(d.findChild(ui.DataTable).rows))
    screen.table.cellClicked.emit(next(i for i, r in enumerate(screen.table.rows) if r.get("code") == "A-1"), col)
    assert [r.get("category") for r in seen[0]] == [TITLE, None] and seen[0][-1]["effect"] == -15000
    path = tmp_path / "profit.xlsx"
    ui.write_excel(path, screen.result, screen.shown_columns())
    book = load_workbook(path)
    head = [c.value for c in book.active[1]]
    at = head.index(TITLE)
    amounts = {str(r[0]).partition(" — ")[0]: r[at] for r in book.active.iter_rows(min_row=2, values_only=True)}
    assert (amounts["A-1"], amounts["A-2"], amounts["الإجمالي"]) == (15000, 0, 15000)
    assert TITLE in [r[4] for r in book["سطور القيود"].iter_rows(values_only=True)]
    book.close()


def test_saved_columns_from_before_the_item_still_show_it(screen, work, qapp):
    """اختيار أعمدة اتحفظ قبل البند ← البند يظهر، ولو المستخدم خبّاه بعدها يفضل مخبّي."""
    db, prefs = work["db"], UserPrefsService(work["db"])
    prefs.set_safe("project_profitability.columns", ["item", "revenue", "direct", "cost", "profit"])
    make = lambda: ui.ProjectProfitabilityScreen(ProjectProfitabilityService(db), today=YEAR[1])  # noqa: E731
    first = make()
    assert first.visible_keys == ["item", "revenue", "direct", "commission", "cost", "profit"]
    first.set_column_visible("commission", False)
    second = make()
    assert second.visible_keys == ["item", "revenue", "direct", "cost", "profit"]
    second.set_column_visible("commission", True)
    third = make()
    assert "commission" in third.visible_keys
    for s in (first, second, third):
        s.close()
        s.deleteLater()


def test_print_has_the_item_and_every_text_keeps_its_size(screen, work, monkeypatch):
    """العمود الزيادة: الجدول بعرض A4، والمبالغ لحد عشرات الملايين وعناوين الأعمدة مابتصغرش (8% بالكتير زي قبل العمود)."""
    request = screen._make_print_request()
    result = screen.service.report(**request.filters)
    for one_row in (*result["rows"], result):
        for key in ("revenue", "cost", "profit", "commission"):
            one_row[key] += M("12345678.12")
    drawn, draw = [], trade_report.text

    def capture(pdf, x, y, value, size=9, *args, max_width=None, **kw):
        length = stringWidth(value if kw.get("prepared") else visual(value), trade_report.FONTS[1], size)
        drawn.append((value, x, length, max_width))
        draw(pdf, x, y, value, size, *args, max_width=max_width, **kw)

    monkeypatch.setattr(trade_report, "text", capture)
    data = request.render(result, CompanyService(work["db"]), request.columns, **request.options)
    assert data and any(TITLE in str(v) for v, *_ in drawn)
    for value, x, length, room in drawn:
        assert trade_report.LEFT <= x <= trade_report.RIGHT
        assert room is None or length <= room * 1.08, (value, length, room)
