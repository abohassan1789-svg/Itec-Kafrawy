"""فلتر المهندس في تقرير الربحية والداشبورد برقم المهندس (12ب، المرحلة 4): تغيير الاسم · الموقوف · النص القديم · الممسوح."""
import pytest
from openpyxl import load_workbook

from app.services.company_service import CompanyService
from app.services.errors import BusinessError
from app.services.kpi_dashboard_service import KpiDashboardService, KpiFilters, KpiOrdersService
from app.services.project_profitability_service import NO_ENGINEER, ProjectProfitabilityService
from app.services.sales_engineer_service import SalesEngineerService
from app.ui.screens import project_profitability_screen as ui
from app.ui.screens.kpi_orders_screen import KpiOrdersScreen
from tests.test_customer_receipt_allocations import env as trade, qapp
from tests.test_kpi_dashboard import END, START, cards, env
from tests.test_kpi_dashboard_screen import matches, settled
from tests.test_kpi_orders import make, names, overview
from tests.test_project_engineer import rename as rename_engineer, stop
from tests.test_project_profitability_print import preview
from tests.test_sales_engineers import engineer

OLD, NEW = "أحمد اختبار", "اسم جديد"


def rename(env):
    rename_engineer(SalesEngineerService(env["db"]), env["engineer"], NEW)


@pytest.fixture
def report_screen(env, qapp, monkeypatch):
    CompanyService(env["db"]).seed_logo()
    env["shown"] = []
    monkeypatch.setattr(ui.messages, "show_error", lambda *a: env["shown"].append(a))
    monkeypatch.setattr(ui.messages, "info", lambda *a: None)
    screen = ui.ProjectProfitabilityScreen(ProjectProfitabilityService(env["db"]), today=END)
    yield screen
    screen.close()
    screen.deleteLater()


def test_renaming_changes_the_name_and_no_number(env):
    db, his = env["db"], env["engineer"]
    report, f = ProjectProfitabilityService(db).report, KpiFilters(START, END, engineer=his)

    def numbers():
        got = report(START, END, engineer=his)
        panel = overview(db, KpiFilters(START, END))["profits"]["engineers"]
        return ([(r["code"], r["profit"]) for r in got["rows"]], got["profit"], cards(db, engineer=his),
                [(e["id"], e["profit"], e["count"]) for e in panel],
                [(r["order"], r["profit"]) for r in KpiDashboardService(db).detail("profits", f)["rows"]])

    before = numbers()
    assert len(before[0]) == 2 and report(START, END, engineer=his)["engineer_name"] == OLD
    rename(env)
    assert numbers() == before
    assert report(START, END, engineer=his)["engineer_name"] == NEW
    assert {r["engineer"] for r in KpiDashboardService(db).detail("profits", f)["rows"]} == {NEW}
    for service in (ProjectProfitabilityService(db).engineers, lambda: KpiDashboardService(db).options("engineer")):
        assert [(r["id"], r["name"], r["orders"]) for r in service()] == [(his, NEW, 2)]
    assert {e["name"] for e in overview(db, KpiFilters(START, END))["profits"]["engineers"]} == {NEW, None}


def test_name_text_on_the_order_is_not_read(env):
    """أمر من غير مهندس ومكتوب عليه نفس الاسم نص ← «بدون مهندس»."""
    db = env["db"]
    before = cards(db, engineer=env["engineer"]), cards(db, engineer=NO_ENGINEER)
    db.execute("UPDATE acc.projects SET sales_engineer = %s WHERE id = %s", [OLD, env["orders"][2]])
    assert (cards(db, engineer=env["engineer"]), cards(db, engineer=NO_ENGINEER)) == before
    report = ProjectProfitabilityService(db).report
    assert [r["id"] for r in report(START, END, engineer=NO_ENGINEER)["rows"]] == [env["orders"][2]]
    assert len(report(START, END, engineer=env["engineer"])["rows"]) == 2
    assert [r["orders"] for r in KpiOrdersService(db).options("engineer")] == [2]


def test_stopped_engineer_stays_in_the_filters(env, report_screen, make):
    db, his = env["db"], env["engineer"]
    stop(db, his)
    kpi = make()
    kpi._set_period(START, END)
    for edit, run in ((report_screen.engineer_edit, lambda: None), (kpi.edits["engineer"], lambda: settled(kpi))):
        edit.setText("أحمد")
        edit.editingFinished.emit()                                          # كتابة جزء من الاسم ← بيتختار
        run()
        assert edit.currentData() == his and edit.text() == f"{OLD} (موقوف)"
    assert len(report_screen.result["rows"]) == 2
    matches(kpi, cards(db, engineer=his))
    panel = kpi.panels["engineers"]                                          # الضغط عليه في القايمة = نفس الاختيار
    line = next(i for i, e in enumerate(panel.rows) if e["id"] == his)
    for chosen in (None, his):
        panel.picked.emit(panel.page_rows[line])
        settled(kpi)
        assert kpi.filters.engineer == chosen
    assert kpi.edits["engineer"].text() == f"{OLD} (موقوف)"


def test_report_screen_print_and_excel_after_renaming(env, report_screen, monkeypatch, tmp_path):
    screen = report_screen
    screen.engineer_edit.set_value(env["engineer"])
    rows = [r["code"] for r in screen.result["rows"]]
    rename(env)
    text = preview(screen._make_preview(), env)                              # الطباعة بتقرا الاسم وقتها
    assert NEW in text and OLD not in text
    screen.refresh_screen()
    assert screen.engineer_edit.text() == NEW and [r["code"] for r in screen.result["rows"]] == rows
    path = tmp_path / "engineer.xlsx"
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    for value, name in ((env["engineer"], NEW), (ui.NO_ENGINEER, ui.NO_ENGINEER_TEXT)):
        screen.engineer_edit.set_value(value)
        screen.export_button.click()
        book = load_workbook(path)
        assert ("مهندس المبيعات", name) in [r[:2] for r in book.active.iter_rows(values_only=True)]
        book.close()
    assert "بدون" in preview(screen._make_preview(), env) and not env["shown"]


def test_dashboard_choice_after_renaming(env, make):
    screen = make()
    screen._set_period(START, END)
    screen.edits["engineer"].set_value(env["engineer"])
    settled(screen)
    rename(env)
    screen.refresh_screen()
    settled(screen)
    assert screen.edits["engineer"].text() == NEW and screen.filters.engineer == env["engineer"]
    matches(screen, cards(env["db"], engineer=env["engineer"]))
    assert any(NEW in name for name in names(screen.panels["engineers"]))


def test_choice_is_not_lost_when_his_orders_move(env, report_screen, make):
    """أوامره اتنقلت لغيره وهو مختار ← يفضل مختار بأصفار، مش «الكل»."""
    db, kpi = env["db"], make()
    report_screen.engineer_edit.set_value(env["engineer"])
    kpi.edits["engineer"].set_value(env["engineer"])
    db.execute("UPDATE acc.projects SET engineer_id = %s WHERE engineer_id = %s", [engineer(db, "غيره"), env["engineer"]])
    report_screen.refresh_screen()
    assert report_screen.engineer_edit.currentData() == env["engineer"] and not report_screen.result["rows"]
    kpi.refresh_screen()
    settled(kpi)
    assert kpi.filters.engineer == env["engineer"] and kpi.cards["sales"].value == 0


def test_deleted_engineer_is_an_error_not_everyone(env):
    with pytest.raises(BusinessError, match="مهندس المبيعات"):
        ProjectProfitabilityService(env["db"]).report(START, END, engineer=99999)
    assert cards(env["db"], engineer=99999)["sales"]["value"] == 0
